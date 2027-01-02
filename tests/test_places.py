"""The backcountry places: the list, their weather, and the drives."""

import json
import logging
import re
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import places_sample as sample
from fakes import ROOT, FakeFetcher

from ski_planner import __main__ as main
from ski_planner import (
    config,
    open_meteo,
    place_page,
    place_past,
    place_weather,
    places,
    poc,
    register,
    rules,
    skiday,
    snotel,
    units,
)
from ski_planner.fetch import SourceError
from ski_planner.router import RouterError
from ski_planner.web import api

NOW, DAY = sample.NOW, sample.DAY
EXAMPLE = sample.EXAMPLE.read_text("utf-8")
ONE = {
    "id": "a-place",
    "name": "A Place",
    "lat": 47.123456,
    "lon": -121.654321,
    "height_ft": 6001,
    "center": "nwac",
    "routes": [
        {
            "id": "a-route",
            "name": "A Route",
            "trailhead": {"name": "A Trailhead", "lat": 47.2, "lon": -121.7},
            "source_confidence": "low",
            "sources": [
                {"title": "A Page", "url": "https://example.org/a", "read_on": "2026-12-31"}
            ],
        }
    ],
}


def listing(*rows):
    return json.dumps({"schema": 1, "places": rows or [ONE]})


def route(**change):
    return {**ONE, "routes": [{**ONE["routes"][0], **change}]}


def of(data, place_id):
    return next(p for p in data["places"] if p["id"] == place_id)


def strings(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)
    elif isinstance(value, str):
        yield value


class List(unittest.TestCase):
    def test_the_example_is_good_and_in_the_order_of_names(self):
        found = places.parse(EXAMPLE)
        self.assertEqual([p.name for p in found], sorted(p.name for p in found))
        self.assertGreaterEqual(len(found), 3)

    def refused(self, row, text):
        with self.assertRaises(places.PlaceError) as e:
            places.parse(listing(row))
        self.assertEqual(str(e.exception), text)

    def test_each_wrong_field_is_refused_without_its_value(self):
        for name, value, code in (
            ("id", "A Secret", "wrong_id"),
            ("name", " Secret", "wrong_name"),
            ("lat", 12.3456, "wrong_point"),
            ("lon", float("nan"), "wrong_point"),
            ("height_ft", 60010, "wrong_height"),
            ("height_ft", True, "wrong_height"),
            ("center", "secret", "unknown_center"),
            ("center", ["nwac"], "unknown_center"),
            ("station", "1; x", "wrong_station"),
            ("routes", [], "wrong_number_of_routes"),
            ("area", "", "wrong_area"),
            ("area", "x" * 81, "wrong_area"),
            ("area", ["Secret"], "wrong_area"),
            ("danger", "secret", "wrong_fields"),
        ):
            with self.subTest(name, value=value):
                self.refused({**ONE, name: value}, f"place 1: {code}")

    def test_each_wrong_field_of_a_route_is_refused(self):
        head = ONE["routes"][0]["trailhead"]
        closure = {"name": "Road", "from": "11-01", "until": "06-15", "url": "https://example.org"}
        source = ONE["routes"][0]["sources"][0]
        band = {"band": "near_treeline", "low_ft": 5000, "high_ft": 6000}
        for name, value, code in (
            ("trailhead", {"name": "Secret"}, "wrong_trailhead"),
            ("trailhead", {**head, "lat": 1}, "wrong_trailhead"),
            ("winter_access", {"open": True}, "wrong_winter_access_fields"),
            ("winter_access", {"plowed": "yes"}, "wrong_plowed"),
            ("winter_access", {"parking": {**head, "lon": 1}}, "wrong_parking"),
            ("winter_access", {"closures": [{**closure, "from": "02-30"}]}, "wrong_closure"),
            ("winter_access", {"closures": [{**closure, "until": "June"}]}, "wrong_closure"),
            ("elevation_bands", [{**band, "low_ft": 6000}], "wrong_elevation_band"),
            ("elevation_bands", [{**band, "band": "alpine"}], "wrong_elevation_band"),
            ("elevation_bands", [band, band], "wrong_elevation_band"),
            ("aspects", ["up"], "wrong_aspect"),
            ("aspects", ["N", "N"], "wrong_aspect"),
            ("hazards", "Secret", "wrong_hazard"),
            ("hazards", ["x" * 401], "wrong_hazard"),
            ("hazards", ["A line\nand one more"], "wrong_hazard"),
            ("source_confidence", "sure", "wrong_source_confidence"),
            ("sources", [], "wrong_source"),
            ("sources", [{**source, "url": "http://example.org"}], "wrong_source"),
            ("sources", [{**source, "url": "javascript:alert(1)"}], "wrong_source"),
            ("sources", [{**source, "url": "https://a@example.org"}], "wrong_source"),
            ("sources", [{**source, "read_on": "2026-13-01"}], "wrong_source"),
            ("sources", [{**source, "published": "2024-13"}], "wrong_source"),
            ("sources", [{**source, "opened": "no"}], "wrong_source"),
            ("trailhead", {**head, "stand_in": ""}, "wrong_trailhead"),
            ("distance", 12, "wrong_distance"),
            ("season", "x" * 401, "wrong_season"),
            ("sources_disagree", "Secret", "wrong_sources_disagree"),
            ("climb_measured_ft", 0, "wrong_climb_measured_ft"),
            ("climb_measured_ft", True, "wrong_climb_measured_ft"),
            ("climb_measured_ft", 2950.5, "wrong_climb_measured_ft"),
            ("climb_published_ft", "2950", "wrong_climb_published_ft"),
            ("climb_published_ft", 14_501, "wrong_climb_published_ft"),
            ("miles_up", 0, "wrong_miles_up"),
            ("miles_up", 51, "wrong_miles_up"),
            ("good_for", 3, "wrong_good_for"),
            ("terrain_class", "simple", "wrong_terrain_class"),
            ("terrain_class", {"class": "simple"}, "wrong_terrain_class"),
            ("terrain_class", {"class": "easy", "from": "published"}, "wrong_terrain_class"),
            ("terrain_class", {"class": "simple", "from": "me"}, "wrong_terrain_class"),
            ("ates_class", "secret", "wrong_route_fields"),
            ("rank", 1, "wrong_route_fields"),
        ):
            with self.subTest(name, value=value):
                self.refused(route(**{name: value}), f"place 1: route 1: {code}")

    def test_a_note_that_sounds_safe_is_refused(self):
        for text in (
            "Safe in the trees",
            "a safer line",
            "Usually stable",
            "Low risk",
            "no hazards",
        ):
            with self.subTest(text):
                self.refused(route(hazards=[text]), "place 1: route 1: word_sounds_safe")
                access = {"text": text}
                self.refused(route(winter_access=access), "place 1: route 1: word_sounds_safe")
        places.parse(listing(route(hazards=["Unstable snow after wind"])))

    def test_a_route_needs_only_five_fields(self):
        found = places.parse(listing())[0].routes[0]
        self.assertEqual((found.hazards, found.aspects, found.elevation_bands), ((), (), ()))
        self.assertIsNone(found.winter_access.plowed)

    def test_a_route_can_have_no_known_start_but_never_leave_it_out(self):
        self.assertIsNone(places.parse(listing(route(trailhead=None)))[0].routes[0].trailhead)
        bare = {k: v for k, v in ONE["routes"][0].items() if k != "trailhead"}
        self.refused({**ONE, "routes": [bare]}, "place 1: route 1: wrong_route_fields")
        closure = {"name": "Road", "from": "11-01", "until": "06-15", "url": "https://example.org"}
        row = route(trailhead=None, winter_access={"closures": [closure]})
        self.refused(row, "place 1: route 1: wrong_closure")

    def test_a_note_of_the_details_that_sounds_safe_is_refused(self):
        for name in (*places.DETAILS, "sources_disagree"):
            value = "Safe in fog" if name in places.DETAILS else ["Safe in fog"]
            with self.subTest(name):
                self.refused(route(**{name: value}), "place 1: route 1: word_sounds_safe")

    def test_a_place_with_no_center_links_to_none(self):
        for center, words in (
            ("none", "No avalanche center publishes a forecast"),
            ("not_known", "We do not know"),
        ):
            listed = places.parse(listing({**ONE, "center": center}))
            found = place_weather.results(listed, {"a-place": []}, {}, NOW)["places"][0]
            with self.subTest(center):
                self.assertIsNone(found["avalanche_center"])
                self.assertEqual(found["avalanche_forecast"], center)
                self.assertTrue(found["avalanche_text"].startswith(words))
        listed = places.parse(listing())
        found = place_weather.results(listed, {"a-place": []}, {}, NOW)["places"][0]
        self.assertEqual(found["avalanche_forecast"], "published")
        self.assertIn(found["avalanche_center"]["name"], found["avalanche_text"])

    def test_a_list_that_is_no_list_is_refused(self):
        many = listing(*({**ONE, "id": f"p-{n}"} for n in range(places.MAX_PLACES + 1)))
        twice = {**ONE, "routes": ONE["routes"] * 2}
        for text, code in (
            ("{secret", "not_json"),
            ("[]", "wrong_top_level"),
            ('{"schema": 2, "places": []}', "other_schema"),
            ('{"schema": 1, "places": []}', "wrong_number_of_places"),
            (many, "wrong_number_of_places"),
            (listing(ONE, ONE), "two_places_have_the_same_id"),
            (listing(twice), "place 1: two_routes_have_the_same_id"),
        ):
            with self.subTest(code), self.assertRaises(places.PlaceError) as e:
                places.parse(text)
            self.assertEqual(str(e.exception), code)

    def test_a_center_is_a_plain_https_link(self):
        for center in places.AVALANCHE_CENTERS.values():
            self.assertTrue(center.url.startswith("https://"))
            self.assertNotIn(urlsplit(center.url).hostname, poc.HOSTS)


class Requests(unittest.TestCase):
    def setUp(self):
        self.listed = places.parse(listing())
        self.fetcher = FakeFetcher(sample.answers)
        place_weather.read_forecasts(self.fetcher, self.listed, NOW)

    def test_only_rounded_points_leave_and_no_name(self):
        sent = " ".join(self.fetcher.urls)
        for private in (
            "47.12345",
            "121.6543",
            "1829",
            "6001",
            "Place",
            "a-place",
            "47.2",
            "121.7",
        ):
            self.assertNotIn(private, sent)
        query = parse_qs(urlsplit(self.fetcher.urls[1]).query)
        self.assertEqual(
            (query["latitude"], query["longitude"], query["elevation"]),
            (["47.12"], ["-121.65"], ["1850"]),
        )

    def test_the_links_in_the_file_carry_the_rounded_point_too(self):
        found = place_weather.read_forecasts(self.fetcher, self.listed, NOW)
        data = place_weather.results(self.listed, found, {}, NOW)
        for url in data["places"][0]["model_urls"].values():
            self.assertIn("latitude=47.12&longitude=-121.65&", url)

    def test_one_request_for_each_model_and_only_to_open_meteo(self):
        voting = [m for m in open_meteo.MODELS if m.center in rules.CENTERS]
        self.assertEqual(len(self.fetcher.urls), 2 * len(voting))
        self.assertEqual({urlsplit(u).hostname for u in self.fetcher.urls}, {open_meteo.HOST})

    def test_the_calls_stay_far_below_the_limit(self):
        """Open-Meteo counts each place, and more than 10 values or 14 days as
        more calls. It permits 600 a minute and 10,000 a day."""
        self.assertEqual(len(place_weather.HOURLY), 11)
        days = place_weather.FORECAST_DAYS + place_weather.PAST_DAYS
        voting = [m for m in open_meteo.MODELS if m.center in rules.CENTERS]
        weight = len(place_weather.HOURLY) / 10 * max(1, days / 14)
        a_read = len(voting) * (places.MAX_PLACES * weight + 1)
        past = places.MAX_PLACES * (place_past.PAST_DAYS + 1) / 14  # one time a day
        reads = timedelta(days=1) / place_weather.MIN_INTERVAL
        # Each model for each resort, NBM and its days for the score too.
        resorts = 170
        # The pause puts the two reads in different minutes.
        self.assertGreater(place_weather.PAUSE, timedelta(minutes=1))
        self.assertLess(max(a_read, past, resorts), 510)
        a_day = a_read * reads + past + resorts * (timedelta(days=1) / config.MIN_INTERVAL)
        self.assertLess(a_day, 8300)


class Weather(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sample.data()

    def changed(self, change, only=None):
        def answers(url):
            parts = urlsplit(url)
            if parts.hostname != open_meteo.HOST or parts.path.startswith("/data/"):
                return sample.answers(url)
            name = parse_qs(parts.query)["models"][0]
            return sample.forecast(name, 4, change if only in (None, name) else lambda p, h, r: r)

        return sample.data(answers)

    def test_the_snow_is_the_snow_of_a_resort_at_the_same_point(self):
        """The same answers through open_meteo.read give the same votes."""
        listed = places.parse(EXAMPLE)
        entry = register.load().resorts[0]
        resorts = tuple(replace(entry, id=p.id) for p in listed)
        compared = set()
        for model in open_meteo.MODELS:
            if model.center not in rules.CENTERS:
                continue
            found = open_meteo.read(FakeFetcher(sample.answers), model, resorts, NOW)
            self.assertTrue(found)
            for fact in found:
                days = {d["date"]: d for d in of(self.data, fact.resort_id)["days"]}
                vote = days.get(fact.ski_day.isoformat(), {"before": {"votes": {}}})
                vote = vote["before"]["votes"].get(fact.center)
                if vote and vote["model"] == fact.model:
                    self.assertEqual(vote["snow_in"], float(units.snow_in(fact.value)))
                    compared.add((fact.center, fact.ski_day, fact.resort_id))
        self.assertEqual({c for c, _, _ in compared}, set(rules.CENTERS))
        self.assertGreater(len(compared), 60)

    def test_the_days_are_the_days_of_the_resort_page(self):
        want = [d.isoformat() for d in skiday.days_to_call(NOW)[: poc.DAYS]]
        for place in self.data["places"]:
            self.assertEqual([d["date"] for d in place["days"]], want)

    def test_low_and_high_are_the_centers_that_are_furthest_apart(self):
        for place in self.data["places"]:
            for day in place["days"]:
                votes = [v["snow_in"] for v in day["before"]["votes"].values() if v]
                snow = day["before"]["snow_in"]
                self.assertEqual(
                    (snow["low"], snow["high"], snow["centers"]),
                    (min(votes), max(votes), len(votes)),
                )
                self.assertLessEqual(snow["low"], snow["median"])
                self.assertLessEqual(snow["median"], snow["high"])

    def test_a_value_says_how_many_centers_have_it(self):
        day = self.data["places"][0]["days"][0]["before"]
        self.assertEqual(day["snow_in"]["centers"], 5)
        self.assertEqual(day["wind_at_height_mph"]["centers"], 4)  # not ECMWF
        self.assertEqual(day["freezing_level_low_ft"]["centers"], 2)  # NOAA and DWD

    def test_a_model_past_its_end_gives_no_vote(self):
        last = self.data["places"][0]["days"][-1]["before"]["votes"]
        self.assertIsNone(last["dwd"])  # 168 hours
        self.assertIsNone(last["ukmo"])
        self.assertIsNotNone(last["ecmwf"])

    def test_the_outside_hours_are_7_to_17_in_the_mountains(self):
        day = self.data["places"][0]["days"][1]["outside"]
        self.assertEqual((day["from"], day["to"]), ("2027-01-01T15:00:00Z", "2027-01-02T01:00:00Z"))

    def test_one_missing_hour_is_no_value_and_never_zero(self):
        gap = 24 * 5 + 20  # 2026-12-31 20:00 UTC, in the 24 hours before 1 January
        data = self.changed(lambda p, h, r: {**r, "precipitation": None} if h == gap else r)
        day = data["places"][0]["days"][1]["before"]
        self.assertIsNone(day["snow_in"])
        self.assertEqual(set(day["votes"].values()), {None})
        self.assertIsNotNone(day["wind_mph"])

    def test_a_number_out_of_range_is_no_value(self):
        data = self.changed(lambda p, h, r: {**r, "wind_speed_10m": 9999})
        self.assertIsNone(data["places"][0]["days"][0]["before"]["wind_mph"])

    def test_the_last_days(self):
        recent = of(self.data, "mount-st-helens")["recent"]
        self.assertEqual(
            [d["date"] for d in recent["days"]], ["2026-12-28", "2026-12-29", "2026-12-30"]
        )
        self.assertEqual(recent["days"][0]["from"], recent["all"]["from"])
        self.assertEqual(recent["days"][-1]["to"], recent["all"]["to"])
        # The station gains 0.8 in of water a day: 20.32 mm is 20.32 cm of snow.
        self.assertEqual([d["station_snow_in"] for d in recent["days"]], [8.0, 8.0, 8.0])
        self.assertIsNone(of(self.data, "tumalo-mountain")["recent"]["days"][0]["station_snow_in"])

    def test_the_last_days_are_whole_also_before_the_morning(self):
        early = datetime(2026, 12, 31, 14, 30, tzinfo=UTC)  # 06:30 in the mountains
        begin = skiday.window(place_weather.recent_days(early)[0])[0]
        first = early.replace(hour=0, minute=0) - timedelta(days=place_weather.PAST_DAYS)
        self.assertGreaterEqual(begin, first)

    def test_a_change_of_temperature_is_a_difference(self):
        warmer = self.changed(lambda p, h, r: {**r, "temperature_2m": -20 + h / 24})
        found = warmer["places"][0]["recent"]["temp_change_f"]
        self.assertEqual((found["median"], found["centers"]), (4, 5))  # 2 C

    def test_the_hours(self):
        hourly = self.data["places"][0]["hourly"]
        for name in (
            "snow_sum_in",
            "temp_f",
            "wind_mph",
            "wind_at_height_mph",
            "freezing_level_ft",
        ):
            self.assertEqual(len(hourly[name]), 72)
        self.assertEqual(hourly["snow_sum_in"], sorted(hourly["snow_sum_in"]))

    def test_the_wind_at_a_height(self):
        levels = [(1400.0, 20.0), (3000.0, 60.0), (5500.0, 100.0)]
        for height, want in ((500, 20), (1400, 20), (2200, 40), (3000, 60), (5500, 100)):
            self.assertAlmostEqual(place_weather.wind_at(height, levels), want)
        self.assertIsNone(place_weather.wind_at(5600, levels))
        self.assertIsNone(place_weather.wind_at(2200, [(1400.0, None), *levels[1:]]))

    def test_one_source_can_fail_alone(self):
        def answers(url):
            if "icon" in url or urlsplit(url).hostname == snotel.HOST:
                return SourceError("http_500")
            if "gfs" in url:
                return {"hourly": "no"}
            return sample.answers(url)

        with self.assertLogs(level=logging.WARNING) as logs:
            data = sample.data(answers)
        place = of(data, "mount-st-helens")
        self.assertIsNone(place["days"][0]["before"]["votes"]["dwd"])
        self.assertEqual(place["days"][0]["before"]["snow_in"]["centers"], 4)
        self.assertIsNone(place["recent"]["days"][0]["station_snow_in"])
        self.assertNotIn("helens", " ".join(logs.output).lower())


class WeatherOnly(unittest.TestCase):
    """Section 4.1.3, rules 6 and 7."""

    def setUp(self):
        self.files = {"weather": sample.data(), "drives": sample.drives()}

    def test_the_file_says_what_it_is(self):
        data = self.files["weather"]
        self.assertEqual(data["kind"], "weather_only")
        self.assertIn("nothing about avalanche danger", data["notice"][0])
        self.assertEqual(data["call"], "No call. Read the official forecast.")
        for place in data["places"]:
            linked = place["avalanche_center"] is not None
            self.assertEqual(linked, place["avalanche_forecast"] == "published")
            self.assertTrue(place["avalanche_text"])
            if linked:
                self.assertTrue(place["avalanche_center"]["url"].startswith("https://"))

    def test_the_file_repeats_each_route_of_the_list(self):
        given = {p["id"]: p for p in json.loads(EXAMPLE)["places"]}
        for place in self.files["weather"]["places"]:
            for found in place["routes"]:
                want = next(r for r in given[place["id"]]["routes"] if r["id"] == found["id"])
                lists = {key: [] for key in ("aspects", "hazards", "sources_disagree")}
                flow = dict.fromkeys(("climb", "miles_up", "terrain_class"))
                flow["sources_not_opened"] = sum(not s.get("opened", True) for s in want["sources"])
                want = {**lists, **dict.fromkeys(places.DETAILS), **flow, **want}
                want["elevation_bands"] = [
                    {"low_ft": None, "high_ft": None, **b} for b in want.get("elevation_bands", [])
                ]
                want["sources"] = [
                    {"published": None, "opened": True, **s} for s in want["sources"]
                ]

                def stop(value):
                    return None if value is None else {"stand_in": None, **value}

                empty = {"plowed": None, "text": None, "closures": [], "parking": None}
                access = {**empty, **want.get("winter_access", {})}
                want["winter_access"] = {**access, "parking": stop(access["parking"])}
                want["trailhead"] = stop(want["trailhead"])
                self.assertEqual(found, want)

    def test_there_is_no_rank_no_color_and_no_danger(self):
        banned = re.compile(r"rank|colou?r|class|danger|level$|score|pick|caution|rating|best")
        for name, data in self.files.items():
            keys = {s for s in strings(data) if re.fullmatch(r"[a-z_0-9]+", s)}
            with self.subTest(name):
                # The class of the terrain is a fact of the list, with who gave it.
                found = [k for k in keys - {"terrain_class"} if banned.search(k)]
                self.assertEqual(found, [])

    def test_no_word_sounds_safe(self):
        banned = re.compile(
            r"\b(un)?safe|\bstable|\bgood\b|\bgreen\b|low risk|go ahead", re.IGNORECASE
        )
        for data in self.files.values():
            self.assertEqual([s for s in strings(data) if banned.search(s)], [])

    def test_the_order_does_not_follow_the_weather(self):
        def turned(url):
            parts = urlsplit(url)
            if parts.hostname != open_meteo.HOST or parts.path.startswith("/data/"):
                return sample.answers(url)
            name = parse_qs(parts.query)["models"][0]
            return sample.forecast(name, 4)[::-1]

        want = [p["id"] for p in self.files["weather"]["places"]]
        self.assertEqual([p["id"] for p in sample.data(turned)["places"]], want)


class Step(unittest.TestCase):
    """The step of the collector."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.list = self.folder / "list.toml"
        self.list.write_text(listing(), encoding="utf-8")
        self.file = self.folder / place_weather.FILE
        self.waits = []
        self.newest = place_weather.Newest(self.waits.append)

    def update(self, answers=sample.answers, at=NOW, file=True):
        self.fetcher = FakeFetcher(answers)
        return self.newest.update(self.fetcher, self.list if file else None, self.folder, at)

    def test_off_is_the_default_and_leaves_no_file(self):
        self.assertIsNone(config.load({"RESULTS_DIR": str(self.folder)}).places_file)
        self.assertEqual(self.update(), "written")
        self.assertEqual(self.update(file=False), "off")
        self.assertFalse(self.file.exists())
        self.assertEqual(self.fetcher.urls, [])

    def test_it_reads_again_after_three_hours_or_with_a_new_list(self):
        self.assertEqual(self.update(), "written")
        self.assertEqual(self.update(at=NOW + timedelta(hours=1)), "kept")
        self.assertEqual(self.fetcher.urls, [])
        # It waits before a read only, not on each run.
        # The past days have a minute of their own.
        self.assertEqual(self.waits, [place_weather.PAUSE.total_seconds()] * 2)
        self.assertEqual(self.update(at=NOW + timedelta(hours=3)), "written")
        self.list.write_text(listing({**ONE, "name": "B Place"}), encoding="utf-8")
        self.assertEqual(self.update(at=NOW + timedelta(hours=4)), "written")

    def test_no_forecast_keeps_the_old_file_with_its_time(self):
        self.update()
        before = self.file.read_bytes()
        with self.assertLogs(level=logging.WARNING):
            later = self.update(lambda url: SourceError("http_500"), NOW + timedelta(hours=3))
        self.assertEqual((later, self.file.read_bytes()), ("no_forecast", before))
        self.assertEqual(self.update(at=NOW + timedelta(hours=4)), "written")

    def test_a_wrong_list_stops_nothing_and_names_nothing(self):
        self.list.write_text(listing({**ONE, "height_ft": "Secret"}), encoding="utf-8")
        with self.assertLogs(level=logging.ERROR) as logs:
            self.assertEqual(self.update(), "list_refused")
        self.assertIn("place 1: wrong_height", logs.output[0])
        self.assertNotIn("Secret", logs.output[0])
        self.list.unlink()
        with self.assertLogs(level=logging.ERROR) as logs:
            self.assertEqual(self.update(), "list_refused")
        self.assertNotIn(str(self.folder), logs.output[0])

    def test_an_error_of_the_code_logs_only_its_class(self):
        with (
            mock.patch.object(place_weather, "results", side_effect=ValueError("A Place")),
            self.assertLogs(level=logging.ERROR) as logs,
        ):
            self.assertEqual(self.update(), "failed")
        self.assertNotIn("A Place", logs.output[0])


class Command(unittest.TestCase):
    def test_poc_writes_the_places_only_with_the_setting(self):
        with tempfile.TemporaryDirectory() as name:
            env = {"RESULTS_DIR": name, "PLACES_FILE": ""}
            for file, want in (("", "off"), (str(sample.EXAMPLE), "written")):
                fetcher = FakeFetcher(sample.answers)
                with (
                    mock.patch.object(main, "Fetcher", return_value=fetcher),
                    mock.patch.object(main, "datetime", mock.Mock(now=lambda _: NOW)),
                    mock.patch.object(main.poc, "run", return_value={"votes": ["ecmwf"]}),
                    mock.patch.object(main.signal, "signal"),
                    mock.patch("builtins.print") as out,
                    mock.patch.object(place_weather, "PAUSE", timedelta(0)),
                ):
                    self.assertEqual(main.run_poc(config.load({**env, "PLACES_FILE": file})), 0)
                self.assertEqual(json.loads(out.call_args.args[0])["places"], want)
                self.assertEqual((Path(name) / place_weather.FILE).exists(), bool(file))
                said = json.loads(out.call_args.args[0])["requests"]
                self.assertEqual(said, dict(fetcher.requests))


class Page(unittest.TestCase):
    def setUp(self):
        self.listed = places.parse(EXAMPLE)
        self.heads = sample.ends()
        self.starts = [api.Start(47.0, -122.0, 180), api.Start(46.0, -122.0, 120)]
        self.closures = register.load().closures

    def ask(self, *minutes, day=DAY):
        self.router = sample.FakeRouter(zip(self.heads, minutes, strict=True))
        return place_page.drives(sample.data(), day, self.starts, self.router, self.closures)

    def test_the_drive_goes_to_the_trailhead_with_the_day_and_the_closures(self):
        self.ask(100, 100, 100)
        self.assertEqual({end for _, end, _, _ in self.router.asked}, set(self.heads))
        self.assertEqual({(day, c) for _, _, day, c in self.router.asked}, {(DAY, self.closures)})

    def test_the_minutes_of_another_person_are_not_shown(self):
        first, second = self.ask(160, 115, rules.NO_ROUTE)["drives"]
        self.assertEqual(
            first["minutes"],
            {
                "artist-point": {"from-heather-meadows": 160},
                "mount-st-helens": {"monitor-ridge": 115, "worm-flows": 115},
                "tumalo-mountain": {"from-dutchman-flat": None},
                "union-peak": {"winter-route": None},
            },
        )
        self.assertIsNone(second["minutes"])
        self.assertEqual(second["state"]["artist-point"]["from-heather-meadows"], "over_the_limit")
        self.assertEqual(second["state"]["mount-st-helens"]["worm-flows"], "close_to_the_limit")
        self.assertEqual(second["state"]["tumalo-mountain"]["from-dutchman-flat"], "no_route")

    def test_a_drive_that_nobody_knows(self):
        first = self.ask(RouterError("http_500"), 100, 100)["drives"][0]
        self.assertEqual(first["state"]["artist-point"]["from-heather-meadows"], rules.NOT_KNOWN)
        self.assertIsNone(first["minutes"]["artist-point"]["from-heather-meadows"])

    def test_two_routes_from_one_parking_lot_are_one_question(self):
        self.ask(100, 100, 100)
        self.assertEqual(len(self.router.asked), len(self.starts) * 3)

    def one_route(self, **change):
        """End, minutes and state of the first person for one changed route."""
        listed = places.parse(listing(route(**change)))
        data = place_weather.results(listed, {"a-place": []}, {}, NOW)
        self.router = sample.FakeRouter({(47.2, -121.7): 90})
        found = place_page.drives(data, DAY, self.starts, self.router, self.closures)
        first = found["drives"][0]
        return [v["a-place"]["a-route"] for v in (found["ends"], first["minutes"], first["state"])]

    def test_no_known_start_or_no_known_road_is_no_drive(self):
        for change in ({"trailhead": None}, {"winter_access": {"plowed": False}}):
            with self.subTest(change):
                end, minutes, state = self.one_route(**change)
                self.assertEqual(
                    end, {"name": None, "stand_in": None, "road_to_trailhead_closed": None}
                )
                self.assertEqual((minutes, state), (None, rules.NOT_KNOWN))
                self.assertEqual(self.router.asked, [])

    def test_a_point_that_stands_in_for_the_parking_says_so(self):
        head = {**ONE["routes"][0]["trailhead"], "stand_in": "The pass, near the parking"}
        end, minutes, _ = self.one_route(trailhead=head)
        self.assertEqual((end["stand_in"], minutes), ("The pass, near the parking", 90))

    def road(self, day, parking):
        """The answer for a route whose road is closed from November to May."""
        closure = {"name": "Road", "from": "11-01", "until": "05-15", "url": "https://example.org"}
        access = {"closures": [closure], **({"parking": parking} if parking else {})}
        listed = places.parse(listing(route(winter_access=access)))
        data = place_weather.results(listed, {"a-place": []}, {}, NOW)
        data["places"][0]["days"][0]["date"] = day.isoformat()
        self.router = sample.FakeRouter({(47.2, -121.7): 90, (47.1, -121.6): 60})
        found = place_page.drives(data, day, self.starts, self.router, self.closures)
        first = found["drives"][0]
        pick = [v["a-place"]["a-route"] for v in (found["ends"], first["minutes"], first["state"])]
        return pick

    def test_a_closed_road_sends_the_drive_to_the_winter_parking(self):
        parking = {"name": "A Sno-Park", "lat": 47.1, "lon": -121.6}
        end, minutes, _ = self.road(DAY, parking)
        self.assertEqual(
            end, {"name": "A Sno-Park", "stand_in": None, "road_to_trailhead_closed": True}
        )
        self.assertEqual(minutes, 60)
        end, minutes, _ = self.road(DAY.replace(month=7), parking)
        self.assertEqual(
            end, {"name": "A Trailhead", "stand_in": None, "road_to_trailhead_closed": False}
        )
        self.assertEqual(minutes, 90)

    def test_a_closed_road_with_no_parking_has_no_drive(self):
        end, minutes, state = self.road(DAY, None)
        self.assertEqual(end, {"name": None, "stand_in": None, "road_to_trailhead_closed": True})
        self.assertEqual((minutes, state), (None, "road_closed"))
        self.assertEqual(self.router.asked, [])

    def test_the_closed_passes_and_the_status_that_nobody_reads_yet(self):
        found = self.ask(100, 100, 100)
        self.assertIn("Chinook Pass, SR 410", [c["name"] for c in found["closed_passes"]])
        self.assertEqual(found["pass_status"], rules.NOT_KNOWN)

    def test_no_start_is_in_the_answer(self):
        self.assertNotIn("-122.0", json.dumps(self.ask(100, 100, 100)))

    def test_a_day_that_is_not_in_the_file(self):
        with self.assertRaisesRegex(api.BadRequest, "no_such_day"):
            self.ask(100, 100, 100, day=DAY + timedelta(days=30))

    def test_the_file_with_its_age(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            with self.assertRaises(api.NoResults):
                place_page.load(folder, NOW)
            poc.write(folder, sample.data(), place_weather.FILE)
            self.assertFalse(place_page.load(folder, NOW + timedelta(hours=23))["too_old"])
            self.assertTrue(place_page.load(folder, NOW + timedelta(hours=25))["too_old"])
            poc.write(folder, {**sample.data(), "schema": 99}, place_weather.FILE)
            with self.assertRaises(api.NoResults):
                place_page.load(folder, NOW)


class Samples(unittest.TestCase):
    def test_the_sample_files_are_marked_and_match_the_code(self):
        folder = ROOT / "examples"
        if not folder.is_dir():  # the image test puts it beside the tests
            folder = Path("/examples")
        for file, make in sample.FILES.items():
            with self.subTest(file):
                found = (folder / file).read_text("utf-8")
                self.assertEqual(found, sample.text(make()), "run tests/places_sample.py")
                self.assertEqual(json.loads(found), sample.marked(make()))
                self.assertTrue(json.loads(found)["sample"].startswith("Sample data."))


if __name__ == "__main__":
    unittest.main()
