"""Who fills the table of the zones of each place. All maps, places and heights are made up."""

import contextlib
import hashlib
import json
import logging
import os
import sys
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import test_elevation_file as tif
import test_place_zones as table
from backcountry_sample import NOW, ON
from test_center_feed import Fake, product
from test_forecast_store import MemoryRows, right

from ski_planner import (
    area_file,
    center_feed,
    config,
    elevation_file,
    elevation_list,
    forecast_loop,
    forecast_store,
    place_weather,
    place_zones,
    places,
    zone_caller,
    zone_inputs,
    zone_outlines,
    zone_run,
)
from ski_planner.backcountry import place as rules
from ski_planner.backcountry.feed import MAPS, NWAC
from ski_planner.fetch import SourceError

URL = os.environ.get("TEST_POSTGRES_URL", "")
HOUR = timedelta(hours=1)
SIZE = 760  # cells of 10 m: the distance of NEAR on each side of the areas, and some more
PAGE = "https://example.org/made-up"
NAMES = (("nwac", "zone-a"), ("nwac", "zone-b"), ("coaa", "zone-c"), ("wac", "zone-d"))
LOG = "ski_planner.zone_caller"
LIMIT_OF_THE_CODE = elevation_file.LIMIT_M  # the other tests take a smaller one


def at(east, south):
    """The longitude and latitude of metres east and south of the corner of the elevation."""
    return list(tif.degrees(tif.WEST + east, tif.NORTH - south))


def square(east, south, size):
    corners = (0, 0), (1, 0), (1, 1), (0, 1), (0, 0)
    return [at(east + size * x, south + size * y) for x, y in corners]


def zone(number, center, name, ring, level=1):
    about = {"name": name, "center_id": center, "danger_level": level}
    shape = {"type": "Polygon", "coordinates": [ring]}
    return {"type": "Feature", "id": number, "properties": about, "geometry": shape}


def maps(level=1, more=0.0):
    """Zone a has all the ground of the elevation. The others are far from it."""
    a = zone(1, "NWAC", "zone-a", square(-20000 - more, -20000, 50000), level)
    b = zone(2, "NWAC", "zone-b", square(40000, -20000, 9000))
    c = zone(3, "COAA", "zone-c", square(60000, -20000, 9000))
    d = zone(4, "WAC", "zone-d", square(80000, -20000, 9000))
    return {"nwac": {"features": [a, b]}, "coaa": {"features": [c]}, "wac": {"features": [d]}}


def listed(*names, two=()):
    """The list of the places. Those in two have a second route."""

    def way(name):
        source = {"title": "Made up", "url": PAGE, "read_on": "2026-12-31"}
        made = {"id": name, "name": "Made up", "trailhead": None}
        return made | {"source_confidence": "low", "sources": [source]}

    def one(name):
        lon, lat = at(3800, 3800)
        top = {"id": name, "name": "Made up", "lat": lat, "lon": lon, "height_ft": 4000}
        ways = ["way-" + name, *(["more-" + name] if name in two else [])]
        return {**top, "center": "nwac", "routes": [way(x) for x in ways]}

    return {"schema": 1, "places": [one(name) for name in names]}


def drawn(made, *names, move=()):
    """The file of the areas for these places of the list. Those in move have an other line."""

    def one(place, way):
        east = 3700 + 20 * sum(map(ord, way.id)) % 200 + (30 if place.id in move else 0)
        return {
            "route_id": way.id,
            "place_id": place.id,
            "method_version": 2,
            "legs": [
                {"line": [at(east, 3700), at(east + 50, 3900)], "width_ft": 300}
                | {"way": "made up", "miles": 0.1}
            ],
            "slopes": [],
            "drawn_for": area_file.fingerprint(place, way),
            "not_covered": [],
            "sources_read": {PAGE: True},
        }

    known = [p for p in places.parse(json.dumps(made)) if p.id in names]
    records = [one(p, way) for p in known for way in p.routes]
    return {"schema": 2, "corridors": records, "no_corridor": []}


def height(row, column):
    return 1000.0 + row / 2 + column / 4


def known(row, column):
    lon, lat = tif.degrees(tif.WEST + column * 10, tif.NORTH - row * 10)
    made = {"lon": lon, "lat": lat, "height_m": height(row - 0.5, column - 0.5)}
    return made | {"datum": "WGS84"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = [[height(r, c) for c in range(SIZE)] for r in range(SIZE)]
        cls.tile = tif.tiff(rows)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file("tile.tif").write_bytes(self.tile)
        self.list = listed("p1", "p2")
        self.write("places.json", self.list)
        self.write("areas.json", drawn(self.list, "p1", "p2"))
        self.write("elevation.json", {"schema": 1, "files": [self.entry()]})
        self.patch(elevation_file, "LIMIT_M", 1.0)

    def patch(self, *args):
        patcher = mock.patch.object(*args)
        patcher.start()
        self.addCleanup(patcher.stop)

    def file(self, name):
        return self.folder / name

    def write(self, name, made):
        self.file(name).write_text(json.dumps(made))

    def entry(self, **more):
        west, north = at(0, 0)
        east, south = at(SIZE * 10, SIZE * 10)
        points = [known(40.2, 70.9), known(600.5, 330.1), known(350.0, 700.6)]
        made = {"file": "tile.tif", "sha256": sha(self.tile), "box": [west, south, east, north]}
        return made | {"known": points, "stated": {"height_unit": "m"}} | more

    def settings(self, **more):
        env = {
            "RESULTS_DIR": str(self.folder),
            "DATABASE_URI": "postgresql://secret.invalid/x",
            "AVALANCHE_DATA": "on",
            "TERRAIN_CLASS": "on",
            "AVALANCHE_ZONES": "zone-a",
            "PLACES_FILE": str(self.file("places.json")),
            "AREAS_FILE": str(self.file("areas.json")),
            "ELEVATION_LIST": str(self.file("elevation.json")),
            "AVALANCHE_MAP_ZONES": "; ".join("/".join(x) for x in NAMES),
        }
        return config.load(env | more)

    def work(self, place="p1"):
        settings = self.settings()
        found = zone_outlines.read(maps(), settings.map_zones)
        want = zone_caller.wanted(settings, places.load(settings.places_file))[place]
        return {
            "places": str(settings.places_file),
            "areas": str(settings.areas_file),
            "elevation_list": str(settings.elevation_list),
            "place": place,
            "versions": {**want, "outlines": found.version},
            "zones": json.loads(json.dumps(found.zones)),
        }


class TheOutlines(unittest.TestCase):
    def fault(self, made, expected=NAMES):
        with self.assertRaises(zone_outlines.OutlinesError) as found:
            zone_outlines.read(made, expected)
        return str(found.exception)

    def test_each_center_of_the_places_has_a_map(self):
        self.assertEqual({c.id for c in MAPS}, set(places.AVALANCHE_CENTERS))

    def test_the_hash_is_that_of_the_lines_and_names_only(self):
        found = zone_outlines.read(maps(), NAMES)
        self.assertEqual([x[:2] for x in found.zones], sorted(NAMES))
        self.assertFalse(zone_outlines.zone_map(found.zones).is_broken)
        other = maps(level=4)  # an other level, an other order, and the other form of one part
        other["nwac"]["features"].reverse()
        shape = other["coaa"]["features"][0]["geometry"]
        shape |= {"type": "MultiPolygon", "coordinates": [shape["coordinates"]]}
        self.assertEqual(zone_outlines.read(other, NAMES), found)
        self.assertNotEqual(zone_outlines.read(maps(more=1.0), NAMES).version, found.version)
        self.assertNotIn("zone-a", repr(found))

    def test_a_map_or_a_zone_that_is_missing(self):
        for center in ("nwac", "coaa", "wac"):
            made = maps()
            del made[center]
            self.assertEqual(self.fault(made), "map_of_a_center_missing")
            made = maps()
            made[center]["features"].pop()
            self.assertEqual(self.fault(made), "zones_are_not_those_of_the_setting")
            made = maps()  # the zone is there, and it is of an other center
            made[center]["features"][-1]["properties"]["center_id"] = "OTHER"
            self.assertEqual(self.fault(made), "zones_are_not_those_of_the_setting")

    def test_a_zone_that_nobody_has_seen(self):
        made = maps()
        made["wac"]["features"].append(zone(9, "WAC", "zone-new", square(0, 0, 100)))
        self.assertEqual(self.fault(made), "zones_are_not_those_of_the_setting")
        self.assertEqual(self.fault(maps(), ()), "zones_are_not_those_of_the_setting")
        made = maps()
        made["nwac"]["features"][0]["properties"]["name"] = "Zone-a "
        self.assertEqual(self.fault(made), "zones_are_not_those_of_the_setting")

    def test_a_zone_that_is_there_two_times(self):
        made = maps()
        made["nwac"]["features"] *= 2
        self.assertEqual(self.fault(made), "zone_twice_in_a_map")

    def test_an_other_shape(self):
        for odd in (None, [], {}, {"features": None}, {"features": [None]}, {"features": [{}]}):
            self.assertEqual(self.fault(maps() | {"wac": odd}), "map_with_an_other_shape")
        for odd in (
            None,
            {"type": "Point", "coordinates": [1, 2]},
            {"type": "Polygon", "coordinates": []},
            {"type": "Polygon"},
        ):
            made = maps()
            made["nwac"]["features"][0]["geometry"] = odd
            self.assertEqual(self.fault(made), "map_with_an_other_shape")


class TheListOfTheElevation(Case):
    def test_one_odd_field_refuses_all(self):
        good = self.entry()
        bad = [
            {k: v for k, v in good.items() if k != "known"},
            good | {"more": 1},
            good | {"file": "../" + self.folder.name + "/tile.tif"},
            good | {"file": str(self.file("tile.tif"))},
            good | {"file": ""},
            good | {"box": [1, 2, 3]},
            good | {"box": [5, 2, 3, 4]},
            good | {"box": [1, 2, 3, "4"]},
            good | {"stated": {"height": "metre"}},
            good | {"known": [{"lon": 1}]},
        ]
        files = [{"schema": 1, "files": [x]} for x in bad]
        files += [{"schema": 2, "files": [good]}, {"schema": 1, "files": []}, [], {}]
        files += [{"schema": 1, "files": [good, good]}]
        for made in files:
            self.write("elevation.json", made)
            with self.assertRaises(elevation_list.ListError):
                elevation_list.load(self.file("elevation.json"))

    def test_the_first_tile_with_all_routes(self):
        """A second one that has the ground too changes nothing."""
        self.write("places.json", listed("p1", two=("p1",)))
        new = drawn(listed("p1", two=("p1",)), "p1")
        new["corridors"][1]["legs"][0]["line"] = [at(4070, 3700), at(4120, 3900)]
        self.write("areas.json", new)
        good = self.entry()
        west, south, _, north = good["box"]
        one_route = good | {"file": "a.tif", "box": [west, south, at(7320, 0)[0], north]}
        self.assertEqual(len(self.heights(one_route)), 0)
        for entries in ((good,), (one_route, good), (good, good | {"file": "b.tif"})):
            found = self.heights(*entries)
            self.assertEqual(
                {tile.path.name for _, tile, _ in found._tile_of.values()}, {"tile.tif"}
            )
            self.assertEqual(set(found), {"way-p1", "more-p1"})

    def heights(self, *entries):
        self.write("elevation.json", {"schema": 1, "files": list(entries)})
        tiles = elevation_list.load(self.file("elevation.json"))
        areas = area_file.load(self.file("areas.json"))
        return elevation_list.Heights(places.load(self.file("places.json")), areas, tiles)

    def test_the_tile_must_have_all_of_the_ground(self):
        good = self.entry()
        self.file("other.tif").write_bytes(self.tile)
        west, south, east, north = good["box"]
        short = good | {"file": "other.tif", "box": [west, south, (west + east) / 2, north]}
        self.assertEqual(len(self.heights(short)), 0)
        found = self.heights(short, good)
        self.assertIsNone(found["way-p1"].loaded.fault)
        self.assertEqual(found["way-p1"].version, found["way-p2"].version)

    def test_only_the_grids_of_one_place_are_in_the_memory(self):
        found = self.heights(self.entry())
        first = found["way-p1"]
        self.assertIs(found["way-p1"], first)
        self.assertIsNone(found["way-p2"].loaded.fault)
        self.assertEqual(list(found._read), ["way-p2"])
        # It is a piece of the tile, with the distance of NEAR around the area.
        self.assertTrue(600 < len(first.loaded.ground.heights) < SIZE)

    def test_an_other_file_than_the_list_says(self):
        for bad in (self.entry(sha256="0" * 64), self.entry(file="none.tif")):
            self.assertEqual(self.heights(bad)["way-p1"].loaded.fault, "elevation_file_broken")


class TheProcess(Case):
    def test_it_makes_the_row_of_one_place(self):
        (made,) = zone_run.rows(self.work())
        self.assertEqual((made["place_id"], made["state"]), ("p1", "known"))
        self.assertEqual({t["zone"] for t in made["touches"]}, {"zone-a"})
        self.assertEqual(len(made["touches"]), 3)  # all bands

    def test_without_a_limit_for_the_points_no_place_is_known(self):
        with mock.patch.object(elevation_file, "LIMIT_M", None):
            (made,) = zone_run.rows(self.work())
        self.assertEqual(made["state"], "not_known")
        self.assertEqual(made["touches"], [])

    def test_a_file_that_changes_after_the_collector_has_read_it(self):
        def odd(work):
            with self.assertRaises(zone_run.ChangedError):
                zone_run.rows(work)

        work = self.work()
        for name in ("listed", "areas", "elevation"):
            odd({**work, "versions": {**work["versions"], name: "0" * 64}})
        odd({**work, "place": "p9"})
        self.write("areas.json", drawn(self.list, "p1", "p2", move=("p2",)))
        zone_run.rows(work)  # an other place, so this one is as before
        self.write("areas.json", drawn(self.list, "p1", "p2", move=("p1",)))
        odd(work)


class TheGroundOfNow(Case):
    """What the page asks for each answer."""

    def reader(self):
        settings = self.settings()
        return zone_inputs.Reader(settings.areas_file, settings.elevation_list)

    def shown(self):
        """The list as the collector gives it to the page."""
        made = [place_weather.as_listed(p) for p in places.load(self.file("places.json"))]
        return json.loads(json.dumps(made))

    def test_it_is_that_of_the_collector(self):
        listed = places.load(self.file("places.json"))
        want = zone_caller.wanted(self.settings(), listed)
        found = self.reader()(self.shown())
        self.assertEqual(set(found), {"p1", "p2"})
        for name, have in found.items():
            self.assertEqual({**have, "listed": want[name]["listed"]}, want[name])
            self.assertEqual(len(have["elevation"]), 1)

    def test_it_sees_a_change_at_once_and_with_no_restart(self):
        read, shown = self.reader(), self.shown()
        now = read(shown)
        self.write("areas.json", drawn(self.list, "p1", "p2", move=("p1",)))
        new = read(shown)
        self.assertNotEqual(new["p1"]["areas"], now["p1"]["areas"])
        self.assertEqual(new["p2"], now["p2"])
        tile = self.entry(stated={"height_unit": "m", "datum": "WGS84"})
        self.write("elevation.json", {"schema": 1, "files": [tile]})
        for name, have in read(shown).items():
            self.assertNotEqual(have["elevation"], new[name]["elevation"])

    def test_an_other_list_with_the_same_files(self):
        read, shown = self.reader(), self.shown()
        self.assertEqual(set(read(shown[:1])), {"p1"})
        self.assertEqual(set(read(shown)), {"p1", "p2"})

    def test_the_work_is_done_one_time(self):
        read, shown = self.reader(), self.shown()
        now = read(shown)
        with mock.patch.object(zone_inputs, "of_places", side_effect=AssertionError):
            self.assertIs(read(shown), now)

    def test_a_file_that_is_missing_or_broken(self):
        shown, good = self.shown(), self.reader()(self.shown())
        for name in ("areas.json", "elevation.json"):
            before = self.file(name).read_bytes()
            read = self.reader()
            self.file(name).write_text("{")
            odd = read(shown)
            self.assertTrue(all(odd[k] != good[k] for k in good), name)
            self.file(name).unlink()
            with self.assertLogs("ski_planner.zone_inputs", "WARNING") as log:
                self.assertEqual(read(shown), {})
            self.assertNotIn(str(self.folder), " ".join(log.output))
            self.file(name).write_bytes(before)
            self.assertEqual(read(shown), good)
        self.assertEqual(zone_inputs.Reader(None, None)(shown), {})
        self.assertEqual(zone_inputs.Reader(self.file("areas.json"), None)(shown), {})


def python(text):
    """The process with something changed, as a test can not reach into the real one."""
    start = "import os, sys, threading; from ski_planner import elevation_file, zone_run\n"
    return (sys.executable, "-B", "-c", start + text + "\nsys.exit(zone_run.main())")


KNOWN = python("elevation_file.LIMIT_M = 1.0")
SLOW = python("zone_run.rows = lambda work: threading.Event().wait(60)")


class Flow(Case):
    """The caller with a storage in the memory. The process is a real one."""

    def setUp(self):
        super().setUp()
        self.db, self.stop = table.Table(), threading.Event()

    def caller(self, command=KNOWN, **more):
        def connect(_):
            return contextlib.nullcontext(self.db)

        return zone_caller.Caller(self.settings(**more), self.stop, connect, "nwac", command)

    def turn(self, caller, made=None, now=NOW):
        """One turn of the loop with a read of the maps, and the join after it."""
        self.db.outlines = caller.saw(made or maps())
        return self.after(caller, now)

    def after(self, caller, now=NOW):
        before = caller._thread
        caller.after_turn(lambda: now)
        if caller._thread is before:
            return False
        caller._thread.join(60)
        self.assertFalse(caller.is_busy)
        return True

    def states(self):
        return {k: r["state"] for k, r in self.db.rows.items()}


class TheCaller(Flow):
    def asked(self, caller):
        """The places that a process was started for, in their order."""
        found, real = [], caller._ask

        def ask(place, *rest):
            found.append(place)
            return real(place, *rest)

        caller._ask = ask
        return found

    def test_it_fills_the_table_one_time(self):
        caller = self.caller()
        self.assertTrue(self.turn(caller))
        self.assertEqual(self.states(), {"p1": "known", "p2": "known"})
        for made in (maps(), maps(level=4)):  # a level is no change of the lines
            self.assertFalse(self.turn(caller, made))
        self.assertFalse(self.turn(self.caller()))  # and not after a restart
        row = self.db.rows["p1"]
        place = place_weather.as_listed(places.load(self.file("places.json"))[0])
        place = json.loads(json.dumps(place))
        self.assertTrue(rules.is_proven(place_zones.place_of(place, row)))
        with mock.patch.object(elevation_file, "LIMIT_M", None):
            self.assertFalse(rules.is_proven(place_zones.place_of(place, row)))

    def test_with_no_limit_it_is_one_time_too(self):
        """A number that is not decided is no reason to start again in each turn."""
        self.patch(elevation_file, "LIMIT_M", None)
        caller = self.caller(python("elevation_file.LIMIT_M = None"))
        self.assertTrue(self.turn(caller))
        self.assertEqual(self.states(), {"p1": "not_known", "p2": "not_known"})
        self.assertFalse(self.turn(caller))

    def test_a_new_place_and_a_new_route(self):
        """The collector and the page run on. The join runs for these two places only, and the
        rows of the others stay as they are."""
        old = ("p1", "p2", "p3", "p4")
        self.write("places.json", listed(*old))
        self.write("areas.json", drawn(listed(*old), *old))
        caller = self.caller()
        asked = self.asked(caller)
        self.assertTrue(self.turn(caller))
        self.assertEqual(asked, list(old))
        before = dict(self.db.rows)
        self.assertEqual(self.states(), dict.fromkeys(old, "known"))

        asked.clear()
        new = listed(*old, "p5", two=("p2",))
        self.write("places.json", new)
        # The list is there first, so the two are not complete yet, and the page knows it.
        read = zone_inputs.Reader(self.file("areas.json"), self.file("elevation.json"))
        self.assertTrue(self.turn(caller))
        self.assertEqual(asked, ["p2", "p5"])
        self.assertEqual((self.states()["p2"], self.states()["p5"]), ("incomplete", "incomplete"))

        asked.clear()
        self.write("areas.json", drawn(new, *old, "p5"))
        shown = [place_weather.as_listed(p) for p in places.load(self.file("places.json"))]
        now = read(shown)
        usable = place_zones.of_these_inputs(self.db.rows, self.db.outlines, now)
        self.assertEqual(set(usable), {"p1", "p3", "p4"})
        self.assertTrue(self.turn(caller))
        self.assertEqual(asked, ["p2", "p5"])
        self.assertEqual(self.states(), dict.fromkeys((*old, "p5"), "known"))
        for name in ("p1", "p3", "p4"):
            self.assertIs(self.db.rows[name], before[name])
        usable = place_zones.of_these_inputs(self.db.rows, self.db.outlines, now)
        self.assertEqual(usable, self.db.rows)
        self.assertFalse(self.turn(caller))

    def test_each_change_and_the_places_that_it_touches(self):
        caller = self.caller()
        asked, new = self.asked(caller), maps()
        self.turn(caller)

        def change(places_, made=new):
            asked.clear()
            self.assertEqual(self.turn(caller, made), bool(places_))
            self.assertEqual(asked, places_)

        change([])
        new = maps(more=5.0)
        change(["p1", "p2"], new)
        self.list["places"][0]["height_ft"] = 4100
        self.write("places.json", self.list)
        change(["p1"], new)
        # The area of this place was drawn for its old form.
        self.assertEqual(self.states(), {"p1": "incomplete", "p2": "known"})
        self.write("areas.json", drawn(self.list, "p1", "p2"))
        change(["p1"], new)
        self.write("areas.json", drawn(self.list, "p1", "p2", move=("p2",)))
        change(["p2"], new)
        # A tile at the end of the list is the tile of no old place.
        other = self.entry(file="other.tif", box=[0, 0, 1, 1])
        self.write("elevation.json", {"schema": 1, "files": [self.entry(), other]})
        change([], new)
        tile = self.entry(stated={"height_unit": "m", "datum": "WGS84"})
        self.write("elevation.json", {"schema": 1, "files": [tile, other]})
        change(["p1", "p2"], new)
        self.assertEqual(self.states(), {"p1": "known", "p2": "known"})

    def test_a_file_that_cannot_be_read(self):
        caller = self.caller()
        self.turn(caller)
        self.file("areas.json").unlink()
        self.assertTrue(self.turn(caller))
        self.assertEqual(self.states(), {"p1": "not_known", "p2": "not_known"})
        self.file("places.json").unlink()
        self.assertFalse(self.turn(caller))

    def test_with_no_outlines_there_is_no_join(self):
        caller = self.caller()
        self.assertFalse(self.after(caller))  # no read since the start
        made = maps()
        del made["wac"]
        for is_first in (True, False):  # a good read of before is no help
            with self.assertLogs(LOG, "WARNING"):
                self.assertFalse(self.turn(caller, made))
            self.assertIsNone(self.db.outlines)
            self.assertEqual(self.turn(caller), is_first)

    def test_a_place_leaves_the_list_and_its_area_stays(self):
        """No place is known until the area has left too. The page sees it before the join."""
        caller = self.caller()
        self.turn(caller)
        before = self.db.rows["p2"]
        self.assertEqual(before["state"], "known")
        self.write("places.json", listed("p2"))
        read = zone_inputs.Reader(self.file("areas.json"), self.file("elevation.json"))
        shown = [place_weather.as_listed(p) for p in places.load(self.file("places.json"))]

        def usable():
            return place_zones.of_these_inputs(self.db.rows, self.db.outlines, read(shown))

        self.assertEqual(usable(), {})
        with self.assertLogs(LOG, "WARNING") as log:
            self.assertTrue(self.turn(caller))
        (line,) = log.output
        self.assertIn("1 of the drawn areas name a place that is not in the list. So no", line)
        self.assertIn("take its areas out of the file", line)
        for word in ("p1", "p2", "way-", str(self.folder)):
            self.assertNotIn(word, line)
        self.assertEqual(self.states()["p2"], "not_known")
        self.assertEqual(self.db.rows["p2"]["faults"]["place"], ["area_of_nobody"])
        with self.assertNoLogs(LOG, "WARNING"):  # not in each turn
            self.assertFalse(self.turn(caller))
        self.write("areas.json", drawn(listed("p2"), "p2"))
        self.assertEqual(usable(), {})
        self.assertTrue(self.turn(caller))
        self.assertEqual(self.db.rows["p2"], before)
        self.assertEqual(usable(), {"p2": before})

    def test_an_area_before_its_place_is_in_the_list(self):
        """The wrong order: no place is known, and each one comes back by itself."""
        caller = self.caller()
        self.turn(caller)
        new = listed("p1", "p2", "p3")
        self.write("areas.json", drawn(new, "p1", "p2", "p3"))
        self.turn(caller)
        self.assertEqual(self.states(), {"p1": "not_known", "p2": "not_known"})
        self.write("places.json", new)
        self.turn(caller)
        self.assertEqual(self.states(), dict.fromkeys(("p1", "p2", "p3"), "known"))

    def test_a_zone_that_nobody_reads(self):
        """A new place can be in a zone that the setting for the levels does not have."""
        with self.assertLogs(LOG, "WARNING") as log:
            self.turn(self.caller(AVALANCHE_ZONES="zone-b"))
        self.assertIn("1 zones of a place are not in AVALANCHE_ZONES", log.output[0])
        self.assertNotIn("zone-", log.output[0])


class TheLimitOfTheCode(Flow):
    """The process as it is, with no number changed. The ground is steeper than in the other tests:
    5 cells to one side must be more than the limit."""

    @classmethod
    def setUpClass(cls):
        cls.tile = tif.tiff([[300.0 + 2 * (r + c) for c in range(SIZE)] for r in range(SIZE)])

    def setUp(self):
        super().setUp()
        self.patch(elevation_file, "LIMIT_M", LIMIT_OF_THE_CODE)

    def entry(self, miss=0.0):
        points = [
            known(r, c) | {"height_m": 300.0 + 2 * (r + c - 1)}
            for r, c in ((40.2, 70.9), (600.5, 330.1), (350.0, 700.6))
        ]
        points[1]["height_m"] += miss
        return super().entry(known=points)

    def test_a_refused_file_is_not_known_and_never_gentler(self):
        """The place is then the same as one with no row at all. TheRules in test_place_zones.py
        shows that such a place takes the rank of each."""
        caller = self.caller(python(""))
        place = place_weather.as_listed(places.load(self.file("places.json"))[0])
        place = json.loads(json.dumps(place))
        for miss, state in (
            (4.9, "known"),
            (5.1, "not_known"),
            (0.0, "known"),
            (-5.1, "not_known"),
        ):
            self.write("elevation.json", {"schema": 1, "files": [self.entry(miss)]})
            self.assertTrue(self.turn(caller))
            self.assertEqual(self.states(), {"p1": state, "p2": state}, miss)
            row = self.db.rows["p1"]
            found = place_zones.place_of(place, row)
            is_good = state == "known"
            self.assertEqual("known_point_missed" in json.dumps(row["faults"]), not is_good)
            self.assertEqual(rules.is_proven(found), is_good)
            self.assertFalse(rules.is_incomplete(found))
            self.assertEqual(found == place_zones.place_of(place, None), not is_good)
            self.assertEqual(bool(row["touches"]), is_good)


class WhenItFails(Flow):
    def setUp(self):
        super().setUp()
        self.turn(self.caller())
        self.before = dict(self.db.rows)
        self.assertEqual(len(self.before), 2)

    def failed(self, caller, kind):
        with self.assertLogs(LOG, "WARNING") as log:
            self.assertTrue(self.turn(caller, maps(more=5.0)))
        self.assertEqual(
            log.output, [f"WARNING:{LOG}:zone join: no new answer for 2 places: {kind}"]
        )
        self.assertEqual(self.db.rows, self.before)

    def test_one_place_that_fails_holds_up_no_other(self):
        bad = python(
            "elevation_file.LIMIT_M = 1.0\nreal = zone_run.rows\n"
            "zone_run.rows = lambda work: 1 / 0 if work['place'] == 'p1' else real(work)"
        )
        caller, new = self.caller(bad), maps(more=5.0)
        for times in (1, 2, 3):
            with self.assertLogs(LOG, "WARNING") as log:
                self.assertTrue(self.turn(caller, new))
            self.assertIn("for 1 places: ZeroDivisionError", log.output[-1])
            self.assertEqual(caller._failed["p1"][1], times)
        self.assertFalse(self.turn(caller, new))
        outlines = {k: r["versions"]["outlines"] == self.db.outlines for k, r in self.states_of()}
        self.assertEqual(outlines, {"p1": False, "p2": True})

    def states_of(self):
        return self.db.rows.items()

    def test_the_one_that_failed_goes_last(self):
        caller, asked = self.caller(python("zone_run.rows = lambda work: 1 / 0")), []
        new = maps(more=5.0)
        caller._failed["p1"] = (
            {**self.want()["p1"], "outlines": zone_outlines.read(new, NAMES).version},
            1,
            NOW - HOUR,
        )
        caller._ask = lambda place, *_: asked.append(place) or 1 / 0
        with self.assertLogs(LOG, "WARNING"):
            self.turn(caller, new)
        self.assertEqual(asked, ["p2", "p1"])

    def want(self):
        return zone_caller.wanted(self.settings(), places.load(self.file("places.json")))

    def test_rows_from_a_process_that_failed(self):
        bad = "print('{\"rows\": []}'); raise SystemExit(3)"
        self.failed(self.caller([sys.executable, "-c", bad]), "no_answer")

    def test_one_join_at_a_time(self):
        self.patch(zone_caller, "LOOK_S", 0.2)
        caller = self.caller(SLOW)
        self.db.outlines = caller.saw(maps(more=5.0))
        caller.after_turn(lambda: NOW)
        first = caller._thread
        caller.after_turn(lambda: NOW)
        self.assertIs(caller._thread, first)
        self.assertTrue(caller.is_busy)
        caller.end()
        self.assertFalse(caller.is_busy)

    def test_an_error_has_its_class_and_no_text(self):
        self.failed(self.caller(python("zone_run.rows = lambda work: {}['way-p1']")), "KeyError")

    def test_too_much_memory_ends_this_process_only(self):
        bad = "zone_run.rows = lambda work: [bytearray(2 * zone_run.MEMORY_BYTES)]"
        self.failed(self.caller(python(bad)), "MemoryError")

    def test_a_process_that_is_killed(self):
        bad = "zone_run.rows = lambda work: os.kill(os.getpid(), 9)"
        self.failed(self.caller(python(bad)), "ended_with_-9")

    def test_too_slow(self):
        self.patch(zone_caller, "LONGEST", timedelta(seconds=1))
        self.patch(zone_caller, "LOOK_S", 0.2)
        self.failed(self.caller(SLOW), "too_slow")

    def test_it_knows_no_address_of_the_database(self):
        bad = "zone_run.rows = lambda work: [][0] if 'PGPASSWORD' in os.environ else 1 / 0"
        with mock.patch.dict(os.environ, {"DATABASE_URI": "postgresql://x", "PGPASSWORD": "x"}):
            self.failed(self.caller(python(bad)), "ZeroDivisionError")

    def test_a_stop_ends_the_process(self):
        self.patch(zone_caller, "LOOK_S", 0.2)
        real = zone_caller.subprocess.Popen
        for end in (lambda _: self.stop.set(), lambda caller: caller.end()):
            self.stop.clear()
            caller, made, started = self.caller(SLOW), [], threading.Event()
            self.db.outlines = caller.saw(maps(more=5.0))

            def keep(*args, made=made, started=started, **more):
                made.append(real(*args, **more))
                started.set()
                return made[0]

            with mock.patch.object(zone_caller.subprocess, "Popen", keep):
                caller.after_turn(lambda: NOW)
                self.assertTrue(started.wait(20))
                end(caller)
                caller._thread.join(20)
            self.assertFalse(caller.is_busy)
            self.assertIsNotNone(made[0].poll())
            self.assertEqual(caller._failed, {})
            self.assertEqual(self.db.rows, self.before)

    def test_the_storage_fails_in_the_write(self):
        real = self.db.execute

        def execute(sql, values=()):
            if sql.startswith("INSERT"):
                raise OSError("db.example")
            return real(sql, values)

        self.db.execute = execute
        self.failed(self.caller(), "OSError")

    def test_a_map_that_changes_in_the_join(self):
        caller = self.caller()
        caller.saw(maps(more=5.0))
        self.db.outlines = "of a newer read"
        with self.assertLogs(LOG, "INFO") as log:
            self.assertTrue(self.after(caller))
        self.assertIn("the map has changed since", log.output[-1])
        self.assertEqual(self.db.rows, self.before)
        self.assertEqual(caller._failed, {})

    def test_three_times_and_then_one_time_a_day(self):
        caller, when = self.caller(python("zone_run.rows = lambda work: 1 / 0")), []
        with self.assertLogs(LOG, "WARNING"):
            for hour in range(60):
                if self.turn(caller, maps(more=5.0), NOW + hour * HOUR):
                    when.append(hour)
            self.assertEqual(when, [0, 1, 2, 26, 50])
            # Other outlines are an other join, and it starts at once.
            for hour, starts in ((60, True), (61, True), (62, True), (63, False)):
                found = self.turn(caller, maps(more=6.0), NOW + hour * HOUR)
                self.assertEqual(found, starts, hour)
            # A clock that was early does not hold it up.
            self.assertTrue(self.turn(caller, maps(more=6.0), NOW))


class TheRequests(unittest.TestCase):
    """The map of each center is one request in a read, and a read comes each 3 hours."""

    def setUp(self):
        self.rows, self.fake = MemoryRows(), Fake(None)
        made = maps()
        self.fake.answers = {f"map-layer/{c.feed_id}": made[c.id] for c in MAPS}
        self.fake.answers["zone_id=1"] = product(avalanche_center={"id": "NWAC", "name": "x"})

    def tick(self, now=NOW, is_on=True):
        def read(found):
            return "1" * 64 if len(found) == 3 else None

        others = center_feed.OtherMaps(tuple(c for c in MAPS if c is not NWAC), read)
        more = {"check": right(now)} | ({"maps": others} if is_on else {})
        zones = ("zone-a",)
        forecast_store.tick(ON, self.rows, self.fake, zones, lambda: now, center=NWAC, **more)
        return self.page(now)

    def page(self, now):
        return forecast_store.for_page(ON, self.rows.read, now, center=NWAC) or {}

    def asked(self):
        return [sum(u.endswith("map-layer/" + c.feed_id) for u in self.fake.asked) for c in MAPS]

    def test_eight_times_a_day_for_each_center(self):
        for quarter in range(24 * 4):
            # The same forecast, with the times of now.
            self.assertEqual(self.tick(NOW + quarter * HOUR / 4)["outlines"], "1" * 64)
        self.assertEqual(self.asked(), [8, 8, 8])

    def test_without_the_join_only_our_center(self):
        self.assertNotIn("outlines", self.tick(is_on=False))
        self.assertEqual(self.asked(), [1, 0, 0])

    def test_one_map_that_fails(self):
        """Then the outlines are not known. The levels of our center stay good."""
        for center, asked in (("NWAC", [1, 0, 0]), ("COAA", [1, 1, 0]), ("WAC", [1, 1, 1])):
            with self.subTest(center=center):
                self.setUp()
                self.assertEqual(self.tick()["outlines"], "1" * 64)
                self.fake.asked.clear()
                good = self.fake.answers["map-layer/" + center]
                self.fake.answers["map-layer/" + center] = SourceError("http_503")
                with self.assertLogs("ski_planner", "WARNING"):
                    found = self.tick(NOW + 3 * HOUR)
                self.assertNotIn("outlines", found)
                self.assertTrue(found["readings"])
                self.assertEqual(self.asked(), asked)
                self.fake.answers["map-layer/" + center] = good
                self.assertEqual(self.tick(NOW + 6 * HOUR)["outlines"], "1" * 64)

    def test_an_update_that_broke_off(self):
        self.tick()
        self.rows.breaks.add("store")
        with self.assertRaises(Exception):  # noqa: B017  the storage of the tests has its own
            self.tick(NOW + 3 * HOUR)
        self.rows.breaks.clear()
        self.assertNotIn("outlines", self.page(NOW + 3.5 * HOUR))

    def test_it_ends_with_its_read(self):
        self.tick()
        for hours, is_there in ((5.9, True), (6.1, False)):
            self.assertEqual("outlines" in self.page(NOW + hours * HOUR), is_there, hours)


class InTheLoop(Flow):
    """The loop of the collector from the request to the table."""

    def setUp(self):
        super().setUp()
        self.rows, self.fake, made = MemoryRows(), Fake(None), maps()
        self.fake.answers = {f"map-layer/{c.feed_id}": made[c.id] for c in MAPS}
        self.fake.answers["zone_id=1"] = product(avalanche_center={"id": "NWAC", "name": "x"})
        self.patch(forecast_loop, "open_rows", lambda _: contextlib.nullcontext(self.rows))
        self.patch(forecast_loop, "make_fetcher", lambda _: self.fake)
        self.patch(forecast_loop, "ask_time", lambda _: right(NOW))
        self.patch(forecast_loop, "clock", lambda: NOW)
        self.patch(forecast_loop, "connect", lambda *_, **__: contextlib.nullcontext(self.db))
        real = self.db.execute

        def execute(sql, values=()):
            if "FROM forecast_copy" in sql:
                self.db.outlines = json.loads(self.rows.row[0]).get("outlines")
            return real(sql, values)

        self.db.execute = execute

    def run_once(self, settings):
        errors = []
        loop = forecast_loop.Loop(settings, self.stop, errors.append)
        loop._zones._command = KNOWN
        loop.start()
        loop.finish()
        self.assertFalse(loop._zones.is_busy)
        self.assertEqual(errors, [])

    def test_from_the_maps_to_the_table(self):
        self.run_once(self.settings())
        self.assertEqual(self.states(), {"p1": "known", "p2": "known"})
        # An other ground: the old answer goes in the first turn, before the maps are read again.
        self.write("areas.json", drawn(self.list, "p1", "p2", move=("p1",)))
        self.run_once(self.settings())
        self.assertEqual(self.states(), {"p2": "known"})

    def test_the_command_waits_for_the_join(self):
        """Also when the thread of the forecast has ended long before."""
        loop = forecast_loop.Loop(self.settings(), self.stop, lambda _: None)
        loop._zones._command = python("elevation_file.LIMIT_M = 1.0\nthreading.Event().wait(1)")
        loop.start()
        loop._thread.join(20)
        self.assertTrue(loop._zones.is_busy)
        loop.finish()
        self.assertEqual(self.states(), {"p1": "known", "p2": "known"})

    def test_off_there_is_no_file_no_process_and_no_request(self):
        for name in ("AVALANCHE_DATA", "TERRAIN_CLASS"):
            self.db.rows = {"p1": {"versions": {}}}
            nobody = mock.Mock(side_effect=AssertionError)
            settings = self.settings(**{name: "off"})
            with (
                mock.patch.object(zone_caller.subprocess, "Popen", nobody),
                mock.patch.object(Path, "open", nobody),
                mock.patch.object(Path, "read_bytes", nobody),
                self.assertNoLogs("ski_planner", logging.INFO),
            ):
                self.run_once(settings)
            nobody.assert_not_called()
            self.assertEqual((self.fake.asked, self.db.rows), ([], {}))

    def test_one_setting_that_is_missing_is_no_join(self):
        for name in ("PLACES_FILE", "AREAS_FILE", "ELEVATION_LIST", "AVALANCHE_MAP_ZONES"):
            self.fake.asked.clear()
            self.rows.row = None
            with mock.patch.object(zone_caller.subprocess, "Popen") as popen:
                self.run_once(self.settings(**{name: ""}))
            popen.assert_not_called()
            self.assertEqual(sum("map-layer" in url for url in self.fake.asked), 1, name)
            self.assertEqual(self.db.rows, {})


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class InPostgres(Flow):
    def setUp(self):
        super().setUp()
        from ski_planner import postgres

        if "127.0.0.1" not in URL:
            self.fail("the tests drop a schema, so they run on 127.0.0.1 only")
        self.real = forecast_loop.connect(URL)
        self.addCleanup(self.real.close)
        self.real.execute("DROP SCHEMA public CASCADE")
        self.real.execute("CREATE SCHEMA public")
        with postgres.PostgresStore(URL) as store:
            store.migrate()

    def caller(self, command=KNOWN, **more):
        made = super().caller(command, **more)
        made._connect = lambda _: forecast_loop.connect(URL)
        return made

    def turn(self, caller, made=None, now=NOW):
        outlines = caller.saw(made or maps())
        self.real.execute(
            "INSERT INTO forecast_copy (center, data, delete_after) VALUES ('nwac', %s, now()) "
            "ON CONFLICT (center) DO UPDATE SET data = excluded.data",
            (json.dumps({"outlines": outlines}),),
        )
        return self.after(caller, now)

    def test_the_whole_way(self):
        caller = self.caller()
        self.assertIsNone(forecast_store.outlines_of(self.real, "nwac"))
        self.assertTrue(self.turn(caller))
        rows = place_zones.read(ON, URL)
        self.assertEqual({k: r["state"] for k, r in rows.items()}, {"p1": "known", "p2": "known"})
        self.assertFalse(self.turn(caller))
        stored = forecast_store.outlines_of(self.real, "nwac")
        settings = self.settings()
        read = zone_inputs.Reader(settings.areas_file, settings.elevation_list)
        shown = [place_weather.as_listed(p) for p in places.load(settings.places_file)]
        self.assertEqual(place_zones.of_these_inputs(rows, stored, read(shown)), rows)

    def versions(self):
        """The number that PostgreSQL gives to each change of a row."""
        found = self.real.execute("SELECT place_id, xmin::text AS x FROM place_zones").fetchall()
        return {row["place_id"]: row["x"] for row in found}

    def test_a_new_place_and_a_new_route_change_no_other_row(self):
        caller = self.caller()
        self.turn(caller)
        before = self.versions()
        new = listed("p1", "p2", "p3", two=("p2",))
        self.write("places.json", new)
        self.write("areas.json", drawn(new, "p1", "p2", "p3"))
        place_zones.tidy(
            ON,
            self.real,
            lambda: zone_caller.wanted(self.settings(), places.load(self.file("places.json"))),
        )
        self.assertEqual(self.versions(), {"p1": before["p1"]})
        self.assertTrue(self.turn(caller))
        after = self.versions()
        self.assertEqual(set(after), {"p1", "p2", "p3"})
        self.assertEqual(after["p1"], before["p1"])
        self.assertNotEqual(after["p2"], before["p2"])

    def test_a_map_that_changes_in_the_join(self):
        caller = self.caller()
        self.turn(caller)
        before = place_zones.read(ON, URL)
        caller.saw(maps(more=5.0))  # the copy still has the one of before
        self.assertTrue(self.after(caller))
        self.assertEqual(place_zones.read(ON, URL), before)


if __name__ == "__main__":
    unittest.main()
