"""The rule for the slope above a place (Design Doc 0024, version 1.6, section 4.1.3). All
ground here is made up."""

import ast
import math
import os
import random
import subprocess
import sys
import unittest
from dataclasses import FrozenInstanceError, fields, replace
from pathlib import Path
from unittest import mock

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON

from ski_planner.backcountry import check, place, shared, terrain, view
from ski_planner.backcountry import slope_above as rule
from ski_planner.backcountry.place import Inputs
from ski_planner.backcountry.slope_above import NO, NOT_KNOWN, YES, Ground, slope_above

CELL = 10.0
SIZE = 81
MIDDLE = SIZE // 2
# So high that the rule has to look only 350 m far, and the small grid is enough.
BASE = 4300.0
TAN = math.tan(math.radians(16))


def flat(size=SIZE, height=BASE):
    return [[height] * size for _ in range(size)]


def at(*cells, size=SIZE):
    return [[(r, c) in cells for c in range(size)] for r in range(size)]


PLACE = at((MIDDLE, MIDDLE), (MIDDLE, MIDDLE + 1))


def tower(degrees, steps=20, grid=None):
    """One steep cell, seen from the nearer cell of the place at this angle."""
    grid = grid or flat()
    far = steps * CELL
    grid[MIDDLE][MIDDLE + 1 + steps] = BASE + far * math.tan(math.radians(degrees))
    return grid


def ramp(degrees, turn=0.0):
    """A plane that rises to one side, from the middle of the place on."""
    rise = math.tan(math.radians(degrees)) * CELL
    east, south = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return [
        [
            min(rule.HIGHEST_M, BASE + max(0, (c - MIDDLE) * east + (r - MIDDLE) * south) * rise)
            for c in range(SIZE)
        ]
        for r in range(SIZE)
    ]


class TheShapeOfTheGround(unittest.TestCase):
    def ask(self, grid, inside=PLACE, cell_m=CELL):
        return slope_above(grid, inside, cell_m)

    def test_flat_ground_everywhere(self):
        self.assertEqual(self.ask(flat()), NO)

    def test_a_flat_place_below_a_steep_slope(self):
        grid = flat()
        for c in range(MIDDLE + 6, SIZE):
            for r in range(SIZE):
                grid[r][c] = min(BASE + (c - MIDDLE - 5) * CELL * 0.7, rule.HIGHEST_M)
        self.assertEqual(self.ask(grid), YES)

    def test_a_line_just_above_and_just_below_16_degrees(self):
        self.assertEqual(rule.LIMIT_DEG, 16.0)
        for degrees, answer in ((16.1, YES), (16.0, YES), (15.96, YES), (15.94, NO), (15.9, NO)):
            self.assertEqual(self.ask(tower(degrees)), answer, degrees)
        # The same rounding as each other slope of the rules.
        self.assertEqual(float(shared.steepness(15.95)), 16.0)
        self.assertEqual(float(shared.steepness(15.94)), 15.9)

    def test_a_gentle_slope_above(self):
        """In each direction, also between two of the cells around."""
        for turn in range(0, 360, 9):
            self.assertEqual(self.ask(ramp(10, turn)), NO, turn)
            self.assertEqual(self.ask(ramp(15.9, turn)), NO, turn)
            self.assertEqual(self.ask(ramp(16.0, turn)), YES, turn)

    def test_steep_ground_that_is_too_low_or_below(self):
        bank = flat()
        for r in range(SIZE):
            for c in range(MIDDLE + 15, SIZE):
                bank[r][c] = BASE + 12  # a steep bank, and a line of 5 degrees down
        self.assertEqual(self.ask(bank), NO)
        for r in range(SIZE):
            for c in range(MIDDLE + 15, SIZE):
                bank[r][c] = BASE - 90  # the place is at the top
        self.assertEqual(self.ask(bank), NO)

    def test_a_single_high_cell_is_steep(self):
        # The plane through the 8 cells around it is flat. Only the line to a cell beside it is steep.
        grid = flat()
        grid[MIDDLE][MIDDLE + 10] = BASE + 40
        self.assertEqual(self.ask(grid), YES)
        grid[MIDDLE][MIDDLE + 10] = BASE + 25  # no line down has more than 15.6 degrees
        self.assertEqual(self.ask(grid), NO)

    def test_a_cell_beside_a_missing_one_can_be_steep(self):
        grid = flat()
        grid[MIDDLE][MIDDLE + 1] = None
        ground = Ground(grid, CELL)
        self.assertIsNone(ground._is_steep(MIDDLE, MIDDLE, BASE))
        self.assertIs(ground._is_steep(MIDDLE, MIDDLE + 5, BASE), False)
        grid[MIDDLE][MIDDLE - 1] = BASE + 10  # one line is steep, whatever the missing cell is
        self.assertIs(Ground(grid, CELL)._is_steep(MIDDLE, MIDDLE, BASE), True)

    def test_a_slope_to_a_diagonal_cell_only(self):
        """One cell of the place, one higher cell at its corner, and all else half way up. No
        other step and no plane is steep."""
        for degrees, answer in ((16.5, YES), (15.9, NO)):
            rise = math.tan(math.radians(degrees)) * CELL * math.sqrt(2)
            for y, x in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                grid = flat(height=BASE + rise / 2)
                grid[MIDDLE][MIDDLE], grid[MIDDLE + y][MIDDLE + x] = BASE, BASE + rise
                found = self.ask(grid, at((MIDDLE, MIDDLE)))
                self.assertEqual(found, answer, (degrees, y, x))

    def test_the_cell_beside_a_missing_one_is_marked_too(self):
        """It is asked of the marks, and not of the answer: on the way from such a cell to the
        place there is a steep step or a missing cell that says enough already."""
        grid = flat()
        grid[5][5] = None
        _, unclear = Ground(grid, CELL)._ground()
        self.assertEqual(unclear[5][5], rule.HIGHEST_M)
        for r, c in ((4, 4), (4, 5), (5, 6), (6, 4)):
            self.assertEqual(unclear[r][c], BASE, (r, c))
        self.assertLess(unclear[5][8], 0)

    def test_a_slope_inside_the_place_counts(self):
        grid = tower(40, steps=3)
        cells = ((MIDDLE, MIDDLE + k) for k in range(6))
        self.assertEqual(self.ask(grid, at(*cells)), YES)

    def test_a_ridge_between_still_warns(self):
        """Accepted: the rule looks at no ridge."""
        grid = tower(20)
        for r in range(SIZE):
            grid[r][MIDDLE + 11] = BASE + 90
            grid[r][MIDDLE + 12] = BASE - 90
        self.assertEqual(self.ask(grid), YES)

    def test_ground_outside_the_grid(self):
        small = flat(size=21)
        self.assertEqual(self.ask(small, at((10, 10), size=21)), NOT_KNOWN)
        for cell in ((0, 0), (MIDDLE, 2), (SIZE - 1, MIDDLE), (33, MIDDLE), (MIDDLE, 47)):
            self.assertEqual(self.ask(flat(), at(cell)), NOT_KNOWN, cell)
        # The next ground outside is 350 m away, and a line to 4,400 m ends just before it.
        for cell in ((34, MIDDLE), (MIDDLE, 46)):
            self.assertEqual(self.ask(flat(), at(cell)), NO, cell)
        # A slope that the grid has is still a yes.
        grid = tower(25, steps=9)
        self.assertEqual(self.ask(grid, at((MIDDLE, MIDDLE + 1), (0, 0))), YES)

    def test_a_cell_with_no_height(self):
        bad = (None, math.nan, math.inf, -math.inf, -9999, -32768.0, 9999.0, True, "x", [])
        for value in bad:
            grid = flat()
            grid[MIDDLE + 20][MIDDLE] = value
            self.assertEqual(self.ask(grid), NOT_KNOWN, value)
            grid = flat()
            grid[MIDDLE][MIDDLE] = value  # of the place itself
            self.assertEqual(self.ask(grid), NOT_KNOWN, value)
            # Too far away for a line to the highest ground there is.
            grid = flat()
            grid[0][0] = value
            self.assertEqual(self.ask(grid), NO, value)
            # Another slope is a yes.
            self.assertEqual(self.ask(tower(19, grid=grid)), YES, value)

    def test_a_slope_that_nobody_can_tell(self):
        """The height is there and too low for a yes of the ground beside it. One cell around
        it is missing, so it can be steep."""
        grid = ramp(15.8)
        self.assertEqual(self.ask(grid), NO)
        for row in grid:
            for c in range(MIDDLE + 1, SIZE):
                row[c] += 0.6  # a low step at the place, and then the line is over 16 degrees
        grid[MIDDLE + 1][MIDDLE + 5] = None
        self.assertNotEqual(self.ask(grid), NO)

    def test_less_data_never_gives_a_no(self):
        rng = random.Random(61)
        seen = set()
        for _ in range(150):
            amp = rng.choice((0.5, 3, 30))
            grid = [[BASE + rng.random() * amp for _ in range(SIZE)] for _ in range(SIZE)]
            before = self.ask(grid)
            holes = [row[:] for row in grid]
            for _ in range(rng.randint(1, 30)):
                holes[rng.randrange(SIZE)][rng.randrange(SIZE)] = None
            after = self.ask(holes)
            seen.add((before, after))
            if after == NO:
                self.assertEqual(before, NO)
            if after == YES:
                self.assertEqual(before, YES)
        self.assertIn((NO, NOT_KNOWN), seen)

    def test_no_cells_or_a_grid_that_does_not_fit(self):
        self.assertEqual(self.ask(flat(), at()), NOT_KNOWN)
        self.assertEqual(self.ask(flat(), at((1, 1), size=SIZE - 1)), NOT_KNOWN)
        self.assertEqual(self.ask([], []), NOT_KNOWN)
        self.assertEqual(self.ask([[BASE, BASE], [BASE]], [[True, True], [True]]), NOT_KNOWN)
        for cell_m in (0, -10, math.nan, None, True, "10"):
            self.assertEqual(self.ask(flat(), cell_m=cell_m), NOT_KNOWN)


class TheSearch(unittest.TestCase):
    """It leaves blocks out, and it must find the same as a look at each pair of cells."""

    @staticmethod
    def each_pair(ground, r, c):
        height = ground._heights[r][c]
        if math.isnan(height):
            return NOT_KNOWN

        def meets(grid):
            return any(
                top > height
                and top - height >= rule._RISE * ground.cell_m * math.hypot(y - r, x - c)
                for y, row in enumerate(grid)
                for x, top in enumerate(row)
            )

        if meets(ground._steep[0]):
            return YES
        edge = min(r + 1, ground.rows - r, c + 1, ground.columns - c) * ground.cell_m
        is_open = edge <= rule.reach_m(height) or meets(ground._unclear[0])
        return NOT_KNOWN if is_open else NO

    def test_it_finds_the_same_as_each_pair(self):
        rng = random.Random(3)
        count = dict.fromkeys((YES, NO, NOT_KNOWN), 0)
        for _ in range(250):
            size = rng.randint(1, 23), rng.randint(1, 23)
            base, amp = rng.choice((4200, 4390, 1000)), rng.choice((1, 20, 90))
            grid = [
                [base + rng.random() * amp if rng.random() > 0.01 else None for _ in range(size[1])]
                for _ in range(size[0])
            ]
            ground = Ground(grid, rng.choice((10, 30, 300)))
            for _ in range(5):
                r, c = rng.randrange(size[0]), rng.randrange(size[1])
                answer = ground.above(r, c)
                count[answer] += 1
                self.assertEqual(answer, self.each_pair(ground, r, c))
        self.assertGreater(min(count.values()), 100, count)

    def test_how_far_up_it_looks(self):
        """To the highest ground there is, and not one cell less."""
        for height, kilometres in ((0, 15.4), (1000, 11.9), (2000, 8.4)):
            self.assertEqual(round(rule.reach_m(height) / 1000, 1), kilometres)
            self.assertIn(f"{kilometres} km", rule.__doc__)
        self.assertEqual(rule.reach_m(rule.HIGHEST_M + 1), 0)
        cell_m, size = 100.0, 300
        steps = int(rule.reach_m(0) / cell_m)
        for more, answer in ((0, YES), (1, NO)):
            grid = flat(size, 0.0)
            grid[150][10 + steps + more] = rule.HIGHEST_M
            self.assertEqual(
                Ground(grid, cell_m)._meets(Ground(grid, cell_m)._steep, 150, 10, 0.0),
                answer == YES,
            )


class TheTable(unittest.TestCase):
    """The lines of "The slope above a place", and what the place shows."""

    def look(self, levels=(1,), **ground):
        given = replace(
            make.ground(*ground.pop("model", (1, 1)), ground.pop("slope", 10.0)), **ground
        )
        inputs = Inputs([make.level("zone-p", *levels)], {"p": given}, {"p": make.votes()})
        found = view.view(ON, [make.place("p")], lambda: inputs, DAY, NOW)
        self.assertEqual(found["failed_checks"], [])
        item = found["places"][0]
        reasons = [r["code"] for r in item["reasons"]]
        has_it = "slope_above" in {c["code"] for c in item["cautions"]}
        return item, reasons, has_it

    def test_each_line(self):
        not_known, not_checked = ["slope_above_not_known"], ["slope_above_not_checked"]
        done, no = rule.PASSED, rule.NOT_CHECKED
        for v2, v3, state, answer, has_it, reasons in (
            # 1. A runout that we have. One yes is enough, and without the check no rank.
            (True, False, done, NO, True, []),
            (None, True, done, NO, True, []),
            (True, None, done, NOT_KNOWN, True, []),
            (True, None, no, NO, True, not_checked),
            (False, True, no, YES, True, not_checked),
            # 2. The check did not pass yet.
            (None, None, no, NO, False, not_checked),
            (None, None, no, YES, False, not_checked),
            (False, False, no, NO, False, not_checked),
            (None, None, "", NO, False, not_checked),
            # 3. The shape of the ground.
            (None, None, done, YES, True, []),
            (False, False, done, YES, True, []),
            # 4. An elevation is missing.
            (None, None, done, NOT_KNOWN, False, not_known),
            (False, False, done, NOT_KNOWN, False, not_known),
            (None, None, done, None, False, not_known),
            (0, None, done, NO, False, not_known),
            # 5. All other cases. A missing runout is no fault.
            (None, None, done, NO, False, []),
            (None, False, done, NO, False, []),
            (False, False, done, NO, False, []),
        ):
            case = {"runout_v2": v2, "runout_v3": v3, "slope_above": answer}
            with self.subTest(state, **case), mock.patch.object(rule, "CHECK", state):
                item, found, got = self.look(**case)
                self.assertEqual((got, found), (has_it, reasons))
                self.assertEqual(item["rank"], None if reasons else 1)
                self.assertEqual(item["where"], "not_ranked" if reasons else "ranked")
                self.assertEqual(item["line"]["terrain"]["class"], "simple")

    def test_not_known_shows_the_class_and_the_words(self):
        """Also for a harder class that nothing explains: it is the harder one."""
        for model, slope in ((1, 10.0), (2, 3.0), (4, 3.0), (3, 30.0)):
            item, found, _ = self.look(model=(model, 1), slope=slope, slope_above=NOT_KNOWN)
            self.assertEqual(found, ["slope_above_not_known"])
            self.assertEqual(item["reasons"][0]["text"], "Slope above not known")
            self.assertEqual(
                item["line"]["terrain"]["class"], terrain.NAMES[min(model, terrain.COMPLEX)]
            )
            self.assertIsNone(item["rank"])
            self.assertIsNone(item["no_caution"])
        # With a clear no, the class and the slope contradict each other.
        item, found, _ = self.look(model=(2, 1), slope=3.0, slope_above=NO)
        self.assertEqual(found, ["terrain_no_data"])
        self.assertIsNone(item["line"]["terrain"]["class"])

    def test_it_says_nothing_with_no_class_or_no_danger(self):
        for changes in ({"cell_m": 10.0}, {"max_slope_deg": None}):
            _, found, got = self.look(**changes, slope_above=YES, runout_v2=True)
            self.assertEqual((got, found), (False, ["terrain_no_data"]))
        ground = replace(make.ground(), slope_above=NOT_KNOWN)
        row = place.look_at(
            make.place("p"), Inputs([], {"p": ground}, {"p": make.votes()}), DAY, NOW
        )
        self.assertNotIn("slope_above_not_known", row.reasons)

    def test_an_answer_with_an_other_limit_is_old(self):
        """One that was stored with 18 degrees says nothing on ground of 16 or 17. So the place is
        "not known", with no rank, and never "no slope above". Both checks say so."""
        good = make.ground()
        self.assertEqual(good.slope_above_from_deg, 16.0)
        with mock.patch.object(rule, "CHECK", rule.PASSED):
            self.assertEqual((terrain.slope_above(good), check._slope_above(good)), (NO, NO))
            for limit in (18.0, 18, 15.9, 0, None, math.nan, "16", True):
                for answer in (NO, YES):
                    old = {"slope_above": answer, "slope_above_from_deg": limit}
                    with self.subTest(**old):
                        ground = replace(good, **old)
                        self.assertEqual(terrain.slope_above(ground), NOT_KNOWN)
                        self.assertEqual(check._slope_above(ground), NOT_KNOWN)
                        found = self.look(**old)
                        self.assertEqual(found[1:], (["slope_above_not_known"], False))
                        self.assertIsNone(found[0]["rank"])
            # A runout of the model has no limit of ours in it.
            in_runout = replace(good, runout_v2=True, slope_above_from_deg=18.0)
            self.assertEqual(terrain.slope_above(in_runout), YES)
        self.assertIsNone(terrain.Terrain.__dataclass_fields__["slope_above_from_deg"].default)

    def test_the_words_on_what_it_can_not_see(self):
        """They stand with the caution and beside the class, and only when the caution shows."""
        said = (
            "Short steeper parts are not seen. "
            "The real slope close by can be several degrees steeper."
        )
        with mock.patch.object(rule, "CHECK", rule.PASSED):
            item, _, got = self.look(slope_above=YES)
            self.assertTrue(got)
            (reason,) = [c["reason"] for c in item["cautions"] if c["code"] == "slope_above"]
            self.assertTrue(reason.endswith(said), reason)
            notice = item["line"]["terrain"]["slope_above"]["notice"]
            self.assertEqual(notice, f"Slope above. {said}")
            for answer in (NO, NOT_KNOWN):
                item, _, got = self.look(slope_above=answer)
                self.assertFalse(got)
                self.assertNotIn(said, str(item))

    def test_the_second_check(self):
        inputs = Inputs([make.level("zone-p", 1)], {"p": make.ground()}, {"p": make.votes()})
        row = replace(place.look_at(make.place("p"), inputs, DAY, NOW), rank=1)

        def names(**changes):
            ground = replace(make.ground(), **changes)
            return check.faults([row], replace(inputs, terrain={"p": ground}), DAY, NOW).names()

        self.assertEqual(names(), [])
        fault = ["rank_with_slope_above_not_known"]
        # The row says "known", so its state is wrong too.
        wrong = [*fault, "slope_above_state_is_wrong"]
        self.assertEqual(names(slope_above=NOT_KNOWN), wrong)
        for odd in (0, 1, "no"):
            self.assertEqual(names(runout_v2=odd), wrong, odd)
        for state in (rule.NOT_CHECKED, "", None, True):
            with mock.patch.object(rule, "CHECK", state):
                self.assertEqual(names(), wrong, state)
                # A runout is a yes already. Without the check there is still no rank.
                self.assertIn(*fault, names(runout_v2=True), state)
        self.assertEqual(names(slope_above=YES), ["caution_is_missing"])
        self.assertEqual(names(runout_v2=True), ["caution_is_missing"])


class ItIsOff(unittest.TestCase):
    """Until the check against our own run has passed."""

    def test_the_state_is_not_checked_yet(self):
        """In a process of its own, because the sample of the tests sets it to "passed"."""
        code = "from ski_planner.backcountry import slope_above, view; print(slope_above.CHECK)"
        done = subprocess.run(
            [sys.executable, "-c", code],
            env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, sys.path))},
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(done.stdout.strip(), rule.NOT_CHECKED)
        self.assertEqual(terrain.Terrain.__dataclass_fields__["slope_above"].default, NOT_KNOWN)

    def test_no_record_turns_it_on(self):
        """A stored record, or a call with one value more, that says "passed"."""
        good = make.ground()
        stored = {x.name: getattr(good, x.name) for x in fields(good)}
        for name in ("slope_check", "CHECK"):
            with self.assertRaises(TypeError):
                terrain.Terrain(**stored, **{name: rule.PASSED})
            with self.assertRaises(TypeError):
                replace(good, **{name: rule.PASSED})
            with self.assertRaises(FrozenInstanceError):
                setattr(good, name, rule.PASSED)
        with self.assertRaises(TypeError):
            terrain.Terrain(*stored.values(), rule.PASSED)
        # Written by force, or in the place of the answer: nobody reads it.
        forced = make.ground()
        for name in ("slope_check", "CHECK"):
            object.__setattr__(forced, name, rule.PASSED)
        with mock.patch.object(rule, "CHECK", rule.NOT_CHECKED):
            for ground in (forced, replace(good, slope_above=rule.PASSED), good):
                self.assertEqual(terrain.slope_above(ground), NOT_KNOWN)
                inputs = Inputs([make.level("zone-p", 1)], {"p": ground}, {"p": make.votes()})
                row = place.look_at(make.place("p"), inputs, DAY, NOW)
                self.assertEqual((row.rank, row.where), (None, place.NOT_RANKED))
                self.assertIn("slope_above_not_checked", row.reasons)
        self.assertEqual(terrain.slope_above(replace(good, slope_above=rule.PASSED)), NOT_KNOWN)

    def test_no_code_writes_the_state(self):
        """Only the one line in slope_above.py, and with no way round it: no name of it in a
        text, for setattr or a dict, and no "passed" but to compare."""
        lines, places = [], []
        for folder in (Path(rule.__file__).parents[1], make.ROOT / "tools"):
            for path in sorted(folder.rglob("*.py")):
                tree = ast.parse(path.read_text())
                compared = {
                    id(x) for n in ast.walk(tree) if isinstance(n, ast.Compare) for x in ast.walk(n)
                }
                for node in ast.walk(tree):
                    is_name = isinstance(node, ast.Name) and node.id == "CHECK"
                    if is_name and isinstance(node.ctx, ast.Store):
                        lines.append(path.name)
                    if isinstance(node, ast.Attribute) and node.attr == "CHECK":
                        self.assertIsInstance(node.ctx, ast.Load, path.name)
                    if isinstance(node, ast.Constant) and node.value == "CHECK":
                        places.append((path.name, node.lineno))
                    is_passed = isinstance(node, ast.Attribute) and node.attr == "PASSED"
                    if path.parent.name == "backcountry" and path.name != "slope_above.py":
                        is_passed |= isinstance(node, ast.Constant) and node.value == "passed"
                    if is_passed and id(node) not in compared:
                        places.append((path.name, node.lineno))
        self.assertEqual((lines, places), (["slope_above.py"], []))

    def test_a_tool_can_use_it_alone(self):
        """The standard library only, and nothing that reads or writes a file."""
        tree = ast.parse(Path(rule.__file__).read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(names, {"math", "array", "collections.abc", "heapq"})
        calls = {getattr(n.func, "id", "") for n in ast.walk(tree) if isinstance(n, ast.Call)}
        self.assertNotIn("open", calls)


if __name__ == "__main__":
    unittest.main()
