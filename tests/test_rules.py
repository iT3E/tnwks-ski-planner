"""The rule of the resort call (Design Doc, section 4.1.2 and Appendix C)."""

import random
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import fakes  # noqa: F401  (puts the package on the path)

from ski_planner import rules, units
from ski_planner.rules import CENTERS, NO_ROUTE, Resort, decide

# Appendix C: the longest drive of each resort, in minutes. The two start
# towns are Olympia and Yakima, and the limit is four hours.
DRIVES = {
    "snoqualmie": 93,
    "white-pass": 129,
    "stevens": 146,
    "meadows": 196,
    "skibowl": 201,
    "timberline": 210,
    "crystal": 211,
    "mission-ridge": 220,
}
FOUR_HOURS = 240

# Appendix C: the votes in cm, in the order Europe, United States, Canada,
# Germany and United Kingdom. Then the median in inches and the count of
# backers by the rule in inches (owner decision of 2026-12-31).
DECEMBER_31 = {
    "snoqualmie": ("3.1 3.7 2.1 4.3 4.6", "1.5", 1),
    "white-pass": ("5.9 9.1 4.8 7.2 4.2", "2.3", 5),
    "stevens": ("6.2 8.3 3.9 7.1 4.6", "2.4", 5),
    "meadows": ("9.3 9.3 6.3 4 4.3", "2.5", 4),
    "skibowl": ("7 10 2.2 4 5.1", "2.0", 3),
    "timberline": ("9.8 9.5 5.4 4.8 2.1", "2.1", 4),
    "crystal": ("4.2 8 5.4 5.5 2.8", "2.1", 3),
    "mission-ridge": ("6.7 5.1 6.1 8.9 7.2", "2.6", 5),
}
# Germany has 1.8 cm at most on this day, so it backs nobody. Before that
# decision it backed Meadows (4), Skibowl (5) and Timberline (4).
JANUARY_3 = {
    "snoqualmie": ("7.2 3.2 3.3 0.3 0", "1.3", 1),
    "white-pass": ("7.2 5.6 5 0.6 0", "2.0", 3),
    "stevens": ("4.2 3.8 2.1 0.3 0", "0.8", 0),
    "meadows": ("9.6 8 2.7 1.5 6.3", "2.5", 3),
    "skibowl": ("7.8 7.9 6.6 1.8 6.3", "2.6", 4),
    "timberline": ("9 7.9 2.7 1.8 4.8", "1.9", 3),
    "crystal": ("10.2 7.4 7.1 0.6 0", "2.8", 3),
    "mission-ridge": ("4.5 2.8 3.9 0.6 0", "1.1", 1),
}
# Canada has 3.9 cm at most on this day, so it backs nobody. Before that
# decision it backed Skibowl (5) and Crystal (4).
JANUARY_4 = {
    "snoqualmie": ("10.5 0.4 0.6 7.2 7.8", "2.8", 2),
    "white-pass": ("6.3 2.2 1.2 9.6 7.5", "2.5", 2),
    "stevens": ("9.9 2.1 0.6 7.8 4.2", "1.7", 1),
    "meadows": ("9.6 15 0.6 12 9.6", "3.8", 4),
    "skibowl": ("10.8 12.9 2.2 15.7 10.2", "4.3", 4),
    "timberline": ("9.9 12.9 0.6 16.5 6", "3.9", 4),
    "crystal": ("9.3 3.4 3.9 11.7 6", "2.4", 3),
    "mission-ridge": ("4.2 4.4 0.3 8.7 9.3", "1.7", 1),
}


def resort(id, votes, drive=60, **more):
    """votes: inches for the centers in order, with None for a missing vote."""
    given = {c: None if v is None else D(str(v)) for c, v in zip(CENTERS, votes)}
    drives = drive if isinstance(drive, dict) else {"a": drive}
    more.setdefault("open_status", rules.OPEN)
    more.setdefault("pass_status_known", True)
    return Resort(id=id, votes=given, drives=drives, **more)


def day(table, **more):
    return [
        resort(
            i,
            [units.snow_in(cm) for cm in v.split()],
            {"a": rules.round_drive(DRIVES[i] * 60), "b": 30},
            **more,
        )
        for i, (v, _, _) in table.items()
    ]


BOTH = {"a": FOUR_HOURS, "b": FOUR_HOURS}
ONE = {"a": FOUR_HOURS}


class AppendixC(unittest.TestCase):
    def check_table(self, table):
        call = decide(day(table), BOTH)
        for row in call.rows:
            _, median, backers = table[row.id]
            with self.subTest(row.id):
                self.assertEqual(row.median_in, D(median))
                self.assertEqual(len(row.backers), backers)
        return call

    def test_31_december_white_pass(self):
        call = self.check_table(DECEMBER_31)
        self.assertEqual((call.outcome, call.pick), (rules.PICK, "white-pass"))
        self.assertEqual(call.confidence, "high")

    def test_31_december_confidence_is_medium_with_a_link_only_resort(self):
        call = decide(day(DECEMBER_31, open_status=rules.NOT_KNOWN), BOTH)
        self.assertEqual((call.pick, call.confidence), ("white-pass", "medium"))
        self.assertEqual(call.confidence_before_steps, "high")

    def test_3_january_skibowl(self):
        """It was Meadows with the vote of Germany. Without it, only Skibowl
        has four backers."""
        call = self.check_table(JANUARY_3)
        self.assertEqual((call.outcome, call.pick), (rules.PICK, "skibowl"))
        self.assertEqual(call.confidence, "high")
        kept = {r.id for r in call.rows if r.kept}
        self.assertEqual(kept, {"skibowl"})

    def test_4_january_meadows(self):
        call = self.check_table(JANUARY_4)
        self.assertEqual((call.outcome, call.pick), (rules.PICK, "meadows"))
        kept = {r.id for r in call.rows if r.kept}
        self.assertEqual(kept, {"meadows", "skibowl", "timberline"})

    def test_1_and_2_january_no_pick(self):
        """Appendix C has no table of votes for these two days. It gives the
        highest median only: Mission Ridge with 1.3 cm, and Crystal with 0 cm.
        The test uses that one value for each vote and each resort, which is
        the most snow that the appendix permits for a median."""
        for highest in ("1.3", "0"):
            with self.subTest(highest):
                resorts = [resort(i, [units.snow_in(highest)] * 5, d) for i, d in DRIVES.items()]
                call = decide(resorts, ONE)
                self.assertEqual(call.outcome, rules.NO_NEW_SNOW)
                self.assertIsNone(call.pick)
                self.assertIsNone(call.confidence)
                order = sorted(call.rows, key=lambda r: r.rank)
                self.assertEqual([r.id for r in order], list(DRIVES))


class Limits(unittest.TestCase):
    def test_backer_on_each_limit(self):
        cases = (
            # best, last value that backs, first value that does not
            ("2.0", "1.0", "0.9"),  # the floor: from here a center can back
            ("3.9", "2.0", "1.9"),  # half decides up to 4 in
            ("4.0", "2.0", "1.9"),  # half and 2 in are the same
            ("6.0", "4.0", "3.9"),  # 2 in decides from 4 to 8 in
            ("8.0", "6.0", "5.9"),  # 2 in and 25% are the same
            ("16.0", "12.0", "11.9"),  # 25% decides above 8 in
        )
        for best, yes, no in cases:
            with self.subTest(best):
                self.assertTrue(rules.backs(D(yes), D(best)))
                self.assertFalse(rules.backs(D(no), D(best)))

    def test_a_center_with_a_best_value_below_the_floor_backs_nobody(self):
        for best in ("1.9", "0.1", "0.0"):
            self.assertFalse(rules.backs(D(best), D(best)))

    def test_floor_is_2_in(self):
        self.assertEqual(rules.FLOOR_IN * units.CM_PER_INCH, D("5.08"))
        self.assertEqual(decide([resort("x", ["2.0"] * 5)], ONE).pick, "x")
        self.assertEqual(decide([resort("x", ["1.9"] * 5)], ONE).outcome, rules.NO_NEW_SNOW)

    def test_a_vote_is_rounded_once_before_the_rule_as_on_the_page(self):
        """1.95 in is 4.953 cm. A first rounding to 5.0 cm would lift 4.951."""
        for cm, shown, pick in (("4.953", "2.0", "x"), ("4.951", "1.9", None)):
            self.assertEqual(units.snow_in(cm), D(shown))
            self.assertEqual(decide([resort("x", [units.snow_in(cm)] * 5)], ONE).pick, pick)

    def test_a_median_of_two_votes_is_the_number_of_the_page(self):
        for votes, shown, pick in (
            (("1.9", "2.0"), "2.0", "x"),  # 1.95
            (("1.8", "2.0"), "1.9", None),
        ):
            call = decide([resort("x", [*votes, None, None, None])], ONE)
            self.assertEqual((call.rows[0].median_in, call.pick), (D(shown), pick))

    def test_a_drive_on_the_limit_fits_and_one_step_more_does_not(self):
        self.assertEqual(decide([resort("x", [9] * 5, 240)], ONE).pick, "x")
        call = decide([resort("x", [9] * 5, 245)], ONE)
        self.assertEqual((call.outcome, call.nearest), (rules.NO_RESORT_IN_LIMITS, "x"))

    def test_drives_round_up_to_5_minutes(self):
        for seconds, minutes in ((0, 0), (1, 5), (300, 5), (301, 10), (14400, 240), (14400.5, 245)):
            self.assertEqual(rules.round_drive(seconds), minutes)

    def test_close_to_the_limit(self):
        states = {219: "in_the_limit", 220: "close_to_the_limit", 240: "close_to_the_limit"}
        for minutes, state in (
            states | {241: "over_the_limit", NO_ROUTE: "over_the_limit"}
        ).items():
            self.assertEqual(rules.drive_state(minutes, 240), state)

    def test_missed_by_more_than_a_factor_of_two(self):
        for forecast, measured, miss in (
            (4.0, 2.0, False),
            (4.0, 1.9, True),
            (2.0, 4.0, False),
            (2.0, 4.1, True),
            (0, 1.9, False),  # both are below 2 in: the same answer
            (0, 2.0, True),
        ):
            with self.subTest((forecast, measured)):
                self.assertEqual(rules.missed(forecast, measured), miss)


class Pick(unittest.TestCase):
    def test_the_shortest_longest_drive_wins_and_not_the_shortest_drive(self):
        near_one = resort("near-one", [9] * 5, {"a": 5, "b": 200})
        fair = resort("fair", [9] * 5, {"a": 120, "b": 120})
        self.assertEqual(decide([near_one, fair], BOTH).pick, "fair")

    def test_a_tie_of_drives_goes_to_the_higher_median(self):
        resorts = [resort("less", [8] * 5), resort("more", [9] * 5)]
        self.assertEqual(decide(resorts, ONE).pick, "more")
        self.assertEqual(decide(resorts[::-1], ONE).pick, "more")

    def test_a_full_tie_has_one_answer_in_any_order(self):
        resorts = [resort("b", [9] * 5), resort("a", [9] * 5)]
        self.assertEqual(decide(resorts, ONE).pick, "a")
        self.assertEqual(decide(resorts[::-1], ONE).pick, "a")

    def test_with_no_resort_at_four_backers_the_most_backers_win(self):
        resorts = [
            resort("far", [20, 20, 20, 5, 5], 200),  # three backers
            resort("near", [5, 5, 5, 20, 20], 60),  # two backers
        ]
        call = decide(resorts, ONE)
        self.assertEqual((call.pick, call.confidence), ("far", "medium"))

    def test_a_removed_resort_does_not_set_the_best_value(self):
        resorts = [resort("huge", [80] * 5, 300), resort("fine", [9] * 5)]
        call = decide(resorts, ONE)
        self.assertEqual((call.pick, call.confidence), ("fine", "high"))
        self.assertEqual(call.rows[0].removed, "over_limit")

    def test_one_person_over_the_limit_removes_a_resort(self):
        call = decide([resort("x", [9] * 5, {"a": 100, "b": 100})], {"a": 240, "b": 95})
        self.assertEqual(call.outcome, rules.NO_RESORT_IN_LIMITS)

    def test_closed_resorts_never_win(self):
        resorts = [resort("shut", [50] * 5, open_status=rules.CLOSED), resort("on", [9] * 5)]
        call = decide(resorts, ONE)
        self.assertEqual((call.pick, call.rows[0].removed), ("on", "closed"))
        call = decide(resorts[:1], ONE)
        self.assertEqual((call.outcome, call.pick), (rules.NO_OPEN_RESORT, None))

    def test_no_resort_in_the_limits_names_the_nearest_open_one(self):
        resorts = [
            resort("shut", [9] * 5, 250, open_status=rules.CLOSED),
            resort("nearest", [0] * 5, 260),
            resort("far", [30] * 5, 400),
            resort("island", [30] * 5, NO_ROUTE),
        ]
        call = decide(resorts, ONE)
        self.assertEqual((call.outcome, call.nearest), (rules.NO_RESORT_IN_LIMITS, "nearest"))

    def test_an_unknown_drive_never_gives_a_pick(self):
        call = decide([resort("x", [9] * 5, None)], ONE)
        self.assertEqual((call.outcome, call.pick), (rules.DRIVES_NOT_KNOWN, None))
        call = decide([resort("x", [9] * 5, {"a": 60, "b": None})], BOTH)
        self.assertIsNone(call.pick)

    def test_no_people_gives_no_pick(self):
        self.assertEqual(decide([resort("x", [9] * 5)], {}).outcome, rules.NO_PEOPLE)

    def test_a_pick_is_never_past_a_limit(self):
        """Section 4.4: random inputs, with a fixed seed."""
        rng = random.Random(24)
        picks = 0
        for _ in range(3000):
            people = [f"p{n}" for n in range(rng.randint(0, 4))]
            limits = {p: rng.randrange(60, 360, 5) for p in people}
            resorts = [
                resort(
                    f"r{n}",
                    [rng.choice([None, units.tenth(rng.uniform(0, 16))]) for _ in CENTERS],
                    {p: rng.choice([None, NO_ROUTE, *range(30, 400, 5)]) for p in people},
                    open_status=rng.choice([rules.OPEN, rules.CLOSED, rules.NOT_KNOWN]),
                )
                for n in range(rng.randint(0, 9))
            ]
            call = decide(resorts, limits)
            self.assertEqual(call.outcome == rules.PICK, call.pick is not None)
            if call.pick is None:
                continue
            picks += 1
            chosen = next(r for r in resorts if r.id == call.pick)
            row = next(r for r in call.rows if r.id == call.pick)
            self.assertTrue(all(chosen.drives[p] <= m for p, m in limits.items()))
            self.assertNotEqual(chosen.open_status, rules.CLOSED)
            self.assertGreaterEqual(row.median_in, 2)
        self.assertGreater(picks, 200)


class CentersWithNoSnow(unittest.TestCase):
    """Owner decision of 2026-12-31: a center whose best resort is below the
    floor backs nobody, and its vote still counts."""

    def test_5_january_germany_does_not_back_crystal(self):
        """Germany gave Crystal about 0.3 cm, its best value on that day. The
        votes of the other centers are made up."""
        order = dict(zip(CENTERS, (9, 9, 9, "0.3", 9), strict=True))
        crystal = resort("crystal", [units.snow_in(order[c]) for c in CENTERS])
        call = decide([crystal, resort("other", [0] * 5, 30)], ONE)
        row = next(r for r in call.rows if r.id == "crystal")
        self.assertEqual(call.best["dwd"], D("0.1"))
        self.assertEqual(row.backers, ["ecmwf", "noaa", "canada", "ukmo"])
        self.assertEqual((call.pick, row.votes_arrived), ("crystal", 5))

    def test_three_centers_with_snow_and_two_with_none_are_3_of_5(self):
        call = decide([resort("x", [units.snow_in(cm) for cm in (9, 9, 9, 0, 0)])], ONE)
        (row,) = call.rows
        self.assertEqual((len(row.backers), row.votes_arrived), (3, 5))
        self.assertEqual((row.median_in, call.pick), (D("3.5"), "x"))
        self.assertEqual(call.confidence, "medium")

    def test_the_vote_still_counts_in_the_median(self):
        (row,) = decide([resort("x", [9, 9, 0, 0, 0])], ONE).rows
        self.assertEqual(row.median_in, D("0.0"))

    def test_both_sides_of_the_floor(self):
        for best, backers in (("2.0", 5), ("1.9", 4)):
            (row,) = decide([resort("x", [3, 3, 3, 3, best])], ONE).rows
            self.assertEqual(len(row.backers), backers)

    def test_a_resort_past_a_limit_does_not_lift_a_center_over_the_floor(self):
        resorts = [resort("far", [9] * 5, 300), resort("x", [3, 3, 3, 1, 1])]
        row = decide(resorts, ONE).rows[1]
        self.assertEqual(len(row.backers), 3)


class Confidence(unittest.TestCase):
    def test_backers_give_the_level(self):
        for backers, level in ((5, "high"), (4, "high"), (3, "medium"), (2, "low"), (0, "low")):
            self.assertEqual(rules.confidence(backers, 5), level)

    def test_fewer_than_three_votes_is_low(self):
        for votes, level in (([9, 9, None, None, None], "low"), ([9, 9, 9, None, None], "medium")):
            call = decide([resort("x", votes)], ONE)
            self.assertEqual((call.pick, call.confidence), ("x", level))

    def test_the_median_uses_the_votes_that_arrived(self):
        call = decide([resort("x", [None, 9, None, 6, None])], ONE)
        self.assertEqual((call.rows[0].median_in, call.rows[0].votes_arrived), (D("7.5"), 2))

    def test_no_vote_at_all_is_not_a_day_with_no_snow(self):
        call = decide([resort("x", [None] * 5)], ONE)
        self.assertEqual((call.outcome, call.pick), (rules.NO_FORECAST, None))

    def test_each_line_is_one_step_down(self):
        for more, step in (
            ({"report_doubtful": True}, rules.STEP_REPORT),
            ({"missed_yesterday": True}, rules.STEP_MISSED),
            ({"open_status": rules.NOT_KNOWN}, rules.STEP_OPEN),
            ({"pass_status_known": False}, rules.STEP_PASS),
        ):
            with self.subTest(step):
                call = decide([resort("x", [9] * 5, **more)], ONE)
                self.assertEqual((call.confidence, call.steps), ("medium", [step]))

    def test_two_lines_are_two_steps_and_low_is_the_lowest(self):
        two = {"report_doubtful": True, "missed_yesterday": True}
        self.assertEqual(decide([resort("x", [9] * 5, **two)], ONE).confidence, "low")
        all_four = two | {"open_status": rules.NOT_KNOWN, "pass_status_known": False}
        self.assertEqual(decide([resort("x", [9] * 5, **all_four)], ONE).confidence, "low")

    def test_a_report_is_old_after_24_hours_or_with_no_time(self):
        now = datetime(2026, 12, 31, 15, tzinfo=UTC)
        self.assertFalse(rules.report_is_old(now - timedelta(hours=24), now))
        self.assertTrue(rules.report_is_old(now - timedelta(hours=24, seconds=1), now))
        self.assertTrue(rules.report_is_old(None, now))

    def test_a_report_that_contradicts_itself(self):
        self.assertTrue(rules.report_contradicts_itself(1.27, 0, None))  # OBS-022
        self.assertTrue(rules.report_contradicts_itself(5, None, 4))
        self.assertFalse(rules.report_contradicts_itself(5, 5, 5))
        self.assertFalse(rules.report_contradicts_itself(None, None, None))


class DailyScore(unittest.TestCase):
    STATION_OF = {"a": "s1", "b": "s2", "c": None}

    def one(self, resort_id, water):
        return rules.score({"rule": resort_id}, self.STATION_OF, water)[0]

    def test_the_ratio_to_the_best_station(self):
        s = self.one("a", {"s1": 5.0, "s2": 20.0})
        self.assertEqual((s.status, s.ratio, s.best_water_mm), ("scored", 0.25, 20.0))

    def test_days_that_count_apart(self):
        water = {"s1": None, "s2": 5.0}
        self.assertEqual(self.one("c", water).status, "no_station")
        self.assertEqual(self.one("a", water).status, "no_station_data")
        self.assertEqual(self.one("b", {"s1": 0.0, "s2": 0.0}).status, "no_new_water")
        self.assertEqual(self.one("b", {}).status, "no_station_data")

    def test_a_day_with_no_pick_records_much_water(self):
        # 0.2 in of water is 5.08 mm, and the next lower reading is 0.1 in.
        # 12.3 minus 12.1 in is a little less than 0.2 in for the computer.
        for most, much in ((5.08, True), ((12.3 - 12.1) * 25.4, True), (2.54, False)):
            s = self.one(None, {"s1": 0.0, "s2": most})
            self.assertEqual((s.status, s.ratio, s.much_water), ("no_pick", None, much))
        self.assertIsNone(self.one(None, {}).much_water)

    def test_the_rivals_choose_from_the_same_resorts(self):
        resorts = [
            resort("far", [90] * 5, 300, rival_in=D(90)),
            resort("a", [9, 1, 9, 9, 9], 100, rival_in=D(1)),
            resort("b", [7, 7, 7, 7, 7], 60, rival_in=D(2)),
        ]
        rows = decide(resorts, ONE).rows
        got = rules.rivals(resorts, rows)
        self.assertEqual(got["highest_median"], "a")
        self.assertEqual(got["nbm"], "b")
        self.assertEqual(got["vote:noaa"], "b")
        self.assertEqual(got["vote:ecmwf"], "a")


if __name__ == "__main__":
    unittest.main()
