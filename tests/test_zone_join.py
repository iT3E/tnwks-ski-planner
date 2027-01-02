"""Which zones and bands an area touches. All outlines, areas and heights here are made up."""

import ast
import inspect
import math
import random
import signal
import unittest
from array import array
from collections import deque
from dataclasses import replace
from pathlib import Path
from unittest import mock

from ski_planner import utm, zone_join
from ski_planner.backcountry import shared
from ski_planner.places import BANDS
from ski_planner.zone_join import (
    ABOVE,
    BELOW,
    FEET,
    METRES,
    NEAR_TREELINE,
    Area,
    Ground,
    Leg,
    Limits,
    Near,
    Zone,
    ZoneMap,
)

CELL = 10.0
SIZE = 100  # the ground is 1,000 m wide
UTM = 10
WEST, NORTH = 600000.0, 5200000.0
TINY = 1e-6  # 0 is no value for near
CLOSE = Near(TINY, TINY)
LIMITS = Limits(1500.0, 1800.0, METRES)
to_grid = utm.to_grid(UTM)


def at(x, y):
    """The longitude and latitude of x metres east and y metres south of the corner."""
    lon, lat = -121.7, 46.9
    for _ in range(12):
        east, north = to_grid(lon, lat)
        lat += (NORTH - y - north) / 111200
        lon += (WEST + x - east) / (111300 * math.cos(math.radians(lat)))
    return [lon, lat]


def ring(*points):
    made = [at(*p) for p in points]
    return [*made, made[0]]


def box(x0, y0, x1, y1):
    return ring((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def zone(name, *parts, limits=LIMITS):
    return Zone(
        "sample-center", name, [p if isinstance(p[0][0], list) else [p] for p in parts], limits
    )


def ground(height=1000.0, size=SIZE, cell=CELL):
    """Flat, or the height of each cell from a function of its row and column."""
    make = height if callable(height) else lambda r, c: height
    return Ground(UTM, WEST, NORTH, cell, [[make(r, c) for c in range(size)] for r in range(size)])


def join(area, zones, ground, near):
    """NEAR is no argument of the code, so a test sets it in the module."""
    with mock.patch.object(zone_join, "NEAR", near):
        return zone_join.join(area, zones, ground)


def ring_of(area):
    """The ring of its slope with no last point."""
    return area.slopes[0][:-1]


def leg(*points, side=15.0):
    return Area([Leg([at(*p) for p in points], side)])


def slope(*points):
    """A slope, and a thin leg in it from the first corner to the middle: an area has a leg."""
    middle = [sum(p[i] for p in points) / len(points) for i in (0, 1)]
    return Area([Leg([at(*points[0]), at(*middle)], 0.001)], [ring(*points)])


# Two zones with one border at 500 m.
A, B = zone("a", box(-900, -900, 500, 1900)), zone("b", box(500, -900, 1900, 1900))


class Case(unittest.TestCase):
    def ask(self, area, zones=(A, B), on=None, near=CLOSE):
        found = join(area, ZoneMap(zones), on or ground(), near)
        if found.fault:
            self.assertEqual(found.touched, ())
            return found.fault
        for t in found.touched:
            self.assertEqual(t.center, "sample-center")
        return {(t.zone, t.band) for t in found.touched}

    def zones(self, *args, **options):
        found = self.ask(*args, **options)
        self.assertIsInstance(found, set, found)
        return "".join(sorted({name for name, _ in found}))


class TheZones(Case):
    def test_in_one_zone(self):
        self.assertEqual(self.ask(leg((100, 200), (300, 700))), {("a", BELOW)})
        self.assertEqual(self.ask(leg((700, 200), (800, 700))), {("b", BELOW)})
        self.assertEqual(self.ask(slope((700, 200), (800, 700), (900, 300))), {("b", BELOW)})

    def test_on_the_border(self):
        self.assertEqual(self.zones(leg((300, 300), (700, 400))), "ab")
        self.assertEqual(self.zones(slope((450, 300), (550, 300), (500, 600))), "ab")
        self.assertEqual(self.zones(leg((500, 300), (500, 400))), "ab")

    def test_a_leg_that_only_brushes_a_zone(self):
        # 20 m from the border, and the area reaches 15 or 21 m on each side.
        self.assertEqual(self.zones(leg((475, 200), (475, 700), side=14)), "a")
        self.assertEqual(self.zones(leg((475, 200), (475, 700), side=26)), "ab")
        # With the tip, and with one corner of a slope.
        self.assertEqual(self.zones(leg((200, 200), (495, 200), side=6)), "ab")
        self.assertEqual(self.zones(slope((200, 200), (501, 300), (200, 400))), "ab")
        # The corner of the other zone is in the middle of a long side.
        tip = ring((494, 455), (1900, -900), (1900, 1900))
        rest = [zone("a", box(-900, -900, 1900, 1900)), zone("b", tip)]
        self.assertEqual(self.zones(leg((470, 100), (470, 800), side=25), rest), "ab")

    def test_the_width_is_on_each_side(self):
        for x in (380, 620):
            self.assertEqual(self.zones(leg((x, 300), (x, 600), side=125)), "ab", x)
            self.assertEqual(len(self.zones(leg((x, 300), (x, 600), side=100))), 1, x)

    def test_two_legs_in_two_zones(self):
        one, two = leg((100, 200), (200, 200)).legs, leg((700, 200), (800, 200)).legs
        for legs in ([*one, *two], [*two, *one]):
            self.assertEqual(self.ask(Area(legs)), {("a", BELOW), ("b", BELOW)})

    def test_the_end_of_a_leg_beside_a_cell(self):
        """It ends 3 m before the flat side of a cell, and reaches 4 m."""
        for points, high in (
            (((150, 205), (197, 205)), (20, 20)),
            (((250, 205), (213, 205)), (20, 20)),
            (((205, 150), (205, 197)), (20, 20)),
            (((205, 250), (205, 213)), (20, 20)),
        ):
            on = ground(lambda r, c, high=high: 1900.0 if (r, c) == high else 1000.0)
            for side, found in ((4, {*shared.BANDS}), (2, {BELOW})):
                answer = self.ask(leg(*points, side=side), (A,), on)
                self.assertEqual(answer, {("a", band) for band in found}, (points, side))

    def test_a_line_on_the_border_of_two_cells_is_in_both(self):
        self.assertEqual({c for _, c in zone_join._around((5.0, 1.2, 5.0, 1.8), 0)}, {4, 5})
        self.assertEqual({r for r, _ in zone_join._around((1.2, 5.0, 1.8, 5.0), 0)}, {4, 5})

    def test_near(self):
        area = leg((455, 200), (455, 700), side=10)  # its last cell ends at 470 m
        for distance, found in ((TINY, "a"), (29, "a"), (31, "ab"), (200, "ab")):
            self.assertEqual(self.zones(area, near=Near(distance, TINY)), found, distance)

    def test_a_zone_inside_the_area(self):
        small = zone("c", box(503, 503, 506, 506))
        big = slope((200, 200), (800, 200), (800, 800), (200, 800))
        self.assertEqual(self.zones(big, (A, B, small)), "abc")

    def test_two_centers_for_the_same_ground(self):
        second = replace(A, center="second-center")
        found = join(leg((100, 200), (300, 700)), ZoneMap([A, second]), ground(), CLOSE)
        self.assertEqual([t.center for t in found.touched], ["sample-center", "second-center"])

    def test_a_long_line(self):
        """A line of 76 km along one latitude. The straight line on the grid is 120 m north of
        it in the middle, and the area is 55 m north of it."""
        west, east, border = -122.2, -121.2, 46.9

        def corners(low, high):
            return [[west, low], [east, low], [east, high], [west, high], [west, low]]

        zones = (zone("s", corners(46.4, border)), zone("n", corners(border, 47.4)))
        x, y = to_grid(-121.7, border)
        on = replace(ground(), west_m=x - 500, north_m=y + 500)
        # 55 m from the border, and 100 m, where the area is far enough away to leave it out.
        for up in (0.0005, 0.0009):
            line = [[-121.7015, border + up], [-121.6985, border + up]]
            self.assertEqual(self.zones(Area([Leg(line, 10.0)]), zones, on), "n", up)

    def far(self, lon, lat, border, side=3.0):
        """The zone of a small place at lon and lat: "l" is on the left side of the border, as
        seen from its first point, and "r" on the right side."""
        (x0, y0), (x1, y1) = border
        size = math.hypot(x1 - x0, y1 - y0)
        zones = []
        for name, way in (("l", side / size), ("r", -side / size)):
            dx, dy = -(y1 - y0) * way, (x1 - x0) * way
            corners = [[x0, y0], [x1, y1], [x1 + dx, y1 + dy], [x0 + dx, y0 + dy], [x0, y0]]
            zones.append(zone(name, corners))
        east, north = to_grid(lon, lat)
        on = replace(ground(), west_m=east - 500, north_m=north + 500)
        line = [[lon - 0.0001, lat], [lon + 0.0001, lat]]
        return self.zones(Area([Leg(line, 5.0)]), zones, on)

    def test_a_border_from_south_to_north(self):
        """It is 4 degrees long. On the grid it is bent away from the middle of the grid."""
        for lon in (-125.5, -120.5):
            border = ([lon, 44.9], [lon, 48.9])
            for off in (0.0015, 0.01):
                self.assertEqual(self.far(lon - off, 46.9, border), "l", (lon, off))
                self.assertEqual(self.far(lon + off, 46.9, border), "r", (lon, off))

    def test_a_long_piece_bends_less_than_the_margin(self):
        middle, half = utm.middle(UTM), zone_join._LONG_DEGREES / 2
        for lat in range(42, 50):
            for slant in (-half, 0, half):
                (x0, y0), (x1, y1), (x, y) = (
                    to_grid(middle + k * half, lat + k * slant) for k in (-1, 1, 0)
                )
                bend = math.hypot((x0 + x1) / 2 - x, (y0 + y1) / 2 - y)
                self.assertLess(bend, zone_join._MARGIN_DEGREES * 111000 / 2)

    def test_long_borders_in_one_piece(self):
        for length in (7.2, 9, 11, 13):
            border = ([-122 - length / 2, 45.0], [-122 + length / 2, 45.0])
            for off in (0.0015, 0.08, 0.102, 0.11, 0.14, 0.2):
                self.assertEqual(self.far(-122, 45 + off, border), "l", (length, off))
                self.assertEqual(self.far(-122, 45 - off, border), "r", (length, off))

    def test_long_borders_with_a_slant(self):
        rand = random.Random(11)
        for turn in range(160):
            lon, lat = rand.uniform(-125, -118), rand.uniform(42, 49)
            length, part = rand.uniform(7, 13), rand.uniform(0.05, 0.95)
            angle = math.radians(rand.uniform(-4, 4) if turn % 2 else rand.uniform(-90, 90))
            way = math.cos(angle), math.sin(angle)
            off = rand.choice((-1, 1)) * rand.choice((rand.uniform(0.002, 0.1), 0.11, 0.15))
            x, y = lon + off * way[1], lat - off * way[0]  # the closest point of the border
            ends = [[x + way[0] * length * t, y + way[1] * length * t] for t in (-part, 1 - part)]
            self.assertEqual(self.far(lon, lat, ends), "l" if off > 0 else "r", (turn, ends))

    def test_the_box_has_a_margin_on_each_side(self):
        """A border 0.05 degrees from the place is cut into small pieces."""
        grid, shapes = zone_join._Grid(ground()), zone_join._shapes(leg((490, 500), (510, 500)))
        x, y = at(500, 500)
        for side, (west, south, east, north) in {
            "west": (x - 0.5, y - 0.3, x - 0.05, y + 0.3),
            "east": (x + 0.05, y - 0.3, x + 0.5, y + 0.3),
            "south": (x - 0.3, y - 0.5, x + 0.3, y - 0.05),
            "north": (x - 0.3, y + 0.05, x + 0.3, y + 0.5),
        }.items():
            corners = [[west, south], [east, south], [east, north], [west, north], [west, south]]
            parts = grid.parts(ZoneMap([zone("z", corners)]), shapes, TINY)
            self.assertEqual(len(parts), 1, side)
            self.assertGreater(len(parts[0].lines), 100, side)

    def test_the_cells_near_the_area(self):
        """The same as with a look at each cell, on random areas."""
        rand = random.Random(3)
        for reach in (1e-7, 0.5, 1.0, 1.1, 2.0, 2.5, math.sqrt(2) + 1, 4.3):
            for _ in range(12):
                cells = {}
                for _ in range(rand.randint(4, 30)):
                    cells.setdefault(rand.randint(0, 6), set()).add(rand.randint(0, 9))
                all_ = [(r, c) for r, row in cells.items() for c in row]
                want = {
                    (y, x)
                    for y in range(-7, 15)
                    for x in range(-7, 18)
                    if any(
                        math.hypot(max(abs(y - r) - 1, 0), max(abs(x - c) - 1, 0)) < reach
                        for r, c in all_
                    )
                }
                found = zone_join._grown(cells, reach)
                self.assertEqual({(r, c) for r, row in found.items() for c in row}, want)

    def test_a_metre_of_ground_far_from_the_middle_of_the_grid(self):
        for east, least in ((500000, 1000), (900000, 1001.5)):
            grid = zone_join._Grid(replace(ground(), west_m=east))
            self.assertGreaterEqual(grid.reach(1000) * CELL, least)
        # A grid of 400 km, and only its east side is far from the middle.
        wide = zone_join._Grid(Ground(UTM, 500000, NORTH, 100.0, [[1000.0] * 4000]))
        self.assertGreaterEqual(wide.reach(1000) * 100, 1001.5)

    def test_two_parts(self):
        parts = zone("p", box(-900, -900, 300, 1900), box(600, -900, 1900, 1900))
        between = zone("q", box(300, -900, 600, 1900))
        self.assertEqual(self.zones(leg((100, 200), (200, 300)), (parts, between)), "p")
        self.assertEqual(self.zones(leg((800, 200), (850, 300)), (parts, between)), "p")
        self.assertEqual(self.zones(leg((400, 200), (500, 300)), (parts, between)), "q")
        self.assertEqual(self.ask(leg((400, 200), (500, 300)), (parts,)), "outside_the_outlines")


class TheGroundOutside(Case):
    OUTSIDE = "outside_the_outlines"
    PARTLY = "partly_outside_the_outlines"

    def test_outside_each_outline(self):
        here = leg((100, 200), (300, 700))
        for zones in ((), (B,), (zone("far", box(90000, 90000, 91000, 91000)),)):
            self.assertEqual(self.ask(here, zones), self.OUTSIDE)

    def test_a_part_of_the_area_is_outside(self):
        self.assertEqual(self.ask(leg((300, 300), (700, 400)), (A,)), self.PARTLY)
        self.assertEqual(self.ask(slope((450, 300), (501, 300), (450, 600)), (A,)), self.PARTLY)

    def test_a_hole(self):
        holed = zone("a", [box(-900, -900, 1900, 1900), box(400, 400, 600, 600)])
        self.assertEqual(self.zones(leg((100, 200), (300, 300)), (holed,)), "a")
        self.assertEqual(self.ask(leg((450, 450), (550, 550)), (holed,)), self.OUTSIDE)
        self.assertEqual(self.ask(leg((300, 500), (480, 500)), (holed,)), self.PARTLY)
        filled = (holed, zone("b", box(400, 400, 600, 600)))
        self.assertEqual(self.zones(leg((450, 450), (550, 550)), filled), "b")
        self.assertEqual(self.zones(leg((300, 500), (480, 500)), filled), "ab")

    def test_a_hole_that_is_smaller_than_a_cell(self):
        big = slope((200, 200), (800, 200), (800, 800), (200, 800))
        for size in (4.0, 0.5, 0.1):
            hole = box(503, 503, 503 + size, 503 + size)
            holed = zone("a", [box(-900, -900, 1900, 1900), hole])
            self.assertEqual(self.ask(big, (holed,)), self.PARTLY, size)
            self.assertEqual(self.zones(big, (holed, zone("b", hole))), "ab", size)

    def test_a_gap_between_two_zones(self):
        across = leg((300, 300), (700, 400))
        for gap in (30.0, 3.0, 0.1):
            right = zone("b", box(500 + gap, -900, 1900, 1900))
            self.assertEqual(self.ask(across, (A, right)), self.PARTLY, gap)
        # A border with more points on one of its two sides is no gap.
        more = ring((500, -900), (1900, -900), (1900, 1900), (500, 1900), (500, 450), (500, 333))
        self.assertEqual(self.zones(across, (A, zone("b", more))), "ab")
        # Two zones over each other are no gap.
        self.assertEqual(self.zones(across, (A, zone("b", box(480, -900, 1900, 1900)))), "ab")

    def test_near_the_end_of_all_outlines(self):
        area = leg((455, 200), (455, 700), side=10)
        self.assertEqual(self.zones(area, (A,), near=Near(29, TINY)), "a")
        self.assertEqual(self.ask(area, (A,), near=Near(31, TINY)), self.PARTLY)

    def test_outside_but_near_to_a_zone(self):
        """It is near, so the zone counts, and it is not outside of everything."""
        area = leg((545, 205), (545, 705), side=10)
        self.assertEqual(self.ask(area, (A,), near=Near(25, TINY)), self.OUTSIDE)
        self.assertEqual(self.ask(area, (A,), near=Near(35, TINY)), self.PARTLY)


class TheOutlines(Case):
    def test_an_outline_around_a_part_of_the_world(self):
        """Without the limit: an error at 0, no end at 0.000001 and 1, and at 2 the zone is lost."""

        def stop(*_):
            raise AssertionError("no end")

        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, stop))
        self.addCleanup(signal.alarm, 0)
        area = leg((450, 300), (550, 300))
        for south in (0.0, 0.000001, 1.0, 2.0, 3.0):
            ring = [[-130.0, south], [-20.0, south], [-20.0, 60.0], [-130.0, 60.0]]
            with self.subTest(south=south):
                signal.alarm(5)
                found = self.ask(area, [A, B, zone("c", [*ring, ring[0]])])
                self.assertEqual(found, "outline_broken")

    def test_how_far_an_outline_can_go(self):
        area, middle = leg((450, 300), (550, 300)), utm.middle(UTM)
        for far, want in (
            (44.9, {"a", "b", "c"}),
            (45.1, None),
            (-44.9, {"a", "b", "c"}),
            (-45.1, None),
        ):
            near = -math.copysign(7, far)
            ring = [[middle + near, 20.0], [middle + far, 20.0], [middle + far, 60.0]]
            ring += [[middle + near, 60.0], ring[0]]
            found = self.ask(area, [A, B, zone("c", ring)])
            if want:
                self.assertEqual({name for name, _ in found}, want)
            else:
                self.assertEqual(found, "outline_broken")

    def broken(self, *zones):
        here = leg((100, 200), (300, 700))
        self.assertEqual(self.zones(here), "a")
        self.assertEqual(self.ask(here, (A, B, *zones)), "outline_broken")

    def test_crossing_lines(self):
        self.broken(zone("c", ring((600, 0), (900, 300), (900, 0), (600, 300))))
        self.broken(zone("c", ring((0, 0), (90, 0), (90, 90), (40, -10), (0, 90))))

    def test_lines_that_touch(self):
        def exact(*points):
            made = [[-121.5 + x / 256, 46.75 + y / 256] for x, y in points]
            return zone("c", [*made, made[0]])

        self.broken(exact((0, 0), (8, 0), (8, 8), (4, 0), (0, 8)))
        self.broken(exact((0, 0), (8, 0), (4, 0), (4, 8)))  # back on itself
        self.broken(exact((0, 0), (8, 0), (16, 0)))  # no ground in it
        self.broken(exact((0, 0), (8, 0), (4, 4), (8, 8), (0, 8), (4, 4)))  # one point two times
        good = (A, B, exact((0, 0), (8, 0), (8, 8), (4, 1), (0, 8)))
        self.assertEqual(self.zones(leg((100, 200), (300, 700)), good), "a")

    def test_holes_in_a_wrong_place(self):
        outer = box(0, 0, 400, 400)
        self.broken(zone("c", [outer, box(500, 0, 600, 90)]))
        self.broken(zone("c", [outer, box(300, 100, 500, 200)]))
        self.broken(zone("c", [outer, box(100, 100, 300, 300), box(150, 150, 200, 200)]))
        self.broken(zone("c", [outer, box(150, 150, 200, 200), box(100, 100, 300, 300)]))

    def test_a_ring_that_was_cut_off(self):
        self.broken(zone("c", box(0, 0, 400, 400)[:-1]))

    def test_values_that_are_no_outline(self):
        good = box(0, 0, 400, 400)
        for bad in (None, "x", True, math.nan, math.inf, 200):
            wrong = [[bad, good[1][1]] if i == 1 else p for i, p in enumerate(good)]
            self.broken(zone("c", [wrong]))
        self.broken(zone("c", [[[lat, lon] for lon, lat in good]]))  # the wrong order
        self.broken(Zone("sample-center", "c", []), Zone("sample-center", "d", [[]]))
        self.broken(Zone("sample-center", "c", None))
        self.broken(replace(A, zone=" "))
        self.broken(replace(A, center=None))


class TheBands(Case):
    HERE = staticmethod(lambda: leg((200, 205), (400, 205), side=4))

    def bands(self, height, near=CLOSE, limits=LIMITS):
        zones = (replace(A, limits=limits),)
        found = self.ask(self.HERE(), zones, ground(height), near)
        return {band for _, band in found} if isinstance(found, set) else found

    def test_each_band(self):
        self.assertEqual(self.bands(1499.0), {BELOW})
        self.assertEqual(self.bands(1501.0), {NEAR_TREELINE})
        self.assertEqual(self.bands(1799.0), {NEAR_TREELINE})
        self.assertEqual(self.bands(1801.0), {ABOVE})

    def test_on_a_limit(self):
        self.assertEqual(self.bands(1500.0), {BELOW, NEAR_TREELINE})
        self.assertEqual(self.bands(1800.0), {NEAR_TREELINE, ABOVE})
        self.assertEqual(self.bands(1500.0, limits=Limits(1500, 1500, METRES)), {*shared.BANDS})

    def test_near_a_limit(self):
        for height, found in (
            (1469.0, {BELOW}),
            (1471.0, {BELOW, NEAR_TREELINE}),
            (1529.0, {BELOW, NEAR_TREELINE}),
            (1531.0, {NEAR_TREELINE}),
            (1771.0, {NEAR_TREELINE, ABOVE}),
            (1829.0, {NEAR_TREELINE, ABOVE}),
            (1831.0, {ABOVE}),
        ):
            self.assertEqual(self.bands(height, Near(TINY, 30)), found, height)

    def test_an_area_across_the_limits(self):
        self.assertEqual(self.bands(lambda r, c: 1400.0 + 6 * (c - 19)), {BELOW, NEAR_TREELINE})
        self.assertEqual(self.bands(lambda r, c: 1300.0 + 25 * (c - 19)), {*shared.BANDS})

    def test_the_ground_between_two_cells_counts(self):
        # The area is the rows 20 and 21. Each cell is below, and the ground between is not.
        rows = [[1490.0] * SIZE for _ in range(19)] + [[1520.0] * SIZE] + [[1490.0] * SIZE] * 80
        self.assertEqual(self.bands(lambda r, c: rows[r][c]), {BELOW, NEAR_TREELINE})
        rows[19] = [1505.0] * SIZE  # half of the way up is still below
        self.assertEqual(self.bands(lambda r, c: rows[r][c]), {BELOW})

    def test_each_zone_has_its_own_bands(self):
        """The high ground is in one zone only, so the other one does not get its band."""
        on = ground(lambda r, c: 1900.0 if c >= 60 else 1000.0)
        across = leg((300, 300), (700, 300))
        found = self.ask(across, (A, B), on)
        high = {("b", BELOW), ("b", NEAR_TREELINE), ("b", ABOVE)}
        self.assertEqual(found, {("a", BELOW)} | high)
        low = replace(A, limits=Limits(500, 800, METRES))
        self.assertIn(("a", ABOVE), self.ask(across, (low, B), on))

    def test_limits_that_are_missing_or_wrong(self):
        for limits in (
            Limits(1800, 1500, METRES),
            Limits(None, 1500, METRES),
            Limits(1500, math.nan, METRES),
            Limits("1500", 1800, METRES),
            Limits(1500, 9999, METRES),
            Limits(5000, 14500, FEET),
        ):
            self.assertEqual(self.bands(1000.0, limits=limits), "band_limits_missing")
            # Also while no height decides a band: a source that nobody can read is a fault.
            found = self.ask(self.HERE(), [replace(A, limits=limits)], near=Near(TINY))
            self.assertEqual(found, "band_limits_missing")
        # Only the zones that the area touches need them.
        self.assertEqual(self.zones(self.HERE(), (A, replace(B, limits=None))), "a")

    def test_with_no_heights_all_bands_count(self):
        """No published heights, or no number for near them: no height of the ground takes a band
        away, and no zone is left out."""
        every = {(name, band) for name in "ab" for band in BANDS}
        both = leg((300, 300), (700, 400))
        for zones, near in (
            ([replace(z, limits=None) for z in (A, B)], CLOSE),
            ([replace(z, limits=None) for z in (A, B)], Near(TINY)),
            ([A, B], Near(TINY)),
        ):
            for height in (-50.0, 1000.0, 1600.0, 4000.0):
                found = self.ask(both, zones, ground(height), near)
                self.assertEqual(found, every, (near, height))
        # One with heights, and one without.
        found = self.ask(both, [A, replace(B, limits=None)])
        self.assertEqual(found, {("a", BELOW), *(("b", band) for band in BANDS)})

    def test_limits_in_feet(self):
        """3,000 and 4,000 ft are 914 and 1,219 m. As metres they are good limits too, and
        then each ground here is below treeline."""
        limits = Limits(3000, 4000, FEET)
        for height, found in (
            (914.3, {BELOW}),
            (914.4, {BELOW, NEAR_TREELINE}),
            (914.5, {NEAR_TREELINE}),
            (1100.0, {NEAR_TREELINE}),
            (1219.1, {NEAR_TREELINE}),
            (1219.2, {NEAR_TREELINE, ABOVE}),
            (1219.3, {ABOVE}),
        ):
            self.assertEqual(self.bands(height, limits=limits), found, height)
            self.assertEqual(self.bands(height, limits=replace(limits, unit=METRES)), {BELOW})

    def test_limits_with_no_unit(self):
        for unit in (None, "", "feet", "FT", "km", 1, ["ft"], True):
            limits = Limits(3000, 4000, unit)
            self.assertEqual(self.bands(1100.0, limits=limits), "band_limits_missing", unit)
        with self.assertRaises(TypeError):
            Limits(3000, 4000)

    def test_ground_outside_the_published_heights(self):
        limits = Limits(5000, 6000, FEET)
        for height, band in ((-90.0, BELOW), (0.0, BELOW), (2700.0, ABOVE), (4390.0, ABOVE)):
            self.assertEqual(self.bands(height, limits=limits), {band}, height)

    def test_one_high_cell_beside_the_area(self):
        """The ground between counts: half of the height of a cell beside, and a quarter of
        the height of one at a corner."""
        here = leg((204, 205), (206, 205), side=1)  # in one cell only
        for r in (19, 20, 21):
            for c in (19, 20, 21):
                share = 1 / (1 + abs(r - 20)) / (1 + abs(c - 20))
                for top, found in ((1490, {BELOW}), (1510, {BELOW, NEAR_TREELINE})):
                    high = 1000 + (top - 1000) / share
                    on = ground(lambda y, x, r=r, c=c, h=high: h if (y, x) == (r, c) else 1000.0)
                    answer = self.ask(here, (A,), on)
                    self.assertEqual(answer, {("a", band) for band in found}, (r, c, top))

    def test_the_names_are_those_of_the_rules(self):
        self.assertEqual((BELOW, NEAR_TREELINE, ABOVE), shared.BANDS)


class TheElevation(Case):
    MISSING = "elevation_missing"

    def test_a_missing_height(self):
        here = leg((200, 205), (400, 205), side=4)
        for bad in (None, math.nan, math.inf, -9999.0, 9999.0, "1000", True):
            for r, c, found in ((20, 30, self.MISSING), (21, 30, self.MISSING), (30, 30, None)):
                on = ground(lambda y, x, bad=bad, r=r, c=c: bad if (y, x) == (r, c) else 1000.0)
                answer = self.ask(here, on=on)
                self.assertEqual(answer, found or {("a", BELOW)}, (bad, r, c))

    def test_an_area_past_the_grid(self):
        for area in (
            leg((200, 15), (400, 15), side=4),
            leg((15, 200), (15, 400), side=4),
            leg((200, 985), (400, 985), side=4),
            leg((985, 200), (985, 400), side=4),
        ):
            self.assertNotEqual(self.ask(area), self.MISSING)
        for area in (
            leg((200, 5), (400, 5), side=4),
            leg((5, 200), (5, 400), side=4),
            leg((200, 995), (400, 995), side=4),
            leg((995, 200), (995, 400), side=4),
            leg((-300, 200), (-200, 200)),
            leg((1300, 200), (1200, 200)),
        ):
            self.assertEqual(self.ask(area), self.MISSING)

    def test_an_area_far_past_the_grid(self):
        """A wrong digit is enough. It ends before the first cell, as the cells have no end."""
        near_by = leg((200, 205), (400, 205))
        lon, lat = at(300, 300)
        areas = [leg((200, 205), (400, 205), side=side) for side in (2000, 1e7, 1e300, 1e308)]
        for east, north in ((5, 0), (-5, 0), (0, 5), (0, -5)):
            far = [lon + east, lat + north]
            areas.append(replace(near_by, slopes=[[at(200, 200), at(400, 210), far]]))
            areas.append(Area([*near_by.legs, Leg([at(200, 200), far], 10.0)]))
        # Past one side only, and by 600 m.
        areas += [leg((900, 500), (1600, 500)), leg((100, 500), (-600, 500))]
        areas += [leg((500, 900), (500, 1600)), leg((500, 100), (500, -600))]
        for area in areas:
            no_cells = mock.patch.object(zone_join, "_around", side_effect=AssertionError)
            with self.subTest(area=area), no_cells:
                self.assertEqual(self.ask(area), self.MISSING)

    def test_numbers_that_no_utm_grid_has(self):
        here, good = leg((200, 205), (400, 205)), ground()
        for name, values in (
            ("west_m", (-1e300, -1e12, -300000, 1300000, 1e12, 1e300)),
            ("north_m", (-1e300, -1, 0, 9400000, 1e300)),
            ("cell_m", (-10, 0, 1e-320, 1e-5, 0.9, 101, 1e12, 1e300)),
        ):
            for value in values:
                no_cells = mock.patch.object(zone_join, "_around", side_effect=AssertionError)
                with self.subTest(name=name, value=value), no_cells:
                    on = replace(good, **{name: value})
                    self.assertEqual(self.ask(here, on=on), "ground_broken")
        for change in (
            *({"west_m": x} for x in (-280000, 0, 500000, 1280000)),
            *({"north_m": x} for x in (1000, 4600000, 9300000)),
            *({"cell_m": x} for x in (1, 1.0, 10, 30.0, 90, 100)),
        ):
            zone_join._Grid(replace(good, **change))

    def test_near_that_is_wider_than_the_grid(self):
        area = leg((200, 205), (400, 205))
        self.assertEqual(self.zones(area, near=Near(990, TINY)), "ab")
        for distance in (1001, 1e5, 1e300, 1.7e308):
            no_cells = mock.patch.object(zone_join, "_grown", side_effect=AssertionError)
            with self.subTest(distance=distance), no_cells:
                found = self.ask(area, near=Near(distance, TINY))
                self.assertEqual(found, "near_wider_than_the_grid")

    def test_a_grid_that_is_not_square(self):
        whole = [zone("a", box(-9000, -9000, 9000, 9000))]
        for rows, columns, line in (
            (60, 140, ((1200, 300), (1250, 350))),
            (140, 60, ((300, 1200), (350, 1250))),
        ):
            on = replace(ground(), heights=[[1000.0] * columns for _ in range(rows)])
            for distance in (TINY, 1000.0):  # wider than the short side, not than the long one
                near = Near(distance, TINY)
                self.assertEqual(self.ask(leg(*line), whole, on, near), {("a", BELOW)})
            other = [(y, x) for x, y in line]  # past the short side
            self.assertEqual(self.ask(leg(*other), whole, on), "elevation_missing")
            near = Near(1500.0, TINY)
            self.assertEqual(self.ask(leg(*line), whole, on, near), "near_wider_than_the_grid")

    def test_other_kinds_of_lists(self):
        here, good = leg((450, 300), (550, 300)), ground()
        for kind in (tuple, deque, lambda row: array("d", row)):
            on = replace(good, heights=[kind(row) for row in good.heights])
            self.assertEqual(self.zones(here, on=on), "ab")
        for kind in (tuple, deque):
            on = replace(good, heights=kind(good.heights))
            line = kind([kind(p) for p in here.legs[0].line])
            zones = [
                replace(z, parts=kind([kind([kind(r) for r in p]) for p in z.parts]))
                for z in (A, B)
            ]
            self.assertEqual(self.zones(Area(kind([Leg(line, 15.0)]), kind([])), zones, on), "ab")

    def test_a_grid_that_is_none(self):
        good, here = ground(), leg((200, 205), (400, 205))
        for change in (
            {"heights": []},
            {"heights": [[]]},
            {"heights": None},
            {"heights": [*good.heights[:-1], [1.0]]},
            {"cell_m": 0},
            {"cell_m": None},
            {"west_m": math.nan},
            {"utm_zone": 0},
            {"utm_zone": "10"},
            {"utm_zone": 14},  # so far away that the grid is no good
        ):
            self.assertEqual(self.ask(here, on=replace(good, **change)), "ground_broken", change)


class AWrongKind(Case):
    """It is "not known" with no part of an answer, and it stops nothing."""

    KINDS = (None, 7, 1.5, True, "text", b"bytes", {}, {"a": 1}, {1}, object(), [None], [[7]], int)

    def setUp(self):
        self.here = leg((200, 205), (400, 205))

    def good(self, **change):
        given = {"area": self.here, "zones": ZoneMap([A, B]), "ground": ground(), "near": CLOSE}
        found = join(**given | change)
        self.assertEqual(found.touched == (), found.fault is not None)
        return found.fault

    def test_each_input_of_join(self):
        self.assertIsNone(self.good())
        for name, fault in (
            ("area", "area_broken"),
            ("zones", "outline_broken"),
            ("ground", "ground_broken"),
            ("near", "near_not_decided"),
        ):
            for bad in (*self.KINDS, [A, B], LIMITS):
                self.assertEqual(self.good(**{name: bad}), fault, (name, bad))

    def test_a_zone(self):
        for bad in self.KINDS:
            for zones in (bad, [bad], [A, B, bad], [A, B, replace(A, parts=bad)]):
                with self.subTest(zones=zones):
                    # An empty one has no zone at all.
                    fault = "outside_the_outlines" if zones == {} else "outline_broken"
                    self.assertEqual(self.good(zones=ZoneMap(zones)), fault)
            for parts in ([bad], [[bad]], [[[*box(0, 0, 90, 90), bad]]]):
                zones = ZoneMap([A, B, replace(A, parts=parts)])
                self.assertEqual(self.good(zones=zones), "outline_broken", parts)

    def test_limits(self):
        for bad in (*self.KINDS, (1500, 1800), {"low": 1500, "high": 1800, "unit": "m"}):
            if bad is None:  # no published heights
                continue
            zones = ZoneMap([replace(A, limits=bad)])
            self.assertEqual(self.good(zones=zones), "band_limits_missing", bad)
            # 7 and 1.5 are numbers, and here they are good for the low limit only.
            for name in ("high", "unit") if bad in (7, 1.5) else ("low", "high", "unit"):
                zones = ZoneMap([replace(A, limits=replace(LIMITS, **{name: bad}))])
                self.assertEqual(self.good(zones=zones), "band_limits_missing", (name, bad))

    def test_the_parts_of_an_area(self):
        for bad in self.KINDS:
            for area in (
                Area(bad),
                Area([bad]),
                Area(self.here.legs, bad),
                Area(self.here.legs, [bad]),
                Area([Leg(bad, 10.0)]),
                Area([Leg([at(200, 205), bad], 10.0)]),
            ):
                self.assertEqual(self.good(area=area), "area_broken", area.slopes)
            if bad not in (7, 1.5):
                area = Area([Leg(self.here.legs[0].line, bad)])
                self.assertEqual(self.good(area=area), "area_broken", bad)

    def test_the_parts_of_the_ground(self):
        for bad in self.KINDS:
            on = replace(ground(), heights=[bad])
            # A list is a good row, and then its height is what is missing.
            fault = "elevation_missing" if isinstance(bad, list) else "ground_broken"
            self.assertEqual(self.good(ground=on), fault, bad)
            on = replace(ground(), heights=bad)
            fault = "elevation_missing" if bad == [[7]] else "ground_broken"  # one good cell
            self.assertEqual(self.good(ground=on), fault, bad)
            on = replace(ground(), utm_zone=10.0 if bad == 7 else bad)
            self.assertEqual(self.good(ground=on), "ground_broken", bad)
            rows = [[bad if c == 30 else 1000.0 for c in range(SIZE)] for _ in range(SIZE)]
            if bad not in (7, 1.5):
                found = self.good(ground=replace(ground(), heights=rows))
                self.assertEqual(found, "elevation_missing", bad)
                for name in ("west_m", "north_m", "cell_m"):
                    found = self.good(ground=replace(ground(), **{name: bad}))
                    self.assertEqual(found, "ground_broken", (name, bad))

    def test_a_number_that_is_too_large_for_a_float(self):
        huge = 10**400
        self.assertEqual(self.good(near=Near(huge, 1)), "near_not_decided")
        self.assertEqual(self.good(ground=ground(huge)), "elevation_missing")
        self.assertEqual(
            self.good(zones=ZoneMap([replace(A, limits=Limits(1500, huge, FEET))])),
            "band_limits_missing",
        )

    def test_a_fault_of_our_own_code_is_not_hidden(self):
        zones, area = ZoneMap([A, B]), slope((700, 200), (800, 700), (900, 300))
        for error in (AttributeError, TypeError, ValueError, LookupError):
            for name, call in (
                ("_has_contact", lambda: ZoneMap([A])),
                ("_has_contact", lambda: self.good(area=area, zones=zones)),
                ("_bands", self.good),
                ("_Grid", self.good),
            ):
                fault = mock.patch.object(zone_join, name, side_effect=error)
                with self.subTest(name=name, error=error), fault, self.assertRaises(error):
                    call()


class TheArea(Case):
    def test_no_area(self):
        line = [at(200, 200), at(300, 300)]
        for area in (
            Area([]),
            Area([Leg([], 10)]),
            Area([Leg(line[:1], 10)]),
            Area([Leg([line[0], line[0]], 10)]),
            Area([Leg(line, 0)]),
            Area([Leg(line, None)]),
            Area([Leg(line, math.nan)]),
            Area([Leg([line[0], [None, 47]], 10)]),
            Area([Leg(line, 10)], [[]]),
            Area([Leg(line, 10)], [[*line]]),
            slope((200, 200), (300, 300), (300, 200), (200, 300)),
            Area(None),
        ):
            self.assertEqual(self.ask(area), "area_broken")

    def test_a_slope_with_no_last_point(self):
        closed = slope((450, 300), (550, 300), (500, 600))
        self.assertEqual(self.ask(closed), self.ask(replace(closed, slopes=[ring_of(closed)])))

    def test_a_slope_with_no_leg(self):
        """Somebody lost the legs, and the answer for the slope would look complete."""
        good = slope((450, 300), (550, 300), (500, 600))
        self.assertEqual(self.zones(good), "ab")
        for none in ([], (), deque()):
            self.assertEqual(self.ask(replace(good, legs=none)), "area_broken")

    def test_a_bad_leg_beside_a_good_one(self):
        (good,) = leg((100, 200), (300, 300)).legs
        self.assertEqual(self.zones(Area([good, good])), "a")
        for bad in (
            None,
            replace(good, line=[]),
            replace(good, line=good.line[:1]),
            replace(good, line=[good.line[0], None]),
            replace(good, each_side_m=0),
            replace(good, each_side_m=None),
        ):
            for legs in ([good, bad], [bad, good], [good, bad, good]):
                self.assertEqual(self.ask(Area(legs)), "area_broken")

    def test_all_legs_and_slopes_count(self):
        both = Area(
            [*leg((100, 200), (200, 200)).legs, *leg((200, 200), (300, 300)).legs],
            slope((700, 700), (800, 700), (800, 800)).slopes,
        )
        self.assertEqual(self.zones(both), "ab")
        self.assertEqual(self.zones(replace(both, slopes=())), "a")
        self.assertEqual(self.zones(replace(both, legs=both.legs[:1])), "ab")

    def test_no_place_in_the_text_of_an_object(self):
        made = [leg((100, 200), (200, 200)), slope((1, 2), (30, 40), (9, 90)), A, ground()]
        self.assertNotRegex(repr(made), r"12[0-9]\.|4[0-9]\.[0-9]{3}")


class TheSecondWay(Case):
    """The same answer as many points in each cell, on random shapes."""

    def points(self, n=9):
        steps = [i / (n - 1) for i in range(n)]
        return [(x, y) for x in steps for y in steps]

    def star(self, rand, x, y, least, most, n=9):
        turns = sorted(rand.uniform(0, 2 * math.pi) for _ in range(n))
        if max(b - a for a, b in zip(turns, [*turns[1:], turns[0] + 7], strict=True)) > 2.5:
            return self.star(rand, x, y, least, most, n)
        sizes = [rand.uniform(least, most) for _ in turns]
        return [
            (x + s * math.cos(t), y + s * math.sin(t)) for s, t in zip(sizes, turns, strict=True)
        ]

    @staticmethod
    def has(points, x, y):
        found = False
        for (x0, y0), (x1, y1) in zip(points, [*points[1:], points[0]], strict=True):
            if (y0 > y) != (y1 > y) and x0 + (y - y0) * (x1 - x0) / (y1 - y0) < x:
                found = not found
        return found

    @staticmethod
    def off(a, b, x, y):
        (x0, y0), (x1, y1) = a, b
        size = (x1 - x0) ** 2 + (y1 - y0) ** 2
        t = min(1, max(0, ((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / size))
        return math.hypot(x0 + t * (x1 - x0) - x, y0 + t * (y1 - y0) - y)

    def test_random_shapes(self):
        rand = random.Random(7)
        seen = {"known": 0, "outside": 0, "two": 0, "partly": 0}
        both = {"outside_the_outlines", "partly_outside_the_outlines"}
        fully = 0
        size, tiny = 24, 0.4
        on = ground(size=size)
        for turn in range(160):
            a, b = [(rand.uniform(60, 180), rand.uniform(60, 180)) for _ in range(2)]
            side = rand.uniform(4, 30)
            stars = [
                self.star(rand, rand.uniform(0, 240), rand.uniform(0, 240), 40, 260)
                for _ in range(3)
            ]
            zones = [zone(str(i), ring(*s)) for i, s in enumerate(stars)]
            answer = self.ask(leg(a, b, side=side), zones, on)
            # Surely in the area, and maybe in it.
            sure, maybe = set(), set()
            for r in range(size):
                for c in range(size):
                    off = min(self.off(a, b, (c + x) * 10, (r + y) * 10) for x, y in self.points())
                    if off < side - 0.01:
                        sure.add((r, c))
                    if off < side + 1.5:
                        maybe.add((r, c))
            inside = {
                (r, c): [
                    {i for i, s in enumerate(stars) if self.has(s, (c + x) * 10, (r + y) * 10)}
                    for x, y in self.points()
                ]
                for r, c in maybe
            }
            least = {str(i) for cell in sure for p in inside[cell] for i in p}
            outside = any(not p for cell in sure for p in inside[cell])
            with self.subTest(turn=turn):
                if outside:
                    seen["outside"] += 1
                    self.assertIn(answer, both)
                elif isinstance(answer, str):
                    # It can see a gap between the points, but then one is near.
                    self.assertIn(answer, both)
                    self.assertTrue(
                        any(not p for cell in maybe for p in inside[cell])
                        or self.is_close(stars, maybe, tiny * 5)
                    )
                # With one zone the area is often fully outside.
                alone = self.ask(leg(a, b, side=side), zones[:1], on)
                if any(0 in p for cell in sure for p in inside[cell]):
                    self.assertNotEqual(alone, "outside_the_outlines")
                elif not (
                    any(0 in p for cell in maybe for p in inside[cell])
                    or self.is_close(stars[:1], maybe, 2)
                ):
                    fully += 1
                    self.assertEqual(alone, "outside_the_outlines")
                if answer == "outside_the_outlines":
                    self.assertEqual(least, set())
                elif isinstance(answer, str):
                    seen["partly"] += 1
                    self.assertTrue(
                        any(p for cell in maybe for p in inside[cell])
                        or self.is_close(stars, maybe, 2)
                    )
                else:
                    names = {name for name, _ in answer}
                    seen["known"] += 1
                    seen["two"] += len(names) > 1
                    self.assertLessEqual(least, names)
                    most = {
                        str(i)
                        for i, s in enumerate(stars)
                        if any(i in p for cell in maybe for p in inside[cell])
                        or self.is_close([s], maybe, 2)
                    }
                    self.assertLessEqual(names, most)
        self.assertGreater(min(seen.values()), 15, seen)
        self.assertGreater(fully, 15)

    def is_close(self, stars, cells, distance):
        """Is a line of these outlines in one of the cells, or so close to it?"""
        for s in stars:
            for p, q in zip(s, [*s[1:], s[0]], strict=True):
                for r, c in cells:
                    if any(
                        self.off(p, q, (c + x) * 10, (r + y) * 10) < distance
                        for x, y in self.points(5)
                    ):
                        return True
        return False


class TheGridOfTheMap(unittest.TestCase):
    """A UTM grid is fixed by two things: how long its middle line is, and that it makes
    the ground larger by the same factor in each direction."""

    A, F = 6378137.0, 1 / 298.257223563

    def test_the_middle_line(self):
        east, north = utm.to_grid(10)(-123, 45)
        self.assertAlmostEqual(east, 500000, 6)
        self.assertAlmostEqual(north / 0.9996, 4984944.378, 2)  # a quarter of the way round
        self.assertEqual(utm.to_grid(10)(-123, 0), (500000, 0))
        self.assertEqual([utm.middle(z) for z in (10, 11)], [-123, -117])

    def test_the_same_in_each_direction(self):
        squash, step = self.F * (2 - self.F), 1e-5
        for lon in (-126, -123, -121.5, -120, -117):
            for lat in (42, 45.5, 49):
                there = utm.to_grid(10)
                s = math.sin(math.radians(lat))
                across = self.A / math.sqrt(1 - squash * s * s)
                along = across * (1 - squash) / (1 - squash * s * s)
                east = there(lon + step, lat), there(lon - step, lat)
                north = there(lon, lat + step), there(lon, lat - step)
                turn = math.radians(2 * step)
                one = math.dist(*east) / (across * math.cos(math.radians(lat)) * turn)
                two = math.dist(*north) / (along * turn)
                self.assertAlmostEqual(one, two, 6)
                most = utm.stretch(there(lon, lat)[0])
                self.assertLessEqual(one, most + 1e-6)
                self.assertAlmostEqual(one, most, 4)


class TheDistanceOfTheDesign(Case):
    """Section 4.1.3: 10,000 ft from the border between two zones. The cells have 24 m, and the
    border is at 4,800 m, so the ground ends 3,024 m or 3,072 m from it."""

    west, east = (
        zone("a", box(-9000, -9000, 4800, 15000)),
        zone("b", box(4800, -9000, 19000, 15000)),
    )
    close, far = (leg((x, 2900), (x, 3100), side=1) for x in (73.5 * 24, 71.5 * 24))

    def found(self, area, *zones):
        return self.ask(area, zones, ground(size=250, cell=24.0), zone_join.NEAR)

    def test_the_number(self):
        self.assertAlmostEqual(zone_join.NEAR.distance_m, 3048, 6)
        self.assertIsNone(zone_join.NEAR.height_m)

    def test_at_the_border_both_zones_count_with_all_bands(self):
        west, east = ({(name, band) for band in BANDS} for name in "ab")
        self.assertEqual(self.found(self.close, self.west, self.east), west | east)
        self.assertEqual(self.found(self.far, self.west, self.east), west)

    def test_at_the_outer_edge_it_is_not_known(self):
        self.assertEqual(self.found(self.close, self.west), "partly_outside_the_outlines")
        self.assertEqual(self.found(self.far, self.west), {("a", band) for band in BANDS})
        self.assertEqual(self.found(self.close, self.east), "partly_outside_the_outlines")
        self.assertEqual(self.found(self.far, self.east), "outside_the_outlines")


class ItIsOff(Case):
    def test_near_is_not_decided(self):
        area = leg((100, 200), (300, 700))
        self.assertEqual(self.ask(area, near=None), "near_not_decided")
        self.assertEqual(self.ask(area, near=Near(TINY, TINY)), {("a", BELOW)})
        for bad in (0, 0.0, -0.0, -1, -TINY, math.nan, math.inf, -math.inf, None, "1", True):
            nears = [Near(bad, TINY), Near(bad, bad), Near(bad)]
            nears += [] if bad is None else [Near(TINY, bad)]  # with no height, see TheBands
            for near in nears:
                self.assertEqual(self.ask(area, near=near), "near_not_decided", near)

    def test_no_caller_gives_a_near(self):
        names = list(inspect.signature(zone_join.join).parameters)
        self.assertEqual(names, ["area", "zones", "ground"])

    def test_nobody_calls_it(self):
        """Each module that uses one of the four, and no more. test_place_zones.py shows who fills
        the table, and test_zone_caller.py that nothing of it runs while the part is off."""
        package = Path(zone_join.__file__).parent
        may = {
            "area_file.py": {"zone_join"},
            "elevation_file.py": {"zone_join"},
            "zone_outlines.py": {"zone_join"},
            "place_join.py": {"zone_join", "area_file", "elevation_file"},
            "elevation_list.py": {"zone_join", "area_file", "elevation_file", "place_join"},
            "place_zones.py": {"zone_join", "elevation_file", "place_join"},
            "zone_inputs.py": {"area_file", "place_join"},
            "zone_run.py": {"place_join"},
            "zone_caller.py": {"place_join"},
            # The picture of the ground. It takes the check of the file, and nothing of the join.
            "spot_ground.py": {"elevation_file"},
        }
        for path in sorted(package.rglob("*.py")):
            names = set()
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    names |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
                elif isinstance(node, ast.Import):
                    names |= {a.name for a in node.names}
            four = {"zone_join", "area_file", "elevation_file", "place_join"}
            used = {x for x in four if f"ski_planner.{x}" in names}
            used |= {x for x in four if x in names or f"None.{x}" in names}  # from . import x
            self.assertLessEqual(used, may.get(path.name, set()), path.name)

    def test_the_fault_of_one_input(self):
        good = leg((100, 200), (300, 700))
        self.assertIsNone(zone_join.fault_of(good))
        self.assertIsNone(zone_join.fault_of(ground()))
        self.assertEqual(zone_join.fault_of(replace(good, legs=[])), "area_broken")
        self.assertEqual(zone_join.fault_of(replace(ground(), cell_m=0.0)), "ground_broken")
        self.assertEqual(zone_join.fault_of(None), "area_broken")

    def test_it_has_no_way_out(self):
        allowed = {"math", "bisect", "collections.abc", "dataclasses", "numbers"}
        allowed |= {"itertools", "ski_planner", "ski_planner.places"}
        for module in (zone_join, utm):
            for node in ast.walk(ast.parse(Path(module.__file__).read_text())):
                if isinstance(node, ast.ImportFrom):
                    self.assertIn(node.module, allowed)
                elif isinstance(node, ast.Import):
                    self.assertLessEqual({a.name for a in node.names}, allowed)


if __name__ == "__main__":
    unittest.main()
