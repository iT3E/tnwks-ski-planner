"""A zone belongs to its center: two centers can have a zone of the same name. Each place and
value here is made up."""

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import mock

import backcountry_sample as make
from backcountry_sample import BANDS, DAY, LINK, NOW, ON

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
    return Place(name, touched, LINK, bands_proven=True)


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


if __name__ == "__main__":
    unittest.main()
