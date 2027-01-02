"""From the hours of the weather models to the answer of the rules: the five votes of each
place. Each place, level and hour here is made up. No request leaves the test."""

import ast
import json
import re
import tempfile
import unittest
from dataclasses import fields, replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import backcountry_sample as make
import places_sample as hours
from backcountry_sample import DAY, NOW, ON
from test_center_feed import SAMPLE, Fake, layer, product
from test_forecast_store import MemoryRows, turn
from test_place_votes import stored
from test_ratings_page import LINK, LISTED, answer, of_day, proven, shown

from ski_planner import __main__ as main
from ski_planner import (
    config,
    forecast_page,
    forecast_store,
    open_meteo,
    place_votes,
    place_weather,
    ratings_page,
    summary,
)
from ski_planner.backcountry import cautions, check, place
from ski_planner.backcountry.view import weather_of
from ski_planner.fetch import SourceError
from ski_planner.rules import CENTERS
from ski_planner.web import api

HOUR = timedelta(hours=1)
# The hours of the weather sample are moved by whole days, so that the evening before its ski
# day is the "now" of the sample of the rules.
SHIFT = DAY - (hours.DAY - timedelta(days=1))
SNOW = {"new_snow", "much_new_snow"}
AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
# 1 mm of water in each hour at -6 C is 82 cm of snow in the 82 hours, and 123 cm as cold water.
WET = {"precipitation": 1, "temperature_2m": -6}
RAIN = {"precipitation": 0.4, "temperature_2m": 6}
CALM = {"precipitation": 0, "temperature_2m": -3, "wind_speed_10m": 5}
CALM |= {f"wind_speed_{p}hPa": 5 for p in place_weather.LEVELS}


def calm(index, hour, row):
    return {**row, **CALM}


def source(change=calm, only=None, fails=()):
    """The answers of the sample with calm weather, and a change for one model or for all."""

    def answers(url):
        parts = urlsplit(url)
        if parts.hostname != open_meteo.HOST or parts.path.startswith("/data/"):
            return hours.answers(url)
        query = parse_qs(parts.query)
        name, count = query["models"][0], len(query["latitude"][0].split(","))
        if name in fails:
            return SourceError("timeout")
        return hours.forecast(name, count, change if only in (None, name) else calm)

    return answers


def moved(data):
    """The stored votes with each time and each day SHIFT later, for the places p and q."""

    def later(found):
        return (datetime.fromisoformat(found[0]) + SHIFT).strftime("%Y-%m-%dT%H:%M:%SZ")

    votes = json.loads(AT.sub(later, json.dumps(data[place_votes.KEY])))
    votes["days"] = {
        (datetime.fromisoformat(day) + SHIFT).date().isoformat(): {
            **rows,
            "places": {n: rows["places"][f"place-{i}"] for i, n in enumerate("pq")},
        }
        for day, rows in votes["days"].items()
    }
    return votes


def collected(*args, **more):
    """What the collector stores from these answers."""
    return moved(stored(source(*args, **more), NOW - SHIFT))


def only_p(**values):
    """The same change in each hour of the first place."""
    return lambda index, hour, row: {**row, **CALM, **(values if index == 0 else {})}


def gap(missing=(5,), **values):
    """As only_p, and these hours of the window have no water."""
    begin, _ = place_votes.window(DAY - SHIFT)
    first = int((begin - hours.FIRST) / HOUR) + 1

    def change(index, hour, row):
        if index:
            return calm(index, hour, row)
        return {**row, **CALM, **values} | (
            {"precipitation": None} if hour - first in missing else {}
        )

    return change


class Case(unittest.TestCase):
    def setUp(self):
        self.rows = MemoryRows()
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), product(2, 1, 1, 1)))
        self.votes = collected()

    def made(self, votes="", has_votes=True, now=NOW):
        """The whole answer of the rules. votes: what stands in the list of the places."""
        votes = self.votes if votes == "" else votes
        listed = {**LISTED, **({} if votes is None else {place_votes.KEY: votes})}
        self.page = ratings_page.RatingsPage(
            ON,
            lambda: json.loads(json.dumps(listed)),
            lambda at: forecast_store.for_page(ON, self.rows.read, at, center=SAMPLE),
            proven,
            lambda day, at: {"terrain": {n: make.ground() for n in "pq"}},
            has_votes=has_votes,
        )
        return self.page.answer(DAY, now)

    def look(self, *args, **more):
        """For each place: the rank, the codes of its cautions and of its reasons."""
        made = self.made(*args, **more)
        self.assertEqual(made["failed_checks"], [])
        self.found = {x["id"]: x for x in made["places"]}
        return {
            n: (
                x["rank"],
                {c["code"] for c in x["cautions"]},
                {r["code"] for r in x["reasons"]},
            )
            for n, x in self.found.items()
        }

    def caution(self, code, n="p"):
        return next(c for c in self.found[n]["cautions"] if c["code"] == code)

    def row(self, center, n="p"):
        return self.votes["days"][DAY.isoformat()]["places"][n][center]

    def assert_only_p_is_not_known(self, found, msg=None):
        self.assertIsNone(found["p"][0], msg)
        self.assertIn("weather_not_known", found["p"][1], msg)
        self.assertEqual(found["p"][2], {"weather_not_known"}, msg)
        self.assertEqual(found["q"][0], 1, msg)
        self.assertNotIn("weather_not_known", found["q"][1], msg)


class FiveVotes(Case):
    def test_all_five(self):
        found = self.look()
        for n in "pq":
            self.assertEqual((found[n][0], found[n][2]), (1, set()), n)
            self.assertNotIn("weather_not_known", found[n][1])

    def test_the_votes_are_those_of_the_ski_day(self):
        """In the other tests the ski day is also the day of "now"."""
        day = DAY + timedelta(days=1)
        self.assertNotEqual(day, NOW.date())

        def codes():
            self.made()
            (item,) = [x for x in self.page.answer(day, NOW)["places"] if x["id"] == "p"]
            return {c["code"] for c in item["cautions"]}

        self.assertNotIn("weather_not_known", codes())
        del self.votes["days"][DAY.isoformat()]
        self.assertNotIn("weather_not_known", codes())
        self.votes = collected()
        del self.votes["days"][day.isoformat()]
        self.assertIn("weather_not_known", codes())

    def test_one_answer_reads_the_list_one_time(self):
        """A second read could be of another turn of the collector."""
        reads = []
        listed = {**LISTED, place_votes.KEY: self.votes}
        page = ratings_page.RatingsPage(
            ON,
            lambda: reads.append(1) or listed,
            lambda at: forecast_store.for_page(ON, self.rows.read, at, center=SAMPLE),
            proven,
            lambda day, at: {"terrain": {n: make.ground() for n in "pq"}},
            has_votes=True,
        )
        self.assertEqual({x["rank"] for x in page.answer(DAY, NOW)["places"]}, {1})
        self.assertEqual(len(reads), 1)

    def test_the_highest_of_the_five_counts(self):
        """One center alone has the snow, the wind or the rain."""
        for values, codes in (
            (WET, {"new_snow", "much_new_snow"}),
            ({"wind_speed_10m": 45}, {"strong_wind"}),
            ({"precipitation": 1, "temperature_2m": 4}, {"rain_on_snow"}),
        ):
            with self.subTest(codes):
                self.votes = collected(only_p(**values), "icon_global")
                found = self.look()
                before = found["q"][1]
                self.assertLessEqual(codes, found["p"][1])
                self.assertFalse(codes & before)
                self.assertEqual([self.caution(c)["votes"] for c in codes], [1] * len(codes))
                self.assertEqual((found["p"][0], found["q"][0]), (2, 1))
        self.votes = collected(only_p(**{**WET, "temperature_2m": -3}), "icon_global")
        self.look()
        self.assertEqual(self.caution("new_snow")["value"], 32.3)  # 82 cm

    def test_one_missing(self):
        for center in CENTERS:
            self.votes = collected()
            self.votes["days"][DAY.isoformat()]["places"]["p"][center] = None
            self.assert_only_p_is_not_known(self.look(), center)

    def test_a_center_that_gives_nothing_takes_each_rank(self):
        self.votes = collected(fails=("icon_global", "icon_eu", "icon_d2"))
        found = self.look()
        self.assertEqual({x[0] for x in found.values()}, {None})
        self.assertEqual({tuple(x[2]) for x in found.values()}, {("weather_not_known",)})

    def test_all_missing(self):
        """No votes in the list, in the day or for the place. The published level stays."""
        day = self.votes["days"][DAY.isoformat()]
        for votes in (None, {}, [], "x", {**self.votes, "days": {}}, {**self.votes, "read_at": 5}):
            found = self.look(votes)
            self.assertEqual({x[0] for x in found.values()}, {None}, votes)
            self.assertEqual({tuple(x[2]) for x in found.values()}, {("weather_not_known",)})
            self.assertEqual(self.found["p"]["line"]["published"]["danger"], 1)
        for nothing in (dict.fromkeys(CENTERS), {}, None, [], "x"):
            day["places"]["p"] = nothing
            self.assert_only_p_is_not_known(self.look(), nothing)
        del day["places"]["p"]
        self.assert_only_p_is_not_known(self.look())

    def test_an_old_run(self):
        self.row("dwd")["run"] = (NOW - 25 * HOUR).isoformat()
        self.assert_only_p_is_not_known(self.look())
        for late, known in ((12 * HOUR, True), (12 * HOUR + timedelta(seconds=1), False)):
            self.votes = collected()
            self.votes["read_at"] = (NOW - late).isoformat()
            for rows in self.votes["days"][DAY.isoformat()]["places"].values():
                for row in rows.values():
                    row["run"] = (NOW - 20 * HOUR).isoformat()
            ranks = {x[0] for x in self.look().values()}
            self.assertEqual(ranks, {1} if known else {None}, late)

    def test_a_broken_vote(self):
        for change in (
            {"snow_cm": "12"},
            {"snow_cm": -1},
            {"wind_kmh": True},
            {"wind_kmh": None},
            {"rain_mm": [1]},
            {"coldest_c": float("nan")},
            {"run": "yesterday"},
            {"run": None},
        ):
            self.votes = collected()
            self.row("ukmo").update(change)
            self.assert_only_p_is_not_known(self.look(), change)

    def test_rows_that_do_not_fit_the_rules(self):
        """Another field in the rows of one place costs that place only."""
        votes = place_votes.read({place_votes.KEY: self.votes}, DAY)
        least = {"q": [{"center": "dwd", "snow_cm": 1}]}
        made = weather_of({**votes, "p": [*votes["p"][:4], {"other": 1}]}, least)
        self.assertEqual((set(made["votes"]), made["at_least"]), ({"q"}, {}))
        self.assertEqual(len(made["votes"]["q"]), 5)


class AGap(Case):
    """One center has a gap and much known snow."""

    def setUp(self):
        super().setUp()
        self.votes = collected(gap(**WET), "icon_global")

    def without(self):
        del self.row("dwd")["at_least"]
        return self.look()

    def test_the_known_snow_gives_its_cautions_and_no_rank(self):
        found = self.look()
        self.assert_only_p_is_not_known(found)
        self.assertLessEqual(SNOW, found["p"][1])
        for code in SNOW:
            row = self.caution(code)
            self.assertEqual((row["value"], row["votes"]), (47.8, 0))  # 81 mm, each 1.5 cm
            self.assertIn("its other hours is counted as snow", row["reason"])
        # It adds the two cautions for snow, and all else is the same.
        before = self.without()
        self.assertEqual(found["p"][1] - before["p"][1], SNOW)
        self.assertLess(before["p"][1], found["p"][1])
        self.assertEqual((found["p"][0], found["p"][2]), (before["p"][0], before["p"][2]))
        self.assertEqual(found["q"], before["q"])

    def test_the_rest_of_the_answer_is_the_same(self):
        with_it = self.made()
        del self.row("dwd")["at_least"]
        without = self.made()
        for made in (with_it, without):
            for x in made["places"]:
                x["cautions"] = [c for c in x["cautions"] if c["code"] not in SNOW]
        self.assertEqual(with_it, without)

    def test_it_never_lowers_a_vote(self):
        """The other four have all of the snow, and the one with the gap has less."""
        self.votes = collected(only_p(**WET))
        whole = collected(gap(range(2, 82), **WET), "icon_global")
        places = self.votes["days"][DAY.isoformat()]["places"]
        places["p"]["dwd"] = whole["days"][DAY.isoformat()]["places"]["p"]["dwd"]
        self.assertEqual(self.row("dwd")["at_least"]["snow_cm"], 2)
        self.assert_only_p_is_not_known(self.look())
        for code in SNOW:
            row = self.caution(code)
            # Weather that is not known counts as cold: 1.5 cm for each mm of water.
            self.assertEqual((row["value"], row["votes"]), (48.4, 4))
            self.assertNotIn("at least", row["reason"])

    def test_little_known_snow_gives_no_caution(self):
        self.row("dwd")["at_least"].update(snow_cm=9.7, water_mm=0)  # 3.8 in
        found = self.look()
        self.assertFalse(SNOW & found["p"][1])
        self.row("dwd")["at_least"]["snow_cm"] = 10.0
        self.assertEqual(SNOW & self.look()["p"][1], {"new_snow"})

    def test_a_run_that_ends_early(self):
        """Its hours up to the end count for the snow. It is no vote."""
        right = place_weather.read_forecasts
        _, end = place_votes.window(DAY - SHIFT)

        def read(*args):
            found = right(*args)
            return {**found, "place-0": list(filter(None, map(shorter, found["place-0"])))}

        def shorter(series):
            if series.model.center != "dwd":
                return series
            reach = end - 10 * HOUR - series.run.of(end)[0]
            is_it = series.model.name == "icon_global"
            return replace(series, model=replace(series.model, horizon=reach)) if is_it else None

        with mock.patch.object(place_weather, "read_forecasts", read):
            self.votes = collected(only_p(**WET), "icon_global")
        self.assertEqual(self.row("dwd")["at_least"]["missing_hours"], 10)
        found = self.look()
        self.assert_only_p_is_not_known(found)
        self.assertEqual(SNOW & found["p"][1], SNOW)
        row = self.caution("new_snow")
        self.assertEqual((row["value"], row["votes"]), (42.5, 0))  # 72 mm, each 1.5 cm

    def test_known_snow_that_nobody_can_read(self):
        for change in (
            {"snow_cm": "81"},
            {"snow_cm": -1},
            {"water_mm": "81"},
            {"water_mm": -1},
            {"water_mm": float("nan")},
            {"snow_cm": None, "water_mm": None},
            {"run": "x"},
        ):
            self.votes = collected(gap(**WET), "icon_global")
            self.row("dwd")["at_least"].update(change)
            found = self.look()
            self.assert_only_p_is_not_known(found, change)
            self.assertFalse(SNOW & found["p"][1], change)

    def test_no_known_snow_is_never_no_snow(self):
        """Zero in the known hours says nothing about the others. So the wind may move snow."""
        self.votes = collected(gap(**{**WET, "wind_speed_10m": 20}), "icon_global")
        self.row("dwd")["at_least"].update(snow_cm=0, water_mm=0, missing_hours=40)
        with_zero = self.look()
        self.assertIn("wind_moves_snow", with_zero["p"][1])
        self.assertEqual(with_zero, self.without())
        self.assert_only_p_is_not_known(with_zero)

    def test_all_of_the_snow_and_no_wind_is_still_no_vote(self):
        self.row("dwd")["at_least"]["missing_hours"] = 0
        found = self.look()
        self.assert_only_p_is_not_known(found)
        self.assertEqual(SNOW & found["p"][1], SNOW)

    def test_water_alone_can_reach_the_limit(self):
        for water, codes in ((6.5, set()), (6.7, {"new_snow"}), (19.5, {"new_snow"}), (20.1, SNOW)):
            for snow in (0, None):
                self.row("dwd")["at_least"].update(snow_cm=snow, water_mm=water)
                found = self.look()
                self.assertEqual(SNOW & found["p"][1], codes, (water, snow))
                self.assert_only_p_is_not_known(found)

    def test_warm_rain_is_no_new_snow(self):
        """82 hours, one with no water, and the others with rain at 43 F."""
        self.votes = collected(gap(**RAIN), "icon_global")
        least = self.row("dwd")["at_least"]
        self.assertEqual((least["snow_cm"], least["coldest_c"]), (0, 6))
        self.assertGreater(least["water_mm"], 30)
        found = self.look()
        self.assertEqual(SNOW & found["p"][1], set())
        self.assert_only_p_is_not_known(found)

    def test_rain_beside_a_forecast_that_did_not_come(self):
        """0.4 mm an hour at 43 F in four forecasts, and nothing from the fifth."""
        self.votes = collected(only_p(**RAIN))
        whole = self.look()
        self.assertEqual(SNOW & whole["p"][1], set())
        day = self.votes["days"][DAY.isoformat()]["places"]["p"]
        day["dwd"] = None
        found = self.look()
        self.assertEqual(SNOW & found["p"][1], SNOW)
        self.assert_only_p_is_not_known(found)
        for code in SNOW:
            row = self.caution(code)
            self.assertEqual(row["value"], 19.4)
            for words in ("The water of this forecast is counted as snow", "can include rain"):
                self.assertIn(words, row["reason"])
            self.assertIn("lower or higher", row["reason"])

    def test_rain_beside_one_cold_hour(self):
        """All five forecasts are there with rain at 43 F, and one of them has a cold hour."""
        self.votes = collected(only_p(**RAIN))
        for coldest, codes in ((-4.96, set()), (-4.98, SNOW)):
            self.row("noaa")["coldest_c"] = coldest
            found = self.look()
            self.assertEqual(SNOW & found["p"][1], codes, coldest)
            self.assertNotIn("weather_not_known", found["p"][1])
        for code in SNOW:
            row = self.caution(code)
            self.assertEqual(row["value"], 19.4)
            for words in ("The water of this forecast is counted as snow", "can include rain"):
                self.assertIn(words, row["reason"])
            self.assertIn("lower or higher", row["reason"])

    def test_no_word_of_rain_for_plain_snow_on_a_cold_day(self):
        """Cold, and the plain snow of one forecast is more than the water of each one gives."""
        self.votes = collected()
        self.row("noaa").update(snow_cm=55.0, water_mm=35.0, coldest_c=-9)
        found = self.look()
        self.assertNotIn("weather_not_known", found["p"][1])
        for code in SNOW:
            row = self.caution(code)
            self.assertEqual(row["value"], 21.7)
            self.assertNotIn("water", row["reason"])
            self.assertNotIn("rain", row["reason"])

    def test_no_word_of_rain_when_the_number_is_plain_snow(self):
        self.votes = collected()
        day = self.votes["days"][DAY.isoformat()]["places"]["p"]
        day["dwd"] = None
        day["noaa"].update(snow_cm=50.0, water_mm=30.0)
        self.look()
        for code in SNOW:
            row = self.caution(code)
            self.assertEqual(row["value"], 19.7)
            self.assertNotIn("water", row["reason"])
            self.assertNotIn("rain", row["reason"])

    def test_water_counts_at_23_f_or_colder_or_with_no_temperature(self):
        self.votes = collected(gap(**RAIN), "icon_global")
        for coldest, counts in (
            (-5, True),
            (-4.98, True),
            (-4.96, False),
            (None, True),
            (99, True),
        ):
            self.row("dwd")["at_least"]["coldest_c"] = coldest
            found = self.look()
            self.assertEqual(SNOW & found["p"][1], SNOW if counts else set(), coldest)
            self.assert_only_p_is_not_known(found)
        del self.row("dwd")["at_least"]["coldest_c"]
        self.assertEqual(SNOW & self.look()["p"][1], SNOW)

    def test_snow_above_23_f_counts_without_its_water(self):
        self.votes = collected(gap(**{**WET, "temperature_2m": -3}), "icon_global")
        self.look()
        for code in SNOW:
            row = self.caution(code)
            self.assertEqual(row["value"], 31.9)  # 81 cm
            self.assertIn("at least this much", row["reason"])
            self.assertNotIn("water", row["reason"])

    def test_one_cold_forecast_is_enough(self):
        self.votes = collected(gap(**RAIN), "icon_global")
        for coldest, codes in ((-4.96, set()), (-4.98, SNOW)):
            self.row("noaa")["coldest_c"] = coldest
            self.assertEqual(SNOW & self.look()["p"][1], codes, coldest)

    def test_a_number_made_of_water_is_not_at_least_this_much(self):
        self.votes = collected(gap(**RAIN), "icon_global")
        self.row("dwd")["at_least"]["coldest_c"] = -5
        self.look()
        for code in SNOW:
            row = self.caution(code)
            self.assertEqual(row["value"], 19.1)
            self.assertNotIn("at least", row["reason"])
            self.assertIn("can include rain", row["reason"])
            self.assertIn("lower or higher", row["reason"])

    def test_plain_snow_that_is_more_than_the_water_gives(self):
        self.row("dwd")["at_least"].update(snow_cm=50.0, water_mm=30.0)
        self.look()
        row = self.caution("new_snow")
        self.assertEqual(row["value"], 19.7)
        self.assertIn("at least this much", row["reason"])
        self.assertNotIn("water", row["reason"])

    def test_a_window_without_any_temperature(self):
        begin, end = place_votes.window(DAY - SHIFT)
        wet = only_p(**WET)

        def no_degrees(index, hour, row):
            row = wet(index, hour, row)
            is_gap = index == 0 and begin < hours.FIRST + hour * HOUR <= end
            return {**row, "temperature_2m": None} if is_gap else row

        self.votes = collected(no_degrees, "icon_global")
        stored_row = self.row("dwd")["at_least"]
        self.assertEqual((stored_row["snow_cm"], stored_row["water_mm"]), (None, 82))
        found = self.look()
        self.assert_only_p_is_not_known(found)
        self.assertLessEqual(SNOW, found["p"][1])
        self.assertEqual(self.caution("much_new_snow")["value"], 48.4)

    def test_a_file_of_the_version_before(self):
        """It has no water. Its snow counts as it did then."""
        del self.row("dwd")["at_least"]["water_mm"]
        found = self.look()
        self.assert_only_p_is_not_known(found)
        row = self.caution("new_snow")
        self.assertEqual(row["value"], 31.9)
        self.assertNotIn("water", row["reason"])


class TheRuleAlone(unittest.TestCase):
    """The reader leaves these rows out. The rule and its check do not rely on that."""

    def test_known_snow_that_is_no_amount(self):
        votes = make.votes()
        for cm, codes in (
            (81, SNOW),
            ("81", set()),
            (True, set()),
            (None, set()),
            (float("nan"), set()),
            (float("inf"), set()),
            (-81, set()),
        ):
            least = cautions.KnownSnow("dwd", DAY, cautions.window(DAY), NOW, NOW, cm, 1)
            found = cautions.of_weather(votes[1:], DAY, NOW, [least])
            self.assertEqual(SNOW & {c.code for c in found}, codes, cm)
            inputs = place.Inputs(
                terrain={"p": make.ground()}, votes={"p": votes[1:]}, at_least={"p": [least]}
            )
            row = place.look_at(make.place("p"), inputs, DAY, NOW)
            self.assertEqual(check._missing_cautions(row, inputs, DAY, NOW), set(), cm)
            # The same amount as water.
            wet = replace(least, snow_cm=None, water_mm=cm)
            found = cautions.of_weather(votes[1:], DAY, NOW, [wet])
            self.assertEqual(SNOW & {c.code for c in found}, codes, cm)
            inputs = replace(inputs, at_least={"p": [wet]})
            row = place.look_at(make.place("p"), inputs, DAY, NOW)
            self.assertEqual(check.faults([row], inputs, DAY, NOW).names(), [], cm)


class TheSecondCheck(Case):
    """It finds a fault of the rules, and it does not ask them."""

    def setUp(self):
        super().setUp()
        self.votes = collected(gap(**WET), "icon_global")

    def failed(self):
        return self.made()["failed_checks"]

    def test_a_rule_that_takes_only_the_plain_snow(self):
        right = cautions.of_weather

        def waterless(votes, day, now, least=()):
            return right(votes, day, now, [replace(x, water_mm=None) for x in least])

        with mock.patch.object(cautions, "of_weather", waterless):
            self.assertEqual(self.failed(), ["snow_is_too_low"])
            self.row("dwd")["at_least"]["snow_cm"] = 0
            self.assertEqual(self.failed(), ["caution_is_missing"])

    def test_a_rule_that_forgets_the_known_snow(self):
        right = cautions.of_weather
        self.assertEqual(self.failed(), [])
        with mock.patch.object(cautions, "of_weather", lambda v, d, n, least=(): right(v, d, n)):
            self.assertEqual(self.failed(), ["caution_is_missing"])

    def test_a_rule_that_shows_too_little_snow(self):
        right = place.cautions.of_weather

        def low(votes, day, now, least=()):
            found = right(votes, day, now, least)
            lower = {"new_snow": cautions.Decimal("4.0"), "much_new_snow": cautions.Decimal(12)}
            return [replace(c, value=lower[c.code]) if c.code in lower else c for c in found]

        with mock.patch.object(cautions, "of_weather", low):
            self.assertEqual(self.failed(), ["snow_is_too_low"])

    def test_a_rule_that_shows_a_little_too_little_snow(self):
        """81 mm of cold water is 121.5 cm, or 47.83 in. Only the rounding may be missing."""
        right = cautions.of_weather
        for text, fault in (
            ("47.8", []),
            ("47.7", ["snow_is_too_low"]),
            ("31.9", ["snow_is_too_low"]),
        ):

            def low(votes, day, now, least=(), text=text):
                found = right(votes, day, now, least)
                value = cautions.Decimal(text)
                return [replace(c, value=value) if c.code in SNOW else c for c in found]

            with mock.patch.object(cautions, "of_weather", low):
                self.assertEqual(self.failed(), fault, text)

    def test_a_rule_that_takes_the_known_snow_for_a_vote(self):
        with mock.patch.object(cautions, "weather_known", lambda *_: True):
            found = self.failed()
        self.assertIn("rank_with_missing_data", found)
        self.assertIn("caution_is_missing", found)  # "Weather not known" is gone too

    def test_it_does_not_ask_the_first_rule(self):
        tree = ast.parse(Path(check.__file__).read_text(encoding="utf-8"))
        names = {x.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for x in n.names}
        self.assertFalse(names & {"cautions", "of_weather", "weather_known", "KnownSnow"})


class Off(Case):
    def setUp(self):
        super().setUp()
        self.votes = collected(gap(**WET), "icon_global")

    def test_off_nobody_looks_at_the_votes(self):
        with mock.patch.object(place_votes, "_each", side_effect=AssertionError):
            off = self.made(has_votes=False)
        self.assertEqual(off, self.made(None, has_votes=False))
        self.assertEqual(off["failed_checks"], [])
        self.assertEqual({x["rank"] for x in off["places"]}, {None})
        self.assertNotEqual(off, self.made())

    def test_nobody_looks_at_the_votes_without_the_setting(self):
        """The service always gives the setting. A call that forgets it must read as off."""
        uri = "postgresql://nobody@127.0.0.1:1/none"
        with mock.patch.object(ratings_page, "RatingsPage") as page:
            ratings_page.ratings(ON, uri, lambda: LISTED)
        self.assertIs(page.call_args.kwargs["has_votes"], False)
        with mock.patch.object(ratings_page, "weather", side_effect=AssertionError):
            page = ratings_page.RatingsPage(
                ON,
                lambda: {**LISTED, place_votes.KEY: self.votes},
                lambda at: forecast_store.for_page(ON, self.rows.read, at, center=SAMPLE),
                proven,
            )
            self.assertEqual(page.answer(DAY, NOW)["failed_checks"], [])

    def test_the_setting_of_the_page(self):
        """PLACE_VOTES turns it on here, and only the exact word."""
        uri = "postgresql://nobody@127.0.0.1:1/none"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        both = {"AVALANCHE_DATA": "on", "TERRAIN_CLASS": "on", "DATABASE_URI": uri}
        both["RESULTS_DIR"] = folder.name
        for env, has_votes in (
            (both, False),
            ({**both, "PLACE_VOTES": "On"}, False),
            ({**both, "PLACE_VOTES": "on"}, True),
        ):
            with (
                mock.patch.object(ratings_page, "RatingsPage") as page,
                mock.patch.object(main.server, "Server"),
            ):
                main.make_server(config.load(env), ("127.0.0.1", 0))
            self.assertIs(page.call_args.kwargs["has_votes"], has_votes, env.get("PLACE_VOTES"))
        with mock.patch.object(ratings_page, "RatingsPage", side_effect=AssertionError):
            made = ratings_page.ratings(summary.NO_RATINGS.setting, uri, dict, has_votes=True)
        self.assertEqual(made, summary.NO_RATINGS)

    def test_the_part_is_off(self):
        """The votes alone give nothing: the answer of the page is the same."""
        with mock.patch.object(forecast_page, "read", side_effect=AssertionError):
            off = ratings_page.ratings(summary.NO_RATINGS.setting, "x", dict, True)
            self.assertEqual(answer(off), answer(summary.NO_RATINGS))


class ThePage(Case):
    def test_the_summary_shows_the_ratings_and_no_vote(self):
        self.votes = collected(gap(**WET), "icon_global")
        self.made()
        centers = {SAMPLE.id: api.summary.places_.Center(SAMPLE.id, SAMPLE.name, LINK)}
        names = ratings_page.Names(lambda: LISTED)
        page = answer(summary.Ratings(ON, self.page.answer, names, centers), NOW)
        self.assertEqual(shown(of_day(page)), [("p", "Low"), ("q", "Low")])
        self.assertNotIn(place_votes.KEY, json.dumps(page))

    def test_a_log_can_not_show_the_snow(self):
        made = weather_of({}, place_votes.read_at_least({place_votes.KEY: self.votes}, DAY))
        self.assertEqual(made["votes"], {})
        hidden = {x.name for x in fields(cautions.KnownSnow) if not x.repr}
        self.assertEqual(hidden, {"snow_cm", "water_mm", "coldest_c"})


if __name__ == "__main__":
    unittest.main()
