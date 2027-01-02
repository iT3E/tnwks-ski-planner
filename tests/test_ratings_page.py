"""From a stored forecast to the answer of the page and its summary. Each center, place and
level here is made up. No request leaves the test."""

import contextlib
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import ClassVar
from unittest import mock

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON
from test_center_feed import HOUR, LOW_Q, SAMPLE, Fake, layer, product
from test_forecast_store import MemoryRows, right, turn

from ski_planner import __main__ as main
from ski_planner import (
    config,
    forecast_loop,
    forecast_page,
    forecast_store,
    ratings_page,
    summary,
    summary_model,
)
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.view import HIGH_NOT_PLACED, Place
from ski_planner.fetch import SourceError
from ski_planner.places import Center
from ski_planner.web import api, preview, stored

URL = os.environ.get("TEST_POSTGRES_URL", "")
EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "results.json"
LINK = "https://example.org/sample"
CENTERS = {SAMPLE.id: Center(SAMPLE.id, SAMPLE.name, LINK)}
BANDS = ("below_treeline", "near_treeline", "above_treeline")
WORDS = ("Low", "Moderate", "Considerable", "High", "Extreme")
LISTED = {
    "places": [
        {
            "id": n,
            "name": "Place " + n.upper(),
            "avalanche_center": {"name": SAMPLE.name, "url": LINK},
            "avalanche_forecast": "published",
        }
        for n in "pq"
    ]
}
BOTH = {"AVALANCHE_DATA": "on", "TERRAIN_CLASS": "on"}
NOT_BOTH = (
    {},
    {"AVALANCHE_DATA": "on"},
    {"TERRAIN_CLASS": "on"},
    {**BOTH, "AVALANCHE_DATA": "On"},
    {**BOTH, "TERRAIN_CLASS": "true"},
)


def proven(data, zones=None):
    """The places as they will be when the zones of their area are known."""
    return [
        Place(
            p["id"],
            tuple(Touch("zone-" + p["id"], band, (SAMPLE.id,)) for band in BANDS),
            LINK,
            bands_proven=True,
            sources_not_read=0,
        )
        for p in data["places"]
    ]


def ground(day, now):
    return {
        "terrain": {n: make.ground() for n in "pq"},
        "votes": {n: make.votes(read_at=now) for n in "pq"} if day == DAY else {},
    }


def ratings_of(read, places=proven, listed=lambda: LISTED, wait_s=5.0):
    made = ratings_page.RatingsPage(ON, listed, read, places, ground, wait_s)
    return summary.Ratings(ON, made.answer, ratings_page.Names(listed), CENTERS)


def results(now=NOW):
    return preview.moved(EXAMPLE.read_text(encoding="utf-8"), now)


def answer(ratings, now=NOW, data=None):
    return api.Answer(data or results(), ratings).get(now)


def of_day(page, day=DAY):
    return next(d["summary"] for d in page["days"] if d["date"] == day.isoformat())


def credits(made):
    """Each rating that a reader can see, with its place."""
    items = [(i["places"], i["credit"]) for i in made["items"] if i["credit"]]
    return items + [(r["places"], r["credit"]) for r in made["ratings_not_shown"]]


def shown(made):
    return sorted({(p, credit["rating"]) for places, credit in credits(made) for p in places})


def held(made):
    """The rows with no rating: for each place, if it may be High, and the reasons."""
    return {
        p: (row["may_be_high"], {r["code"] for r in row["reasons"]})
        for row in made["ratings_not_usable"]
        for p in row["places"]
    }


class Case(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.rows = MemoryRows()

    def read(self, now):
        return forecast_store.for_page(ON, self.rows.read, now, center=SAMPLE)

    def store(self, zones, *products, now=NOW, **more):
        turn(self.rows, Fake(layer(**zones), *products), now, **more)

    def page(self, now=NOW, **more):
        return answer(ratings_of(self.read, **more), now)

    def rules(self, now=NOW, day=DAY):
        return ratings_of(self.read).answer(day, now)

    def assert_no_level(self, page, now=NOW):
        """No rating, no level in the place rows, and no rank."""
        for day in page["days"]:
            self.assertEqual(credits(day["summary"]), [], day["date"])
        found = self.rules(now)
        self.assertEqual({(p["line"], p["rank"]) for p in found["places"]}, {(None, None)})


class FromTheRowToThePage(Case):
    def test_a_low_level(self):
        self.store({"p": 1, "q": 2}, product(1, 1, 1, 1), product(2, 2, 2, 2))
        page = self.page()
        self.assertEqual(page["avalanche_state"], "ok")
        self.assertEqual(shown(of_day(page)), [("p", "Low"), ("q", "Moderate")])
        self.assertEqual(
            [(p["id"], p["rank"]) for p in self.rules()["places"]], [("p", 1), ("q", 2)]
        )

    def test_a_published_high(self):
        self.store({"p": 4, "q": 1}, product(1, 4, 4, 4), LOW_Q)
        page = self.page()
        made = of_day(page)
        self.assertEqual(page["avalanche_state"], "ok")
        self.assertIn(("p", "High"), shown(made))
        self.assertEqual(credits(made)[0][1]["rating"], "High")  # the highest first
        ranks = {p["id"]: p["rank"] for p in self.rules()["places"]}
        self.assertEqual(ranks, {"p": None, "q": 1})

    def test_a_possible_high(self):
        """The map says High, and there is no forecast that we can read."""
        self.store({"p": 4, "q": 1}, {}, LOW_Q)
        made = of_day(self.page())
        self.assertNotIn("p", {p for p, _ in shown(made)})
        self.assertTrue(held(made)["p"][0])
        row = next(r for r in made["ratings_not_usable"] if r["places"] == ["p"])
        self.assertEqual(row["text"], HIGH_NOT_PLACED)
        self.assertFalse({"credit", "rating"} & set(row))
        self.assertEqual({p["rank"] for p in self.rules()["places"]}, {None})

    def test_an_expired_one(self):
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        later = NOW + 23 * HOUR  # both end 22 hours after NOW
        self.store({}, now=later)
        page = answer(ratings_of(self.read), later)
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertEqual(credits(of_day(page)), [])
        reasons = [held(d["summary"]) for d in page["days"]]
        self.assertTrue(any("level_expired" in row["p"][1] for row in reasons), reasons)

    def test_a_check_of_the_clock_that_fails(self):
        products = (product(1, 1, 1, 1), LOW_Q)
        for check in (None, {**right(NOW), "seconds_off": 900}, right(NOW - 8 * HOUR)):
            with self.subTest(check):
                self.rows = MemoryRows()
                self.store({"p": 1, "q": 1}, *products, check=check)
                page = self.page()
                self.assertEqual(page["avalanche_state"], "missing")
                self.assert_no_level(page)
        self.rows = MemoryRows()
        self.store({"p": 1, "q": 1}, *products)
        self.assertEqual(self.page()["avalanche_state"], "ok")

    def test_the_map_gets_to_the_rules(self):
        """The forecast of p is too old, and the map has a low level for it. So the High of q
        is not the one of p under a new name, and r keeps its rank."""
        listed = {"places": [{**LISTED["places"][0], "id": n, "name": n} for n in "pqr"]}
        zones = tuple("zone-" + n for n in "pqr")
        old = product(1, 1, 1, 1, published_time=(NOW - 60 * HOUR).isoformat())
        high, low = product(2, 4, 4, 4), product(3, 1, 1, 1)
        fake = Fake(layer(p=1, q=4, r=1), old, high, low)
        turn(self.rows, fake, wanted=zones)

        def three(day, now):
            return {
                "terrain": {n: make.ground() for n in "pqr"},
                "votes": {n: make.votes(read_at=now) for n in "pqr"},
            }

        made = ratings_page.RatingsPage(ON, lambda: listed, self.read, proven, three)
        ranks = {p["id"]: p["rank"] for p in made.answer(DAY, NOW)["places"]}
        self.assertEqual(ranks, {"p": None, "q": None, "r": 1})

    def test_the_credit_is_beside_each_rating(self):
        self.store({"p": 4, "q": 1}, product(1, 4, 4, 4), LOW_Q)
        found = credits(of_day(self.page()))
        self.assertGreater(len(found), 1)
        for _, credit in found:
            self.assertEqual((credit["center"], credit["url"]), (SAMPLE.name, LINK))
            self.assertIn(credit["rating"], WORDS)
            for part in ("issued_at", "valid_from", "valid_to", "read_at"):
                self.assertTrue(credit[part], part)
            self.assertIn(SAMPLE.name, credit["line"])

    def test_the_end_of_a_rating_ends_the_answer(self):
        """The page keeps an answer for one minute, and never past the end of a rating."""
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        made = api.Answer(results(), ratings_of(self.read))
        end = min(
            api.datetime.fromisoformat(d["summary"]["good_until"])
            for d in made.get(NOW)["days"]
            if d["summary"]["good_until"]
        )
        second = timedelta(seconds=1)
        before, after = made.get(end - second), made.get(end + second)
        self.assertIsNot(before["days"], after["days"])

    def test_each_answer_has_the_time_of_the_server(self):
        """The time when it goes out. With the part off there is no such field."""
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        made = api.Answer(results(), ratings_of(self.read))
        first, second = made.get(NOW), made.get(NOW + timedelta(seconds=50))
        self.assertIs(first["days"], second["days"])  # the same answer, and a new time
        self.assertEqual(first["server_time"], NOW.isoformat())
        self.assertEqual(second["server_time"], (NOW + timedelta(seconds=50)).isoformat())
        broken = mock.Mock(side_effect=OSError)
        self.assertIn("server_time", answer(ratings_of(broken)))  # also when it says "missing"
        self.assertNotIn("server_time", answer(summary.NO_RATINGS))

    def ages(self, late, reads=(0,), takes=0, hours=8):
        """The true age in hours of the read behind each level that a late page shows, by the
        minute. The collector is right. It checks the clock each hour, its center answers at
        the hours of reads, and its turn takes some minutes before the row is there."""
        self.rows = MemoryRows()
        low = {"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q
        silent = {"p": 1, "q": 1}, SourceError("x"), SourceError("x")
        found = {}
        for minute in range(0, hours * 60, 5):
            now = NOW + timedelta(minutes=minute)
            hour, rest = divmod(minute - takes, 60)
            if hour >= 0 and rest == 0:
                self.store(*(low if hour in reads else silent), now=NOW + hour * HOUR)
            for item in self.rules(now - timedelta(minutes=late))["places"]:
                for x in item["line"]["published"]["credits"] if item["line"] else ():
                    age = now - datetime.fromisoformat(x["read_at"])
                    found[minute] = max(found.get(minute, 0), age / HOUR)
        return found

    def test_no_level_is_older_than_six_hours_when_the_page_is_late(self):
        """Rule 7. The check in the row shows that a page is late when it is still to come, so
        the next check is the limit."""
        for takes in (0, 5):
            for late in (0, 30, 61, 62, 120, 300):
                found = self.ages(late, takes=takes)
                with self.subTest(late=late, takes=takes):
                    self.assertLessEqual(max(found.values(), default=0), 6)
                    if late in (0, 30):
                        self.assertGreater(max(found.values()), 4.5)  # it shows a level at all
                    if late > 61 + takes:
                        self.assertEqual(found, {})

    def test_each_level_and_each_zone_of_the_map_has_the_latest_time(self):
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        made = forecast_page.parts(self.read(NOW), DAY)
        latest = datetime.fromisoformat(right(NOW)["at"]) + timedelta(minutes=65)
        for name in ("levels", "zones_on_map"):
            self.assertEqual({x.latest_now for x in made[name]}, {latest}, name)

    def test_the_summary_shows_no_read_that_is_too_old_for_the_page(self):
        """The read is 5 hours and 10 minutes old by the clock of the page. But the next check
        can be 6 hours and 5 minutes after it. The summary has no latest time of its own."""
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        for hour in (3, 4, 5):
            at = NOW + hour * HOUR
            self.store({"p": 1, "q": 1}, SourceError("x"), SourceError("x"), now=at)
            page = self.page(at + timedelta(minutes=10))
            names = shown(of_day(page))
            self.assertEqual(names, [("p", "Low"), ("q", "Low")] if hour < 5 else [], hour)

    def test_what_a_missed_read_costs(self):
        """A right page. Each read there: a level at all times. One missed: none in the hour
        before the next read, because nobody can tell there that the page is not late."""
        every = set(range(0, 8 * 60, 5))
        self.assertEqual(set(self.ages(0, reads=(0, 3, 6))), every)
        gap = every - set(self.ages(0, reads=(0, 6)))
        self.assertEqual((min(gap), max(gap)), (5 * 60, 6 * 60 - 5))

    def test_an_old_high_still_stops_the_call(self):
        """In that hour too."""
        self.store({"p": 4, "q": 1}, product(1, 4, 4, 4), LOW_Q)
        for hour in range(1, 6):
            fault = SourceError("x")
            self.store({"p": 4, "q": 1}, fault, fault, now=NOW + hour * HOUR)
        found = self.rules(NOW + 5.5 * HOUR)
        self.assertEqual({p["line"] for p in found["places"]}, {None})
        self.assertEqual(found["call"]["text"], "No call for this day")

    def test_a_new_high_is_there_after_a_minute(self):
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        made = api.Answer(results(), ratings_of(self.read))
        self.assertEqual(shown(of_day(made.get(NOW))), [("p", "Low"), ("q", "Low")])
        later = NOW + 4 * HOUR
        high = product(1, 4, 4, 4, published_time=(later - HOUR).isoformat())
        self.store({"p": 4, "q": 1}, high, LOW_Q, now=later)
        self.assertIn(("p", "High"), shown(of_day(made.get(later + timedelta(minutes=1)))))


class NoTerrainClass(Case):
    """The zones of the places are proven, and the terrain tool has given nothing yet. The
    published danger shows alone, with the words beside it (the exception to rule 1)."""

    WORDS = "Terrain class not known"

    def page(self, now=NOW, read=None):
        def no_terrain(day, at):
            return {**ground(day, at), "terrain": {}}

        made = ratings_page.RatingsPage(ON, lambda: LISTED, read or self.read, proven, no_terrain)
        self.found = made.answer(DAY, now)
        names = ratings_page.Names(lambda: LISTED)
        return answer(summary.Ratings(ON, made.answer, names, centers=CENTERS), now)

    def beside(self, page):
        rows = [
            r for d in page["days"] for k in ("items", "ratings_not_shown") for r in d["summary"][k]
        ]
        return {(r["credit"]["rating"], r["credit"].get("terrain")) for r in rows if r["credit"]}

    def test_a_low_level_and_a_moderate_one(self):
        self.store({"p": 2, "q": 1}, product(1, 2, 2, 2), LOW_Q)
        page = self.page()
        self.assertEqual(page["avalanche_state"], "ok")
        self.assertEqual(shown(of_day(page)), [("p", "Moderate"), ("q", "Low")])
        self.assertEqual({words for _, words in self.beside(page)}, {self.WORDS})
        self.assertEqual({p["rank"] for p in self.found["places"]}, {None})
        for made in credits(of_day(page)):
            self.assertIn(SAMPLE.name, made[1]["line"])

    def test_a_high_stops_the_call(self):
        self.store({"p": 4, "q": 1}, product(1, 4, 4, 4), LOW_Q)
        page = self.page()
        self.assertIn(("p", "High"), shown(of_day(page)))
        self.assertIn(("High", self.WORDS + ". No call for this day"), self.beside(page))
        self.assertEqual(self.found["call"]["text"], "No call for this day")

    def test_a_possible_high_an_expired_one_a_wrong_clock_and_no_database(self):
        self.store({"p": 4, "q": 1}, {}, LOW_Q)
        made = of_day(self.page())
        self.assertNotIn("p", {p for p, _ in shown(made)})
        self.assertTrue(held(made)["p"][0])
        self.assertEqual(self.found["call"]["text"], "No call for this day")

        self.rows = MemoryRows()
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        later = NOW + 23 * HOUR  # both end 22 hours after NOW
        self.store({}, now=later)
        self.assertEqual(self.beside(self.page(later)), set())

        for check in (None, {**right(NOW), "seconds_off": 900}, right(NOW - 8 * HOUR)):
            self.rows = MemoryRows()
            self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q, check=check)
            self.assertEqual(self.beside(self.page()), set(), check)
        page = self.page(read=mock.Mock(side_effect=OSError))
        self.assertEqual((page["avalanche_state"], self.beside(page)), ("missing", set()))
        self.assertEqual({p["line"] for p in self.found["places"]}, {None})


class RealPlacesAreNotProven(Case):
    """What is not built yet: the zones and the terrain of a place, and its votes."""

    def page(self):
        made = ratings_page.RatingsPage(ON, lambda: LISTED, self.read)
        names = ratings_page.Names(lambda: LISTED)
        return answer(summary.Ratings(ON, made.answer, names, CENTERS)), made.answer(DAY, NOW)

    def test_a_low_level_shows_nowhere(self):
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        page, rules = self.page()
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertEqual(set(held(of_day(page))), {"p", "q"})  # named, and not silent
        self.assertEqual({(p["line"], p["rank"]) for p in rules["places"]}, {(None, None)})

    def test_one_high_stops_the_call_for_each_place(self):
        self.store({"p": 1, "q": 4}, product(1, 1, 1, 1), product(2, 4, 4, 4))
        page, _ = self.page()
        self.assertEqual({n: x[0] for n, x in held(of_day(page)).items()}, {"p": True, "q": True})

    def test_the_rule_places(self):
        rows = [
            *LISTED["places"],
            {"id": "r", "avalanche_center": None, "avalanche_forecast": "none"},
        ]
        found = ratings_page.rule_places({"places": rows}, {})
        self.assertEqual([p.id for p in found], ["p", "q", "r"])
        self.assertEqual([p.link for p in found], [LINK, LINK, None])
        self.assertEqual([p.forecast for p in found], ["published", "published", "none"])
        for place in found:
            self.assertEqual((place.touches, place.bands_proven), ((), False))
            self.assertIsNone(place.no_center_proof)  # so "none" alone changes no rule


class TheStoredZones(Case):
    """The page takes the zones of a place from the table of the join (place_zones.py)."""

    outlines = "3" * 64
    ground_now: ClassVar = {"areas": "2" * 64, "elevation": ["6" * 64]}

    def rules(self, zones, now=NOW):
        made = ratings_page.RatingsPage(
            *(ON, lambda: LISTED, lambda at: {**self.read(at), "outlines": self.outlines}),
            ground=ground,
            zones=zones,
            ground_now=lambda places: {p["id"]: self.ground_now for p in places},
        )
        # The places of this file have a few fields only. Another test compares the form.
        with mock.patch.object(ratings_page.place_zones, "_is_of_now", return_value=True):
            return {p["id"]: p for p in made.answer(DAY, now)["places"]}

    def row(self, name, state="known"):
        touches = [{"zone": "zone-" + name, "band": b, "centers": [SAMPLE.id]} for b in BANDS]
        versions = {"outlines": "3" * 64, **TheStoredZones.ground_now}
        known = {"state": state, "sources_not_read": 2, "touches": touches, "versions": versions}
        return known if state == "known" else {**known, "touches": []}

    def test_a_known_place_and_an_incomplete_one(self):
        self.store({"p": 1, "q": 4}, product(1, 1, 1, 1), product(2, 4, 4, 4))
        rows = {"p": self.row("p"), "q": self.row("q", "incomplete")}
        found = self.rules(lambda: rows)
        self.assertEqual((found["p"]["rank"], found["q"]["rank"]), (1, None))
        self.assertEqual(found["p"]["sources_not_read"]["count"], 2)
        self.assertTrue(found["q"]["incomplete"])
        for zones in (dict, lambda: {"p": rows["p"]}):  # the High can be of a place with no row
            self.assertEqual({p["rank"] for p in self.rules(zones).values()}, {None})

    def test_other_outlines_or_an_other_ground(self):
        """The page sees it by itself, and then no answer counts."""
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        rows = {"p": self.row("p"), "q": self.row("q")}
        self.assertEqual({p["rank"] for p in self.rules(lambda: rows).values()}, {1})
        for name, value in (
            ("outlines", "9" * 64),
            ("outlines", None),
            ("ground_now", {**self.ground_now, "areas": "9" * 64}),
            ("ground_now", {**self.ground_now, "elevation": []}),
        ):
            with mock.patch.object(TheStoredZones, name, value):
                found = self.rules(lambda: rows)
            self.assertEqual({(p["line"], p["rank"]) for p in found.values()}, {(None, None)})

    def test_a_table_that_cannot_be_read(self):
        """A fault of one of the two is a fault of both: no level, and a High is possible."""
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        found = self.rules(mock.Mock(side_effect=OSError("db.example")))
        self.assertEqual({(p["line"], p["rank"]) for p in found.values()}, {(None, None)})
        self.assertTrue(all(p["not_placed"] for p in found.values()))


class AFaultOfTheDatabase(Case):
    def assert_missing(self, page):
        self.assertEqual(page["avalanche_state"], "missing")
        plain = answer(summary.NO_RATINGS)
        for day, other in zip(page["days"], plain["days"], strict=True):
            self.assertEqual(credits(day["summary"]), [])
            self.assertEqual(set(held(day["summary"])), {"p", "q"})
            # The weather is as with the part off.
            self.assertEqual(day["summary"]["items"], other["summary"]["items"])
            listed = day["backcountry"]
            self.assertEqual({x["place"] for x in listed["not_ranked"]}, {"p", "q"})
            self.assertFalse(listed["ranked"] or listed["high_or_extreme"])
            self.assertFalse([x for x in listed["not_ranked"] if x["published"] or x["terrain"]])
            weather = {k: v for k, v in day.items() if k != "backcountry"}
            self.assertEqual({**weather, "summary": 0}, {**other, "summary": 0})

    def test_it_fails(self):
        for fault in (OSError("SECRET"), LookupError("SECRET"), TypeError("SECRET")):
            read = mock.Mock(side_effect=fault)
            made = ratings_of(read)
            page = answer(made)
            self.assert_missing(page)
            self.assertNotIn("SECRET", json.dumps(page))
            self.assertEqual(read.call_count, 1)  # not once for each day
            found = made.answer(DAY, NOW)
            self.assertEqual(found["failed_checks"], ["inputs_not_loaded"])
            self.assertEqual({(p["line"], p["rank"]) for p in found["places"]}, {(None, None)})

    def test_it_hangs(self):
        """The answer waits one time, and no second read starts beside the first."""
        go = threading.Event()
        self.addCleanup(go.set)
        read = mock.Mock(side_effect=lambda now: go.wait(20) and None)
        made = ratings_of(read, wait_s=0.2)
        began = time.monotonic()
        self.assert_missing(answer(made))
        self.assertLess(time.monotonic() - began, 5)
        later = NOW + timedelta(minutes=1)
        self.assert_missing(answer(made, later))
        for now in (NOW, later):  # "no answer" and "still runs" are faults, and no empty copy
            found = ratings_of(read, wait_s=0.1)
            for _ in range(2):
                failed = found.answer(DAY, now)["failed_checks"]
                self.assertEqual(failed, ["inputs_not_loaded"])
        self.assertEqual(read.call_count, 3)  # one for each reader

    def test_it_is_a_possible_high(self):
        """An error, no row, and a row whose data is all over: nobody can say what the center
        has published, so there is no call, and the reason stays."""
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        long_ago = partial(self.read, NOW + timedelta(days=9))
        for read in (mock.Mock(side_effect=OSError), lambda now: None, lambda now: long_ago()):
            found = ratings_of(read).answer(DAY, NOW)
            self.assertEqual(found["failed_checks"], ["inputs_not_loaded"])
            self.assertEqual(found["call"]["text"], "No call for this day")
            for item in found["places"]:
                self.assertEqual((item["line"], item["rank"]), (None, None))
                self.assertIn("newest forecast could not be read", item["not_placed"]["text"])
                self.assertEqual(item["not_placed"]["sources"], [])
            page = answer(ratings_of(read))
            self.assert_missing(page)
            for day in page["days"]:
                for row in day["summary"]["ratings_not_usable"]:
                    self.assertEqual(
                        (row["may_be_high"], row["call"]), (True, "No call for this day")
                    )

    def test_an_answer_waits_two_seconds_and_no_longer(self):
        """With the limit as the server has it."""
        go = threading.Event()
        self.addCleanup(go.set)
        made = ratings_page.RatingsPage(ON, lambda: LISTED, lambda now: go.wait(20) and None)
        began = time.monotonic()
        found = made.answer(DAY, NOW)
        took = time.monotonic() - began
        self.assertEqual(found["failed_checks"], ["inputs_not_loaded"])
        self.assertGreater(took, 1.9)
        self.assertLess(took, 3)

    def test_it_comes_back(self):
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        states = iter((OSError("x"), None))

        def read(now):
            if fault := next(states):
                raise fault
            return self.read(now)

        made = api.Answer(results(), ratings_of(read))
        self.assertEqual(made.get(NOW)["avalanche_state"], "missing")
        later = NOW + timedelta(minutes=1)
        self.assertEqual(made.get(later)["avalanche_state"], "ok")

    def test_one_read_for_the_days_of_an_answer(self):
        read = mock.Mock(side_effect=self.read)
        ratings = ratings_of(read)
        made = api.Answer(results(), ratings)
        self.assertGreater(len(made.get(NOW)["days"]), 5)
        made.get(NOW + timedelta(seconds=30))
        self.assertEqual(read.call_args_list, [mock.call(NOW)])
        made.get(NOW + timedelta(minutes=1))
        self.assertEqual(read.call_count, 2)

    def test_the_log(self):
        """One line for each change, with no text of the fault, no level and no place."""
        logging.disable(logging.NOTSET)
        states = iter((OSError("SECRET"), OSError("SECRET"), None, None))

        def read(now):
            if fault := next(states):
                raise fault

        one = ratings_page.OneRead(read)
        with self.assertLogs(level="DEBUG") as log:
            for n in range(4):
                with contextlib.suppress(LookupError):
                    one.at(NOW + n * HOUR)
        self.assertEqual([r.levelname for r in log.records], ["WARNING", "INFO"])
        self.assertIn("OSError", log.output[0])
        self.assertNotIn("SECRET", " ".join(log.output))

    def test_no_list_of_places(self):
        """With no place there is no rating, and the weather stays."""
        self.store({"p": 1, "q": 1}, product(1, 1, 1, 1), LOW_Q)
        page = answer(ratings_of(self.read, listed=lambda: main.NO_PLACES))
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertTrue(of_day(page)["items"])
        self.assertEqual(credits(of_day(page)), [])


class TheServer(Case):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.env = {
            "RESULTS_DIR": folder.name,
            "ASSETS_DIR": folder.name,
            "DATABASE_URI": "postgresql://nobody@127.0.0.1:1/none",
        }

    def make(self, **env):
        made = main.make_server(config.load(self.env | env), ("127.0.0.1", 0))
        self.addCleanup(made.server_close)
        return made

    def results(self, made, now=NOW):
        made.results._take(results())
        return made.results._data.get(now)

    def test_on_reads_the_copy_for_the_places_of_the_page(self):
        self.store({"p": 1, "q": 4}, product(1, 1, 1, 1), product(2, 4, 4, 4))
        made = self.make(**BOTH)
        made.places._take({"run_at": "x", **LISTED})
        with mock.patch.object(
            forecast_page, "read", side_effect=lambda *a: self.read(a[2])
        ) as read:
            page = self.results(made)
        read.assert_called_once_with(ON, self.env["DATABASE_URI"], NOW)
        self.assertEqual(set(held(of_day(page))), {"p", "q"})
        self.assertTrue(held(of_day(page))["p"][0])

    def test_a_database_that_nobody_answers(self):
        made = self.make(**BOTH)
        made.places._take({"run_at": "x", **LISTED})
        page = self.results(made)
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertEqual(set(held(of_day(page))), {"p", "q"})
        self.assertTrue(of_day(page)["items"])

    def test_the_list_for_the_rules(self):
        made = self.make(**BOTH)
        self.assertEqual(main.listed_places(made.places), {"places": ()})
        made.places._take({"run_at": "x", **LISTED})
        self.assertEqual(main.listed_places(made.places)["places"], LISTED["places"])

    def test_before_the_first_list_of_places(self):
        page = self.results(self.make(**BOTH))
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertTrue(of_day(page)["items"])

    def test_off_gives_the_same_answer_and_opens_nothing(self):
        plain = answer(summary.NO_RATINGS)
        self.assertEqual(plain["avalanche_state"], "off")
        never = mock.Mock(side_effect=AssertionError)
        for env in NOT_BOTH:
            with (
                self.subTest(env),
                mock.patch.object(ratings_page, "RatingsPage", never),
                mock.patch.object(ratings_page, "Names", never),
                mock.patch.object(forecast_page, "read", never),
                mock.patch.object(forecast_loop, "connect", never),
                mock.patch.object(threading, "Thread", never),
                mock.patch.object(stored.StoredPlaces, "get", never),
            ):
                made = self.make(**env)
                logging.disable(logging.NOTSET)
                with self.assertNoLogs(level="DEBUG"):
                    self.assertEqual(json.dumps(self.results(made)), json.dumps(plain))
                logging.disable(logging.CRITICAL)
        never.assert_not_called()

    def test_off_reads_nothing_also_when_somebody_asks(self):
        for env in NOT_BOTH:
            off = config.load(self.env | env).avalanche
            with mock.patch.object(forecast_loop, "connect", side_effect=AssertionError):
                found = forecast_page.inputs(off, self.env["DATABASE_URI"], DAY, NOW)
            self.assertEqual([len(x) for x in found.values()], [0, 0, 0])

    def test_with_no_database_nothing_looks_for_one(self):
        with mock.patch.object(forecast_loop, "connect", side_effect=AssertionError) as connect:
            made = self.make(DATABASE_URI="", **BOTH)
            self.assertIsNone(made.results.ratings.answer)
            (self.folder / api.FILE).write_text(json.dumps(results()), encoding="utf-8")
            self.assertEqual(made.results.get()["avalanche_state"], "missing")
            with self.assertRaises(LookupError):
                forecast_page.read(ON, "", NOW)
        connect.assert_not_called()

    def test_no_model_is_asked(self):
        self.store({"p": 4, "q": 1}, product(1, 4, 4, 4), LOW_Q)
        never = mock.Mock(side_effect=AssertionError)
        with mock.patch.multiple(summary_model, choose=never, question=never, ask=never):
            made = of_day(self.page())
        never.assert_not_called()
        self.assertEqual(made["made_by"], "rules")

    def test_the_names(self):
        now = {"data": LISTED}
        names = ratings_page.Names(lambda: now["data"])
        self.assertEqual({**names}, {"p": "Place P", "q": "Place Q"})
        now["data"] = {"places": LISTED["places"][:1]}
        self.assertEqual(({**names}, len(names)), ({"p": "Place P"}, 1))


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class InPostgres(Case):
    def setUp(self):
        if "127.0.0.1" not in URL:
            self.fail("the tests drop a schema, so they run on 127.0.0.1 only")
        super().setUp()
        self.db = forecast_loop.connect(URL)
        self.addCleanup(self.db.close)
        self.db.execute("DROP SCHEMA public CASCADE")
        self.db.execute("CREATE SCHEMA public")
        self.read = partial(forecast_page.read, ON, URL, center=SAMPLE)

    def fill(self):
        from ski_planner import postgres

        with postgres.PostgresStore(URL) as store:
            store.migrate()
        self.rows = forecast_store.PostgresRows(self.db, SAMPLE)
        self.store({"p": 4, "q": 1}, product(1, 4, 4, 4), LOW_Q)

    def test_no_table_and_no_row(self):
        page = self.page()
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertEqual(set(held(of_day(page))), {"p", "q"})
        self.assertTrue(all(high for high, _ in held(of_day(page)).values()))
        self.fill()
        self.assertEqual(self.page()["avalanche_state"], "ok")
        self.db.execute("DELETE FROM forecast_copy")
        page = self.page()
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertTrue(all(high for high, _ in held(of_day(page)).values()))
        self.assert_no_level(page)

    def test_a_high_and_its_cost(self):
        self.fill()
        with mock.patch.object(forecast_loop, "connect", wraps=forecast_loop.connect) as connect:
            page = self.page()
        self.assertEqual(connect.call_count, 1)  # for all days
        self.assertIn(("p", "High"), shown(of_day(page)))
        times = []
        for _ in range(50):
            began = time.perf_counter()
            self.read(NOW)
            times.append(1000 * (time.perf_counter() - began))
        times.sort()
        print(
            f"one read of the copy: {times[25]:.1f} ms, the slowest {times[-1]:.1f} ms",
            file=sys.stderr,
        )
        self.assertLess(times[25], 1000 * ratings_page.WAIT_S)

    def test_a_slow_database(self):
        """Somebody holds the table. The page answers, and says "missing"."""
        self.fill()
        with forecast_loop.connect(URL) as other, other.transaction():
            other.execute("LOCK TABLE forecast_copy IN ACCESS EXCLUSIVE MODE")
            began = time.monotonic()
            page = self.page(wait_s=0.5)
            self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(page["avalanche_state"], "missing")
        self.assertEqual(credits(of_day(page)), [])
        self.assertEqual(self.page()["avalanche_state"], "ok")


if __name__ == "__main__":
    unittest.main()
