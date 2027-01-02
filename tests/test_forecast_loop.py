"""The loop of the forecast copy (ski_planner/forecast_loop.py): when it runs, what it
never touches, and what it never holds up. No request leaves the test, and each
center, zone and level is invented. PostgreSQL runs in CI only, as in test_store.py."""

import contextlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from datetime import UTC, datetime, timedelta
from email.message import Message
from email.utils import format_datetime
from functools import partial
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

import backcountry_sample as make
import test_place_votes
from backcountry_sample import DAY, NOW, ON
from fakes import MemoryStore
from test_center_feed import HOUR, LOW_Q, PQ, SAMPLE, Fake, layer, product
from test_commands import PEOPLE, FakeRouter, sources
from test_forecast_store import Broken, MemoryRows, right

from ski_planner import __main__ as main
from ski_planner import (
    center_feed,
    config,
    forecast_loop,
    forecast_page,
    forecast_store,
    open_meteo,
    place_weather,
)
from ski_planner.backcountry import feed, shared, view
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.backcountry.view import Settings
from ski_planner.backcountry.words import NO_CALL_TODAY
from ski_planner.fetch import Fetcher, SourceError, Stamp

URL = os.environ.get("TEST_POSTGRES_URL", "")
TIMEOUT = SourceError("timeout")
REAL_ROWS, REAL_STORE = forecast_loop.open_rows, main.open_store
# Words that only the avalanche part can bring into a stored result.
OURS = ("zone-p", "zone-q", SAMPLE.name, "https://example.org/sample", "possible_high")
OURS += ("map_danger", "zones_on_map", "avalanche", "treeline", NO_CALL_TODAY, "backcountry")


def high() -> Fake:
    return Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q)


ASK_TIME = forecast_loop.ask_time
TIDY_ZONES = forecast_loop.tidy_zones


class Rows(MemoryRows):
    def __init__(self):
        super().__init__()
        self.locks = 0

    def locked(self):
        self.locks += 1
        return super().locked()


class Time:
    """A clock and a stop event that only a wait moves."""

    def __init__(self, end):
        self.now, self.end, self.waits = NOW, NOW + end, []

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)
        return self.now >= self.end

    def is_set(self):
        return self.now >= self.end


class Base(unittest.TestCase):
    DATA, CLASS = "on", "on"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.rows, self.fake = Rows(), high()
        self.opened = 0
        self.patch(forecast_loop, "CENTER", SAMPLE)
        self.patch(forecast_loop, "open_rows", self.open_rows)
        self.patch(forecast_loop, "make_fetcher", lambda _: self.fake)
        self.patch(forecast_loop, "ask_time", lambda _: None)  # no request in a test
        self.tidied = []
        self.patch(forecast_loop, "tidy_zones", self.tidied.append)
        self.patch(forecast_loop, "clock", lambda: NOW)

    def patch(self, *args):
        patcher = mock.patch.object(*args)
        patcher.start()
        self.addCleanup(patcher.stop)

    @contextlib.contextmanager
    def open_rows(self, _):
        self.opened += 1
        yield self.rows

    def settings(self, **env):
        on = {"AVALANCHE_DATA": self.DATA, "TERRAIN_CLASS": self.CLASS}
        on |= {"RESULTS_DIR": str(self.folder), "DATABASE_URI": "postgresql://x"}
        return config.load(on | {"AVALANCHE_ZONES": "zone-p; zone-q"} | env)

    def run_loop(self, stop=None, **env):
        """The loop in this thread. The errors that it has logged come back."""
        errors = []
        loop = forecast_loop.Loop(self.settings(**env), stop or threading.Event(), errors.append)
        loop.run()
        return errors


class TheZonesOfThePlaces(Base):
    """Each turn deletes the names that nobody may keep (place_zones.tidy)."""

    def test_each_turn_does_it_and_also_one_that_fails(self):
        for env in ({}, {"AVALANCHE_DATA": "off"}):
            self.tidied.clear()
            self.assertEqual(self.run_loop(**env), [])
            self.assertEqual(len(self.tidied), 1)
            with mock.patch.object(forecast_loop, "open_rows", side_effect=OSError("x")):
                self.assertEqual(len(self.run_loop(**env)), 1)
            self.assertEqual(len(self.tidied), 2)

    def test_what_it_gives(self):
        opened = contextlib.nullcontext("db")
        listed, two = self.folder / "list.json", test_place_votes.text(2)
        join = {"AVALANCHE_MAP_ZONES": "nwac/zone-p", "AREAS_FILE": "/none"}
        join |= {"ELEVATION_LIST": "/none", "PLACES_FILE": str(listed)}
        for env, text, ids in (
            ({}, None, []),  # the join is not set, so no row may stay
            (join, "{", None),
            (join, two, ["place-0", "place-1"]),
            (join | {"PLACES_FILE": str(self.folder / "none.json")}, None, None),
        ):
            if text:
                listed.write_text(text)
            settings = self.settings(**env)
            with (
                mock.patch.object(forecast_loop, "connect", return_value=opened),
                mock.patch.object(forecast_loop.place_zones, "tidy") as tidy,
            ):
                TIDY_ZONES(settings)
            ((setting, db, get),) = [x.args for x in tidy.call_args_list]
            self.assertEqual((setting, db), (settings.avalanche, "db"))
            if ids is None:
                with self.assertLogs("ski_planner.forecast_loop", "WARNING") as log:
                    self.assertIsNone(get())
                self.assertNotIn(str(self.folder), " ".join(log.output))
            else:
                self.assertEqual(list(get()), ids)


class EachCombination(Base):
    """A request, a row and a lock need both settings."""

    def assert_off(self, **env):
        # With no reader, nothing can make a request by mistake.
        self.patch(forecast_loop, "make_fetcher", mock.Mock(side_effect=AssertionError))
        old = Rows()
        old.put(None, forecast_store.Row({"schema": 1}, NOW + 9 * HOUR))
        for self.rows in (Rows(), old):
            with self.assertNoLogs(level="DEBUG"):
                self.assertEqual(self.run_loop(**env), [])
            self.assertEqual((self.fake.asked, self.rows.row, self.rows.locks), ([], None, 0), env)

    def test_both_on(self):
        self.assertEqual(self.run_loop(), [])
        self.assertEqual((len(self.fake.asked), self.rows.locks), (3, 1))
        self.assertIn("High", self.rows.row[0])

    def test_only_the_data_on(self):
        self.assert_off(TERRAIN_CLASS="off")
        self.assert_off(TERRAIN_CLASS="")

    def test_only_the_class_on(self):
        self.assert_off(AVALANCHE_DATA="off")
        self.assert_off(AVALANCHE_DATA="")

    def test_both_off(self):
        self.assert_off(AVALANCHE_DATA="", TERRAIN_CLASS="")
        for word in ("On", "ON", "1", "true", "yes", "on "):
            self.assert_off(AVALANCHE_DATA=word, TERRAIN_CLASS=word)

    def test_off_by_default(self):
        plain = config.load({"RESULTS_DIR": str(self.folder)})
        self.assertEqual((plain.avalanche, plain.avalanche_zones), (Settings(), ()))
        self.assertFalse(plain.avalanche.on)

    def test_on_with_no_zone_or_no_database(self):
        for zones in ("", " ", " ; ;"):
            with self.assertLogs("ski_planner", "WARNING") as log:
                self.assertEqual(self.run_loop(AVALANCHE_ZONES=zones), [])
            self.assertIn("no zone is set", log.output[0])
            self.assertEqual((self.fake.asked, self.rows.row), ([], None))
        self.opened = 0
        for data, count in (("on", 1), ("", 0)):
            settings = self.settings(DATABASE_URI="", AVALANCHE_DATA=data)
            context = self.assertLogs("ski_planner") if count else self.assertNoLogs()
            with context:
                loop = forecast_loop.Loop(settings, threading.Event(), self.fail).start()
                loop.finish()
        self.assertEqual((self.fake.asked, self.opened), ([], 0))

    def test_the_zones_of_the_setting(self):
        zones = self.settings(AVALANCHE_ZONES=" zone-q;zone-p ;;zone-q").avalanche_zones
        self.assertEqual(zones, PQ)
        self.assertNotIn("zone-p", repr(self.settings()))


class NotWithTheRest(Base):
    """Two protections that no other test sees."""

    def test_off_makes_no_table(self):
        store = mock.MagicMock()
        for env, makes in (
            ({}, True),
            ({"AVALANCHE_DATA": ""}, False),
            ({"TERRAIN_CLASS": ""}, False),
        ):
            store.reset_mock()
            with (
                mock.patch.dict(sys.modules, {"ski_planner.postgres": store}),
                mock.patch.object(forecast_loop, "connect", return_value=mock.MagicMock()),
                mock.patch.object(forecast_store, "has_table", return_value=False),
                REAL_ROWS(self.settings(**env)) as rows,
            ):
                self.assertEqual(rows is not None, makes, env)
            self.assertEqual(store.PostgresStore.called, makes, env)

    def test_how_long_the_command_waits_for_a_turn(self):
        """One run waits up to 15 minutes, and a stop 10 seconds, on a made-up clock."""
        for env, is_stopped, turn, waits in (
            ({}, False, 840, 840),
            ({}, False, 9999, 900),
            ({}, True, 9999, 10),
            ({"INTERVAL_MINUTES": "360"}, True, 9999, 10),
        ):
            stop = threading.Event()
            loop = forecast_loop.Loop(self.settings(**env), stop, self.fail)
            if is_stopped:
                stop.set()
            loop._thread = mock.Mock()
            joins = loop._thread.join.call_args_list
            loop._thread.is_alive = lambda joins=joins, turn=turn: len(joins) < turn
            loop.finish()
            self.assertEqual(len(joins), waits, (env, is_stopped, turn))
        # The stop comes while the one run waits for its turn.
        stop = threading.Event()
        loop = forecast_loop.Loop(self.settings(), stop, self.fail)
        loop._thread = mock.Mock()
        joins = loop._thread.join.call_args_list
        loop._thread.is_alive = lambda: len(joins) < 60 or stop.set() or True
        loop.finish()
        self.assertEqual(len(joins), 60)


class EachHour(Base):
    def test_a_turn_at_the_start_and_each_hour(self):
        """The weather has its interval of 6 hours. This loop does not wait for it."""
        time, turns = Time(13 * HOUR), []
        self.patch(forecast_loop, "clock", lambda: time.now)
        tick = forecast_store.tick

        def slow_tick(*args):
            turns.append(time.now)
            time.now += timedelta(minutes=7)  # a turn takes a while
            return tick(*args)

        self.patch(forecast_store, "tick", slow_tick)
        self.assertEqual(self.run_loop(time, INTERVAL_MINUTES="360"), [])
        self.assertEqual(turns, [NOW + n * HOUR for n in range(13)])
        # The center is asked each 3 hours only: a map and two zones.
        self.assertEqual(len(self.fake.asked), 5 * 3)

    def test_a_clock_that_is_set_in_a_turn(self):
        """The next turn still comes within the hour."""
        for hours in (-120, -24 * 400, 120):
            # The start of a turn, and the time after it, for two turns.
            times = iter([NOW, NOW + hours * HOUR] * 2)
            self.patch(forecast_loop, "clock", lambda times=times: next(times))
            self.patch(forecast_store, "tick", mock.Mock())
            wait = mock.Mock(side_effect=(False, True))
            self.patch(forecast_loop.Loop, "_wait", wait)
            self.assertEqual(self.run_loop(INTERVAL_MINUTES="360"), [])
            waits = [call.args[0] for call in wait.call_args_list]
            self.assertEqual(waits, [3600 if hours < 0 else 60] * 2, hours)

    def test_a_turn_that_waits_long_for_the_lock(self):
        """N2: the time of the turn is the one after the lock, not its start."""
        time = Time(HOUR / 60)
        self.patch(forecast_loop, "clock", lambda: time.now)
        rows = self.rows
        locked = rows.locked

        @contextlib.contextmanager
        def late():
            # Another collector has the lock for 3 hours, and it stores a good read.
            time.now += 3 * HOUR
            calm = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
            forecast_store.tick(ON, other, calm, PQ, lambda: time.now, center=SAMPLE)
            rows.row, rows.changes = other.row, other.changes
            with locked():
                yield

        other = MemoryRows()
        rows.locked = late
        self.assertEqual(self.run_loop(time), [])
        # It sees that this read is new: no request, and no time ahead of its own.
        self.assertEqual(self.fake.asked, [])
        self.assertNotIn("ahead_since", rows.row[0])
        self.assertEqual(rows.row, other.row)

    def test_a_part_goes_at_its_end_with_no_weather_read(self):
        time = Time(30 * HOUR)
        self.patch(forecast_loop, "clock", lambda: time.now)
        self.fake = Fake(layer(p=3, q=1), product(), LOW_Q)
        ask, seen = self.fake.get_json, {}

        def get_json(url):
            if time.now > NOW:
                raise TIMEOUT
            return ask(url)

        self.fake.get_json = get_json
        wait = time.wait

        def look(seconds):
            seen[(time.now - NOW) // HOUR] = "Considerable" in self.rows.row[0]
            return wait(seconds)

        time.wait = look
        self.assertEqual(self.run_loop(time, INTERVAL_MINUTES="360"), [])
        self.assertEqual({hour for hour, is_there in seen.items() if is_there}, set(range(22)))

    def test_a_turn_that_fails_comes_again_soon(self):
        time = Time(2 * HOUR)
        self.patch(forecast_loop, "clock", lambda: time.now)
        faults = [Broken(), forecast_store.Busy(), forecast_store.Changed(), None]
        tick = forecast_store.tick

        turns = []

        def tick_or_fail(*args):
            turns.append((time.now - NOW) / timedelta(minutes=1))
            if faults and (fault := faults.pop(0)):
                raise fault
            return tick(*args)

        self.patch(forecast_store, "tick", tick_or_fail)
        with self.assertLogs("ski_planner", "INFO") as log:
            errors = self.run_loop(time, INTERVAL_MINUTES="360")
        # That another collector is at work is no fault.
        self.assertEqual([type(e) for e in errors], [Broken, forecast_store.Changed])
        self.assertIn("another collector is at work", log.output[0])
        self.assertEqual(turns, [0, 10, 20, 30, 90])
        self.assertIn("High", self.rows.row[0])

    def test_a_center_that_is_slow_for_ten_minutes(self):
        seconds = [0]
        fetcher = forecast_loop.InTime(self.fake, lambda: seconds[0])
        ask = self.fake.get_json

        def get_json(url):
            seconds[0] += 301
            return ask(url)

        self.fake.get_json = get_json
        with self.assertLogs("ski_planner"):
            copy = forecast_store.tick(ON, self.rows, fetcher, PQ, lambda: NOW, center=SAMPLE)
        self.assertEqual(copy["faults"], {"zone-q": "turn_too_long"})
        self.assertEqual(len(self.fake.asked), 2)
        self.assertLess(forecast_loop.TURN_MAX, forecast_store.OPEN_MAX)

    def test_one_host_and_no_name_of_a_person(self):
        mock.patch.stopall()
        with mock.patch.object(forecast_loop, "Fetcher") as made:
            forecast_loop.make_fetcher(self.settings(CONTACT="someone@example.org"))
        (hosts, version), more = made.call_args
        self.assertEqual((hosts, version, more), ({center_feed.HOST}, "0", {"api_hosts": hosts}))


class Store(MemoryStore):
    """Tells when the weather part has stored its page and its score."""

    def __init__(self, people, done):
        super().__init__(people)
        self.weather_is_done = done

    def __exit__(self, *_):
        self.weather_is_done.set()


class BesideTheWeather(Base):
    """run_poc with both loops. Each event has a limit, so a loop that waits for the
    other one makes the test fail, and not hang."""

    def setUp(self):
        super().setUp()
        self.weather, self.forecast = threading.Event(), threading.Event()
        self.store = Store(PEOPLE, self.weather)

    def poc(self, **env):
        out, fetcher = io.StringIO(), sources(datetime.now(UTC))
        with (
            mock.patch.object(main, "Fetcher", lambda *_: fetcher),
            mock.patch.object(main, "Router", lambda *_: FakeRouter({"mt-spokane": 300})),
            mock.patch.object(main, "open_store", lambda _: self.store),
            mock.patch.object(main.signal, "signal"),
            contextlib.redirect_stdout(out),
        ):
            code = main.run_poc(self.settings(**env))
        result = json.loads(out.getvalue())
        self.assertEqual((code, result["database"], len(result["votes"])), (0, "stored", 5))
        self.assertEqual(len(self.store.pages), 1)
        self.assertTrue(self.store.calls)
        return out.getvalue()

    def copy(self):
        return self.rows.row and self.rows.row[0]

    def test_the_check_of_the_clock_gets_into_the_row(self):
        """Of the weather answers that are there, and also with one run only."""
        with mock.patch.object(forecast_loop, "checked", return_value=right(NOW)) as checked:
            self.poc()
        checked.assert_called_once_with([])  # what the made-up reader has
        self.assertEqual(json.loads(self.copy())["clock"], right(NOW))
        self.assertEqual(len(self.fake.asked), 3)

    def waits_for_the_turn(self, *, is_stopped, **env):
        """The center answers long after the weather is done."""
        ask, loops, real = self.fake.get_json, [], forecast_loop.Loop
        self.patch(forecast_loop, "Loop", lambda *args: loops.append(real(*args)) or loops[-1])

        def get_json(url):
            if not self.fake.asked:
                self.weather.wait(10)
                if is_stopped:
                    main.signal.signal.call_args.args[1]()
                threading.Event().wait(0.5)
            return ask(url)

        self.fake.get_json = get_json
        self.poc(**env)
        self.assertFalse(loops[0]._thread.is_alive())
        self.assertEqual(len(self.fake.asked), 3)

    def test_one_run_waits_for_its_turn(self):
        self.waits_for_the_turn(is_stopped=False)

    def test_a_stop_waits_a_moment_for_the_turn(self):
        self.waits_for_the_turn(is_stopped=True, INTERVAL_MINUTES="360")

    def test_a_slow_center_holds_up_nothing(self):
        waited = []
        ask = self.fake.get_json

        def get_json(url):
            waited.append(self.weather.wait(20))
            return ask(url)

        self.fake.get_json = get_json
        self.poc()
        # The page, the calls and the score were there before the first answer.
        self.assertEqual(waited, [True] * 3)
        self.assertIn("High", self.rows.row[0])  # and the command waited for the turn

    def test_slow_weather_holds_up_nothing(self):
        waited = []
        run = main.poc.run

        def slow(*args):
            waited.append(self.forecast.wait(20))
            return run(*args)

        put = self.rows.put

        def then(old, new):
            found = put(old, new)
            if new.open_since is None:
                self.forecast.set()
            return found

        self.rows.put = then
        with mock.patch.object(main.poc, "run", slow):
            self.poc()
        self.assertEqual(waited, [True])

    def test_a_center_or_a_storage_that_fails_stops_nothing(self):
        @contextlib.contextmanager
        def no_storage(_):
            raise OSError("no way to someone@db.example")
            yield

        def odd(url):
            raise RuntimeError("zone-p is High")

        for name in ("center", "storage"):
            with self.subTest(name):
                self.setUp()
                if name == "center":
                    self.fake.get_json = odd
                else:
                    self.patch(forecast_loop, "open_rows", no_storage)
                with self.assertLogs("ski_planner", "ERROR") as log:
                    self.poc()
                text = " ".join(log.output)
                self.assertIn("storage stopped", text)
                for word in ("zone-p", "High", "db.example", "someone"):
                    self.assertNotIn(word, text)

    def test_a_stop_does_not_wait_for_a_center(self):
        never = threading.Event()
        self.fake.get_json = lambda url: never.wait(20) and {}
        stop = threading.Event()
        self.patch(forecast_loop, "STOP_WAIT", timedelta(seconds=1))
        loop = forecast_loop.Loop(self.settings(INTERVAL_MINUTES="60"), stop, print).start()
        self.addCleanup(loop._thread.join, 20)  # after the event below
        self.addCleanup(never.set)
        stop.set()
        before = datetime.now(UTC)
        loop.finish()
        self.assertLess(datetime.now(UTC) - before, timedelta(seconds=10))

    # A rating, or what comes from one, never gets into a stored result.
    def test_no_stored_result_has_a_word_of_the_center(self):
        def plain(text):
            """Without the times: the two runs are some seconds apart."""
            return re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+(Z|\+00:00)?", "T", text)

        found = []
        for data in ("on", ""):
            self.setUp()
            said = self.poc(AVALANCHE_DATA=data)
            self.assertEqual(self.rows.row is not None and "High" in self.rows.row[0], data == "on")
            stored = json.dumps([self.store.pages, self.store.places, repr(self.store.calls)])
            files = [p.read_text() for p in sorted(self.folder.iterdir()) if p.is_file()]
            for word in OURS:
                self.assertNotIn(word, " ".join([stored, said, *files]), word)
            found.append(plain(json.dumps(self.store.pages, sort_keys=True)))
        self.assertEqual(*found)

    def test_what_is_stored_does_not_know_the_avalanche_part(self):
        """The modules that make results.json and places.json, and the storage."""
        code = (
            "import sys, ski_planner.poc, ski_planner.commands, ski_planner.place_weather\n"
            "bad = ('backcountry', 'center_feed', 'forecast_')\n"
            "sys.exit(any(b in m for m in sys.modules for b in bad if 'ski_planner' in m))"
        )
        path = os.pathsep.join(p for p in sys.path if p)
        env = os.environ | {"PYTHONPATH": path}
        done = subprocess.run([sys.executable, "-c", code], env=env, check=False)
        self.assertEqual(done.returncode, 0)

    def test_the_log_names_no_level_and_no_place(self):
        answers = (high(), Fake(layer(p=4, q=1), TIMEOUT, {"x": 1}), Fake(TIMEOUT))
        words = (*OURS, SAMPLE.id, "High", "Low", "Moderate", "danger", "nwac", "NWAC")
        for self.fake in answers:
            self.rows = Rows()
            with self.assertLogs(level="DEBUG") as log:
                self.assertEqual(self.run_loop(), [])
            for word in words:
                self.assertNotIn(word, " ".join(log.output), word)


def the_page(parts: dict, now=NOW) -> dict:
    places = [
        Place(
            n,
            tuple(Touch("zone-" + n, band, (SAMPLE.id,)) for band in shared.BANDS),
            "https://example.org/sample",
            bands_proven=True,
            sources_not_read=0,
        )
        for n in "pq"
    ]
    inputs = Inputs(
        terrain={n: make.ground() for n in "pq"},
        votes={n: make.votes(read_at=now) for n in "pq"},
        **parts,
    )
    return view.view(ON, places, lambda: inputs, DAY, now)


def header(at):
    return format_datetime(at, usegmt=True)


def stamp(date, at=NOW, host=open_meteo.HOST, **more):
    return Stamp(host, date, at, **more)


class TheClock(Base):
    """The Date header of the weather answers against our own clock."""

    def test_how_far_it_is_off(self):
        second = timedelta(seconds=1)
        for off in (0, -2, 90, 59 * 3600, -5 * 3600):
            stamps = [stamp(header(NOW + off * second))]
            self.assertEqual(
                forecast_loop.checked(stamps), {"at": NOW.isoformat(), "seconds_off": off}
            )
            # A cache that does not say so gives an old answer, and some servers give no time.
            stamps = [stamp(header(NOW - 70 * HOUR)), *stamps, stamp(None), stamp("x")]
            self.assertEqual(forecast_loop.checked(stamps)["seconds_off"], off)

    def test_no_time_is_no_check(self):
        no_zone = "Thu, 31 Dec 2026 12:00:00 -0000"
        odd = (None, "", "x", "0", no_zone, "Thu, 99 Dec 2026 12:00:00 GMT")
        self.assertIsNone(forecast_loop.checked([]))
        self.assertIsNone(forecast_loop.checked([stamp(x) for x in odd]))

    def test_only_the_weather_service_counts(self):
        """One resort whose server is 6 minutes early does not stop the call."""
        early = header(NOW + HOUR / 10)
        for host in ("www.mtspokane.com", "api.mtbachelor.com", "wcc.sc.egov.usda.gov", ""):
            self.assertIsNone(forecast_loop.checked([stamp(early, host=host)]))
            found = forecast_loop.checked([stamp(early, host=host), stamp(header(NOW))])
            self.assertEqual(found, right(NOW))

    def test_an_answer_of_a_cache_is_no_check(self):
        cached = stamp(header(NOW), is_cached=True)
        self.assertIsNone(forecast_loop.checked([cached]))
        off = forecast_loop.checked([cached, stamp(header(NOW - HOUR))])
        self.assertEqual(off["seconds_off"], -3600)

    def ask_time(self, *answers):
        """The real one, with a made-up server that gives these answers."""
        asked = []

        def open_(request, timeout):
            asked.append(request.full_url)
            code, headers = answers[len(asked) - 1]
            message = Message()
            for name, value in headers.items():
                message[name] = value
            if code != 200:
                raise urllib.error.HTTPError(request.full_url, code, "", message, None)
            body = io.BytesIO(b"{}")
            body.headers = message
            return body

        fetcher = partial(Fetcher, open_=open_, sleep=self.fail)
        with (
            mock.patch.object(forecast_loop, "Fetcher", fetcher),
            self.assertLogs("ski_planner") as log,
        ):
            forecast_loop.log.warning("the start")  # assertLogs needs one line
            found = ASK_TIME(self.settings())
        return found, asked, " ".join(log.output[1:])

    def test_the_request_of_its_own(self):
        found, asked, said = self.ask_time((200, {"Date": header(datetime.now(UTC))}))
        self.assertLess(abs(found["seconds_off"]), 5)
        self.assertEqual((asked, said), ([forecast_loop.TIME_URL], ""))
        url = urlsplit(asked[0])
        self.assertEqual((url.scheme, url.hostname), ("https", "api.open-meteo.com"))
        late = header(datetime.now(UTC) + 2 * HOUR)
        found, _, said = self.ask_time((200, {"Date": late}))
        self.assertGreater(found["seconds_off"], 7100)
        self.assertIn("the clock is wrong", said)

    def test_a_request_that_gives_no_check(self):
        """It is tried one time only."""
        date = {"Date": header(datetime.now(UTC))}
        for answer in (
            (500, date),
            (429, date),
            (404, date),
            (200, {}),
            (200, {**date, "Age": "40"}),
            (200, {**date, "X-Cache": "HIT"}),
            (200, {**date, "X-Cache": "TCP_HIT"}),
            (200, {**date, "X-Cache": "TCP_MEM_HIT"}),
            (200, {**date, "X-Cache-Hits": "0, 2"}),
        ):
            found, asked, said = self.ask_time(answer)
            self.assertIsNone(found, answer)
            self.assertEqual(len(asked), 1, answer)
            self.assertIn("WARNING", said)

    def test_a_normal_answer_with_no_cache_is_a_good_check(self):
        """With one of these refused, no rating would ever show."""
        date = {"Date": header(datetime.now(UTC))}
        for more in (
            {"Age": "0"},
            {"X-Cache": "MISS"},
            {"X-Cache": "TCP_MISS"},
            {"X-Cache-Hits": "0"},
            {"Age": "0", "X-Cache": "MISS, MISS", "X-Cache-Hits": "0, 0"},
            {"CF-Cache-Status": "DYNAMIC", "Cache-Control": "max-age=60"},
        ):
            found, _, said = self.ask_time((200, {**date, **more}))
            self.assertLess(abs(found["seconds_off"]), 5, more)
            self.assertEqual(said, "", more)

    def test_each_turn_asks_and_a_failed_request_keeps_the_old_check(self):
        old = right(NOW - HOUR)
        for own, stored in ((right(NOW), right(NOW)), (None, old)):
            with mock.patch.object(forecast_loop, "ask_time", return_value=own) as ask:
                self.rows = Rows()
                forecast_loop.turn(self.settings(), old)
                ask.assert_called_once()
            self.assertEqual(json.loads(self.rows.row[0])["clock"], stored)
        time = Time(3.5 * HOUR)
        self.patch(forecast_loop, "clock", lambda: time.now)
        with mock.patch.object(forecast_loop, "ask_time", return_value=None) as ask:
            self.run_loop(time, INTERVAL_MINUTES="360")
        self.assertEqual(ask.call_count, 4)

    def test_no_request_with_the_part_off_or_with_no_database(self):
        never = mock.Mock(side_effect=AssertionError)
        with mock.patch.object(forecast_loop, "ask_time", never):
            for env in ({"AVALANCHE_DATA": ""}, {"TERRAIN_CLASS": ""}, {"TERRAIN_CLASS": "On"}):
                self.assertEqual(self.run_loop(**env), [], env)
            self.patch(forecast_loop, "open_rows", mock.Mock(side_effect=OSError))
            self.assertEqual(len(self.run_loop()), 1)  # only the fault of the database

    def test_a_clock_that_stood_still_and_the_next_turn(self):
        """No weather is read. The rank ends with the next turn, and that is in one hour."""
        self.fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        time, late = Time(3 * HOUR), timedelta()
        self.patch(forecast_loop, "clock", lambda: time.now)

        def ask(_):
            off = 60 * HOUR if time.now - NOW > HOUR / 2 else late
            return {"at": time.now.isoformat(), "seconds_off": int(off.total_seconds())}

        self.patch(forecast_loop, "ask_time", ask)
        wait, seen = time.wait, {}

        def look(seconds):
            seen[(time.now - NOW) // timedelta(minutes=1)] = 1 in self.ranks(time.now)
            return wait(seconds)

        time.wait = look
        forecast_loop.Loop(self.settings(INTERVAL_MINUTES="360"), time, self.fail).run()
        self.assertEqual({m for m, has_rank in seen.items() if has_rank}, set(range(60)))

    def loop(self, **env):
        return forecast_loop.Loop(self.settings(**env), threading.Event(), self.fail)

    def test_off_checks_nothing(self):
        for env in ({"AVALANCHE_DATA": ""}, {"TERRAIN_CLASS": ""}):
            loop = self.loop(**env)
            with self.assertNoLogs(level="DEBUG"):
                loop.weather_read([stamp(None)])
                loop.weather_read([stamp(header(NOW + 9 * HOUR))])
            self.assertEqual((loop._check, loop._is_new.is_set()), (None, False), env)

    def test_no_header_says_so_and_keeps_the_old_check(self):
        loop = self.loop()
        loop.weather_read([stamp(header(NOW))])
        loop._is_new.clear()
        with self.assertLogs("ski_planner", "WARNING") as log:
            loop.weather_read([stamp(None, NOW + 6 * HOUR)])
        self.assertIn("the clock is not checked", log.output[0])
        self.assertEqual((loop._check, loop._is_new.is_set()), (right(NOW), False))

    def ranks(self, now):
        copy = forecast_store.for_page(ON, self.rows.read, now, center=SAMPLE)
        parts = {"levels": feed.levels(copy, DAY), "zones_on_map": feed.zones_on_map(copy)}
        found = the_page({**parts, "ended": feed.ended(copy)}, now)
        return [x["rank"] for x in found["places"]]

    def test_a_clock_that_stood_still(self):
        """A machine sleeps for 60 hours, and its clock with it. The page gives no rank
        within a minute after the next read of the weather, with no request."""
        self.fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        time, asked = Time(3 * HOUR), []
        self.patch(forecast_loop, "clock", lambda: time.now)
        loop = forecast_loop.Loop(self.settings(INTERVAL_MINUTES="360"), time, self.fail)
        wait, seen = time.wait, {}

        def look(seconds):
            minute = (time.now - NOW) // timedelta(minutes=1)
            seen[minute] = 1 in self.ranks(time.now)
            asked.append(len(self.fake.asked))
            if minute == 5:
                loop.weather_read([stamp(header(time.now), time.now)])
            if minute == 100:  # it has slept, and this is the next weather
                with self.assertLogs("ski_planner", "WARNING") as log:
                    loop.weather_read([stamp(header(time.now + 60 * HOUR), time.now)])
                self.assertIn("the clock is wrong", log.output[0])
            return wait(seconds)

        time.wait = look
        loop.run()
        self.assertEqual({m for m, has_rank in seen.items() if has_rank}, set(range(6, 101)))
        self.assertEqual(set(asked), {3})  # one read of the center, at the start


class ForThePage(unittest.TestCase):
    """forecast_page.inputs. Nothing calls it yet."""

    def read(self, row, now=NOW, setting=ON):
        db = mock.MagicMock()
        db.__enter__.return_value = db
        db.execute.return_value.fetchone.return_value = row and {**vars(row), "version": "1"}
        with mock.patch.object(forecast_loop, "connect", return_value=db) as connect:
            found = forecast_page.inputs(setting, "postgresql://x", DAY, now, SAMPLE)
        self.assertEqual(connect.call_args, mock.call("postgresql://x", read_only=True))
        return found

    def stored(self, fake):
        rows = MemoryRows()
        with self.assertLogs("ski_planner"):
            forecast_store.tick(ON, rows, fake, PQ, lambda: NOW, center=SAMPLE, check=right(NOW))
        return rows.read()

    def test_the_parts_of_the_inputs(self):
        low = self.stored(Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q))
        self.assertEqual(the_page(self.read(low))["places"][0]["rank"], 1)
        stopped = self.stored(Fake(layer(p=4, q=1), TIMEOUT, LOW_Q))
        self.assertEqual(the_page(self.read(stopped))["call"]["text"], NO_CALL_TODAY)
        later = NOW + 23 * HOUR
        ended = the_page(self.read(low, later), later)["places"][0]
        self.assertIn("level_expired", [x["code"] for x in ended["reasons"]])
        self.assertEqual((ended["line"], ended["rank"]), (None, None))
        self.assertEqual(self.read(None), {"levels": [], "zones_on_map": [], "ended": []})

    def test_off_opens_no_connection(self):
        for off in (Settings(), Settings(avalanche_data=True), Settings(terrain_class=True)):
            with mock.patch.object(forecast_loop, "connect", side_effect=AssertionError):
                found = forecast_page.inputs(off, "postgresql://x", DAY, NOW)
            self.assertEqual(found, {"levels": [], "zones_on_map": [], "ended": []})

    def test_a_storage_that_fails_gives_no_level(self):
        def load():
            return Inputs(**forecast_page.inputs(ON, "postgresql://x", DAY, NOW))

        place = Place("p", (Touch("zone-p", "near_treeline", (SAMPLE.id,)),), "https://x.example")
        with mock.patch.object(forecast_loop, "connect", side_effect=OSError("db.example")):
            found = view.view(ON, [place], load, DAY, NOW)
        self.assertEqual(found["failed_checks"], ["inputs_not_loaded"])
        self.assertIsNone(found["places"][0]["line"])


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class InPostgres(BesideTheWeather):
    """The same tests of the two loops, and more, with the real storage."""

    def setUp(self):
        if "127.0.0.1" not in URL:
            self.fail("the tests drop a schema, so they run on 127.0.0.1 only")
        super().setUp()
        self.patch(forecast_loop, "open_rows", REAL_ROWS)
        self.patch(forecast_loop, "tidy_zones", TIDY_ZONES)
        self.db = forecast_loop.connect(URL)
        self.addCleanup(self.db.close)
        self.db.execute("DROP SCHEMA public CASCADE")
        self.db.execute("CREATE SCHEMA public")

    def settings(self, **env):
        return super().settings(**{"DATABASE_URI": URL} | env)

    def one(self, sql, *values):
        return self.db.execute(sql, values).fetchone()

    def poc(self, **env):
        """With the real storage for the weather too."""
        done = self.weather

        @contextlib.contextmanager
        def then_done(settings):
            with REAL_STORE(settings) as store:
                yield store
            done.set()

        out, fetcher = io.StringIO(), sources(datetime.now(UTC))
        with (
            mock.patch.object(main, "Fetcher", lambda *_: fetcher),
            mock.patch.object(main, "Router", lambda *_: FakeRouter({"mt-spokane": 300})),
            mock.patch.object(main, "open_store", then_done),
            mock.patch.object(main.signal, "signal"),
            contextlib.redirect_stdout(out),
        ):
            code = main.run_poc(self.settings(**env))
        self.assertEqual((code, json.loads(out.getvalue())["database"]), (0, "stored"))
        self.assertEqual(self.one("SELECT count(*) AS n FROM page_results")["n"], 1)
        self.assertGreater(self.one("SELECT count(*) AS n FROM calls")["n"], 0)
        return out.getvalue()

    def copy(self):
        row = self.one("SELECT data::text AS data FROM forecast_copy")
        return row and row["data"]

    def test_a_slow_center_holds_up_nothing(self):
        waited = []
        ask = self.fake.get_json

        def get_json(url):
            waited.append(self.weather.wait(20))
            return ask(url)

        self.fake.get_json = get_json
        self.poc()
        self.assertEqual(waited, [True] * 3)
        self.assertIn("High", self.copy())

    def test_slow_weather_holds_up_nothing(self):
        """The storage of the weather is open, with its lock, for all of the turn."""
        waited = []
        run_all = main.commands.run_all
        tick = forecast_store.tick

        def slow(*args):
            waited.append(self.forecast.wait(20))
            return run_all(*args)

        def then(*args):
            found = tick(*args)
            self.forecast.set()
            return found

        with (
            mock.patch.object(main.commands, "run_all", slow),
            mock.patch.object(forecast_store, "tick", then),
        ):
            self.poc()
        self.assertEqual(waited, [True])

    def test_no_stored_result_has_a_word_of_the_center(self):
        """Each table but the one of the copy, as text."""
        said = self.poc()
        self.assertIn("High", self.copy())
        tables = self.db.execute(
            "SELECT tablename AS t FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
        names = {x["t"] for x in tables} - {"forecast_copy"}
        self.assertIn("page_results", names)
        for name in sorted(names):
            found = self.db.execute(f"SELECT x::text AS x FROM {name} x").fetchall()
            text = " ".join(x["x"] for x in found) + said
            for word in OURS:
                self.assertNotIn(word, text, (name, word))

    def test_the_log_names_no_level_and_no_place(self):
        with self.assertLogs(level="DEBUG") as log:
            self.assertEqual(self.run_loop(), [])
        for word in (*OURS, SAMPLE.id, "High", "Low", "danger"):
            self.assertNotIn(word, " ".join(log.output), word)

    def test_off_leaves_no_row_and_takes_no_lock(self):
        with self.assertNoLogs(level="DEBUG"):
            self.assertEqual(self.run_loop(AVALANCHE_DATA=""), [])  # there is no table yet
        self.assertIsNone(self.one("SELECT to_regclass('forecast_copy') AS t")["t"])
        self.assertEqual(self.run_loop(), [])
        self.assertIn("High", self.copy())
        with forecast_loop.connect(URL) as other:  # a collector that is still on
            rows = forecast_store.PostgresRows(other, SAMPLE)
            with rows.locked(), self.assertNoLogs(level="DEBUG"):
                self.assertEqual(self.run_loop(TERRAIN_CLASS=""), [])
        self.assertIsNone(self.copy())

    def test_the_page_reads_and_can_not_write(self):
        import psycopg

        with self.assertRaises(psycopg.errors.UndefinedTable):
            forecast_page.inputs(ON, URL, DAY, NOW, SAMPLE)
        self.fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        self.assertEqual(self.run_loop(), [])
        # Nobody has checked the clock yet. The next turn stores the check.
        for check, rank in ((None, None), (right(NOW), 1)):
            forecast_loop.turn(self.settings(), check)
            parts = forecast_page.inputs(ON, URL, DAY, NOW, SAMPLE)
            self.assertEqual(the_page(parts)["places"][0]["rank"], rank)
        self.assertEqual(len(self.fake.asked), 3)
        with (
            forecast_loop.connect(URL, read_only=True) as db,
            self.assertRaises(psycopg.errors.ReadOnlySqlTransaction),
        ):
            db.execute("DELETE FROM forecast_copy")


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class Migration(unittest.TestCase):
    """0005 on a database that has data, while the page of the version before reads."""

    def setUp(self):
        if "127.0.0.1" not in URL:
            self.fail("the tests drop a schema, so they run on 127.0.0.1 only")
        self.db = forecast_loop.connect(URL)
        self.addCleanup(self.db.close)
        self.db.execute("DROP SCHEMA public CASCADE")
        self.db.execute("CREATE SCHEMA public")

    def tables(self):
        found = self.db.execute(
            "SELECT table_name AS t, column_name AS c, data_type AS d, is_nullable AS n "
            "FROM information_schema.columns WHERE table_schema = 'public'"
        ).fetchall()
        return {tuple(x.values()) for x in found}

    def test_it_changes_nothing_that_is_there(self):
        from ski_planner import poc, postgres

        # As on a database that runs already: number 6 came first.
        before = [x for x in postgres.migrations() if x[0] != 5]
        run_at = "2026-12-31T04:57:00+00:00"
        page = {"run_at": run_at, "schema": poc.SCHEMA, "days": []}
        places = {"run_at": run_at, "schema": place_weather.SCHEMA, "places": [1]}
        with (
            mock.patch.object(postgres, "migrations", return_value=before),
            postgres.PostgresStore(URL) as store,
        ):
            store.migrate()
            store.save_page(page)
            store.save_places(places)
        self.db.execute(
            "INSERT INTO people (area_lat, area_lon, limit_minutes) VALUES (47.04, -122.90, 240)"
        )
        old = self.tables()
        people = self.db.execute("SELECT * FROM people ORDER BY id").fetchall()
        # The old page is in the middle of a read, and holds its locks on its tables.
        with forecast_loop.connect(URL, read_only=True) as reader, reader.transaction():
            reader.execute("SELECT data FROM page_results").fetchall()
            reader.execute("SELECT data FROM page_places").fetchall()
            with postgres.PostgresStore(URL) as store:
                store.db.execute("SET lock_timeout = '2s'")
                self.assertEqual(store.migrate(), [5])
                self.assertEqual(store.migrate(), [])
            self.assertEqual(
                reader.execute("SELECT data FROM page_results").fetchone()["data"], page
            )
        new = self.tables()
        self.assertEqual({x[0] for x in new - old}, {"forecast_copy"})
        self.assertEqual(old - new, set())
        # Both pages read the same as before, and the next page is stored.
        self.assertEqual(postgres.newest_page(URL, poc.SCHEMA), page)
        self.assertEqual(postgres.stored_places(URL, place_weather.SCHEMA), places)
        self.assertEqual(self.db.execute("SELECT * FROM people ORDER BY id").fetchall(), people)
        self.assertEqual(self.db.execute("SELECT * FROM forecast_copy").fetchall(), [])

    def test_it_does_not_need_to_know_a_number_that_is_missing(self):
        """A number that comes to main later still runs, and runs once."""
        from ski_planner import postgres

        # Number 6 needs the real number 4, so it is not in this test.
        every = [x for x in postgres.migrations() if x[0] < 6]
        late = (4, "CREATE TABLE late_one (n integer)")
        with (
            mock.patch.object(postgres, "migrations", return_value=[x for x in every if x[0] != 4]),
            postgres.PostgresStore(URL) as store,
        ):
            self.assertEqual(store.migrate()[-1], 5)
        with (
            mock.patch.object(
                postgres,
                "migrations",
                return_value=sorted([x for x in every if x[0] != 4] + [late]),
            ),
            postgres.PostgresStore(URL) as store,
        ):
            self.assertEqual(store.migrate(), [4])
            self.assertEqual(store.migrate(), [])

    def test_the_table_is_an_ordinary_one(self):
        from ski_planner import postgres

        with postgres.PostgresStore(URL) as store:
            store.migrate()
        row = self.db.execute(
            "SELECT relpersistence::text AS p FROM pg_class WHERE relname = 'forecast_copy'"
        ).fetchone()
        self.assertEqual(row["p"], "p")


if __name__ == "__main__":
    logging.disable(logging.NOTSET)
    unittest.main()
