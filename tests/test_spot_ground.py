"""The ground of a real place for the 3D view. Each hill, file and place here is made up."""

import ast
import contextlib
import hashlib
import io
import json
import math
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from test_elevation_file import CELL, NORTH, WEST, degrees, tiff
from test_sample_land import heights_of

from ski_planner import area_file, place_weather, place_zones, places, spot_ground

ROOT = Path(__file__).resolve().parent.parent
SIDE = 420  # cells of the made-up file
MID_E, MID_N = WEST + SIDE * CELL / 2, NORTH - SIDE * CELL / 2
GROUND = {"title": "Made-up ground", "url": "https://example.org/ground", "date": "2026-05-01"}
PHOTOS = {"title": "Made-up photos", "url": "https://example.org/photos", "date": "2026-06-01"}


def hill(east, north):
    x, y = east - MID_E, north - MID_N
    return 1500 + 0.30 * x + 0.17 * y + 250 * math.exp(-((x - 300) ** 2 + y * y) / 500**2)


ROWS = [
    [hill(WEST + (c + 0.5) * CELL, NORTH - (r + 0.5) * CELL) for c in range(SIDE)]
    for r in range(SIDE)
]


def at(x, y):
    """Longitude and latitude of a point, in meters of the grid from the middle of the file."""
    lon, lat = degrees(MID_E + x, MID_N + y)
    return [round(lon, 7), round(lat, 7)]


KNOWN = [
    {"lon": p[0], "lat": p[1], "height_m": hill(MID_E + x, MID_N + y), "datum": "WGS84"}
    for x, y in ((-1500, 900), (1200, 1400), (700, -1600))
    for p in (at(x, y),)
]


def route(name, line=None, **more):
    source = {"title": "Made up", "url": "https://example.org/", "read_on": "2027-01-01"}
    found = {"id": name, "name": f"Name of {name}", "trailhead": None, "source_confidence": "low"}
    return found | {"sources": [source]} | ({"line": line} if line else {}) | more


def entry(name, routes, x=0, y=0):
    lon, lat = at(x, y)
    return {
        "id": name,
        "name": f"Secret {name}",
        "lat": lat,
        "lon": lon,
        "height_ft": 5000,
        "center": "not_known",
        "routes": routes,
    }


UP = {"up": [at(-400, -300), at(0, 50), at(300, 0)], "down": [at(300, 0), at(-400, -300)]}


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.out = self.folder / "land"
        self.places(
            entry("one", [route("east", UP), route("north")]), entry("two", [route("bare")])
        )
        self.tile()

    def write(self, name, data):
        (self.folder / name).write_text(json.dumps(data))

    def places(self, *entries):
        self.write("places.json", {"schema": 1, "places": list(entries)})

    def tile(self, rows=ROWS, name="a.tif", source=GROUND, known=KNOWN, also=(), **more):
        """One elevation file with its entry in the list and its source. also: other entries."""
        body = tiff(rows, strip=40, **more)
        (self.folder / name).write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        west, south = at(-SIDE * 5 + 15, -SIDE * 5 + 15)
        east, north = at(SIDE * 5 - 15, SIDE * 5 - 15)
        listed = {
            "file": name,
            "sha256": sha,
            "box": [west, south, east, north],
            "known": known,
            "stated": {},
        }
        self.write("elevation.json", {"schema": 1, "files": [*also, listed]})
        self.write("sources.json", {"schema": 1, "files": {sha: source} if source else {}})
        return listed

    def run_it(self, *ids, trees=False):
        files = {"--places": "places", "--elevation": "elevation", "--sources": "sources"}
        args = [x for k, v in files.items() for x in (k, str(self.folder / f"{v}.json"))]
        args += ["--out", str(self.out), *(["--trees", str(self.folder)] if trees else [])]
        said, wrong = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(wrong):
            code = spot_ground.main([*args, *ids])
        self.said, self.wrong = said.getvalue(), wrong.getvalue()
        return code

    def about(self, name):
        return json.loads((self.out / f"{name}.json").read_text())

    def files(self):
        return {f.name: f.read_bytes() for f in self.out.iterdir()} if self.out.is_dir() else {}

    def fault(self, name, code, **more):
        """This place gets no files, and the other one keeps its own."""
        self.assertEqual(self.run_it(name, **more), 1)
        self.assertEqual(self.wrong, f"{name}: no view, {code}\n")
        self.assertNotIn(f"{name}.json", self.files())
        self.assertNotIn(f"{name}.bin", self.files())


class TheGround(Case):
    def test_each_height_is_at_its_place(self):
        self.assertEqual(self.run_it("one"), 0)
        about, body = self.about("one"), (self.out / "one.bin").read_bytes()
        rows, land = heights_of(about, body), spot_ground.land_of(self.place("one"))
        size, grid = about["heights"], spot_ground.utm.to_grid(10)
        self.assertEqual((size["cell"], size["nx"], size["ny"]), (10, 301, 301))
        self.assertEqual(len(body), 2 * 301 * 301)
        worst = 0.0
        for j in range(0, size["ny"], 9):  # from the south
            for i in range(0, size["nx"], 7):  # from the west
                lon, lat = land.degrees(-land.half_x + i * 10, -land.half_y + j * 10)
                worst = max(worst, abs(rows[j][i] + size["low_m"] - hill(*grid(lon, lat))))
        self.assertLess(worst, 0.3)

    def place(self, name):
        data = json.loads((self.folder / "places.json").read_text())["places"]
        return places.one(next(x for x in data if x["id"] == name))

    def test_the_lines_lie_on_the_same_plane(self):
        self.run_it("one")
        about = self.about("one")
        (line,) = about["routes"]  # the route with no line has none
        self.assertEqual((line["id"], line["name"]), ("east", "Name of east"))
        land, grid = spot_ground.land_of(self.place("one")), spot_ground.utm.to_grid(10)
        for field, side in (("points", "up"), ("down", "down")):
            flat = line[field]
            self.assertEqual(len(flat), 2 * len(UP[side]))
            for x, y, p in zip(flat[::2], flat[1::2], UP[side], strict=True):
                self.assertLess(math.dist(grid(*land.degrees(x, y)), grid(*p)), 1)

    def test_a_line_is_a_sketch_unless_the_entry_says_no(self):
        for said, shown in (({}, True), ({"sketch": True}, True), ({"sketch": False}, False)):
            self.places(entry("one", [route("east", {"up": UP["up"]} | said)]))
            self.assertEqual(self.run_it("one"), 0)
            (line,) = self.about("one")["routes"]
            self.assertEqual((line["sketch"], line["down"]), (shown, None))

    def test_a_place_with_no_line_has_a_view(self):
        self.assertEqual(self.run_it("two"), 0)
        about = self.about("two")
        self.assertEqual((about["routes"], about["runs"], about["lifts"]), ([], [], []))
        self.assertEqual((about["half_x"], about["half_y"]), (1500, 1500))
        self.assertEqual(about["ground_sources"], [{k: GROUND[k] for k in ("title", "url")}])
        self.assertEqual((about["map_date"], about["trees"]), (GROUND["date"], None))

    def test_the_file_of_the_usgs_way(self):
        """EPSG 6339 is NAD83(2011). The reader moves the grid, and this command does not."""
        known = [p | {"datum": "NAD83(2011)"} for p in KNOWN]
        self.tile(known=known, geo={3072: 6339})
        self.assertEqual(self.run_it("one"), 0, self.wrong)

    def test_a_larger_land_has_larger_cells_and_an_end(self):
        size = {}
        for x in (1000, 5000, 9000, 12000):
            line = {"up": [at(-400, 0), at(x, x / 2)]}
            size[x] = spot_ground.land_of(places.one(entry("one", [route("east", line)])))
        cells = [land.cell for land in size.values()]
        self.assertEqual(cells, sorted(cells))
        self.assertGreater(cells[-1], cells[0])
        for land in size.values():
            self.assertLessEqual(math.prod(land.size(land.cell)), spot_ground.mountains.MOST_CELLS)
        whole = spot_ground.Land(45, -121, spot_ground.MOST_HALF, spot_ground.MOST_HALF)
        self.assertLess(whole.cell, 51)  # the largest land has a cell too
        self.places(entry("one", [route("east", {"up": [at(0, 0), at(30_000, 0)]})]))
        self.fault("one", "land_too_large")


class TheSameAndAlone(Case):
    def test_two_times_gives_the_same_bytes(self):
        self.assertEqual(self.run_it("one", "two"), 0)
        first = self.files()
        self.assertEqual(json.loads(first["index.json"]), ["one", "two"])
        self.assertEqual(
            set(first),
            {f"{n}.{k}" for n in ("one", "two") for k in ("json", "bin")} | {"index.json"},
        )
        self.assertEqual(self.run_it("two", "one"), 0)
        self.assertEqual(self.files(), first)

    def test_a_new_entry_changes_no_other_place(self):
        self.run_it("one", "two")
        before, first = self.files(), json.loads((self.folder / "elevation.json").read_text())
        data = json.loads((self.folder / "places.json").read_text())["places"]
        self.places(*data, entry("new", [route("west", UP)]))
        # A new file at the end of the list, as for a new part of the land.
        raised = [[h + 1000 for h in row] for row in ROWS]
        known = [p | {"height_m": p["height_m"] + 1000} for p in KNOWN]
        self.tile(raised, "b.tif", known=known, also=first["files"])
        self.assertEqual(self.run_it("new"), 1)  # the first file of the list has no source now
        sources = {f["sha256"]: GROUND for f in first["files"]}
        self.write("sources.json", {"schema": 1, "files": sources})
        self.assertEqual(self.run_it("new"), 0)
        after = self.files()
        self.assertEqual(json.loads(after["index.json"]), ["new", "one", "two"])
        self.assertEqual(
            {k: after[k] for k in before if k != "index.json"},
            {k: v for k, v in before.items() if k != "index.json"},
        )

    def test_a_failed_place_leaves_the_others_alone(self):
        far = entry("far", [route("east", {"up": [at(1400, 0), at(1900, 0)]})], x=1900)
        broken = entry("broken", []) | {"lat": "x"}
        data = json.loads((self.folder / "places.json").read_text())["places"]
        self.places(far, broken, *data)
        self.assertEqual(self.run_it("far", "broken", "one", "nobody", "two"), 1)
        self.assertEqual(json.loads(self.files()["index.json"]), ["one", "two"])
        said = self.wrong.splitlines()
        self.assertEqual(said[0], "far: no view, no_elevation_file_for_this_land")
        self.assertEqual(said[1], "broken: no view, entry_broken (wrong_number_of_routes)")
        self.assertEqual(said[2], "nobody: no view, place_not_in_the_list")
        self.assertEqual(len(self.said.splitlines()), 2)
        for text in (self.said, self.wrong):  # no name and no point of a place
            self.assertNotIn("Secret", text)
            self.assertNotRegex(text, r"\d\d\.\d{3}")

    def test_after_a_fault_no_old_picture_stays(self):
        self.run_it("one", "two")
        self.places(entry("two", [route("bare")]))
        self.fault("one", "place_not_in_the_list")
        self.assertEqual(json.loads(self.files()["index.json"]), ["two"])

    def test_an_input_for_all_that_is_wrong_changes_nothing(self):
        self.run_it("one")
        before = self.files()
        for name, code in (
            ("places", "place_list_broken"),
            ("elevation", "elevation_list_broken"),
            ("sources", "sources_broken"),
        ):
            file = self.folder / f"{name}.json"
            good = file.read_bytes()
            for bad in (b"{", b"{}", b"[]", None):
                file.write_bytes(bad) if bad else file.unlink()
                self.assertEqual(self.run_it("one"), 2, (name, bad))
                self.assertIn(code, self.wrong)
                self.assertEqual(self.files(), before)
            file.write_bytes(good)

    def test_an_id_is_no_way_out_of_the_folder(self):
        for bad, code in (("../one", "place_not_in_the_list"), ("index", "id_is_reserved")):
            self.places(entry(bad, [route("bare")]), entry("two", [route("bare")]))
            self.run_it("two")
            before = self.files()
            self.assertEqual(self.run_it(bad), 1)
            self.assertIn(code, self.wrong)
            self.assertEqual(self.files(), before)

    def test_the_same_id_two_times(self):
        self.places(entry("one", [route("east")]), entry("one", [route("west")]))
        self.fault("one", "place_two_times_in_the_list")


class NoSourceNoFolder(Case):
    def test_an_elevation_file_with_no_source(self):
        self.tile(source=None)
        self.fault("one", "elevation_has_no_source")
        self.assertEqual(self.files(), {})

    def test_a_source_needs_all_of_it(self):
        bad = [{k: v for k, v in GROUND.items() if k != name} for name in GROUND]
        bad += [
            GROUND | {"title": ""},
            GROUND | {"title": " "},
            GROUND | {"url": "http://example.org/"},
        ]
        bad += [
            GROUND | {"url": "javascript:alert(1)"},
            GROUND | {"date": "May"},
            GROUND | {"more": "x"},
        ]
        for source in bad:
            self.tile(source=source)
            self.assertEqual(self.run_it("one"), 2, source)
            self.assertIn("sources_broken", self.wrong)
            self.assertEqual(self.files(), {})


class TheFile(Case):
    """The check is the one of the avalanche part. A file that it refuses gives no picture."""

    def test_an_other_file_under_the_same_name(self):
        self.run_it("one")
        (self.folder / "a.tif").write_bytes(tiff([[h + 1 for h in row] for row in ROWS], strip=40))
        self.fault("one", "elevation_is_an_other_file")
        (self.folder / "a.tif").unlink()
        self.fault("one", "elevation_is_an_other_file")

    def test_a_known_point_that_misses(self):
        for more, is_good in ((4.9, True), (5.1, False)):
            self.tile(known=[KNOWN[0] | {"height_m": KNOWN[0]["height_m"] + more}, *KNOWN[1:]])
            if is_good:
                self.assertEqual(self.run_it("one"), 0)
            else:
                self.fault("one", "known_point_missed")

    def test_a_hole_in_the_land(self):
        rows = [row[:] for row in ROWS]
        rows[SIDE // 2 + 90][SIDE // 2 + 90] = -9999.0
        self.tile(rows)
        self.fault("one", "ground_has_a_hole")


class Trees(Case):
    def trees(self, **more):
        land = spot_ground.land_of(places.one(entry("one", [route("east", UP)])))
        nx, ny = land.size(land.tree_cell)
        about = {k: getattr(land, k) for k in ("lat", "lon", "half_x", "half_y")}
        about |= {"nx": nx, "ny": ny, "photo_year": "2026", "source": PHOTOS}
        self.cover = bytes(i % 251 for i in range((nx * ny + 3) // 4))
        self.write("one.trees.json", {k: v for k, v in (about | more).items() if v is not None})
        (self.folder / "one.trees.bin").write_bytes(zlib.compress(self.cover))

    def test_trees_with_their_source(self):
        self.trees()
        self.assertEqual(self.run_it("one", "two", trees=True), 0)
        about, body = self.about("one"), (self.out / "one.bin").read_bytes()
        self.assertEqual(about["trees"], {"cell": 5, "nx": 601, "ny": 601, "photo_year": "2026"})
        self.assertEqual(body[2 * 301 * 301 :], self.cover)
        titles = [s["title"] for s in about["ground_sources"]]
        self.assertEqual(titles, [GROUND["title"], PHOTOS["title"]])
        self.assertIsNone(self.about("two")["trees"])  # no file, no trees, and a view

    def test_trees_that_do_not_fit(self):
        for more in ({"lat": 45.0}, {"nx": 600}, {"half_x": 1600}):
            self.trees(**more)
            self.fault("one", "trees_of_an_other_land", trees=True)
        for more in (
            {"source": None},
            {"source": PHOTOS | {"url": "http://x.org"}},
            {"photo_year": None},
            {"photo_year": ""},
        ):
            self.trees(**more)
            self.fault("one", "trees_broken", trees=True)
        self.trees()
        for bad in (b"x", zlib.compress(self.cover[:-1]), zlib.compress(self.cover + b"x")):
            (self.folder / "one.trees.bin").write_bytes(bad)
            self.fault("one", "trees_broken", trees=True)


class NothingElse(Case):
    def test_the_line_is_in_no_answer_and_no_fingerprint(self):
        """A new line asks for no new look at an area and makes no answer of the zones old."""
        plain = places.one(entry("one", [route("east")]))
        drawn = places.one(entry("one", [route("east", UP)]))
        self.assertIsNotNone(drawn.routes[0].line)
        self.assertEqual(place_weather.as_listed(drawn), place_weather.as_listed(plain))
        self.assertEqual(place_zones.form_of_place(drawn), place_zones.form_of_place(plain))
        both = [area_file.fingerprint(p, p.routes[0]) for p in (plain, drawn)]
        self.assertEqual(*both)
        self.assertNotIn(str(UP["up"][0][0]), repr(drawn.routes[0]))

    def test_a_line_that_is_broken(self):
        good = UP["up"]
        bad = [
            {},
            [],
            "x",
            {"up": good[:1]},
            {"up": [[1, 2], good[0]]},
            {"up": [p[::-1] for p in good]},
        ]
        bad += [{"up": good, "down": []}, {"up": good, "sketch": 0}, {"up": good, "more": 1}]
        bad += [{"up": [[*p, 1] for p in good]}, {"up": [[True, 45.0], good[0]]}]
        bad += [{"up": good * places.MAX_LINE}]
        for line in bad:
            with self.assertRaisesRegex(places.PlaceError, "wrong_line$"):
                places.one(entry("one", [route("east") | {"line": line}]))
        self.assertIsNone(places.one(entry("one", [route("east") | {"line": None}])).routes[0].line)

    def test_no_rule_reads_the_picture(self):
        """Neither side knows the other: the picture feeds no class, no caution and no rank."""
        for file in (ROOT / "ski_planner").rglob("*.py"):
            names = {
                name
                for node in ast.walk(ast.parse(file.read_text()))
                for name in (
                    [f"{node.module}.{x.name}" for x in node.names]
                    if isinstance(node, ast.ImportFrom)
                    else [x.name for x in node.names]
                    if isinstance(node, ast.Import)
                    else []
                )
            }
            if file.name == "spot_ground.py":
                self.assertFalse([n for n in names if "backcountry" in n or "slope" in n], names)
            else:
                self.assertFalse([n for n in names if "spot_ground" in n], file)

    def test_it_asks_nobody(self):
        with mock.patch("socket.socket", side_effect=AssertionError):
            self.assertEqual(self.run_it("one"), 0)


if __name__ == "__main__":
    unittest.main()
