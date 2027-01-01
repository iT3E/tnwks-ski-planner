"""New snow on the line of a backcountry place. Each place and value here is made up."""

import copy
import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import backcountry_sample as make
from backcountry_sample import CENTERS, DAY, NOW
from test_backcountry_page import Asked, Quiet, items, page_of, part_of

from ski_planner import backcountry_check, backcountry_page
from ski_planner.backcountry import check
from ski_planner.backcountry import place as rules
from ski_planner.backcountry.cautions import KnownSnow, window
from ski_planner.backcountry.place import Inputs
from ski_planner.backcountry.view import Settings, view

SNOW = ("new_snow", "much_new_snow")
PLACES = ("sample-a", "sample-b")
NAMES = {n: "Place " + n[-1].upper() for n in PLACES}


def snow_of(*cm, **changes):
    """Five votes. Each has its own snow, and water that fits it."""
    return tuple(
        replace(vote, snow_cm=x, corrected_snow_cm=x, water_mm=x, **changes)
        for vote, x in zip(make.votes(), cm, strict=True)
    )


def inputs_of(votes, at_least=(), **more):
    """Two places that are the same but for the snow."""
    return Inputs(
        [make.level("zone-" + n, 2) for n in PLACES],
        {n: make.ground() for n in PLACES},
        {"sample-a": votes, "sample-b": make.votes(), **more},
        at_least={"sample-a": tuple(at_least)},
    )


def asked(inputs, change=None):
    return Asked(change, [make.place(n) for n in PLACES], inputs)


def day_of(inputs, change=None):
    return part_of(page_of(asked(inputs, change), names=NAMES))


def item_of(votes, at_least=()):
    return items(day_of(inputs_of(votes, at_least)))["sample-a"]


def caution_values(item):
    return [c["value"] for c in item["cautions"] if c["code"] in SNOW]


def part_snow(cm, hours=5):
    vote = make.votes()[0]
    return KnownSnow(vote.center, DAY, window(DAY), vote.run, vote.read_at, cm, hours)


class TheNumber(Quiet):
    def test_it_is_the_highest_of_the_five(self):
        found = item_of(snow_of(1.0, 3.0, 8.0, 2.0, 0.0))["new_snow"]
        self.assertEqual((found["value"], found["unit"]), (3.1, "in"))

    def test_the_words_say_what_it_is(self):
        text = item_of(snow_of(1.0, 3.0, 8.0, 2.0, 0.0))["new_snow"]["text"]
        for part in ("New snow", "highest of the five forecasts", "three days"):
            self.assertIn(part, text)
        self.assertNotRegex(text, r"\bcm\b|not known")

    def test_it_is_the_number_of_the_caution(self):
        for cm in (12.0, 22.0, 40.0):
            for cold in (-2.0, -12.0):
                with self.subTest(cm=cm, cold=cold):
                    item = item_of(snow_of(0.0, 1.0, cm, 2.0, 3.0, coldest_c=cold))
                    shown = caution_values(item)
                    self.assertTrue(shown)
                    self.assertEqual({item["new_snow"]["value"]}, set(shown))

    def test_cold_water_counts_as_for_the_caution(self):
        warm = item_of(snow_of(6.0, 1.0, 1.0, 1.0, 1.0))
        cold = item_of(snow_of(6.0, 1.0, 1.0, 1.0, 1.0, coldest_c=-12.0))
        self.assertEqual(warm["new_snow"]["value"], 2.4)
        self.assertEqual(cold["new_snow"]["value"], 3.5)

    def test_a_known_part_that_is_higher_counts_as_for_the_caution(self):
        item = item_of(snow_of(1, 3, 8, 2, 0), [part_snow(22.0)])
        self.assertEqual(caution_values(item), [8.7])
        self.assertEqual(item["new_snow"]["value"], 8.7)

    def test_no_snow_is_a_known_number(self):
        found = item_of(make.votes())["new_snow"]
        self.assertEqual(found["value"], 0.0)
        self.assertNotIn("not known", found["text"])


class NotKnown(Quiet):
    def assertNotKnown(self, item):
        self.assertIsNone(item["new_snow"]["value"])
        self.assertIsNone(item["new_snow"]["remove_after"])
        self.assertIn("not known", item["new_snow"]["text"])

    def test_a_forecast_is_missing_or_old_or_has_no_value(self):
        good = snow_of(1.0, 3.0, 8.0, 2.0, 0.0)
        old = replace(good[2], read_at=NOW - timedelta(hours=13))
        hole = replace(good[2], snow_cm=None)
        for name, votes in {
            "none": (),
            "four": good[:4],
            "old": (*good[:2], old, *good[3:]),
            "no value": (*good[:2], hole, *good[3:]),
            "one twice": (*good[:4], good[0]),
        }.items():
            with self.subTest(name):
                self.assertNotKnown(item_of(votes))

    def test_a_caution_from_the_known_part_stays(self):
        """The caution says "at least". It is no number for the five forecasts."""
        for votes, part, value in (
            (snow_of(0, 1, 30.0, 2, 3)[:4], (), 17.7),  # it can be cold, so the water counts
            (make.votes()[1:], (30.0,), 11.8),
        ):
            item = item_of(votes, [part_snow(x) for x in part])
            self.assertEqual(caution_values(item), [value, value])
            self.assertNotKnown(item)

    def test_a_place_that_failed_has_no_number(self):
        def break_it(answer):
            answer["places"][0]["rank"] = 7

        part = day_of(inputs_of(snow_of(1, 3, 8, 2, 0)), break_it)
        self.assertTrue(part["failed_checks"])
        for item in items(part).values():
            self.assertNotKnown(item)

    def test_the_number_ends_when_the_first_forecast_is_too_old(self):
        inputs = inputs_of(snow_of(1, 3, 8, 2, 0))
        part = day_of(inputs)
        end = items(part)["sample-a"]["new_snow"]["remove_after"]
        self.assertEqual(datetime.fromisoformat(end), NOW + timedelta(hours=11))
        # Nobody has a rating, so nothing else ends before it.
        bare = day_of(replace(inputs, levels=()))
        self.assertEqual(datetime.fromisoformat(bare["good_until"]), datetime.fromisoformat(end))
        answer = view(make.ON, [make.place(n) for n in PLACES], lambda: inputs, DAY, NOW)
        late = backcountry_page.make(answer, DAY, NOW + timedelta(hours=11), NAMES, CENTERS)
        self.assertNotKnown(items(late)["sample-a"])

    def test_off_gives_nothing(self):
        answer = view(Settings(), [], lambda: inputs_of(make.votes()), DAY, NOW)
        self.assertNotIn("new_snow", json.dumps(answer))


class NeverInTheOrder(Quiet):
    def test_more_snow_changes_no_rank_and_no_order(self):
        """Below the limit of the caution, in both directions."""
        for a, b in ((9.0, 0.0), (0.0, 9.0), (4.0, 5.0)):
            with self.subTest(a=a, b=b):
                inputs = inputs_of(make.votes())
                votes = {"sample-a": snow_of(*[a] * 5), "sample-b": snow_of(*[b] * 5)}
                part = day_of(replace(inputs, votes=votes))
                self.assertEqual(
                    [(x["place"], x["rank"]) for x in part["ranked"]],
                    [("sample-a", 1), ("sample-b", 1)],
                )
                self.assertNotEqual(*(items(part)[n]["new_snow"]["value"] for n in PLACES))


class CheckOfTheRules(Quiet):
    def found(self, votes, at_least=(), **changes):
        inputs = inputs_of(votes, at_least)
        row = replace(rules.look_at(make.place("sample-a"), inputs, DAY, NOW), **changes)
        return check.faults([row], inputs, DAY, NOW).names()

    def test_right_numbers_have_no_fault(self):
        for votes in (
            make.votes(),
            snow_of(1, 3, 8, 2, 0),
            snow_of(1, 3, 28, 2, 0, coldest_c=-12.0),
            snow_of(1, 3, 28, 2, 0)[:4],
            (),
        ):
            self.assertEqual(self.found(votes), [])
        self.assertEqual(self.found(make.votes()[1:], [part_snow(30.0)]), [])

    def test_a_wrong_number(self):
        low = snow_of(1, 3, 8, 2, 0)
        for name, votes, value in (
            ("too low", low, Decimal("2.9")),
            ("too high", low, Decimal("3.3")),
            ("left out", low, None),
            ("a forecast is missing", low[:4], Decimal("3.1")),
            ("no forecast", (), Decimal(0)),
            ("not the one of the caution", snow_of(1, 3, 28, 2, 0), Decimal("10.9")),
        ):
            with self.subTest(name):
                self.assertIn("new_snow_is_wrong", self.found(votes, new_snow=value))

    def test_a_place_that_nobody_can_read_has_none(self):
        inputs = inputs_of(make.votes())
        bad = replace(rules.unreadable(make.place("sample-a")), new_snow=Decimal(1))
        self.assertTrue(check.faults([bad], inputs, DAY, NOW).names())


class TheEdgeOfCold(Quiet):
    """The rule rounds to 0.1 F, and 23.0 F is cold: from about -4.973 C. The water then
    counts as snow, so the two sides of the edge have different numbers."""

    WARM = (-4.0, -4.9, -4.95, -4.972)
    COLD = (-4.973, -4.98, -5.0, -6.0)

    def look(self, at, snow, water):
        """One forecast of the five has this coldest hour."""
        votes = [replace(v, water_mm=water) for v in snow_of(*[snow] * 5)]
        inputs = inputs_of((replace(votes[0], coldest_c=at), *votes[1:]))
        return rules.look_at(make.place("sample-a"), inputs, DAY, NOW), inputs

    def names(self, row, inputs, **changes):
        return check.faults([replace(row, **changes)], inputs, DAY, NOW).names()

    def test_the_rule_and_its_check_agree(self):
        for at, number in [(x, "2.4") for x in self.WARM] + [(x, "4.7") for x in self.COLD]:
            with self.subTest(at=at):
                row, inputs = self.look(at, 6.0, 8.0)
                self.assertEqual(row.new_snow, Decimal(number))
                self.assertEqual(self.names(row, inputs), [])

    def test_a_day_at_the_edge_keeps_its_ranks(self):
        for at in (*self.WARM, *self.COLD):
            with self.subTest(at=at):
                part = day_of(self.look(at, 6.0, 8.0)[1])
                self.assertEqual(part["failed_checks"], [])
                self.assertEqual(len(part["ranked"]), 2)

    def test_the_number_of_the_other_side_is_a_fault(self):
        for side, other in ((self.WARM, "4.7"), (self.COLD, "2.4")):
            for at in side:
                with self.subTest(at=at):
                    row, inputs = self.look(at, 6.0, 8.0)
                    found = self.names(row, inputs, new_snow=Decimal(other))
                    self.assertIn("new_snow_is_wrong", found)

    def test_a_caution_from_the_water_must_be_there_in_the_cold(self):
        for at in self.COLD:
            with self.subTest(at=at):
                row, inputs = self.look(at, 6.0, 8.0)
                self.assertIn("new_snow", [c.code for c in row.cautions])
                self.assertIn("caution_is_missing", self.names(row, inputs, cautions=()))
        for at in self.WARM:
            with self.subTest(at=at):
                row, inputs = self.look(at, 6.0, 8.0)
                self.assertEqual(row.cautions, ())
                self.assertNotIn("caution_is_missing", self.names(row, inputs))

    def test_a_caution_with_the_water_is_wrong_when_it_is_not_cold(self):
        for at in self.WARM:
            with self.subTest(at=at):
                row, inputs = self.look(at, 12.0, 16.0)
                high = tuple(
                    replace(c, value=Decimal("9.4")) if c.code == "new_snow" else c
                    for c in row.cautions
                )
                self.assertIn("caution_is_wrong", self.names(row, inputs, cautions=high))
        for at in self.COLD:
            with self.subTest(at=at):
                self.assertNotIn("caution_is_wrong", self.names(*self.look(at, 12.0, 16.0)))


class CheckOfTheList(Quiet):
    def faults(self, votes, change):
        places = [make.place(n) for n in PLACES]
        answer = view(make.ON, places, lambda: inputs_of(votes), DAY, NOW)
        part = copy.deepcopy(backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS))
        change(items(part)["sample-a"], answer["places"][0], part)
        return backcountry_check.faults(part, answer, DAY, NOW, NAMES, CENTERS)

    def test_each_wrong_field(self):
        low, high = snow_of(1, 3, 8, 2, 0), snow_of(1, 3, 28, 2, 0)

        def put(**values):
            return lambda item, row, part: item["new_snow"].update(values)

        def both(value):
            def change(item, row, part):
                item["new_snow"]["value"] = row["new_snow"]["value"] = value

            return change

        self.assertEqual(self.faults(low, put()), [])
        self.assertEqual(self.faults(high, put()), [])
        self.assertEqual(self.faults(low[:4], put()), [])
        for name, votes, change, fault in (
            ("other value", low, put(value=2.0), "new_snow_is_not_of_the_rules"),
            ("number for not known", low[:4], put(value=0.0), "new_snow_is_not_of_the_rules"),
            ("unit", low, put(unit="cm"), "new_snow_unit"),
            ("words", low, put(text="New snow not known"), "new_snow_words"),
            ("no words", low[:4], put(text=""), "new_snow_words"),
            ("no end", low, put(remove_after=None), "new_snow_has_no_end"),
            ("over", low, put(remove_after="2027-01-16T03:00:00Z"), "new_snow_has_no_end"),
            ("beside the caution", high, both(4.0), "new_snow_is_not_of_the_caution"),
            ("no caution", low, both(4.0), "new_snow_is_not_of_the_caution"),
        ):
            with self.subTest(name):
                self.assertIn(fault, self.faults(votes, change))

    def test_the_list_ends_with_the_number(self):
        """Nobody has a rating, so the number is the only thing that ends."""
        places = [make.place(n) for n in PLACES]
        inputs = replace(inputs_of(snow_of(1, 3, 8, 2, 0)), levels=())
        answer = view(make.ON, places, lambda: inputs, DAY, NOW)
        part = backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS)
        self.assertEqual(backcountry_check.faults(part, answer, DAY, NOW, NAMES, CENTERS), [])
        for late in ("2027-01-16T23:00:00Z", None):
            part["good_until"] = late
            found = backcountry_check.faults(part, answer, DAY, NOW, NAMES, CENTERS)
            self.assertEqual(found, ["end_is_too_late"])

    def test_a_place_with_no_answer_has_no_number(self):
        places = [make.place("sample-a")]
        answer = view(make.ON, places, lambda: inputs_of(make.votes()), DAY, NOW)
        part = copy.deepcopy(backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS))
        self.assertEqual(backcountry_check.faults(part, answer, DAY, NOW, NAMES, CENTERS), [])
        items(part)["sample-b"]["new_snow"]["value"] = 1.0
        self.assertIn(
            "value_without_an_answer",
            backcountry_check.faults(part, answer, DAY, NOW, NAMES, CENTERS),
        )


if __name__ == "__main__":
    unittest.main()
