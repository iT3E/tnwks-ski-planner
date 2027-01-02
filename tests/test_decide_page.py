"""The page "Resort or backcountry?" and the server use the same names and the same start values."""

import re
import unittest
from pathlib import Path

import fakes  # noqa: F401

from ski_planner import day_call
from ski_planner.web import day_call_page, day_call_sample

WEB = Path(__file__).resolve().parent.parent / "web/src"
FILE = WEB / "lib/decide.ts"
LOGIC = FILE.read_text() if FILE.is_file() else ""


def rows(name):
    """The rows of texts in one list of the page."""
    block = re.search(rf"export const {name}\b.*?= \[\n(.*?)\n\]", LOGIC, re.DOTALL)[1]
    return [re.findall(r'"([^"]*)"', line) for line in block.splitlines()]


@unittest.skipUnless(FILE.is_file(), "the image has no source of the page")
class SameOnBothSides(unittest.TestCase):
    def test_labels_and_start_weights(self):
        server = [[f, day_call.LABELS[f], str(w)] for f, w in day_call.DEFAULT_WEIGHTS.items()]
        self.assertEqual(rows("FACTORS"), server)

    def test_the_invented_resorts(self):
        self.assertEqual(rows("SAMPLE_RESORTS"), [list(r) for r in day_call_sample.RESORTS.items()])

    def test_limits_of_a_question(self):
        self.assertIn(f"const MAX_PASSES = {day_call_page.MAX_PASSES};", LOGIC)
        self.assertIn("{1," + str(day_call_page.MAX_ID) + "}", LOGIC)

    def test_addresses(self):
        hook = (WEB / "components/use-decide.ts").read_text()
        self.assertIn(f'"{day_call_page.PATH}"', hook)
        self.assertIn(f'"{day_call_page.SAMPLE_PATH}"', hook)


if __name__ == "__main__":
    unittest.main()
