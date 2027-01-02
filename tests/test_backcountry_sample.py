"""Setting, server and content of the invented backcountry days."""

import http.client
import json
import logging
import re
import tempfile
import threading
import unittest
import unittest.mock
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import backcountry_days as make

from ski_planner import __main__ as main
from ski_planner import config, register, skiday
from ski_planner.places import AVALANCHE_CENTERS
from ski_planner.web import backcountry_sample as sample

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
PAGE = "<html><head><title>Ski planner</title></head><body><div></div></body></html>"
LISTS = ("ranked", "high_or_extreme", "not_ranked")
NOW = datetime(2027, 2, 3, 20, 0, tzinfo=UTC)


def answer(now=NOW):
    return sample.SampleDays(lambda: now).get()


def days(now=NOW):
    return answer(now)["days"]


def each(day):
    return [x for key in LISTS for x in day[key]]


def strings(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)
    elif isinstance(value, str):
        yield value


class Setting(unittest.TestCase):
    def load(self, **env):
        with tempfile.TemporaryDirectory() as folder:
            return config.load({"RESULTS_DIR": folder, **env})

    def test_on_is_the_single_value_that_counts(self):
        self.assertFalse(self.load().backcountry_sample)
        for word in ("", "off", "On", "ON", "true", "1", " on"):
            with self.subTest(word):
                self.assertFalse(self.load(BACKCOUNTRY_SAMPLE=word).backcountry_sample)
        made = self.load(BACKCOUNTRY_SAMPLE="on")
        self.assertTrue(made.backcountry_sample)
        self.assertFalse(made.avalanche.on)

    def test_real_data_and_the_sample_exclude_each_other(self):
        real = {
            "AVALANCHE_ZONES": "First;Second",
            "AVALANCHE_DATA": "on",
            "TERRAIN_CLASS": "on",
            "PLACE_VOTES": "on",
            "DATABASE_URI": "postgresql://db.invalid/x",
            "PLACES_FILE": "/tmp/places.json",
        }
        for name, value in real.items():
            with self.subTest(name):
                self.load(**{name: value})  # fine without the sample
                with self.assertRaises(config.ConfigError) as stop:
                    self.load(BACKCOUNTRY_SAMPLE="on", **{name: value})
                self.assertIn(name, str(stop.exception))
                if value != "on":
                    self.assertNotIn(value, str(stop.exception))

    def test_settings_without_effect_are_no_obstacle(self):
        off = {
            "AVALANCHE_DATA": "off",
            "TERRAIN_CLASS": "",
            "PLACE_VOTES": "no",
            "DATABASE_URI": "",
        }
        self.assertTrue(self.load(BACKCOUNTRY_SAMPLE="on", **off).backcountry_sample)

    def test_serve_gives_code_2(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {"RESULTS_DIR": folder, "BACKCOUNTRY_SAMPLE": "on", "PLACE_VOTES": "on"}
            fixed = unittest.mock.patch.dict("os.environ", env, clear=True)
            with fixed, unittest.mock.patch("sys.stderr"):
                self.assertEqual(main.main(["serve"]), 2)


class Site(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "next").mkdir()
        (self.folder / "next" / "index.html").write_text(PAGE)

    def ask(self, paths, **env):
        env = {"RESULTS_DIR": str(self.folder), "ASSETS_DIR": str(self.folder), **env}
        made = main.make_server(config.load(env), ("127.0.0.1", 0))
        thread = threading.Thread(target=made.serve_forever, args=(0.02,))
        thread.start()
        try:
            found = []
            for path in paths:
                c = http.client.HTTPConnection(*made.server_address[:2], timeout=10)
                c.request("GET", path)
                answer = c.getresponse()
                found.append((answer.status, answer.read()))
                c.close()
            return found
        finally:
            made.shutdown()
            thread.join()
            made.server_close()

    def test_without_the_setting_nothing_changes(self):
        page, index, asked, other = self.ask(
            ["/next/", "/next/index.html", sample.PATH, "/api/unknown"]
        )
        self.assertEqual(page, (200, PAGE.encode()))
        self.assertEqual(index, page)
        self.assertEqual(asked, other)
        self.assertEqual(asked[0], 404)

    def test_with_the_setting_one_tag_and_one_address_are_new(self):
        for more in ({}, {"PREVIEW_DIR": str(EXAMPLES)}):
            with self.subTest(more):
                paths = ["/next/", "/next/index.html", "/", "/api/places", "/api/results"]
                off = self.ask(paths, **more)
                on = self.ask([*paths, sample.PATH], BACKCOUNTRY_SAMPLE="on", **more)
                for at in (0, 1):
                    self.assertEqual(on[at][1].count(sample.MARK), 1)
                    self.assertEqual(on[at][1].replace(sample.MARK, b""), off[at][1])
                self.assertEqual(on[2:4], off[2:4])
                # The days stay out of the other answers.
                self.assertNotIn(b"Sample Meadow", b"".join(body for _, body in on[:5]))
                status, body = on[5]
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["sample"], "Sample data, not real conditions")


class TheDays(unittest.TestCase):
    def test_file_and_script_agree(self):
        self.assertEqual(sample.FILE.read_text(encoding="utf-8"), make.text())

    def test_only_invented_names(self):
        text = sample.FILE.read_text(encoding="utf-8")
        for resort in register.load().resorts:
            self.assertNotIn(resort.name, text)
        for center in AVALANCHE_CENTERS.values():
            self.assertNotIn(center.name, text)
            self.assertNotIn(urlsplit(center.url).hostname, text)
        made = answer()
        for x in [*made["places"], *made["starts"]]:
            self.assertTrue(x["name"].startswith("Sample "))
        for x in made["places"]:
            self.assertTrue(x["area"].startswith("Sample "))
        for day in made["days"]:
            for x in each(day):
                self.assertTrue(x["name"].startswith("Sample "))
                credits = [*(x["published"] or {"credits": []})["credits"]]
                for c in [*credits, *(x["high"] or {"sources": []})["sources"]]:
                    self.assertEqual(c["center"], "Sample Avalanche Center")
                    self.assertTrue(c["zone"].startswith("Sample "))
        links = set(re.findall(r"https?://[^/\"]+", text))
        self.assertEqual(links, {"https://example.org"})

    def test_all_points_are_in_the_open_sea(self):
        """Nobody can take an invented start for a real one."""
        made = answer()
        starts = [r["trailhead"] for x in made["places"] for r in x["routes"]]
        for p in [*made["starts"], *starts]:
            self.assertTrue(43 < p["lat"] < 47 and -151 < p["lon"] < -147, p)

    def test_inches_feet_and_mph(self):
        for text in strings(answer()):
            self.assertIsNone(re.search(r"\d\s?(cm|mm|m|km|km/h)\b|°\s?C\b", text), text)
            self.assertIsNone(re.search(r"(?i)\bsafe", text), text)
        units = {c["unit"] for d in days() for x in each(d) for c in x["cautions"]}
        self.assertLessEqual(units, {"in", "mph", "degrees", ""})

    def test_five_days_cover_the_approved_pictures(self):
        one, two, three, four, five = days()
        self.assertEqual([x["rank"] for x in one["ranked"]], [1, 1, 3, 4, 4, 4])
        self.assertEqual([x["place"] for x in each(one) if x["incomplete"]], ["ridge"])
        self.assertEqual({x["sources_not_read"]["count"] for x in each(one)}, {0, 1, 2, 3})
        self.assertTrue(two["ranked"])
        high = {x["place"] for x in each(two) if x["published"] and x["published"]["danger"] >= 4}
        self.assertEqual(high, {"peak", "glacier"})
        for day in (three, four):
            self.assertEqual(day["call"]["text"], "No call for this day")
            self.assertEqual(day["ranked"], [])
        self.assertEqual([x["place"] for x in each(three) if x["high"]], ["meadow"])
        self.assertTrue(all(x["incomplete"] or x["published"]["danger"] >= 4 for x in each(four)))
        self.assertEqual([x["rank"] for x in five["ranked"]], [1, 1, 1, 4, 4, 4, 7])
        self.assertTrue(any(x["no_caution"] and not x["cautions"] for x in five["ranked"]))
        words = {x["published"]["word"] for d in days() for x in each(d) if x["published"]}
        self.assertEqual(words, {"Low", "Moderate", "Considerable", "High", "Extreme"})
        texts = {x["published"]["bands_text"] for d in days() for x in each(d) if x["published"]}
        self.assertEqual(texts, {"Highest level of the zone, all elevations"})

    def test_gaps_give_no_level(self):
        gaps = [x for day in days() for x in each(day) if x["incomplete"]]
        self.assertTrue(gaps)
        for x in gaps:
            for key in ("published", "terrain", "rank"):
                self.assertIsNone(x[key])
            self.assertEqual(x["high_may_apply"], "A High may apply here too. We cannot tell.")

    def test_each_place_is_in_each_day_and_has_its_drives(self):
        made = answer()
        ids = [x["id"] for x in made["places"]]
        for day in made["days"]:
            self.assertCountEqual([x["place"] for x in each(day)], ids)
        for start in made["starts"]:
            found = made["drives"][start["id"]]
            for x in made["places"]:
                self.assertCountEqual(found[x["id"]], [r["id"] for r in x["routes"]])

    def test_the_weather_fits_the_days(self):
        """The same five dates as the lists, the past before them, and one story: the upper
        number of the cautions is the highest forecast of the Weather tab."""
        for now in (NOW, NOW.replace(hour=9), datetime(2027, 3, 13, 20, tzinfo=UTC)):
            made = answer(now)
            dates = [d["ski_day"] for d in made["days"]]
            local = now.astimezone(skiday.MOUNTAIN_TIME).date()
            for x in made["places"]:
                self.assertEqual([d["date"] for d in x["five_days"]], dates)
                before = [date.fromisoformat(d["date"]) for d in x["past"]["days"]]
                self.assertEqual(len(before), 21)
                self.assertEqual(before, [before[0] + timedelta(days=n) for n in range(21)])
                self.assertLess(before[-1], local)
                for lists, day in zip(made["days"], x["five_days"], strict=True):
                    item = next(y for y in each(lists) if y["place"] == x["id"])
                    self.assertAlmostEqual(
                        item["new_snow"]["value"], day["fresh_snow_in"]["high"], delta=0.11
                    )

    def test_each_kind_of_day_has_a_route_and_each_gap_is_there(self):
        made = answer()
        routes = [r for x in made["places"] for r in x["routes"]]
        classes = {(r["terrain_class"] or {"class": None})["class"] for r in routes}
        self.assertEqual(classes, {"simple", "challenging", "complex", None})
        climbs = [r["climb"]["ft"] for r in routes if r["climb"]]
        self.assertLess(len(climbs), len(routes))
        self.assertTrue(min(climbs) <= 1500 and max(climbs) >= 3000)
        self.assertTrue(any(r["sources_not_opened"] for r in routes))
        for x in made["places"]:
            self.assertIsNone(x["five_days"][4]["forecasts"]["canada"])
            self.assertIn(None, [d["snow_in"] for d in x["past"]["days"]])

    def test_day_one_is_ahead_at_any_hour(self):
        for hour in range(0, 48, 5):
            now = NOW + timedelta(hours=hour)
            found = days(now)
            self.assertEqual(
                [date.fromisoformat(d["ski_day"]) for d in found], skiday.days_to_call(now)[:5]
            )
            for day in found:
                self.assertGreater(datetime.fromisoformat(day["good_until"]), now)
                for x in each(day):
                    for key in ("remove_after", "remove_rank_after"):
                        if x[key]:
                            self.assertGreater(datetime.fromisoformat(x[key]), now)

    def test_no_reading_is_still_to_come(self):
        """Also not on day five, at midnight, or when the clocks change."""

        def times(value, key):
            if isinstance(value, list):
                return [x for v in value for x in times(v, key)]
            if not isinstance(value, dict):
                return []
            own = [datetime.fromisoformat(value[key])] if value.get(key) else []
            return own + [x for v in value.values() for x in times(v, key)]

        for start in (
            NOW,
            datetime(2027, 3, 13, 0, 0, tzinfo=UTC),
            datetime(2027, 1, 1, tzinfo=UTC),
        ):
            for hours in range(48):
                now = start + timedelta(hours=hours, minutes=7 * hours % 60)
                for day in days(now):
                    read, issued = times(day, "read_at"), times(day, "issued_at")
                    self.assertTrue(read and issued)
                    for at in (*read, *issued):
                        self.assertLess(timedelta(0), now - at)
                        self.assertLess(now - at, timedelta(hours=4))
                    self.assertLess(max(issued), min(read))

    def test_six_in_the_evening_stays_six(self):
        for now in (
            NOW,
            datetime(2027, 3, 13, 20, 0, tzinfo=UTC),
            datetime(2027, 7, 1, tzinfo=UTC),
        ):
            for day in days(now):
                end = datetime.fromisoformat(day["good_until"]).astimezone(skiday.MOUNTAIN_TIME)
                self.assertEqual((end.hour, end.date().isoformat()), (18, day["ski_day"]))


if __name__ == "__main__":
    unittest.main()
