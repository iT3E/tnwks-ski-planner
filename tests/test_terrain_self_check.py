"""Stage 4 of the terrain check (tools/terrain_model/self_check.py): version 3.0 against
itself. No package, no network. Stand-ins take the place of the programs of others."""

import ast
import contextlib
import copy
import http.server
import io
import json
import math
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parent.parent / "tools" / "terrain_model"
sys.path.insert(0, str(TOOL))

import made_up
import report
import run
import self_check

INPUTS = self_check.SETUP["inputs"]
FILE = self_check.SETUP["canopy_file"]


class Values:
    """As much of an array as self_check.py needs."""

    def __init__(self, rows):
        self.rows = [list(row) for row in rows]

    def __getitem__(self, row):
        return self.rows[row]

    def each(self, other, how):
        if not isinstance(other, Values):
            return Values([[how(x, other) for x in row] for row in self.rows])
        pairs = zip(self.rows, other.rows, strict=True)
        return Values([[how(a, b) for a, b in zip(*two, strict=True)] for two in pairs])

    def __eq__(self, other):
        return self.each(other, lambda a, b: a == b)

    __hash__ = None

    def __gt__(self, other):
        return self.each(other, lambda a, b: a > b)

    def __lt__(self, other):
        return self.each(other, lambda a, b: a < b)

    def __le__(self, other):
        return self.each(other, lambda a, b: a <= b)

    def __and__(self, other):
        return self.each(other, lambda a, b: a and b)

    def __or__(self, other):
        return self.each(other, lambda a, b: a or b)

    def any(self):
        return any(map(any, self.rows))

    def sum(self):
        return sum(map(sum, self.rows))

    def astype(self, _):
        return self


def where(asked, yes, no):
    pairs = zip(asked.rows, no.rows, strict=True)
    return Values([[yes if a else b for a, b in zip(*two, strict=True)] for two in pairs])


class Measured(threading.Thread):
    """In the place of run.Memory, which needs a package."""

    peak = 5000.0

    def __init__(self, each_minute):
        super().__init__(daemon=True)
        self.peak_mib, self.is_whole, self.over = self.peak, True, threading.Event()


class Stage(unittest.TestCase):
    """A stand-in for version 3.0 makes classes from the slope and the trees. All else
    is the real code, so an input gets to the counts in the same way."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.result = self.folder / "result.json"
        self.before = copy.deepcopy(run.FROZEN)
        self.addCleanup(run.FLOW.clear)
        # Another test can leave its speed check there. Stage 4 has none.
        self.enterContext(mock.patch.dict(run.NOW, speed=None, made_up=False))
        self.log, self.grids, self.onto, self.breaks = [], [], [], {}
        self.asked = []  # the grid of each request for the canopy of the service
        for target, name, new in (
            (run, "say", self.log.append),
            (run, "run_v3", self.model),
            (run, "classes", lambda _, path: (self.load(path)[1], run.NO_VALUE)),
            (run, "elevation", self.elevation),
            (run, "canopy", self.canopy),
            (run, "write", self.write),
            (self_check, "onto", self.bilinear),
        ):
            self.enterContext(mock.patch.object(target, name, new))
        self.limits = self_check.Limits(100, 8192)
        self.limits.measure = Measured

    @staticmethod
    def size():
        return run.FROZEN["v3"]["cell_m"], run.FROZEN["v3"]["buffer_m"]

    @staticmethod
    def load(path):
        return json.loads(path.read_text())

    def write(self, path, values, cell, buffer):
        rows = values.rows if isinstance(values, Values) else values
        path.write_text(json.dumps([run.grid(run.FROZEN["square"], cell, buffer), rows]))
        return path

    def elevation(self, name, work, cell, buffer):
        side = run.grid(run.FROZEN["square"], cell, buffer)[2]
        return self.write(work / f"{name}.tif", made_up.heights(side, cell), cell, buffer)

    def canopy(self, cell, buffer):
        self.asked.append(run.grid(run.FROZEN["square"], cell, buffer))
        return Values(made_up.trees(self.asked[-1][2], cell))

    def bilinear(self, source, _target, _kind, _way):
        (west, north, side), rows = self.load(source)
        cell = self.size()[0]
        now = run.grid(run.FROZEN["square"], *self.size())
        self.onto.append(((west, north, side), now))

        def at(row, col):
            down = (north - now[1]) / cell + row
            east = (now[0] - west) / cell + col
            top, left = math.floor(down), math.floor(east)
            if min(top, left) < 0 or max(top, left) + 1 >= side:
                return run.NO_VALUE
            a, b = down - top, east - left
            first = rows[top][left] * (1 - b) + rows[top][left + 1] * b
            second = rows[top + 1][left] * (1 - b) + rows[top + 1][left + 1] * b
            return first * (1 - a) + second * a

        return Values([[at(r, c) for c in range(now[2])] for r in range(now[2])])

    def model(self, _code, work):
        cell, buffer = self.size()
        grid = run.grid(run.FROZEN["square"], cell, buffer)
        self.grids.append(grid)
        if fault := self.breaks.get(work.name):
            fault()
        hill = self.load(run.elevation("dem_v3", work, cell, buffer))[1]
        trees, last = run.canopy(cell, buffer), grid[2] - 1

        def one(row, col):
            r, c = min(max(row, 1), last - 1), min(max(col, 1), last - 1)
            down = (hill[r - 1][c] - hill[r + 1][c]) / (2 * cell)
            east = (hill[r][c - 1] - hill[r][c + 1]) / (2 * cell)
            slope = math.degrees(math.atan(math.hypot(down, east)))
            return 1 + sum(slope > x for x in (4, 11.2, 30)) - (trees[row][col] > 0 and slope > 4)

        side = range(grid[2])
        return self.write(work / "map.tif", [[one(r, c) for c in side] for r in side], cell, buffer)

    def hill(self):
        with self_check.no_public_map():
            return self_check.hill(self.folder, self.folder / "work", self.result, self.limits)

    def real(self, canopy=None):
        """The stage of the real square, on a small square: the stand-in is slow."""
        small = made_up.square(run.FROZEN["square"])
        version = {**run.FROZEN["v3"], "buffer_m": made_up.BUFFER_M}
        canopy = canopy or (lambda _: (self.canopy(*self.size()), 7))
        with (
            self_check.no_public_map(),
            self_check.frozen_as(square=small, v3=version),
            mock.patch.object(self_check, "canopy_file", canopy),
            contextlib.redirect_stdout(io.StringIO()) as said,
        ):
            done = self_check.real_square(
                self.folder, self.folder / "work", self.result, self.limits
            )
        self.log.append(said.getvalue())
        return done


class FromStartToEnd(Stage):
    def test_the_hill(self):
        self.assertTrue(self.hill(), self.log)
        found = self.load(self.result)
        report.rows(found)
        self.assertEqual((found["stage"], found["made_up_hill"]), (4, True))
        self.assertIs(found["finished"], False)  # the hill is no result of the square
        inputs = found["inputs"]
        self.assertEqual(list(inputs), list(INPUTS))
        self.assertEqual(
            set(inputs["input_0"]), {"finished", "minutes", "peak_memory_mib", "cells"}
        )
        cells = inputs["input_0"]["cells"]
        self.assertGreater(cells, 4000)
        for name in list(INPUTS)[1:]:
            one = inputs[name]
            self.assertEqual(one["cells"], cells)
            self.assertEqual(one["equal"] + one["easier"] + one["harder"], cells)
        self.assertEqual(inputs["input_4"]["equal"], cells)
        for name in ("input_1", "input_2", "input_3"):
            self.assertLess(inputs[name]["equal"], cells)
            self.assertGreater(inputs[name]["equal"], cells // 2)
        self.assertNotEqual(inputs["input_2"], inputs["input_3"])
        self.assertEqual(run.FROZEN, self.before)
        self.assertFalse(run.NOW["made_up"])
        self.assertEqual(list((self.folder / "work").iterdir()), [])

    def test_the_grids(self):
        self.hill()
        west, north, side = self.grids[0]
        moves = [(w - west, n - north, s) for w, n, s in self.grids]
        expected = [(0, 0), (0, 10), (-15, 15), (-15, 15), (0, 0)]
        self.assertEqual(moves, [(*one, side) for one in expected])
        # The first grid of input_3 has the frozen lines, and is larger on each side.
        ((first, now),) = self.onto
        self.assertEqual(((first[0] - west) % 30, (first[1] - north) % 30), (0, 0))
        self.assertLess(first[0], now[0])
        self.assertGreater(first[1], now[1])
        self.assertGreater(first[0] + 30 * first[2], now[0] + 30 * now[2])
        self.assertLess(first[1] - 30 * first[2], now[1] - 30 * now[2])

    def test_a_program_that_does_not_repeat_itself(self):
        def another():
            """hill() itself puts the function of the module back."""
            before = made_up.heights
            made_up.heights = lambda *a: [[2 * x for x in row] for row in before(*a)]

        kept = made_up.heights
        self.breaks["input_4"] = another
        self.assertFalse(self.hill())
        self.assertIn("The same input gave other classes.", self.log)
        self.assertIs(made_up.heights, kept)

    def test_the_square(self):
        self.assertTrue(self.real(), self.log)
        found = self.load(self.result)
        report.rows(found)
        self.assertIs(found["finished"], True)
        self.assertNotIn("made_up_hill", found)
        self.assertEqual(found["frozen_version"], "1")
        asked = [n for n, x in found["inputs"].items() if "canopy_without_value" in x]
        self.assertEqual(asked, ["input_4"])
        self.assertEqual(found["inputs"]["input_4"]["canopy_without_value"], 7)
        self.assertFalse({"pass", "share_equal", "versions"} & set(json.dumps(found).split('"')))

    def test_the_log_has_counts_only(self):
        self.real()
        text = "\n".join(self.log)
        for word in ("west", "south", "class", "500000", "5000000", "[["):
            self.assertNotIn(word, text)
        for name in INPUTS:
            self.assertRegex(text, name + r': \{"finished": true, "minutes": [\d.]+')


class TheSameCanopy(Stage):
    """How many cells of the canopy file are equal to the image service."""

    NAME = "canopy_equal_to_service"

    def other(self, _):
        """The file: three cells of the edge are not those of the service."""
        found = self.canopy(*self.size())
        self.asked.clear()
        for column in (0, 1, 2):
            found[0][column] += 5
        return found, 7

    def test_it_is_in_the_result_and_in_the_log(self):
        self.assertTrue(self.real(self.other), self.log)
        found = self.load(self.result)
        report.rows(found)
        counted = {n: x[self.NAME] for n, x in found["inputs"].items() if self.NAME in x}
        side = self.grids[0][2]
        self.assertEqual(counted, {"input_4": side**2 - 3})
        told = f"canopy file: {side**2 - 3} of {side**2} cells are equal to the image service"
        self.assertEqual(sum(told in x for x in self.log), 1)
        # Not one more request than the four inputs need.
        self.assertEqual(self.asked, self.grids[:4])

    def test_the_moved_grids_are_not_compared(self):
        """The file is on the frozen grid, and so is the answer that it is compared with."""

        def service(*size):
            found = self.canopy(*size)
            found[0][0] += self.asked[-1] != self.grids[0]
            return found

        with mock.patch.object(run, "canopy", service):
            self.assertTrue(self.real(lambda _: (self.canopy(*self.size()), 0)))
        side = self.grids[0][2]
        self.assertEqual(self.load(self.result)["inputs"]["input_4"][self.NAME], side**2)

    def test_it_stays_when_the_input_itself_breaks(self):
        self.breaks["input_4"] = lambda: sys.exit("exit code 1")
        self.assertFalse(self.real(self.other))
        self.assertIn(self.NAME, self.load(self.result)["inputs"]["input_4"])

    def test_without_one_of_the_two_there_is_no_count(self):
        def fails(_):
            raise SystemExit("another edition or year")

        self.assertFalse(self.real(fails))
        self.assertNotIn(self.NAME, self.result.read_text())
        self.breaks["input_0"] = lambda: sys.exit("exit code 1")
        self.assertFalse(self.real(self.other))
        self.assertNotIn(self.NAME, self.result.read_text())

    def test_the_repair_of_the_file_needs_two_inputs_only(self):
        """As the docs say: with the others taken out of self_check.json."""
        two = {name: INPUTS[name] for name in ("input_0", "input_4")}
        with mock.patch.dict(self_check.SETUP, inputs=two):
            self.assertTrue(self.hill(), self.log)
            self.assertTrue(self.real(self.other), self.log)
        inputs = self.load(self.result)["inputs"]
        self.assertEqual(list(inputs), ["input_0", "input_4"])
        self.assertIn("equal", inputs["input_4"])


class WhatStaysWhenItBreaks(Stage):
    def stop(self):
        raise SystemExit("exit code 1")

    def test_a_later_input_breaks(self):
        """Also while it runs, the counts of the inputs before it are in the file."""
        seen = []

        def breaks():
            seen.append(self.load(self.result)["inputs"])
            self.stop()

        self.breaks["input_2"] = breaks
        self.assertFalse(self.real())
        (during,) = seen
        self.assertIn("equal", during["input_1"])
        self.assertIn("more_than_minutes", during["input_2"])
        found = self.load(self.result)
        self.assertIs(found["finished"], False)
        finished = {name: one["finished"] for name, one in found["inputs"].items()}
        self.assertEqual(finished, {name: name != "input_2" for name in INPUTS})
        self.assertIn("minutes", found["inputs"]["input_2"])
        self.assertNotIn("equal", found["inputs"]["input_2"])
        report.rows(found)

    def test_without_the_first_one_nothing_else_starts(self):
        self.breaks["input_0"] = self.stop
        self.assertFalse(self.real())
        self.assertEqual(len(self.grids), 1)
        self.assertFalse(any(x["finished"] for x in self.load(self.result)["inputs"].values()))

    def test_a_canopy_file_that_fails_stops_its_own_input_only(self):
        def canopy(_):
            raise SystemExit("too slow")

        self.assertFalse(self.real(canopy))
        inputs = self.load(self.result)["inputs"]
        self.assertEqual([n for n, x in inputs.items() if not x["finished"]], ["input_4"])
        self.assertIn("too slow", "\n".join(self.log))

    def test_an_input_that_does_not_fit_is_not_started(self):
        left = iter([100, 100, 100, 1.2, 1.2, 1.2, 1.2])

        def measured(what, code, work, one, save):
            work.mkdir(parents=True)
            one.update(minutes=1.0, peak_memory_mib=5)
            return what(code, work)

        with (
            mock.patch.object(run, "measured", measured),
            mock.patch.object(self.limits, "left", lambda: next(left)),
        ):
            self.assertFalse(self.real())
        self.assertEqual(len(self.grids), 3)
        self.assertIn("input_3: not started. 1 minutes are left.", self.log)

    def test_too_much_memory(self):
        with mock.patch.object(Measured, "peak", 8193.0):
            self.assertFalse(self.real())
        one = self.load(self.result)["inputs"]["input_0"]
        self.assertEqual(one["peak_memory_mib"], 8193)
        self.assertIs(one["finished"], False)
        self.assertNotIn("cells", one)
        self.assertIn("more memory than 8192 MiB", "\n".join(self.log))

    def test_the_limits_end_the_running_program(self):
        for minutes, peak, why in ((1, 9000.0, "more memory"), (0, 1.0, "the time"), (1, 1.0, "")):
            limits = self_check.Limits(minutes, 8192)
            limits.measure = Measured
            with (
                self.subTest(why),
                mock.patch.object(self_check, "end_children") as end,
                mock.patch.object(Measured, "peak", peak),
            ):
                limits.look()
                end.assert_not_called()  # nothing runs yet
                memory = limits.watched(None)
                limits.look()
                self.assertEqual(end.called, bool(why))
                self.assertTrue(limits.why.startswith(why))
                end.reset_mock()
                memory.over.set()
                limits.look()
                end.assert_not_called()


class NoPublicMap(unittest.TestCase):
    """This stage can not read the public map."""

    def test_each_function_that_reads_it_is_known(self):
        """All functions of run.py that name the map, and all that call one of them."""
        tree = ast.parse((TOOL / "run.py").read_text())
        names = {}
        for one in tree.body:
            if isinstance(one, ast.FunctionDef):
                inside = list(ast.walk(one))
                names[one.name] = {x.id for x in inside if isinstance(x, ast.Name)}
                if any(isinstance(x, ast.Constant) and x.value == "public_map" for x in inside):
                    names[one.name].add("public_map")
        found = {"public_map"}
        while more := {name for name, used in names.items() if used & found} - found:
            found |= more
        self.assertIn("full_square", found)
        self.assertLessEqual(found - {"public_map", "main"}, set(self_check.READERS))
        # main of run.py is a program of its own, and nothing of stage 4 starts it.
        self.assertNotIn("run.main", (TOOL / "self_check.py").read_text())

    def test_no_reader_works_and_no_address_of_it_opens(self):
        before = copy.deepcopy(run.FROZEN)
        tiles = before["data"]["public_map"]["tiles"]
        kept = {name: getattr(run, name) for name in (*self_check.READERS, "opened")}
        with mock.patch.object(run, "opened") as opened:
            with self_check.no_public_map():
                self.assertNotIn(tiles, json.dumps(run.FROZEN))
                for name in self_check.READERS:
                    with self.subTest(name), self.assertRaisesRegex(SystemExit, "public map"):
                        getattr(run, name)("v3", Path("x"))
                for address in (tiles + "/v3/14/1/1.png", "https://example.org/", "file:///x"):
                    with self.subTest(address), self.assertRaisesRegex(SystemExit, "address"):
                        run.get(address)
            opened.assert_not_called()
        self.assertEqual(run.FROZEN, before)
        self.assertEqual({name: getattr(run, name) for name in kept}, kept)

    def test_the_sources_of_the_input_open(self):
        with mock.patch.object(run, "say"), mock.patch.object(run, "opened") as opened:
            opened.return_value.__enter__.return_value.read.return_value = b"1"
            with self_check.no_public_map():
                self_check.sources()
        hosts = [x.args[0].split("/")[2] for x in opened.call_args_list]
        data = run.FROZEN["data"]
        expected = (data["dem_v3"]["base"], data["canopy"]["service"], FILE["address"])
        self.assertEqual(hosts, [x.split("/")[2] for x in expected])

    def test_the_program_runs_only_behind_it(self):
        """Both steps, from the command line on."""
        for step, name in (("self", "real_square"), ("self_hill", "hill")):

            def seen(*_):
                self.assertNotIn("public_map", run.FROZEN["data"])
                self.assertIs(run.public, self_check.never)
                return True

            words = ["x", "--code", "a", "--work", "b", "--stage", step]
            with (
                self.subTest(step),
                mock.patch.object(sys, "argv", words),
                mock.patch.multiple(run, say=mock.DEFAULT, same_programs=mock.DEFAULT),
                mock.patch.object(self_check, "sources"),
                mock.patch.object(self_check, name, side_effect=seen) as stage,
            ):
                self.assertEqual(self_check.main(), 0)
                stage.assert_called_once()
                stage.side_effect = None
                stage.return_value = False
                self.assertEqual(self_check.main(), 1)


class Inputs(unittest.TestCase):
    def test_each_input_has_its_source(self):
        self.assertEqual(list(INPUTS), [f"input_{n}" for n in range(5)])
        for one in INPUTS.values():
            self.assertTrue(one["what"] and one["source"])
        first = INPUTS[self_check.FIRST]
        self.assertTrue(self_check.as_first(first))
        self.assertEqual(first["canopy"], "service")

    def test_they_fit_the_frozen_values(self):
        cell = run.FROZEN["v3"]["cell_m"]
        west, north, _ = run.grid(run.FROZEN["square"], cell, run.FROZEN["v3"]["buffer_m"])
        self.assertEqual((west % cell, north % cell), (0, 20))
        one = INPUTS["input_1"]
        self.assertEqual(((west + one["east_m"]) % cell, (north + one["north_m"]) % cell), (0, 0))
        for name in ("input_2", "input_3"):
            self.assertEqual(abs(INPUTS[name]["east_m"]), cell / 2)
            self.assertEqual(abs(INPUTS[name]["north_m"]), cell / 2)
        limits = self_check.SETUP["limits"]
        self.assertEqual(limits["memory_mib"], run.FROZEN["pass"]["memory_limit_mib"])

    def test_counts(self):
        found = self_check.counts([1, 2, 3, 4, 2], [1, 1, 4, 4, 1])
        self.assertEqual(found, {"cells": 5, "equal": 2, "easier": 2, "harder": 1})
        with self.assertRaises(ValueError):
            self_check.counts([1], [1, 2])

    def test_a_cell_without_a_value(self):
        west, north, side = run.grid(run.FROZEN["square"], *self_check.size())
        rows = [[1] * side for _ in range(3)]
        rows[1][2] = 3
        at = [(west + 75, north - 45)]
        self.assertEqual(self_check.map_of(rows, 0, at), [3])
        for empty in (0, run.NO_VALUE):
            rows[1][2] = empty
            with self.subTest(empty), self.assertRaisesRegex(SystemExit, "no value"):
                self_check.map_of(rows, 0, at)

    def test_the_sum_of_the_frozen_canopy_is_asked_on_its_own_grid(self):
        square = run.FROZEN["square"]
        for name, one in INPUTS.items():
            with (
                self.subTest(name),
                mock.patch.object(run, "say"),
                mock.patch.object(run, "same_input") as same,
                self_check.input_of(one, square, None),
            ):
                run.same_input("canopy of 30 m", b"1")
                self.assertEqual(same.called, name in ("input_0", "input_4"))
                same.reset_mock()
                run.same_input("dem_v3", b"1")
                same.assert_called_once()


class CanopyFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "canopy"
        self.log = []
        self.enterContext(mock.patch.object(run, "say", self.log.append))
        self.rasterio = mock.MagicMock()
        self.raster = self.rasterio.open.return_value.__enter__.return_value
        self.raster.transform = mock.Mock(a=30.0, e=-30.0)
        self.raster.width, self.raster.height, self.raster.crs = 900, 800, "EPSG:5070"
        modules = {"numpy": mock.Mock(where=where), "rasterio": self.rasterio}
        self.enterContext(mock.patch.dict(sys.modules, modules))
        # The container of bin/image-test has nearly no room.
        room = mock.Mock(free=2**40)
        self.enterContext(mock.patch.object(self_check.shutil, "disk_usage", return_value=room))

    def packed(self, name="nlcd_tcc_conus_wgs84_v2025-6_20210101_20211231.tif"):
        body = io.BytesIO()
        with zipfile.ZipFile(body, "w") as file:
            file.writestr(name, b"the cells")
            file.writestr("about.xml", b"x")
        return body.getvalue()

    def read(self, body, values=((0, 40), (255, run.NO_VALUE))):
        def onto(source, _target, _kind, way):
            self.assertEqual(source.read_bytes(), b"the cells")
            self.assertEqual(way, "nearest")
            return Values(values)

        with (
            mock.patch.object(run, "opened", lambda _: io.BytesIO(body)),
            mock.patch.object(self_check, "onto", onto),
        ):
            return self_check.canopy_file(self.folder)

    def test_it_is_read_and_goes_away(self):
        values, missing = self.read(self.packed())
        self.assertEqual((values.rows, missing), ([[0, 40], [0, 0]], 2))
        self.assertIn("2 cells without a value", self.log[-1])
        self.assertFalse(self.folder.exists())
        self.assertRegex(self.log[0], r"canopy file: \d+ bytes, its sum is [0-9a-f]{64}$")

    def test_what_stops_it(self):
        good = self.packed()
        for said, body, more in (
            (
                "another edition",
                self.packed("nlcd_tcc_conus_wgs84_v2025-6_20220101_20221231.tif"),
                {},
            ),
            ("no tree", good, {"values": ((0, 255),)}),
        ):
            with self.subTest(said), self.assertRaisesRegex(SystemExit, said):
                self.read(body, **more)
            self.assertFalse(self.folder.exists(), "the file stays on the disk")
        with self.assertRaises(zipfile.BadZipFile):
            self.read(good.replace(b"the cells", b"The cells"))
        self.assertFalse(self.folder.exists(), "the file stays on the disk")

    def test_the_form_is_told_before_the_check(self):
        """Also of a file that is not the expected one, and that fails."""
        name = "another/Canopy 2021\n::error::##[error]<b>" + "x" * 300 + ".tif"
        self.raster.transform = mock.Mock(a=0.00027, e=-0.00027)
        self.raster.crs = 'GEOGCS["a\nb"]' + "y" * 900
        with self.assertRaisesRegex(SystemExit, "another edition or year"):
            self.read(self.packed(name))
        text = "\n".join(self.log)
        self.assertIn("2 entries, 1 of them .tif", text)
        self.assertIn("another?Canopy 2021?::error::??[error]?b?xxx", text)
        self.assertIn("9 bytes, cells of 0.00027 x 0.00027, 900 x 800 cells", text)
        self.assertIn("projection GEOGCS[?a?b?]yyy", text)
        for line in self.log:
            self.assertTrue(line.startswith("canopy file: "))
            self.assertNotIn("\n", line)
            self.assertLess(len(line), 700)
            self.assertNotRegex(line, "x{121}|y{401}")

    def test_a_form_that_nobody_can_read_is_told_too(self):
        """No .tif at all, and an entry that is no raster. The good file still goes on."""
        self.rasterio.open.side_effect = OSError("its own words")
        with self.assertRaisesRegex(SystemExit, "another edition or year"):
            self.read(self.packed("canopy.img"))
        text = "\n".join(self.log)
        self.assertIn("2 entries, 0 of them .tif", text)
        self.assertIn("canopy.img, 9 bytes, no raster that can be read (OSError)", text)
        self.assertNotIn("its own words", text)
        self.assertEqual(self.read(self.packed())[1], 2)

    def test_a_slow_server_does_not_pass_the_limit(self):
        """It sends byte by byte, so a full part would take far longer than the limit."""
        sent, over = [], threading.Event()

        class Slow(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                with contextlib.suppress(OSError):
                    while len(sent) < 100 and not over.wait(0.03):
                        self.wfile.write(b"x")
                        sent.append(1)

            def log_message(self, *_):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(over.set)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        with self.assertRaisesRegex(SystemExit, "too large, or too slow"):
            self_check.download(address, self.folder.parent / "a", 1000, 0.2 / 60)
        self.assertLess(len(sent), 100, "it waited for the end of the server")

    def test_too_large_too_slow_or_no_room(self):
        where_to = self.folder.parent / "a"
        with mock.patch.object(run, "opened", lambda _: io.BytesIO(b"12345")):
            self_check.download("x", where_to, 5, 1)
            for most, minutes in ((4, 1), (5, -1)):
                with self.subTest(most), self.assertRaisesRegex(SystemExit, "too large, or too"):
                    self_check.download("x", where_to, most, minutes)
        free = mock.Mock(free=2**30)
        with (
            mock.patch.object(self_check.shutil, "disk_usage", return_value=free),
            self.assertRaisesRegex(SystemExit, "no room"),
        ):
            self.read(self.packed())


if __name__ == "__main__":
    unittest.main()
