"""The page from the database: the last good results stay, and ready means that
there are some."""

import http.client
import json
import logging
import os
import signal
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from fakes import MemoryStore

from ski_planner import __main__ as main
from ski_planner import config, place_weather
from ski_planner.web import api, stored

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "results.json"
OLD = "2026-12-30T22:57:00Z"
NEW = "2026-12-31T04:57:00Z"


def run_of(at):
    return json.loads(EXAMPLE.read_text()) | {"run_at": at}


class Database:
    """Answers as newest_page does."""

    def __init__(self):
        self.rows, self.error, self.asked = [], None, []

    def read(self, after):
        self.asked.append(after)
        if self.error:
            raise self.error
        newer = [r for r in self.rows if after is None or r["run_at"] > after]
        return max(newer, key=lambda r: r["run_at"], default=None)


class Results(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.results = stored.StoredResults(self.db.read)

    def test_no_row_is_no_result(self):
        self.results.refresh()
        with self.assertRaises(api.NoResults):
            self.results.get()

    def test_the_last_good_results_stay_while_a_new_read_runs(self):
        self.db.rows.append(run_of(OLD))
        self.results.refresh()
        self.results.refresh()  # the collector has nothing new yet
        self.assertEqual(self.results.get()["run_at"], OLD)
        self.db.rows.append(run_of(NEW))
        self.results.refresh()
        self.assertEqual(self.results.get()["run_at"], NEW)
        self.assertEqual(self.db.asked, [None, OLD, OLD])

    def test_a_lost_database_and_a_bad_row_change_nothing(self):
        self.db.rows.append(run_of(OLD))
        self.results.refresh()
        self.db.error = OSError("host db.example is away")
        with self.assertLogs("ski_planner.web", "INFO") as said:
            self.results.refresh()
            self.results.refresh()
            self.db.error = None
            self.db.rows.append({"run_at": NEW, "schema": 1})
            self.results.refresh()
            self.assertEqual(self.results.get()["run_at"], OLD)
            self.db.rows[-1] = run_of(NEW)
            self.results.refresh()
        self.assertEqual(self.results.get()["run_at"], NEW)
        self.assertEqual(len(said.output), 2)  # it stopped, and it came back
        self.assertNotIn("db.example", " ".join(said.output))

    def test_a_visitor_does_not_wait_for_a_slow_database(self):
        self.db.rows.append(run_of(OLD))
        self.results.refresh()
        go, asked = threading.Event(), threading.Event()

        def slow(after):
            asked.set()
            go.wait(10)

        self.results._read = slow
        thread = threading.Thread(target=self.results.refresh)
        thread.start()
        self.assertTrue(asked.wait(5))
        self.assertEqual(self.results.get()["run_at"], OLD)
        go.set()
        thread.join()


class Places(unittest.TestCase):
    def setUp(self):
        self.answer = None
        self.asked = []
        self.places = stored.StoredPlaces(self.read)

    def read(self, have):
        self.asked.append(have)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def after(self, answer):
        self.answer = answer
        self.places.refresh()
        return self.places.get()

    def test_new_places_stay_until_there_are_newer_ones(self):
        self.assertEqual(self.after({"run_at": OLD, "places": [1]})["places"], [1])
        self.assertEqual(self.after(None)["places"], [1])
        with self.assertLogs("ski_planner.web", "WARNING") as said:
            self.assertEqual(self.after(OSError("host db.example"))["places"], [1])
        self.assertNotIn("db.example", said.output[0])
        self.assertEqual(self.after({"run_at": NEW, "places": [2]})["places"], [2])
        self.assertEqual(self.asked, [None, OLD, OLD, OLD])

    def test_a_list_that_is_off_leaves_the_memory(self):
        self.after({"run_at": OLD, "places": ["A Place"]})
        with self.assertRaises(api.NoResults) as none:
            self.after({})
        self.assertEqual(str(none.exception), "no_places")
        self.assertNotIn("A Place", str(vars(self.places)))
        # On again, with the same time: the reader asks for all of it.
        self.after({"run_at": OLD, "places": [1]})
        self.assertEqual(self.asked, [None, OLD, None])

    def test_the_places_follow_their_setting(self):
        with tempfile.TemporaryDirectory() as name:
            file, store = Path(name) / "places.json", MemoryStore()
            off = config.load({"RESULTS_DIR": name})
            on = config.load({"RESULTS_DIR": name, "PLACES_FILE": "/private/list.json"})
            file.write_text('{"run_at": "x"}', encoding="utf-8")
            main.store_places(store, on)
            self.assertEqual(store.places, {"run_at": "x"})
            file.unlink()  # a new pod with no forecast yet
            main.store_places(store, on)
            self.assertEqual(store.places, {"run_at": "x"})
            file.write_text('{"run_at": "x"}', encoding="utf-8")  # a file that stayed
            main.store_places(store, off)
            self.assertIsNone(store.places)


class StopsAfterThePage(MemoryStore):
    """A real SIGTERM, soon after the page is stored."""

    def save_page(self, data):
        super().save_page(data)
        threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGTERM)).start()


class Order(unittest.TestCase):
    """The resorts are stored before the pause of the places."""

    def run_poc(self, store, folder, pause, read):
        file = folder / "list.json"
        file.write_text("{}", encoding="utf-8")

        def collect(*_):
            (folder / "results.json").write_text(json.dumps(run_of(NEW)), encoding="utf-8")
            return {"votes": ["ecmwf"]}

        old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
        env = {
            "RESULTS_DIR": str(folder),
            "PLACES_FILE": str(file),
            "DATABASE_URI": "postgresql://x",
        }
        try:
            with (
                mock.patch.object(main, "open_store", return_value=store),
                mock.patch.object(main.forecast_loop, "turn"),
                mock.patch.object(main.poc, "run", side_effect=collect),
                mock.patch.object(main.commands, "run_all"),
                mock.patch.object(place_weather, "PAUSE", pause),
                mock.patch.object(place_weather.places, "load", return_value=()),
                mock.patch.object(place_weather, "read_forecasts", side_effect=read) as asked,
                mock.patch.object(place_weather, "read_stations", return_value={}),
                mock.patch.object(place_weather, "results", return_value={"run_at": NEW}),
                mock.patch("builtins.print") as out,
            ):
                code = main.run_poc(config.load(env))
        finally:
            for s, handler in old.items():
                signal.signal(s, handler)
        return code, json.loads(out.call_args.args[0]), asked

    def test_the_page_is_stored_before_the_places_are_read(self):
        store, seen = MemoryStore(), []

        def read(*_):
            seen.append((len(store.pages), store.places))
            return {"a": 1}

        with tempfile.TemporaryDirectory() as name:
            code, said, _ = self.run_poc(store, Path(name), timedelta(0), read)
        self.assertEqual((code, said["places"], said["database"]), (0, "written", "stored"))
        self.assertEqual(seen, [(1, None)])
        self.assertEqual((len(store.pages), store.places), (1, {"run_at": NEW}))

    def test_a_stop_in_the_pause_ends_the_run_with_the_page_stored(self):
        """The pause has its real length here."""
        store, began = StopsAfterThePage(), time.monotonic()
        with tempfile.TemporaryDirectory() as name:
            code, said, asked = self.run_poc(store, Path(name), place_weather.PAUSE, None)
        self.assertLess(time.monotonic() - began, 25)
        self.assertEqual((code, said["places"], said["database"]), (0, "stopped", "stored"))
        asked.assert_not_called()
        self.assertEqual((len(store.pages), store.places), (1, None))

    def store_run(self, store):
        with tempfile.TemporaryDirectory() as name:
            (Path(name) / "results.json").write_text(json.dumps(run_of(NEW)), encoding="utf-8")
            settings = config.load({"RESULTS_DIR": name, "DATABASE_URI": "postgresql://x"})
            with (
                mock.patch.object(main, "open_store", return_value=store),
                mock.patch.object(main.commands, "run_all") as rest,
                self.assertLogs("ski_planner", "ERROR") as log,
            ):
                said = main.store_run(settings, (), None, None, datetime.now(UTC))
        return said, rest, " ".join(log.output)

    def test_a_failed_migration_still_stores_the_page_and_fails_the_run(self):
        store = MemoryStore()
        with mock.patch.object(store, "migrate", side_effect=RuntimeError("private")):
            said, rest, log = self.store_run(store)
        self.assertEqual((said, store.pages), ("failed", [run_of(NEW)]))
        rest.assert_not_called()
        self.assertIn("RuntimeError", log)
        self.assertNotIn("private", log)

    def test_a_failed_migration_and_no_table_for_the_page(self):
        store = MemoryStore()
        with (
            mock.patch.object(store, "migrate", side_effect=RuntimeError),
            mock.patch.object(store, "save_page", side_effect=LookupError),
        ):
            said, rest, log = self.store_run(store)
        self.assertEqual(said, "failed")
        rest.assert_not_called()
        self.assertIn("RuntimeError", log)
        self.assertIn("LookupError", log)

    def test_a_part_that_failed_is_tried_again_and_a_good_one_is_not(self):
        resorts = mock.Mock(side_effect=["failed", "stored"])
        listed = mock.Mock(side_effect=["failed", "stored"])
        todo = [resorts, listed]
        self.assertEqual(
            [main.store_parts(todo) for _ in range(4)], ["failed"] * 2 + ["stored"] * 2
        )
        self.assertEqual((resorts.call_count, listed.call_count), (2, 2))


class Site(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.env = {"RESULTS_DIR": folder.name, "ASSETS_DIR": folder.name}

    def test_a_database_changes_where_the_results_come_from(self):
        with_one = self.env | {"DATABASE_URI": "postgresql://x@127.0.0.1:1/x"}
        for env, kind in ((self.env, api.Results), (with_one, stored.StoredResults)):
            made = main.make_server(config.load(env), ("127.0.0.1", 0))
            self.addCleanup(made.server_close)
            self.assertIs(type(made.results), kind)

    def test_ready_and_healthy(self):
        made = main.make_server(config.load(self.env), ("127.0.0.1", 0))
        db = Database()
        made.results = stored.StoredResults(db.read)
        thread = threading.Thread(target=made.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(made.server_close)
        self.addCleanup(made.shutdown)

        def status(path):
            c = http.client.HTTPConnection(*made.server_address[:2], timeout=10)
            self.addCleanup(c.close)
            c.request("GET", path)
            return c.getresponse().status

        # A new pod with no results is healthy, and gets no visitor yet.
        self.assertEqual((status("/healthz"), status("/readyz")), (200, 503))
        db.rows.append(run_of(OLD))
        made.results.refresh()
        db.error = OSError()
        made.results.refresh()
        self.assertEqual((status("/healthz"), status("/readyz")), (200, 200))
        self.assertEqual(status("/api/results"), 200)


class StoreAgain(unittest.TestCase):
    """A database that fails is asked again before the next read of the sources."""

    def run_it(self, outcomes, until, stopped=False):
        stop = mock.Mock()
        stop.wait.return_value = stopped
        again = mock.Mock(side_effect=outcomes)
        return main.store_until(stop, until, again), again.call_count

    def test_until_it_works(self):
        later = datetime.now(UTC) + timedelta(hours=6)
        self.assertEqual(self.run_it(["failed", "failed", "stored"], later), ("stored", 3))
        self.assertEqual(self.run_it(["stored"], later), ("stored", 1))

    def test_not_after_a_stop_and_not_past_the_next_read(self):
        now = datetime.now(UTC)
        later = now + timedelta(hours=6)
        self.assertEqual(self.run_it(["failed"], later, stopped=True), ("failed", 1))
        self.assertEqual(self.run_it(["failed"], now), ("failed", 1))


if __name__ == "__main__":
    unittest.main()
