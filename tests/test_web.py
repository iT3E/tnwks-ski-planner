"""The server of the pages: the call, the checks of the input, and the logs.

The starts are Olympia and Yakima. The router is a stub: the way as the crow
flies, times 1.4, at 70 km an hour."""

import http.client
import json
import logging
import math
import re
import tempfile
import threading
import unittest
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

import fakes  # noqa: F401

from ski_planner import place_page, register, rules, summary
from ski_planner.router import RouterError
from ski_planner.web import api, assets, server, stored

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "results.json"
PLACES = EXAMPLE.parent / "places.sample.json"
OLYMPIA = {"lat": 47.04, "lon": -122.9, "limit_min": 240}
YAKIMA = {"lat": 46.6, "lon": -120.51, "limit_min": 240}
NOW = datetime(2026, 12, 30, 23, 30, tzinfo=UTC)
SNOWY, DRY = "2027-01-05", "2027-01-02"
CLOSURES = register.load().closures


class StubRouter:
    depart = time(6)

    def __init__(self, error=None):
        self.error = error
        self.asked = []

    def drive(self, start, end, ski_day, closures):
        self.asked.append((start, end, ski_day, tuple(closures)))
        if self.error:
            raise RouterError(self.error)
        up = (end[0] - start[0]) * 111.3
        side = (end[1] - start[1]) * 111.3 * math.cos(math.radians(start[0]))
        km = math.hypot(up, side) * 1.4
        return rules.round_drive(km / 70 * 3600), km


def start_of(given):
    return api.Start(given["lat"], given["lon"], given["limit_min"])


def data():
    return api.page_data(json.loads(EXAMPLE.read_text()))


def call(day=SNOWY, starts=(OLYMPIA, YAKIMA), router=None, results=None, now=NOW):
    starts = [start_of(x) for x in starts]
    day = date.fromisoformat(day)
    return api.make_call(results or data(), day, starts, router or StubRouter(), CLOSURES, now)


class Call(unittest.TestCase):
    def test_the_pick_is_the_one_of_the_rules(self):
        answer = call()
        file, router = data(), StubRouter()
        row = {d["date"]: d for d in file["days"]}[SNOWY]["resorts"]
        place = {r["id"]: (r["lat"], r["lon"]) for r in file["resorts"]}
        inputs = [
            rules.Resort(
                id=r["id"],
                votes={c: v and Decimal(str(v["snow_in"])) for c, v in r["votes"].items()},
                drives={
                    str(i): router.drive((s["lat"], s["lon"]), place[r["id"]], None, ())[0]
                    for i, s in enumerate((OLYMPIA, YAKIMA))
                },
            )
            for r in row
        ]
        expected = rules.decide(inputs, {"0": 240, "1": 240})
        self.assertEqual(answer["pick"], expected.pick)
        self.assertIsNotNone(answer["pick"])
        self.assertEqual(answer["reason"], "pick")
        self.assertEqual(answer["confidence"], expected.confidence)
        self.assertEqual(answer["confidence_steps"], expected.steps)
        self.assertEqual([r["id"] for r in answer["ranking"]][0], answer["pick"])
        self.assertEqual(len(answer["ranking"]), 18)

    def test_the_runner_up_is_the_pick_without_the_pick(self):
        answer = call()
        self.assertIsNotNone(answer["runner_up"])
        self.assertNotEqual(answer["runner_up"], answer["pick"])

    def test_no_new_snow(self):
        answer = call(DRY)
        self.assertEqual((answer["reason"], answer["pick"]), ("no_new_snow", None))
        self.assertEqual((answer["confidence"], answer["runner_up"]), (None, None))
        self.assertEqual(answer["flips"]["snow"], [])

    def test_no_resort_in_the_limits_names_the_nearest(self):
        answer = call(starts=[{**OLYMPIA, "limit_min": 15}])
        self.assertEqual((answer["reason"], answer["pick"]), ("no_resort_in_limits", None))
        self.assertIsNotNone(answer["nearest"])

    def test_a_router_that_is_gone_is_not_asked_for_each_drive(self):
        router = StubRouter("no_connection")
        answer = call(router=router)
        self.assertEqual((answer["reason"], answer["pick"]), ("drives_not_known", None))
        self.assertLessEqual(len(router.asked), 2 * api.ROUTER_THREADS)
        self.assertEqual(set(answer["drives"][0]["minutes"].values()), {None})
        self.assertEqual(set(answer["drives"][0]["state"].values()), {"not_known"})

    def test_an_old_file_gives_no_pick(self):
        read = datetime.fromisoformat(data()["run_at"])
        at_the_limit, router = read + timedelta(hours=24), StubRouter()
        self.assertIsNotNone(call(now=at_the_limit)["pick"])
        answer = call(now=at_the_limit + timedelta(seconds=1), router=router)
        self.assertEqual((answer["reason"], answer["pick"]), ("forecasts_too_old", None))
        self.assertEqual((answer["ranking"], answer["runner_up"], router.asked), ([], None, []))
        self.assertEqual(set(answer), set(call()))

    def test_the_page_gets_the_limits_of_age(self):
        file = data()
        self.assertEqual((file["old_after_hours"], file["too_old_after_hours"]), (12, 24))

    def test_a_day_with_no_vote(self):
        results = data()
        for row in results["days"][0]["resorts"]:
            row["votes"] = dict.fromkeys(row["votes"])
            row["median_in"] = None
        answer = call(results["days"][0]["date"], results=results)
        self.assertEqual((answer["reason"], answer["pick"]), ("no_forecast", None))
        self.assertEqual({r["median_in"] for r in answer["ranking"]}, {None})

    def test_minutes_for_the_first_start_only(self):
        first, second = call()["drives"]
        self.assertEqual(len(first["minutes"]), 18)
        self.assertIsNone(second["minutes"])
        words = {"in_the_limit", "close_to_the_limit", "over_the_limit"}
        self.assertLessEqual(set(second["state"].values()), words)
        self.assertNotIn("longest", json.dumps(call()))

    def test_a_drive_with_no_road_is_no_number(self):
        router = StubRouter()
        router.drive = lambda *_: (rules.NO_ROUTE, None)
        answer = call(router=router)
        self.assertEqual(set(answer["drives"][0]["minutes"].values()), {None})
        self.assertEqual(answer["reason"], "no_resort_in_limits")

    def test_the_router_gets_the_date_and_the_closures(self):
        router = StubRouter()
        call(router=router)
        self.assertEqual({a[2] for a in router.asked}, {date(2027, 1, 5)})
        self.assertEqual({a[3] for a in router.asked}, {CLOSURES})

    def test_what_flips_it(self):
        answer = call()
        snow, limit = answer["flips"]["snow"], answer["flips"]["limit"]
        self.assertEqual(snow[0]["pick"], answer["pick"])
        self.assertNotEqual(snow[-1]["pick"], answer["pick"])
        self.assertEqual([s["less_in"] for s in snow], [n / 2 for n in range(len(snow))])
        now = [x for x in limit if x["limit_min"] == 240]
        self.assertEqual([x["pick"] for x in now], [answer["pick"]])
        for x in limit[:: len(limit) - 1]:
            again = call(starts=[{**OLYMPIA, "limit_min": x["limit_min"]}, YAKIMA])
            self.assertEqual(x["pick"], again["pick"])

    def test_the_limits_of_the_slider_stay_in_range(self):
        for limit in (15, 17, 600):
            steps = call(starts=[{**OLYMPIA, "limit_min": limit}])["flips"]["limit"]
            minutes = [x["limit_min"] for x in steps]
            self.assertIn(limit, minutes)
            self.assertTrue(15 <= min(minutes) and max(minutes) <= 600)

    def test_a_report_that_we_read(self):
        row = data()["days"][0]["resorts"][0]
        fields = {"open_status": "closed", "time": "2026-12-30T14:00:00+00:00"}
        row["report"] = {"state": "read", "url": "https://x", "fields": fields}
        made = api.rule_input(row, [], NOW)
        self.assertEqual((made.open_status, made.report_doubtful), ("closed", False))
        fields["new_24h_in"], fields["new_48h_in"] = 9, 4
        self.assertTrue(api.rule_input(row, [], NOW).report_doubtful)
        del fields["time"], fields["new_24h_in"]
        self.assertTrue(api.rule_input(row, [], NOW).report_doubtful)

    def test_an_old_report_gives_no_status(self):
        row = data()["days"][0]["resorts"][0]
        for status in ("open", "closed"):
            fields = {"open_status": status, "time": "2026-12-30T14:00:00Z"}
            row["report"] = {"state": "read", "url": "https://x", "fields": fields}
            at = datetime(2026, 12, 31, 14, tzinfo=UTC)
            self.assertEqual(api.rule_input(row, [], at).open_status, status)
            made = api.rule_input(row, [], at + timedelta(seconds=1))
            self.assertEqual((made.open_status, made.report_doubtful), ("not_known", True))

    def test_the_open_status_takes_one_step_away(self):
        file = data()
        rows = {r["id"]: r for r in file["days"][0]["resorts"]}
        day = file["days"][0]["date"]
        pick = call(day=day, results=file)["pick"]
        self.assertIn(rules.STEP_OPEN, call(day=day, results=file)["confidence_steps"])
        fields = {"open_status": "open", "time": "2026-12-30T15:30:00Z"}
        rows[pick]["report"] = {"state": "read", "url": "https://x", "fields": fields}
        answer = call(day=day, results=file)
        self.assertEqual((answer["pick"], answer["confidence_steps"]), (pick, [rules.STEP_PASS]))
        fields["open_status"] = "closed"
        self.assertNotEqual(call(day=day, results=file)["pick"], pick)

    def test_only_the_expected_fields_of_a_report_get_to_the_page(self):
        bad = "<img src=x onerror=alert(1)>"
        given = {"open_status": bad, "time": bad, "new_24h_cm": bad, "text": bad, "base_cm": 84}
        given |= {"new_48h_cm": -1, "new_72h_cm": 1e9, "top_cm": True, "lifts_open": float("nan")}
        report = {"state": "read", "url": "https://x", "fields": given, "more": bad}
        clean = api.clean_report(report)
        self.assertNotIn(bad, json.dumps(clean))
        self.assertEqual(set(clean), {"state", "url", "fields"})
        self.assertEqual(clean["fields"]["open_status"], "not_known")
        known = {k: v for k, v in clean["fields"].items() if v is not None}
        self.assertEqual(known, {"open_status": "not_known", "base_in": 33.1})
        for state in ("link_only", bad):
            report["state"] = state
            self.assertEqual(api.clean_report(report)["fields"], {})
        with self.assertRaises(ValueError):
            api.clean_report(report | {"url": "javascript:alert(1)"})


def metric_names(value) -> set[str]:
    """Each field name that ends with a metric unit, at any depth."""
    if isinstance(value, list):
        return set().union(*(metric_names(v) for v in value))
    if not isinstance(value, dict):
        return set()
    own = {k for k in value if k.rsplit("_", 1)[-1] in {"cm", "mm", "m", "km", "kmh", "c"}}
    return own.union(*(metric_names(v) for v in value.values()))


class UsUnits(unittest.TestCase):
    """Owner decision of 2026-12-31: a person never sees a metric value."""

    def test_no_answer_has_a_metric_field(self):
        self.assertEqual(metric_names(data()), set())
        for day in (SNOWY, DRY):
            self.assertEqual(metric_names(call(day)), set())

    def test_the_page_reads_no_metric_field(self):
        """Such a field is not in an answer, so the page would say "no data"."""
        for file in sorted((Path(api.__file__).parent / "static").glob("*.js")):
            found = re.findall(r"\.(?:cm|\w+_(?:cm|m|km|kmh|c))\b", file.read_text())
            self.assertEqual(found, [], file.name)

    def test_the_values_of_the_file_in_us_units(self):
        file = json.loads(EXAMPLE.read_text())
        page = data()
        for old, new in zip(file["resorts"], page["resorts"], strict=True):
            self.assertEqual(new["top_ft"], round(old["top_m"] / 0.3048))
        for old, new in zip(file["days"][0]["resorts"], page["days"][0]["resorts"], strict=True):
            self.assertEqual(new["temp_f"], round(old["temp_c"] * 1.8 + 32))
            self.assertEqual(new["wind_mph"], round(old["wind_kmh"] / 1.609344))
            for center, vote in old["votes"].items():
                shown = new["votes"][center]["snow_in"]
                self.assertAlmostEqual(shown, vote["cm"] / 2.54, delta=0.05001)
                self.assertEqual(new["votes"][center]["model"], vote["model"])
        said = {r["id"]: r["report"]["fields"] for r in page["days"][0]["resorts"]}
        self.assertEqual(said["mt-bachelor"]["new_24h_in"], 3.0)
        self.assertEqual(said["mt-spokane"]["base_in"], 33.0)

    def test_a_vote_is_rounded_once_on_its_way_to_the_page(self):
        file = json.loads(EXAMPLE.read_text())
        file["days"][0]["resorts"][0]["votes"]["ecmwf"]["cm"] = 4.951
        vote = api.page_data(file)["days"][0]["resorts"][0]["votes"]["ecmwf"]
        self.assertEqual(vote["snow_in"], 1.9)

    def test_the_median_of_the_page_is_the_median_of_the_call(self):
        rows = {d["date"]: d["resorts"] for d in data()["days"]}
        for day in rows:
            page = {r["id"]: (r["median_in"], r["votes_arrived"]) for r in rows[day]}
            said = {r["id"]: (r["median_in"], r["votes_arrived"]) for r in call(day)["ranking"]}
            self.assertEqual(said, page)

    def test_the_best_value_of_each_center(self):
        answer = call()
        self.assertEqual(set(answer["centers"]), set(rules.CENTERS))
        for center, best in answer["centers"].items():
            self.assertEqual(best["below_floor"], best["best_in"] < 2)
            if best["below_floor"]:
                self.assertFalse(any(center in r["backers"] for r in answer["ranking"]))
        self.assertEqual((answer["floor_in"], answer["votes_arrived"]), (2.0, 5))

    def test_five_votes_and_three_backers(self):
        file = json.loads(EXAMPLE.read_text())
        day = file["days"][0]
        for row in day["resorts"]:
            for center, cm in zip(rules.CENTERS, (9, 9, 9, 0, 0), strict=True):
                row["votes"][center]["cm"] = cm
        answer = call(day["date"], results=api.page_data(file))
        self.assertEqual((len(answer["backers"]), answer["votes_arrived"]), (3, 5))
        below = [c for c, best in answer["centers"].items() if best["below_floor"]]
        self.assertEqual(below, ["dwd", "ukmo"])


class Layer(unittest.TestCase):
    RESORT = {"base_m": 1000, "mid_m": 1500, "top_m": 2000}

    def layer(self, inches, temperature):
        return api.snow_by_elevation(self.RESORT, inches, temperature)

    def test_cold_air_gives_the_same_snow_at_each_height(self):
        self.assertEqual({v for _, v in self.layer(12.0, -9.0)}, {12.0})

    def test_warm_air_gives_less_below(self):
        table = dict(self.layer(10.0, 0.0))
        self.assertEqual((table[4921], table[6562]), (10.0, 10.0))
        self.assertLess(table[4265], 5)
        self.assertEqual(table[3281], 0.0)
        heights = list(table)
        self.assertEqual(heights, sorted(heights))

    def test_a_missing_value_gives_no_layer(self):
        self.assertIsNone(self.layer(None, -3.0))
        self.assertIsNone(self.layer(4.0, None))
        self.assertIsNone(self.layer(0.0, 5.0))


class Input(unittest.TestCase):
    def code(self, **changes):
        body = {"date": SNOWY, "starts": [OLYMPIA], **changes}
        with self.assertRaises(api.BadRequest) as caught:
            api.parse_call(json.dumps(body).encode())
        return str(caught.exception)

    def test_good(self):
        day, starts = api.parse_call(
            json.dumps({"date": SNOWY, "starts": [OLYMPIA, YAKIMA]}).encode()
        )
        self.assertEqual((day, len(starts)), (date(2027, 1, 5), 2))
        self.assertNotIn("47", repr(starts))

    def test_bad(self):
        outside = "start_outside_the_area"
        cases = [
            ({"date": "tomorrow"}, "wrong_date"),
            ({"date": 5}, "wrong_date"),
            ({"starts": []}, "wrong_number_of_starts"),
            ({"starts": [OLYMPIA] * 7}, "wrong_number_of_starts"),
            ({"starts": "x"}, "wrong_number_of_starts"),
            ({"starts": [5]}, "wrong_start"),
            ({"starts": [{**OLYMPIA, "name": "x"}]}, "wrong_start"),
            ({"starts": [{**OLYMPIA, "lat": 40}]}, outside),
            ({"starts": [{**OLYMPIA, "lon": 122.9}]}, outside),
            ({"starts": [{**OLYMPIA, "lat": True}]}, outside),
            ({"starts": [{**OLYMPIA, "lat": float("nan")}]}, outside),
            ({"starts": [{**OLYMPIA, "lat": "47"}]}, outside),
            ({"starts": [{**OLYMPIA, "limit_min": 14}]}, "wrong_limit"),
            ({"starts": [{**OLYMPIA, "limit_min": 60.5}]}, "wrong_limit"),
            ({"starts": [{**OLYMPIA, "limit_min": 10**9}]}, "wrong_limit"),
            ({"more": 1}, "wrong_fields"),
        ]
        for changes, code in cases:
            with self.subTest(changes=changes):
                self.assertEqual(self.code(**changes), code)
        for body in (b"", b"[]", b"{", b"\xff", b"[" * 4000):
            with self.subTest(body=body[:9]), self.assertRaises(api.BadRequest):
                api.parse_call(body)


class Http(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.results = self.folder / "results.json"
        self.results.write_text(EXAMPLE.read_text())
        tile = self.folder / "tiles" / "8" / "40"
        tile.mkdir(parents=True)
        (tile / "90.png").write_bytes(b"\x89PNG")
        self.router = StubRouter()
        self.server = server.Server(
            ("127.0.0.1", 0),
            api.Results(self.folder),
            self.router,
            CLOSURES,
            self.folder,
            lambda: NOW,
        )
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, body=None, headers=()):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        kind = {"Content-Type": "application/json"} if body is not None else {}
        connection.request(method, path, body, {**kind, **dict(headers)})
        answer = connection.getresponse()
        return answer, answer.read()

    def test_the_backcountry_places(self):
        def places():
            answer, body = self.ask("GET", "/api/places")
            self.assertEqual((answer.status, answer.headers["Cache-Control"]), (200, "no-store"))
            return json.loads(body)

        def drives(day):
            question = json.dumps({"date": day, "starts": [OLYMPIA]})
            answer, body = self.ask("POST", "/api/place-drives", question)
            return answer.status, json.loads(body)

        self.assertIsNone(places()["places"], "no folder is set")
        self.server.places = place_page.PlacesFile(self.folder)
        self.assertIsNone(places()["places"], "no list is set")
        self.assertEqual(drives("2027-01-01"), (503, {"error": "no_places"}))
        data = json.loads(PLACES.read_text())
        (self.folder / "places.json").write_text(json.dumps(data))
        self.server.now = lambda: datetime.fromisoformat(data["run_at"]) + timedelta(hours=1)
        found = places()
        self.assertEqual([p["id"] for p in found["places"]], [p["id"] for p in data["places"]])
        self.assertFalse(found["too_old"])
        status, answer = drives("2027-01-01")
        self.assertEqual((status, answer["date"]), (200, "2027-01-01"))
        self.assertEqual(set(answer["ends"]), {p["id"] for p in data["places"]})
        self.assertEqual(drives("2030-01-01")[0], 400)
        self.server.now = lambda: datetime.fromisoformat(data["run_at"]) + timedelta(hours=25)
        self.assertTrue(places()["too_old"])
        self.assertEqual(drives("2027-01-01"), (503, {"error": "forecasts_too_old"}))
        self.assertEqual(self.ask("GET", "/api/place-drives")[0].status, 405)
        # The same from the database, until the list is off.
        answers = [data, {}]
        self.server.places = stored.StoredPlaces(lambda have: answers.pop(0))
        self.assertIsNone(places()["places"], "nothing is read yet")
        self.server.places.refresh()
        self.assertEqual(len(places()["places"]), len(data["places"]))
        self.server.places.refresh()
        self.assertIsNone(places()["places"], "the list is off")

    def post(self, starts=(OLYMPIA, YAKIMA), headers=(), **more):
        body = json.dumps({"date": SNOWY, "starts": list(starts), **more})
        return self.ask("POST", "/api/call", body, headers)

    def test_the_routes(self):
        for path, kind in (
            ("/healthz", "application/json"),
            ("/", "text/html"),
            ("/app.js", "text/javascript"),
            ("/app.css", "text/css"),
            ("/api/results", "application/json"),
            ("/tiles/8/40/90.png", "image/png"),
        ):
            with self.subTest(path=path):
                answer, body = self.ask("GET", path)
                self.assertEqual(answer.status, 200)
                self.assertTrue(answer.headers["Content-Type"].startswith(kind))
                self.assertIn("default-src 'none'", answer.headers["Content-Security-Policy"])
                head, nothing = self.ask("HEAD", path)
                self.assertEqual((head.status, nothing), (200, b""))

    def test_other_paths(self):
        for path in (
            "/tiles/8/40/91.png",
            "/tiles/../results.json",
            "/tiles/8/40/..%2f90.png",
            "/results.json",
            "/../config.py",
            "/api",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.ask("GET", path)[0].status, 404)

    def test_results_follow_the_file(self):
        first = json.loads(self.ask("GET", "/api/results")[1])
        self.assertIn("snow_by_elevation", first["days"][0]["resorts"][0])
        text = EXAMPLE.read_text().replace(first["run_at"], "2026-12-31T05:00:00Z")
        new = self.folder / "new"
        new.write_text(text)
        new.replace(self.results)
        second = json.loads(self.ask("GET", "/api/results")[1])
        self.assertEqual(second["run_at"], "2026-12-31T05:00:00Z")

    def test_each_day_has_its_summary(self):
        data = json.loads(EXAMPLE.read_text())
        at = datetime.fromisoformat(data["run_at"]) + timedelta(hours=1)
        answer = api.Answer(data)
        first = answer.get(at)
        for day in first["days"]:
            with self.subTest(day["date"]):
                made = summary.for_day(data, date.fromisoformat(day["date"]), at)
                self.assertEqual(day["summary"], made)
        self.assertIs(answer.get(at + timedelta(seconds=59)), first)
        # The results stay in the memory, and the summary does not get old there.
        late = answer.get(at + timedelta(days=2))
        self.assertEqual(late["days"][0]["summary"]["reason"], "forecasts_too_old")
        self.assertEqual(late["days"][0]["resorts"], first["days"][0]["resorts"])

    def test_a_fault_in_the_summary_does_not_stop_the_page(self):
        answer = api.Answer(json.loads(EXAMPLE.read_text()))
        with (
            mock.patch.object(summary, "for_day", side_effect=ValueError("words of a source")),
            self.assertLogs("ski_planner.summary", "WARNING") as said,
        ):
            day = answer.get(datetime.now(UTC))["days"][0]
        self.assertIsNone(day["summary"])
        self.assertTrue(day["resorts"])
        self.assertNotIn("words of a source", "".join(said.output))

    def test_no_file_yet(self):
        self.results.unlink()
        self.assertEqual(self.ask("GET", "/healthz")[0].status, 200)
        self.assertEqual(self.ask("GET", "/api/results")[0].status, 503)
        self.assertEqual(self.post()[0].status, 503)
        self.results.write_text(EXAMPLE.read_text().replace('"run_at"', '"ran_at"'))
        self.assertEqual(self.ask("GET", "/api/results")[0].status, 503)
        self.results.write_text('{"schema": 2}')
        self.assertEqual(self.ask("GET", "/api/results")[0].status, 503)

    def test_a_call(self):
        answer, body = self.post()
        self.assertEqual(answer.status, 200)
        self.assertEqual(answer.headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(body)["pick"], call()["pick"])
        packed, _ = self.post(headers={"Accept-Encoding": "gzip"})
        self.assertEqual(packed.headers["Content-Encoding"], "gzip")

    def test_refusals(self):
        self.assertEqual(self.post(date="2020-01-01")[0].status, 400)
        self.assertEqual(self.post(starts=[])[0].status, 400)
        self.assertEqual(self.post(headers={"Content-Type": "text/plain"})[0].status, 415)
        self.assertEqual(self.post(headers={"Sec-Fetch-Site": "cross-site"})[0].status, 415)
        big = self.ask("POST", "/api/call", "x" * (server.MAX_BODY + 1))[0]
        self.assertEqual(big.status, 413)
        self.assertEqual(self.ask("POST", "/", "{}")[0].status, 404)
        self.assertEqual(self.router.asked, [])

    def test_a_start_is_in_no_log_no_answer_and_no_file(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            _, good = self.post()
            _, bad = self.post(starts=[{**OLYMPIA, "lat": 10.123}])
            self.server.router = None  # a fault inside
            answer, fault = self.post()
        self.assertEqual(answer.status, 500)
        seen = "\n".join(logs.output) + good.decode() + bad.decode() + fault.decode()
        seen += "".join(p.read_text("latin-1") for p in self.folder.rglob("*") if p.is_file())
        for secret in ("47.04", "-122.9,", "-120.51", "10.123", "127.0.0.1"):
            self.assertNotIn(secret, seen)
        self.assertIn("/api/call 200", seen)


class Page(unittest.TestCase):
    """What the files of the page may not have."""

    FILES = [p for p in server.STATIC.rglob("*") if p.is_file()]

    def test_no_third_party_is_loaded(self):
        for path in self.FILES:
            text = path.read_text()
            for word in ("cdn", "unpkg", "googleapis", "innerHTML", "amazonaws"):
                self.assertNotIn(word, text, path.name)

    def test_no_avalanche_source(self):
        """Only the line that sends a person to the new page has the word."""
        line = 'h("p", { className: "old" }, "Avalanche warnings are only on the new page. ", '
        field = '"avalanche_state" in state.data && state.data.avalanche_state !== "off"'
        app = (server.STATIC / "app.js").read_text()
        self.assertEqual([app.count(line), app.count(field)], [1, 1])
        for path in self.FILES:
            text = path.read_text()
            if path.name == "app.js":
                text = text.replace(line, "").replace(field, "")
            self.assertNotRegex(text.lower(), "nwac|avalanche", path.name)


class Tiles(unittest.TestCase):
    def test_a_tile_of_a_known_point(self):
        self.assertEqual(assets.tile_at(47.04, -122.9, 8), (40, 90))

    def test_each_resort_has_its_land(self):
        resorts = register.load().resorts
        tiles = set(assets.wanted(resorts))
        self.assertLess(len(tiles), 800)
        for r in resorts:
            for zoom, _ in assets.RESORT_ZOOMS:
                self.assertIn((zoom, *assets.tile_at(r.lat, r.lon, zoom)), tiles)


if __name__ == "__main__":
    unittest.main()
