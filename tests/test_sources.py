"""The readers of the outside sources, with frozen and with hostile answers."""

import io
import unittest
import urllib.error
from datetime import UTC, date, datetime, timedelta
from email.message import Message
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from fakes import FakeFetcher, station_fact

from ski_planner import open_meteo, register, skiday, snotel, snow
from ski_planner.fetch import Fetcher, SourceError, _KnownHosts

UTC = UTC
NOW = datetime(2026, 12, 30, 21, 37, tzinfo=UTC)  # 13:37 in the mountains
REGISTER = register.load()
MODEL = {m.name: m for m in open_meteo.MODELS}


def forecast(places, hours, start, water=1.0, temperature=-5.0, wind=20.0):
    """An answer of Open-Meteo with values for the first hours, then nulls."""
    total = (open_meteo.FORECAST_DAYS + open_meteo.PAST_DAYS) * 24
    first = int(datetime(2026, 12, 29, tzinfo=UTC).timestamp())
    times = [first + 3600 * n for n in range(total)]
    last = start.timestamp() + hours * 3600

    def column(value):
        return [value if t <= last else None for t in times]

    place = {
        "hourly_units": {
            "time": "unixtime",
            "precipitation": "mm",
            "temperature_2m": "°C",
            "wind_speed_10m": "km/h",
        },
        "hourly": {
            "time": times,
            "precipitation": column(water),
            "temperature_2m": column(temperature),
            "wind_speed_10m": column(wind),
        },
    }
    return [place] * places


def meta(start, hours):
    """The end in a real file is one step after the last value."""
    return {
        "last_run_initialisation_time": int(start.timestamp()),
        "data_end_time": int(start.timestamp()) + (hours + 1) * 3600,
    }


class OpenMeteo(unittest.TestCase):
    RUN = datetime(2026, 12, 30, 12, tzinfo=UTC)

    def read(self, name, hours, run=RUN, about=None, now=NOW, **more):
        about = meta(run, hours) if about is None else about

        def answer(url):
            if "meta.json" in url:
                return about
            return forecast(len(REGISTER.resorts), hours, run, **more)

        self.fetcher = FakeFetcher(answer)
        return open_meteo.read(self.fetcher, MODEL[name], REGISTER.resorts, now)

    def days(self, found):
        return sorted({f.ski_day.isoformat() for f in found})

    def test_one_fact_for_each_resort_and_day_that_the_model_reaches(self):
        """48 hours from 12:00 UTC end three hours before 07:00 on 1 January."""
        found = self.read("gem_hrdps_continental", 48)
        self.assertEqual(self.days(found), ["2026-12-31"])
        self.assertEqual(len(found), len(REGISTER.resorts))
        f = found[0]
        self.assertEqual((f.value, f.unit, f.center), (24.0, "cm", "canada"))
        self.assertEqual((f.source_time, f.source_time_basis), (self.RUN, "stated"))
        self.assertEqual(f.detail["water_mm"], 24.0)
        self.assertTrue(f.link.startswith("https://open-meteo.com/"))

    def test_the_84_hours_of_rrfs_end_on_2_january(self):
        self.assertEqual(self.days(self.read("ncep_rrfs_conus", 84))[-1], "2027-01-02")

    def test_a_model_never_gives_a_day_past_its_horizon(self):
        """The run has 180 hours, and the design uses 7 days of it."""
        self.assertEqual(self.days(self.read("icon_global", 180))[-1], "2027-01-05")

    def test_the_exact_edge_of_each_horizon(self):
        """The forecast goes on for one more day, so only the horizon can end
        the votes. The hours are written here again, to catch a wrong table."""
        horizons = {
            "ecmwf_ifs": 360,
            "ncep_rrfs_conus": 84,
            "gfs_global": 384,
            "gem_hrdps_continental": 48,
            "gem_global": 240,
            "icon_global": 168,
            "ukmo_global_deterministic_10km": 168,
            "ncep_nbm_conus": 264,
        }
        self.assertEqual(set(horizons), set(MODEL))
        hour = timedelta(hours=1)
        # ECMWF and GFS reach further than the 10 days shown, so ask for more.
        with (
            mock.patch.object(skiday, "DAYS_SHOWN", 20),
            mock.patch.object(open_meteo, "FORECAST_DAYS", 22),
        ):
            for name, hours in horizons.items():
                with self.subTest(name):
                    day = date(2026, 12, 31) + timedelta(days=hours // 24)
                    run = skiday.window(day)[1] - hours * hour
                    now = run + hour
                    found = self.read(name, hours + 24, run=run, now=now)
                    self.assertEqual(self.days(found)[-1], str(day))
                    found = self.read(name, hours + 25, run=run - hour, now=now)
                    self.assertEqual(self.days(found)[-1], str(day - timedelta(days=1)))

    SHORT_RUN = datetime(2026, 12, 30, 18, tzinfo=UTC)
    NIGHT = datetime(2026, 12, 31, 2, tzinfo=UTC)

    def test_a_short_run_keeps_its_votes_and_the_run_before_gives_the_rest(self):
        """ECMWF at 18 UTC ends after 144 hours, on 5 January at 18:00."""
        about = meta(self.SHORT_RUN, 144)
        found = self.read("ecmwf_ifs", 360, run=self.SHORT_RUN, about=about, now=self.NIGHT)
        self.assertEqual(len(found), 10 * len(REGISTER.resorts))
        runs = {f.ski_day.isoformat(): (f.source_time, f.source_time_basis) for f in found}
        own, before = (self.SHORT_RUN, "stated"), (self.RUN, "run_before")
        for day, run in runs.items():
            with self.subTest(day):
                self.assertEqual(run, own if day <= "2027-01-05" else before)

    def test_the_first_hour_after_a_run_is_of_the_run_before(self):
        end = skiday.window(date(2027, 1, 1))[1]
        for hours, basis in ((48, "stated"), (47, "run_before")):
            run = end - timedelta(hours=48)
            found = self.read("gfs_global", 384, run=run, about=meta(run, hours))
            day = {f.source_time_basis for f in found if f.ski_day == date(2027, 1, 1)}
            self.assertEqual(day, {basis})

    def test_the_horizon_counts_from_the_run_before(self):
        """ICON at 18 UTC ends after 120 hours. 7 days from 12 UTC end before
        07:00 on 6 January, and 7 days from 18 UTC end after it."""
        about = meta(self.SHORT_RUN, 120)
        found = self.read("icon_global", 174, run=self.SHORT_RUN, about=about, now=self.NIGHT)
        self.assertEqual(self.days(found)[-1], "2027-01-05")

    def test_a_run_before_that_is_too_old_gives_no_vote(self):
        run = datetime(2026, 12, 30, 6, tzinfo=UTC)  # 20 hours, and 26 for the one before
        found = self.read("ecmwf_ifs", 360, run=run, about=meta(run, 144), now=self.NIGHT)
        self.assertEqual(self.days(found)[-1], "2027-01-04")
        self.assertEqual({f.source_time_basis for f in found}, {"stated"})

    def test_a_short_run_file_that_is_old_does_not_count(self):
        run = self.NIGHT - timedelta(hours=24, minutes=1)
        with self.assertRaisesRegex(SourceError, "^run_time_not_known$"):
            self.read("ecmwf_ifs", 360, run=run, about=meta(run, 144), now=self.NIGHT)

    def test_the_snow_is_rounded_once(self):
        """4.946 is 4.9. By way of 4.95 it would be 5.0."""
        for water, shown in ((4.946, "4.9"), (4.95, "5.0"), (4.949, "4.9"), (0.15, "0.2")):
            with self.subTest(water):
                fact = self.read("gfs_global", 384, water=water / 24)[0]
                self.assertEqual(str(snow.shown(fact.value)), shown)

    def test_an_old_run_is_a_missing_vote(self):
        self.read("gfs_global", 384, run=NOW - timedelta(hours=24))
        with self.assertRaisesRegex(SourceError, "^old_run$"):
            self.read("gfs_global", 384, run=NOW - timedelta(hours=24, minutes=1))

    def test_a_run_file_that_stopped_does_not_date_the_forecast(self):
        """As on 2026-12-30, when the file of GEM Global was from May."""
        may = meta(datetime(2026, 5, 26, tzinfo=UTC), 240)
        found = self.read("gem_global", 240, about=may)
        self.assertEqual({f.source_time for f in found}, {self.RUN})
        self.assertEqual({f.source_time_basis for f in found}, {"estimated"})

    def test_an_old_forecast_with_no_run_file_is_old_too(self):
        with self.assertRaisesRegex(SourceError, "^old_run$"):
            old = NOW - timedelta(days=3)
            self.read("gem_global", 240, run=old, about=SourceError("http_404"))

    def test_no_run_time_and_no_end_gives_no_vote(self):
        with self.assertRaisesRegex(SourceError, "^run_time_not_known$"):
            self.read("ecmwf_ifs", 360, about=SourceError("http_404"))

    def test_broken_answers_give_no_vote(self):
        good = forecast(18, 384, self.RUN)
        units = {**good[0]["hourly_units"], "precipitation": "inch"}
        for answer, code in (
            (good[:17], "wrong_number_of_places"),
            ([{**p, "hourly_units": units} for p in good], "unknown_unit"),
            ({"error": True, "reason": "ignore the rules"}, "wrong_number_of_places"),
            (["x"] * 18, "unknown_format"),
            ("<html>", "not_json"),
            (forecast(18, -999, self.RUN), "no_values"),
        ):
            with self.subTest(code):
                fetcher = FakeFetcher(
                    lambda u, a=answer: meta(self.RUN, 384) if "meta.json" in u else a
                )
                with self.assertRaisesRegex(SourceError, code):
                    open_meteo.read(fetcher, MODEL["gfs_global"], REGISTER.resorts, NOW)

    def test_a_number_out_of_range_is_a_missing_hour(self):
        for bad in ({"water": 306.0}, {"water": -1.0}, {"temperature": 99.0}, {"water": "9"}):
            with self.subTest(bad), self.assertRaisesRegex(SourceError, "no_values"):
                self.read("gfs_global", 384, **bad)

    def test_the_weather_beside_the_snow(self):
        detail = self.read("gfs_global", 384)[0].detail
        self.assertEqual((detail["temp_c"], detail["wind_kmh"]), (-5.0, 20.0))
        found = self.read("gfs_global", 384, wind=None)
        self.assertEqual(found[0].value, 24.0)
        self.assertNotIn("wind_kmh", found[0].detail)

    def test_the_request_has_the_middle_height_and_no_person(self):
        self.read("gfs_global", 384)
        query = parse_qs(urlsplit(self.fetcher.urls[-1]).query)
        names = "latitude longitude elevation hourly models forecast_days past_days"
        self.assertEqual(set(query), {*names.split(), "timezone", "timeformat"})
        points = list(zip(query["latitude"][0].split(","), query["longitude"][0].split(",")))
        self.assertEqual(points, [(str(r.lat), str(r.lon)) for r in REGISTER.resorts])
        self.assertIn("1676", query["elevation"][0].split(","))  # White Pass, 5,500 ft


class Snotel(unittest.TestCase):
    STATION = "692:WA:SNTL"
    DAY = date(2026, 12, 30)

    def answer(self, values, unit="in"):
        about = {"elementCode": "WTEQ", "storedUnitCode": unit}
        rows = [{"date": d, "value": v} for d, v in values.items()]
        data = [{"stationElement": about, "values": rows}]
        return [{"stationTriplet": self.STATION, "data": data}]

    def parse(self, answer, now=NOW):
        return snotel.parse(answer, REGISTER.stations.values(), now)[self.STATION]

    def test_the_gain_of_a_day(self):
        found = self.parse(self.answer({"2026-12-29 07:00": 22.3, "2026-12-30 07:00": 22.9}))
        self.assertAlmostEqual(snotel.new_water(found, self.DAY), 15.24)

    def test_the_station_stays_on_standard_time_in_summer(self):
        """07:00 daylight time is 06:00 at the station."""
        now = datetime(2027, 3, 20, 20, tzinfo=UTC)
        answer = self.answer(
            {"2027-03-19 06:00": 30.0, "2027-03-20 06:00": 31.0, "2027-03-20 07:00": 39.0}
        )
        self.assertAlmostEqual(snotel.new_water(self.parse(answer, now), date(2027, 3, 20)), 25.4)

    def test_a_gap_of_three_hours_is_too_long(self):
        end = {"2026-12-30 07:00": 22.9}
        near = self.parse(self.answer({"2026-12-29 05:00": 22.3} | end))
        self.assertIsNotNone(snotel.new_water(near, self.DAY))
        far = self.parse(self.answer({"2026-12-29 04:00": 22.3} | end))
        self.assertIsNone(snotel.new_water(far, self.DAY))

    def test_the_readings_of_a_day_keep_their_own_time(self):
        found = self.parse(self.answer({"2026-12-29 07:00": 22.3, "2026-12-30 05:00": 22.9}))
        start, end = snotel.day_readings(found, self.DAY)
        self.assertEqual(start.source_time, datetime(2026, 12, 29, 15, tzinfo=UTC))
        self.assertEqual(end.source_time, datetime(2026, 12, 30, 13, tzinfo=UTC))

    def test_a_loss_is_no_new_water(self):
        found = self.parse(self.answer({"2026-12-29 07:00": 9.0, "2026-12-30 07:00": 8.0}))
        self.assertEqual(snotel.new_water(found, self.DAY), 0)

    def test_a_corrected_value_wins(self):
        start, end = skiday.window(self.DAY)
        found = [
            station_fact("s", start, 100, NOW),
            station_fact("s", end, 190, NOW),
            station_fact("s", end, 110, NOW + timedelta(hours=6)),
        ]
        self.assertEqual(snotel.new_water(found, self.DAY), 10)

    def test_broken_values_are_left_out(self):
        broken = {"2026-12-30 05:00": None, "2026-12-30 06:00": -99.9, "2026-12-30 07:00": "x"}
        self.assertEqual(self.parse(self.answer(broken)), [])
        with self.assertRaisesRegex(SourceError, "unknown_unit"):
            self.parse(self.answer({"2026-12-30 07:00": 1.0}, unit="mm"))
        for answer in ({"a": 1}, ["x"], None):
            with self.assertRaisesRegex(SourceError, "unknown_format"):
                self.parse(answer)

    def test_the_request(self):
        query = parse_qs(urlsplit(snotel.url(REGISTER.stations.values(), NOW)).query)
        self.assertEqual(query["endDate"], ["2026-12-30 13:00"])
        self.assertEqual(len(query["stationTriplets"][0].split(",")), 14)


class Terms(unittest.TestCase):
    def test_each_resort_is_link_only(self):
        """Until a note on its terms exists (section 4.1.2)."""
        entry = register.ResortEntry("x", "X", "WA", 47, -121, 1, 2, "https://x")
        self.assertEqual(entry.report, "link_only")
        self.assertEqual({r.report for r in REGISTER.resorts}, {"link_only"})


class Register(unittest.TestCase):
    def test_appendix_a(self):
        self.assertEqual(len(REGISTER.resorts), 18)
        self.assertEqual(sum(s.water for s in REGISTER.stations.values()), 13)
        for none in ("mt-bachelor", "49-degrees-north", "loup-loup", "anthony-lakes"):
            self.assertIsNone(REGISTER.score_station(none))
        self.assertEqual(REGISTER.score_station("white-pass"), "692:WA:SNTL")

    def test_closures_go_over_new_year(self):
        closed = {c.id: c for c in REGISTER.closures}["chinook-pass"]
        for day, answer in (("10-14", False), ("10-15", True), ("01-01", True), ("06-15", True)):
            self.assertEqual(closed.closed_on(date.fromisoformat("2027-" + day)), answer)
        self.assertFalse(closed.closed_on(date(2027, 6, 16)))


class Fetch(unittest.TestCase):
    ROBOTS, PAGE = "https://a.example/robots.txt", "https://a.example/p"

    def fetcher(self, answers, **more):
        """answers: for each URL a list of bytes, status codes or errors."""
        self.calls, self.slept = [], []
        clock = [0.0]

        def open_(request, timeout):
            self.calls.append(request)
            self.assertGreater(timeout, 0)
            answer = answers[request.full_url].pop(0)
            if isinstance(answer, int | tuple):
                code, after = answer if isinstance(answer, tuple) else (answer, None)
                headers = Message()
                if after:
                    headers["Retry-After"] = after
                raise urllib.error.HTTPError(request.full_url, code, "", headers, None)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)

        def sleep(s):
            self.slept.append(s)
            clock[0] += s

        more |= {"open_": open_, "sleep": sleep, "monotonic": lambda: clock[0]}
        return Fetcher({"a.example"}, "1.2", **more)

    def test_it_names_itself_and_reads_the_robots_file_one_time(self):
        f = self.fetcher({self.ROBOTS: [404], self.PAGE: [b"1", b"2"]})
        self.assertEqual((f.get(self.PAGE), f.get(self.PAGE)), (b"1", b"2"))
        self.assertEqual(len(self.calls), 3)
        for request in self.calls:
            self.assertRegex(request.get_header("User-agent"), r"^tnwks-ski-planner/1\.2 \(")
        self.assertEqual(self.slept, [1.0, 1.0])  # one request a second
        self.assertEqual(f.requests, {"a.example": 3})

    def test_the_robots_file_decides(self):
        f = self.fetcher({self.ROBOTS: [b"User-agent: *\nDisallow: /p"]})
        with self.assertRaisesRegex(SourceError, "robots_file_forbids"):
            f.get(self.PAGE)
        self.assertEqual(len(self.calls), 1)

    def test_a_crawl_delay_is_kept(self):
        robots = b"User-agent: *\nCrawl-delay: 10"
        f = self.fetcher({self.ROBOTS: [robots], self.PAGE: [b"1", b"2"]})
        f.get(self.PAGE)
        f.get(self.PAGE)
        self.assertEqual(self.slept[-1], 10)

    def test_a_robots_file_that_does_not_answer_keeps_us_out(self):
        f = self.fetcher({self.ROBOTS: [500, 500, 500]})
        with self.assertRaisesRegex(SourceError, "robots_file_not_readable"):
            f.get(self.PAGE)

    def test_a_documented_api_goes_by_its_terms(self):
        f = self.fetcher({self.PAGE: [b"1"]}, api_hosts={"a.example"})
        self.assertEqual(f.get(self.PAGE), b"1")

    def test_a_few_tries_and_then_a_missing_source(self):
        f = self.fetcher({self.ROBOTS: [404], self.PAGE: [503, TimeoutError(), 502]})
        with self.assertRaisesRegex(SourceError, "http_502"):
            f.get(self.PAGE)
        self.assertEqual(len(self.calls), 4)

    def test_no_second_try_when_the_source_says_no(self):
        for code in (400, 401, 403, 404):
            f = self.fetcher({self.ROBOTS: [404], self.PAGE: [code]})
            with self.assertRaisesRegex(SourceError, f"http_{code}"):
                f.get(self.PAGE)
            self.assertEqual(len(self.calls), 2)

    def test_retry_after(self):
        f = self.fetcher({self.ROBOTS: [404], self.PAGE: [(429, "30"), b"1"]})
        self.assertEqual(f.get(self.PAGE), b"1")
        self.assertIn(30, self.slept)
        f = self.fetcher({self.ROBOTS: [404], self.PAGE: [(429, "3600")]})
        with self.assertRaisesRegex(SourceError, "http_429"):
            f.get(self.PAGE)

    def test_only_known_hosts_with_https(self):
        f = self.fetcher({})
        for url in ("https://b.example/", "http://a.example/", "file:///etc/passwd"):
            with self.assertRaisesRegex(SourceError, "unknown_host"):
                f.get(url)
        self.assertEqual(self.calls, [])

    def test_a_redirect_to_another_host_is_refused(self):
        handler = _KnownHosts({"a.example"})
        for url in ("https://b.example/", "http://a.example/"):
            with self.assertRaisesRegex(SourceError, "redirect_to_unknown_host"):
                handler.redirect_request(None, None, 302, "", {}, url)


if __name__ == "__main__":
    unittest.main()
