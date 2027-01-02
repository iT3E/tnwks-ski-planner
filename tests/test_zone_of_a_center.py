"""A zone belongs to its center: two centers can have a zone of the same name. Each place and
value here is made up."""

import unittest
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import mock

import backcountry_sample as make
from backcountry_sample import BANDS, DAY, LINK, NOW, ON
from test_backcountry_page import Asked, items, page_of, part_of

from ski_planner.backcountry import check, danger, words
from ski_planner.backcountry import place as rules
from ski_planner.backcountry.danger import MapZone, Touch
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.backcountry.view import view

LOW_BAND, HIGH_BAND = BANDS[0], BANDS[-1]
WEST = timezone(timedelta(hours=-8))


def level(center, zone, number=2, band=LOW_BAND, **changes):
    return make.level(zone, number, band, center=center, **changes)


def place_of(name, *touches):
    """Each touch is a zone with its centers."""
    touched = tuple(Touch(zone, LOW_BAND, centers) for zone, *centers in touches)
    touched = tuple(replace(t, centers=tuple(t.centers)) for t in touched)
    return Place(name, touched, LINK, bands_proven=True, sources_not_read=0)


def on_map(center, zone):
    return MapZone(center, zone, 2, NOW - timedelta(hours=1), NOW)


Q = place_of("q", ("zone-q", "c1"))
Q_LOW = level("c1", "zone-q")
BOTH = place_of("p", ("x", "c1", "c2"))


class Case(unittest.TestCase):
    def inputs(self, places, levels, zones=()):
        names = [p.id for p in places]
        return Inputs(
            levels,
            {n: make.ground() for n in names},
            {n: make.votes() for n in names},
            zones_on_map=zones,
            known_zones=rules.zones_of(places),
        )

    def page(self, places, levels, zones=()):
        inputs = self.inputs(places, levels, zones)
        answer = view(ON, places, lambda: inputs, DAY, NOW)
        return answer, {p["id"]: p for p in answer["places"]}

    def assertStops(self, places, levels, zones=()):
        answer, rows = self.page(places, levels, zones)
        self.assertEqual(answer["failed_checks"], [])
        self.assertIsNone(rows["p"]["line"])
        self.assertIsNotNone(rows["p"]["not_placed"])
        self.assertEqual(answer["call"]["text"], words.NO_CALL_TODAY)
        self.assertEqual([r["rank"] for r in rows.values()], [None] * len(rows))

    def assertDoesNotStop(self, places, levels, zones=()):
        answer, rows = self.page(places, levels, zones)
        self.assertEqual(answer["failed_checks"], [])
        self.assertIsNone(rows["p"]["not_placed"])
        self.assertEqual(rows["q"]["rank"], 1)


class AReadingOfOneCenter(Case):
    def test_two_zones_of_two_centers(self):
        """The first row of the table: it was right before."""
        p = place_of("p", ("x", "c1"), ("y", "c2"))
        self.assertStops([p, Q], [Q_LOW, level("c1", "x"), level("c2", "y-new", 4)])

    def test_one_zone_name_of_two_centers(self):
        """The second row: the reading of c1 says nothing about the zone of c2."""
        self.assertStops([BOTH, Q], [Q_LOW, level("c1", "x"), level("c2", "x-new", 4)])
        self.assertStops([BOTH, Q], [Q_LOW, level("c2", "x"), level("c1", "x-new", 5)])

    def test_an_old_reading_of_the_other_center(self):
        for changes in ({"newest_not_read": True}, {"valid_to": NOW - timedelta(hours=1)}):
            old = level("c2", "x", 1, **changes)
            self.assertStops([BOTH, Q], [Q_LOW, level("c1", "x"), old, level("c2", "x-new", 4)])

    def test_both_centers_are_read(self):
        levels = [Q_LOW, level("c1", "x"), level("c2", "x"), level("c2", "other", 4)]
        self.assertDoesNotStop([BOTH, Q], levels)

    def test_one_center_stays_as_it_was(self):
        p = place_of("p", ("x", "c1"))
        self.assertDoesNotStop([p, Q], [Q_LOW, level("c1", "x"), level("c1", "other", 4)])
        self.assertStops([p, Q], [Q_LOW, level("c1", "x-new", 4)])
        # A High of a center that the place does not touch is not about it.
        self.assertDoesNotStop([p, Q], [Q_LOW, level("c2", "x-new", 4)])

    def test_less_proof_never_hides_a_high(self):
        """The name of a zone counts at each center. So a High that counts for a place whose
        zones are read also counts when one of them is not."""
        p = place_of("p", ("x", "c1"), ("y", "c1", "c2"))
        read = [Q_LOW, level("c1", "x"), level("c1", "y"), level("c2", "y")]
        for high in (level("c3", "x", 4, "a new band"), level("c3", "", 4)):
            for levels in (read, read[:-1]):
                with self.subTest(zone=high.zone, band=high.band, read=len(levels)):
                    self.assertStops([p, Q], [*levels, high])
        # In a band of the place it is the level of the place, and else it stops the call.
        high = level("c3", "x", 4)
        _, rows = self.page([p, Q], [*read, high])
        self.assertEqual(rows["p"]["line"]["published"]["danger"], 4)
        self.assertStops([p, Q], [*read[:-1], high])

    def test_a_high_with_a_name_that_is_no_text_still_stops(self):
        p = place_of("p", ("x", "c1"))
        for odd in (["x"], None, {"name": "x"}):
            self.assertStops([p, Q], [Q_LOW, level("c1", "x"), level("c1", odd, 4)])
            self.assertStops([p, Q], [Q_LOW, level(odd, "x-new", 4)])

    def test_a_touch_with_no_center_is_never_read(self):
        touches = (Touch("x", LOW_BAND, ()),)
        self.assertFalse(danger.zones_are_read(touches, [level("c1", "x")], DAY, NOW))


class AKnownZone(Case):
    """p touches y of c2. It has no reading, and the map still has y below High. Then only a
    High in a zone that no place of ours knows can be its new name."""

    P = place_of("p", ("y", "c2"))
    MAP = (on_map("c2", "y"),)

    def test_the_same_name_at_another_center_is_not_known(self):
        q = place_of("q", ("x", "c1"))
        levels = [level("c1", "x"), level("c2", "x", 4, HIGH_BAND)]
        self.assertStops([self.P, q], levels, self.MAP)

    def test_the_zone_of_the_same_center_is_known(self):
        q = place_of("q", ("x", "c2"))
        levels = [level("c2", "x"), level("c2", "x", 4, HIGH_BAND)]
        self.assertDoesNotStop([self.P, q], levels, self.MAP)


class TheCheckSeesItToo(Case):
    """Rows as a rule would make them that did not see the High."""

    def found(self, places, levels, zones=()):
        inputs = self.inputs(places, levels, zones)
        rows = [rules.look_at(p, inputs, DAY, NOW) for p in places]
        right = check.faults(rows, inputs, DAY, NOW).names()
        self.assertNotIn("high_is_not_seen", right)
        blind = [replace(r, high_not_placed=()) for r in rows]
        return check.faults(blind, inputs, DAY, NOW)

    def test_a_high_that_the_rules_did_not_see(self):
        unread = place_of("p", ("x", "c1"), ("y", "c2"))
        same_name = [AKnownZone.P, place_of("q", ("x", "c1"))]
        for name, places, levels, zones in (
            ("row 1", [unread, Q], [level("c1", "x"), level("c2", "y-new", 4)], ()),
            ("row 2", [BOTH, Q], [level("c1", "x"), level("c2", "x-new", 4)], ()),
            ("extreme", [BOTH, Q], [level("c1", "x"), level("c2", "x-new", 5)], ()),
            (
                "old reading",
                [BOTH, Q],
                [level("c1", "x"), level("c2", "x", newest_not_read=True), level("c2", "z", 4)],
                (),
            ),
            (
                "same name",
                same_name,
                [level("c1", "x"), level("c2", "x", 4, HIGH_BAND)],
                AKnownZone.MAP,
            ),
        ):
            with self.subTest(name):
                found = self.found(places, [Q_LOW, *levels], zones)
                self.assertEqual(found.places.get("p"), ("high_is_not_seen",))
                self.assertNotIn("q", found.places)

    def test_no_false_alarm(self):
        over = {"valid_from": NOW - timedelta(days=2), "valid_to": NOW - timedelta(hours=1)}
        later = {"valid_from": NOW + timedelta(days=2), "valid_to": NOW + timedelta(days=3)}
        read = [Q_LOW, level("c1", "x"), level("c2", "x")]
        half = read[:2]
        for name, levels in (
            ("both read", [*read, level("c2", "z", 4)]),
            ("below High", [*half, level("c2", "z", 3)]),
            ("over", [*half, level("c2", "z", 4, **over)]),
            ("another day", [*half, level("c2", "z", 4, **later)]),
            ("the center that was read", [*half, level("c1", "z", 4)]),
            ("another center", [*half, level("c3", "z", 4)]),
            (
                "no clock can hold it",
                [*half, level("c2", "z", 4, valid_to=datetime.max.replace(tzinfo=WEST))],
            ),
            (
                "nobody can read it",
                [*half, level("c2", ["z"], 4), level("c2", "z", 4, valid_to=None)],
            ),
        ):
            with self.subTest(name):
                self.assertNotIn("high_is_not_seen", self.found([BOTH, Q], levels).names())

    def test_then_nobody_has_a_rank(self):
        levels = [Q_LOW, level("c1", "x"), level("c2", "x-new", 4)]
        with mock.patch.object(danger, "zones_are_read", return_value=True):
            answer, rows = self.page([BOTH, Q], levels)
        self.assertEqual(answer["failed_checks"], ["high_is_not_seen"])
        self.assertEqual([r["rank"] for r in rows.values()], [None, None])


def old_zones_are_read(touches, levels, *_):
    """The fault of before: the name of a zone alone."""
    return all(t.zone in {x.zone for x in levels} for t in touches)


class OnlyTheCheckSeesIt(Case):
    """The rule has a fault, and the High still stops the call."""

    NEW_NAME = (Q_LOW, level("c1", "x"), level("c2", "x-new", 4))
    OWN_ZONE = (Q_LOW, level("c1", "x", 4))  # no reading of c2, so there is no line

    @staticmethod
    def each_fault():
        def blind():
            return mock.patch.object(rules, "_highs", return_value=((), False))

        def old():
            return mock.patch.object(danger, "zones_are_read", old_zones_are_read)

        here = OnlyTheCheckSeesIt
        return (
            ("the old rule", old, here.NEW_NAME),
            ("blind, new name", blind, here.NEW_NAME),
            ("blind, own zone", blind, here.OWN_ZONE),
        )

    def test_the_answer(self):
        for name, fault, levels in self.each_fault():
            with self.subTest(name), fault():
                answer, rows = self.page([BOTH, Q], levels)
                self.assertEqual(answer["failed_checks"], ["high_is_not_seen"])
                self.assertEqual(answer["call"]["text"], words.NO_CALL_TODAY)
                self.assertEqual([r["rank"] for r in rows.values()], [None, None])
                warning = rows["p"]["not_placed"]
                self.assertEqual(warning["text"], words.HIGH_NOT_PLACED)
                self.assertEqual([x["zone"] for x in warning["sources"]], [levels[-1].zone])
                self.assertIsNone(rows["q"]["not_placed"])

    def test_the_page(self):
        names = {"p": "Place P", "q": "Place Q"}
        for name, fault, levels in self.each_fault():
            with self.subTest(name), fault():
                places = [BOTH, Q]
                part = part_of(
                    page_of(Asked(None, places, self.inputs(places, levels)), names=names)
                )
                self.assertEqual(part["failed_checks"], ["high_is_not_seen"])
                self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)
                self.assertEqual(part["ranked"], [])
                self.assertEqual(items(part)["p"]["high"]["text"], words.HIGH_NOT_PLACED)
                self.assertIsNone(items(part)["q"]["high"])

    def test_the_highs_of_both_are_there_and_none_twice(self):
        first, second = level("c2", "x-new", 4), level("c2", "x-new", 5, HIGH_BAND)
        inputs = self.inputs([BOTH, Q], [Q_LOW, level("c1", "x"), first])
        row = rules.look_at(BOTH, inputs, DAY, NOW)
        held = rules.hold_back([row], ["p"], inputs, DAY, NOW, {"p": (first, second)})
        self.assertEqual(held[0].high_not_placed, (first, second))
        held = rules.hold_back([row], ["p"], inputs, DAY, NOW, {"q": (second,)})
        self.assertEqual(held[0].high_not_placed, (first,))


class OnlyTheRowShowsIt(Case):
    """The line of the place shows a High, the rule does not find it again, and another fault
    takes the line away."""

    PLACE = place_of("p", ("x", "c1"))
    LEVELS = (Q_LOW, level("c1", "x", 4))

    @staticmethod
    def two_faults():
        def missing(row, *_):
            return {"new_snow"} if row.place.id == "p" else set()

        stack = ExitStack()
        stack.enter_context(mock.patch.object(rules, "_highs", return_value=((), False)))
        stack.enter_context(mock.patch.object(check, "_missing_cautions", missing))
        return stack

    def test_the_answer(self):
        with self.two_faults():
            answer, rows = self.page([self.PLACE, Q], self.LEVELS)
        self.assertEqual(answer["failed_checks"], ["caution_is_missing"])
        self.assertIsNone(rows["p"]["line"])
        self.assertEqual(answer["call"]["text"], words.NO_CALL_TODAY)
        self.assertEqual([r["rank"] for r in rows.values()], [None, None])
        self.assertEqual(rows["p"]["not_placed"]["text"], words.HIGH_NOT_PLACED)
        self.assertEqual([x["zone"] for x in rows["p"]["not_placed"]["sources"]], ["x"])
        self.assertIsNone(rows["q"]["not_placed"])

    def test_the_page(self):
        places = [self.PLACE, Q]
        asked = Asked(None, places, self.inputs(places, self.LEVELS))
        with self.two_faults():
            part = part_of(page_of(asked, names={"p": "Place P", "q": "Place Q"}))
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)
        self.assertEqual(part["ranked"], [])
        self.assertEqual(items(part)["p"]["high"]["text"], words.HIGH_NOT_PLACED)
        self.assertIsNone(items(part)["q"]["high"])

    def held(self, row, unseen=None):
        inputs = self.inputs([self.PLACE], [])  # so the rule finds no High of its own
        return rules.hold_back([row], ["p"], inputs, DAY, NOW, unseen)[0]

    def test_each_level_of_the_line(self):
        for number in (1, 2, 3, 4, 5):
            with self.subTest(number):
                x = level("c1", "x", number)
                row = rules.look_at(self.PLACE, self.inputs([self.PLACE], [x]), DAY, NOW)
                self.assertEqual(row.line.danger, number)
                held = self.held(row)
                self.assertIsNone(held.line)
                self.assertEqual(held.high_not_placed, (x,) if number >= 4 else ())

    def test_the_warning_of_the_row(self):
        listed = level("c1", ["x"], 4)  # a name can be a list, so nothing here may need a hash
        other = level("c1", "x-new", 5)
        row = rules.unreadable(self.PLACE, high=(listed,))
        self.assertEqual(self.held(row).high_not_placed, (listed,))
        both = self.held(row, {"p": (listed, other)})
        self.assertEqual(both.high_not_placed, (listed, other))

    def test_the_rule_is_still_asked(self):
        x = level("c1", "x", 4)
        row = rules.unreadable(self.PLACE)  # it shows nothing
        held = rules.hold_back([row], ["p"], self.inputs([self.PLACE], [x]), DAY, NOW)[0]
        self.assertEqual(held.high_not_placed, (x,))

    def test_none_twice(self):
        x = level("c1", "x", 4)
        inputs = self.inputs([self.PLACE], [x])
        row = rules.look_at(self.PLACE, inputs, DAY, NOW)
        held = rules.hold_back([row], ["p"], inputs, DAY, NOW, {"p": (x,)})[0]
        self.assertEqual(held.high_not_placed, (x,))

    def test_a_line_from_two_zones(self):
        """One has a High and the other has not. It must not matter which one comes first."""
        place = place_of("p", ("x", "c1"), ("y", "c1"))
        for x, y in ((2, 4), (4, 2)):
            with self.subTest(x=x, y=y):
                levels = [level("c1", "x", x), level("c1", "y", y)]
                row = rules.look_at(place, self.inputs([place], levels), DAY, NOW)
                self.assertCountEqual(row.line.published.used, levels)
                with self.two_faults():
                    answer, rows = self.page([place, Q], [Q_LOW, *levels])
                self.assertEqual(answer["failed_checks"], ["caution_is_missing"])
                self.assertEqual(answer["call"]["text"], words.NO_CALL_TODAY)
                self.assertIsNone(rows["p"]["line"])
                shown = [source["zone"] for source in rows["p"]["not_placed"]["sources"]]
                self.assertEqual(shown, ["x" if x == 4 else "y"])

    def test_the_row_and_the_rule_have_different_highs(self):
        place = place_of("p", ("x", "c1"), ("y", "c1"))
        five, four = level("c1", "x", 5), level("c1", "y", 4)
        for name, row in (
            ("line", rules.look_at(place, self.inputs([place], [five]), DAY, NOW)),
            ("warning", rules.unreadable(place, high=(five,))),
        ):
            with self.subTest(name):
                inputs = self.inputs([place], [four])  # the rule sees this one only
                self.assertEqual(list(rules.highs(place, inputs, DAY, NOW)), [four])
                (held,) = rules.hold_back([row], ["p"], inputs, DAY, NOW)
                self.assertCountEqual(held.high_not_placed, [five, four])


class AHighInItsOwnZone(Case):
    def row(self, place, levels, **changes):
        inputs = self.inputs([place, Q], [Q_LOW, *levels])
        inputs = replace(inputs, **changes)
        return rules.look_at(place, inputs, DAY, NOW), inputs

    def names(self, row, inputs):
        return check.faults([row], inputs, DAY, NOW).names()

    def test_a_row_with_no_line_and_no_warning(self):
        row, inputs = self.row(BOTH, [level("c1", "x", 4)])
        self.assertEqual(self.names(row, inputs), [])
        found = self.names(replace(row, high_not_placed=()), inputs)
        self.assertEqual(found, ["high_is_not_seen"])

    def test_a_line_below_high(self):
        row, inputs = self.row(place_of("p", ("x", "c1")), [level("c1", "x", 4)])
        self.assertEqual((row.line.danger, row.high_not_placed), (4, ()))
        self.assertEqual(self.names(row, inputs), [])
        low = replace(row, line=replace(row.line, danger=2))
        self.assertIn("high_is_not_seen", self.names(low, inputs))

    def test_a_line_with_no_class_shows_its_high(self):
        p = place_of("p", ("x", "c1"))
        row, inputs = self.row(p, [level("c1", "x", 4)], terrain={})
        self.assertEqual((row.line.danger, row.line.terrain_class), (4, None))
        for high in (row.high_not_placed, ()):
            found = self.names(replace(row, high_not_placed=high), inputs)
            self.assertNotIn("high_is_not_seen", found)

    def test_a_high_of_another_zone_or_band_is_no_alarm(self):
        p = place_of("p", ("x", "c1"))
        for high in (level("c1", "x", 4, HIGH_BAND), level("c1", "z", 4)):
            row, inputs = self.row(p, [level("c1", "x"), high])
            self.assertEqual(self.names(row, inputs), [])


class AHighThatStartsDuringTheDay(Case):
    def test_the_check_sees_it(self):
        start = danger.ski_hours(DAY)[0] + timedelta(hours=3)
        for hours, is_seen in ((0, True), (6.9, True), (7, False)):
            at = start + timedelta(hours=hours)
            high = level("c2", "x-new", 4, valid_from=at, valid_to=at + timedelta(days=1))
            inputs = self.inputs([BOTH, Q], [Q_LOW, level("c1", "x"), high])
            rows = [rules.look_at(p, inputs, DAY, NOW) for p in (BOTH, Q)]
            self.assertEqual(bool(rows[0].high_not_placed), is_seen)
            blind = [replace(r, high_not_placed=()) for r in rows]
            found = check.faults(blind, inputs, DAY, NOW).places
            self.assertEqual(found, {"p": ("high_is_not_seen",)} if is_seen else {})


class AnEmptyName(Case):
    """A touch or a reading with no name of its center or its zone gives no line."""

    def no_line(self, place, levels):
        answer, rows = self.page([place, Q], [Q_LOW, *levels])
        self.assertEqual(answer["failed_checks"], [])
        self.assertIsNone(rows["p"]["line"])
        self.assertIsNone(rows["p"]["rank"])
        return answer, rows

    def test_in_the_list_and_in_the_reading(self):
        for empty in ("", "  "):
            for center, zone in ((empty, "x"), ("c1", empty)):
                with self.subTest(center=center, zone=zone):
                    self.no_line(place_of("p", (zone, center)), [level(center, zone)])

    def test_a_high_beside_it_stops_the_call(self):
        for center, zone in (("", "x"), ("c1", "")):
            p = place_of("p", (zone, center))
            answer, rows = self.no_line(p, [level(center, zone), level("c1", "x-new", 4)])
            self.assertEqual(answer["call"]["text"], words.NO_CALL_TODAY)
            self.assertIsNone(rows["q"]["rank"])

    def test_in_one_of_two_centers(self):
        p = place_of("p", ("x", "c1", ""))
        self.no_line(p, [level("c1", "x"), level("", "x")])

    def test_only_in_a_reading(self):
        self.no_line(place_of("p", ("x", "c1")), [level("c1", "x"), level(" ", "x")])

    def test_the_check_has_it_too(self):
        good = place_of("p", ("x", "c1"))
        row = rules.look_at(good, self.inputs([good], [level("c1", "x")]), DAY, NOW)
        for center, zone in (("", "x"), ("c1", ""), (" ", " ")):
            with self.subTest(center=center, zone=zone):
                p = place_of("p", (zone, center))
                inputs = self.inputs([p], [level(center, zone)])
                found = check.faults([replace(row, place=p)], inputs, DAY, NOW).names()
                self.assertIn("danger_is_not_the_published_one", found)
        inputs = self.inputs([good], [level("c1", "x"), level("", "x")])
        found = check.faults([row], inputs, DAY, NOW).names()
        self.assertIn("danger_is_not_the_published_one", found)


if __name__ == "__main__":
    unittest.main()
