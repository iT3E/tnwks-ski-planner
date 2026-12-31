"""The check of the terrain model (tools/terrain_model). No package, no network."""

import configparser
import copy
import json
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
        "v2": {"minutes": 5.0, "peak_memory_mib": 2000},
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

    def test_the_log_gives_two_counts_and_nothing_else(self):
        said = "12:00 Number of release cells: 900\nused Cores/Processes/Chunks: 4/4/18\n"
        said += "Number of release cells: 1200\nused Cores/Processes/Chunks: 4/4/24\nclass 3: 50\n"
        self.assertEqual(trial.flow_counts(said), {"release_cells": 1200, "chunks": 24})
        self.assertEqual(trial.flow_counts("nothing"), {})

    def test_a_small_need_passes_and_each_limit_stops(self):
        self.assertTrue(trial.verdict(self.SMALL, self.SIDES, 8192)["pass"])
        for version, values in (
            ("v3", {"minutes": 25.0}),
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

    def test_the_trial_reads_no_public_map(self):
        def version_3(code, work):
            run.FLOW.update(release_cells=8000, chunks=160)
            return work

        before = copy.deepcopy(run.FROZEN)
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(run, "run_v3", version_3),
            mock.patch.object(run, "run_v2", lambda code, work: work),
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
        self.assertEqual(self.started("2")[:2], (0, ["install", "tile"]))
        self.assertEqual(self.started("3")[:2], (0, ["install", "full"]))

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
