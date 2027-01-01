"""The check of the terrain model (tools/terrain_model). No package, no network."""

import configparser
import copy
import hashlib
import http.server
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import zipfile
from pathlib import Path
from typing import ClassVar
from unittest import mock

TOOL = Path(__file__).resolve().parent.parent / "tools" / "terrain_model"
sys.path.insert(0, str(TOOL))

import compare
import flow_sample
import gate
import made_up
import report
import run
import sample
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
COUNTS |= {"flow_runs": 18, "finished_runs": 18, "all_chunks": 2880, "chunks_expected": 2880}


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
    def test_the_tiles_and_chunks_of_the_flow(self):
        self.assertEqual(trial.flow_tiles(401), [401**2])
        self.assertEqual(trial.flow_tiles(500), [500**2])
        self.assertEqual(len(trial.flow_tiles(668)), 9)
        self.assertEqual(sum(trial.flow_tiles(668)), (500 + 500 + 468) ** 2)
        counts = [trial.chunks(n) for n in (0, 3, 100, 8000, 10**6)]
        self.assertEqual(counts, [1, 3, 4, 160, 200])

    def test_the_log_gives_the_counts_and_nothing_else(self):
        said = "12:00 Number of release cells: 900\nused Cores/Processes/Chunks: 4/4/18\n"
        said += "Number of release cells: 1200\nCores/Processes/Chunks: 4/4/24\nclass 4 at 45.1"
        said += "\nfinished   tile 1 of 1\nfinished   tile 1 of 1\n"
        expected = {"release_cells": 1200, "least_release_cells": 900}
        expected |= {"chunks": 24, "processes": 4, "flow_runs": 2, "finished_runs": 2}
        expected |= {"all_chunks": 42, "chunks_expected": 42}
        self.assertEqual(trial.flow_counts(said), expected)
        self.assertEqual(trial.flow_counts("nothing"), {})
        trial.fault_v3(expected, 4, 400)  # one flow tile, two scenarios

    def test_version_3_uses_all_cores_and_has_start_cells(self):
        zero = {**COUNTS, "release_cells": 0}
        for counts, words in (
            ({}, "no counts"),
            (zero, "no start cell"),
            ({**COUNTS, "processes": 2}, "all cores"),
            ({**COUNTS, "flow_runs": 17}, "a run of the flow is missing"),
            ({**COUNTS, "finished_runs": 17}, "a run of the flow is missing"),
            ({**COUNTS, "flow_runs": 17, "finished_runs": 17}, "a run of the flow is missing"),
            ({**COUNTS, "all_chunks": 252}, "other chunks"),  # 14 for each run
        ):
            with self.subTest(words), self.assertRaisesRegex(SystemExit, words):
                trial.fault_v3(counts, run.CORES, 668)
        trial.fault_v3(COUNTS, run.CORES, 668)

    def test_the_pinned_program_gets_a_process_for_each_core(self):
        """AvaFrame: floor(multiprocessing.cpu_count() * 0.5), at most the cores."""
        say = "print(multiprocessing.cpu_count(), os.cpu_count(), psutil.cpu_count(logical=False))"
        head = run.RUN_V3.split("sys.path.insert")[0]
        empty = "import sys, types\nsys.modules['psutil'] = types.ModuleType('psutil')\n"
        words = [sys.executable, "-c", empty + head + say]
        env = {**os.environ, "MALLOC_MMAP_THRESHOLD_": "65536"}
        said = subprocess.run(words, capture_output=True, text=True, check=True, env=env).stdout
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
            return min(max(processes, int(cells / 50)), 200)

        for cells in [*range(trial.SAME_CHUNKS_FROM, 3000), 10**4, 10**5, 10**6]:
            self.assertEqual(chunks(cells, 2), chunks(cells, 4))
            self.assertEqual(chunks(cells, 4), trial.chunks(cells))
        self.assertNotEqual(chunks(150, 2), chunks(150, 4))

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
    from avaframe.com4FlowPy import flowCore
    cells = int(Path("cells").read_text())
    used = flowCore.calculateMultiProcessingOptions(
        cells, 4, procPerCPU=1, maxChunks=500, chunkSize=50
    )
    for _ in range(18):
        logging.info("Number of release cells: %i" % cells)
        logging.info("Multiprocessing starts, used Cores/Processes/Chunks: 4/%i/%i" % used)
        logging.info("finished   tile 1 of 9")
    for scenario in ("frequent", "extreme"):
        (folder / "PRA").mkdir(exist_ok=True)
        (folder / "PRA" / f"pra_{scenario}_pra_sieve.tif").touch()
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


# AvaFrame 1.13, flowCore.py 787-802.
CHUNKS_V3 = """
import math
def calculateMultiProcessingOptions(nRel, nCPU, procPerCPU=1, maxChunks=500, chunkSize=50):
    processes = nCPU * procPerCPU
    if nRel <= processes:
        return processes, max(1, math.ceil(nRel))
    return processes, min(maxChunks, max(processes, int(nRel / chunkSize)))
"""


class WhatTheModelsLeave(unittest.TestCase):
    """The parts of the two programs that we read, as they are at the frozen commits."""

    def version_3(self, outputs, cells=8000) -> Path:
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
        (code / "avaframe" / "com4FlowPy").mkdir(parents=True)
        (code / "avaframe" / "com4FlowPy" / "flowCore.py").write_text(CHUNKS_V3)
        (code / "cells").write_text(str(cells))
        (code / "outputs.json").write_text(json.dumps(outputs))
        with (
            mock.patch.object(run, "elevation", return_value=work / "a.tif"),
            mock.patch.object(run, "canopy"),
            mock.patch.object(run, "write", return_value=work / "b.tif"),
            mock.patch.object(run, "say"),
            mock.patch.object(run, "every_start_cell") as self.proof,
        ):
            return run.run_v3(code, work)

    def test_version_3_gives_its_classes(self):
        found = self.version_3(record()["outputs"])
        self.assertEqual(found, Path("/w/ATES/ATES_classification.tif"))
        self.assertEqual(run.FLOW, COUNTS)
        # Both runouts are proven, each against its own start zones.
        seen = [(name, zones.name, passed) for name, zones, passed in self.calls()]
        self.assertEqual(
            seen,
            [
                (f"version 3.0, {x}", f"pra_{x}_pra_sieve.tif", Path("/w/a.tif"))
                for x in trial.SCENARIOS
            ],
        )

    def test_version_3_has_200_chunks_at_most(self):
        """The largest flow tile of the full square. The program alone would take 500."""
        with mock.patch.object(trial, "fault_v3") as looked:
            self.version_3(record()["outputs"], cells=35346)
        self.assertEqual((run.FLOW["chunks"], run.FLOW["all_chunks"]), (200, 3600))
        self.assertEqual(run.FLOW["chunks_expected"], 3600)
        looked.assert_called_once()
        self.assertEqual(trial.SETTINGS_V3, {"most_chunks": 200, "return_from_bytes": 65536})

    def test_version_3_does_not_start_without_the_setting_for_the_memory(self):
        real = run.child
        with (
            mock.patch.object(run, "child", lambda *words, env: real(*words)),
            self.assertRaisesRegex(SystemExit, "exit code 1"),
        ):
            self.version_3(record()["outputs"])
        real = subprocess.run
        with mock.patch.object(run.subprocess, "run", side_effect=real) as started:
            self.version_3(record()["outputs"])
        given = started.call_args.kwargs["env"]
        self.assertEqual(given["MALLOC_MMAP_THRESHOLD_"], "65536")
        self.assertEqual(given["PATH"], os.environ["PATH"])

    def calls(self) -> list:
        return [x.args for x in self.proof.call_args_list]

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
        whole = {"release_cells": 9, "parts": 16, "parts_expected": 16, "done_cells": 1}
        self.assertEqual(self.counts_2(self.SAID), whole)
        with self.assertRaisesRegex(SystemExit, "left out a part"):
            self.counts_2(self.SAID.replace("16 Pro", "15 Pro"))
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
        file.read.return_value = Cells(*values)
        file.height, file.width = expected + side, expected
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

    def test_each_version_looks_at_its_counts(self):
        """Without start cells, both stop also when all else went well."""
        done = mock.Mock(stdout=WhatTheModelsLeave.SAID.replace("pixels:  9", "pixels:  0"))
        done.stderr = ""
        code = self.folder / "code"
        (code / "PRA").mkdir(parents=True)

        def child(text, *_, env=None):
            if text == run.ZONES_V2:
                (self.folder / "w2" / "model" / "PRA" / "PRA_binary.tif").touch()
            elif text == run.FLOW_V2:
                run.FLOW.update(trial.counts_v2(done.stdout, run.CORES))
            return done

        raster = mock.MagicMock()
        cells = raster.open.return_value.__enter__.return_value.read.return_value
        cells.__gt__.return_value = mock.Mock(**{"sum.return_value": 0})
        settings = run.FROZEN["v3"]["settings"].split()[0]
        (code / settings).parent.mkdir(parents=True)
        (code / settings).touch()
        with (
            mock.patch.dict(sys.modules, numpy=mock.MagicMock(), rasterio=raster),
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
        for found in ({**good, "cells": 0}, {**good, "public_unreadable": 1}):
            with (
                self.subTest(found),
                mock.patch.object(run, "check", return_value=found),
                self.assertRaisesRegex(SystemExit, "made-up public map"),
            ):
                run.counts_of_hill("v2", Path("x"))
        with mock.patch.object(run, "check", return_value=good):
            self.assertEqual(run.counts_of_hill("v2", Path("x")), {})

    def test_the_map_ends_when_the_flow_left_out_start_cells(self):
        """Version 2.0, for example with the sample. Its classes are never made."""
        code = self.folder / "code"
        (code / "PRA").mkdir(parents=True)
        asked = []

        def child(text, *_):
            asked.append(text)
            if text == run.ZONES_V2:
                (self.folder / "w2" / "model" / "PRA" / "PRA_binary.tif").touch()
            elif text == run.FLOW_V2:
                run.FLOW.update(trial.counts_v2(WhatTheModelsLeave.SAID, run.CORES))
            return mock.Mock(stdout=WhatTheModelsLeave.SAID)

        self.addCleanup(run.FLOW.clear)
        (self.folder / "w2").mkdir()
        zones = [[1] * 5 for _ in range(5)]
        for passed, words in ((0, "left out start cells"), (1, "the classes began")):
            file = mock.MagicMock(shape=(5, 5), nodata=-9999)
            cells = file.read.return_value
            cells.tolist.side_effect = [zones, [[1, 1, 1, 1, 1]] * 4 + [[1] * 5]]
            if not passed:
                cells.tolist.side_effect = [zones, [[1] * 5, [1, 1, 0, 1, 1], *[[1] * 5] * 3]]
            raster = mock.MagicMock()
            raster.open.return_value.__enter__.return_value = file
            with (
                self.subTest(words),
                mock.patch.dict(sys.modules, numpy=mock.MagicMock(), rasterio=raster),
                mock.patch.multiple(run, elevation=mock.DEFAULT, canopy=mock.DEFAULT),
                mock.patch.multiple(run, write=mock.DEFAULT, say=mock.DEFAULT),
                mock.patch.object(run, "one"),
                mock.patch.object(run, "child", child),
                mock.patch.object(
                    run.time, "monotonic", side_effect=SystemExit("the classes began")
                ),
                self.assertRaisesRegex(SystemExit, words),
            ):
                file.read.return_value.__gt__.return_value = mock.Mock(**{"sum.return_value": 9})
                run.run_v2(code, self.folder / "w2")
            self.assertNotIn(run.CLASSES_V2, asked)
            shutil.rmtree(self.folder / "w2")
            (self.folder / "w2").mkdir()

    def test_other_inputs_than_the_ones_we_tried(self):
        """Stage 2 and stage 3 read them through the same two functions."""
        self.assertEqual({len(x) for x in run.INPUTS.values()}, {64})
        for name in run.INPUTS:
            with self.subTest(name), self.assertRaisesRegex(SystemExit, "another input"):
                run.same_input(name, b"x")
        sums = dict.fromkeys(run.INPUTS, hashlib.sha256(b"x").hexdigest())
        with mock.patch.object(run, "INPUTS", sums):
            for name in run.INPUTS:
                run.same_input(name, b"x")
        with (
            mock.patch.dict(sys.modules, numpy=mock.MagicMock(), rasterio=mock.MagicMock()),
            mock.patch.dict(sys.modules, {"rasterio.transform": mock.MagicMock()}),
            mock.patch.dict(sys.modules, {"rasterio.warp": mock.MagicMock()}),
            mock.patch.dict(sys.modules, {"rasterio.io": mock.MagicMock()}),
            mock.patch.object(run, "get", return_value=b"x"),
            mock.patch.object(run, "same_input", side_effect=SystemExit("other")) as same,
        ):
            side = run.grid(run.FROZEN["square"], 10, 2000)[2]
            sys.modules[
                "rasterio.io"
            ].MemoryFile.return_value.__enter__.return_value.open().__enter__().read().astype().shape = (
                side,
                side,
            )
            for name in ("dem_v2", "dem_v3"):
                with self.assertRaisesRegex(SystemExit, "other"):
                    run.elevation(name, self.folder, 10, 2000)
            answer = mock.MagicMock(shape=(side, side))
            answer.__gt__.return_value = mock.MagicMock()
            memory = sys.modules["rasterio.io"].MemoryFile.return_value.__enter__.return_value
            memory.open.return_value.__enter__.return_value.read.return_value.astype.return_value = answer
            answer.__le__.return_value = mock.MagicMock()
            with self.assertRaisesRegex(SystemExit, "other"):
                run.canopy(10, 2000)
        names = [x.args[0] for x in same.call_args_list]
        self.assertEqual(names, ["dem_v2", "dem_v3", "canopy of 10 m"])

    def test_other_programs_than_stage_3_uses(self):
        code = self.folder
        for name in ("v2", "v3"):
            (code / name).mkdir()
            (code / name / ".commit").write_text(run.FROZEN["code"][name]["commit"])
        text = (TOOL / "environment.yaml").read_text()
        good = dict(re.findall(r"- ([\w-]+)=([\w.]+)", text)) | {"avaframe": "1.13"}
        python = mock.patch.object(run.sys, "version_info", (3, 12, 11, "final", 0))
        version = "importlib.metadata.version"
        with python, mock.patch(version, good.get):
            run.same_programs(code)
        for name in (*run.PROGRAMS, "avaframe"):
            with (
                self.subTest(name),
                python,
                mock.patch(version, {**good, name: "0.1"}.get),
                self.assertRaisesRegex(SystemExit, f"{name}: version 0.1"),
            ):
                run.same_programs(code)
        with mock.patch(version, good.get), self.assertRaisesRegex(SystemExit, "python: version"):
            run.same_programs(code)
        (code / "v3" / ".commit").write_text("0" * 40)
        with (
            python,
            mock.patch(version, good.get),
            self.assertRaisesRegex(SystemExit, "v3: another commit"),
        ):
            run.same_programs(code)

    def test_each_stage_looks_at_its_programs_first(self):
        for program, stage in (
            (run, "check"),
            (sample, "sample"),
            (sample, "speed"),
            (run, "full"),
        ):
            words = ["x.py", "--code", "a", "--work", "b", "--stage", stage]
            with (
                self.subTest(stage),
                mock.patch.object(sys, "argv", words),
                mock.patch.object(run, "same_programs", side_effect=SystemExit("other")),
                mock.patch.multiple(run, both=mock.DEFAULT, quick_check=mock.DEFAULT) as fakes,
                mock.patch.object(run, "say"),
                self.assertRaisesRegex(SystemExit, "other"),
            ):
                program.main()
            fakes["both"].assert_not_called()
            fakes["quick_check"].assert_not_called()


class Flat(list):
    """As much of an array of one row as flow_sample needs."""

    @property
    def shape(self):
        return 1, len(self)

    def __gt__(self, other):
        return Flat(x > other for x in self)

    def reshape(self, _):
        return self

    def __setitem__(self, at, value):
        for n in at if isinstance(at, list) else [at]:
            super().__setitem__(n, value)


NUMPY = types.ModuleType("numpy")
NUMPY.flatnonzero = lambda x: [n for n, value in enumerate(x) if value]
NUMPY.zeros_like = lambda x: Flat([0] * len(x))
# Works like the two programs: it cuts the start cells, calculates each part in another
# process, and begins with the highest start cell (here: the last one).
STAND_IN = """
import json, os, sys, time, types
from pathlib import Path
sys.path.insert(0, {tool!r}); sys.path.insert(0, {tests!r})
import flow_sample, test_terrain_model as t
sys.modules["numpy"] = t.NUMPY
flow, said = types.ModuleType("flow"), Path({folder!r}, "said")
def split_release(release, pieces):
    size = len(release) // pieces
    return [t.Flat(v if n // size == p else 0 for n, v in enumerate(release)) for p in range(pieces)]
def get_start_idx(dem, release):
    columns = t.NUMPY.flatnonzero(release)[::-1]
    return [0] * len(columns), columns
def calculation(args):
    rows, columns = flow.get_start_idx(args[0], args[1])
    at, seen = 0, []
    while at < len(rows):
        row, column = rows[at], columns[at]
        seen.append(column)
        end = time.perf_counter() + (0.02 if column % 10 == 0 else 0.001)
        while time.perf_counter() < end:
            pass
        at += 1
    wait(0.03)  # it adds up one array for each start cell
    flow.gc.collect()
    return seen
def wait(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass
flow.gc = types.SimpleNamespace(collect=lambda: wait(0.5))
flow.split_release, flow.get_start_idx, flow.calculation = split_release, get_start_idx, calculation
flow_sample.install(flow, "calculation", 1, 5, 7, {folder!r}, {each})
for release in (t.Flat([1] * 200), t.Flat([1] * 3 + [0] * 197)):
    answers = []
    for part in flow.split_release(release, 4):
        if not os.fork():
            said.write_text(json.dumps(flow.calculation([None, part])))
            os._exit(0)
        os.wait()
        answers.append(json.loads(said.read_text()))
    print(answers)
"""


class Sample(unittest.TestCase):
    def few(self, each=1, stand_in=STAND_IN) -> tuple[list, list]:
        with tempfile.TemporaryDirectory() as folder:
            words = {"tool": str(TOOL), "tests": str(Path(__file__).parent), "folder": folder}
            code = [sys.executable, "-c", stand_in.format(**words, each=each)]
            said = subprocess.run(code, capture_output=True, text=True, check=True).stdout
            return [json.loads(x) for x in said.splitlines()], flow_sample.read(Path(folder))

    def test_a_few_start_cells_in_each_part_of_a_program(self):
        (first, second), runs = self.few()
        self.assertEqual(self.few()[0], [first, second])  # the same start cells each time
        for part, cells in enumerate(first):
            chosen = [part * 50 + n for n in flow_sample.chosen(50, 5, 7, 0, part)]
            self.assertEqual(cells, chosen[::-1])  # the program begins with the last one
            self.assertEqual(runs[0][part]["places"], chosen)
        self.assertEqual(second, [[2, 1, 0], [], [], []])
        cells = [[part["cells"] for part in x] for x in runs]
        self.assertEqual(cells, [[50] * 4, [3, 0, 0, 0]])
        self.assertEqual([len(part["seconds"]) for part in runs[0]], [5] * 4)
        self.assertEqual([len(part["seconds"]) for part in runs[1]], [3, 0, 0, 0])
        # The adding of the arrays is in the time of the last start cell, the one with the
        # lowest place. The clean-up after it is not.
        for part in (*runs[0], runs[1][0]):
            self.assertGreaterEqual(part["clean_up"], 0.5)
            self.assertGreaterEqual(part["seconds"][0], 0.03)
            self.assertLess(part["seconds"][0], part["clean_up"])
        self.assertEqual([part["clean_up"] for part in runs[1][1:]], [0.0] * 3)
        # The time of each start cell is its own.
        for part in runs[0]:
            for seconds, place in zip(part["seconds"], part["places"], strict=True):
                self.assertGreaterEqual(seconds, 0.02 if place % 10 == 0 else 0.001)

    def test_a_program_that_never_cleans_up(self):
        """Version 2.0 does not call gc. Its time ends when it asks for the next start cell
        after the last one, and the adding of the arrays comes after that."""
        lines = STAND_IN.splitlines(keepends=True)
        without = [line for line in lines if "gc" not in line]
        self.assertEqual(len(lines) - len(without), 2)
        _, runs = self.few(stand_in="".join(without))
        self.assertEqual([len(part["seconds"]) for part in runs[0]], [5] * 4)
        for part in (*runs[0], runs[1][0]):
            self.assertGreaterEqual(part["clean_up"], 0.03)
            for seconds, place in zip(part["seconds"], part["places"], strict=True):
                self.assertGreaterEqual(seconds, 0.02 if place % 10 == 0 else 0.001)

    def test_the_speed_check_has_every_fifth_of_the_same_start_cells(self):
        _, whole = self.few()
        _, fifth = self.few(each=2)
        for old, new in zip(whole[0] + whole[1], fifth[0] + fifth[1], strict=True):
            self.assertEqual(old["places"][::2], new["places"])
        marks = [
            sample.mark([p["places"][::2] for p in whole[0]]),
            sample.mark([p["places"] for p in fifth[0]]),
        ]
        self.assertEqual(marks[0], marks[1])
        self.assertNotEqual(marks[0], sample.mark([p["places"] for p in whole[0]]))
        self.assertRegex(marks[0], "^[0-9a-f]{16}$")

    def test_a_sampled_flow_can_not_be_a_map(self):
        """The proof of stage 3 sees it, with as few as one start cell left out."""
        (first, _), _ = self.few()
        done = [n for part in first for n in part]
        line = [0, *[1] * 200, 0]
        passed = [0, *[int(n in done) for n in range(200)], 0]
        wide = [0] * 202
        self.assertEqual(
            trial.left_out([wide, line, wide], [wide, passed, wide], -9999), (200, 180)
        )

    def test_the_choice_is_by_chance_and_fixed(self):
        chosen = flow_sample.chosen(1000, 500, trial.SEED, 0, 3)
        self.assertEqual(chosen, flow_sample.chosen(1000, 500, trial.SEED, 0, 3))
        self.assertEqual((len(set(chosen)), min(chosen) >= 0, max(chosen) < 1000), (500, 1, 1))
        for other in ((1, 0, 3), (trial.SEED, 1, 3), (trial.SEED, 0, 4)):
            self.assertNotEqual(chosen, flow_sample.chosen(1000, 500, *other))
        self.assertEqual(flow_sample.chosen(3, 500, 1, 0, 0), [0, 1, 2])
        self.assertEqual((trial.SEED, trial.KEPT), (20261231, {"v2": 500, "v3": 12}))
        self.assertEqual(trial.SPEED_EACH, 5)

    def test_the_hook_is_in_the_code_of_both_programs(self):
        for version, code, call in (
            ("v2", run.FLOW_V2, "main.main("),
            ("v3", run.RUN_V3, "runAutoATES(config"),
        ):
            made = sample.with_sample(code, version, Path("/x/few"), 5)
            compile(made, version, "exec")
            self.assertLess(made.index("flow_sample.install("), made.index(call))
            kept = trial.KEPT[version]
            self.assertIn(f"{kept}, {trial.SEED}, '/x/few', 5)", made)
            with self.assertRaisesRegex(SystemExit, "no place"):
                sample.with_sample("import other", version, Path("/x/few"), 1)

    def test_the_words_of_the_pinned_programs(self):
        """What the hook needs of them, by its place. A copy of the calls."""
        v2 = ["dem", "header", "forest", "release_pixel", "alpha", "exp"]
        v3 = ["dem", "infra", "release_sub", "alpha", "exp"]
        self.assertEqual(v2[sample.SAMPLED["v2"][3]], "release_pixel")
        self.assertEqual(v3[sample.SAMPLED["v3"][3]], "release_sub")

    def test_the_patches_are_counted_in_the_program(self):
        """A stand-in for the classes of version 2.0, which calls label once."""
        model = "import types\nmorphology = types.SimpleNamespace(label=lambda x, **_: (x, 7))\n"
        model += "def AutoATES(**given):\n    print(morphology.label('x', return_num=True))\n"
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "AutoATES_classifier.py").write_text(model)
            new = sample.COUNT_PATCHES.format(folder=folder)
            code = sample.after(run.CLASSES_V2, sample.CLASSES, new)
            words = [sys.executable, "-c", code, '{"SZ": 1}']
            done = subprocess.run(words, capture_output=True, text=True, check=True, cwd=folder)
            self.assertEqual(done.stdout, "('x', 7)\n")
            self.assertEqual(Path(folder, "patches").read_text(), "7")


class StageThreeIsWhole(unittest.TestCase):
    """The sample must never get into the map. It would be far too easy."""

    def test_the_program_of_the_map_does_not_know_the_sample(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import run; print(*sys.modules)"
        words = [sys.executable, "-c", code, str(TOOL)]
        loaded = subprocess.run(words, capture_output=True, text=True, check=True).stdout.split()
        self.assertIn("trial", loaded)
        self.assertFalse({"sample", "flow_sample"} & set(loaded))
        for path in TOOL.glob("*.py"):
            knows = re.findall(
                r"^\s*(?:import|from) (sample|flow_sample)\b", path.read_text(), re.MULTILINE
            )
            self.assertEqual(bool(knows), path.name == "sample.py", path.name)
        for code in (run.FLOW_V2, run.RUN_V3, run.CLASSES_V2):
            self.assertNotIn("sample", code)

    def test_the_container_starts_the_right_program(self):
        text = (TOOL / "inside.sh").read_text()
        starts = dict(re.findall(r"^  (\w+)\) python \"\$tools/(\w+)\.py\"", text, re.MULTILINE))
        expected = {"check": "run", "full": "run", "sample": "sample", "speed": "sample"}
        self.assertEqual(starts, expected)
        (full,) = re.findall(r"^  full\) (.+) ;;$", text, re.MULTILINE)
        self.assertTrue(full.endswith(" --speed /out/speed.json"))

    def test_a_start_cell_that_was_left_out(self):
        zones = [[1, 1, 1, 1], [1, 1, 0, 1], [1, -9999, 1, 1], [1, 1, 1, 1]]
        whole = [[0, 0, 0, 0], [0, 1, 0, 0], [0, 0, 2.5, 0], [0, 0, 0, 0]]
        self.assertEqual(trial.left_out(zones, whole, -9999), (2, 0))  # not the edge
        for value in (0, -9999, math.nan):
            left = copy.deepcopy(whole)
            left[2][2] = value
            self.assertEqual(trial.left_out(zones, left, -9999), (2, 1), value)
        self.assertEqual(
            trial.left_out([[1, 1, 1], [1, 9, 1], [1, 1, 1]], [[0] * 3] * 3, 9), (0, 0)
        )
        for passed in ([[0] * 4] * 5, [[0] * 5] * 4):
            with self.assertRaises(ValueError):
                trial.left_out(zones, passed, -9999)

    def proof(self, zones, passed, shape=(3, 3)):
        files = [mock.MagicMock(shape=(3, 3), nodata=-9999), mock.MagicMock(shape=shape)]
        for file, values in zip(files, (zones, passed), strict=True):
            file.__enter__.return_value = file
            file.read.return_value.tolist.return_value = [[0] * 3, [0, values, 0], [0] * 3]
        raster = mock.MagicMock()
        raster.open.side_effect = files
        with mock.patch.dict(sys.modules, rasterio=raster):
            run.every_start_cell("version x", Path("a"), Path("b"))

    def test_the_proof_stops_the_map(self):
        self.proof(1, 1)
        for words, given in (
            ("left out start cells", (1, 0)),
            ("no start cell", (0, 1)),
            ("another grid", (1, 1, (3, 4))),
        ):
            with self.subTest(words), self.assertRaisesRegex(SystemExit, words):
                self.proof(*given)

    def test_no_map_without_a_passed_speed_check(self):
        with tempfile.TemporaryDirectory() as folder:
            answer = Path(folder, "speed.json")
            for text in (None, "{}", '{"pass": false}', '{"pass": 1}', '{"pass": "true"}'):
                if text:
                    answer.write_text(text)
                words = ["run.py", "--code", folder, "--work", folder, "--speed", str(answer)]
                with (
                    self.subTest(text),
                    mock.patch.object(sys, "argv", words),
                    mock.patch.multiple(run, same_programs=mock.DEFAULT, say=mock.DEFAULT),
                    mock.patch.object(run, "both") as both,
                    self.assertRaisesRegex(SystemExit, "speed check"),
                ):
                    run.main()
                both.assert_not_called()
            with self.assertRaisesRegex(SystemExit, "speed check"):
                run.passed_speed(None)


class Speed(unittest.TestCase):
    BEFORE: ClassVar = {
        "stage": 2,
        "finished": True,
        "pass": True,
        "settings": trial.SETTINGS_V3,
        "full_square": {"minutes_before_factor": 200.0},
        "versions": {"v2": {"speed_seconds": 160.0, "speed_mark": "a" * 16}},
    }

    def test_the_rule_by_hand(self):
        found = trial.speed(self.BEFORE, 160.0, "a" * 16)
        self.assertEqual((found["share"], found["minutes"], found["pass"]), (1.0, 250, True))
        self.assertEqual(found["limit_minutes"], 300)
        # 200 x 1.25 x 1.2 are 300.
        self.assertIs(trial.speed(self.BEFORE, 160 * 1.2, "a" * 16)["pass"], True)
        self.assertIs(trial.speed(self.BEFORE, 160 * 1.21, "a" * 16)["pass"], False)

    def test_no_time_and_other_start_cells(self):
        with self.assertRaisesRegex(SystemExit, "other start cells"):
            trial.speed(self.BEFORE, 160.0, "b" * 16)
        with self.assertRaisesRegex(SystemExit, "no time"):
            trial.speed(self.BEFORE, 0.0, "a" * 16)
        with self.assertRaisesRegex(SystemExit, "other settings"):
            trial.speed({**self.BEFORE, "settings": {"most_chunks": 500}}, 160.0, "a" * 16)
        for name in ("versions", "full_square"):
            with self.assertRaises(KeyError):
                trial.speed({k: v for k, v in self.BEFORE.items() if k != name}, 1.0, "a" * 16)

    def test_the_same_machine(self):
        for share, same in ((1.0, True), (1.25, True), (0.8, True), (1.26, False), (0.79, False)):
            self.assertIs(trial.same_machine(share), same)

    def checked(self, seconds, stage=3, fault=None):
        """speed_check with a stand-in for the time: exit code, answer, result, log."""
        answer = fault or (lambda code, work, old: trial.speed(old, seconds, "a" * 16))
        said = []
        with tempfile.TemporaryDirectory() as folder:
            before, speed = Path(folder, "before.json"), Path(folder, "speed.json")
            before.write_text(json.dumps(self.BEFORE))
            result = before if stage == 2 else Path(folder, "result.json")
            with (
                mock.patch.object(sample, "speed", side_effect=answer),
                mock.patch.object(run, "say", said.append),
            ):
                code = sample.speed_check(Path(folder), Path(folder), before, speed, result)
            kept = json.loads(speed.read_text()) if speed.exists() else None
            report.rows(json.loads(result.read_text()))
            return code, kept, json.loads(result.read_text()), "\n".join(said)

    def test_a_slow_machine_stops_stage_3(self):
        code, kept, result, said = self.checked(200.0)
        self.assertEqual((code, kept["pass"], result["finished"]), (1, False, False))
        self.assertEqual((result["stage"], result["speed"]["share"]), (3, 1.25))
        self.assertNotIn("pass", result)
        self.assertIn("No map was made", said)
        code, kept, result, said = self.checked(170.0)
        self.assertEqual((code, kept["pass"]), (0, True))

    def test_a_broken_speed_check_stops_stage_3(self):
        code, kept, result, said = self.checked(1.0, fault=ValueError("45.1"))
        self.assertEqual((code, kept, result["finished"]), (1, None, False))
        self.assertNotIn("45.1", said)

    def test_stage_2_tries_the_speed_check(self):
        code, _, result, _ = self.checked(165.0, stage=2)
        self.assertEqual((code, result["pass"], result["stage"]), (0, True, 2))
        self.assertEqual(result["speed"]["share"], 1.031)
        for seconds in (100.0, 210.0):  # it does not agree with the sample
            code, _, result, _ = self.checked(seconds, stage=2)
            self.assertEqual((code, result["pass"]), (1, False))
        code, _, result, _ = self.checked(1.0, stage=2, fault=SystemExit("x"))
        self.assertEqual((code, result["pass"], result["finished"]), (1, False, False))

    def test_it_makes_no_classes_and_leaves_nothing(self):
        part = {"cells": 100, "places": [1, 2], "seconds": [60.0, 20.0]}
        names = "FLOW_V2", "RUN_V3", "CLASSES_V2", "every_start_cell"
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.multiple(run, **{name: getattr(run, name) for name in names}),
            mock.patch.multiple(run, zones_v2=mock.DEFAULT, flow_v2=mock.DEFAULT) as fakes,
            mock.patch.multiple(run, run_v2=mock.DEFAULT, run_v3=mock.DEFAULT) as others,
            mock.patch.object(sample.flow_sample, "read", return_value=[[part, part]]) as read,
        ):
            work = Path(folder, "w")
            fakes["flow_v2"].side_effect = lambda *_: self.assertIn("/w/few_v2', 5)", run.FLOW_V2)
            before = copy.deepcopy(self.BEFORE)
            before["versions"]["v2"]["speed_mark"] = sample.mark([[1, 2], [1, 2]])
            found = sample.speed(Path(folder, "code"), work, before)
            self.assertEqual((found["share"], work.exists()), (1.0, False))
            for fake in others.values():
                fake.assert_not_called()
            read.return_value = []
            with self.assertRaisesRegex(SystemExit, "no times"):
                sample.speed(Path(folder, "code"), work, before)


def few(cells, *seconds):
    one = {"cells": cells, "seconds": list(seconds), "places": list(range(len(seconds)))}
    return {**one, "clean_up": 0.6 if cells else 0.0}


class Forecast(unittest.TestCase):
    SIDES: ClassVar = {"v2": 1400, "v3": 668}

    def runs(self, version, seconds=0.1):
        if version == "v2":
            return [[few(20000, *[seconds] * 500) for _ in range(16)]]
        return [[few(50, *[seconds] * 12) for _ in range(100)] for _ in range(18)]

    def counts(self, version):
        return {"release_cells": 320000, "parts": 16} if version == "v2" else COUNTS5000

    def found(self, **changes):
        """Both versions, with round numbers."""
        one = {"flow_minutes_high": 100.0, "sample_minutes": 3.0, "peak_memory_mib": 4000}
        one |= {"clean_up_minutes": 0.5, "unseen_mib": 717}
        v2 = {**one, "minutes": 10.0, "classes_minutes": 2.0}
        v2 |= {"patch_ms": 3.0, "patches": 900}
        v3 = {**one, "minutes": 5.0, "flow_minutes_high": 20.0}
        found = {"v2": v2, "v3": v3}
        for name, value in changes.items():
            version, field = name.split("_", 1)
            found[version][field] = value
        return found

    def test_the_rule_by_hand(self):
        found = trial.verdict(self.found(), 8192)
        need = found["full_square"]
        # 2 x (10 - 3 - 0.5 - 2), and 100,000 patches of 3 ms are 5 minutes.
        v2 = {"start_cells": 100.0, "clean_up": 1.0, "other_steps": 9.0}
        self.assertEqual(need["v2"], {**v2, "classes": 5.0})
        self.assertEqual(need["v3"], {"start_cells": 20.0, "clean_up": 1.0, "other_steps": 3.0})
        self.assertEqual((need["minutes_before_factor"], need["machine_factor"]), (139.0, 1.25))
        self.assertEqual(need["minutes"], 174)  # 173.75
        self.assertEqual(need["memory_mib"], 5117)  # 1.1 x 4000 + 717
        self.assertIs(found["pass"], True)
        # A slow class step counts twice, and more patches than 100,000 count all.
        slow = trial.forecast("v2", self.found(v2_minutes=20.0, v2_classes_minutes=12.0)["v2"])
        self.assertEqual(slow, {**v2, "classes": 24.0})
        many = trial.forecast("v2", self.found(v2_patches=200000)["v2"])
        self.assertEqual(many["classes"], 10.0)
        self.assertEqual((trial.MACHINE, trial.ONCE_COUNTS, trial.MOST_PATCHES), (1.25, 2, 100000))
        report.rows({"frozen_version": "1", "finished": True, "stage": 2, **found})

    def test_the_stop_rules(self):
        frozen = run.FROZEN["pass"]
        limits = trial.MOST_MINUTES, trial.MOST_MEMORY_MIB, frozen["min_share_equal"]
        self.assertEqual((*limits, frozen["memory_limit_mib"]), (300, 12288, 0.95, 8192))
        # 300 minutes are 240 before the machine factor.
        self.assertIs(trial.verdict(self.found(v2_flow_minutes_high=201.0), 8192)["pass"], True)
        self.assertIs(trial.verdict(self.found(v2_flow_minutes_high=201.1), 8192)["pass"], False)
        # Stage 3 passes only below 8,192 MiB, so stage 2 does not pass with more.
        for version in ("v2", "v3"):
            for peak, passes in ((6794, True), (6795, False), (7400, False)):
                found = trial.verdict(self.found(**{f"{version}_peak_memory_mib": peak}), 8192)
                self.assertIs(found["pass"], passes, peak)
                self.assertEqual(found["full_square"]["limit_memory_mib"], 8192)

    def test_a_missing_number_is_a_fault(self):
        for version, one in self.found().items():
            for field in one:
                found = self.found()
                del found[version][field]
                with self.subTest(version=version, field=field), self.assertRaises(KeyError):
                    trial.verdict(found, 8192)
        for wrong in ({"v3_minutes": 3.0}, {"v2_minutes": 4.9}, {"v2_patch_ms": 0.0}):
            with self.subTest(wrong), self.assertRaises(SystemExit):
                trial.verdict(self.found(**wrong), 8192)

    def test_the_range_by_hand(self):
        # Two parts: 10 and 20 start cells, and one that is there as a whole.
        runs = [[few(10, 1.0, 3.0), few(20, 2.0, 2.0)], [few(2, 5.0, 6.0), few(0)]]
        mean, high = trial.all_cells(runs)
        self.assertEqual(mean, 20 + 40 + 11)
        self.assertAlmostEqual(high - mean, 1.96 * math.sqrt(100 * 2 / 2 * (1 - 2 / 10)))
        with self.assertRaisesRegex(SystemExit, "too small"):
            trial.all_cells([[few(10, 1.0)]])

    def test_the_range_holds_for_very_uneven_times(self):
        """Few start cells with a long path have much of the time. Made-up times with a
        wider spread than the first sample had: the high end must cover the truth."""
        chance = random.Random(5)
        for version, parts, size in (("v2", 16, 2000), ("v3", 1500, 55)):
            kept, below = trial.KEPT[version], 0
            ground = [
                [chance.lognormvariate(chance.uniform(-3, -1), 1.3) for _ in range(size)]
                for _ in range(parts)
            ]
            truth = sum(map(sum, ground))
            for _ in range(200):
                runs = [[few(size, *chance.sample(part, kept)) for part in ground]]
                below += trial.all_cells(runs)[1] < truth
            # 2.5% are expected above, and for such times a little more.
            self.assertLess(below / 200, 0.07, version)

    def test_the_parts_of_a_pool(self):
        self.assertEqual(trial.wall([1.0] * 16), 4.0)
        self.assertEqual(trial.wall([1.0] * 15 + [9.0]), 12.0)  # the long one comes last
        # 100 chunks go out in packs of 7: 15 packs, so one process has 4 of them.
        self.assertEqual(trial.wall([1.0] * 100), 28.0)
        self.assertEqual(trial.wall([2.0, 1.0]), 2.0)
        found = trial.flow_minutes([[few(600, *[1.0] * 9)] * 15 + [few(5400, *[1.0] * 9)]])
        self.assertEqual((found["flow_minutes"], found["flow_minutes_high"]), (120.0, 120.0))
        self.assertEqual((found["sample_cells"], found["all_release_cells"]), (144, 14400))

    def test_the_clean_up_counts_once_for_each_part(self):
        found = trial.flow_minutes([[few(50, *[1.0] * 4)] * 200] * 18)
        # 200 parts of 0.6 s in 16 packs of 13 or fewer: the first process has 4 packs.
        self.assertEqual(found["clean_up_minutes"], round(18 * 52 * 0.6 / 60, 2))
        self.assertEqual(found["flow_minutes"], 18 * 52 * 50 / 60)

    def test_what_the_sample_cannot_show(self):
        """One array of 500 x 500 x 4 bytes for each start cell of the largest chunk, in 4
        processes. 35,346 start cells in 200 chunks are 177 in one: 676 MiB."""
        for most, mib in ((177, 717), (178, 717), (188, 718), (377, 1439)):
            runs = [[few(50), few(most)], [few(20)]]
            self.assertEqual(trial.unseen_mib("v3", runs), mib)
        self.assertEqual(math.ceil(177 * 500 * 500 * 4 / 2**20 * 4), 676)
        self.assertEqual(trial.unseen_mib("v2", [[few(20000)]]), 717)

    def test_a_range_that_is_too_wide(self):
        uneven = [[few(1000, *[1.0] * 9, 30.0) for _ in range(16)]]
        with self.assertRaisesRegex(SystemExit, "too wide"):
            trial.flow_minutes(uneven)

    def test_a_whole_sample_passes(self):
        for version, side in self.SIDES.items():
            trial.fault_of_sample(version, self.runs(version), side, self.counts(version))
        self.assertEqual(trial.flow_runs("v3", 668), 18)

    def test_a_sample_that_is_not_whole(self):
        def gone(runs):
            del runs[-1]

        def cut(runs):
            runs[-1][3]["seconds"].pop()

        def lost(runs):
            runs[-1][3]["seconds"] = []

        def zero(runs):
            runs[-1][3]["seconds"][0] = 0.0

        def unclean(runs):
            runs[-1][3]["clean_up"] = 0.0

        def other(runs):
            for one in runs:
                one[0]["cells"] += 1

        def empty(runs):
            runs[-1] = [few(0) for _ in runs[-1]]

        def merged(runs):
            last = runs[-1].pop()
            runs[-1][0]["cells"] += last["cells"]

        for version, side in self.SIDES.items():
            for change in (gone, cut, lost, zero, unclean, other, empty, merged):
                runs = copy.deepcopy(self.runs(version))
                change(runs)
                with (
                    self.subTest(version=version, change=change.__name__),
                    self.assertRaises(SystemExit),
                ):
                    trial.fault_of_sample(version, runs, side, self.counts(version))

    def test_a_sample_that_is_too_small(self):
        for version, side in self.SIDES.items():
            with (
                self.subTest(version),
                mock.patch.dict(trial.KEPT, v2=300, v3=2),
                self.assertRaisesRegex(SystemExit, "too small"),
            ):
                runs = self.runs(version)
                for part in (part for one in runs for part in one):
                    part["seconds"] = part["seconds"][: trial.KEPT[version]]
                trial.fault_of_sample(version, runs, side, self.counts(version))

    def test_a_flow_tile_with_other_chunks(self):
        runs = [[few(45, *[0.1] * 12) for _ in range(4)], *self.runs("v3")[1:]]
        with self.assertRaisesRegex(SystemExit, "other chunks"):
            trial.fault_of_sample("v3", runs, 668, self.counts("v3"))


COUNTS5000 = {**COUNTS, "release_cells": 5000}


class StageTwo(unittest.TestCase):
    """The sample from start to end, with stand-ins for both programs."""

    def setUp(self):
        # sample.py changes these for its own process.
        names = "FLOW_V2", "RUN_V3", "CLASSES_V2", "every_start_cell"
        self.old = {name: getattr(run, name) for name in names}
        stay = mock.patch.multiple(run, **self.old)
        stay.start()
        self.addCleanup(stay.stop)
        self.addCleanup(run.FLOW.clear)

    def ended(self, grid=None, patches="123"):
        full, seen = copy.deepcopy(run.FROZEN["square"]), []

        def version(name):
            def works(code, work):
                seen.append((name, run.FROZEN["square"] == full))
                self.assertIn(f"/few_{name}', 1)", run.FLOW_V2 if name == "v2" else run.RUN_V3)
                (work / "ates_gen.tif").write_text("of few start cells")
                run.FLOW.update(COUNTS5000 if name == "v3" else {})
                if name == "v2":
                    run.FLOW.update(release_cells=320000, parts=16, classes_minutes=0.4)
                    if patches:
                        (work.parent / "few_v2" / "patches").write_text(patches)
                return work / "ates_gen.tif"

            return works

        with tempfile.TemporaryDirectory() as folder:
            work, result = Path(folder, "w"), Path(folder, "r.json")
            answers = {f"few_{x}": Forecast().runs(x, 0.001) for x in ("v3", "v2")}
            minutes = iter([0, 600, 0, 900])
            memory = mock.Mock(peak_mib=1500.0, is_whole=True)
            raster = mock.MagicMock()
            with (
                mock.patch.multiple(run, run_v2=version("v2"), run_v3=version("v3")),
                mock.patch.multiple(run, say=mock.DEFAULT, same_grid=mock.DEFAULT) as fakes,
                mock.patch.object(run, "Memory", return_value=memory),
                mock.patch.object(sample, "patch_ms", return_value=5.0),
                mock.patch.object(sample.flow_sample, "read", lambda x: answers[x.name]),
                mock.patch.object(run, "classes", side_effect=AssertionError("a class")),
                mock.patch.object(run, "public", side_effect=AssertionError("the public map")),
                mock.patch.dict(sys.modules, rasterio=raster),
                mock.patch.object(run.time, "monotonic", lambda: next(minutes)),
            ):
                fakes["same_grid"].side_effect = grid
                found = sample.sample(Path(folder), work, result)
            self.assertFalse(work.exists())  # what the programs made is gone
            # Nobody has read a value of it.
            raster.open.return_value.__enter__.return_value.read.assert_not_called()
        self.assertEqual(seen, [("v3", True), ("v2", True)])
        report.rows({"frozen_version": "1", "finished": True, **found})
        return found

    def test_from_start_to_end(self):
        found = self.ended()
        self.assertIs(found["pass"], True)
        self.assertEqual(found["versions"]["v3"]["flow_runs"], 18)
        v2 = found["versions"]["v2"]
        self.assertEqual((v2["patch_ms"], v2["patches"]), (5.0, 123))
        # Every fifth of 16 x 500 start cells of 0.001 s.
        self.assertEqual(v2["speed_seconds"], 1.6)
        self.assertEqual(v2["speed_mark"], sample.mark([list(range(0, 500, 5))] * 16))
        self.assertIsNone(gate.refusal_of_counts({**found, "finished": True}))
        self.assertTrue(found["cpu"])

    def test_another_grid_or_no_patches_is_no_pass(self):
        for change in ({"grid": SystemExit("another grid")}, {"patches": None}):
            with self.subTest(change):
                found = self.ended(**change)
                self.assertIs(found["finished"], False)
                self.assertNotIn("pass", found)
            for name, value in self.old.items():
                setattr(run, name, value)

    def test_files_that_stay_are_a_fault(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sample.shutil, "rmtree"),
            self.assertRaisesRegex(SystemExit, "still there"),
        ):
            sample.gone(Path(folder))

    def test_the_counts_so_far_stay_when_the_time_is_over(self):
        """The file while version 2.0 still runs: its start cells, how many are done,
        and all of version 3.0."""
        said = "Number of release pixels:  900\n16 Processes started.\nMax. Nr. of Processes = 99\n"
        said += "\rCalculating Startcell: 1 of 9 = 1%\r" * 40
        with tempfile.TemporaryDirectory() as folder:
            log, result = Path(folder, "out"), Path(folder, "r.json")
            log.write_text(said)
            seen = []

            class Memory(mock.Mock):
                peak_mib, is_whole = 9.0, True

            def memory(each_minute):
                self.each_minute = each_minute
                return Memory()

            def third(code, work):
                run.FLOW.update(COUNTS)
                return work

            def second(code, work):
                run.NOW["said"] = [log]
                self.each_minute(200)
                seen.append(json.loads(result.read_text()))
                run.NOW["said"] = []
                return work

            with (
                mock.patch.multiple(run, run_v2=second, run_v3=third, say=mock.DEFAULT),
                mock.patch.object(run, "Memory", memory),
            ):
                run.both(Path(folder), Path(folder, "w"), 3, result, lambda *_: {"cells": 5})
        (found,) = seen
        self.assertIs(found["finished"], False)
        self.assertEqual(found["versions"]["v3"]["cells"], 5)
        one = found["versions"]["v2"]
        self.assertEqual((one["release_cells"], one["done_cells"], one["parts"]), (900, 40, 16))
        self.assertEqual(one["more_than_minutes"], 200)
        report.rows(found)

    def test_the_words_of_a_program_are_read_while_it_runs(self):
        code = (
            "import sys, time; print('Number of release pixels:  7', flush=True); sys.stdin.read()"
        )
        seen = []
        thread = threading.Thread(target=lambda: seen.append(self.wait_for_counts()))
        thread.start()
        real = subprocess.run

        def waits(words, **more):
            with subprocess.Popen(
                words, stdin=subprocess.PIPE, **{k: v for k, v in more.items() if k != "check"}
            ) as one:
                thread.join(20)
                one.communicate()
                return subprocess.CompletedProcess(words, one.returncode)

        with (
            mock.patch.object(run.subprocess, "run", waits),
            tempfile.TemporaryDirectory() as folder,
        ):
            done = run.child(code, Path(folder))
        self.assertIs(subprocess.run, real)
        self.assertEqual(seen, [{"release_cells": 7}])
        self.assertIn("pixels:  7", done.stdout)
        self.assertEqual(run.so_far(), {})
        run.FLOW.clear()

    def wait_for_counts(self):
        for _ in range(2000):
            if found := run.so_far():
                return found
            threading.Event().wait(0.01)
        return None


class OneVersionBreaks(unittest.TestCase):
    def ended(self, broken, fault, stage="sample"):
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
            mock.patch.object(run, "same_programs"),
            mock.patch.object(run, "passed_speed", return_value={"pass": True}),
            mock.patch.object(sample, "few_only", return_value={"v2": None, "v3": None}),
            mock.patch.object(sample, "counts_of_sample", return_value={}),
            mock.patch.object(run, "check", return_value=share),
            mock.patch.object(run, "Memory"),
            mock.patch.object(run, "say", said.append),
            mock.patch("builtins.print"),
        ):
            run.Memory.return_value.peak_mib = 1500.0
            result, counts = Path(folder, "r.json"), Path(folder, "c.json")
            words = ["run.py", "--code", folder, "--work", folder + "/w", "--stage", stage]
            with mock.patch.object(sys, "argv", [*words, "--result", str(result)]):
                code = (sample if stage == "sample" else run).main()
            with mock.patch.object(sys, "argv", ["report.py", str(result), str(counts)]):
                self.assertEqual(report.main(), 0)
            return code, json.loads(counts.read_text()), "\n".join(said)

    def test_the_other_one_stays_and_it_is_no_pass(self):
        for stage in ("sample", "full"):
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
        run.FLOW.clear()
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
            result.write_text(json.dumps({**json.loads(result.read_text()), "stage": 4}))
            said = subprocess.run(words, capture_output=True, text=True, check=True).stdout
            self.assertIn("on the made-up hill, before the square", said)
            self.assertNotIn("sample", said)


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
        for stage, number in (("1", ""), ("2", ""), ("3", "12345678901"), ("4", "")):
            self.assertIsNone(gate.refusal(self.MAIN, stage, number))
        for ref, stage, number in (
            ("refs/heads/agent/x", "1", ""),
            (self.MAIN, "3", ""),
            (self.MAIN, "3", "yes"),
            (self.MAIN, "3", "123/../456789"),
            (self.MAIN, "2", "12345678901"),
            (self.MAIN, "4", "12345678901"),
            (self.MAIN, "5", ""),
            (self.MAIN, "6", ""),
        ):
            with self.subTest(ref=ref, stage=stage, number=number):
                self.assertTrue(gate.refusal(ref, stage, number))

    def test_stage_5_waits_for_its_rule(self):
        self.assertIn("is not on main yet", gate.refusal(self.MAIN, "5", ""))
        environment = {"GITHUB_REF": self.MAIN, "STAGE": "5", "STAGE_2_RUN": ""}
        environment |= {"GITHUB_API_URL": "http://127.0.0.1:9", "GITHUB_REPOSITORY": "a/b"}
        done = subprocess.run(
            [sys.executable, str(TOOL / "gate.py")],
            env={**os.environ, **environment},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("is not on main yet", done.stdout + done.stderr)

    def test_a_wrong_number_is_told_which_one_is_right(self):
        address = "https://github.com/a/b/actions/runs/12345678901"
        for number in ("", "1", "#1", "12345", address, address + "/job/12345678901"):
            with self.subTest(number):
                said = gate.refusal(self.MAIN, "3", number)
                self.assertIn("the long number at the end of the run's address", said)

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

    COUNTS: ClassVar = {
        "stage": 2,
        "finished": True,
        "pass": True,
        "settings": trial.SETTINGS_V3,
        "full_square": {"minutes_before_factor": 200.0},
        "versions": {"v2": {"speed_seconds": 160.0, "speed_mark": "a" * 16}},
    }

    def test_the_counts_of_stage_2_have_what_the_speed_check_needs(self):
        self.assertIsNone(gate.refusal_of_counts(self.COUNTS))
        self.assertTrue(gate.refusal_of_counts({}))
        wrong = [{"settings": None}, {"settings": {**trial.SETTINGS_V3, "most_chunks": 500}}]
        wrong += [{"stage": 3}, {"finished": False}, {"pass": False}, {"full_square": {}}]
        wrong += [{"versions": {}}, {"versions": {"v2": {"speed_seconds": 160.0}}}]
        wrong += [{"versions": {"v2": {"speed_seconds": 0, "speed_mark": "a"}}}]
        for change in wrong:
            with self.subTest(change):
                self.assertTrue(gate.refusal_of_counts({**self.COUNTS, **change}))

    def test_the_counts_come_from_the_run_and_the_token_stays(self):
        """The file is at another host, after a redirect. That host gets no token."""
        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, "w") as file:
            file.writestr("counts.json", json.dumps(self.COUNTS))
        files = {"/zip": zipped.getvalue(), "/plain": json.dumps(self.COUNTS).encode()}
        kept, tokens = [], {}

        class Host(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                tokens[self.path] = self.headers["Authorization"]
                body = files.get(self.path, b"")
                if self.path.startswith("/run/artifacts"):
                    body = json.dumps({"artifacts": kept}).encode()
                self.send_response(302 if self.path.startswith("/to") else 200)
                self.send_header("Location", self.path.removeprefix("/to"))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        host = http.server.HTTPServer(("127.0.0.1", 0), Host)
        self.addCleanup(host.server_close)
        threading.Thread(target=host.serve_forever, daemon=True).start()
        self.addCleanup(host.shutdown)
        base = f"http://127.0.0.1:{host.server_port}"
        old = {"name": "counts.json", "expired": False, "created_at": "2026-12-31T21:00:00Z"}
        with mock.patch.dict(os.environ, GH_TOKEN="t"):
            self.assertEqual(gate.counts_of_run(f"{base}/run"), {})
            kept.append({**old, "archive_download_url": f"{base}/broken"})
            for name in ("/plain", "/zip"):
                kept[1:] = [{**old, "archive_download_url": f"{base}/to{name}"}]
                kept[1]["created_at"] = "2026-12-31T22:00:00Z"  # the newer one counts
                self.assertEqual(gate.counts_of_run(f"{base}/run"), self.COUNTS)
                self.assertEqual((tokens["/to" + name], tokens[name]), ("Bearer t", None))
            for one in kept:
                one["expired"] = True
            self.assertEqual(gate.counts_of_run(f"{base}/run"), {})

    def test_stage_3_gets_the_counts(self):
        good = {**self.GOOD, "head_sha": "a" * 40}
        with tempfile.TemporaryDirectory() as folder:
            words = {"STAGE": "3", "STAGE_2_RUN": "53020200276", "GITHUB_REF": self.MAIN}
            words |= {"GITHUB_API_URL": "http://x", "GITHUB_REPOSITORY": "a/b", "GH_TOKEN": "t"}
            for counts, code in ((self.COUNTS, 0), ({**self.COUNTS, "pass": False}, 1), ({}, 1)):
                with (
                    self.subTest(code),
                    mock.patch.dict(os.environ, {**words, "RUNNER_TEMP": folder}),
                    mock.patch.object(gate, "asked", return_value=json.dumps(good).encode()),
                    mock.patch.object(gate, "same_files", return_value=True),
                    mock.patch.object(gate, "counts_of_run", return_value=counts),
                    mock.patch("builtins.print"),
                ):
                    self.assertEqual(gate.main(), code)
                self.assertEqual(json.loads(Path(folder, "stage_2.json").read_text()), counts)

    @unittest.skipUnless((TOOL.parent.parent / gate.WORKFLOW).exists(), "no checkout here")
    def test_the_workflow(self):
        path = TOOL.parent.parent / gate.WORKFLOW
        text = path.read_text()
        starts = re.search(r"^on:\n((?:  .*\n)+)", text, re.MULTILINE).group(1)
        self.assertEqual(re.findall(r"^  (\w+):", starts, re.MULTILINE), ["workflow_dispatch"])
        self.assertIn('run-name: "' + gate.TITLE + '${{ inputs.stage }}"', text)
        self.assertNotIn("secrets.", text)
        self.assertNotRegex(text, r":\s*write\b")
        # The gate of each stage has the token, and may read the kept files with it.
        step = re.search(r"- name: May this stage start\n((?: {8}.*\n)+)", text).group(1)
        self.assertIn("GH_TOKEN: $" + "{{ github.token }}", step)
        self.assertNotIn("if:", step)
        self.assertRegex(text, r"\n {6}actions: read\n")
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


class Download(unittest.TestCase):
    """Stage 2 tries the download of stage 3 before its long part. Two stand-in hosts: the
    second one has the files, and refuses a request with a token, as the real one does."""

    def setUp(self):
        self.pages, self.bodies, self.asked, self.refuses = [[]], {}, [], set()
        test = self

        class Host(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.answer(self)

            def log_message(self, *_):
                pass

        self.hosts = [http.server.HTTPServer(("127.0.0.1", 0), Host) for _ in range(2)]
        for host in self.hosts:
            self.addCleanup(host.server_close)
            threading.Thread(target=host.serve_forever, daemon=True).start()
            self.addCleanup(host.shutdown)
        self.api, self.store = (f"http://127.0.0.1:{x.server_port}" for x in self.hosts)

    def answer(self, request):
        path, has_token = request.path, request.headers["Authorization"] is not None
        is_store = request.server is self.hosts[1]
        self.asked.append(("store" if is_store else "api", path, has_token))
        code, body = 200, self.bodies.get(path, b"")
        listed = re.fullmatch(r"/repos/a/b/actions/artifacts\?per_page=100&page=(\d+)", path)
        if has_token == is_store or (path in self.refuses and (is_store or listed)):
            code, body = 403, b"no"
        elif listed:
            number = int(listed[1]) - 1
            files = self.pages[number] if number < len(self.pages) else []
            body = json.dumps({"total_count": 9, "artifacts": files}).encode()
        elif not is_store:
            code = 302
        request.send_response(code)
        request.send_header("Location", self.store + path)
        # An answer that breaks off says that it is longer.
        request.send_header("Content-Length", str(len(body) + 9 * path.startswith("/cut")))
        request.end_headers()
        request.wfile.write(body)

    def file(self, name, body=b"made up", expired=False):
        path = f"/{name}/zip"
        self.bodies[path] = body
        address, size = self.api + path, len(body)
        found = {"name": name, "expired": expired, "size_in_bytes": size}
        return {**found, "archive_download_url": address}

    def started(self, stage="2") -> tuple[int, str]:
        words = {"STAGE": stage, "STAGE_2_RUN": "", "GITHUB_REF": Gate.MAIN, "GH_TOKEN": "t0ken"}
        words |= {"GITHUB_API_URL": self.api, "GITHUB_REPOSITORY": "a/b"}
        with mock.patch.dict(os.environ, words), mock.patch("builtins.print") as said:
            code = gate.main()
        text = "\n".join(str(x.args[0]) for x in said.call_args_list)
        for secret in ("t0ken", "http", "made up", "sheet"):
            self.assertNotIn(secret, text)
        return code, text

    def downloads(self):
        return [path for host, path, _ in self.asked if host == "store"]

    def test_it_works(self):
        self.pages = [[self.file("sheet.jpg", b"1" * 50), self.file("sheet.json", b"1" * 41)]]
        code, said = self.started()
        self.assertEqual(code, 0)
        self.assertIn("works: 41 bytes", said)
        self.assertEqual(self.downloads(), ["/sheet.json/zip"])  # the smallest one
        self.assertEqual([x[2] for x in self.asked], [True, True, False])

    def test_the_second_host_refuses(self):
        self.pages = [[self.file("sheet.jpg")]]
        self.refuses = {"/sheet.jpg/zip"}
        code, said = self.started()
        self.assertEqual(code, 1)
        self.assertIn("refused with 403", said)
        self.assertNotIn("may start", said)

    def test_the_token_goes_to_the_second_host(self):
        self.pages = [[self.file("sheet.jpg")]]
        request = gate.urllib.request.Request
        with mock.patch.object(request, "add_unredirected_header", request.add_header):
            code, said = self.started()
        self.assertEqual(self.asked[-1], ("store", "/sheet.jpg/zip", True))
        self.assertEqual(code, 1)
        self.assertIn("refused with 403", said)

    def test_no_kept_file(self):
        self.pages = [[self.file("image"), self.file("a.dockerbuild"), self.file("numbers.txt")]]
        for pages in ([[]], self.pages):
            self.pages = pages
            code, said = self.started()
            self.assertEqual(code, 0)
            self.assertIn("The download was not tried", said)
            self.assertIn("Stage 2 may start", said)
        self.assertEqual(self.downloads(), [])

    def test_an_expired_file(self):
        gone = self.file("sheet.jpg", b"1", expired=True)
        self.refuses = {"/sheet.jpg/zip"}
        self.pages = [[gone]]
        code, said = self.started()
        self.assertEqual((code, self.downloads()), (0, []))
        self.assertIn("The download was not tried", said)
        self.pages = [[gone, self.file("counts.json")]]
        self.assertEqual((self.started()[0], self.downloads()), (0, ["/counts.json/zip"]))

    def test_a_file_on_a_later_page(self):
        self.pages = [[self.file("image")], [self.file("counts.json")]]
        self.assertIn("works: 7 bytes", self.started()[1])

    def test_a_try_that_breaks(self):
        self.pages = [[self.file("sheet.jpg", b"")]]
        code, said = self.started()
        self.assertEqual(code, 1)
        self.assertIn("an empty file", said)
        self.pages = [[self.file("cut.jpg")]]
        code, said = self.started()
        self.assertEqual(code, 1)
        self.assertIn("IncompleteRead", said)
        self.pages = [[{"name": "sheet.jpg"}]]
        self.assertEqual(self.started()[0], 1)
        self.refuses = {"/repos/a/b/actions/artifacts?per_page=100&page=1"}
        self.assertEqual(self.started()[0], 1)

    def test_only_stage_2_tries_it(self):
        self.pages = [[self.file("sheet.jpg")]]
        self.assertEqual(self.started("1")[0], 0)
        self.assertEqual(self.started("3")[0], 1)
        self.assertEqual(self.asked, [])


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
        (base / "stage_2.json").write_text("{}")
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
        runs = [x.split("inside.sh ")[1] for x in said if x.startswith("run ")]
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
        two = ["install", "check", "sample", "speed /out/result.json"]
        self.assertEqual(self.started("2")[:2], (0, two))
        three = ["install", "speed /out/stage_2.json", "full"]
        self.assertEqual(self.started("3")[:2], (0, three))
        four = ["install", "self_hill", "self"]
        self.assertEqual(self.started("4")[:2], (0, four))

    def test_stage_4_stops_before_300_minutes(self):
        text = (TOOL / "runner.sh").read_text()
        limits = {name: int(x) for x, name in re.findall(r"contained (\d+) (\w+)", text)}
        self.assertLess(20 + limits["self_hill"] + limits["self"], 300)
        # By itself, before the container is ended from outside.
        setup = json.loads((TOOL / "self_check.json").read_text())
        self.assertLess(setup["limits"]["minutes"], limits["self"])

    def test_a_hill_that_fails_stops_stage_4(self):
        code, runs, *_ = self.started("4", 'case "$*" in *" self_hill") exit 1;; esac')
        self.assertEqual((code, runs), (1, ["install", "self_hill"]))

    def test_a_slow_machine_does_not_start_the_full_square(self):
        code, runs, *_ = self.started("3", 'case "$*" in *" speed "*) exit 1;; esac')
        self.assertEqual((code, runs), (1, ["install", "speed /out/stage_2.json"]))

    def test_all_steps_fit_into_the_time_of_the_workflow(self):
        text = (TOOL / "runner.sh").read_text()
        limits = {name: int(x) for x, name in re.findall(r"contained (\d+) (\w+)", text)}
        self.assertEqual(limits["full"] >= trial.MOST_MINUTES, True)
        self.assertLessEqual(20 + limits["speed"] + limits["full"], 345)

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
