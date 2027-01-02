"""The join of all areas of a place. All places, areas, outlines and heights are made up."""

import ast
import hashlib
import inspect
import random
import unittest
from dataclasses import fields, replace
from datetime import date
from itertools import permutations
from pathlib import Path
from unittest import mock

import test_zone_join as sample

from ski_planner import elevation_file, place_join, utm, zone_join
from ski_planner.area_file import Areas, Drawn, NotCovered, fingerprint
from ski_planner.backcountry import danger
from ski_planner.elevation_file import Loaded
from ski_planner.place_join import Elevation, Inputs, Touch, Versions, join_places
from ski_planner.places import (
    AVALANCHE_CENTERS,
    BANDS,
    NONE,
    NOT_KNOWN,
    PUBLISHED,
    Center,
    Place,
    PlaceError,
    Route,
    Source,
)
from ski_planner.zone_join import ABOVE, BELOW, NEAR_TREELINE, Ground, Near, ZoneMap

ONE, TWO, THREE, FOUR, FIVE = (digit * 64 for digit in "12345")
STATED = "the fingerprint of its route"  # inputs() puts the right one in its place
PAGE = "https://example.invalid/page"
OUTLINES = ZoneMap([sample.A, sample.B])
WEST = sample.leg((100, 200), (200, 300))  # in zone a
EAST = sample.leg((700, 200), (800, 300))  # in zone b
GROUND = sample.ground(size=100)
LOW_A = Touch("a", BELOW, ("sample-center",))
LOW_B = Touch("b", BELOW, ("sample-center",))


def route(way):
    return Route(way, "Made up", None, "low", (Source("Made up", PAGE, date(2026, 12, 1)),))


def place(name, *ways, center="sample-center", forecast=PUBLISHED):
    center = center and Center(center, "Made up", "https://example.invalid/")
    routes = tuple(map(route, ways))
    return Place(name, "Made up", 46.9, -121.7, 5000, center, routes, forecast=forecast)


def drawn(area=WEST, of="p1", **more):
    whole = {"not_covered": (), "drawn_for": STATED, "sources_read": {PAGE: True}}
    return Drawn(of, area, **whole | more)


def right(way):
    """The ID of the place is no part of it, and all else is the same in each made-up place."""
    return fingerprint(place("p1"), route(way))


def stated(areas):
    return {
        way: replace(x, drawn_for=right(way)) if x.drawn_for == STATED else x
        for way, x in areas.items()
    }


def height(ground=GROUND, version=FOUR, fault=None):
    return Elevation(Loaded(ground, fault), version)


def inputs(places, areas, **more):
    """The same elevation for each route, if nothing else is given."""
    made = {
        "places": places,
        "areas": areas if isinstance(areas, Areas) else Areas(stated(areas)),
        "outlines": OUTLINES,
        "outlines_version": THREE,
        "limits_version": FIVE,
        "elevation": {r.id: height() for p in places for r in p.routes},
    }
    return Inputs(**made | more)


def joined(made, near=sample.CLOSE, centers=("sample-center",)):
    """NEAR and the centers are no arguments of the code, so a test sets them in the module."""
    known = mock.patch.object(place_join, "AVALANCHE_CENTERS", dict.fromkeys(centers))
    with mock.patch.object(zone_join, "NEAR", near), known:
        return join_places(made)


def versions(**more):
    made = Versions(
        *(mock.ANY, THREE, FIVE, ("sample-center",), (FOUR,)), sample.CLOSE, None, 5, 3, 3
    )
    return replace(made, **more)


class Case(unittest.TestCase):
    def ask(self, places, areas, near=sample.CLOSE, centers=("sample-center",), **more):
        """All answers by the ID of the place. One that is not known has no touch and a
        reason, and one that is known has no reason."""
        found = joined(inputs(places, areas, **more), near, centers)
        self.assertEqual([x.place_id for x in found], [p.id for p in places])
        for x, p in zip(found, places, strict=True):
            self.assertEqual([r.route_id for r in x.routes], [r.id for r in p.routes])
            reasons = [*x.faults, *(r.fault for r in x.routes if r.fault)]
            self.assertEqual(x.is_known, not reasons, reasons)
            self.assertEqual(bool(x.touches), x.is_known)
        return {x.place_id: x for x in found}

    def faults(self, *args, **more):
        """Of the place p1: its own, and those of its routes."""
        found = self.ask(*args, **more)["p1"]
        return found.faults, tuple(r.fault for r in found.routes)


class AllAreas(Case):
    def test_the_zones_of_all_areas(self):
        for ways in permutations(("r1", "r2")):
            found = self.ask([place("p1", *ways)], {"r1": drawn(), "r2": drawn(EAST)})["p1"]
            self.assertEqual(found.touches, (LOW_A, LOW_B))

    def test_the_bands_of_all_areas_in_the_order_of_the_height(self):
        steps = sample.ground(lambda r, c: 2000.0 if c < 40 else 1700.0 if c < 60 else 1000.0)
        wide = ZoneMap([sample.zone("a", sample.box(-900, -900, 1900, 1900))])
        middle = sample.leg((450, 200), (550, 300))
        areas = {"r1": drawn(), "r2": drawn(EAST), "r3": drawn(middle)}
        ways = place("p1", "r1", "r2", "r3")
        found = self.ask(
            [ways], areas, outlines=wide, elevation=dict.fromkeys(areas, height(steps))
        )
        bands = [t.band for t in found["p1"].touches]
        self.assertEqual(bands, [BELOW, NEAR_TREELINE, ABOVE])

    def test_one_more_area_never_removes_a_touch(self):
        """Each answer is also the sum of the answers for each route alone."""
        luck = random.Random(7)
        rough = sample.ground(lambda r, c: 1300.0 + 7 * c + 3 * r)
        for _ in range(20):
            areas = {}
            for i in range(4):
                x, y = luck.uniform(50, 850), luck.uniform(50, 850)
                end = (x + luck.uniform(10, 90), y + luck.uniform(10, 90))
                areas[f"r{i}"] = drawn(sample.leg((x, y), end))
            hills = dict.fromkeys(areas, height(rough))
            before = set()
            for i in range(1, 5):
                ways = list(areas)[:i]
                some = {way: areas[way] for way in ways}
                now = self.ask([place("p1", *ways)], some, elevation=hills)["p1"].touches
                last = ways[-1]
                alone = self.ask([place("p1", last)], {last: areas[last]}, elevation=hills)
                self.assertEqual(set(now), before | set(alone["p1"].touches))
                before = set(now)

    def test_two_centers(self):
        """The same name of a zone is one touch with both centers, and only in the bands
        that both have there."""
        other = replace(sample.B, center="other-center", zone="a")
        areas = {"r1": drawn(), "r2": drawn(EAST)}
        places = [place("p1", "r1", "r2")]
        found = self.ask(places, areas, outlines=ZoneMap([sample.A, other]))["p1"]
        both = Touch("a", BELOW, ("other-center", "sample-center"))
        self.assertEqual(found.touches, (both,))
        high = sample.ground(lambda r, c: 1000.0 if c < 50 else 2000.0)
        hills = dict.fromkeys(areas, height(high))
        found = self.ask(places, areas, outlines=ZoneMap([sample.A, other]), elevation=hills)
        above = Touch("a", ABOVE, ("other-center",))
        self.assertEqual(found["p1"].touches, (LOW_A, above))
        named = ZoneMap([sample.A, replace(other, zone="b")])
        found = self.ask(places, areas, outlines=named)["p1"]
        self.assertEqual(found.touches, (LOW_A, replace(LOW_B, centers=("other-center",))))

    def test_the_touch_has_the_fields_of_the_rules(self):
        names = [[f.name for f in fields(x)] for x in (Touch, danger.Touch)]
        self.assertEqual(*names)


class OneIsNotKnown(Case):
    def test_a_fault_at_each_position(self):
        """It names its route, the good ones have no fault, and nothing of them is shown."""
        ways = ("r1", "r2", "r3")
        good = {"r1": drawn(), "r2": drawn(EAST), "r3": drawn()}
        outside = drawn(sample.leg((-970, 200), (-940, 300)))
        partly = drawn(sample.leg((-950, 200), (-800, 300)))
        wide = sample.ground(lambda r, c: 1000.0, size=300)
        wide = replace(wide, west_m=wide.west_m - 1000, north_m=wide.north_m + 1000)
        for i, way in enumerate(ways):
            cases = (
                (good | {way: Drawn("p1", fault="area_broken")}, {}, "area_broken"),
                (good | {way: Drawn("p1", fault="area_missing")}, {}, "area_missing"),
                ({k: v for k, v in good.items() if k != way}, {}, "area_missing"),
                (good | {way: drawn(None)}, {}, "area_broken"),
                (good | {way: outside}, {way: height(wide)}, "outside_the_outlines"),
                (good | {way: partly}, {way: height(wide)}, "partly_outside_the_outlines"),
                (good, {way: height(None, fault="limit_not_decided")}, "limit_not_decided"),
                (good, {way: height(None)}, "ground_broken"),
                (good, {way: height("no ground")}, "ground_broken"),
                (good, {way: height(sample.ground(None))}, "elevation_missing"),
                (good, {way: None}, "elevation_missing"),
                (good, {way: Elevation(None, FOUR)}, "elevation_missing"),
            )
            for areas, heights, fault in cases:
                elevation = dict.fromkeys(ways, height()) | heights
                found = self.faults([place("p1", *ways)], areas, elevation=elevation)
                want = tuple(fault if j == i else None for j in range(3))
                self.assertEqual(found, ((), want), fault)

    def test_each_route_has_its_own_reason(self):
        areas = {"r1": Drawn("p1", fault="area_broken"), "r3": drawn()}
        found = self.faults([place("p1", "r1", "r2", "r3")], areas)
        self.assertEqual(found, ((), ("area_broken", "area_missing", None)))

    def test_it_stays_with_its_place(self):
        places = [place("p2", "r3"), place("p1", "r1", "r2")]
        found = self.ask(places, {"r1": drawn(), "r3": drawn(EAST, "p2")})
        self.assertFalse(found["p1"].is_known)
        self.assertEqual(found["p2"].touches, (LOW_B,))

    def test_near_is_not_decided(self):
        """No more place counts as incomplete because of it."""
        found = joined(inputs([place("p1", "r1")], {"r1": drawn()}), near=None)[0]
        self.assertEqual((found.routes[0].fault, found.is_incomplete), ("near_not_decided", False))
        self.assertEqual((found.touches, found.is_known), ((), False))

    def test_a_broken_outline_is_for_all(self):
        places = [place("p1", "r1"), place("p2", "r2")]
        found = self.ask(places, {"r1": drawn(), "r2": drawn(of="p2")}, outlines=ZoneMap([None]))
        self.assertEqual({x.routes[0].fault for x in found.values()}, {"outline_broken"})


class TheListAndTheFile(Case):
    def test_a_file_with_a_fault(self):
        """No area is called missing, because nobody knows which ones the file has."""
        full = {"r1": drawn()}
        for bad in (Areas(fault="area_broken"), Areas(full, "area_broken"), Areas({"r1": None})):
            self.assertEqual(self.faults([place("p1", "r1")], bad), ((), ("area_broken",)))
        for bad in (None, full, Areas(None)):
            made = replace(inputs([place("p1", "r1")], {}), areas=bad)
            self.assertEqual(joined(made)[0].routes[0].fault, "area_broken")

    def test_an_area_that_the_list_does_not_know(self):
        """The list can have lost a route of this place. An other place is as before."""
        places = [place("p1", "r1"), place("p2", "r2")]
        good = {"r1": drawn(), "r2": drawn(of="p2")}
        for stray in (drawn(EAST), Drawn("p1", fault="area_missing")):
            found = self.ask(places, good | {"r9": stray})
            self.assertEqual(found["p1"].faults, ("area_not_in_the_list",))
            self.assertIsNone(found["p1"].routes[0].fault)
            self.assertTrue(found["p2"].is_known)

    def test_an_area_of_a_place_that_the_list_does_not_know(self):
        """Nobody can say of which place it is, so it is of each one."""
        places = [place("p1", "r1"), place("p2", "r2")]
        ids = {"p1", "p2"}
        good = {"r1": drawn(), "r2": drawn(of="p2")}
        self.assertTrue(all(x.is_known for x in self.ask(places, good).values()))
        self.assertEqual(place_join.areas_of_nobody(ids, Areas(good)), 0)
        for strays in ({"r9": drawn(of="p9")}, {"r8": drawn(of="p8"), "r9": drawn(None, "p9")}):
            found = self.ask(places, good | strays)
            self.assertEqual([x.faults for x in found.values()], [("area_of_nobody",)] * 2)
            self.assertFalse(any(x.is_known or x.is_incomplete for x in found.values()))
            number = place_join.areas_of_nobody(ids, Areas(good | strays))
            self.assertEqual(number, len(strays))
        # A wrong ID of the route alone is an other fault, and it has its own name.
        self.assertEqual(place_join.areas_of_nobody(ids, Areas(good | {"r9": drawn()})), 0)

    def test_a_route_that_the_list_lost_and_a_wrong_place(self):
        """Two mistakes at one time. Without the fault of all, p1 looks known with one way less."""
        places = [place("p1", "r1"), place("p2", "r2")]
        areas = {"r1": drawn(), "r-lost": drawn(EAST, "p-1"), "r2": drawn(of="p2")}
        for found in self.ask(places, areas).values():
            self.assertEqual((found.faults, found.touches), (("area_of_nobody",), ()))
            self.assertEqual((found.is_known, found.is_incomplete), (False, False))

    def test_an_unknown_area_of_a_place_beside_one_of_nobody(self):
        """The first one is for its place only. The other one is still for each place."""
        places = [place("p1", "r1"), place("p2", "r2")]
        areas = {"r1": drawn(), "r2": drawn(of="p2"), "r8": drawn(), "r9": drawn(of="p9")}
        found = self.ask(places, areas)
        self.assertEqual(found["p1"].faults, ("area_not_in_the_list", "area_of_nobody"))
        self.assertEqual(found["p2"].faults, ("area_of_nobody",))

    def test_a_wrong_id_in_the_file_of_the_areas(self):
        places = [place("p1", "r1"), place("p2", "r2")]
        nobody = ("area_of_nobody",)
        for areas, own, route, others in (
            ({"r1": drawn(of="p-1")}, nobody, "area_of_an_other_place", nobody),
            ({"r-1": drawn()}, ("area_not_in_the_list",), "area_missing", ()),
            ({"r-1": drawn(of="p-1")}, nobody, "area_missing", nobody),
        ):
            found = self.ask(places, areas | {"r2": drawn(of="p2")})
            self.assertEqual((found["p1"].faults, found["p1"].routes[0].fault), (own, route))
            self.assertEqual((found["p2"].faults, found["p2"].is_known), (others, not others))

    def test_an_id_counts_only_letter_by_letter(self):
        """No space and no capital is overlooked, in the ID of a place or of a route."""
        for bad in ("p1 ", " p1", "P1", "p1\n"):
            found = self.faults([place("p1", "r1")], {"r1": drawn(of=bad)})
            self.assertEqual(found, (("area_of_nobody",), ("area_of_an_other_place",)), bad)
        for bad in ("r1 ", " r1", "R1", "r1\n"):
            found = self.faults([place("p1", "r1")], {bad: drawn()})
            self.assertEqual(found, (("area_not_in_the_list",), ("area_missing",)), bad)

    def test_an_area_under_an_other_place(self):
        places = [place("p1", "r1"), place("p2", "r2"), place("p3", "r3")]
        good = {"r1": drawn(), "r2": drawn(of="p2"), "r3": drawn(of="p3")}
        found = self.ask(places, good | {"r1": drawn(of="p2")})
        self.assertEqual(found["p1"].routes[0].fault, "area_of_an_other_place")
        self.assertEqual(found["p2"].faults, ("area_not_in_the_list",))
        self.assertTrue(found["p3"].is_known)
        found = self.ask(places, good | {"r1": drawn(of="p9")})
        self.assertEqual(found["p1"].routes[0].fault, "area_of_an_other_place")
        self.assertEqual({x.faults for x in found.values()}, {("area_of_nobody",)})

    def test_the_same_route_twice(self):
        twice = "route_twice_in_the_list"
        found = self.faults([place("p1", "r1", "r1")], {"r1": drawn()})
        self.assertEqual(found, ((), (twice, twice)))
        places = [place("p1", "r1", "r2"), place("p2", "r1"), place("p3", "r3")]
        areas = {"r1": drawn(), "r2": drawn(), "r3": drawn(of="p3")}
        found = self.ask(places, areas)
        self.assertEqual([r.fault for r in found["p1"].routes], [twice, None])
        self.assertEqual([r.fault for r in found["p2"].routes], [twice])
        self.assertTrue(found["p3"].is_known)

    def test_the_same_place_twice(self):
        places = [place("p1", "r1"), place("p1", "r2")]
        found = joined(inputs(places, {"r1": drawn(), "r2": drawn()}))
        self.assertEqual([x.faults for x in found], [("place_twice_in_the_list",)] * 2)
        self.assertEqual([x.touches for x in found], [(), ()])

    def test_a_place_with_no_route(self):
        found = self.ask([place("p1"), place("p2", "r2")], {"r2": drawn(of="p2")})
        self.assertEqual(found["p1"].faults, ("place_without_a_route",))
        self.assertTrue(found["p2"].is_known)

    def test_a_list_that_is_none(self):
        bad_routes = (replace(place("p1"), routes=None), replace(place("p1"), routes=("r1",)))
        for bad in (None, [], (), "p1", {"p1": 1}, [None], *([x] for x in bad_routes)):
            with self.assertRaises(PlaceError):
                joined(replace(inputs([place("p1")], {}), places=bad))


class TheCenters(Case):
    """Zone a is of one center, and zone o of an other one lies over all of it."""

    both = ("other-center", "sample-center")
    over = sample.zone("o", sample.box(-900, -900, 1900, 1900))
    over = replace(over, center="other-center")

    def test_a_center_with_no_outline(self):
        """The ground is covered without it, so nothing else would show it."""
        places = [place("p1", "r1"), place("p2", "r2")]
        areas = {"r1": drawn(), "r2": drawn(of="p2")}
        full = ZoneMap([sample.A, sample.B, self.over])
        found = self.ask(places, areas, outlines=full, centers=self.both)["p1"]
        self.assertEqual({t.centers for t in found.touches}, {(c,) for c in self.both})
        for zones in ([sample.A, sample.B], [self.over]):
            found = self.ask(places, areas, outlines=ZoneMap(zones), centers=self.both)
            for x in found.values():
                self.assertEqual(x.faults, ("center_with_no_outline",))
                self.assertIsNone(x.routes[0].fault)

    def test_it_asks_for_all_centers_that_we_know(self):
        """The caller has no word in it, and no answer without one of them is whole."""
        self.assertFalse([f.name for f in fields(Inputs) if "center" in f.name])
        centers = tuple(AVALANCHE_CENTERS)
        zones = [replace(self.over, center=c) for c in centers]
        for bad in (zones[1:], zones[:-1], [*zones[1:], replace(self.over, center="NWAC")], []):
            made = inputs([place("p1", "r1", center=centers[0])], {"r1": drawn()})
            found = joined(replace(made, outlines=ZoneMap(bad)), centers=centers)[0]
            self.assertIn("center_with_no_outline", found.faults)
            self.assertFalse(found.is_known)
        with mock.patch.object(zone_join, "NEAR", sample.CLOSE):
            found = join_places(replace(made, outlines=ZoneMap(zones)))[0]
            fewer = join_places(replace(made, outlines=ZoneMap(zones[:-1])))[0]
        self.assertEqual((found.is_known, fewer.is_known), (True, False))
        self.assertEqual(found.versions.centers, tuple(sorted(centers)))

    def test_the_centers_are_in_the_versions(self):
        args = [place("p1", "r1")], {"r1": drawn()}
        more = {"outlines": ZoneMap([sample.A, sample.B, self.over])}
        one = self.ask(*args, **more)["p1"].versions
        two = self.ask(*args, centers=self.both[::-1], **more)["p1"].versions
        self.assertEqual((one, two), (versions(), versions(centers=self.both)))

    def test_the_center_of_the_list(self):
        """It must be one of those that the areas of the place touch together."""
        other = replace(sample.B, center="other-center")
        areas = {"r1": drawn(), "r2": drawn(EAST), "r3": drawn(EAST, "p2")}
        for center, forecast, want in (
            ("other-center", PUBLISHED, ()),
            ("sample-center", PUBLISHED, ("center_of_the_list_not_touched",)),
            (None, NONE, ("center_touched_and_the_list_says_none",)),
            (None, NOT_KNOWN, ("center_touched_and_the_list_says_not_known",)),
        ):
            places = [
                place("p1", "r1", "r2", center="other-center"),
                place("p2", "r3", center=center, forecast=forecast),
            ]
            found = self.ask(places, areas, outlines=ZoneMap([sample.A, other]), centers=self.both)
            self.assertTrue(found["p1"].is_known)
            self.assertEqual(found["p2"].faults, want)
            self.assertIsNone(found["p2"].routes[0].fault)

    def test_the_list_says_none_and_the_area_is_outside(self):
        """Then the list can be right, and the only reason is that of the area."""
        places = [place("p1", "r1", center=None, forecast=NONE)]
        far = ZoneMap([sample.zone("a", sample.box(5000, 5000, 6000, 6000))])
        found = self.faults(places, {"r1": drawn()}, outlines=far)
        self.assertEqual(found, ((), ("outside_the_outlines",)))

    def test_the_center_is_no_fault_before_all_routes_are_known(self):
        for says in ({"center": "other-center"}, {"center": None, "forecast": NONE}):
            places = [place("p1", "r1", "r2", **says)]
            self.assertEqual(self.faults(places, {"r1": drawn()}), ((), (None, "area_missing")))


def sourced(way, *urls):
    return replace(route(way), sources=tuple(Source("x", u, date(2026, 12, 1)) for u in urls))


class TheSources(Case):
    """Section 4.1.3: a place can be known although we could not read each source, if it says how
    many. With no number it is incomplete."""

    X, Y, Z = (f"https://example.invalid/{x}" for x in "xyz")

    def found(self, routes, said):
        listed = replace(place("p1"), routes=tuple(routes))
        areas = {
            r.id: drawn(sources_read=s, drawn_for=fingerprint(listed, r))
            for r, s in zip(routes, said, strict=True)
        }
        return self.ask([listed], areas)["p1"]

    def test_the_number(self):
        one = sourced("r1", self.X, self.Y, self.Z)
        for read, number in (((1, 1, 1), 0), ((1, 0, 1), 1), ((0, 0, 1), 2)):
            said = dict(zip((self.X, self.Y, self.Z), map(bool, read), strict=True))
            found = self.found([one], [said])
            self.assertEqual((found.is_known, found.sources_not_read), (True, number))

    def test_a_source_of_two_routes_counts_one_time(self):
        routes = sourced("r1", self.X, self.Y), sourced("r2", self.Y, self.Z)
        said = {self.X: True, self.Y: False}, {self.Y: False, self.Z: True}
        self.assertEqual(self.found(routes, said).sources_not_read, 1)
        # Read for one route and not for the other: it is not read.
        said = {self.X: True, self.Y: True}, {self.Y: False, self.Z: True}
        self.assertEqual(self.found(routes, said).sources_not_read, 1)
        said = {self.X: False, self.Y: True}, {self.Y: False, self.Z: True}
        self.assertEqual(self.found(routes, said).sources_not_read, 2)

    def test_no_number(self):
        """Also when the list has a new source, or one less than the file."""
        one = sourced("r1", self.X, self.Y)
        for said in (None, {}, {self.X: True}, {self.X: True, self.Y: True, self.Z: True}):
            found = self.found([one], [said])
            self.assertEqual(found.routes[0].fault, "sources_not_read_not_known", said)
            self.assertEqual((found.sources_not_read, found.is_incomplete), (None, True))
        two = self.found([one, sourced("r2", self.Z)], [{self.X: True, self.Y: False}, None])
        self.assertEqual((two.touches, two.sources_not_read, two.is_incomplete), ((), None, True))

    def test_nothing_was_read(self):
        """The sources that we read must cover the way, and here there is none."""
        for routes, said in (([sourced("r1", self.X)], [{self.X: False}]), ([sourced("r1")], [{}])):
            found = self.found(routes, said)
            self.assertEqual(found.routes[0].fault, "no_source_of_the_route_read")
            self.assertTrue(found.is_incomplete)


class Incomplete(Case):
    """Only an area that is not drawn in full makes a place incomplete. Each other reason still
    stops the call for all places (section 4.1.3)."""

    def found(self, *ways, areas=(), listed=(), **more):
        places = [place("p1", *ways, **dict(listed)), place("p2", "r9")]
        found = self.ask(places, {"r9": drawn(of="p2"), **dict(areas)}, **more)
        self.assertFalse(found["p1"].is_known)
        return found["p1"].is_incomplete

    def test_an_area_that_is_not_drawn_in_full(self):
        for bad in (
            None,
            drawn(None, fault="area_missing"),
            drawn(None, fault="area_broken"),
            drawn(zone_join.Area([])),
            drawn(not_covered=None),
            drawn(not_covered=(NotCovered("A made up way"),)),
            drawn(drawn_for=None),
            drawn(drawn_for=ONE),
            drawn(sources_read=None),
        ):
            areas = {} if bad is None else {"r1": bad}
            self.assertTrue(self.found("r1", areas=areas), bad)
            self.assertTrue(self.found("r1", "r2", areas={**areas, "r2": drawn()}), bad)

    def test_each_other_reason(self):
        """Alone, and beside a route with no area."""
        other = {"r1": drawn()}
        only_b = {"outlines": ZoneMap([sample.B])}
        for area, fault in (
            (WEST, "outside_the_outlines"),
            (sample.leg((400, 200), (600, 300)), "partly_outside_the_outlines"),
        ):
            places, areas = [place("p1", "r1", "r2")], {"r1": drawn(area)}
            self.assertEqual(self.ask(places, areas, **only_b)["p1"].routes[0].fault, fault)
            self.assertFalse(self.found("r1", areas=areas, **only_b), fault)
            self.assertFalse(self.found("r1", "r2", areas=areas, **only_b), fault)
        for name, areas, more in (
            ("no height", other, {"elevation": {}}),
            ("a broken height", other, {"elevation": {"r1": height(fault="known_point_missed")}}),
            ("a broken outline", other, {"outlines": ZoneMap([None, sample.A])}),
            ("an area of an other place", {"r1": drawn(of="p2")}, {}),
            ("an area that the list lacks", {**other, "r7": drawn()}, {}),
            ("no version", other, {"outlines_version": None}),
            ("a center with no outline", other, {"centers": ("sample-center", "other-center")}),
            ("the other center", other, {"listed": {"center": "other-center"}}),
            ("the list says none", other, {"listed": {"center": None, "forecast": NONE}}),
            ("the list says not known", other, {"listed": {"center": None, "forecast": NOT_KNOWN}}),
        ):
            self.assertFalse(self.found("r1", areas=areas, **more), name)
            if name != "the other center":  # nobody can say that before all areas are there
                self.assertFalse(self.found("r1", "r2", areas=areas, **more), name)
        self.assertFalse(self.found(), "no route")
        self.assertFalse(self.found("r1", "r1"), "a route two times")

    def test_two_faults_on_one_route(self):
        """A gap in the drawing must not hide a fault that stops the call for all places."""
        gaps = {
            "way_of_the_route_missing": {"not_covered": (NotCovered("A made up way"),)},
            "area_not_for_this_form_of_the_route": {"drawn_for": ONE},
            "sources_not_read_not_known": {"sources_read": None},
        }
        faults = (
            ("elevation_missing", {"elevation": {}}),
            ("limit_not_decided", {"elevation": {"r1": height(None, fault="limit_not_decided")}}),
            ("outside_the_outlines", {"outlines": ZoneMap([sample.B])}),
            ("near_not_decided", {"near": None}),
        )
        for gap, change in gaps.items():
            areas, places = {"r1": drawn(**change)}, [place("p1", "r1")]
            found = self.ask(places, areas)["p1"]
            self.assertEqual((found.routes[0].fault, found.is_incomplete), (gap, True))
            self.assertEqual(found.touches, ())
            for fault, more in faults:
                found = self.ask(places, areas, **more)["p1"]
                said = (found.routes[0].fault, found.is_incomplete, found.touches)
                self.assertEqual(said, (fault, False, ()), gap)

    def test_a_fault_of_the_file_is_no_gap_in_one_area(self):
        for bad in (Areas(fault="area_broken"), None, Areas({"r1": None})):
            found = joined(replace(inputs([place("p1", "r1")], {}), areas=bad))[0]
            self.assertEqual((found.is_known, found.is_incomplete), (False, False))
            self.assertIsNone(found.sources_not_read)

    def test_a_known_place_is_not_incomplete(self):
        found = self.ask([place("p1", "r1")], {"r1": drawn()})["p1"]
        self.assertEqual((found.is_known, found.is_incomplete), (True, False))


class TheHeightsOfTheBands(Case):
    args = ([place("p1", "r1")], {"r1": drawn()})
    bare = ZoneMap([replace(z, limits=None) for z in (sample.A, sample.B)])

    def test_no_heights_say_so(self):
        found = self.ask(*self.args, outlines=self.bare, limits_version="no_limits")["p1"]
        self.assertEqual((found.faults, found.routes[0].fault), ((), None))
        self.assertEqual(found.touches, tuple(replace(LOW_A, band=band) for band in BANDS))
        self.assertEqual(found.versions, versions(limits="no_limits"))

    def test_a_version_that_says_something_else(self):
        wrong = ("limits_version_does_not_fit",)
        found = self.ask(*self.args, limits_version="no_limits")["p1"]
        self.assertEqual((found.faults, found.routes[0].fault), (wrong, None))
        self.assertEqual(self.ask(*self.args, outlines=self.bare)["p1"].faults, wrong)
        some = ZoneMap([sample.A, self.bare.zones[1]])
        self.assertTrue(self.ask(*self.args, outlines=some)["p1"].is_known)


class TheRouteOfAnArea(Case):
    def test_a_route_that_has_changed(self):
        """Only this one is lost, and the others stay as they are."""
        places = [place("p1", "r1"), place("p2", "r2")]
        areas = {"r1": drawn(), "r2": drawn(of="p2")}
        way = replace(route("r1"), turn_around="Other")
        for change in ({"routes": (way,)}, {"height_ft": 5001}, {"lat": 46.91}):
            found = self.ask([replace(places[0], **change), places[1]], areas)
            fault = "area_not_for_this_form_of_the_route"
            self.assertEqual(found["p1"].routes[0].fault, fault)
            self.assertTrue(found["p2"].is_known)

    def test_an_area_that_does_not_say_its_route(self):
        good = right("r1")
        for bad in (None, "", good[:-1], good.upper(), good + " ", right("r2")):
            found = self.faults([place("p1", "r1")], {"r1": drawn(drawn_for=bad)})
            self.assertEqual(found, ((), ("area_not_for_this_form_of_the_route",)), bad)


class TheElevation(Case):
    def setUp(self):
        self.places = [place("p1", "r1", "r2")]
        self.areas = {"r1": drawn(), "r2": drawn(EAST)}

    def other_zone(self):
        """The same ground on the grid of the next UTM zone."""
        east, north = utm.to_grid(11)(*sample.at(500, 500))
        return Ground(11, east - 1000, north + 1000, 10.0, [[1000.0] * 200] * 200)

    def test_two_utm_zones(self):
        next_zone = height(self.other_zone())
        for elevation in ({"r1": next_zone, "r2": height()}, {"r1": height(), "r2": next_zone}):
            found = self.faults(self.places, self.areas, elevation=elevation)
            self.assertEqual(found, (("two_utm_zones",), (None, None)))
        both = self.ask(self.places, self.areas, elevation=dict.fromkeys(self.areas, next_zone))
        self.assertEqual(both["p1"].touches, (LOW_A, LOW_B))

    def test_two_elevation_files(self):
        for versions in ((ONE, TWO), (TWO, ONE)):
            elevation = {f"r{i}": height(version=v) for i, v in enumerate(versions, 1)}
            found = self.ask(self.places, self.areas, elevation=elevation)["p1"]
            self.assertEqual(found.faults, ("two_elevation_versions",))
            self.assertEqual(found.versions.elevation, (ONE, TWO))

    def test_two_parts_of_one_file(self):
        part = replace(GROUND, heights=[row[:40] for row in GROUND.heights])
        elevation = {"r1": height(part), "r2": height()}
        found = self.ask(self.places, self.areas, elevation=elevation)["p1"]
        self.assertEqual(found.touches, (LOW_A, LOW_B))

    def test_an_other_file_for_an_other_place(self):
        places = [place("p1", "r1"), place("p2", "r2")]
        elevation = {"r1": height(), "r2": height(self.other_zone(), ONE)}
        found = self.ask(places, {"r1": drawn(), "r2": drawn(of="p2")}, elevation=elevation)
        self.assertEqual([x.versions.elevation for x in found.values()], [(FOUR,), (ONE,)])
        self.assertTrue(all(x.is_known for x in found.values()))

    def test_no_elevation_at_all(self):
        for bad in (None, {}, []):
            found = self.faults(self.places, self.areas, elevation=bad)
            self.assertEqual(found, ((), ("elevation_missing",) * 2))


class TheVersions(Case):
    def test_each_input_is_in_the_answer(self):
        """One change of an input, and the answer is not the one of now."""
        args = [place("p1", "r1")], {"r1": drawn()}
        new = "7" * 64
        now = self.ask(*args)["p1"].versions
        self.assertEqual(now, versions())
        others = [
            self.ask(*args, **{f"{name}_version": new})["p1"].versions
            for name in ("outlines", "limits")
        ]
        others.append(self.ask(*args, elevation={"r1": height(version=new)})["p1"].versions)
        others.append(self.ask(*args, near=Near(2e-6, 1e-6))["p1"].versions)
        self.assertEqual(
            others,
            [
                replace(now, outlines=new),
                replace(now, limits=new),
                replace(now, elevation=(new,)),
                replace(now, near=Near(2e-6, 1e-6)),
            ],
        )

    def test_each_number_of_the_code_is_in_the_answer(self):
        """With a stricter check of the elevation an answer is old, also when no file changed."""
        args = [place("p1", "r1")], {"r1": drawn()}
        for module, name, value, want in (
            (elevation_file, "LIMIT_M", 2.0, {"limit_m": 2.0}),
            (elevation_file, "LIMIT_M", 1.0, {"limit_m": 1.0}),
            (elevation_file, "SHIFT_CELLS", 4, {"shift_cells": 4}),
            (elevation_file, "LEAST_POINTS", 4, {"least_points": 4}),
            (place_join, "RULE", 4, {"rule": 4}),
        ):
            with mock.patch.object(module, name, value):
                found = self.ask(*args)["p1"].versions
            self.assertEqual(found, versions(**want))
            self.assertNotEqual(found, versions())

    def test_the_areas_of_one_place(self):
        """A change at one place, and a new place, change the version of no other place."""
        places = [place("p1", "r1"), place("p2", "r2")]
        good = {"r1": drawn(), "r2": drawn(of="p2")}

        def of(places=places, areas=good):
            return {k: x.versions.areas for k, x in self.ask(places, areas).items()}

        now = of()
        self.assertNotEqual(now["p1"], now["p2"])
        self.assertEqual(
            of([*places, place("p3", "r3")], good | {"r3": drawn(of="p3")}),
            now | of([place("p3", "r3")], {"r3": drawn(of="p3")}),
        )
        # An area of nobody is a fault of each place, so an answer from before it must not stay. A
        # second one changes nothing more.
        stray = of(areas=good | {"r9": drawn(of="p9")})
        self.assertNotEqual(stray["p1"], now["p1"])
        self.assertNotEqual(stray["p2"], now["p2"])
        self.assertEqual(of(areas=good | {"r8": drawn(of="p8"), "r9": drawn(of="p9")}), stray)
        for change in (
            {"r1": drawn(EAST)},
            {"r1": drawn(not_covered=(NotCovered("Made up.", False),))},
            {"r1": drawn(sources_read={PAGE: False})},
            {"r1": drawn(text_was_cut=True)},
            {"r1": Drawn("p1", fault="area_broken")},
            {"r1": drawn(of="p2")},  # the area of its route is now of an other place
            {"r9": drawn()},
        ):
            new = of(areas=good | change)
            self.assertNotEqual(new["p1"], now["p1"], change)
            if change.get("r1", drawn()).place_id != "p2":
                self.assertEqual(new["p2"], now["p2"], change)
        # Each of these stops the call for all places, and a route with no area does not. So an
        # answer "incomplete" must not stay.
        none = of(areas={"r2": drawn(of="p2")})
        other_place = of(areas={"r1": drawn(of="p2"), "r2": drawn(of="p2")})
        self.assertNotEqual(other_place["p1"], none["p1"])
        self.assertNotEqual(of(areas=Areas(fault="area_broken"))["p1"], of(areas={})["p1"])
        # The same ID of a route at an other place is a fault of both.
        new = of([*places, place("p3", "r1")])
        self.assertNotEqual(new["p1"], now["p1"])
        self.assertEqual(new["p2"], now["p2"])

    def test_an_answer_for_some_places_only(self):
        """It is the same as in the answer for all, with the neighbours in view."""
        places = [place("p1", "r1"), place("p2", "r2"), place("p3", "r1")]
        made = inputs(places, {"r1": drawn(), "r2": drawn(of="p2")})
        every = joined(made)
        self.assertEqual(every[0].routes[0].fault, "route_twice_in_the_list")
        for only, want in ((("p1",), every[:1]), (("p3", "p2"), every[1:]), ((), ())):
            self.assertEqual(joined(replace(made, only=only)), want)

    def test_an_answer_that_is_not_known_has_them_too(self):
        found = self.ask([place("p1", "r1", "r2")], {"r1": drawn()})["p1"]
        self.assertEqual(found.versions, versions())

    def test_an_input_with_no_version(self):
        args = [place("p1", "r1")], {"r1": drawn()}
        missing = (("version_missing",), (None,))
        for bad in (None, "", "latest", "1", 7, ONE[:-1], ONE + "\n", "A" * 64):
            for name in ("outlines", "limits"):
                self.assertEqual(self.faults(*args, **{f"{name}_version": bad}), missing, bad)
            elevation = {"r1": height(version=bad)}
            self.assertEqual(self.faults(*args, elevation=elevation), missing, bad)


class TheTexts(Case):
    def test_a_way_that_is_missing(self):
        """One mark is enough, and it names its route. The words of a text change nothing."""
        good = NotCovered("High. A way is missing.", False)
        for texts, fault in (
            ((), None),
            ((good, good), None),
            ((good, NotCovered("Made up.", True)), "way_of_the_route_missing"),
            ((NotCovered("Made up."),), "way_of_the_route_missing"),
            (None, "way_of_the_route_missing"),
        ):
            areas = {"r1": drawn(), "r2": drawn(EAST, not_covered=texts)}
            found = self.ask([place("p1", "r1", "r2")], areas)["p1"]
            self.assertEqual([r.fault for r in found.routes], [None, fault])
            self.assertEqual([r.not_covered for r in found.routes], [(), texts])

    def test_a_text_that_was_cut_is_only_carried(self):
        areas = {"r1": drawn(text_was_cut=True), "r2": drawn(EAST, text_was_cut=False)}
        found = self.ask([place("p1", "r1", "r2", "r3")], areas)["p1"]
        self.assertEqual([r.text_was_cut for r in found.routes], [True, False, None])
        found = self.ask([place("p1", "r1", "r2")], areas)["p1"]
        self.assertEqual(found.touches, (LOW_A, LOW_B))

    def test_they_never_go_to_an_other_place(self):
        texts = (NotCovered("Made up.", False),)
        areas = {"r1": drawn(of="p2", not_covered=texts, text_was_cut=True), "r2": drawn(of="p2")}
        found = self.ask([place("p1", "r1"), place("p2", "r2")], areas)
        self.assertIsNone(found["p1"].routes[0].not_covered)
        self.assertIsNone(found["p1"].routes[0].text_was_cut)

    def test_an_answer_in_a_log_has_no_id_and_no_text(self):
        areas = {"r1": drawn(of="p1", not_covered=(NotCovered("Made up.", False),))}
        made = inputs([place("p1", "r1")], areas)
        for shown in (repr(made), repr(joined(made))):
            for word in ("p1", "r1", "Made up", "-121."):
                self.assertNotIn(word, shown)


FILES = {
    "area_file.py": "561d37b55ed0ae971ea395ada1f7e8bf15d1549ff5555b61932a28d216615578",
    "elevation_list.py": "f0660d46613e60464d4f54bf417a196f2116ee48e72540540cc115277a54854a",
    "elevation_file.py": "8034f3c997067627805331f4de737159b5c94a4b2a10d7e4a3a9d5b9aee3191c",
    "place_join.py": "96d5d0e65611b6a4cb8f8fd554fa9d9e7f2fda9d47b5f9e3ff02aac180f74347",
    "units.py": "abc27f11d904be3adc2a73026d21190148eefc9215f3684cdc0f94b2bb41c789",
    "utm.py": "9065bdc00f0201a70b497851666b2d98dd5f06bd83b91d6ae3f89dc74fcb38d0",
    "zone_outlines.py": "aee5a542cce6274f37ceb7911e8bb3613a902f13bd39be01d363d694af32769b",
    "zone_join.py": "5dcddf53b8eebf669403f823dd0681f6a946baeb647f41d1886efd00038f5a6a",
}


class TheVersionOfTheRule(unittest.TestCase):
    """A change of one of these files can change an answer. When this test fails: decide if RULE
    must go up, and only then put the new hash here."""

    def test_a_change_of_the_rule_is_a_decision(self):
        folder = Path(place_join.__file__).parent
        found = {x: hashlib.sha256((folder / x).read_bytes()).hexdigest() for x in FILES}
        bands = ("below_treeline", "near_treeline", "above_treeline")
        self.assertEqual((place_join.RULE, found, BANDS), (3, FILES, bands))


class ItIsOff(unittest.TestCase):
    def test_no_caller_gives_a_near(self):
        self.assertEqual(list(inspect.signature(join_places).parameters), ["inputs"])

    def test_it_has_no_way_out(self):
        allowed = {
            "hashlib",
            "json",
            "re",
            "collections",
            "collections.abc",
            "dataclasses",
            "ski_planner",
        }
        allowed |= {f"ski_planner.{x}" for x in ("area_file", "elevation_file", "places")}
        allowed.add("ski_planner.zone_join")
        for node in ast.walk(ast.parse(Path(place_join.__file__).read_text())):
            if isinstance(node, ast.ImportFrom):
                self.assertIn(node.module, allowed)
            elif isinstance(node, ast.Import):
                self.assertLessEqual({a.name for a in node.names}, allowed)


if __name__ == "__main__":
    unittest.main()
