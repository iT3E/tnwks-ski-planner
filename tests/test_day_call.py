"""Resort or backcountry: the rule, its fixed parts under all weights, and the two addresses."""

import itertools
import json
import tempfile
import threading
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

import fakes  # noqa: F401
import test_web
from test_poc import REGISTER, sources

from ski_planner import (
    backcountry_page,
    day_call,
    forbidden_words,
    open_meteo,
    poc,
    rules,
    skiday,
)
from ski_planner.backcountry.place import PLACE_INCOMPLETE
from ski_planner.backcountry.words import HIGH_MAY_APPLY, NO_CALL_TODAY
from ski_planner.day_call import A_LOT, MATTERS, NO, Danger, Resort, Tour
from ski_planner.web import api, backcountry_sample, day_call_page, server

DAY = date(2027, 1, 5)  # a Tuesday
NOW = datetime(2027, 1, 4, 20, tzinfo=UTC)
LATER = NOW + timedelta(hours=20)
CENTERS = rules.CENTERS
CASES = Path(__file__).resolve().parent.parent / "web" / "src" / "lib" / "closest.cases.json"
HUGE = (10**400, -(10**400), float("inf"), float("-inf"), float("nan"), 1e308)
LOW, MODERATE, CONSIDERABLE = (Danger("ranked", n, LATER) for n in (1, 2, 3))
HIGHS = (Danger("high", 4, LATER), Danger("high", 5, LATER), Danger("high"))
NOT_A_GO = (Danger(), *(Danger("not_ranked", n, LATER) for n in (1, 2, 3)))
ALL_WEIGHTS = [
    dict(zip(day_call.DEFAULT_WEIGHTS, chosen, strict=True))
    for chosen in itertools.product(
        *(
            (MATTERS, A_LOT) if factor == day_call.DANGER else (NO, MATTERS, A_LOT)
            for factor in day_call.DEFAULT_WEIGHTS
        )
    )
]


def even(value):
    return dict.fromkeys(CENTERS, value)


def resort(snow="4.0", drive=120, gust=20):
    return Resort("hill", drive, even(Decimal(snow)), even(gust))


def tour(snow="4.0", drive=120, gust=20, place="creek", route="a"):
    return Tour(place, route, drive, even(Decimal(snow)), even(gust))


def decide(here=None, there=None, danger=MODERATE, ready=True, day=DAY, passes=(), **weights):
    chosen = {**day_call.DEFAULT_WEIGHTS, **weights}
    here, there = here or resort(), there or tour()
    return day_call.decide(here, there, danger, chosen, day, ready, passes)


def fact(call, factor):
    return next(f for f in call.facts if f.factor == factor)


# The tour far ahead, a little ahead, even and behind.
PAIRS = (
    (resort("0.0", 300), tour("12.0", 30)),
    (resort("4.0", 150), tour("6.0", 120)),
    (resort(), tour()),
    (resort("6.0", 60, 60), tour("4.0", 120, 45)),
)


class AllWeights(unittest.TestCase):
    """No weight can change the fixed parts."""

    def each(self, dangers, ready=(True, None, False)):
        for weights, pair, danger, is_ready, passes, day in itertools.product(
            ALL_WEIGHTS, PAIRS, dangers, ready, (None, (), ("hill",)), (DAY, date(2027, 1, 9))
        ):
            yield danger, is_ready, day_call.decide(*pair, danger, weights, day, is_ready, passes)

    def test_there_are_all_of_them(self):
        self.assertEqual(len(ALL_WEIGHTS), 3**5 * 2)

    def test_high_is_a_resort_day(self):
        calls = {(c.call, c.reason, c.facts) for *_, c in self.each(HIGHS)}
        self.assertEqual(calls, {("resort", "high_danger", ())})

    def test_no_rating_or_no_rank_is_never_a_go(self):
        seen = set()
        for _, is_ready, call in self.each(NOT_A_GO):
            seen.add(call.call)
            if is_ready is not False:
                self.assertIn("danger_not_known", call.conditions)
        self.assertEqual(seen, {"resort", "close", "backcountry_if"})

    def test_a_group_that_is_not_ready_never_goes(self):
        for _, is_ready, call in self.each((LOW, MODERATE, CONSIDERABLE), (None, False)):
            self.assertNotEqual(call.call, "backcountry")
            if is_ready is False:
                self.assertEqual((call.call, call.reason), ("resort", "group_not_ready"))
            else:
                self.assertIn("group_not_answered", call.conditions)

    def test_considerable_always_counts_against_the_tour(self):
        for weights, pair, passes in itertools.product(ALL_WEIGHTS, PAIRS, (None, (), ("hill",))):
            scores = [
                day_call.decide(*pair, d, weights, DAY, True, passes).score
                for d in (MODERATE, CONSIDERABLE)
            ]
            heavier = 2 if weights[day_call.DANGER] == A_LOT else 1
            self.assertEqual(scores[0] - scores[1], heavier)

    def test_more_snow_at_the_tour_always_carries_the_sentence(self):
        for weights, danger in itertools.product(ALL_WEIGHTS, (LOW, CONSIDERABLE, *NOT_A_GO)):
            for snow in ("4.1", "9.0"):
                call = day_call.decide(resort(), tour(snow), danger, weights, DAY, True)
                self.assertIn("snow_raises_danger", call.warnings)

    def test_a_weight_that_gets_past_the_checks_cannot_take_the_danger_out(self):
        call = decide(danger=CONSIDERABLE, avalanche_danger=NO)
        self.assertEqual(call.score, -1)


class Sizes(unittest.TestCase):
    def size(self, factor, **more):
        found = fact(decide(**more), factor)
        return found.side, found.size

    def test_new_snow(self):
        for there, expected in (
            ("5.9", (None, 0)),
            ("6.0", ("backcountry", 1)),
            ("9.9", ("backcountry", 1)),
            ("10.0", ("backcountry", 2)),
            ("2.1", (None, 0)),
            ("2.0", ("resort", 1)),
        ):
            self.assertEqual(self.size("new_snow", there=tour(there)), expected, there)
        most = self.size("new_snow", here=resort("0.0"), there=tour("6.0"), new_snow=A_LOT)
        self.assertEqual(most, ("backcountry", 4))
        self.assertEqual(self.size("new_snow", there=tour("20.0"), new_snow=NO), (None, 0))

    def test_drive(self):
        for minutes, expected in (
            (95, (None, 0)),
            (90, ("backcountry", 1)),
            (145, (None, 0)),
            (150, ("resort", 1)),
        ):
            self.assertEqual(self.size("drive", there=tour(drive=minutes)), expected, minutes)

    def test_wind_counts_at_the_tour_only(self):
        self.assertEqual(self.size("wind", there=tour(gust=39)), (None, 0))
        self.assertEqual(self.size("wind", there=tour(gust=40)), ("resort", 1))
        self.assertEqual(self.size("wind", here=resort(gust=80)), (None, 0))
        gusty = Tour("creek", "a", 120, even(Decimal(4)), {**even(10), "dwd": 41})
        self.assertEqual(self.size("wind", there=gusty), ("resort", 1), "the strongest one")

    def test_danger(self):
        for danger, expected in (
            (LOW, (None, 0)),
            (MODERATE, (None, 0)),
            (CONSIDERABLE, ("resort", 1)),
            (Danger("not_ranked", 3, LATER), ("resort", 1)),
        ):
            self.assertEqual(self.size("avalanche_danger", danger=danger), expected)

    def test_weekend_and_ticket_count_only_when_the_group_says_so(self):
        saturday = date(2027, 1, 9)
        self.assertEqual(self.size("weekend_or_holiday", day=saturday), (None, 0))
        found = self.size("weekend_or_holiday", day=saturday, weekend_or_holiday=MATTERS)
        self.assertEqual(found, ("backcountry", 1))
        self.assertEqual(self.size("weekend_or_holiday", weekend_or_holiday=A_LOT), (None, 0))
        self.assertEqual(self.size("ticket_cost"), (None, 0))
        self.assertEqual(self.size("ticket_cost", ticket_cost=MATTERS), ("backcountry", 1))
        has = self.size("ticket_cost", ticket_cost=A_LOT, passes=("hill",))
        self.assertEqual(has, (None, 0))

    def test_the_call_follows_the_sum(self):
        self.assertEqual(decide(there=tour("6.0")).call, "backcountry")
        self.assertEqual(decide(there=tour("6.0")).edge, "small")
        self.assertEqual(decide(there=tour("10.0")).edge, "clear")
        self.assertEqual(decide(there=tour("2.0")).call, "resort")
        even_out = decide(there=tour("6.0", drive=150))
        self.assertEqual((even_out.call, even_out.score, even_out.edge), ("close", 0, None))


class Missing(unittest.TestCase):
    def test_it_counts_for_nobody_and_is_marked(self):
        nothing = Tour("creek", "a", 120, even(None), even(None))
        call = decide(there=nothing, passes=None, ticket_cost=A_LOT, new_snow=A_LOT, wind=A_LOT)
        for factor in ("new_snow", "wind", "ticket_cost"):
            found = fact(call, factor)
            self.assertEqual((found.missing, found.side, found.size), (True, None, 0), factor)
        self.assertIn("facts_missing", call.warnings)
        self.assertEqual(call.call, "close")

    def test_only_forecasts_of_both_sides_are_compared(self):
        here = Resort("hill", 120, {**even(Decimal(1)), "ecmwf": None}, even(5))
        there = Tour("creek", "a", 120, {**even(Decimal(1)), "ecmwf": Decimal(30)}, even(5))
        self.assertEqual(fact(decide(here, there), "new_snow").tour, Decimal(1))
        two = {c: Decimal(1) for c in CENTERS[:2]}
        few = decide(there=Tour("creek", "a", 120, two, even(5)))
        self.assertTrue(fact(few, "new_snow").missing)

    def test_one_side_or_none(self):
        weights = day_call.DEFAULT_WEIGHTS

        def call(here, there, danger=MODERATE):
            found = day_call.decide(here, there, danger, weights, DAY, True)
            return found.call, found.reason

        self.assertEqual(call(None, None), ("no_call", "nothing_in_reach"))
        self.assertEqual(call(resort(), None), ("resort", "no_tour_fits"))
        self.assertEqual(call(None, tour()), ("no_call", "no_resort"), "a tour alone is no go")
        self.assertEqual(call(None, tour(), HIGHS[0]), ("resort", "high_danger"))


class Forecasts(unittest.TestCase):
    def again(self, there, **more):
        rest = (MODERATE, day_call.DEFAULT_WEIGHTS, DAY, True, ())
        call = day_call.decide(resort(), there, *rest)
        return day_call.with_each_forecast(call, resort(), there, *rest, **more)

    def test_it_says_how_many_give_another_call(self):
        votes = dict(zip(CENTERS, map(Decimal, (7, 7, 7, 4, 1)), strict=True))
        call = self.again(Tour("creek", "a", 120, votes, even(5)))
        self.assertEqual(call.call, "backcountry")
        self.assertEqual(call.each["dwd"], "close")
        self.assertEqual(call.each["ukmo"], "resort")
        self.assertEqual(call.others, 2)
        self.assertEqual(self.again(tour("7.0")).others, 0)

    def test_each_forecast_brings_its_own_gusts_only(self):
        call = self.again(Tour("creek", "a", 120, even(Decimal(4)), {**even(10), "ecmwf": 45}))
        self.assertEqual(call.call, "resort")
        self.assertEqual(call.each, {**dict.fromkeys(CENTERS, "close"), "ecmwf": "resort"})
        self.assertEqual(call.others, 4)

    def test_it_needs_three_and_a_sum(self):
        two = {c: Decimal(1) for c in CENTERS[:2]}
        self.assertEqual(self.again(Tour("creek", "a", 120, two, even(5))).each, {})
        high = day_call.Call("resort", "high_danger")
        self.assertIs(day_call.with_each_forecast(high, None, None), high)


def item(place="creek", level=2, rank=1, until=LATER, rank_until=LATER, high=None):
    return {
        "place": place,
        "rank": rank,
        "published": None if level is None else {"danger": level, "word": "x", "credits": []},
        "high": high,
        "remove_after": until and until.isoformat(),
        "remove_rank_after": rank_until and rank_until.isoformat(),
    }


def part(*ranked, text="Lowest first", high=(), others=(), failed=(), missing=None):
    return {
        "call": {"text": text},
        "ranked": list(ranked),
        "high_or_extreme": list(high),
        "not_ranked": list(others),
        "failed_checks": list(failed),
        "list_missing": missing,
    }


class Ratings(unittest.TestCase):
    def state(self, lists):
        found = day_call.danger_of(lists, "creek", NOW)
        return found.state, found.level

    def test_a_rank_and_a_level(self):
        self.assertEqual(self.state(part(item())), ("ranked", 2))
        self.assertEqual(self.state(part(others=[item(rank=None)])), ("not_ranked", 2))
        early = NOW + timedelta(hours=1)
        found = day_call.danger_of(part(item(rank_until=early)), "creek", NOW)
        self.assertEqual(found.until, early)

    def test_every_doubt_is_not_known(self):
        for name, lists in {
            "the part is off": None,
            "another place": part(item("lake")),
            "no rating": part(others=[item(level=None)]),
            "the rating has ended": part(item(until=NOW)),
            "a rating with no end": part(item(until=None)),
            "an odd level": part(item(level=0)),
            "a level that is no number": part(item(level=True)),
            "a failed check": part(item(), failed=["x"]),
            "no list": part(item(), missing="x"),
            "in two lists": part(item(), others=[item()]),
        }.items():
            self.assertEqual(self.state(lists), ("not_known", None), name)

    def test_no_call_for_this_day_takes_the_go_away(self):
        self.assertEqual(day_call.NO_CALL_TODAY, NO_CALL_TODAY)
        for text in (NO_CALL_TODAY, "", None):
            found = day_call.danger_of(part(item(), text=text), "creek", NOW)
            self.assertFalse(found.can_go, text)
        self.assertFalse(day_call.danger_of(part(item(rank_until=NOW)), "creek", NOW).can_go)

    def test_the_end_of_a_high_is_kept(self):
        lists = part(others=[item(rank=None, high={"text": "x"})])
        self.assertEqual(day_call.danger_of(lists, "creek", NOW), Danger("high", None, LATER))

    def test_a_high_counts_first(self):
        warned = item(level=None, rank=None, until=None, high={"text": "x"})
        for lists in (
            part(high=[item(level=4, rank=None)]),
            part(item(level=5)),
            part(high=[item(level=4, rank=None, until=None)]),
            part(others=[warned], text=NO_CALL_TODAY, failed=["x"]),
            part(item(), others=[warned]),
        ):
            self.assertEqual(self.state(lists)[0], "high")


class Closest(unittest.TestCase):
    def test_the_drive_and_never_the_danger(self):
        near, far = tour(drive=60, place="near"), tour(drive=65, place="far", snow="20.0")
        self.assertEqual(day_call.closest([(far, LOW), (near, HIGHS[0])])[0], near)
        self.assertEqual(day_call.closest([(far, HIGHS[0]), (near, LOW)])[0], near)
        self.assertIsNone(day_call.closest([]))

    def test_an_equal_drive_never_hides_a_high(self):
        ordered = [HIGHS[0], Danger(), CONSIDERABLE, MODERATE, LOW]
        for n, worse in enumerate(ordered):
            for other in ordered[n + 1 :]:
                pair = [(tour(place="a"), other), (tour(place="b"), worse)]
                self.assertEqual(day_call.closest(pair)[1], worse)
        held = Danger("not_ranked", 2, LATER)
        pair = [(tour(place="a"), MODERATE), (tour(place="b"), held)]
        self.assertEqual(day_call.closest(pair)[1], held, "the same level, and no rank")

    def test_the_closest_resort_when_there_is_no_pick(self):
        """With equal drives the one with more snow, then the ID, as in the resort call."""
        inputs = [
            rules.Resort(id=i, votes=even(Decimal(snow)), drives={"0": 60})
            for i, snow in (("a", "0.5"), ("c", "1.0"), ("b", "1.0"))
        ]
        side, is_pick, _ = day_call_page._resort_side(inputs, {"0": 120}, {})
        self.assertEqual((side.id, is_pick), ("b", False))

    def test_a_resort_out_of_reach_is_not_one_with_no_known_drive(self):
        for minutes, known in ((None, False), (121, True), (rules.NO_ROUTE, True)):
            inputs = [rules.Resort(id="a", votes=even(Decimal(5)), drives={"0": minutes})]
            found = day_call_page._resort_side(inputs, {"0": 120}, {})
            self.assertEqual(found, (None, False, known), minutes)


class Calendar(unittest.TestCase):
    def test_days(self):
        for text, expected in {
            "2027-01-09": True,
            "2027-01-10": True,
            "2027-01-11": False,
            "2027-01-18": True,  # third Monday
            "2027-02-15": True,
            "2026-11-26": True,
            "2026-11-27": False,  # no federal holiday
            "2026-12-25": True,
            "2026-12-24": False,
            "2027-12-24": True,  # the 25th is a Saturday
            "2027-12-31": True,  # the 1st of January 2028 is a Saturday
            "2026-12-31": False,
        }.items():
            found = day_call.is_weekend_or_holiday(date.fromisoformat(text))
            self.assertEqual(found, expected, text)


class Fits(unittest.TestCase):
    """The same limits as fitsKind in web/src/lib/flow.ts."""

    def test_kinds(self):
        def route(climb=None, terrain=None):
            return {"climb": climb and {"ft": climb}, "terrain_class": {"class": terrain}}

        def weather(fresh, gust):
            forecasts = {c: {"gust_mph": gust} for c in CENTERS}
            return {"fresh_snow_in": {"median": fresh}, "forecasts": forecasts}

        for kind, given, day, expected in (
            ("any", {}, None, True),
            ("gentler", route(5000, "simple"), None, True),
            ("gentler", route(100, "challenging"), None, False),
            ("gentler", {}, None, False),
            ("chill", route(1500, "challenging"), None, True),
            ("chill", route(1501, "simple"), None, False),
            ("chill", route(900, "complex"), None, False),
            ("chill", route(None, "simple"), None, False),
            ("workout", route(3000), None, True),
            ("workout", route(2999), None, False),
            ("fresh", {}, weather(4, 39), True),
            ("fresh", {}, weather(3.9, 10), False),
            ("fresh", {}, weather(9, 40), False),
            ("fresh", {}, weather(9, None), False),
            ("fresh", {}, None, False),
        ):
            self.assertEqual(day_call.fits(kind, given, day), expected, (kind, given))


# --- the addresses -----------------------------------------------------------------


def question(starts=(test_web.OLYMPIA,), ready=True, passes=None, kind="any", day="", **weights):
    return {
        "date": day or "2026-12-31",
        "starts": list(starts),
        "kind": kind,
        "weights": {**day_call.DEFAULT_WEIGHTS, **weights},
        "group": {"gear_and_training": ready, "passes": passes},
    }


class Folder:
    """Real places in the form of the collector: the example, without its mark."""

    def __init__(self, **changes):
        self.data = json.loads(test_web.PLACES.read_text())
        del self.data["sample"]
        self.data["run_at"] = "2026-12-30T22:57:00Z"
        self.data |= changes

    def get(self):
        return self.data


class Http(unittest.TestCase):
    setUp, ask = test_web.Http.setUp, test_web.Http.ask

    def post(self, body, path=day_call_page.PATH):
        answer, found = self.ask("POST", path, json.dumps(body))
        return answer.status, json.loads(found)

    def test_with_no_list_there_is_no_comparison(self):
        status, found = self.post(question())
        self.assertEqual((status, found["call"], found["reason"]), (200, "no_call", "no_tour_list"))
        self.assertEqual((found["facts"], self.router.asked), ([], []))

    def test_an_example_list_never_meets_a_real_resort(self):
        self.server.places = Folder(sample="Invented")
        self.assertEqual(self.post(question())[1]["reason"], "no_tour_list")

    def test_the_sample_has_no_address_here(self):
        self.assertEqual(self.post(question(), day_call_page.SAMPLE_PATH)[0], 404)
        self.assertEqual(self.ask("GET", day_call_page.SAMPLE_PATH)[0].status, 404)
        self.assertEqual(self.ask("GET", day_call_page.PATH)[0].status, 405)

    def test_real_sides(self):
        self.server.places = Folder()
        status, found = self.post(question(starts=[{**test_web.OLYMPIA, "limit_min": 600}]))
        self.assertEqual(status, 200)
        self.assertFalse(found["sample"])
        self.assertEqual(found["reason"], "compared")
        self.assertNotEqual(found["call"], "backcountry", "the avalanche part is off")
        self.assertEqual(found["conditions"][0]["code"], "danger_not_known")
        self.assertEqual([f["factor"] for f in found["facts"]], list(day_call.LABELS))
        self.assertEqual(found["danger"]["state"], "not_known")
        places = self.server.places.get()["places"]
        chosen = next(p for p in places if p["id"] == found["tour"]["place"])
        votes = next(d for d in chosen["days"] if d["date"] == "2026-12-31")["before"]["votes"]
        known = [Decimal(str(v["snow_in"])) for v in votes.values() if v]
        self.assertEqual(found["facts"][0]["tour"]["value"], float(rules.median_in(known)))

    def test_the_resort_is_the_pick_of_the_resort_page(self):
        self.server.places = Folder()
        for day in ("2026-12-31", "2027-01-01"):
            starts = [{**test_web.OLYMPIA, "limit_min": 300}]
            _, page = self.ask("POST", "/api/call", json.dumps({"date": day, "starts": starts}))
            pick = json.loads(page)["pick"]
            found = self.post(question(starts, day=day))[1]["resort"]
            self.assertEqual(found["is_pick"], pick is not None)
            if pick:
                self.assertEqual(found["id"], pick)

    def test_old_forecasts_and_a_router_that_is_gone(self):
        self.server.places = Folder(run_at="2026-12-29T00:00:00Z")
        self.assertEqual(self.post(question())[1]["reason"], "forecasts_too_old")
        self.server.places = Folder()
        self.router.error = "no_connection"
        self.assertEqual(self.post(question())[1]["reason"], "drives_not_known")

    def test_the_minutes_of_the_others_stay_hidden(self):
        """Both orders, so the first start has the longest drive in one of them only."""
        self.server.places = Folder()
        pair = [{**s, "limit_min": 600} for s in (test_web.OLYMPIA, test_web.YAKIMA)]
        ends = {r["id"]: (r["lat"], r["lon"]) for r in test_web.data()["resorts"]}
        shown = set()
        for first, second in (pair, pair[::-1]):
            found = self.post(question([first, second]))[1]
            self.assertIn("longest one of your group", found["text"])
            end = ends[found["resort"]["id"]]
            own = test_web.StubRouter().drive((first["lat"], first["lon"]), end, 0, ())[0]
            self.assertEqual(found["resort"]["drive_min"], own)
            shown.add(own)
        self.assertEqual(len(shown), 2)

    def test_wrong_questions(self):
        good = question()
        for change, code in (
            ({"kind": "best"}, "wrong_kind"),
            ({"kind": ["any"]}, "wrong_kind"),
            ({"weights": {}}, "wrong_weights"),
            ({"weights": {**good["weights"], "wind": "never"}}, "wrong_weight"),
            ({"weights": {**good["weights"], "wind": []}}, "wrong_weight"),
            ({"weights": {**good["weights"], "avalanche_danger": "no"}}, "wrong_weight"),
            ({"group": {}}, "wrong_group"),
            ({"group": {"gear_and_training": 1, "passes": None}}, "wrong_group"),
            ({"group": {"gear_and_training": True, "passes": "x"}}, "wrong_group"),
            ({"group": {"gear_and_training": True, "passes": [1]}}, "wrong_group"),
            ({"starts": []}, "wrong_number_of_starts"),
            ({"date": "2030-01-01"}, "no_such_day"),
            ({"more": 1}, "wrong_fields"),
        ):
            self.assertEqual(self.post({**good, **change}), (400, {"error": code}), change)
        self.assertEqual(self.post(None), (400, {"error": "wrong_fields"}))

    def test_a_number_that_is_too_large_is_refused(self):
        self.server.places = Folder()
        codes = {"lat": "start_outside_the_area", "lon": "start_outside_the_area"}
        codes["limit_min"] = "wrong_limit"
        for (field, code), value in itertools.product(codes.items(), HUGE):
            starts = [{**test_web.OLYMPIA, field: value}]
            plain = {"date": "2026-12-31", "starts": starts}
            for path, body in (
                ("/api/call", plain),
                ("/api/place-drives", plain),
                (day_call_page.PATH, question(starts)),
            ):
                self.assertEqual(self.post(body, path), (400, {"error": code}), (path, field))

    def test_a_length_that_is_too_large_is_refused(self):
        for length in ("4097", "9" * 5000, "0" * 5000, "-1", "1e3"):
            head = {"Content-Type": "application/json", "Content-Length": length}
            answer, body = self.ask("POST", day_call_page.PATH, b"", head)
            self.assertEqual((answer.status, json.loads(body)), (413, {"error": "wrong_size"}))

    def test_it_says_when_the_tours_are_older(self):
        for run_at, age in (
            ("2026-12-30T22:57:00Z", None),
            ("2026-12-30T22:56:31Z", None),
            ("2026-12-30T23:20:00Z", None),
            ("2026-12-30T22:56:00Z", "1 min"),
            ("2026-12-30T21:57:00Z", "1 h"),
            ("2026-12-30T06:37:00Z", "16 h 20 min"),
        ):
            self.server.places = Folder(run_at=run_at)
            found = self.post(question())[1]
            self.assertEqual(found["read_at"], {"resorts": "2026-12-30T22:57:00Z", "tours": run_at})
            older = [w["text"] for w in found["warnings"] if w["code"] == "tours_older"]
            text = f"The forecasts for the tours are {age} older than the ones for the resorts."
            self.assertEqual(older, [text] if age else [], run_at)

    def test_a_time_in_the_future_gives_no_age(self):
        """The call and its facts stay the same. Only the warnings and the two times differ."""

        def ask(resorts, tours):
            data = json.loads(test_web.EXAMPLE.read_text())
            self.results.write_text(json.dumps({**data, "run_at": resorts}))
            self.server.places = Folder(run_at=tours)
            found = self.post(question())[1]
            said = {w["code"]: w["text"] for w in found.pop("warnings")}
            self.assertEqual(found.pop("read_at"), {"resorts": resorts, "tours": tours})
            return found, said

        good, at_now = "2026-12-30T22:57:00Z", "2026-12-30T23:30:00Z"
        late, far = "2026-12-30T23:30:01Z", "2031-01-01T00:00:00Z"
        same, said = ask(good, good)
        self.assertNotIn("time_not_right", said)
        self.assertNotIn("time_not_right", ask(at_now, at_now)[1])
        for resorts, tours, which in (
            (good, late, "the tours"),
            (good, far, "the tours"),
            (far, good, "the resorts"),
            (far, late, "the resorts and the tours"),
        ):
            found, said = ask(resorts, tours)
            self.assertEqual(found, same)
            self.assertNotIn("tours_older", said, "no wrong age")
            text = f"The time of the forecasts for {which} is in the future. "
            self.assertEqual(
                said["time_not_right"],
                text + "That can not be right, so nobody knows how old they are.",
            )

    def test_the_log_has_nothing_of_the_group(self):
        """The server writes the line after the answer, so the test waits for it."""
        self.server.places = Folder()
        lines, written = [], threading.Event()

        def info(text, *values):
            lines.append(text % values)
            written.set()

        with mock.patch.object(server.log, "info", info):
            self.post(question(passes=["mt-bachelor"], ready=False))
            self.assertTrue(written.wait(5))
        self.assertEqual(len(lines), 1)
        self.assertIn("/api/day-call 200", lines[0])
        for part_of_it in ("bachelor", "47.04", "gear", "any"):
            self.assertNotIn(part_of_it, lines[0])


class Sample(unittest.TestCase):
    now = datetime(2027, 1, 2, 10, tzinfo=UTC)

    def setUp(self):
        self.data = backcountry_sample.SampleDays(lambda: self.now).get()
        self.dates = [d["ski_day"] for d in self.data["days"]]

    def one(self, n, town="city", limit=240, **more):
        starts = [{"town": town, "limit_min": limit}]
        body = json.dumps(question(starts, day=self.dates[n], **more)).encode()
        asked = day_call_page.parse(body, is_sample=True)
        return day_call_page.make_sample(asked, self.data, self.now)

    def every(self):
        for n, town, ready, kind, limit in itertools.product(
            range(5),
            ("city", "town", "harbor"),
            (True, False, None),
            day_call.KINDS,
            (60, 120, 240),
        ):
            yield self.one(n, town, limit, ready=ready, kind=kind, ticket_cost=A_LOT, passes=[])

    def test_a_high_that_is_only_possible_names_no_level(self):
        seen = set()
        for a in self.every():
            if a["reason"] != "high_danger":
                self.assertNotIn("A High may apply at", a["text"])
                continue
            level = a["danger"]["level"]
            seen.add(level)
            self.assertEqual((a["call"], a["tour"]), ("resort", None))
            if level is None:
                self.assertTrue(a["text"].startswith("A High may apply at the closest tour"))
                self.assertIn("We cannot tell", a["text"])
                self.assertIsNone(a["danger"]["word"])
                texts = [a["headline"], a["text"], *(w["text"] for w in a["warnings"])]
                self.assertNotRegex(" ".join(texts), "Extreme|High or|is High")
            else:
                self.assertIn("is High or Extreme", a["text"])
        self.assertLessEqual({None, 4}, seen)

    def test_a_place_with_gaps_says_that_a_high_may_apply(self):
        """With a High in force and without one, so the sentence tells nothing of its own."""
        self.assertEqual(
            day_call_page._sentence(day_call_page.WARNINGS["high_may_apply"]), HIGH_MAY_APPLY
        )
        self.assertEqual(day_call_page.PLACE_INCOMPLETE, PLACE_INCOMPLETE)
        days = {bool(d["call"]["sources"]): n for n, d in enumerate(self.data["days"])}
        self.assertEqual(set(days), {True, False})
        for n in days.values():
            a = self.one(n, "harbor")
            self.assertEqual((a["tour"]["place"], a["danger"]["state"]), ("ridge", "not_known"))
            self.assertIn({"code": "high_may_apply", "text": HIGH_MAY_APPLY}, a["warnings"])
            self.assertNotEqual(a["call"], "backcountry")
            self.assertEqual(a["conditions"][0]["code"], "danger_not_known")
        for a in self.every():
            codes = [w["code"] for w in a["warnings"]]
            is_there = a["tour"] is not None and a["tour"]["place"] == "ridge"
            self.assertEqual("high_may_apply" in codes, is_there)

    def test_after_a_failed_check_a_place_with_gaps_still_says_it(self):
        codes = [backcountry_page.reason(c) for c in ("check_failed", "place_incomplete")]
        for d in self.data["days"]:
            bare = [
                {**backcountry_page._bare(i, i, "check_failed", None), "reasons": codes[:n]}
                for i, n in (("ridge", 2), ("hut", 1))
            ]
            d.update(ranked=[], high_or_extreme=[], not_ranked=bare, failed_checks=["x"])
            d["call"]["text"] = NO_CALL_TODAY
        for town, place, is_there in (("harbor", "ridge", True), ("city", "hut", False)):
            a = self.one(0, town)
            self.assertEqual((a["tour"]["place"], a["danger"]["state"]), (place, "not_known"))
            said = {"code": "high_may_apply", "text": HIGH_MAY_APPLY} in a["warnings"]
            self.assertEqual(said, is_there)
            self.assertNotEqual(a["call"], "backcountry")

    def test_a_rating_that_has_ended_leaves_nothing_behind(self):
        for lists in ("ranked", "high_or_extreme", "not_ranked"):
            for x in self.data["days"][0][lists]:
                x["remove_after"] = self.now.isoformat()
        a = self.one(0)
        self.assertEqual(a["tour"]["place"], "hut")
        rest = {k: v for k, v in a["danger"].items() if k != "official_forecast"}
        none = {"state": "not_known", "level": None, "word": None, "credits": []}
        self.assertEqual(rest, none)

    def test_a_high_stays_one_when_drives_are_not_known(self):
        body = json.dumps(question([{"town": "city", "limit_min": 240}], day=self.dates[0]))
        asked = day_call_page.parse(body.encode(), is_sample=True)
        sides = day_call_page.Sides(
            None, [(tour(), HIGHS[0])], {}, {}, {}, drives_missing=2, resort_drives_known=False
        )
        a = day_call_page._compare(asked, sides)
        self.assertEqual((a["call"], a["reason"], a["warnings"]), ("resort", "high_danger", []))

    def test_the_drive_of_a_group(self):
        """The numbers, the side and the sentence are all about the longest drive. A number shows
        only when the first start has that drive."""
        seen, sides = set(), set()
        towns = self.data["drives"]
        for pair in itertools.permutations(towns, 2):
            starts = [{"town": t, "limit_min": 600} for t in pair]
            body = json.dumps(question(starts, day=self.dates[0])).encode()
            a = day_call_page.make_sample(day_call_page.parse(body, True), self.data, self.now)
            drive = a["facts"][1]
            resorts = [day_call_page.day_call_sample.DRIVES[t][a["resort"]["id"]] for t in pair]
            tours = [towns[t][a["tour"]["place"]][a["tour"]["route"]] for t in pair]
            for side, minutes in (("resort", resorts), ("tour", tours)):
                shown = minutes[0] if minutes[0] == max(minutes) else None
                self.assertEqual(drive[side]["value"], shown, pair)
                self.assertEqual(drive[side]["text"] == "not known", False)
                self.assertEqual(a[side]["drive_min"], minutes[0], "the own minutes")
                seen.add(shown is None)
            more = max(resorts) - max(tours)
            expected = None if abs(more) < 30 else "backcountry" if more > 0 else "resort"
            self.assertEqual((drive["side"], drive["missing"]), (expected, False))
            words = {
                None: "The longest drives of your group are less than 30 minutes apart, "
                "so it counts for nobody.",
                "resort": "The longest drive of your group is shorter to the resort.",
                "backcountry": "The longest drive of your group is shorter to the tour.",
            }
            self.assertEqual(drive["text"], words[drive["side"]], pair)
            sides.add(drive["side"])
        self.assertEqual(seen, {True, False})
        for side, words in (("resort", "to the resort."), ("backcountry", "to the tour.")):
            one = day_call.Fact("drive", MATTERS, side, 1)
            self.assertTrue(day_call_page._sentence(day_call_page._why(one, True)).endswith(words))
        self.assertIn("backcountry", sides)
        alone = self.one(0)["facts"][1]
        self.assertNotIn("group", alone["text"])
        self.assertEqual(alone["tour"]["value"], 70)

    def test_the_closest_tour_is_closest_for_the_group(self):
        """One start is near to the first place, and the other start is far from it."""
        places = [
            {"id": i, "name": i, "five_days": [], "routes": [{"id": "r", "name": "r"}]}
            for i in ("near", "even")
        ]
        asked = day_call_page.parse(
            json.dumps(
                question(
                    [{"town": t, "limit_min": 240} for t in ("city", "town")], day="2027-01-05"
                )
            ).encode(),
            is_sample=True,
        )
        drives = {"near": [20, 200], "even": [90, 95]}
        tours, own, *_ = day_call_page._tour_side(
            asked, places, lambda p, _: drives[p["id"]], lambda _: {}, None, self.now
        )
        self.assertEqual({t.place: t.drive_min for t, _ in tours}, {"near": 200, "even": 95})
        self.assertEqual(own["near", "r"], 20)
        self.assertEqual(day_call.closest(tours)[0].place, "even")

    def test_tours_with_no_known_drive_are_counted_and_named(self):
        for gaps in range(3):
            drives = {**self.data["drives"]["city"], "hut": {"hut-1": 70, "hut-2": 70}}
            for route in list(drives["glade"])[:gaps]:
                drives["glade"] = {**drives["glade"], route: None}
            data = {**self.data, "drives": {**self.data["drives"], "city": drives}}
            body = json.dumps(question([{"town": "city", "limit_min": 240}], day=self.dates[0]))
            asked = day_call_page.parse(body.encode(), is_sample=True)
            a = day_call_page.make_sample(asked, data, self.now)
            self.assertEqual(a["tour"]["drive_not_known"], gaps)
            codes = [w["code"] for w in a["warnings"]]
            self.assertEqual(codes.count("drives_missing"), int(gaps > 0))

    def test_no_known_drive_at_all_is_not_the_same_as_no_tour(self):
        none = {p: dict.fromkeys(routes) for p, routes in self.data["drives"]["city"].items()}
        data = {**self.data, "drives": {**self.data["drives"], "city": none}}
        body = json.dumps(question([{"town": "city", "limit_min": 240}], day=self.dates[0]))
        a = day_call_page.make_sample(day_call_page.parse(body.encode(), True), data, self.now)
        self.assertEqual((a["call"], a["reason"]), ("no_call", "drives_not_known"))

    def test_a_limit_that_is_too_large_is_refused(self):
        for value in HUGE:
            with self.assertRaisesRegex(api.BadRequest, "wrong_limit"):
                self.one(0, limit=value)

    def test_each_answer_can_be_seen(self):
        found = list(self.every())
        self.assertTrue(all(a["sample"] and a["sample_text"] for a in found))
        self.assertEqual(
            {a["call"] for a in found},
            {"resort", "backcountry", "backcountry_if", "close", "no_call"},
        )
        reasons = {a["reason"] for a in found}
        self.assertLessEqual(
            {"compared", "high_danger", "group_not_ready", "no_tour_fits"}, reasons
        )

    def test_no_side_is_over_the_limit(self):
        drives = self.data["drives"]["city"]
        nearest = min(m for routes in drives.values() for m in routes.values())
        self.assertEqual(self.one(0, limit=nearest)["tour"]["drive_min"], nearest)
        below = self.one(0, limit=nearest - 1)
        self.assertEqual((below["tour"], below["resort"]), (None, None))
        self.assertEqual(below["reason"], "nothing_in_reach")
        far = {"town": "harbor", "limit_min": 15}
        body = question([{"town": "city", "limit_min": 240}, far], day=self.dates[0])
        both = day_call_page.parse(json.dumps(body).encode(), is_sample=True)
        found = day_call_page.make_sample(both, self.data, self.now)
        self.assertEqual(found["reason"], "nothing_in_reach", "the limit of each start counts")

    def test_a_high_with_no_resort_in_the_drives(self):
        found = self.one(3, "town", 66)
        self.assertEqual(found["reason"], "high_danger")
        found = self.one(3, "town", 65) | {"n": 0}
        self.assertEqual(found["resort"]["id"], "sample-basin")
        call = day_call.Call("resort", "high_danger")
        self.assertEqual(day_call_page._words(call, False, False)[0], "No tour for this day")

    def test_what_every_answer_keeps(self):
        for a in self.every():
            level = (a["danger"] or {}).get("level")
            if a["call"] == "backcountry":
                self.assertIn(level, (1, 2, 3))
                self.assertEqual(a["conditions"], [])
                self.assertIn("avalanche forecast", a["text"])
            if a["call"] == "backcountry_if":
                self.assertTrue(a["conditions"])
                self.assertIn("only if", a["headline"])
            if a["call"] == "resort":
                self.assertNotIn("not a go", a["text"])
            if level is None and a["danger"]:
                self.assertEqual((a["danger"]["word"], a["danger"]["credits"]), (None, []))
            if a["call"] == "close" and a["conditions"]:
                self.assertIn("only if", a["text"])
            if a["reason"] in ("high_danger", "group_not_ready"):
                self.assertEqual((a["call"], a["tour"], a["facts"]), ("resort", None, []))
            if level is not None:
                self.assertTrue(a["danger"]["credits"], "never a level without its credit")
            self.assertEqual(len(a["facts"]) == 6, a["reason"] == "compared")

    def test_no_text_has_a_forbidden_word(self):
        texts = {day_call_page.READ_FORECAST, *day_call.LABELS.values()}
        for words in ("HEADLINES", "ONLY_IF", "CONDITIONS", "WARNINGS", "REASONS"):
            texts |= set(getattr(day_call_page, words).values())

        def read(value):
            for key, v in value.items():
                if isinstance(v, dict):
                    read(v)
                elif isinstance(v, list):
                    for one in v:
                        read(one)
                elif key in ("headline", "text", "label") and v:
                    texts.add(v)

        for a in self.every():
            read({k: v for k, v in a.items() if k != "danger"})
        self.assertGreater(len(texts), 40)
        for text in texts:
            self.assertFalse(forbidden_words.refused(text), text)
            self.assertFalse(forbidden_words.refused_in_backcountry(text), text)
            self.assertNotRegex(text.lower(), r"\bbest\b|\bcrowd")

    def test_its_towns_are_the_ones_of_the_places(self):
        self.assertEqual(
            [s["id"] for s in self.data["starts"]], list(day_call_page.day_call_sample.TOWNS)
        )
        with self.assertRaisesRegex(api.BadRequest, "wrong_town"):
            self.one(0, town="Olympia")

    def test_its_address(self):
        with tempfile.TemporaryDirectory() as folder:
            sample = backcountry_sample.SampleDays(lambda: self.now)
            args = (api.Results(Path(folder)), None, (), Path(folder), lambda: self.now)
            self.server = server.Server(("127.0.0.1", 0), *args, sample=sample)
            thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
            thread.start()
            try:
                body = question([{"town": "city", "limit_min": 240}], day=self.dates[0])
                found, text = test_web.Http.ask(
                    self, "POST", day_call_page.SAMPLE_PATH, json.dumps(body)
                )
            finally:
                self.server.shutdown()
                self.server.server_close()
                thread.join()
        self.assertEqual(found.status, 200)
        self.assertTrue(json.loads(text)["sample"])


class SharedCases(unittest.TestCase):
    """web/src/lib/closest.test.ts reads the same file, so the page and the server agree."""

    def test_the_closest_tour_that_fits(self):
        given = json.loads(CASES.read_text(encoding="utf-8"))
        names = [c["name"] for c in given["cases"]]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual({c["kind"] for c in given["cases"]}, set(day_call.KINDS))
        places = [
            {**p, "name": p["id"], "routes": [{**r, "name": r["id"]} for r in p["routes"]]}
            for p in given["places"]
        ]
        now = datetime(2027, 1, 15, 20, tzinfo=UTC)
        for case in given["cases"]:
            with self.subTest(case["name"]):
                starts = [{"town": "city", "limit_min": case["limit"] or api.LIMIT_MIN[1]}]
                body = question(starts, kind=case["kind"], day=given["date"])
                asked = day_call_page.parse(json.dumps(body).encode(), is_sample=True)
                drives = case.get("drives", given["drives"])
                found, *_ = day_call_page._tour_side(
                    asked,
                    places,
                    lambda p, r, d=drives: [d[p["id"]][r["id"]]],
                    lambda _: {},
                    None,
                    now,
                )
                fits = {f"{t.place}/{t.route}" for t, _ in found}
                self.assertEqual(fits, set(case["fits"]))
                sample = {
                    "places": places,
                    "days": [{"ski_day": given["date"]}],
                    "drives": {"city": drives},
                }
                tour = day_call_page.make_sample(asked, sample, now)["tour"]
                if not case["closest"]:
                    self.assertIsNone(tour)
                else:
                    self.assertIn(f"{tour['place']}/{tour['route']}", case["closest"])


class Collector(unittest.TestCase):
    now = datetime(2026, 12, 30, 23, 30, tzinfo=UTC)

    def votes(self, gusts):
        base = sources(self.now, {"mt-bachelor": 20.0})
        asked = []

        class Fetcher:
            def get_json(self, url):
                asked.append(url)
                found = base.get_json(url)
                if "/v1/forecast" in url:
                    for place in found:
                        if gusts(url) is not None:
                            n = len(place["hourly"]["time"])
                            place["hourly_units"][open_meteo.GUSTS] = "km/h"
                            place["hourly"][open_meteo.GUSTS] = [gusts(url)] * n
                return found

        return poc.read_votes(Fetcher(), REGISTER, self.now), asked

    def test_gusts_change_no_vote_and_no_link(self):
        without, asked = self.votes(lambda url: None)
        with_them, _ = self.votes(lambda url: 80.0)
        self.assertTrue(any(open_meteo.GUSTS in url for url in asked))
        self.assertEqual(set(without), set(with_them))
        for key, fact_of in without.items():
            other = with_them[key]
            self.assertEqual((fact_of.value, fact_of.link), (other.value, other.link))
            self.assertNotIn("gust_kmh", fact_of.detail)
            self.assertEqual(other.detail["gust_kmh"], 80.0)
            self.assertNotIn("gusts", other.link)

    def test_one_missing_hour_gives_no_gust(self):
        begin, end = skiday.whole_date(DAY)
        hours = [begin + timedelta(hours=n) for n in range(1, 25)]
        self.assertEqual(hours[-1], end)
        gusts = dict.fromkeys(hours, 20.0)
        self.assertEqual(open_meteo.strongest_gust(gusts, DAY), 20.0)
        for gap in (hours[0], hours[11], hours[-1]):
            self.assertIsNone(open_meteo.strongest_gust({**gusts, gap: None}, DAY))
            self.assertIsNone(
                open_meteo.strongest_gust({h: g for h, g in gusts.items() if h != gap}, DAY)
            )

    def test_the_gusts_are_of_the_whole_date_and_no_other_hour(self):
        """Not of the 24 hours to 7 AM, in which the snow is counted."""
        begin, end = skiday.whole_date(DAY)
        wide = {begin + timedelta(hours=n): 20.0 for n in range(-24, 49)}
        for hour, expected in (
            (begin, 20.0),
            (begin + timedelta(hours=1), 90.0),
            (begin + timedelta(hours=20), 90.0),
            (end, 90.0),
            (end + timedelta(hours=1), 20.0),
        ):
            self.assertEqual(open_meteo.strongest_gust({**wide, hour: 90.0}, DAY), expected, hour)

    def test_no_gust_past_the_horizon_of_the_model(self):
        """The source gives a value for each hour here, also after the end of the model."""
        seen = set()

        class Fetcher:
            def get_json(fetcher, url):
                found = sources(self.now, {}).get_json(url)
                for place in found if "/v1/forecast" in url else ():
                    place["hourly_units"][open_meteo.GUSTS] = "km/h"
                    place["hourly"][open_meteo.GUSTS] = [50.0] * len(place["hourly"]["time"])
                return found

        for model in open_meteo.MODELS:
            for f in open_meteo.read(Fetcher(), model, REGISTER.resorts, self.now):
                end = skiday.whole_date(f.ski_day)[1]
                is_reached = end <= f.source_time + model.horizon
                self.assertEqual("gust_kmh" in f.detail, is_reached, (model.name, f.ski_day))
                seen.add(is_reached)
        self.assertEqual(seen, {True, False}, "a vote with and one without a gust")

    def test_a_broken_column_takes_no_vote_away(self):
        good = {"hourly": {"time": [0, 3600], open_meteo.GUSTS: [1, 2]}}
        good["hourly_units"] = {open_meteo.GUSTS: "km/h"}
        self.assertEqual(list(open_meteo.parse_gusts(good).values()), [1, 2])
        for broken in ([1], "ab", {}, None, 5):
            place = {**good, "hourly": {**good["hourly"], open_meteo.GUSTS: broken}}
            self.assertEqual(open_meteo.parse_gusts(place), {}, broken)
        self.assertEqual(open_meteo.parse_gusts({**good, "hourly_units": {}}), {})

    def test_a_short_model_gets_the_gusts_of_the_next_one(self):
        def gusts(url):
            return None if "gem_hrdps" in url else 64.4

        votes, _ = self.votes(gusts)
        first = min(day for day, *_ in votes)
        found = votes[first, "mt-bachelor", "canada"]
        self.assertEqual(found.model, "gem_hrdps_continental")
        self.assertEqual(found.detail["gust_kmh"], 64.4)

    def test_the_page_gets_miles(self):
        votes, _ = self.votes(lambda url: 64.4)
        data = api.page_data(poc.results(REGISTER, votes, {}, self.now))
        row = data["days"][0]["resorts"][0]
        self.assertEqual(row["gusts_mph"], dict.fromkeys(CENTERS, 40))
        old = api.page_data(json.loads(test_web.EXAMPLE.read_text()))
        self.assertEqual(old["days"][0]["resorts"][0]["gusts_mph"], dict.fromkeys(CENTERS))


if __name__ == "__main__":
    unittest.main()
