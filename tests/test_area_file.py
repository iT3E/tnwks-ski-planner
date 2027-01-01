"""The reader of the drawn areas. Each area here is made up."""

import ast
import copy
import json
import math
import tempfile
import unittest
from pathlib import Path

from ski_planner import area_file, zone_join

LINE = [[-121.7, 46.9], [-121.69, 46.91]]
RING = [[-121.7, 46.9], [-121.69, 46.9], [-121.69, 46.91]]


def leg(**more):
    return {"line": LINE, "width_ft": 330, "way": "made up", "miles": 0.8} | more


def record(way="w1", place="p1", **more):
    made = {"route_id": way, "place_id": place, "method_version": 2, "legs": [leg()]}
    return made | {"slopes": [{"name": "made up", "polygon": RING}]} | more


def file(*records, none=(), **more):
    return {"schema": 2, "corridors": list(records), "no_corridor": list(none)} | more


def without(made, key):
    return {k: v for k, v in made.items() if k != key}


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "made-up.json")

    def ask(self, made):
        data = made if isinstance(made, bytes) else json.dumps(made).encode()
        self.path.write_bytes(data)
        return area_file.load(self.path)

    def no_file(self, made):
        found = self.ask(made)
        self.assertEqual((found.drawn, found.fault), ({}, "area_broken"))

    def broken(self, bad):
        """Only this area is broken, and the one beside it is as before."""
        found = self.ask(file(record("good"), bad))
        self.assertIsNone(found.fault)
        self.assertIsNotNone(found.drawn["good"].area)
        self.assertEqual(found.drawn["w1"], area_file.Drawn("p1", None, "area_broken"))


class Areas(Case):
    def test_feet_in_the_file_are_metres_here(self):
        made = record(legs=[leg(), leg(width_ft=660), leg(width_ft=0.5)])
        before = copy.deepcopy(made)
        found = self.ask(file(made)).drawn["w1"]
        self.assertEqual((found.place_id, found.fault), ("p1", None))
        widths = [x.each_side_m for x in found.area.legs]
        for have, want in zip(widths, (100.584, 201.168, 0.1524), strict=True):
            self.assertAlmostEqual(have, want, 9)
        self.assertEqual([x.line for x in found.area.legs], [LINE] * 3)
        self.assertEqual(found.area.slopes, (RING,))
        self.assertEqual(made, before)

    def test_an_area_with_no_slope(self):
        found = self.ask(file(record(slopes=[]))).drawn["w1"]
        self.assertEqual((found.fault, found.area.slopes), (None, ()))

    def test_a_unit_that_is_missing_or_not_known(self):
        plain = without(leg(), "width_ft")
        for bad in (
            plain,
            plain | {"width": 330},
            plain | {"width_m": 100},
            plain | {"width_FT": 330},
            leg(width_m=100),
            leg(width_unit="ft"),
        ):
            self.broken(record(legs=[leg(), bad]))

    def test_a_width_that_is_no_good_number(self):
        for bad in (None, "330", "330 ft", True, [330], {}, 0, -330, 0.0, math.nan, math.inf):
            self.broken(record(legs=[leg(width_ft=bad), leg()]))
        self.broken(record(legs=[leg(width_ft=10**400)]))

    def test_a_line_that_is_no_line(self):
        for bad in (
            *(None, [], "x", 7, LINE[:1], [LINE[0], LINE[0]], [LINE[0], None]),
            *([LINE[0], [-121.7]], [LINE[0], ["-121.7", "46.9"]], [LINE[0], [-121.7, None]]),
            [[46.9, -121.7], [46.91, -121.69]],  # latitude first
            [LINE[0], [math.nan, 46.9]],
        ):
            self.broken(record(legs=[leg(), leg(line=bad)]))
        self.broken(record(legs=[without(leg(), "line")]))

    def test_a_slope_that_is_no_ring(self):
        for bad in (None, [], RING[:2], [RING], [RING[0], RING[0], RING[1]], "x"):
            self.broken(record(slopes=[{"polygon": RING}, {"polygon": bad}]))
        cross = [[-121.7, 46.9], [-121.69, 46.91], [-121.69, 46.9], [-121.7, 46.91]]
        self.broken(record(slopes=[{"polygon": cross}]))
        self.broken(record(slopes=[{"name": "made up"}]))

    def test_a_part_that_is_lost(self):
        for bad in (
            *(without(record(), k) for k in ("legs", "slopes", "method_version")),
            *(record(legs=x) for x in ([], None, {}, [None], [LINE])),
            *(record(slopes=x) for x in (None, {}, [None], [RING])),
            *(record(method_version=x) for x in (1, 3, "2", True, None, 2.0)),
        ):
            self.broken(bad)

    def test_two_values_for_one_name(self):
        text = json.dumps(file(record("good"), record()))
        two = text.replace('"width_ft": 330', '"width_ft": 330, "width_ft": 660')
        self.assertEqual(text.count('"width_ft"') * 2, two.count('"width_ft"'))
        cut = two.replace('"width_ft": 330, "width_ft": 660', '"width_ft": 330', 1)
        found = self.ask(cut.encode())
        self.assertIsNotNone(found.drawn["good"].area)
        self.assertEqual(found.drawn["w1"].fault, "area_broken")
        self.no_file(text.replace('"schema": 2', '"schema": 1, "schema": 2').encode())

    def test_what_an_area_does_not_cover(self):
        """The texts as they are, also beside a broken area. A list that is not whole is none."""
        texts = ["A made-up text.", "", " An other one. "]
        for more in ({}, {"legs": []}):
            plain = self.ask(file(record(**more))).drawn["w1"]
            full = self.ask(file(record(not_covered=texts, **more))).drawn["w1"]
            self.assertEqual((plain.not_covered, full.not_covered), (None, tuple(texts)))
            self.assertEqual((full.area, full.fault), (plain.area, plain.fault))
            self.assertNotIn("made-up", repr(full))
        self.assertEqual(self.ask(file(record(not_covered=[]))).drawn["w1"].not_covered, ())
        for bad in (None, "A text.", {"a": 1}, 7, ["A text.", None], ["A text.", 7]):
            found = self.ask(file(record(not_covered=bad))).drawn["w1"]
            self.assertEqual((found.not_covered, found.fault), (None, None))

    def test_a_way_with_no_area_is_named(self):
        found = self.ask(file(record(), none=[{"route_id": "w2", "place_id": "p1", "why": "x"}]))
        self.assertEqual(found.drawn["w2"], area_file.Drawn("p1", None, "area_missing"))
        self.assertIsNotNone(found.drawn["w1"].area)

    def test_a_file_that_is_not_right_gives_nothing(self):
        for bad in (b"", b"{", b"\xff\xfe", b"null", b"[]", b"7", b"[" * 100000):
            self.no_file(bad)
        for schema in (1, 3, None, "2", True, 2.0):
            self.no_file(file(record(), schema=schema))
        for name in ("schema", "corridors", "no_corridor"):
            self.no_file(without(file(record()), name))
            self.no_file(file(record()) | {name: {}})
        self.assertEqual(area_file.load(Path("/no/file")).fault, "area_broken")
        self.assertEqual(area_file.load(self.path.parent).fault, "area_broken")

    def test_an_area_with_no_id_stops_the_file(self):
        for bad in (None, "", " ", 7):
            self.no_file(file(record("good"), record(bad)))
            self.no_file(file(record("good"), record(place=bad)))
            self.no_file(file(record("good"), none=[{"route_id": bad, "place_id": "p1"}]))
        for bad in (None, {}, [], "x"):
            self.no_file(file(record("good"), bad))
        self.no_file(file(record(), record(place="p2")))
        self.no_file(file(record(), none=[{"route_id": "w1", "place_id": "p1"}]))

    def test_the_text_of_an_answer_shows_no_area(self):
        found = self.ask(file(record("way-7", "place-7")))
        for text in (repr(found), repr(found.drawn["way-7"])):
            self.assertNotIn("121", text)
            self.assertNotIn("-7", text)


class ItIsOff(unittest.TestCase):
    def test_it_has_no_way_out(self):
        allowed = {"json", "math", "collections.abc", "dataclasses", "pathlib", "ski_planner"}
        for node in ast.walk(ast.parse(Path(area_file.__file__).read_text())):
            if isinstance(node, ast.ImportFrom):
                self.assertIn(node.module, allowed)
            elif isinstance(node, ast.Import):
                self.assertLessEqual({a.name for a in node.names}, allowed)

    def test_it_takes_the_rule_of_the_join(self):
        self.assertEqual(area_file.BROKEN, zone_join.AREA_BROKEN)


if __name__ == "__main__":
    unittest.main()
