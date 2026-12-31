"""The preview site: samples only, a strip on each page, and off by default."""

import http.client
import json
import logging
import re
import tempfile
import threading
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import fakes  # noqa: F401

from ski_planner import __main__ as main
from ski_planner import config, register, skiday
from ski_planner.router import Router, RouterError
from ski_planner.web import api, preview

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
PLACES = register.load()
OLYMPIA = {"lat": 47.04, "lon": -122.9, "limit_min": 240}
ELSEWHERE = {"lat": 47.3, "lon": -121.9, "limit_min": 240}


def drives():
    return preview.SampleDrives(EXAMPLES / preview.DRIVES, PLACES.resorts)


class Samples(unittest.TestCase):
    def test_each_town_has_a_drive_to_each_resort(self):
        towns = json.loads((EXAMPLES / preview.DRIVES).read_text())["towns"]
        ids = {r.id for r in PLACES.resorts}
        self.assertGreater(len(towns), 20)
        for name, town in towns.items():
            self.assertEqual(set(town["minutes"]), ids, name)
            for minutes in town["minutes"].values():
                self.assertTrue(0 < minutes < 1200 and minutes % 5 == 0, name)

    def test_the_towns_are_the_ones_of_the_page(self):
        file = EXAMPLES.parent / "web" / "src" / "lib" / "towns.ts"
        if not file.is_file():
            self.skipTest("the image has no source of the page")
        row = re.compile(r'\["([^"]+)", ([-\d.]+), ([-\d.]+)\]')
        page = {n: (float(lat), float(lon)) for n, lat, lon in row.findall(file.read_text())}
        towns = json.loads((EXAMPLES / preview.DRIVES).read_text())["towns"]
        self.assertEqual({n: (t["lat"], t["lon"]) for n, t in towns.items()}, page)

    def test_a_town_has_its_sample(self):
        end = next((r.lat, r.lon) for r in PLACES.resorts if r.id == "white-pass")
        self.assertEqual(drives().drive((47.04, -122.9), end, None, ()), (165, None))

    def test_any_other_start_has_no_drive(self):
        end = (PLACES.resorts[0].lat, PLACES.resorts[0].lon)
        for start in ((47.3, -121.9), (47.05, -122.9)):
            with self.assertRaises(RouterError) as e:
                drives().drive(start, end, None, ())
            self.assertEqual(str(e.exception), preview.NO_DRIVE)

    def test_the_days_move_to_the_next_ski_day(self):
        for now in (
            datetime(2027, 3, 14, 20, tzinfo=UTC),  # the clock changes
            datetime(2027, 2, 27, 4, tzinfo=UTC),
        ):
            data = preview.SampleResults(EXAMPLES, lambda now=now: now).get()
            days = [date.fromisoformat(d["date"]) for d in data["days"]]
            self.assertEqual(days, skiday.days_to_call(now)[: len(days)])
            self.assertEqual(datetime.fromisoformat(data["run_at"]), now)

    def test_a_day_later_the_sample_is_not_old(self):
        at = [datetime(2027, 1, 10, 20, tzinfo=UTC)]
        results = preview.SampleResults(EXAMPLES, lambda: at[0])
        first = results.get()["days"][0]["date"]
        at[0] += timedelta(days=1)
        self.assertGreater(results.get()["days"][0]["date"], first)
        self.assertLess(api.age(results.get(), at[0]), api.OLD_AFTER)


class Settings(unittest.TestCase):
    def test_it_is_off_by_default(self):
        with tempfile.TemporaryDirectory() as folder:
            c = config.load({"RESULTS_DIR": folder})
            self.assertIsNone(c.preview_dir)
            made = main.make_server(c, ("127.0.0.1", 0))
            self.addCleanup(made.server_close)
            self.assertIsInstance(made.router, Router)
            self.assertIs(type(made.results), api.Results)
            self.assertNotIn(b"preview-strip", made.files["/"].body)

    def test_a_folder_with_no_sample_stops_it(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(config.ConfigError):
                config.load({"RESULTS_DIR": folder, "PREVIEW_DIR": folder})


class Site(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        assets = Path(folder.name)
        (assets / "next").mkdir()
        (assets / "next" / "index.html").write_text(
            "<html><head><title>Ski planner</title></head><body><div></div></body></html>"
        )
        env = {
            "RESULTS_DIR": folder.name,
            "ASSETS_DIR": folder.name,
            "PREVIEW_DIR": str(EXAMPLES),
            # A preview never asks a router, not even one that is named.
            "ROUTER_URL": "http://127.0.0.1:1/route",
        }
        self.server = main.make_server(config.load(env), ("127.0.0.1", 0))
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, body=None):
        c = http.client.HTTPConnection(*self.server.server_address[:2], timeout=10)
        self.addCleanup(c.close)
        kind = {"Content-Type": "application/json"} if body else {}
        c.request("POST" if body else "GET", path, body and json.dumps(body), kind)
        answer = c.getresponse()
        return answer.status, answer.read()

    def test_each_page_has_the_strip(self):
        for path in ("/", "/index.html", "/next/", "/next/index.html"):
            status, body = self.ask(path)
            self.assertEqual(status, 200)
            self.assertEqual(body.count(b"Preview of unreviewed work."), 1, path)
            self.assertIn(b"<title>PREVIEW: ", body)
            self.assertIn(b'href="/preview.css"', body)
        self.assertEqual(self.ask(preview.STYLE)[0], 200)

    def call(self, start):
        day = json.loads(self.ask("/api/results")[1])["days"][2]["date"]
        status, body = self.ask("/api/call", {"date": day, "starts": [start]})
        self.assertEqual(status, 200)
        return json.loads(body)["drives"][0]

    def test_a_call_from_a_town(self):
        self.assertEqual(self.call(OLYMPIA)["minutes"]["white-pass"], 165)

    def test_a_call_from_another_place_has_no_minutes(self):
        found = self.call(ELSEWHERE)
        self.assertEqual(set(found["minutes"].values()), {None})
        self.assertEqual(set(found["state"].values()), {"not_known"})


if __name__ == "__main__":
    unittest.main()
