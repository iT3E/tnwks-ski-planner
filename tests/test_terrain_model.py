"""The check of the terrain model (tools/terrain_model). No package, no network."""

import configparser
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "terrain_model"
sys.path.insert(0, str(TOOL))

import compare
import run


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


if __name__ == "__main__":
    unittest.main()
