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
        for (
            x,
            land,
        ) in size.items():  # 1,000 m of land around the lines, and not more than 100 m over
            points = [land.plane(*p) for p in (at(-400, 0), at(x, x / 2))]
            for i, half in enumerate((land.half_x, land.half_y)):
                most = max(abs(p[i]) for p in points)
                self.assertGreaterEqual(half, most + 1000)
                self.assertLessEqual(half, max(1500, most + 1100))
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

    def coarse(self, cell):
        side = round(SIDE * CELL / cell)
        rows = [
            [hill(WEST + (c + 0.5) * cell, NORTH - (r + 0.5) * cell) for c in range(side)]
            for r in range(side)
        ]
        self.tile(rows, tags={33550: (12, [cell, cell, 0.0])})

    def test_a_file_with_larger_cells(self):
        """The land would look smoother than it is, and no text would say so."""
        for cell in (10.01, 12.0, 30.0):
            self.run_it("one")
            self.coarse(cell)
            self.fault("one", f"ground_too_coarse ({cell:g} m)")
        for cell in (10.0005, 9.0):  # a rounded number, and a finer file
            self.coarse(cell)
            self.assertEqual(self.run_it("one"), 0, self.wrong)
            self.assertIn(f", read from cells of {cell:g} m, ", self.said)

    def test_ground_that_does_not_fit_the_form(self):
        """The heights of two cells side by side have a limit in the file of the page."""
        rows = [[h + 1900 for h in row] for row in ROWS]
        for r in range(190, 230):
            for c in range(65, 95):  # to the west, on the land of "one" and "two" only
                rows[r][c] = 1.0 if (r // 3 + c // 3) % 2 else 4390.0
        listed = json.loads((self.folder / "places.json").read_text())["places"]
        self.places(*listed, entry("next", [route("bare")], x=450))
        self.assertEqual(self.run_it("one", "two", "next"), 0, self.wrong)
        before = self.files()
        known = [p | {"height_m": p["height_m"] + 1900} for p in KNOWN]
        self.tile(rows, "b.tif", known=known)
        self.assertEqual(self.run_it("one", "next"), 1)
        self.assertEqual(self.wrong, "one: no view, ground_too_steep\n")
        after = self.files()
        self.assertEqual(json.loads(after["index.json"]), ["next", "two"])
        self.assertFalse({"one.json", "one.bin"} & set(after))
        self.assertEqual(after["two.bin"], before["two.bin"])
        self.assertNotEqual(after["next.json"], before["next.json"])  # made in this run
        self.tile()
        self.assertEqual(self.run_it("one", "two"), 0)


class TheFolder(Case):
    """What is in the folder while a run writes, and after one that broke."""

    def named(self):
        return json.loads((self.out / "index.json").read_text())

    def new_input(self):
        """All is good, and then the ground is 100 m higher."""
        self.assertEqual(self.run_it("one", "two"), 0)
        known = [p | {"height_m": p["height_m"] + 100} for p in KNOWN]
        self.tile([[h + 100 for h in row] for row in ROWS], known=known)

    def test_a_stopped_run(self):
        """Killed before each write, so at each place where the disk changes."""
        write, steps = spot_ground._write, 0
        while True:
            self.tile()
            self.new_input()
            old, left = self.files(), steps

            def stop(path, body):
                nonlocal left
                if left == 0:
                    raise KeyboardInterrupt
                left -= 1
                write(path, body)

            with mock.patch.object(spot_ground, "_write", stop):
                try:
                    self.run_it("one")
                    break
                except KeyboardInterrupt:
                    pass
            files = self.files()
            for name in self.named():
                self.assertLessEqual({f"{name}.json", f"{name}.bin"}, set(files), steps)
            self.assertEqual(files["two.json"], old["two.json"])
            if "one.json" in files and files["one.bin"] != old["one.bin"]:
                self.assertNotEqual(files["one.json"], old["one.json"], steps)
            steps += 1
        self.assertEqual(steps, 4)  # index, heights, text, index

    def test_a_run_that_is_stopped_while_it_takes_a_place_away(self):
        self.assertEqual(self.run_it("one", "two"), 0)
        self.tile(known=[KNOWN[0] | {"height_m": 1.0}, *KNOWN[1:]])  # a fault of the ground
        unlink = Path.unlink

        def stop(path, **more):
            unlink(path, **more)
            if path.name == "one.json":
                raise KeyboardInterrupt

        with mock.patch.object(Path, "unlink", stop), self.assertRaises(KeyboardInterrupt):
            self.run_it("one")
        self.assertEqual(self.named(), ["two"])

    def test_the_old_text_is_away_while_the_heights_change(self):
        self.new_input()
        seen, write = [], spot_ground._write

        def look(path, body):
            if path.name == "one.bin":
                seen.append(((self.out / "one.json").exists(), self.named()))
            write(path, body)

        with mock.patch.object(spot_ground, "_write", look):
            self.assertEqual(self.run_it("one"), 0)
        self.assertEqual(seen, [(False, ["two"])])

    def test_each_file_comes_in_whole(self):
        """A page that reads at the same time gets the old file or the new one."""
        swapped, replace = set(), spot_ground.os.replace

        def look(new, path):
            self.assertEqual(Path(new).parent, self.out)
            self.assertNotIn(Path(new).suffix, (".json", ".bin"))
            swapped.add(Path(path).name)
            replace(new, path)

        opened, write = [], Path.write_bytes
        with (
            mock.patch.object(spot_ground.os, "replace", look),
            mock.patch.object(
                Path, "write_bytes", lambda p, b: opened.append(p.name) or write(p, b)
            ),
        ):
            self.assertEqual(self.run_it("one"), 0)
        self.assertEqual(swapped, {"one.json", "one.bin", "index.json"})
        self.assertFalse(swapped & set(opened))
        self.assertEqual(set(self.files()), swapped)  # and nothing else stays

    def test_the_index_has_only_places_with_both_files(self):
        self.out.mkdir()
        for name in ("text.json", "heights.bin", "a.trees.json", "a.trees.bin"):
            (self.out / name).write_text("[]")
        self.assertEqual(self.run_it("one"), 0)
        self.assertEqual(self.named(), ["one"])

    def test_a_disk_error_at_one_place(self):
        write = spot_ground._write
        for broken in ("one.bin", "one.json"):
            self.tile()
            self.new_input()

            def full(path, body, broken=broken):
                if path.name == broken:
                    raise OSError(28, "No space left", str(path))
                write(path, body)

            with mock.patch.object(spot_ground, "_write", full):
                self.assertEqual(self.run_it("one", "two"), 1)
            self.assertEqual(self.wrong, "one: no view, disk_error\n")
            self.assertEqual(set(self.files()), {"two.json", "two.bin", "index.json"})
            self.assertEqual(self.named(), ["two"])

    def test_a_disk_that_takes_nothing(self):
        self.new_input()
        with mock.patch.object(spot_ground, "_write", side_effect=OSError(30, "x", "/a/path")):
            self.assertEqual(self.run_it("one", "two"), 1)
        end = "no view, disk_error_folder_not_clean\n"
        self.assertEqual(self.wrong, f"one: {end}two: {end}")

    def test_a_write_that_breaks_leaves_nothing_behind(self):
        self.out.mkdir()
        broken = mock.patch.object(spot_ground.os, "replace", side_effect=OSError)
        with broken, self.assertRaises(OSError):
            spot_ground._write(self.out / "one.bin", b"x")
        self.assertEqual(self.files(), {})

    def test_the_trees_need_a_folder_of_their_own(self):
        self.out.mkdir()
        (self.folder / "link").symlink_to(self.out)
        listed = (self.folder / f"{x}.json" for x in ("places", "elevation", "sources"))
        files = tuple(listed)
        for trees in (self.out, self.folder / "land/../land", self.folder / "link"):
            with self.assertRaisesRegex(spot_ground.InputError, "^trees_and_out_are_one_folder$"):
                spot_ground.Maker(*files, self.out, trees)
        spot_ground.Maker(*files, self.out, self.folder)

    def test_what_the_run_says(self):
        """All of it: no point, no name and no line of the place."""
        self.assertEqual(self.run_it("one"), 0)
        self.assertRegex(
            self.said,
            r"^one: 0\.\d\d MB, 301 x 301 cells of 10 m, read from cells of 10 m, 1 lines, "
            r"no trees, \d+\.\d s\n\Z",
        )
        self.assertEqual(self.wrong, "")


class Trees(Case):
    def trees(self, **more):
        land = spot_ground.land_of(places.one(entry("one", [route("east", UP)])))
        nx, ny = land.size(land.tree_cell)
        about = {k: getattr(land, k) for k in ("lat", "lon", "half_x", "half_y")}
        about |= {"nx": nx, "ny": ny, "photo_year": "2026", "source": PHOTOS}
        about |= {"rules": spot_ground.TREE_RULES, "share_not_told": 0.031}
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
            {"share_not_told": None},
            {"share_not_told": "x"},
        ):
            self.trees(**more)
            self.fault("one", "trees_broken", trees=True)
        self.trees()
        for bad in (b"x", zlib.compress(self.cover[:-1]), zlib.compress(self.cover + b"x")):
            (self.folder / "one.trees.bin").write_bytes(bad)
            self.fault("one", "trees_broken", trees=True)

    def test_files_of_other_rules_are_no_trees_and_no_fault(self):
        """The first rules drew a lake as forest. Their files must not come back, and the place
        keeps its ground: the same bytes as with no trees at all."""
        self.assertEqual(self.run_it("one"), 0)
        alone = self.files()
        for rules in (None, 1, spot_ground.TREE_RULES + 1, "2"):
            self.trees(rules=rules)
            self.assertEqual(self.run_it("one", trees=True), 0)
            self.assertEqual((self.files(), self.wrong), (alone, ""))
            self.assertIn(" no trees (the files have other rules, make them again), ", self.said)
        self.write("one.trees.json", [1])
        self.fault("one", "trees_broken", trees=True)

    def test_ground_alone_is_a_full_result(self):
        """With no folder of trees, and with one that has no file of this place."""
        for trees in (False, True):
            self.assertEqual(self.run_it("one", trees=trees), 0)
            self.assertEqual(self.wrong, "")
            self.assertEqual(set(self.files()), {"one.json", "one.bin", "index.json"})
            self.assertEqual(json.loads(self.files()["index.json"]), ["one"])
            about = self.about("one")
            self.assertIsNone(about["trees"])
            self.assertEqual(len(self.files()["one.bin"]), 2 * 301 * 301)
            self.assertEqual([s["title"] for s in about["ground_sources"]], [GROUND["title"]])

    def step(self, x, y):
        """The step of the cell of trees at this point, in meters from the middle of the land."""
        k = round((y + 1500) / 5) * 601 + round((x + 1500) / 5)
        return (self.out / "one.bin").read_bytes()[2 * 301 * 301 :][k >> 2] >> (k & 3) * 2 & 3

    def test_level_water_has_no_trees(self):
        """A lake of 240 m, a pond that the elevation data does not make flat, and a hill. The file
        of the trees says forest all over, as the first rules did for a real lake."""
        lake, pond = at(-700, 700), at(800, -700)
        rows = [list(row) for row in ROWS]
        for r, row in enumerate(rows):
            for c in range(SIDE):
                x, y = (c + 0.5) * CELL - SIDE * CELL / 2, SIDE * CELL / 2 - (r + 0.5) * CELL
                if math.hypot(x + 700, y - 700) < 120:
                    row[c] = 1300.0
                if math.hypot(x - 800, y + 700) < 25:
                    row[c] = 1500.0
        self.tile(rows)
        self.trees()
        (self.folder / "one.trees.bin").write_bytes(zlib.compress(b"\xff" * len(self.cover)))
        self.assertEqual(self.run_it("one", trees=True), 0)
        land = spot_ground.land_of(places.one(entry("one", [route("east", UP)])))
        x, y = land.plane(*lake)
        for dx, dy in ((0, 0), (80, 0), (-80, 0), (0, 80), (0, -80), (60, 60), (5, 5)):
            self.assertEqual(self.step(x + dx, y + dy), 0, (dx, dy))
        for dx, dy in ((150, 0), (-150, 0), (0, 150), (0, -150)):  # the forest at the shore
            self.assertEqual(self.step(x + dx, y + dy), 3, (dx, dy))
        self.assertEqual(self.step(*land.plane(*pond)), 3)  # only the photo can tell this one
        self.assertIn(
            " with trees, 3.1% is dark and not told, so without trees, "
            "0.4% is level water with no trees, ",
            self.said,
        )

    def test_what_is_level_water(self):
        def size(rows, cell=10):
            return sum(map(sum, spot_ground.level_water(rows, cell)))

        flat = [[7.0] * 30 for _ in range(30)]
        self.assertEqual(size(flat), 900)
        self.assertEqual(size([[7.0 + 0.004 * (i % 2) for i in range(30)]] * 30), 900)
        # A meadow that falls 1 cm in each 10 m: 0.06 degrees, and still no lake. And a slope: it
        # has long lines of equal heights, and no area.
        for fall in (0.01, 5):
            self.assertEqual(size([[7 + fall * i for i in range(30)] for _ in range(300)]), 0)
        # Under 4000 m2 is no lake, and it says nothing of the land beside it.
        for side, found in ((6, 0), (7, 49)):
            rows = [
                [7.0 if max(i, j) < side else 9.0 + i + 40 * j for i in range(30)]
                for j in range(30)
            ]
            self.assertEqual(size(rows), found)
        # Two equal heights of a coarse grid are no lake, also where their cells are large.
        self.assertEqual(size([[5.0, 5.0, 9.0], [1.0, 2.0, 3.0]], 50), 0)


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

    def test_the_size_of_the_list(self):
        """The lines are most of it, so 2 MB and no more."""
        path = self.folder / "places.json"
        text = path.read_text()
        path.write_text(text.ljust(2_000_000))
        self.assertEqual(len(places.entries(path)), 2)
        path.write_text(text.ljust(2_000_001))
        with self.assertRaisesRegex(places.PlaceError, "file_too_large$"):
            places.entries(path)

    def test_the_line_in_the_docs_is_a_good_one(self):
        text = (ROOT / "docs/spot-ground.md").read_text()
        (line,) = [x for x in text.splitlines() if x.startswith('{"line": ')]
        found = places.one(entry("one", [route("east") | json.loads(line)])).routes[0].line
        self.assertEqual((len(found.up), found.down, found.is_sketch), (2, None, True))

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
