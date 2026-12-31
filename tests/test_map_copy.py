"""The map copy of a resort: what is on the page, and what stays out."""

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("osm_snapshot", ROOT / "tools/osm_snapshot.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)
RUN = {"piste:type": "downhill", "piste:difficulty": "expert"}
UNGROOMED = RUN | {"piste:grooming": "backcountry"}
BEAR_PITS = "way/147068147"


class MapCopy(unittest.TestCase):
    def test_the_grooming_backcountry_leaves_a_line_out(self):
        self.assertIsNone(tool.why_not(RUN, "way/1"))
        self.assertEqual(tool.why_not(UNGROOMED, "way/1"), "backcountry")

    def test_an_exception_takes_away_that_one_hint_only(self):
        self.assertIsNone(tool.why_not(UNGROOMED, BEAR_PITS))
        for more, reason in (
            ({"access": "no"}, "no access"),
            ({"access": "private"}, "no access"),
            ({"disused": "yes"}, "not in use"),
            ({"backcountry": "yes"}, "backcountry"),
            ({"name": "Bear Pits Backcountry"}, "backcountry"),
            ({"piste:type": "skitour"}, "piste type skitour"),
        ):
            with self.subTest(more):
                self.assertEqual(tool.why_not(UNGROOMED | more, BEAR_PITS), reason)

    def test_the_copy_of_crystal_has_the_exceptions_and_no_other_backcountry(self):
        copy = json.loads((ROOT / "mountains/crystal-mountain.osm.json").read_text())
        runs = {r["id"]: r for r in copy["runs"]}
        self.assertEqual(len(runs), 141)
        self.assertEqual(
            {runs[key]["name"]: runs[key]["level"] for key in tool.IN_BOUNDS},
            {"Bear Pits": "expert", "Niagaras": "expert", "Snorting Elk Bowl": "expert"},
        )
        out = {x["id"]: x["name"] for x in copy["left_out"]}
        self.assertIn("I-5", out.values())
        self.assertFalse(out.keys() & runs.keys())


if __name__ == "__main__":
    unittest.main()
