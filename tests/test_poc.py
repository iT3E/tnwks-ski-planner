"""The poc command: from the sources to results.json."""

import json
import logging
import os
import stat
import tempfile
import unittest
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fakes import FakeFetcher

from ski_planner import config, open_meteo, poc, register, rules, skiday, snotel, units
from ski_planner.fetch import SourceError

NOW = datetime(2026, 12, 30, 21, 37, tzinfo=UTC)
REGISTER = register.load()
DATA = Path(__file__).resolve().parent / "data"
SNOW = {"white-pass": 9.0, "stevens-pass": 8.0}
REPORTS = {
    "agent-friendly/snow": "mt-bachelor-snow.txt",
    "agent-friendly/lifts": "mt-bachelor-lifts-at-night.txt",
    "mtspokane": "mt-spokane.html",
}


def sources(now=NOW, snow=SNOW, fail=(), wind=20.0, run=None, run_hours=400, reading="07:00"):
    """The outside world: one amount of water a day for each resort."""
    run = run or now - timedelta(hours=9)
    first = datetime(now.year, now.month, now.day, tzinfo=UTC) - timedelta(days=1)
    times = [int(first.timestamp()) + 3600 * n for n in range(13 * 24)]

    def place(resort):
        n = len(times)
        return {
            "hourly_units": {
                "precipitation": "mm",
                "temperature_2m": "°C",
                "wind_speed_10m": "km/h",
            },
            "hourly": {
                "time": times,
                "precipitation": [snow.get(resort.id, 0.0) / 24] * n,
                "temperature_2m": [-5.5] * n,
                "wind_speed_10m": [wind] * n,
            },
        }

    def station():
        about = {"elementCode": "WTEQ", "storedUnitCode": "in"}
        values = [
            {"date": "2026-12-29 07:00", "value": 22.3},
            {"date": "2026-12-30 " + reading, "value": 22.9},
        ]
        data = [{"stationElement": about, "values": values}]
        return [{"stationTriplet": "692:WA:SNTL", "data": data}]

    def answer(url):
        if any(name in url for name in fail):
            return SourceError("http_503")
        if "meta.json" in url:
            start = int(run.timestamp())
            return {
                "last_run_initialisation_time": start,
                "data_end_time": start + run_hours * 3600,
            }
        if urlsplit(url).hostname == open_meteo.HOST:
            return [place(r) for r in REGISTER.resorts]
        for part, name in REPORTS.items():
            if part in url:
                text = (DATA / name).read_text("utf-8")
                return text.replace("| closed |", "| open |", 1)
        return station()

    return FakeFetcher(answer)


class Poc(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_poc(self, now=NOW, **more):
        self.fetcher = sources(now, **more)
        self.result = poc.run(self.fetcher, REGISTER, self.folder, now)
        return json.loads((self.folder / "results.json").read_text("utf-8"))

    def resort(self, data, id="white-pass", day=0):
        return next(r for r in data["days"][day]["resorts"] if r["id"] == id)

    def test_the_contract(self):
        data = self.run_poc()
        self.assertEqual(set(data), {"schema", "run_at", "resorts", "days"})
        self.assertEqual((data["schema"], data["run_at"]), (1, "2026-12-30T21:37:00Z"))
        self.assertEqual(len(data["resorts"]), 18)
        self.assertEqual(
            next(r for r in data["resorts"] if r["id"] == "white-pass"),
            {
                "id": "white-pass",
                "name": "White Pass",
                "state": "WA",
                "lat": 46.638,
                "lon": -121.391,
                "base_m": 1372,
                "mid_m": 1676,
                "top_m": 1981,
                "url": "https://skiwhitepass.com/",
            },
        )
        dates = [date(2026, 12, 31) + timedelta(days=n) for n in range(7)]
        self.assertEqual([d["date"] for d in data["days"]], [str(d) for d in dates])
        r = self.resort(data)
        votes = r.pop("votes")
        self.assertEqual(set(votes), {"ecmwf", "noaa", "canada", "dwd", "ukmo"})
        keys = {"cm", "model", "source_time", "source_time_basis", "read_at", "url"}
        self.assertEqual(set(votes["noaa"]), keys)
        self.assertEqual(votes["noaa"]["source_time"], "2026-12-30T12:37:00Z")
        self.assertEqual(votes["noaa"]["source_time_basis"], "stated")
        self.assertEqual((votes["noaa"]["cm"], votes["noaa"]["model"]), (9.0, "ncep_rrfs_conus"))
        self.assertEqual(votes["noaa"]["read_at"], "2026-12-30T21:37:00Z")
        self.assertEqual(
            r,
            {
                "id": "white-pass",
                "median_cm": 9.0,
                "temp_c": -5.5,
                "wind_kmh": 20.0,
                "gusts_kmh": dict.fromkeys(votes),  # this world has no gusts
                "snow_line_m": 700,
                "station": {
                    "cm": 15.24,
                    "url": "https://wcc.sc.egov.usda.gov/nwcc/site?sitenum=692",
                    "time": "2026-12-30T15:00:00Z",
                },
                "report": {"state": "link_only", "url": "https://skiwhitepass.com/", "fields": {}},
            },
        )
        self.assertIsNone(self.resort(data, "mt-bachelor")["station"])

    def test_the_fallback_votes_past_the_horizon_and_after_a_failure(self):
        data = self.run_poc()
        models = [self.resort(data, day=n)["votes"]["noaa"]["model"] for n in range(4)]
        self.assertEqual(models, ["ncep_rrfs_conus"] * 3 + ["gfs_global"])
        data = self.run_poc(fail=["ncep_rrfs_conus"])
        self.assertEqual(self.resort(data)["votes"]["noaa"]["model"], "gfs_global")

    def test_hrdps_votes_for_48_hours_and_then_gem_global(self):
        edge = skiday.window(date(2027, 1, 1))[1] - timedelta(hours=48)
        hrdps, gem = "gem_hrdps_continental", "gem_global"
        for run, models in (
            (edge, [hrdps, hrdps, gem]),
            (edge - timedelta(hours=1), [hrdps, gem, gem]),
        ):
            data = self.run_poc(run=run)
            found = [self.resort(data, day=n)["votes"]["canada"]["model"] for n in range(3)]
            self.assertEqual(found, models)

    def test_a_vote_from_the_run_before_says_so(self):
        run = datetime(2026, 12, 30, 18, tzinfo=UTC)
        data = self.run_poc(datetime(2026, 12, 31, 2, tzinfo=UTC), run=run, run_hours=145)
        votes = [self.resort(data, day=n)["votes"]["ecmwf"] for n in range(7)]
        found = [(v["source_time"], v["source_time_basis"]) for v in votes]
        own = ("2026-12-30T18:00:00Z", "stated")
        self.assertEqual(found, [own] * 6 + [("2026-12-30T12:00:00Z", "run_before")])

    def test_the_file_does_not_round_a_vote(self):
        """4.951 cm is 1.9 in. As 5.0 cm in the file it would be 2.0 in."""
        cm = self.resort(self.run_poc(snow={"white-pass": 4.951}))["votes"]["ecmwf"]["cm"]
        self.assertAlmostEqual(cm, 4.951, 6)
        self.assertEqual(float(units.snow_in(cm)), 1.9)

    def test_the_station_has_the_time_of_its_reading(self):
        station = self.resort(self.run_poc(reading="05:00"))["station"]
        self.assertEqual((station["cm"], station["time"]), (15.24, "2026-12-30T13:00:00Z"))

    def test_a_failed_source_is_null_and_never_the_old_value(self):
        self.run_poc()
        later = NOW + timedelta(hours=6)
        data = self.run_poc(later, fail=["ecmwf_ifs", snotel.HOST])
        r = self.resort(data)
        self.assertIsNone(r["votes"]["ecmwf"])
        self.assertIsNone(r["station"])
        self.assertEqual(r["median_cm"], 9.0)
        self.assertEqual(r["votes"]["dwd"]["read_at"], "2026-12-31T03:37:00Z")

    def test_a_report_goes_to_the_file_and_a_failed_one_stops_nothing(self):
        data = self.run_poc(fail=["mtbachelor"])
        self.assertEqual(self.result["reports"], ["mt-spokane"])
        self.assertEqual(
            self.resort(data, "mt-bachelor")["report"],
            {"state": "read", "url": REGISTER.resorts[0].link, "fields": {}},
        )
        fields = self.resort(data, "mt-spokane")["report"]["fields"]
        self.assertEqual((fields["open_status"], fields["new_24h_cm"]), ("open", 7.62))
        self.assertEqual(self.resort(data)["votes"]["ecmwf"]["cm"], 9.0)
        self.assertEqual(self.resort(data)["report"]["state"], "link_only")

    def test_with_no_source_at_all(self):
        self.run_poc()
        data = self.run_poc(fail=["https://"])
        self.assertEqual((data["days"], self.result["votes"]), ([], []))
        self.assertEqual(len(data["resorts"]), 18)

    def test_a_model_with_no_wind_still_votes(self):
        r = self.resort(self.run_poc(wind=None))
        self.assertEqual((r["votes"]["ecmwf"]["cm"], r["wind_kmh"]), (9.0, None))

    def test_the_median_is_the_median_of_the_rule(self):
        """The page and the server must show the same number."""
        data = self.run_poc()
        votes = {c: v and units.snow_in(v["cm"]) for c, v in self.resort(data)["votes"].items()}
        call = rules.decide([rules.Resort("x", votes, {"a": 60})], {"a": 240})
        self.assertEqual(call.rows[0].median_in, units.snow_in(self.resort(data)["median_cm"]))
        self.assertEqual(call.pick, "x")

    def test_the_file_is_whole_and_readable_and_leaves_nothing_behind(self):
        self.run_poc()
        self.run_poc()
        self.assertEqual(os.listdir(self.folder), ["results.json"])
        mode = stat.S_IMODE((self.folder / "results.json").stat().st_mode)
        self.assertEqual(mode, 0o644)
        with self.assertRaises(ValueError):
            poc.write(self.folder, {"x": float("nan")})
        self.assertEqual(os.listdir(self.folder), ["results.json"])

    def test_the_requests_hold_points_of_resorts_only(self):
        self.run_poc()
        known = {(str(r.lat), str(r.lon)) for r in REGISTER.resorts}
        hosts = {urlsplit(u).hostname for u in self.fetcher.urls}
        self.assertEqual(hosts, poc.HOSTS)
        for url in self.fetcher.urls:
            query = parse_qs(urlsplit(url).query)
            if "latitude" in query:
                lat, lon = query["latitude"][0].split(","), query["longitude"][0].split(",")
                self.assertEqual(set(zip(lat, lon, strict=True)), known)

    def test_the_next_run(self):
        six = timedelta(hours=6)
        self.assertEqual(poc.next_run(NOW, NOW + timedelta(minutes=1), six), 6 * 3600 - 60)
        self.assertEqual(poc.next_run(NOW, NOW + timedelta(hours=7), six), 60)


class Settings(unittest.TestCase):
    ENV = {"RESULTS_DIR": tempfile.gettempdir()}

    def test_the_defaults(self):
        c = config.load(self.ENV)
        self.assertEqual(
            (c.interval, c.depart, c.router_url), (None, time(6), config.DEFAULT_ROUTER)
        )

    def test_an_interval(self):
        c = config.load(self.ENV | {"INTERVAL_MINUTES": "360"})
        self.assertEqual(c.interval, timedelta(hours=6))

    def test_wrong_values_stop_the_command(self):
        for more in (
            {"RESULTS_DIR": "/no/such/folder"},
            {"INTERVAL_MINUTES": "59"},
            {"INTERVAL_MINUTES": "-60"},
            {"INTERVAL_MINUTES": "often"},
            {"DEPART_AT": "six"},
            {"LOG_LEVEL": "loud"},
        ):
            with self.subTest(more), self.assertRaises(config.ConfigError):
                config.load(self.ENV | more)


if __name__ == "__main__":
    unittest.main()
