"""The join of all areas of a place. All places, areas, outlines and heights are made up."""

import ast
import inspect
import random
import unittest
from dataclasses import fields, replace
from itertools import permutations
from pathlib import Path
from unittest import mock

import test_zone_join as sample

from ski_planner import elevation_file, place_join, utm, zone_join
from ski_planner.area_file import Areas, Drawn
from ski_planner.backcountry import danger
from ski_planner.elevation_file import Loaded
from ski_planner.place_join import Elevation, Inputs, Touch, Versions, join_places
from ski_planner.places import Place, PlaceError, Route
from ski_planner.zone_join import ABOVE, BELOW, NEAR_TREELINE, Ground, Near, ZoneMap

ONE, TWO, THREE, FOUR = (digit * 64 for digit in "1234")
OUTLINES = ZoneMap([sample.A, sample.B])
WEST = sample.leg((100, 200), (200, 300))  # in zone a
EAST = sample.leg((700, 200), (800, 300))  # in zone b
GROUND = sample.ground(size=100)
LOW_A = Touch("a", BELOW, ("sample-center",))
LOW_B = Touch("b", BELOW, ("sample-center",))


def place(name, *ways):
    routes = tuple(Route(way, "Made up", None, "low", ()) for way in ways)
    return Place(name, "Made up", 46.9, -121.7, 5000, None, routes)


def drawn(area=WEST, of="p1", **more):
    return Drawn(of, area, **more)


def height(ground=GROUND, version=FOUR, fault=None):
    return Elevation(Loaded(ground, fault), version)


def inputs(places, areas, **more):
    """The same elevation for each route, if nothing else is given."""
    made = {
        "places": places,
        "places_version": ONE,
        "areas": areas if isinstance(areas, Areas) else Areas(areas),
        "areas_version": TWO,
        "outlines": OUTLINES,
        "outlines_version": THREE,
        "elevation": {r.id: height() for p in places for r in p.routes},
    }
    return Inputs(**made | more)


def joined(made, near=sample.CLOSE):
    """NEAR is no argument of the code, so a test sets it in the module."""
    with mock.patch.object(zone_join, "NEAR", near):
        return join_places(made)


def versions(**more):
    made = Versions(ONE, TWO, THREE, (FOUR,), sample.CLOSE, None, 5, 3, 1)
    return replace(made, **more)


class Case(unittest.TestCase):
    def ask(self, places, areas, near=sample.CLOSE, **more):
        """All answers by the ID of the place. One that is not known has no touch and a
        reason, and one that is known has no reason."""
        found = joined(inputs(places, areas, **more), near)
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
        outside = drawn(sample.leg((-950, 200), (-800, 300)))
        wide = sample.ground(lambda r, c: 1000.0, size=300)
        wide = replace(wide, west_m=wide.west_m - 1000, north_m=wide.north_m + 1000)
        for i, way in enumerate(ways):
            cases = (
                (good | {way: Drawn("p1", fault="area_broken")}, {}, "area_broken"),
                (good | {way: Drawn("p1", fault="area_missing")}, {}, "area_missing"),
                ({k: v for k, v in good.items() if k != way}, {}, "area_missing"),
                (good | {way: Drawn("p1")}, {}, "area_broken"),
                (good | {way: outside}, {way: height(wide)}, "outside_the_outlines"),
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
        """What the code does today: it knows no place."""
        found = join_places(inputs([place("p1", "r1")], {"r1": drawn()}))[0]
        self.assertEqual(found.routes[0].fault, "near_not_decided")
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
        good = {"r1": drawn(), "r2": drawn(of="p2")}
        found = self.ask(places, good | {"r9": drawn(of="p9")})
        self.assertEqual([x.faults for x in found.values()], [("area_not_in_the_list",)] * 2)

    def test_an_area_under_an_other_place(self):
        places = [place("p1", "r1"), place("p2", "r2"), place("p3", "r3")]
        good = {"r1": drawn(), "r2": drawn(of="p2"), "r3": drawn(of="p3")}
        found = self.ask(places, good | {"r1": drawn(of="p2")})
        self.assertEqual(found["p1"].routes[0].fault, "area_of_an_other_place")
        self.assertEqual(found["p2"].faults, ("area_not_in_the_list",))
        self.assertTrue(found["p3"].is_known)
        found = self.ask(places, good | {"r1": drawn(of="p9")})
        self.assertEqual(found["p1"].routes[0].fault, "area_of_an_other_place")
        self.assertTrue(found["p2"].is_known and found["p3"].is_known)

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
        new = "5" * 64
        now = self.ask(*args)["p1"].versions
        self.assertEqual(now, versions())
        others = [
            self.ask(*args, **{f"{name}_version": new})["p1"].versions
            for name in ("places", "areas", "outlines")
        ]
        others.append(self.ask(*args, elevation={"r1": height(version=new)})["p1"].versions)
        others.append(self.ask(*args, near=Near(2e-6, 1e-6))["p1"].versions)
        self.assertEqual(
            others,
            [
                replace(now, places=new),
                replace(now, areas=new),
                replace(now, outlines=new),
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
            (place_join, "RULE", 2, {"rule": 2}),
        ):
            with mock.patch.object(module, name, value):
                found = self.ask(*args)["p1"].versions
            self.assertEqual(found, versions(**want))
            self.assertNotEqual(found, versions())

    def test_an_answer_that_is_not_known_has_them_too(self):
        found = self.ask([place("p1", "r1", "r2")], {"r1": drawn()})["p1"]
        self.assertEqual(found.versions, versions())

    def test_an_input_with_no_version(self):
        args = [place("p1", "r1")], {"r1": drawn()}
        missing = (("version_missing",), (None,))
        for bad in (None, "", "latest", "1", 7, ONE[:-1], ONE + "\n", "A" * 64):
            for name in ("places", "areas", "outlines"):
                self.assertEqual(self.faults(*args, **{f"{name}_version": bad}), missing, bad)
            elevation = {"r1": height(version=bad)}
            self.assertEqual(self.faults(*args, elevation=elevation), missing, bad)


class TheTexts(Case):
    def test_they_are_beside_the_place_and_change_nothing(self):
        texts = ("A made-up text.", "", "High")
        for area, fault in ((WEST, None), (None, "area_broken")):
            plain, full = (
                self.ask([place("p1", "r1")], {"r1": drawn(area, fault=fault, not_covered=x)})["p1"]
                for x in (None, texts)
            )
            self.assertIsNone(plain.routes[0].not_covered)
            self.assertEqual(full.routes[0].not_covered, texts)
            self.assertEqual(full.touches, plain.touches)
            self.assertEqual(full.routes[0].fault, plain.routes[0].fault)

    def test_they_never_go_to_an_other_place(self):
        areas = {"r1": drawn(of="p2", not_covered=("Made up.",)), "r2": drawn(of="p2")}
        found = self.ask([place("p1", "r1"), place("p2", "r2")], areas)
        self.assertIsNone(found["p1"].routes[0].not_covered)

    def test_an_answer_in_a_log_has_no_id_and_no_text(self):
        areas = {"r1": drawn(of="p1", not_covered=("Made up.",))}
        made = inputs([place("p1", "r1")], areas)
        for shown in (repr(made), repr(joined(made))):
            for word in ("p1", "r1", "Made up", "-121."):
                self.assertNotIn(word, shown)


class ItIsOff(unittest.TestCase):
    def test_no_caller_gives_a_near(self):
        self.assertEqual(list(inspect.signature(join_places).parameters), ["inputs"])

    def test_it_has_no_way_out(self):
        allowed = {"re", "collections", "collections.abc", "dataclasses", "ski_planner"}
        allowed |= {f"ski_planner.{x}" for x in ("area_file", "elevation_file", "places")}
        allowed.add("ski_planner.zone_join")
        for node in ast.walk(ast.parse(Path(place_join.__file__).read_text())):
            if isinstance(node, ast.ImportFrom):
                self.assertIn(node.module, allowed)
            elif isinstance(node, ast.Import):
                self.assertLessEqual({a.name for a in node.names}, allowed)


if __name__ == "__main__":
    unittest.main()
