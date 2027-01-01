"""The store of the forecast copy (ski_planner/forecast_store.py). No request leaves
the test, and each center, zone, name and level is invented. PostgreSQL runs in CI
only, as in test_store.py."""

import json
import os
import random
import unittest
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from functools import partial
from importlib.resources import files
from unittest import mock

import test_center_feed as base
from backcountry_sample import DAY, NOW, ON
from test_center_feed import HOUR, LOW_Q, PQ, SAMPLE, Fake, layer, product

from ski_planner import center_feed, forecast_store
from ski_planner.backcountry import feed
from ski_planner.backcountry.view import Settings
from ski_planner.fetch import SourceError
from ski_planner.forecast_store import (
    KEEP,
    OPEN_MAX,
    Busy,
    Changed,
    PostgresRows,
    Row,
    for_page,
    needed,
    tick,
)

URL = os.environ.get("TEST_POSTGRES_URL", "")
TABLE = files("ski_planner").joinpath("migrations/0005_forecast_copy.sql").read_text("utf-8")
OBSERVER = "Sample Observer"
TIMEOUT = SourceError("timeout")


class Broken(Exception):
    """The storage does not answer."""


class MemoryRows:
    """The row as text, so nothing of the program before a restart is left."""

    def __init__(self):
        self.row, self.done, self.changes = None, [], 0
        self.breaks = set()  # the names of the calls that fail
        self.is_locked = False

    @contextmanager
    def locked(self):
        if self.is_locked:
            raise Busy
        self.is_locked = True
        try:
            yield
        finally:
            self.is_locked = False

    def _do(self, name):
        self.done.append(name)
        if name in self.breaks:
            raise Broken

    def _is_known(self, old):
        if (old is None) != (self.row is None) or (old and old.version != str(self.changes)):
            raise Changed
        self.changes += 1

    def read(self):
        self._do("read")
        return self.row and Row(json.loads(self.row[0]), *self.row[1:], str(self.changes))

    def put(self, old, new):
        is_open = self.row is not None and self.row[2] is not None
        self._do("open" if new.open_since else "store" if is_open else "write")
        self._is_known(old)
        self.row = (json.dumps(new.data), new.delete_after, new.open_since)
        return replace(new, version=str(self.changes))

    def remove(self, old):
        self._do("remove")
        self._is_known(old)
        self.row = None

    def clear(self):
        self._do("clear")
        self.changes += 1
        self.row = None


class After:
    """A storage where another collector runs right after one call of this one."""

    def __init__(self, rows, name, other):
        self.rows, self.name, self.other = rows, name, other

    def __getattr__(self, name):
        call = getattr(self.rows, name)
        if name != self.name:
            return call

        def then_the_other(*args):
            found = call(*args)
            if self.other:
                other, self.other = self.other, None
                other()
            return found

        return then_the_other


def right(now):
    """A check of the clock that found no fault."""
    return {"at": now.isoformat(), "seconds_off": 0}


def turn(rows, fake, now=NOW, setting=ON, wanted=PQ, **more):
    more = {"check": right(now)} | more
    return tick(setting, rows, fake, wanted, lambda: now, center=SAMPLE, **more)


def page(rows, now=NOW, setting=ON):
    return for_page(setting, rows.read, now, center=SAMPLE)


def names(value):
    """Each name and each text in a JSON value."""
    if isinstance(value, dict):
        return {x for k, v in value.items() for x in ({k} | names(v))}
    if isinstance(value, list):
        return {x for v in value for x in names(v)}
    return {value} if isinstance(value, str) else set()


class Contract:
    """What the code needs from a storage. A subclass gives self.rows, and
    self.others: the same row for another collector."""

    END = NOW + 48 * HOUR
    LATER = NOW + 3 * HOUR

    def test_a_row_comes_back_as_it_was(self):
        self.assertIsNone(self.rows.read())
        copy = base.update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), None, PQ)
        row = self.rows.put(None, Row(copy, self.END))
        self.assertEqual(self.rows.read(), Row(copy, self.END, None))
        self.rows.put(row, Row({"schema": 1}, NOW, NOW))  # one row, and no history
        found = self.rows.read()
        self.assertEqual(found, Row({"schema": 1}, NOW, NOW))
        self.rows.remove(found)
        self.assertIsNone(self.rows.read())

    # K2
    def test_a_row_that_another_has_changed_stays(self):
        first = self.rows.put(None, Row({"schema": 1}, self.END))
        with self.assertRaises(Changed):
            self.rows.put(None, Row({"x": 1}, self.END))
        self.assertEqual(self.others.read().version, first.version)
        # The same values again are a change too.
        second = self.others.put(first, Row({"schema": 1}, self.END))
        for old in (first, None):
            with self.assertRaises(Changed):
                self.rows.put(old, Row({"x": 1}, self.END))
        with self.assertRaises(Changed):
            self.rows.remove(first)
        self.assertEqual(self.rows.read(), Row({"schema": 1}, self.END))
        self.rows.remove(second)
        with self.assertRaises(Changed):
            self.others.put(second, Row({"x": 1}, self.END))
        self.assertIsNone(self.rows.read())

    def test_only_one_collector_is_at_work(self):
        low = (layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        turn(self.rows, Fake(*low))
        for name in ("read", "put"):
            fake = Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q)
            refused = []

            def other(fake=fake, refused=refused):
                with self.assertRaises(Busy):
                    turn(self.others, fake, self.LATER)
                refused.append(True)

            turn(After(self.rows, name, other), Fake(*low), self.LATER)
            self.assertEqual((refused, fake.asked), ([True], []), name)
            self.LATER += 3 * HOUR
        # The lock is free again, also after a turn that broke off.
        broken = Fake(*low)
        broken.get_json = mock.Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            turn(self.rows, broken, self.LATER)
        turn(self.others, Fake(*low), self.LATER)

    def test_the_time_is_the_one_after_the_lock(self):
        """N2. A turn that began 3 hours ago gets the lock now, right after another
        collector has stored its answer."""
        fake, time = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q), [NOW - 3 * HOUR]
        mine = self.rows

        class Late:
            @contextmanager
            def locked(self):
                turn(mine, fake)
                time[0] = NOW + timedelta(seconds=1)
                with mine.locked():
                    yield

            def __getattr__(self, name):
                return getattr(mine, name)

        with self.assertLogs("ski_planner"):
            tick(ON, Late(), fake, PQ, lambda: time[0], center=SAMPLE)
        self.assertEqual(len(fake.asked), 3)  # the map and two zones, once
        copy = page(self.rows, time[0])
        self.assertEqual(copy["possible_high"], [])
        self.assertEqual(copy["tried_at"], NOW.isoformat())

    def test_an_old_answer_does_not_replace_a_newer_high(self):
        """A reads "Low". B reads and stores a High. Then A stores its result. Here
        the lock does not work at all."""
        look = base.NoAnswerLosesAHigh()
        low = (layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        turn(self.rows, Fake(*low))
        no_lock = {"locked": lambda self: nullcontext()}
        for name in ("read", "put"):
            high = Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q)
            other = partial(turn, self.others, high, self.LATER)
            with mock.patch.multiple(type(self.rows), **no_lock), self.assertRaises(Changed):
                turn(After(self.rows, name, other), Fake(*low), self.LATER)
            found = look.page(page(self.rows, self.LATER), self.LATER)
            for item in found["places"]:
                is_stopped = found["call"]["text"] == "No call for this day"
                line = item["line"] and item["line"]["published"]["word"]
                self.assertTrue(is_stopped or item["id"] == "q" or line == "High", name)
            self.LATER += 3 * HOUR

    # K5
    def test_an_odd_link_or_name_takes_the_level_of_one_place_only(self):
        look = base.NoAnswerLosesAHigh()
        link = "https://example.org/sample"
        for odd in ("x" * 300, "\0", "\n#", "\x7f", "\ud800"):
            turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q))
            now = self.LATER
            zone = {"id": 1, "name": "x", "url": link + odd + "x"}
            fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1, forecast_zone=[zone]), LOW_Q)
            turn(self.rows, fake, now)
            look.assert_no_level_and_no_stop(page(self.rows, now), ascii(odd), now)
            # A High under such a name on the map stops the call, and is stored.
            the_map = layer(p=1, q=1, r=4)
            the_map["features"][3]["properties"]["name"] = "zone" + odd + "x"
            self.assertEqual(feed.highs_on_map(the_map, SAMPLE), {""}, ascii(odd))
            now += 3 * HOUR
            turn(self.rows, Fake(the_map, product(1, 1, 1, 1), LOW_Q), now)
            look.assert_stops(page(self.rows, now), ascii(odd), now)
            stored = self.rows.read().data["possible_high"]
            self.assertEqual([x["zone"] for x in stored], [""], ascii(odd))
            self.rows.remove(self.rows.read())

    def test_a_turn_from_the_request_to_the_page(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(), LOW_Q))
        self.assertIsNone(self.rows.read().open_since)
        self.assertEqual(len(feed.levels(page(self.rows), DAY)), 6)
        turn(self.rows, None, setting=Settings())
        self.assertIsNone(self.rows.read())


class InMemory(Contract, unittest.TestCase):
    def setUp(self):
        self.rows = self.others = MemoryRows()


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class InPostgres(Contract, unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row

        if "127.0.0.1" not in URL:
            self.fail("the tests drop a table, so they run on 127.0.0.1 only")
        self.db, other = (
            psycopg.connect(URL, autocommit=True, row_factory=dict_row) for _ in range(2)
        )
        self.addCleanup(self.db.close)
        self.addCleanup(other.close)
        self.db.execute("DROP TABLE IF EXISTS forecast_copy")
        self.db.execute(TABLE)
        self.addCleanup(other.execute, "DROP TABLE IF EXISTS forecast_copy")
        self.rows, self.others = PostgresRows(self.db, SAMPLE), PostgresRows(other, SAMPLE)

    def test_the_database_refuses_the_signs_that_we_refuse(self):
        import psycopg

        for odd in ("\0", "\ud800"):
            self.assertFalse(feed.can_be_stored(odd))
            with self.assertRaises(psycopg.Error):
                self.rows.put(None, Row({"x": odd}, self.END))
        self.assertIsNone(self.rows.read())

    def test_the_row_of_another_center_stays(self):
        other = PostgresRows(self.db)
        other.put(None, Row({"schema": 1}, self.END))
        self.rows.remove(self.rows.put(None, Row({"schema": 1}, self.END)))
        self.assertIsNotNone(other.read())

    def test_the_lock_is_not_the_one_of_the_other_commands(self):
        from ski_planner.postgres import PostgresStore

        done = []

        def store_something():
            with PostgresStore(URL) as store:  # it waits for its own lock only
                done.append(store.db.execute("SELECT 1 AS n").fetchone()["n"])

        low = (layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        with PostgresStore(URL):
            turn(self.rows, Fake(*low))
        turn(After(self.rows, "put", store_something), Fake(*low), self.LATER)
        self.assertEqual(done, [1])

    # The lock and the writes belong to one session.
    def holders(self):
        """The sessions with an advisory lock, as another session sees it."""
        found = self.others.db.execute(
            "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted"
        ).fetchall()
        return [x["pid"] for x in found]

    def test_one_session_from_the_first_read_to_the_last_write(self):
        mine, seen = self.db.info.backend_pid, []
        fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        ask = fake.get_json

        def get_json(url):
            seen.append(self.holders())
            return ask(url)

        fake.get_json = get_json
        turn(self.rows, fake)
        self.assertEqual(seen, [[mine]] * 3)
        self.assertEqual((self.holders(), self.db.info.backend_pid), ([], mine))

    def test_a_session_that_ends_in_a_turn_is_not_replaced(self):
        import psycopg

        look = base.NoAnswerLosesAHigh()
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q))
        fake = Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q)
        ask, mine = fake.get_json, self.db.info.backend_pid

        def get_json(url):
            # It waits up to 5 seconds for the end of the session.
            self.others.db.execute("SELECT pg_terminate_backend(%s, 5000)", (mine,))
            return ask(url)

        fake.get_json = get_json
        with self.assertRaises(psycopg.OperationalError):
            turn(self.rows, fake, self.LATER)
        self.assertTrue(self.db.closed)
        self.assertEqual(self.holders(), [])
        self.assertEqual(self.others.read().open_since, self.LATER)
        now = self.LATER + OPEN_MAX + HOUR / 60
        look.assert_stops(page(self.others, now), now=now)

    def test_no_write_from_another_session(self):
        """As with a pool that gives each statement to any session."""
        new = Row({"schema": 1}, self.END)
        rows = PostgresRows(self.db, SAMPLE)
        with rows.locked():
            rows.db = self.others.db
            with self.assertRaises(Changed):
                rows.put(None, new)
            rows.db = self.db
            row = rows.put(None, new)
            rows.db = self.others.db
            for write in (partial(rows.put, row, new), partial(rows.remove, row)):
                with self.assertRaises(Changed):
                    write()
            self.assertEqual(rows.read().version, row.version)
            rows.db = self.db
        self.assertEqual(self.holders(), [])


class Fields(unittest.TestCase):
    def test_only_the_fields_of_the_rules_are_stored(self):
        """A later reader could copy more. It still does not get into the storage."""
        copy = base.update(Fake(layer(p=4, q=2), product(1, 1, 1, 4), LOW_Q), None, PQ)
        copy["held"] = deepcopy(copy["readings"][:1])
        clean = needed(copy, NOW, center=SAMPLE).copy
        self.assertEqual(clean, copy)  # the reader itself copies no field too many
        more = deepcopy(copy)
        more["observer"] = OBSERVER
        for part in ("readings", "held", "possible_high", "zones_on_map"):
            self.assertTrue(more[part], part)
            for item in more[part]:
                item |= {"observer": OBSERVER, "author": {"name": OBSERVER}, "text": OBSERVER}
        for item in more["readings"]:
            item["ratings"]["lower"]["by"] = OBSERVER
            item["ratings"]["alpine"] = OBSERVER
        more["faults"] = {"zone-q": f"seen by {OBSERVER}"}
        clean = needed(more, NOW, center=SAMPLE).copy
        self.assertNotIn(OBSERVER, json.dumps(clean))
        self.assertEqual(names(clean) - names(copy), {"other"})
        self.assertEqual(feed.levels(clean, DAY), feed.levels(copy, DAY))

    def test_a_row_does_not_show_its_data(self):
        self.assertNotIn("High", repr(Row({"word": "High"}, NOW)))
        self.assertNotIn("High", repr(needed({"schema": 0}, NOW)))


class Ends(unittest.TestCase):
    """Each part goes at its own end, with or without an answer of the center."""

    def setUp(self):
        self.rows = MemoryRows()
        self.logs = self.enterContext(self.assertLogs("ski_planner", "INFO"))

    def stored(self):
        return json.loads(self.rows.row[0]) if self.rows.row else None

    def test_a_low_level_goes_with_its_end_time_while_no_update_works(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(), LOW_Q))
        self.assertEqual(self.rows.row[1], NOW + 22 * HOUR)
        for hours in range(1, 30):
            turn(self.rows, Fake(TIMEOUT), NOW + hours * HOUR)
            is_there = hours < 22
            self.assertEqual("Considerable" in names(self.stored()), is_there, hours)
        # No place needs a zone any more: the last request also goes.
        turn(self.rows, None, NOW + 40 * HOUR, wanted=())
        self.assertIsNone(self.rows.row)

    def test_a_late_end_time_does_not_keep_a_level_past_the_keep_time(self):
        late = {"expires_time": (NOW + 400 * HOUR).isoformat()}
        fake = Fake(layer(p=3, q=1), product(**late), product(2, 1, 1, 1, **late))
        turn(self.rows, fake)
        self.assertEqual(self.rows.row[1], NOW + KEEP)
        self.assertTrue(needed(self.stored(), NOW + KEEP, center=SAMPLE).copy["readings"])
        after = needed(self.stored(), NOW + KEEP + HOUR, center=SAMPLE)
        self.assertEqual((after.copy, after.too_old), (None, 0))
        turn(self.rows, Fake(None), NOW + 7 * HOUR, wanted=(), keep=6 * HOUR)
        self.assertIsNone(self.rows.row)

    def test_the_row_says_when_all_of_it_is_over(self):
        """So one line of SQL can delete it, also when it does not know the parts."""
        high = product(1, 1, 1, 4, expires_time=(NOW + 60 * HOUR).isoformat())
        for fake in (
            Fake(layer(p=3, q=1), product(), LOW_Q),
            Fake(layer(p=4, q=1), high, LOW_Q),
            Fake(layer(p=4, q=1), TIMEOUT, LOW_Q),
            Fake(TIMEOUT),
        ):
            rows = MemoryRows()
            turn(rows, fake)
            data, end = json.loads(rows.row[0]), rows.row[1]
            self.assertIsNotNone(needed(data, end - HOUR / 60, center=SAMPLE).copy)
            # After that only the marks of what has ended are left.
            left = needed(data, end + HOUR / 60, center=SAMPLE).copy or {}
            self.assertEqual({k for k, v in left.items() if v} - {"schema", "ended"}, set())

    def test_a_restart_deletes_before_the_first_request(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(), LOW_Q))
        later = NOW + 100 * HOUR
        self.rows.done.clear()
        self.rows.breaks = {"open"}
        with self.assertRaises(Broken):
            turn(self.rows, None, later)
        self.assertEqual(self.rows.done, ["read", "remove", "open"])
        self.assertIsNone(self.rows.row)

    def test_an_old_part_goes_also_when_the_update_breaks_off(self):
        """One zone is over, the other is not, and the program stops in the request."""
        soon = {"expires_time": (NOW + 4 * HOUR).isoformat()}
        turn(self.rows, Fake(layer(p=3, q=1), product(**soon), LOW_Q))
        self.assertIn("Considerable", names(self.stored()))
        broken = mock.Mock()
        broken.get_json.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            turn(self.rows, broken, NOW + 5 * HOUR)
        self.assertIsNotNone(self.rows.row[2])
        self.assertNotIn("Considerable", names(self.stored()))
        self.assertIn("Low", names(self.stored()))

    def codes(self, now, name="p"):
        item = base.NoAnswerLosesAHigh().item(page(self.rows, now), name, now)
        self.assertEqual((item["line"], item["rank"]), (None, None))
        return {x["code"] for x in item["reasons"]} & {"level_expired", "level_not_read"}

    def test_a_reading_that_ended_leaves_only_its_reason(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(), LOW_Q))
        end = NOW + 22 * HOUR
        self.assertNotIn("ended", self.stored())
        for hours in (1, 5, 30, 60, 72):
            now = end + hours * HOUR
            before = self.rows.row
            self.assertEqual(self.codes(now), {"level_expired"}, hours)  # no turn since
            turn(self.rows, Fake(TIMEOUT), now)
            self.assertEqual(self.codes(now), {"level_expired"}, hours)
            marks = self.stored()["ended"]
            self.assertEqual(len(marks), 6)
            for mark in marks:
                self.assertEqual(set(mark), {"center", "zone", "band", "ended"})
                self.assertEqual(mark["ended"], end.isoformat())
            words = {"Low", "Moderate", "Considerable", "https://example.org/sample"}
            self.assertEqual(names(self.stored()) & words, set(), hours)
            self.assertEqual(feed.levels(self.stored(), DAY), [])
            # The next good answer takes the marks of its zone away.
            rows, self.rows = self.rows, MemoryRows()
            self.rows.row = before
            times = {
                "published_time": (now - HOUR).isoformat(),
                "expires_time": (now + 20 * HOUR).isoformat(),
            }
            turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1, **times), TIMEOUT), now)
            self.assertEqual({x["zone"] for x in self.stored()["ended"]}, {"zone-q"}, hours)
            self.rows = rows
        for later in (end + 73 * HOUR, end + 80 * HOUR):
            self.assertEqual(self.codes(later), {"level_not_read"})
            turn(self.rows, Fake(TIMEOUT), later)
            self.assertNotIn("ended", self.stored())
            self.assertEqual(self.codes(later), {"level_not_read"})

    def test_a_reading_that_the_map_contradicts_leaves_no_mark(self):
        """It never gave a level, so its end is not the reason that there is none."""
        turn(self.rows, Fake(layer(p=3, q=1), product(1, 1, 1, 1), LOW_Q))
        kept = {x["zone"]: x["map_danger"] for x in self.stored()["readings"]}
        self.assertEqual(kept, {"zone-p": 3, "zone-q": None})
        turn(self.rows, Fake(TIMEOUT), NOW + 23 * HOUR)
        self.assertEqual({x["zone"] for x in self.stored()["ended"]}, {"zone-q"})
        self.assertEqual(self.codes(NOW + 23 * HOUR), {"level_not_read"})

    def test_a_mark_changes_nothing_but_the_reason(self):
        look = base.NoAnswerLosesAHigh()
        mark = {"center": SAMPLE.id, "zone": "zone-p", "ended": (NOW - HOUR).isoformat()}
        marks = [{**mark, "band": band} for band in feed.BANDS]
        silent = Fake(layer(p=1, q=1), TIMEOUT, LOW_Q)
        for level, is_stopped in ((1, False), (4, True)):
            copy = base.update(Fake(layer(p=level, q=1), TIMEOUT, LOW_Q), None, PQ)
            without, found = (look.page(x, NOW) for x in (copy, {**copy, "ended": marks}))
            self.assertEqual(found["call"], without["call"])
            self.assertEqual(found["call"]["text"] == "No call for this day", is_stopped)
            pairs = zip(found["places"], without["places"], strict=True)
            for item, old in pairs:
                self.assertEqual({**item, "reasons": 0}, {**old, "reasons": 0})
            item = look.item({**copy, "ended": marks}, now=NOW)
            self.assertIn("level_expired", [x["code"] for x in item["reasons"]])
        # A High that is only possible stays, in the storage too.
        self.rows.put(None, Row({**copy, "ended": marks}, NOW + 72 * HOUR))
        turn(self.rows, silent, NOW + 3 * HOUR)
        look.assert_stops(page(self.rows, NOW + 3 * HOUR), now=NOW + 3 * HOUR)
        # Not each band, a time that is not here yet or too old, or no mark at all.
        for odd in (
            marks[:2],
            [{**x, "ended": (NOW + HOUR).isoformat()} for x in marks],
            [{**x, "ended": (NOW - 73 * HOUR).isoformat()} for x in marks],
            [{**x, "center": "other"} for x in marks],
            [None, {}, {**mark, "band": "x"}, {**mark, "band": []}, 5],
            "x",
            {"x": 1},
        ):
            stored = needed({**copy, "ended": odd}, NOW, center=SAMPLE).copy
            self.assertEqual(stored["possible_high"], copy["possible_high"])
            for some in (stored, {**copy, "ended": odd}):
                item = look.item(some, now=NOW)
                codes = [x["code"] for x in item["reasons"]]
                self.assertIn("level_not_read", codes, odd)
                self.assertNotIn("level_expired", codes, odd)

    def test_a_band_with_no_rating_leaves_no_mark(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(1, 1, 0, 3), LOW_Q))
        turn(self.rows, Fake(TIMEOUT), NOW + 23 * HOUR)
        bands = [x["band"] for x in self.stored()["ended"] if x["zone"] == "zone-p"]
        self.assertEqual(bands, ["lower", "upper"])

    def test_an_old_row_gives_no_level_when_nobody_deletes_it(self):
        """The collector does not run. The page only reads."""
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q))
        before = self.rows.row
        look = base.NoAnswerLosesAHigh()
        self.assertEqual(look.item(page(self.rows, NOW), now=NOW)["rank"], 1)
        for hours in (7, 21.9, 22, 23, 47, 49, 500):
            now = NOW + hours * HOUR
            copy = page(self.rows, now)
            found = look.page(copy, now)
            self.assertEqual({x["rank"] for x in found["places"]}, {None}, hours)
            self.assertEqual({x["line"] and 1 for x in found["places"]}, {None}, hours)
            if hours >= 22:
                # Only the possible High of a clock that nobody has checked.
                self.assertEqual([x for x in feed.levels(copy, DAY) if x.zone], [], hours)
        self.assertEqual(self.rows.row, before)
        self.assertNotIn("remove", self.rows.done)

    def test_off_deletes_the_row_and_the_page_does_not_read_it(self):
        for off in (Settings(), Settings(avalanche_data=True), Settings(terrain_class=True)):
            rows = MemoryRows()
            turn(rows, Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q))
            rows.done.clear()
            self.assertIsNone(page(rows, setting=off))
            self.assertEqual(rows.done, [])
            self.assertIsNone(turn(rows, None, setting=off))
            self.assertEqual((rows.done, rows.row), (["clear"], None))


class NoCopyTakesAHigh(unittest.TestCase):
    def setUp(self):
        self.rows = MemoryRows()
        self.look = base.NoAnswerLosesAHigh()
        self.logs = self.enterContext(self.assertLogs("ski_planner", "INFO"))

    def low(self, now=NOW):
        """A good read: with it alone, both places have a rank."""
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q), now)
        self.assertEqual(self.look.item(page(self.rows, now), now=now)["rank"], 1)

    def assert_stops(self, now, msg=None):
        self.look.assert_stops(page(self.rows, now), msg, now)

    def test_a_high_stays_when_the_keep_time_is_over(self):
        at = NOW - 10 * HOUR
        times = {
            "published_time": (at - HOUR).isoformat(),
            "expires_time": (at + 40 * HOUR).isoformat(),
        }
        fake = Fake(layer(p=4, q=1), product(1, 1, 1, 4, **times), LOW_Q)
        turn(self.rows, fake, at, keep=6 * HOUR)
        for hours in range(1, 27):
            now = at + hours * HOUR
            copy = turn(self.rows, Fake(TIMEOUT), now, keep=6 * HOUR)
            self.look.assert_stops(copy, hours, now)
        self.assertEqual((copy["readings"], len(copy["held"])), ([], 1))

    def test_an_answer_that_was_not_stored(self):
        """The trap: 3 hours ago all was Low. Now the center says High, and the
        storage breaks off before the answer is in it. Then a restart."""
        self.low()
        now = NOW + 3 * HOUR
        high = Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q)
        self.rows.breaks = {"store"}
        with self.assertRaises(Broken):
            turn(self.rows, high, now)
        self.rows.breaks = set()
        self.assert_stops(now + OPEN_MAX + HOUR / 60, "the page, with no collector")
        restart = now + HOUR
        fake = Fake(layer(p=1, q=1), TIMEOUT, LOW_Q)
        turn(self.rows, fake, restart)
        self.assertEqual(fake.asked, [])  # not more often than each 3 hours
        self.assert_stops(restart, "after the restart")
        item = self.look.item(page(self.rows, restart), now=restart)
        self.assertIn("It may hold a High rating", item["not_placed"]["text"])
        # The next map can be read, but the zone gives no answer.
        now += 3 * HOUR
        turn(self.rows, fake, now)
        self.assertTrue(fake.asked)
        self.assert_stops(now, "the zone gives no answer")
        now += 3 * HOUR
        self.low(now)

    def test_a_stop_in_the_update_is_like_an_answer_that_was_not_stored(self):
        self.low()
        now = NOW + 3 * HOUR
        with (
            mock.patch.object(center_feed, "update", side_effect=self.stops_in_it),
            self.assertRaises(KeyboardInterrupt),
        ):
            turn(self.rows, Fake(layer(p=4, q=1)), now)
        self.assert_stops(now + HOUR)

    @staticmethod
    def stops_in_it(setting, fetcher, *more):
        fetcher.get_json("https://example.org/SAMPLE")
        raise KeyboardInterrupt

    def test_the_page_does_not_stop_for_each_normal_update(self):
        self.low()
        now = NOW + 3 * HOUR
        self.rows.put(row := self.rows.read(), replace(row, open_since=now))
        self.assertEqual(self.look.item(page(self.rows, now + HOUR / 60), now=now)["rank"], 1)
        self.assert_stops(now + OPEN_MAX + HOUR / 60)
        # K6: the clock of the page is behind. Two clocks may differ by a minute.
        for seconds in (1, 2, 60):
            at = now - timedelta(seconds=seconds)
            self.assertEqual(self.look.item(page(self.rows, at), now=at)["rank"], 1, seconds)
        self.assert_stops(now - timedelta(seconds=61))
        # The collector itself never takes an open update for a running one.
        turn(self.rows, Fake(TIMEOUT), now - timedelta(seconds=30))
        self.assert_stops(now - timedelta(seconds=30))

    def test_a_page_with_a_late_clock_still_has_the_levels(self):
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q))
        for seconds in (0, 2, 60):
            at = NOW - timedelta(seconds=seconds)
            self.assertEqual(self.look.item(page(self.rows, at), now=at)["rank"], 1, seconds)
        self.assert_stops(NOW - timedelta(seconds=61))

    def test_no_request_when_the_row_can_not_be_marked(self):
        self.low()
        self.rows.breaks = {"open"}
        fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        with self.assertRaises(Broken):
            turn(self.rows, fake, NOW + 3 * HOUR)
        self.assertEqual(fake.asked, [])

    def test_a_row_that_nobody_can_read(self):
        self.low()
        good = json.loads(self.rows.row[0])
        reading = good["readings"][0]
        bad = [None, [], "x", {}, {**good, "schema": 2}, {**good, "readings": {}}]
        bad += [{**good, "readings": [good["readings"][1], x]} for x in (None, {}, "High")]
        bad += [{**good, "held": x} for x in ("x", [{}], [{**reading, "ratings": None}])]
        bad += [{**good, "possible_high": x} for x in (1, [None], [{"zone": "zone-p"}])]
        for change in (
            {"issued": "x"},
            {"expires": None},
            {"link": 5},
            {"map_danger": "4"},
            {"map_danger": True},
            {"ratings": {**reading["ratings"], "upper": {"danger": 1, "rating": "High"}}},
            {"ratings": {**reading["ratings"], "upper": {"danger": True, "rating": "Low"}}},
            {"zone": "x" * 1000},
            {"zone": "zone\0"},
            {"link": "https://example.org/\0"},
        ):
            bad.append({**good, "readings": [{**reading, **change}, good["readings"][1]]})
        for number, data in enumerate(bad):
            self.rows.row = (json.dumps(data), NOW + 48 * HOUR, None)
            self.assert_stops(NOW, number)
            turn(self.rows, Fake(TIMEOUT), NOW + HOUR)
            self.assert_stops(NOW + HOUR, number)

    def test_a_row_that_nobody_can_read_also_ends(self):
        """Else each view would find a new possible High in it, with no end."""
        self.low()
        good = json.loads(self.rows.row[0])
        end = NOW + 48 * HOUR
        for number, data in enumerate((None, {**good, "schema": 2}, {**good, "readings": [{}]})):
            self.rows.row = (json.dumps(data), end, None)
            self.assert_stops(end, number)
            after = end + HOUR / 60
            copy = page(self.rows, after)
            self.assertIsNone(copy, number)
            found = self.look.page(copy, after)
            self.assertEqual({x["rank"] for x in found["places"]}, {None}, number)
            turn(self.rows, None, after, wanted=())
            self.assertIsNone(self.rows.row, number)

    def test_a_possible_high_with_a_time_that_is_not_here_yet(self):
        turn(self.rows, Fake(layer(p=4, q=1), TIMEOUT, LOW_Q))
        data = json.loads(self.rows.row[0])
        data["possible_high"][0]["read_at"] = "9999-12-31T23:59:59+00:00"
        self.rows.row = (json.dumps(data), NOW + 72 * HOUR, None)
        self.assert_stops(NOW)
        turn(self.rows, Fake(None), NOW + HOUR)
        self.assertLessEqual(self.rows.row[1], NOW + 73 * HOUR)

    # N4
    def test_one_turn_with_a_late_clock_changes_nothing(self):
        silent = Fake(layer(p=1, q=1), TIMEOUT, LOW_Q)
        seen = NOW + 3 * HOUR
        for hours in (-120, -24 * 400, -1):
            self.rows = MemoryRows()
            self.low(NOW)
            # A High that only the map shows: it has no issue time, only the one of
            # the read.
            turn(self.rows, Fake(layer(p=4, q=1), TIMEOUT, LOW_Q), seen)
            before = self.rows.row
            # With no fetcher, a request would be an error.
            turn(self.rows, None, seen + hours * HOUR)
            data = json.loads(self.rows.row[0])
            data.pop("ahead_since")
            self.assertEqual((data, *self.rows.row[1:]), (json.loads(before[0]), *before[1:]))
            self.assert_stops(seen, hours)
            # The clock is right again. The map is lower now, but the zone is silent.
            now = seen + 3 * HOUR
            turn(self.rows, silent, now)
            self.assertNotIn("ahead_since", self.rows.row[0])
            self.assert_stops(now, hours)

    def test_a_late_clock_and_an_update_that_broke_off(self):
        self.low(NOW)
        self.rows.breaks = {"store"}
        with self.assertRaises(Broken):
            turn(self.rows, Fake(layer(p=4, q=1), TIMEOUT, LOW_Q), NOW + 3 * HOUR)
        self.rows.breaks = set()
        since = self.rows.row[2]
        self.assertEqual(since, NOW + 3 * HOUR)
        data = json.loads(self.rows.row[0])
        for tried_at in (data["tried_at"], None):
            self.rows.row = (json.dumps({**data, "tried_at": tried_at}), *self.rows.row[1:])
            turn(self.rows, None, NOW - 120 * HOUR)
            self.assertEqual(self.rows.row[2], since)
            self.assert_stops(NOW + 4 * HOUR)

    def test_one_turn_with_an_early_clock_does_not_stop_the_store_for_good(self):
        for hours in (120, 24 * 400):
            self.rows = MemoryRows()
            self.low()
            turn(self.rows, Fake(TIMEOUT), NOW + hours * HOUR)
            # The clock is right again. Each turn waits, and the page has no rank.
            for later in (1, 2, 3.9):
                turn(self.rows, None, NOW + later * HOUR)
                self.assert_stops(NOW + later * HOUR, (hours, later))
            # After 3 hours it reads again, and one whole answer ends the stop.
            self.low(NOW + 4 * HOUR)
            self.assertNotIn("ahead_since", self.rows.row[0])
            found = self.look.page(page(self.rows, NOW + 4 * HOUR), NOW + 4 * HOUR)
            self.assertIn(1, {x["rank"] for x in found["places"]}, hours)

    def test_an_early_clock_makes_no_old_rating_younger(self):
        """One turn is 3.5 hours early. The center does not answer after that."""
        early, silent = NOW + 3.5 * HOUR, Fake(TIMEOUT)
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q), early)
        ranked, asked = [], []
        for hours in range(1, 12):
            now = NOW + hours * HOUR
            silent.asked.clear()
            turn(self.rows, silent, now)
            asked += [hours] if silent.asked else []
            for minutes in (0, 29, 59):
                at = now + minutes * HOUR / 60
                found = self.look.page(page(self.rows, at), at)
                ranked += (
                    [hours + minutes / 60] if {x["rank"] for x in found["places"]} != {None} else []
                )
        # It waits from hour 1 on. The read was before that, so it counts to hour 7.
        self.assertTrue(ranked)
        self.assertLessEqual(max(ranked), 7)
        self.assertEqual(asked[0], 4)

    def test_a_read_that_is_still_to_come_gives_no_level(self):
        """Also in a row that waits. The check of the clock would hide it in the page."""
        self.low()
        ahead = {"tried_at": (NOW + 3 * HOUR).isoformat()}
        copy = {**json.loads(self.rows.row[0]), "ahead_since": NOW.isoformat()}
        copy["readings"] = [{**x, "read_at": ahead["tried_at"]} for x in copy["readings"]]
        found = needed({**copy, **ahead}, NOW + HOUR, center=SAMPLE).copy
        self.assertEqual(found["readings"], [])
        self.assertTrue(found["possible_high"])
        # Once it is no longer ahead, the read counts from the time of the wait.
        found = needed({**copy, **ahead}, NOW + 4 * HOUR, center=SAMPLE).copy
        self.assertEqual({x["read_at"] for x in found["readings"]}, {NOW.isoformat()})

    def test_the_wait_ends_with_each_wrong_time_in_the_row(self):
        for since in (None, 5, "x", "9999-12-31T23:59:59+00:00"):
            self.rows = MemoryRows()
            turn(self.rows, Fake(TIMEOUT), NOW + 120 * HOUR)
            data = {**json.loads(self.rows.row[0]), "ahead_since": since}
            self.rows.row = (json.dumps(data), *self.rows.row[1:])
            turn(self.rows, None, NOW)
            turn(self.rows, None, NOW + 2 * HOUR)
            self.low(NOW + 3 * HOUR)
            tried = json.loads(self.rows.row[0])["tried_at"]
            self.assertEqual(tried, (NOW + 3 * HOUR).isoformat(), since)

    def test_the_line_of_a_wait_says_no_level_and_no_place(self):
        turn(self.rows, Fake(layer(p=4, q=1), TIMEOUT, LOW_Q))
        self.logs.output.clear()
        turn(self.rows, None, NOW - 120 * HOUR)
        (line,) = self.logs.output
        self.assertIn("this turn waits", line)
        for word in ("High", "zone-p", "zone-q", SAMPLE.name):
            self.assertNotIn(word, line)

    def test_a_rating_needs_a_check_of_the_clock(self):
        """No check is no proof that the clock is right."""
        late = {"at": NOW.isoformat(), "seconds_off": 59 * 3600}
        good = right(NOW)
        wrong = [None, {}, [], "x", late, {**late, "seconds_off": -301}, {**good, "at": None}]
        wrong += [{**late, "seconds_off": 301}, {**good, "seconds_off": "0"}]
        wrong += [{**good, "seconds_off": x} for x in (None, 0.0, True)]
        wrong += [right(NOW - 7.1 * HOUR), right(NOW + HOUR), {"seconds_off": 0}]
        fine = [good, {**good, "seconds_off": 300}, {**good, "seconds_off": -300}]
        fine += [right(NOW - 7 * HOUR), right(NOW + HOUR / 60)]
        self.low()
        row = self.rows.row
        # With a mark, because 0.0 is equal to 0.
        for check, is_right in (*((x, False) for x in wrong), *((x, True) for x in fine)):
            data = {**json.loads(row[0]), "clock": check}
            self.rows.row = (json.dumps(data), *row[1:])
            found = self.look.page(page(self.rows), NOW)
            if is_right:
                self.assertIn(1, {x["rank"] for x in found["places"]}, check)
                continue
            self.assert_stops(NOW, check)
            self.assertEqual({x["line"] and 1 for x in found["places"]}, {None}, check)

    def test_a_wrong_clock_takes_no_high_away(self):
        turn(self.rows, Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q))
        before = self.look.item(page(self.rows), now=NOW)
        self.assertEqual(before["line"]["published"]["word"], "High")
        turn(self.rows, None, NOW, check={"at": NOW.isoformat(), "seconds_off": 3600})
        copy = page(self.rows)
        self.assertEqual(copy["readings"], [])
        self.assertEqual([x["zone"] for x in copy["held"]], ["zone-p"])
        self.assert_stops(NOW)

    def test_a_check_stays_in_the_row_until_it_is_old(self):
        self.low()
        # A new check is stored with no request, also when nothing else is new.
        later = {"at": (NOW + HOUR).isoformat(), "seconds_off": 3}
        turn(self.rows, None, NOW + HOUR, check=later)
        self.assertEqual(json.loads(self.rows.row[0])["clock"], later)
        # With nothing new at all, nothing is written.
        self.rows.done.clear()
        turn(self.rows, None, NOW + HOUR, check=None)
        self.assertEqual(self.rows.done, ["read"])
        # The turns after it, and a restart, have no new one.
        for hours, is_right in ((4, True), (7, True), (8, True), (8.1, False), (10, False)):
            now, times = NOW + hours * HOUR, {"expires_time": (NOW + 40 * HOUR).isoformat()}
            fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1, **times), LOW_Q)
            turn(self.rows, fake, now, check=None)
            self.assertEqual(json.loads(self.rows.row[0])["clock"], later, hours)
            found = self.look.page(page(self.rows, now), now)
            self.assertEqual(1 in {x["rank"] for x in found["places"]}, is_right, hours)

    def test_the_newer_check_stays(self):
        """Two collectors. The one with the older check does not put it over the newer one."""
        minute = HOUR / 60
        good, bad = right(NOW), {"at": (NOW + 30 * minute).isoformat(), "seconds_off": 900}
        for first, second, now, stays in (
            (bad, good, NOW + HOUR, bad),
            (good, bad, NOW + HOUR, bad),
            (bad, None, NOW + HOUR, bad),
            # The one in the row is of a clock that was early.
            (bad, good, NOW + 28 * minute, good),
            (bad, good, NOW + 29 * minute, bad),
        ):
            self.rows = MemoryRows()
            self.low()
            turn(self.rows, None, NOW + HOUR, check=first)
            turn(self.rows, None, now, check=second)
            self.assertEqual(json.loads(self.rows.row[0])["clock"], stays, (first, second, now))

    # K4
    def test_a_row_that_is_gone_can_have_held_a_high(self):
        now = NOW + 3 * HOUR
        silent = Fake(layer(p=1, q=1), TIMEOUT, LOW_Q)

        def emptied():
            self.rows.row = None

        def off_and_on():
            turn(self.rows, None, NOW + HOUR, setting=Settings())

        def clock_jumps_with_no_answer():
            turn(self.rows, Fake(TIMEOUT), NOW + 120 * HOUR)

        def clock_jumps():
            turn(self.rows, silent, NOW + 120 * HOUR)

        for goes in (emptied, off_and_on, clock_jumps_with_no_answer, clock_jumps):
            self.rows = MemoryRows()
            turn(self.rows, Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q))
            goes()
            silent.asked.clear()
            at = now
            if goes in (clock_jumps, clock_jumps_with_no_answer):  # N4: it waits first
                turn(self.rows, None, now)
                self.assert_stops(now, goes.__name__)
                at = now + 3 * HOUR
            turn(self.rows, silent, at)
            self.assertTrue(silent.asked, goes.__name__)
            self.assert_stops(at, goes.__name__)
            self.low(at + 3 * HOUR)

    def test_the_first_start_waits_for_each_zone(self):
        turn(self.rows, Fake(layer(p=1, q=1), TIMEOUT, LOW_Q))
        self.assert_stops(NOW)
        self.low(NOW + 3 * HOUR)
        # With no place there is nothing to wait for, and nothing to store.
        rows = MemoryRows()
        turn(rows, None, wanted=())
        self.assertIsNone(rows.row)

    def test_a_high_that_ends_by_its_age_gets_a_line_in_the_log(self):
        turn(self.rows, Fake(layer(p=4, q=1), TIMEOUT, LOW_Q))
        for hours in (24, 48, 72):
            turn(self.rows, Fake(TIMEOUT), NOW + hours * HOUR)
            self.assertNotIn("ended by age", " ".join(self.logs.output), hours)
        turn(self.rows, Fake(TIMEOUT), NOW + 73 * HOUR)
        (line,) = [x for x in self.logs.output if "ended by age" in x]
        self.assertIn("1 entries ended by age", line)
        for word in ("High", "zone-p", "zone-q", SAMPLE.name):
            self.assertNotIn(word, " ".join(self.logs.output))
        # No level is left, so there is no rank without the High.
        found = self.look.page(page(self.rows, NOW + 73 * HOUR), NOW + 73 * HOUR)
        self.assertEqual({x["rank"] for x in found["places"]}, {None})


class RandomWithTheStore(base.RandomAnswers):
    """The random answers of the reader, but each update goes through the storage
    with a restart after it. One in ten is not stored."""

    SEEDS = (5, 6, 7)

    def test_no_high_is_lost_and_no_level_is_lower(self):
        self.pages = self.stops = self.ranks = self.broken = 0
        with (
            self.assertLogs("ski_planner"),
            mock.patch.object(base, "update", self.through_the_store),
        ):
            for seed in self.SEEDS:
                rng, self.chance = random.Random(seed), random.Random(seed)
                for number in range(self.RUNS):
                    self.run_one(rng, (seed, number))
        self.assertGreater(self.pages, 3000)
        self.assertGreater(self.ranks, 100)
        self.assertGreater(self.broken, 30)

    def through_the_store(self, fake, copy=None, wanted=PQ, now=NOW):
        if copy is None:
            self.rows = MemoryRows()
        self.rows.breaks = {"store"} if self.chance.random() < 0.1 else set()
        self.rows.done.clear()
        try:
            turn(self.rows, fake, now, wanted=wanted)
        except Broken:
            self.broken += 1
        self.rows.breaks = set()
        # What a collector finds that starts now.
        with mock.patch.object(forecast_store, "OPEN_MAX", timedelta(microseconds=-1)):
            return page(self.rows, now)


if __name__ == "__main__":
    unittest.main()
