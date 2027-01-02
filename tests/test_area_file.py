"""The reader of the drawn areas. Each area here is made up."""

import ast
import copy
import json
import math
import tempfile
import unittest
from dataclasses import fields, replace
from datetime import date
from pathlib import Path

from ski_planner import area_file, zone_join
from ski_planner.area_file import NotCovered, fingerprint
from ski_planner.places import (
    Band,
    Center,
    Line,
    Place,
    Route,
    Source,
    Station,
    Stop,
    TerrainClass,
    WinterAccess,
)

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

    def not_covered(self, value, **more):
        return self.ask(file(record(not_covered=value, **more))).drawn["w1"]

    def test_what_an_area_does_not_cover(self):
        """The texts as they are with their marks, also beside a broken area."""
        made = [{"text": " A made-up text. ", "way_missing": x} for x in (False, True)]
        want = tuple(NotCovered(" A made-up text. ", x) for x in (False, True))
        for more in ({}, {"legs": []}):
            plain = self.ask(file(record(**more))).drawn["w1"]
            full = self.not_covered(made, **more)
            self.assertEqual((plain.not_covered, full.not_covered), (None, want))
            self.assertEqual((full.area, full.fault), (plain.area, plain.fault))
            self.assertNotIn("made-up", repr(full) + repr(full.not_covered))

    def test_an_area_has_all_ways_only_when_each_text_says_so(self):
        good = {"text": "A text.", "way_missing": False}
        for whole in ([], [good], [good, good]):
            self.assertTrue(self.not_covered(whole).has_all_ways, whole)
        for bad in (
            *("A text.", "", {"text": "A text."}, good | {"way_missing": True}),
            *(good | {"way_missing": x} for x in (None, 0, 0.0, "false", "no", "", [], {})),
            *({"text": "A text.", "way_mising": False}, good | {"other": 1}),
            *({"text": "", "way_missing": False}, {"text": " ", "way_missing": False}),
        ):
            for texts in ([bad], [good, bad], [bad, good]):
                found = self.not_covered(texts)
                self.assertEqual(len(found.not_covered), len(texts))
                self.assertFalse(found.has_all_ways, bad)
        for bad in (None, "A text.", good, 7, [None], [good, 7], [good, {"way_missing": False}]):
            found = self.not_covered(bad)
            self.assertEqual((found.not_covered, found.has_all_ways), (None, False), bad)
        self.assertFalse(self.ask(file(record())).drawn["w1"].has_all_ways)
        twice = json.dumps(file(record(not_covered=[good])))
        twice = twice.replace('"way_missing": false', '"way_missing": true, "way_missing": false')
        self.assertFalse(self.ask(twice.encode()).drawn["w1"].has_all_ways)

    def test_the_sources_that_somebody_read(self):
        page, other = "https://example.invalid/1", "https://example.invalid/2"
        for good in ({page: True}, {page: False, other: True}, {}):
            found = self.ask(file(record(sources_read=good))).drawn["w1"]
            self.assertEqual(found.sources_read, good)
        bad = (None, True, 1, page, [page], [[page, True]], {page: 1}, {page: None}, {page: "true"})
        for value in (*bad, {page: True, other: "no"}, {" ": True}, {"": False}):
            found = self.ask(file(record(sources_read=value))).drawn["w1"]
            self.assertIsNone(found.sources_read, value)
            self.assertIsNone(found.fault)  # the area itself is good
        self.assertIsNone(self.ask(file(record())).drawn["w1"].sources_read)
        # The same address two times: nobody knows which one is right.
        text = json.dumps(file(record(sources_read={page: True})))
        twice = text.replace(f'{{"{page}": true}}', f'{{"{page}": true, "{page}": false}}')
        self.assertIn("false", twice)
        self.assertIsNone(self.ask(twice.encode()).drawn["w1"].sources_read)

    def test_the_route_that_it_was_drawn_for(self):
        """Letter by letter as it is there, so that an other one never fits."""
        for more in ({}, {"legs": []}):
            found = self.ask(file(record(drawn_for=" A text ", **more))).drawn["w1"]
            self.assertEqual(found.drawn_for, " A text ")
        for bad in (None, 7, ["a text"], True):
            self.assertIsNone(self.ask(file(record(drawn_for=bad))).drawn["w1"].drawn_for)

    def test_a_text_that_was_cut(self):
        """It is data beside the area, and it changes nothing else."""
        plain = self.ask(file(record())).drawn["w1"]
        for value, want in ((True, True), (False, False), (1, None), ("true", None), (None, None)):
            found = self.ask(file(record(text_was_cut=value))).drawn["w1"]
            self.assertIs(found.text_was_cut, want)
            self.assertEqual(replace(found, text_was_cut=None), plain)
        none = [{"route_id": "w2", "place_id": "p1", "text_was_cut": True}]
        self.assertIs(self.ask(file(none=none)).drawn["w2"].text_was_cut, True)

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


# Where the way goes, and the ground on it or beside it.
IN = {
    Place: {"name": "Other", "lat": 46.91, "lon": -121.71, "height_ft": 5001},
    Route: {
        "id": "w2",
        "name": "Other",
        "trailhead": None,
        "distance": "Other",
        "gain": "Other",
        "high_point": "Other",
        "turn_around": "Other",
        "steepest": "Other",
        "aspects": ("N",),
        "elevation_bands": (Band("below_treeline"),),
        "hazards": ("Other",),
        "sources_disagree": ("Other",),
    },
    WinterAccess: {"plowed": False, "text": "Other", "parking": None},
}
# Names and numbers of other things: who says it, when, and which forecast or station.
OUT = {
    Place: {
        "id": "p2",
        "center": Center("x", "x", "x"),
        "routes": (Route("w2", "Other", None, "low", ()),),
        "station": Station("x", "x"),
        "forecast": "none",
        "area": "Other",
    },
    Route: {
        "source_confidence": "high",
        "season": "Other",
        "good_for": "Other",
        # What we measured or read, for the choice of a day. The texts of the way count already.
        "climb_measured_ft": 1,
        "climb_published_ft": 1,
        "miles_up": 1.0,
        "terrain_class": TerrainClass("simple", "published"),
        "sources": (Source("x", "x", date(2027, 1, 1)),),
        # For the 3D view only. Somebody draws the area from the texts of the way, and not from it.
        "line": Line(((-150.5, 30.3), (-150.4, 30.3))),
    },
    WinterAccess: {"closures": ("x",)},
}


class TheFingerprint(unittest.TestCase):
    place = Place("p1", "Made up", 46.9, -121.7, 5000, None, ())
    route = Route(
        *("w1", "Made up", Stop("Start", 46.9, -121.7), "low", ()),
        winter_access=WinterAccess(text="Made up", parking=Stop("Winter", 46.8, -121.7)),
    )

    def other(self, kind, change):
        place, route = self.place, self.route
        if kind is Place:
            return fingerprint(replace(place, **change), route)
        if kind is WinterAccess:
            change = {"winter_access": replace(route.winter_access, **change)}
        return fingerprint(place, replace(route, **change))

    def test_somebody_has_decided_on_each_field_of_the_list(self):
        for kind in (Place, Route, WinterAccess):
            names = [*IN[kind], *OUT[kind]] + ["winter_access"] * (kind is Route)
            self.assertEqual(sorted(names), sorted(f.name for f in fields(kind)))

    def test_each_part_of_the_way_changes_it(self):
        found = {fingerprint(self.place, self.route)}
        count = 1
        for kind, changes in IN.items():
            for name, value in changes.items():
                found.add(self.other(kind, {name: value}))
                count += 1
                self.assertEqual(len(found), count, name)
        for change in ({"name": "Other"}, {"lat": 46.91}, {"lon": -121.71}, {"stand_in": "x"}):
            found.add(self.other(Route, {"trailhead": replace(self.route.trailhead, **change)}))
            parking = replace(self.route.winter_access.parking, **change)
            found.add(self.other(WinterAccess, {"parking": parking}))
            count += 2
            self.assertEqual(len(found), count, change)
        for band in (Band("below_treeline", low_ft=1), Band("below_treeline", high_ft=1)):
            found.add(self.other(Route, {"elevation_bands": (band,)}))
            count += 1
            self.assertEqual(len(found), count, band)
        for one in found:
            self.assertRegex(one, "^[0-9a-f]{64}$")

    def test_nothing_else_changes_it(self):
        for kind, changes in OUT.items():
            for name, value in changes.items():
                found = self.other(kind, {name: value})
                self.assertEqual(found, fingerprint(self.place, self.route), name)

    def test_it_stays_the_same_in_an_other_release(self):
        """With an other value each area that was drawn is refused. That must be a decision.
        The route has one of each kind inside it, so that a new field of a kind is seen too."""
        route = replace(self.route, elevation_bands=(Band("below_treeline", 4000, 5000),))
        want = "b11e484103a5ded927d5e7b57bfe93521635c56187c29ac5a05f247eef91a7f5"
        self.assertEqual(fingerprint(self.place, route), want)


class ItIsOff(unittest.TestCase):
    def test_it_has_no_way_out(self):
        allowed = {"json", "math", "collections.abc", "dataclasses", "pathlib", "ski_planner"}
        allowed |= {"hashlib", "ski_planner.places"}
        for node in ast.walk(ast.parse(Path(area_file.__file__).read_text())):
            if isinstance(node, ast.ImportFrom):
                self.assertIn(node.module, allowed)
            elif isinstance(node, ast.Import):
                self.assertLessEqual({a.name for a in node.names}, allowed)

    def test_it_takes_the_rule_of_the_join(self):
        self.assertEqual(area_file.BROKEN, zone_join.AREA_BROKEN)


if __name__ == "__main__":
    unittest.main()
