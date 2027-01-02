"""The steepest slope of a place, and the caution "Steep ground" (Design Doc 0024, version 1.6,
section 4.1.3). All ground here is made up."""

import math
import random
import unittest
from dataclasses import replace
from unittest import mock

import backcountry_sample as make
import test_backcountry as base
from backcountry_sample import DAY, NOW

from ski_planner.backcountry import check, place, terrain
from ski_planner.backcountry import slope_above as rule

CELL, SIZE, MIDDLE = 10.0, 11, 5
WORDS = (
    "Ground of 30 degrees or more can be close by. Short steeper parts are not seen. "
    "The real slope close by can be several degrees steeper."
)
INSIDE = [[abs(r - MIDDLE) < 2 and abs(c - MIDDLE) < 2 for c in range(SIZE)] for r in range(SIZE)]
OF_SLOPE = ("slope_from_18", "steep_ground")


def ramp(degrees, turn=0.0):
    rise = math.tan(math.radians(degrees)) * CELL
    east, south = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return [[1000 + (c * east + r * south) * rise for c in range(SIZE)] for r in range(SIZE)]


def plane_only(grid):
    """The steepest plane (Horn), written out again: the way that misses a short step."""
    most = 0.0
    for r in range(MIDDLE - 1, MIDDLE + 2):
        for c in range(MIDDLE - 1, MIDDLE + 2):
            (a, b, d), (e, _, f), (g, h, i) = (grid[y][c - 1 : c + 2] for y in (r - 1, r, r + 1))
            east, south = (d + 2 * f + i) - (a + 2 * e + g), (g + 2 * h + i) - (a + 2 * b + d)
            most = max(most, math.hypot(east, south) / (8 * CELL))
    return math.degrees(math.atan(most))


def row_of(slope, model=1, **more):
    ground = replace(make.ground(model, 1, slope), **more)
    return base.one(base.simple_inputs(terrain={"p": ground}))


def of_slope(row):
    return [c for c in row.cautions if c.code in OF_SLOPE]


class TheCaution(unittest.TestCase):
    def test_from_25_degrees_of_our_own_slope(self):
        """From the heights to the caution: 24.9 degrees is not enough, and 25.0 is."""
        for turn in range(0, 360, 15):
            for degrees, code in ((24.9, "slope_from_18"), (25.0, "steep_ground")):
                slope = rule.steepest(ramp(degrees, turn), INSIDE, CELL)
                self.assertAlmostEqual(slope, degrees, 6)
                (found,) = of_slope(row_of(slope))  # one caution, so it counts once in the rank
                self.assertEqual((found.code, float(found.value)), (code, degrees))
                self.assertEqual(found.reason.endswith(WORDS), code == "steep_ground")

    def test_a_short_step_that_the_plane_misses(self):
        for degrees, code in ((24.9, "slope_from_18"), (25.0, "steep_ground")):
            grid = ramp(0)
            grid[MIDDLE][MIDDLE] += math.tan(math.radians(degrees)) * CELL
            self.assertLess(plane_only(grid), 10)
            self.assertEqual(of_slope(row_of(plane_only(grid))), [])
            self.assertEqual(
                [c.code for c in of_slope(row_of(rule.steepest(grid, INSIDE, CELL)))], [code]
            )

    def test_it_only_adds_warnings(self):
        """On made-up ground, against the plane alone: no caution gets less, no class goes, and a
        class that is new has a caution that says why."""
        chance, seen = random.Random(16), {"more": 0, "same": 0, "class": 0}
        with mock.patch.object(rule, "CHECK", rule.PASSED):
            for _ in range(500):
                tilt, rough = chance.uniform(0, 32), chance.choice((0, 1, 3, 6))
                grid = [
                    [z + chance.uniform(0, rough) for z in row]
                    for row in ramp(tilt, chance.uniform(0, 360))
                ]
                old, new = plane_only(grid), rule.steepest(grid, INSIDE, CELL)
                self.assertGreaterEqual(new, old - 1e-9)
                for model in (1, 2, 3):
                    before, after = row_of(old, model), row_of(new, model)
                    weight = [
                        max((OF_SLOPE.index(c.code) + 1 for c in of_slope(x)), default=0)
                        for x in (before, after)
                    ]
                    self.assertGreaterEqual(weight[1], weight[0])
                    self.assertLessEqual(len(of_slope(after)), 1)
                    others = [{c.code for c in x.cautions} - set(OF_SLOPE) for x in (before, after)]
                    classes = [x.line.terrain_class for x in (before, after)]
                    if classes[0] is None and classes[1] is not None:
                        self.assertEqual(len(of_slope(after)), 1)
                        seen["class"] += 1
                    else:
                        self.assertEqual(*classes)
                        self.assertEqual(*others)
                    seen["more" if weight[1] > weight[0] else "same"] += 1
        self.assertGreater(min(seen.values()), 20, seen)

    def test_it_is_the_ground_that_the_slope_above_calls_steep(self):
        """Both rules read a cell the same way."""
        chance = random.Random(17)
        one = [[(r, c) == (MIDDLE, MIDDLE) for c in range(SIZE)] for r in range(SIZE)]
        answers = set()
        for _ in range(300):
            grid = [[z + chance.uniform(0, 2) for z in row] for row in ramp(chance.uniform(5, 20))]
            ground = rule.Ground(grid, CELL)
            is_steep = ground._is_steep(MIDDLE, MIDDLE, grid[MIDDLE][MIDDLE])
            self.assertEqual(rule.steepest(grid, one, CELL) >= 15.95, is_steep)
            answers.add(is_steep)
        self.assertEqual(answers, {True, False})


class NotKnown(unittest.TestCase):
    def test_a_slope_that_nobody_can_tell(self):
        good = ramp(30)
        self.assertIsNotNone(rule.steepest(good, INSIDE, CELL))
        for r, c in ((MIDDLE, MIDDLE), (MIDDLE - 2, MIDDLE), (MIDDLE + 2, MIDDLE + 2)):
            for bad in (None, math.nan, -9999, 9999.0, "x"):
                grid = [row[:] for row in good]
                grid[r][c] = bad
                self.assertIsNone(rule.steepest(grid, INSIDE, CELL), (r, c, bad))
        at_the_edge = [[r == 0 for _ in range(SIZE)] for r in range(SIZE)]
        nothing = [[False] * SIZE for _ in range(SIZE)]
        for inside in (at_the_edge, nothing, INSIDE[1:], [row[1:] for row in INSIDE]):
            self.assertIsNone(rule.steepest(good, inside, CELL))

    def test_only_cells_of_10_m(self):
        """The 25 degrees were measured on them. Larger cells hide more."""
        for cell_m in (30.0, 30, 20.0, 9.9, 1.0, 0, -10.0, None, math.nan, "10", True):
            self.assertIsNone(rule.steepest(ramp(30), INSIDE, cell_m), cell_m)
        self.assertIsNotNone(rule.steepest(ramp(30), INSIDE, 10))

    def test_a_stored_slope_of_an_other_way(self):
        """The plane alone can hide a step. So a slope that does not say how it was read is not
        known: no class, no caution of the slope and no rank. Both checks say so."""
        inputs = base.simple_inputs()
        good = replace(place.look_at(make.place("p"), inputs, DAY, NOW), rank=1)
        self.assertEqual(good.line.terrain_class, 1)
        for way in (None, "", "plane", True):
            for slope in (10.0, 30.0):
                row = row_of(slope, max_slope_way=way)
                self.assertIsNone(row.line.terrain_class, way)
                self.assertEqual((row.reasons, of_slope(row)), (("terrain_no_data",), []))
            old = replace(make.ground(), max_slope_way=way)
            self.assertIsNone(terrain.steepest(old))
            self.assertFalse(check._class_is_hard_enough(good, replace(inputs, terrain={"p": old})))
        self.assertIsNone(terrain.Terrain.__dataclass_fields__["max_slope_way"].default)


if __name__ == "__main__":
    unittest.main()
