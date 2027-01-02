"""The invented ground of the sample places, and the script of the picture."""

import builtins
import hashlib
import http.client
import itertools
import json
import math
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import backcountry_days as make

from ski_planner.web import api, sample_land, server
from ski_planner.web import backcountry_sample as sample

ROOT = Path(__file__).resolve().parent.parent
PLACES = {p["id"]: p for p in make.sample()["places"]}


def heights_of(about: dict, body: bytes) -> list[list[float]]:
    """Reads the packed heights in the way of web/src/scene/pack.ts."""
    nx, ny = about["heights"]["nx"], about["heights"]["ny"]
    size, rows = nx * ny, []
    for j in range(ny):
        row: list[int] = []
        for i in range(nx):
            zigzag = body[j * nx + i] | body[size + j * nx + i] << 8
            rest = -((zigzag + 1) >> 1) if zigzag & 1 else zigzag >> 1
            left = row[-1] if i else 0
            under = rows[-1][i] if j else 0
            corner = rows[-1][i - 1] if i and j else 0
            row.append(rest + left + under - corner)
        rows.append(row)
    return [[v * about["heights"]["step_m"] for v in row] for row in rows]


class Ground(unittest.TestCase):
    def test_each_route_fits_its_notes(self):
        for place in PLACES.values():
            ground = sample_land.Ground(place)
            for route, way in zip(place["routes"], ground.ways, strict=True):
                with self.subTest(route=route["id"]):
                    self.assertEqual(way[0], (0, 0))
                    miles = sample_land.length(way) / sample_land.MILE
                    self.assertAlmostEqual(miles, route["miles_up"], delta=0.05)
                    climb = (route["climb"] or {"ft": sample_land.NO_CLIMB})["ft"]
                    up = (ground.plain(*way[-1]) - ground.plain(0, 0)) / sample_land.FOOT
                    self.assertAlmostEqual(up, climb, delta=0.05 * climb)

    def test_the_files_have_the_form_of_a_resort_map(self):
        for name in ("creek", "saddle"):
            about, body = sample_land.build(PLACES[name])
            with self.subTest(place=name):
                size, trees = about["heights"], about["trees"]
                cells = size["nx"] * size["ny"]
                self.assertEqual(len(body), cells * 2 + math.ceil(trees["nx"] * trees["ny"] / 4))
                self.assertEqual((about["schema"], about["runs"], about["lifts"]), (1, [], []))
                made_up = "Made up for this sample. It is no real mountain"
                self.assertEqual(about["ground_sources"], [{"title": made_up, "url": None}])
                rows = heights_of(about, body)
                steep = max(
                    abs(b - a) / size["cell"] for row in rows for a, b in itertools.pairwise(row)
                )
                self.assertLess(steep, 1.2, "a step in the land, so it would not look smooth")
                for route, notes in zip(about["routes"], PLACES[name]["routes"], strict=True):
                    self.assertEqual((route["id"], route["name"]), (notes["id"], notes["name"]))
                    flat = route["points"]
                    ends = [
                        rows[round((y + about["half_y"]) / size["cell"])][
                            round((x + about["half_x"]) / size["cell"])
                        ]
                        for x, y in (flat[:2], flat[-2:])
                    ]
                    climb = (notes["climb"] or {"ft": sample_land.NO_CLIMB})["ft"]
                    up = (ends[1] - ends[0]) / sample_land.FOOT
                    self.assertAlmostEqual(up, climb, delta=0.08 * climb)
                    for x, y in zip(flat[::2], flat[1::2], strict=True):
                        self.assertLess(abs(x), about["half_x"] - 900)
                        self.assertLess(abs(y), about["half_y"] - 900)

    def test_the_way_down_and_the_sketches(self):
        for name, sketches in (("meadow", [False, False, True]), ("saddle", [True])):
            about, _ = sample_land.build(PLACES[name])
            self.assertEqual([r["sketch"] for r in about["routes"]], sketches)
            for route in about["routes"]:
                with self.subTest(route=route["id"]):
                    if route["sketch"]:
                        self.assertIsNone(route["down"])
                        continue
                    up, down = route["points"], route["down"]
                    self.assertEqual((down[:2], down[-2:]), (up[-2:], up[:2]))
                    half = len(up) // 4 * 2
                    aside = math.dist(up[half : half + 2], down[half : half + 2])
                    self.assertGreater(aside, 100, "the two lines lie on each other")
                    for x, y in zip(down[::2], down[1::2], strict=True):
                        self.assertLess(abs(x), about["half_x"] - 900)
                        self.assertLess(abs(y), about["half_y"] - 900)

    def test_it_reads_nothing_and_comes_out_the_same(self):
        with mock.patch.object(builtins, "open", side_effect=AssertionError("it opens a file")):
            first = sample_land.build(PLACES["creek"])
        self.assertEqual(first, sample_land.build(PLACES["creek"]))


class Served(unittest.TestCase):
    def ask(self, paths, days):
        with tempfile.TemporaryDirectory() as folder:
            made = server.Server(
                ("127.0.0.1", 0), api.Results(Path(folder)), None, (), Path(folder), sample=days
            )
            threading.Thread(target=made.serve_forever, daemon=True).start()
            try:
                found = {}
                for path in paths:
                    line = http.client.HTTPConnection(*made.server_address[:2], timeout=30)
                    line.request("GET", path)
                    answer = line.getresponse()
                    found[path] = answer.status, answer.getheader("Content-Type"), answer.read()
                    line.close()
                return found
            finally:
                made.shutdown()
                made.server_close()

    def test_the_answer_names_the_folder_and_the_server_has_it(self):
        days = sample.SampleDays()
        folder = days.get()["land"]
        names = ("index.json", "creek.json", "creek.bin")
        others = ("other.json", "creek.txt", "", "../server.py", "creek")
        found = self.ask([folder + n for n in names + others], days)
        status, kind, body = found[folder + "index.json"]
        self.assertEqual((status, kind), (200, "application/json"))
        self.assertEqual(json.loads(body), sorted(PLACES))
        about, packed = sample_land.build(PLACES["creek"])
        self.assertEqual(json.loads(found[folder + "creek.json"][2]), about)
        self.assertEqual(found[folder + "creek.bin"][1:], ("application/octet-stream", packed))
        for name in others:
            self.assertEqual(found[folder + name][0], 404, name)

    def test_without_the_sample_there_is_no_ground(self):
        for status, _, _ in self.ask(
            [sample_land.PATH + n for n in ("index.json", "creek.json", "creek.bin")], None
        ).values():
            self.assertEqual(status, 404)


class Picture(unittest.TestCase):
    def test_the_script_needs_no_input_and_gives_the_same_bytes(self):
        """Small, because the real size takes a minute. The bytes of the real one: see its text."""
        with tempfile.TemporaryDirectory() as folder:
            seen = set()
            for name in ("a.png", "b.png"):
                call = [ROOT / "tools/made_up_mountain.py", name, "40", "36", "0.33", "1", "64"]
                subprocess.run(
                    [sys.executable, "-I", *map(str, call)],
                    cwd=folder,
                    check=True,
                    timeout=60,
                    capture_output=True,
                )
                body = (Path(folder) / name).read_bytes()
                self.assertTrue(body.startswith(b"\x89PNG"))
                seen.add(hashlib.sha256(body).hexdigest())
            self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
