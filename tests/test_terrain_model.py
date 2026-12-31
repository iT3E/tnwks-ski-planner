"""The check of the terrain model (tools/terrain_model). No package, no network."""

import configparser
import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

TOOL = Path(__file__).resolve().parent.parent / "tools" / "terrain_model"
sys.path.insert(0, str(TOOL))

import compare
import gate
import made_up
import report
import run
import trial


def scripts_can_run() -> bool:
    """False in the container of bin/image-test: its /tmp runs no program."""
    if not (shutil.which("bash") and shutil.which("timeout")):
        return False
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "a")
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        try:
            return subprocess.run([str(path)], check=False).returncode == 0
        except OSError:
            return False


COUNTS = {"release_cells": 8000, "least_release_cells": 8000, "chunks": 160, "processes": 4}


class Compare(unittest.TestCase):
    def test_the_legend(self):
        self.assertEqual(compare.code_of((0x2E, 0x9E, 0x3E, 255)), 1)
        self.assertEqual(compare.code_of((0xCC, 0x2B, 0x8F, 255)), 4)
        self.assertEqual(compare.code_of((9, 9, 9, 0)), compare.CLEAR)
        self.assertEqual(compare.code_of((0x2E, 0x9E, 0x3F, 255)), compare.UNREADABLE)

    def test_the_counts(self):
        found = compare.summary([1, 2, 3, None, 1, 4], [1, 3, 2, 0, -1, 4], 0.5)
        expected = {"cells": 6, "equal": 3, "ours_easier": 1, "ours_harder": 1}
        expected |= {"public_unreadable": 1, "share_equal": 0.5, "pass": True}
        self.assertEqual(found, expected)
        self.assertFalse(compare.summary([1, 2, 3], [1, 2, 2], 0.95)["pass"])
        self.assertFalse(compare.summary([], [], 0.95)["pass"])

    def test_a_share_just_below_the_bar_does_not_pass(self):
        ours = [1] * 100000
        self.assertTrue(compare.summary(ours, [1] * 95000 + [2] * 5000, 0.95)["pass"])
        self.assertFalse(compare.summary(ours, [1] * 94999 + [2] * 5001, 0.95)["pass"])

    def test_the_verdict(self):
        good, bad = {"pass": True}, {"pass": False}
        for versions, peak, expected in (
            ({"v2": good, "v3": good}, 8191, True),
            ({"v2": good, "v3": good}, 8192, False),
            ({"v2": good, "v3": good}, 0, False),
            ({"v2": good, "v3": bad}, 100, False),
            ({"v3": good}, 100, False),
        ):
            self.assertIs(compare.verdict(versions, peak, 8192)["pass"], expected)


class Run(unittest.TestCase):
    SQUARE = run.FROZEN["square"]

    def test_the_grids(self):
        self.assertEqual(run.grid(self.SQUARE, 10, 2000), (595000, 5032000, 1400))
        self.assertEqual(run.grid(self.SQUARE, 30, 5000), (591990, 5035010, 668))
        self.assertEqual(len(run.inside(self.SQUARE, 10, 2000)), 1000**2)
        cells = run.inside(self.SQUARE, 30, 5000)
        self.assertIn(len(cells), (333**2, 333 * 334, 334**2))
        for _, _, x, y in cells:
            self.assertTrue(597000 < x < 607000 and 5020000 < y < 5030000)

    def test_the_forest_goes_from_0_to_1(self):
        self.assertEqual([run.canopy_share(p) for p in (0, 50, 100)], [0, 0.5, 1])
        self.assertEqual([run.canopy_share(p) for p in (-1, 101, 254, 255)], [0, 0, 0, 0])

    def test_a_pixel_of_the_web_map(self):
        self.assertEqual(run.pixel(-180, 85.0511287, 1), (0, 0, 0, 0))
        self.assertEqual(run.pixel(0, 0, 1), (1, 1, 0, 0))
        self.assertEqual(run.pixel(-122.9, 47.04, 8)[:2], (40, 90))

    def test_only_the_paths_of_the_settings_change(self):
        text = "[General]\naoi_path = ./a.shp\nworking_dir = x\nkeep = 1\n[Input]\ndem_path = y\n"
        text += "forest_canopy_path = z\n[PRA]\nsieve_filter_m2 = 1000\n"
        with tempfile.TemporaryDirectory() as folder:
            path = run.settings_v3(text, Path(folder), Path("/d.tif"), Path("/c.tif"))
            after = configparser.ConfigParser()
            after.read(path)
        before = configparser.ConfigParser()
        before.read_string(text)
        changed = {k for part in before for k in before[part] if before[part][k] != after[part][k]}
        self.assertEqual(changed, {"aoi_path", "working_dir", "dem_path", "forest_canopy_path"})

    def test_the_document_names_the_frozen_versions(self):
        frozen = run.FROZEN
        self.assertEqual(frozen["pass"], {"min_share_equal": 0.95, "memory_limit_mib": 8192})
        text = (TOOL.parent.parent / "docs" / "terrain-model.md").read_text()
        for part in ("v2", "v3"):
            self.assertRegex(frozen["code"][part]["commit"], "^[0-9a-f]{40}$")
            self.assertIn(frozen["code"][part]["commit"], text)
        for part in frozen["data"].values():
            self.assertTrue(part["license"])


class Trial(unittest.TestCase):
    SIDES: ClassVar = {"v2": (600, 1400), "v3": (401, 668)}
    SMALL: ClassVar = {
        "v2": {"minutes": 5.0, "classes_minutes": 0.1, "peak_memory_mib": 2000},
        "v3": {"minutes": 4.0, "peak_memory_mib": 2500, "release_cells": 8000, "chunks": 160},
    }

    def changed(self, version, **values):
        found = copy.deepcopy(self.SMALL)
        found[version].update(values)
        return found

    def test_the_tile_is_in_the_square_and_the_settings_stay(self):
        full = run.FROZEN["square"]
        small = trial.tile(full)
        self.assertEqual((small["west"], small["south"], small["size_m"]), (601000, 5024000, 2000))
        self.assertEqual(small["crs"], full["crs"])
        self.assertEqual(full["size_m"], 10000)
        for version, sides in self.SIDES.items():
            asked = run.FROZEN[version]["cell_m"], run.FROZEN[version]["buffer_m"]
            self.assertEqual(tuple(run.grid(x, *asked)[2] for x in (small, full)), sides)

    def test_the_tiles_and_chunks_of_the_flow(self):
        self.assertEqual(trial.flow_tiles(401), [401**2])
        self.assertEqual(trial.flow_tiles(500), [500**2])
        self.assertEqual(len(trial.flow_tiles(668)), 9)
        self.assertEqual(sum(trial.flow_tiles(668)), (500 + 500 + 468) ** 2)
        counts = [trial.chunks(n) for n in (0, 3, 100, 8000, 10**6)]
        self.assertEqual(counts, [1, 3, 4, 160, 500])

    def test_the_log_gives_the_counts_and_nothing_else(self):
        said = "12:00 Number of release cells: 900\nused Cores/Processes/Chunks: 4/4/18\n"
        said += "Number of release cells: 1200\nCores/Processes/Chunks: 4/4/24\nclass 4 at 45.1"
        expected = {"release_cells": 1200, "least_release_cells": 900}
        expected |= {"chunks": 24, "processes": 4}
        self.assertEqual(trial.flow_counts(said), expected)
        self.assertEqual(trial.flow_counts("nothing"), {})
        trial.fault_v3(expected, 4)

    def test_version_3_uses_all_cores_and_has_start_cells(self):
        zero = {**COUNTS, "release_cells": 0}
        for counts, words in (
            ({}, "no counts"),
            (zero, "no start cell"),
            ({**COUNTS, "processes": 2}, "all cores"),
        ):
            with self.subTest(words), self.assertRaisesRegex(SystemExit, words):
                trial.fault_v3(counts, run.CORES)

    def test_the_pinned_program_gets_a_process_for_each_core(self):
        """AvaFrame: floor(multiprocessing.cpu_count() * 0.5), at most the cores."""
        say = "print(multiprocessing.cpu_count(), os.cpu_count(), psutil.cpu_count(logical=False))"
        head = run.RUN_V3.split("sys.path.insert")[0]
        empty = "import sys, types\nsys.modules['psutil'] = types.ModuleType('psutil')\n"
        words = [sys.executable, "-c", empty + head + say]
        said = subprocess.run(words, capture_output=True, text=True, check=True).stdout
        self.assertEqual(said.split(), ["8", "4", "4"])
        self.assertEqual(math.floor(8 * 0.5), run.CORES)
        # Version 2.0 starts as many as it is told.
        self.assertNotIn("8", run.CORES_SET)
        self.assertNotIn("cpu_count = lambda: 8", run.FLOW_V2)

    def test_more_processes_do_not_change_the_chunks(self):
        """calculateMultiProcessingOptions at the frozen version."""

        def chunks(cells, processes):
            if cells <= processes:
                return max(cells, 1)
            return min(max(processes, int(cells / 50)), 500)

        for cells in [*range(trial.SAME_CHUNKS_FROM, 3000), 10**4, 10**5, 10**6]:
            self.assertEqual(chunks(cells, 2), chunks(cells, 4))
            self.assertEqual(chunks(cells, 4), trial.chunks(cells))
        self.assertNotEqual(chunks(150, 2), chunks(150, 4))

    def test_a_small_need_passes_and_each_limit_stops(self):
        self.assertTrue(trial.verdict(self.SMALL, self.SIDES, 8192)["pass"])
        for version, values in (
            ("v3", {"minutes": 40.0}),
            ("v2", {"minutes": 60.0}),
            ("v2", {"peak_memory_mib": 12000}),
            ("v3", {"peak_memory_mib": 12000}),
        ):
            with self.subTest(version=version, values=values):
                found = trial.verdict(self.changed(version, **values), self.SIDES, 8192)
                self.assertFalse(found["pass"])

    def test_more_in_the_trial_never_needs_less(self):
        before = trial.full_square(self.SMALL, self.SIDES)
        for version, name in (
            ("v2", "minutes"),
            ("v3", "minutes"),
            ("v2", "peak_memory_mib"),
            ("v3", "peak_memory_mib"),
        ):
            more = self.changed(version, **{name: self.SMALL[version][name] * 3})
            after = trial.full_square(more, self.SIDES)
            self.assertTrue(all(after[k] >= before[k] for k in before), (version, name))

    def test_a_trial_without_a_count_is_a_fault(self):
        found = copy.deepcopy(self.SMALL)
        del found["v3"]["release_cells"]
        with self.assertRaises(KeyError):
            trial.verdict(found, self.SIDES, 8192)

    def test_the_new_estimate_by_hand(self):
        """Ground outside the trial counts twice: 1 + 2 x (area ratio - 1)."""
        v2 = 1 + 2 * (1400**2 / 600**2 - 1)
        v3 = 1 + 2 * (668**2 / 401**2 - 1)
        self.assertAlmostEqual(trial.more_work(600, 1400), v2)
        chunks = (4 * 9 + 8000 * v3 / 50) / 160  # more than the start cells here
        by_hand = 4.9 * v2 + 0.1 * v2 * 1400**2 / 600**2
        by_hand += 4.0 * chunks * 500**2 / 401**2 + 16
        self.assertAlmostEqual(trial.new_minutes(self.SMALL, self.SIDES), by_hand)
        # Many start cells: the trial has 500 chunks, and the 9 tiles at most 4500.
        many = self.changed("v3", release_cells=10**6, chunks=500)
        more = trial.new_minutes(many, self.SIDES) - trial.new_minutes(self.SMALL, self.SIDES)
        self.assertAlmostEqual(more, 4.0 * (9 - chunks) * 500**2 / 401**2)

    def test_the_old_estimate_stays_as_it_was(self):
        old = 5.0 * 1400**2 / 600**2 + 4.0 * (500 + 500 + 468) ** 2 / 401**2
        self.assertAlmostEqual(trial.old_minutes(self.SMALL, self.SIDES), old)

    def test_each_start_cell_is_in_one_flow_tile(self):
        """What a tile keeps, as splitAndMerge.py blanks its edges."""
        size, edge = trial.FLOW_TILE_CELLS, trial.FLOW_OVERLAP_CELLS
        for side in (401, 500, 501, 668, 901):
            starts = [0]
            while starts[-1] + size < side:
                starts.append(starts[-1] + size - 2 * edge)
            kept = []
            for n, start in enumerate(starts):
                end = min(start + size, side)
                first = start + (edge if n else 0)
                kept += range(first, end - (edge if n < len(starts) - 1 else 0))
            self.assertEqual(kept, list(range(side)))
            self.assertEqual(len(starts) ** 2, len(trial.flow_tiles(side)))

    def test_the_new_estimate_decides(self):
        limits = trial.MOST_MINUTES, trial.MOST_MEMORY_MIB, run.FROZEN["pass"]["min_share_equal"]
        self.assertEqual(limits, (300, 12288, 0.95))
        slow = self.changed("v3", minutes=19.2)
        found = trial.verdict(slow, self.SIDES, 8192)
        need = found["full_square"]
        self.assertEqual(need["minutes"], need["minutes_new_estimate"])
        self.assertLess(need["minutes_new_estimate"], need["minutes_old_estimate"])
        report.rows({"finished": True, "frozen_version": "1", "stage": 2, **found})
        # The old one never stands in for it.
        del slow["v2"]["classes_minutes"]
        with self.assertRaisesRegex(SystemExit, "version 2.0"):
            trial.verdict(slow, self.SIDES, 8192)
        # The new one also decides when it is the higher one.
        patches = self.changed("v2", minutes=10.0, classes_minutes=5.0)
        found = trial.verdict(patches, self.SIDES, 8192)
        self.assertLess(found["full_square"]["minutes_old_estimate"], 300)
        self.assertGreater(found["full_square"]["minutes"], 300)
        self.assertIs(found["pass"], False)

    def test_the_trial_reads_no_public_map(self):
        def version_3(code, work):
            run.FLOW.update(COUNTS)
            return work

        def version_2(code, work):
            run.FLOW.update(release_cells=9000, classes_minutes=0.1)
            return work

        before = copy.deepcopy(run.FROZEN)
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(run, "classes"),
            mock.patch.object(run, "run_v3", version_3),
            mock.patch.object(run, "run_v2", version_2),
            mock.patch.object(run, "say"),
            mock.patch.object(run, "public", side_effect=AssertionError),
            mock.patch.object(run, "check", side_effect=AssertionError),
            mock.patch.object(run, "Memory"),
        ):
            run.Memory.return_value.peak_mib = 1500.0
            found = run.small_tile(Path(folder), Path(folder))
        self.assertEqual(run.FROZEN, before)
        self.assertEqual(found["stage"], 2)
        self.assertTrue(found["pass"])
        report.rows({"frozen_version": "1", "finished": True, **found})

    def test_a_fault_shows_the_place_and_not_the_words(self):
        said = 'Traceback:\n  File "/work/code/v3/a/b.py", line 7, in f\n    x()\n'
        hidden = trial.fault(said + "ValueError: class 4 at 45.1, -121.7\n")
        self.assertEqual(hidden, "b.py, line 7\nValueError")
        shown = trial.fault(said + "ModuleNotFoundError: No module named 'x'\n")
        self.assertIn("No module named 'x'", shown)
        self.assertEqual(trial.fault("class 4 at 45.1"), "a fault without a name")

    def test_a_child_that_fails_does_not_show_its_output(self):
        with self.assertRaises(SystemExit) as caught:
            run.child("print('class 4'); raise ValueError('class 4')", TOOL)
        self.assertNotIn("class", str(caught.exception))
        self.assertIn("ValueError", str(caught.exception))

    def test_a_kill_for_memory_is_seen(self):
        self.assertEqual(run.killed("low 0\noom 2\noom_kill 1\noom_group_kill 0\n"), 1)
        self.assertEqual(run.killed("oom 2\noom_kill 0\n"), 0)


def record(**changes) -> dict:
    """The record that version 3.0 writes at the end of a run, at the frozen commit."""
    runout = {"status": "success", "scenario": "x", "res_dir": "/w"}
    runout |= dict.fromkeys(trial.RUNOUT_FILES, "/w/a.tif")
    outputs = {
        "ates_raster": "/w/ATES/ATES_classification.tif",
        "pra": {x: {"pra_sieve": "/w/b.tif"} for x in trial.SCENARIOS},
        "runout": {x: dict(runout) for x in trial.SCENARIOS},
    }
    return {"status": "completed", "outputs": {**outputs, **changes}}


# What comAutoATES.py does at the frozen commit: it takes _outputs out of the result
# before it returns, and writes it into run_*_manifest.json in the output folder.
STAND_IN_V3 = """
import json, logging, sys
from pathlib import Path
def load_config(path):
    import configparser
    found = configparser.ConfigParser()
    found.read(path)
    return found
def runAutoATES(config=None, config_path=None):
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    folder = Path(config["General"]["working_dir"])
    path = folder / "run_20261231_185129_manifest.json"
    path.write_text(json.dumps({"status": "started"}))
    logging.info("Step 3: Running avalanche runout simulation...")
    logging.info("→ Running extreme runout")
    logging.info("Number of release cells: 8000")
    logging.info("Multiprocessing starts, used Cores/Processes/Chunks: 4/4/160")
    result = {"status": "success", "_outputs": json.loads(Path("outputs.json").read_text())}
    if result["_outputs"] == "exit":
        sys.exit(1)
    if result["_outputs"]["runout"]["extreme"]["status"] == "failed":
        try:
            raise ValueError("class 4 at 45.1")
        except ValueError as error:
            logging.error(f"extreme runout failed: {error}", exc_info=True)
    outputs = result.pop("_outputs", {})
    path.write_text(json.dumps({"status": "completed", "outputs": outputs}))
    return result
"""


class WhatTheModelsLeave(unittest.TestCase):
    """The parts of the two programs that we read, as they are at the frozen commits."""

    def version_3(self, outputs) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(run.FLOW.clear)
        code, work = Path(folder.name, "code"), Path(folder.name, "work")
        package = code / "autoates" / "comAutoATES"
        package.mkdir(parents=True)
        work.mkdir()
        (package / "comAutoATES.py").write_text(STAND_IN_V3, "utf-8")
        (package / "autoATESCfg.ini").write_text("[General]\n[Input]\n")
        (code / "psutil.py").write_text("")
        (code / "outputs.json").write_text(json.dumps(outputs))
        with (
            mock.patch.object(run, "elevation", return_value=work / "a.tif"),
            mock.patch.object(run, "canopy"),
            mock.patch.object(run, "write", return_value=work / "b.tif"),
            mock.patch.object(run, "say"),
        ):
            return run.run_v3(code, work)

    def test_version_3_gives_its_classes(self):
        found = self.version_3(record()["outputs"])
        self.assertEqual(found, Path("/w/ATES/ATES_classification.tif"))
        self.assertEqual(run.FLOW, COUNTS)

    def test_version_3_goes_on_when_one_runout_breaks_and_we_do_not(self):
        runout = record()["outputs"]["runout"]
        runout["extreme"] = {"status": "failed", "scenario": "extreme"}
        with self.assertRaises(SystemExit) as caught:
            self.version_3(record(runout=runout)["outputs"])
        said = str(caught.exception)
        self.assertIn("version 3.0: the runout broke, extreme\n", said)
        self.assertIn("comAutoATES.py, line ", said)
        self.assertTrue(said.endswith("ValueError"))
        self.assertNotIn("class 4", said)

    def test_the_step_of_a_program_that_only_exits(self):
        with self.assertRaises(SystemExit) as caught:
            self.version_3("exit")
        self.assertIn("exit code 1\nstep 3 of 5, runout, extreme\n", str(caught.exception))
        self.assertEqual(trial.step_v3("x - Step 4: Running ATES"), "step 4 of 5, classes")
        self.assertEqual(trial.step_v3("Step 9: class 4"), "")

    def test_a_record_that_is_not_whole(self):
        self.assertEqual(trial.raster_v3(record()), "/w/ATES/ATES_classification.tif")
        whole = record()["outputs"]
        no_file = copy.deepcopy(whole["runout"])
        del no_file["frequent"]["zDelta"]
        cases = (
            ({}, "has no end"),
            ({"status": "started"}, "has no end"),
            ({**record(), "status": "failed"}, "has no end"),
            (record(ates_raster=None), "no classes were made"),
            (record(runout={}, ates_raster=None), "no runout, extreme; no classes were made"),
            (record(runout={"extreme": whole["runout"]["extreme"]}), "no runout, frequent"),
            (record(runout=no_file), "the runout has no result, frequent"),
            (record(pra={"extreme": {"pra_sieve": "x"}}), "no start zones, frequent"),
        )
        for found, words in cases:
            with self.subTest(words), self.assertRaisesRegex(SystemExit, words):
                trial.raster_v3(found)

    SAID = (
        "DEM and Release Layer ok!\nForest Layer ok!\nThere are 9 Bytes of Memory avaiable"
        " and 9 Bytes needed per process. \nMax. Nr. of Processes = 900\n"
        "Number of release pixels:  9\n16 Processes started.\n\rCalculating Startcell: 1 of 9\rCalculation finished\n...\n"
    )

    def counts_2(self, said):
        counts = trial.counts_v2(said, 4)
        trial.fault_v2(said, counts)
        return counts

    def test_the_flow_of_version_2_ends_as_if_all_was_well(self):
        whole = {"release_cells": 9, "parts": 16, "parts_expected": 16}
        self.assertEqual(self.counts_2(self.SAID), whole)
        left_out = self.counts_2(self.SAID.replace("16 Pro", "15 Pro"))
        self.assertEqual(left_out, {**whole, "parts": 15})
        little = self.SAID.replace("= 900", "= 3").replace("16 Pro", "3 Pro")
        self.assertEqual(self.counts_2(little)["parts_expected"], 3)
        gone = ("Calculation finished", "Forest Layer ok!", "Processes started", "pixels:  9")
        for words in gone:
            with self.subTest(words), self.assertRaisesRegex(SystemExit, "version 2.0"):
                self.counts_2(self.SAID.replace(words, ""))

    def test_version_2_without_a_start_cell(self):
        with self.assertRaisesRegex(SystemExit, "no start cell"):
            self.counts_2(self.SAID.replace("pixels:  9", "pixels:  0"))


class Cells:
    """As much of an array as run.classes needs."""

    def __init__(self, *values, shape=None):
        self.values, self.shape = values, shape or (len(values), len(values))

    def __ne__(self, other):
        return Cells(*(x != other for x in self.values), shape=self.shape)

    def __and__(self, other):
        return Cells(*(a and b for a, b in zip(self.values, other.values, strict=True)))

    def any(self):
        return any(self.values)


class FaultsOfARun(unittest.TestCase):
    """What stops a run, without the programs of others."""

    def setUp(self):
        run.FLOW.clear()
        self.addCleanup(run.FLOW.clear)
        self.enterContext(mock.patch.object(run, "say"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_the_start_zones_of_another_place_go_away(self):
        """The commit has a file of start zones. When ours are not made, the flow
        would run with it."""
        code = self.folder / "code"
        (code / "PRA").mkdir(parents=True)
        (code / "PRA" / "PRA_binary.tif").write_text("of another place")
        with (
            mock.patch.dict(sys.modules, numpy=mock.MagicMock(), rasterio=mock.MagicMock()),
            mock.patch.multiple(run, elevation=mock.DEFAULT, canopy=mock.DEFAULT),
            mock.patch.object(run, "write"),
            mock.patch.object(run, "child") as child,
            self.assertRaisesRegex(SystemExit, "no start zones were made"),
        ):
            run.run_v2(code, self.folder / "work")
        self.assertEqual(child.call_count, 1)

    def classes(self, version="v3", away=0.0, side=0, values=(1, 2, -9999), empty=-9999):
        asked = run.FROZEN[version]
        expected = run.grid(run.FROZEN["square"], asked["cell_m"], asked["buffer_m"])[2]
        place = dict.fromkeys("abcdef", 0.0)
        rasterio, transform = mock.MagicMock(), mock.MagicMock()
        transform.from_origin.return_value = mock.Mock(**place)
        file = rasterio.open.return_value.__enter__.return_value
        file.read.return_value = Cells(*values, shape=(expected + side, expected))
        file.nodata, file.transform = empty, mock.Mock(**{**place, "c": away})
        modules = {"rasterio": rasterio, "rasterio.transform": transform}
        with mock.patch.dict(sys.modules, modules):
            return run.classes(version, Path("x"))

    def test_a_result_on_another_grid(self):
        for version in ("v2", "v3"):
            self.classes(version)
            for wrong in ({"away": 10.0}, {"away": -0.01}, {"side": 1}):
                with self.subTest(wrong), self.assertRaisesRegex(SystemExit, "another grid"):
                    self.classes(version, **wrong)

    def test_a_result_with_no_class_at_all(self):
        for values, empty in (((-9999, -9999), -9999), ((0, 0), 0), ((0, -9999), 0)):
            with self.subTest(values), self.assertRaisesRegex(SystemExit, "no class"):
                self.classes(values=values, empty=empty)

    def test_the_counts_of_version_3_in_the_tile(self):
        with mock.patch.object(run, "classes") as classes:
            for few in ({}, {**COUNTS, "least_release_cells": 199}):
                run.FLOW.clear()
                run.FLOW.update(few)
                with self.subTest(few), self.assertRaisesRegex(SystemExit, "too few"):
                    run.counts_of_tile("v3", Path("x"))
            run.FLOW.update(COUNTS)
            self.assertEqual(run.counts_of_tile("v3", Path("x")), {})
            run.FLOW.clear()
            self.assertEqual(run.counts_of_tile("v2", Path("x")), {})
            self.assertEqual(classes.call_count, 4)

    def test_each_version_looks_at_its_counts(self):
        """Without start cells, both stop also when all else went well."""
        done = mock.Mock(stdout=WhatTheModelsLeave.SAID.replace("pixels:  9", "pixels:  0"))
        done.stderr = ""
        code = self.folder / "code"
        (code / "PRA").mkdir(parents=True)

        def child(text, *_):
            if text == run.ZONES_V2:
                (self.folder / "w2" / "model" / "PRA" / "PRA_binary.tif").touch()
            return done

        settings = run.FROZEN["v3"]["settings"].split()[0]
        (code / settings).parent.mkdir(parents=True)
        (code / settings).touch()
        with (
            mock.patch.dict(sys.modules, numpy=mock.MagicMock(), rasterio=mock.MagicMock()),
            mock.patch.multiple(run, elevation=mock.DEFAULT, canopy=mock.DEFAULT),
            mock.patch.multiple(run, write=mock.DEFAULT, settings_v3=mock.DEFAULT),
            mock.patch.object(run, "child", child),
        ):
            with self.assertRaisesRegex(SystemExit, "version 2.0: no start cell"):
                run.run_v2(code, self.folder / "w2")
            self.assertEqual(run.FLOW["release_cells"], 0)
            run.FLOW.update({**COUNTS, "release_cells": 0})
            with self.assertRaisesRegex(SystemExit, "version 3.0: no start cell"):
                run.run_v3(code, self.folder / "w3")

    def test_the_counts_stay_when_a_program_breaks_after_its_flow(self):
        said = "Number of release cells: 900\\nCores/Processes/Chunks: 4/4/18"
        with self.assertRaises(SystemExit):
            run.child(f"import sys; print('{said}'); sys.exit(3)", self.folder)
        self.assertEqual(run.FLOW["release_cells"], 900)

        def breaks(code, work):
            run.FLOW.update(COUNTS)
            raise SystemExit("exit code 1")

        result = self.folder / "r.json"
        with (
            mock.patch.multiple(run, run_v2=breaks, run_v3=breaks),
            mock.patch.object(run, "Memory") as memory,
        ):
            memory.return_value.peak_mib = 9.0
            run.both(self.folder, self.folder / "w", 2, result, lambda *_: {})
        for one in json.loads(result.read_text())["versions"].values():
            self.assertEqual({**one, **COUNTS}, one)
            self.assertIs(one["finished"], False)

    def test_the_public_map_of_the_hill_must_be_read(self):
        good = {"cells": 9, "public_unreadable": 0}
        with mock.patch.object(run, "counts_of_tile") as counts:
            for found in ({**good, "cells": 0}, {**good, "public_unreadable": 1}):
                with (
                    self.subTest(found),
                    mock.patch.object(run, "check", return_value=found),
                    self.assertRaisesRegex(SystemExit, "made-up public map"),
                ):
                    run.counts_of_hill("v2", Path("x"))
            with mock.patch.object(run, "check", return_value=good):
                self.assertEqual(run.counts_of_hill("v2", Path("x")), {})
            self.assertEqual(counts.call_count, 3)


class OneVersionBreaks(unittest.TestCase):
    def ended(self, broken, fault, stage="tile"):
        """main() with one version that breaks: exit code, result and what it says."""

        def works(code, work):
            run.FLOW.update(COUNTS)
            return work

        def breaks(code, work):
            run.step("version x: flow")
            raise fault

        both = {"v2": works, "v3": works, broken: breaks}
        said = []
        share = compare.summary([1, 2], [1, 2], 0.95)
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(run, "run_v3", both["v3"]),
            mock.patch.object(run, "run_v2", both["v2"]),
            mock.patch.object(run, "classes"),
            mock.patch.object(run, "check", return_value=share),
            mock.patch.object(run, "Memory"),
            mock.patch.object(run, "say", said.append),
            mock.patch("builtins.print"),
        ):
            run.Memory.return_value.peak_mib = 1500.0
            result, counts = Path(folder, "r.json"), Path(folder, "c.json")
            words = ["run.py", "--code", folder, "--work", folder + "/w", "--stage", stage]
            with mock.patch.object(sys, "argv", [*words, "--result", str(result)]):
                code = run.main()
            with mock.patch.object(sys, "argv", ["report.py", str(result), str(counts)]):
                self.assertEqual(report.main(), 0)
            return code, json.loads(counts.read_text()), "\n".join(said)

    def test_the_other_one_stays_and_it_is_no_pass(self):
        for stage in ("tile", "full"):
            for broken, other in (("v3", "v2"), ("v2", "v3")):
                for fault in (KeyError("class 4"), SystemExit("exit code 1"), MemoryError()):
                    with self.subTest(stage=stage, broken=broken, fault=type(fault)):
                        code, found, _ = self.ended(broken, fault, stage)
                        self.assertEqual(code, 1)
                        self.assertIs(found["finished"], False)
                        self.assertNotIn("pass", found)
                        self.assertNotIn("full_square", found)
                        self.assertIs(found["versions"][broken]["finished"], False)
                        self.assertNotIn("pass", found["versions"][broken])
                        one = found["versions"][other]
                        self.assertIs(one["finished"], True)
                        self.assertEqual(one["peak_memory_mib"], 1500)
                        self.assertIn("minutes", one)

    def test_a_time_limit_leaves_the_minutes_so_far(self):
        """The container ends with no word. What is in the file then is the result."""
        seen = []

        class Memory:
            peak_mib = 1500.0
            is_whole = True
            over = mock.Mock()
            join = mock.Mock()

            def __init__(self, each_minute):
                self.each_minute = each_minute

            def start(self):
                self.each_minute(41)

        with tempfile.TemporaryDirectory() as folder:
            result, counts = Path(folder, "r.json"), Path(folder, "c.json")

            def version(code, work):
                run.FLOW.update(COUNTS)
                seen.append(json.loads(result.read_text()))
                return work

            with (
                mock.patch.object(run, "run_v3", version),
                mock.patch.object(run, "run_v2", version),
                mock.patch.object(run, "Memory", Memory),
                mock.patch.object(run, "say"),
            ):
                found, finished = run.both(
                    Path(folder), Path(folder, "w"), 2, result, lambda *_: {}
                )
            self.assertTrue(finished)
            self.assertNotIn("more_than_minutes", json.dumps(found))
            first, second = seen
            self.assertEqual(first["versions"]["v3"]["more_than_minutes"], 41)
            self.assertIs(second["finished"], False)
            self.assertNotIn("pass", second)
            self.assertIs(second["versions"]["v3"]["finished"], True)
            self.assertEqual(second["versions"]["v2"], {"finished": False, "more_than_minutes": 41})
            result.write_text(json.dumps(second))
            words = [sys.executable, str(TOOL / "report.py"), str(result), str(counts)]
            said = subprocess.run(words, capture_output=True, text=True, check=True).stdout
            self.assertIn("v2: not finished, more than 41 minutes.", said)
            self.assertIn("no pass and no fail", said)
            self.assertNotIn("v3: not finished", said)

    def test_a_version_is_in_the_result_from_its_start(self):
        seen = []
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(run, "Memory") as memory:
            memory.return_value.peak_mib = 1.0
            run.measured(lambda code, work: work, Path("a"), Path(folder, "w"), {}, seen.append)
        self.assertEqual(seen, [{"more_than_minutes": 0}])

    def test_a_memory_that_nobody_measured_is_no_pass(self):
        """A dead thread, a thread that died in the middle, and a peak of 0."""

        def psutil(rss, children=lambda **_: []):
            found = mock.Mock(Error=OSError)
            found.Process.return_value.children.side_effect = children
            found.Process.return_value.memory_info.return_value.rss = rss
            return found

        def dies(**_):
            raise RuntimeError("x")

        def works(code, work):
            run.FLOW.update(COUNTS)
            return work

        self.addCleanup(run.FLOW.clear)
        for name, fake, events, is_good in (
            ("good", psutil(2**20), "/no/such/file", True),
            ("dead", None, "/no/such/file", False),
            ("dies", psutil(2**20, dies), "/no/such/file", False),
            # It has a peak, and dies when it reads the events of the container.
            ("dies later", psutil(2**20), "/", False),
            ("zero", psutil(0), "/no/such/file", False),
        ):
            with (
                self.subTest(name),
                tempfile.TemporaryDirectory() as folder,
                mock.patch.dict(sys.modules, psutil=fake),
                mock.patch.multiple(run, run_v2=works, run_v3=works, say=mock.DEFAULT),
                mock.patch.object(run, "EVENTS", Path(events)),
                mock.patch.object(run.threading, "excepthook"),
            ):
                found, finished = run.both(Path(folder), Path(folder, "w"), 2, None, lambda *_: {})
                self.assertIs(finished, is_good)
                self.assertIs(found["v2"]["finished"], is_good)

    def test_the_memory_has_all_processes_of_a_pool(self):
        """The child, and the four that it starts, at the same time."""
        psutil = mock.Mock(Error=OSError)
        me = psutil.Process.return_value
        me.memory_info.return_value.rss = 2**20
        one = mock.Mock()
        one.memory_info.return_value.rss = 100 * 2**20
        me.children.side_effect = lambda recursive=False: [one] * (5 if recursive else 1)
        memory = run.Memory()
        memory.over.set()
        with (
            mock.patch.dict(sys.modules, psutil=psutil),
            mock.patch.object(run, "EVENTS", Path("/no/such/file")),
        ):
            memory.run()
        self.assertEqual(memory.peak_mib, 501.0)

    def test_the_memory_thread_tells_each_minute(self):
        times = iter([0, 30, 61, 90, 130, 131, 132])
        told, psutil = [], mock.Mock()
        psutil.Process.return_value.children.return_value = []
        psutil.Process.return_value.memory_info.return_value.rss = 2**20
        memory = run.Memory(told.append)
        memory.over = mock.Mock()
        memory.over.wait.side_effect = [False] * 5 + [True]
        with (
            mock.patch.dict(sys.modules, psutil=psutil),
            mock.patch.object(run.time, "monotonic", lambda: next(times)),
            mock.patch.object(run, "EVENTS", Path("/no/such/file")),
        ):
            memory.run()
        self.assertEqual((told, memory.peak_mib), ([1, 2], 1.0))

    def test_the_log_has_the_version_and_the_step_and_no_value(self):
        said = self.ended("v3", KeyError("class 4 at 45.1"))[2]
        self.assertIn("v3 BROKE. Step: version x: flow\n", said)
        self.assertIn("KeyError", said)
        self.assertNotIn("class 4", said)


class MadeUpHill(unittest.TestCase):
    def test_the_hill_has_what_both_versions_need(self):
        for cell in (10, 30):
            side = (made_up.SIZE_M + 2 * made_up.BUFFER_M) // cell
            hill, trees = made_up.heights(side, cell), made_up.trees(side, cell)
            steep = [0] * side
            for row in range(1, side - 1):
                for col in range(1, side - 1):
                    down = (hill[row - 1][col] - hill[row + 1][col]) / (2 * cell)
                    east = (hill[row][col - 1] - hill[row][col + 1]) / (2 * cell)
                    if math.degrees(math.atan(math.hypot(down, east))) > 35:
                        steep[col] += 1
                        self.assertEqual(trees[row][col], 0)
            # Start zones in each column, of nearly the same size.
            self.assertGreaterEqual(min(steep[1:-1]), 90 // cell)
            self.assertLessEqual(max(steep) - min(steep[1:-1]), 1)
            self.assertGreater(sum(x > 0 for row in trees for x in row), 500)
            self.assertGreater(min(map(min, hill)), 0)

    def test_it_is_far_from_the_real_square_and_changes_no_setting(self):
        before, seen = copy.deepcopy(run.FROZEN), []

        def both(code, work, stage, result, then):
            self.assertTrue(run.NOW["made_up"])
            seen.append(copy.deepcopy(run.FROZEN))
            raise RuntimeError

        with mock.patch.object(run, "both", both), self.assertRaises(RuntimeError):
            run.made_up_hill(Path("a"), Path("b"))
        self.assertEqual(run.FROZEN, before)
        self.assertFalse(run.NOW["made_up"])
        (now,) = seen
        self.assertGreater(before["square"]["west"] - now["square"]["west"], 50000)
        for version in ("v2", "v3"):
            now[version]["buffer_m"] = before[version]["buffer_m"]
        now["square"] = before["square"]
        self.assertEqual(now, before)

    def test_a_check_that_fails_ends_with_1(self):
        with mock.patch.object(run, "say"), mock.patch.object(run, "made_up_hill") as hill:
            with mock.patch.object(run, "sources", side_effect=OSError("x")):
                self.assertEqual(run.quick_check(Path("a"), Path("b")), 1)
            hill.assert_not_called()
            with mock.patch.object(run, "sources"):
                for finished, code in ((True, 0), (False, 1)):
                    hill.return_value = finished
                    self.assertEqual(run.quick_check(Path("a"), Path("b")), code)

    def test_a_check_that_is_cut_leaves_a_file(self):
        """In the hill, and before it. A person then sees where it ended."""
        seen = []
        with tempfile.TemporaryDirectory() as folder:
            result, counts = Path(folder, "r.json"), Path(folder, "c.json")
            read = lambda *_: seen.append(json.loads(result.read_text())) or Path(folder)
            with (
                mock.patch.multiple(run, say=mock.DEFAULT, Memory=mock.DEFAULT) as fakes,
                mock.patch.multiple(run, sources=read, run_v2=read, run_v3=read),
                mock.patch.object(run, "counts_of_hill", return_value={}),
            ):
                fakes["Memory"].return_value.peak_mib = 9.0
                self.assertEqual(run.quick_check(Path(folder), Path(folder, "w"), result), 0)
            # Also after a check that has passed, the file is no pass of the tile.
            for found in (*seen, json.loads(result.read_text())):
                self.assertIs(found["finished"], False)
                self.assertIs(found["made_up_hill"], True)
                self.assertNotIn("pass", found)
            self.assertEqual([len(x["versions"]) for x in seen], [0, 1, 2])
            words = [sys.executable, str(TOOL / "report.py"), str(result), str(counts)]
            said = subprocess.run(words, capture_output=True, text=True, check=True).stdout
            self.assertIn("in the quick check", said)


class Report(unittest.TestCase):
    def test_the_full_result_has_counts_only(self):
        one = compare.summary([1, 2, None], [1, 2, 0], 0.95)
        one = {**one, "no_value_of_ours": 1, "public_tiles_missing": 0, "minutes": 1.5}
        found = compare.verdict({"v2": one, "v3": one}, 5000, 8192)
        rows = dict(report.rows({"stage": 3, "frozen_version": "1", "finished": True, **found}))
        self.assertEqual(rows["versions.v2.share_equal"], "1.0")

    def test_all_else_stops_the_report(self):
        for bad in ({"class": 3}, {"cells": "3"}, {"cells": [1]}, {"v2": {"place": 1}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                report.rows(bad)
        with self.assertRaises(ValueError):
            report.rows({"frozen_version": "class 3"})

    def test_no_result_is_no_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            words = [sys.executable, str(TOOL / "report.py"), folder + "/a", folder + "/b"]
            done = subprocess.run(words, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 1)
            self.assertIn("no pass and no fail", done.stdout)
            self.assertFalse(Path(folder, "b").exists())


class Gate(unittest.TestCase):
    MAIN = "refs/heads/main"
    GOOD: ClassVar = {
        "path": gate.WORKFLOW,
        "head_branch": "main",
        "event": "workflow_dispatch",
        "display_title": "Terrain check, stage 2",
        "conclusion": "success",
    }

    def test_the_inputs(self):
        for stage, number in (("1", ""), ("2", ""), ("3", "12345678901")):
            self.assertIsNone(gate.refusal(self.MAIN, stage, number))
        for ref, stage, number in (
            ("refs/heads/agent/x", "1", ""),
            (self.MAIN, "3", ""),
            (self.MAIN, "3", "yes"),
            (self.MAIN, "3", "123/../456789"),
            (self.MAIN, "2", "12345678901"),
            (self.MAIN, "4", ""),
        ):
            with self.subTest(ref=ref, stage=stage, number=number):
                self.assertTrue(gate.refusal(ref, stage, number))

    def test_only_a_stage_2_that_passed_with_the_same_files(self):
        self.assertIsNone(gate.refusal_of_run(self.GOOD, True))
        self.assertTrue(gate.refusal_of_run(self.GOOD, False))
        self.assertTrue(gate.refusal_of_run({}, True))
        for name, value in (
            ("path", ".github/workflows/page.yaml"),
            ("head_branch", "agent/x"),
            ("event", "pull_request"),
            ("display_title", "Terrain check, stage 1"),
            ("conclusion", "failure"),
            ("conclusion", None),
        ):
            with self.subTest(name=name, value=value):
                self.assertTrue(gate.refusal_of_run({**self.GOOD, name: value}, True))
        self.assertFalse(gate.same_files(None))
        self.assertFalse(gate.same_files("--output=x"))

    @unittest.skipUnless((TOOL.parent.parent / gate.WORKFLOW).exists(), "no checkout here")
    def test_the_workflow(self):
        path = TOOL.parent.parent / gate.WORKFLOW
        text = path.read_text()
        starts = re.search(r"^on:\n((?:  .*\n)+)", text, re.MULTILINE).group(1)
        self.assertEqual(re.findall(r"^  (\w+):", starts, re.MULTILINE), ["workflow_dispatch"])
        self.assertIn('run-name: "' + gate.TITLE + '${{ inputs.stage }}"', text)
        self.assertNotIn("secrets.", text)
        self.assertNotRegex(text, r":\s*write\b")
        for used in re.findall(r"uses: (\S+)", text):
            self.assertRegex(used, r"@[0-9a-f]{40}$")
        # An input goes into a script as a variable, never as text.
        for script in re.findall(r"run: (.*)", text):
            self.assertNotIn("${{", script)
        kept = re.findall(r"^ +path: (.*)$", text, re.MULTILINE)
        self.assertEqual(kept, ["${{ runner.temp }}/counts.json"])

    def test_the_commits_come_from_the_frozen_file(self):
        text = (TOOL / "fetch.py").read_text()
        self.assertNotRegex(text, "[0-9a-f]{40}")
        self.assertEqual(json.loads((TOOL / "frozen.json").read_text())["version"], "1")


@unittest.skipUnless(scripts_can_run(), "no script can run here")
class Runner(unittest.TestCase):
    """runner.sh with a stand-in for docker, which only writes down its words."""

    def started(self, stage, docker="exit 0"):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        stand_in = base / "docker"
        stand_in.write_text(f'#!/bin/sh\necho "$@" >> "{base}/said"\n{docker}\n')
        stand_in.chmod(0o755)
        done = subprocess.run(
            ["bash", str(TOOL / "runner.sh"), stage],
            cwd=TOOL.parent.parent,
            env={"PATH": f"{base}:{os.environ['PATH']}", "RUNNER_TEMP": str(base)},
            capture_output=True,
            text=True,
            check=False,
        )
        said = (base / "said").read_text().splitlines()
        result = base / "terrain" / "out" / "result.json"
        runs = [x.rsplit(" ", 1)[1] for x in said if x.startswith("run ")]
        return (
            done.returncode,
            runs,
            said,
            json.loads(result.read_text()) if result.exists() else None,
        )

    def test_stage_1_installs_and_no_more(self):
        code, runs, _, result = self.started("1")
        self.assertEqual((code, runs), (0, ["install"]))
        self.assertTrue(result["pass"])
        report.rows(result)

    def test_the_other_stages(self):
        self.assertEqual(self.started("2")[:2], (0, ["install", "check", "tile"]))
        self.assertEqual(self.started("3")[:2], (0, ["install", "full"]))

    def test_a_failed_check_stops_before_the_long_part(self):
        code, runs, _, result = self.started("2", 'case "$*" in *" check") exit 1;; esac')
        self.assertEqual((code, runs, result), (1, ["install", "check"], None))

    def test_a_broken_install_starts_nothing_and_has_no_result(self):
        code, runs, _, result = self.started("3", "exit 7")
        self.assertEqual((code, runs, result), (7, ["install"], None))

    def test_the_container_has_a_hard_limit_and_no_token(self):
        said = self.started("2")[2]
        for line in (x for x in said if x.startswith("run ")):
            self.assertIn("--memory 15032385536 --memory-swap 15032385536", line)
            self.assertIn("--read-only --cap-drop ALL", line)
            self.assertRegex(line, r"micromamba:\S+@sha256:[0-9a-f]{64} ")
            self.assertNotRegex(line, "(?i)token|GITHUB")


if __name__ == "__main__":
    unittest.main()
