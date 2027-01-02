"""The reader of elevation files. Each file here is made up and written by this test."""

import ast
import inspect
import math
import random
import struct
import tempfile
import time
import tracemalloc
import unittest
import zlib
from dataclasses import replace
from pathlib import Path
from unittest import mock

from ski_planner import elevation_file, utm, zone_join
from ski_planner.elevation_file import (
    EDGE,
    FEET,
    METRES,
    MIDDLE,
    NAD83_2011,
    US_FEET,
    WGS84,
    KnownPoint,
    Stated,
    load,
)
from ski_planner.zone_join import BELOW, NEAR_TREELINE, Area, Leg, Limits, Near, Zone, ZoneMap

ROWS, COLUMNS, CELL = 40, 50, 10.0
WEST, NORTH, UTM = 600000.0, 5200000.0, 10
LIMIT = 0.5  # for the made-up files only
NOTHING = -9999.0
to_grid = utm.to_grid(UTM)


def height(row, column):
    return 1000 + 7.0 * row + 3.0 * column


HILL = [[height(r, c) for c in range(COLUMNS)] for r in range(ROWS)]


def degrees(east_m, north_m):
    lon, lat = -121.7, 46.9
    for _ in range(12):
        east, north = to_grid(lon, lat)
        lat += (north_m - north) / 111200
        lon += (east_m - east) / (111300 * math.cos(math.radians(lat)))
    return lon, lat


def point(row, column, more=0.0):
    """A point in the cells, where 0.5 is the middle of the first one."""
    lon, lat = degrees(WEST + column * CELL, NORTH - row * CELL)
    return KnownPoint(lon, lat, height(row - 0.5, column - 0.5) + more, WGS84)


POINTS = (point(4.2, 7.9), point(20.5, 33.1), point(35.0, 12.6))


def lzw(data):
    out, bits, have = bytearray(), 0, 0
    table, count, wide = {bytes((i,)): i for i in range(256)}, 258, 9

    def put(code):
        nonlocal bits, have
        bits, have = bits << wide | code, have + wide
        while have >= 8:
            have -= 8
            out.append(bits >> have & 255)
        bits &= (1 << have) - 1

    put(256)
    word = b""
    for i in range(len(data)):
        longer = word + data[i : i + 1]
        if longer in table:
            word = longer
            continue
        put(table[word])
        table[longer], count = count, count + 1
        if count == 4095:
            put(256)
            table, count, wide = {bytes((i,)): i for i in range(256)}, 258, 9
        elif count in (512, 1024, 2048):
            wide += 1
        word = data[i : i + 1]
    put(table[word])
    if count + 1 in (512, 1024, 2048):
        wide += 1
    put(257)
    if have:
        out.append(bits << 8 - have & 255)
    return bytes(out)


SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 12: 8, 16: 8}
FORMS = {1: "B", 2: "B", 3: "H", 4: "I", 12: "d", 16: "Q"}
CELLS = {"f": (3, 32), "d": (3, 64), "h": (2, 16), "H": (1, 16), "i": (2, 32), "I": (1, 32)}
GEO = {1024: 1, 1025: 1, 3072: 32610, 3076: 9001, 4096: 5703, 4099: 9001}


def geo_tag(keys):
    return (3, [1, 1, 0, len(keys), *(x for k, v in keys.items() for x in (k, 0, 1, v))])


def tiff(rows=HILL, code="f", order="<", big=False, packing=1, step=1, tile=None, strip=7, **more):
    """A GeoTIFF. geo has the keys, tags has more or other tags (None takes one away), pictures
    has the kinds of the pictures behind the first one, and empty has blocks to leave out."""
    wide = len(rows[0])
    across, high = (tile, tile) if tile else (wide, strip)
    blocks = []
    for top in range(0, len(rows), high):
        for left in range(0, wide, across):
            part = [list(row[left : left + across]) for row in rows[top : top + high]]
            if tile:
                part = [row + [5.0] * (tile - len(row)) for row in part]
                part += [[5.0] * tile] * (tile - len(part))
            data = b"".join(stepped(row, code, order, step) for row in part)
            blocks.append({1: bytes, 5: lzw}.get(packing, zlib.compress)(data))
    for i in more.get("empty", ()):
        blocks[i] = b""
    out = bytearray(16 if big else 8)
    offsets = []
    for block in blocks:
        offsets.append(len(out) if block else 0)
        out += block
    kind, bits = CELLS[code]
    keys = GEO | more.get("geo", {})
    where = {322: (3, [tile]), 323: (3, [tile]), 324: (4, offsets)} if tile else {}
    where |= {325: (4, [len(b) for b in blocks])} if tile else {278: (3, [strip])}
    if not tile:
        where |= {273: (4, offsets), 279: (4, [len(b) for b in blocks])}
    tags = {
        256: (3, [wide]),
        257: (4, [len(rows)]),
        258: (3, [bits]),
        259: (3, [packing]),
        277: (3, [1]),
        317: (3, [step]),
        339: (3, [kind]),
        33550: (12, [CELL, CELL, 0.0]),
        33922: (12, [0.0, 0.0, 0.0, WEST, NORTH, 0.0]),
        34735: geo_tag({k: v for k, v in keys.items() if v is not None}),
        42113: (2, str(NOTHING)),
    }
    tags = {k: v for k, v in (tags | where | more.get("tags", {})).items() if v is not None}
    pictures = [tags, *({254: (4, [k])} for k in more.get("pictures", ()))]
    link = 8 if big else 4
    head = struct.pack(
        order + ("2sHHHQ" if big else "2sHI"),
        *((b"II" if order == "<" else b"MM", *((43, 8, 0) if big else (42,)), len(out))),
    )
    out[: len(head)] = head
    word = "Q" if big else "I"
    for i, picture in enumerate(pictures):
        extra = len(out) + (8 if big else 2) + len(picture) * (20 if big else 12) + link
        table, behind = bytearray(struct.pack(order + ("Q" if big else "H"), len(picture))), b""
        for tag, (kind, values) in sorted(picture.items()):
            values = [*values.encode(), 0] if kind == 2 else values
            data = struct.pack(f"{order}{len(values)}{FORMS[kind]}", *values)
            if len(data) > link:
                data, behind = struct.pack(order + word, extra + len(behind)), behind + data
            table += struct.pack(f"{order}HH{word}", tag, kind, len(values)) + data.ljust(
                link, b"\0"
            )
        after = extra + len(behind) if i + 1 < len(pictures) else 0
        out += table + struct.pack(order + word, after) + behind
    return bytes(out)


def stepped(row, code, order, step):
    """One row as bytes. 2 writes the difference to the cell before, 3 does it for bytes."""
    size = struct.calcsize(code)
    if step == 3:
        data = struct.pack(f">{len(row)}{code}", *row)
        data = b"".join(data[k::size] for k in range(size))
        return bytes((b - a) & 255 for a, b in zip(b"\0" + data, data, strict=False))
    data = struct.pack(f"{order}{len(row)}{code}", *(row if code in "fd" else map(int, row)))
    if step == 2:
        form = f"{order}{len(row)}{ {2: 'H', 4: 'I', 8: 'Q'}[size] }"
        whole = struct.unpack(form, data)
        most = (1 << 8 * size) - 1
        data = struct.pack(
            form, *((b - a) & most for a, b in zip((0, *whole), whole, strict=False))
        )
    return data


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "made-up.tif")

    def ask(self, data, known=POINTS, limit_m=LIMIT, stated=None, box=None):
        self.path.write_bytes(data)
        with mock.patch.object(elevation_file, "LIMIT_M", limit_m):
            found = load(self.path, known, stated, box)
        self.assertEqual(found.ground is None, found.fault is not None)
        return found

    def good(self, data, **more):
        found = self.ask(data, **more)
        self.assertIsNone(found.fault)
        return found.ground

    def fault(self, data, **more):
        return self.ask(data, **more).fault

    def same(self, ground, rows=HILL, places=3):
        self.assertEqual(len(ground.heights), len(rows))
        for have, want in zip(ground.heights, rows, strict=True):
            self.assertEqual(len(have), len(want))
            for a, b in zip(have, want, strict=True):
                if b is None:
                    self.assertTrue(math.isnan(a))
                else:
                    self.assertAlmostEqual(a, b, places)


class Forms(Case):
    def test_each_form_of_a_file_gives_the_same_ground(self):
        for code in CELLS:
            steps = (1, 2, 3) if code in "fd" else (1, 2)
            for order in "<>":
                for packing in (1, 5, 8, 32946):
                    for step in steps:
                        for tile, big in ((None, False), (16, True)):
                            with self.subTest(code=code, order=order, packing=packing, step=step):
                                ground = self.good(
                                    tiff(HILL, code, order, big, packing, step, tile)
                                )
                                self.same(ground)
                                place = (ground.utm_zone, ground.west_m, ground.north_m)
                                self.assertEqual((*place, ground.cell_m), (UTM, WEST, NORTH, CELL))

    def test_lzw_is_the_one_of_the_standard(self):
        # The example in section 13 of TIFF 6.0: these codes of 9 bits are for this row.
        codes = (256, 7, 258, 8, 8, 258, 6, 6, 257)
        bits = "".join(f"{c:09b}" for c in codes).ljust(88, "0")
        data = bytes(int(bits[i : i + 8], 2) for i in range(0, 88, 8))
        row = bytes((7, 7, 7, 8, 8, 7, 7, 6, 6))
        self.assertEqual(elevation_file._from_lzw(data, 9), row)
        self.assertEqual(lzw(row), data)

    def test_lzw_with_codes_of_each_length(self):
        for seed, most in ((1, 255), (2, 3), (3, 0)):
            chance = random.Random(seed)
            data = bytes(chance.randint(0, most) for _ in range(40000))
            self.assertEqual(elevation_file._from_lzw(lzw(data), len(data)), data)

    def test_a_form_that_we_do_not_read(self):
        for tags in (
            {259: (3, [7])},
            {317: (3, [4])},
            {277: (3, [3])},
            {258: (3, [8])},
            {339: (3, [4])},
            {254: (4, [1])},
        ):
            self.assertEqual(self.fault(tiff(tags=tags)), "elevation_form_not_known", tags)
        self.assertEqual(
            self.fault(tiff(code="i", tags={317: (3, [3])})), "elevation_form_not_known"
        )

    def test_copies_are_fine_but_no_second_picture(self):
        self.same(self.good(tiff(pictures=(1, 1))))
        self.assertEqual(self.fault(tiff(pictures=(1, 0))), "elevation_form_not_known")

    def test_a_broken_file(self):
        for data in (b"", b"II", b"no picture at all", b"II*\0" + b"\xff" * 20):
            self.assertEqual(self.fault(data), "elevation_file_broken")
        with mock.patch.object(elevation_file, "LIMIT_M", LIMIT):
            self.assertEqual(load(self.path.parent, POINTS).fault, "elevation_file_broken")
            self.assertEqual(load(Path("/no/file"), POINTS).fault, "elevation_file_broken")
        for tag in (256, 257, 273, 279):
            self.assertEqual(self.fault(tiff(tags={tag: None})), "elevation_file_broken", tag)
        short = {279: (4, [10] * 6)}
        for packing in (1, 5, 8):
            self.assertEqual(self.fault(tiff(packing=packing, tags=short)), "elevation_file_broken")

    def test_a_tag_that_is_there_two_times(self):
        data = tiff()
        have, two = struct.pack("<HHI", 317, 3, 1), struct.pack("<HHI", 259, 3, 1)
        self.assertEqual(data.count(have), 1)
        self.assertEqual(self.fault(data.replace(have, two)), "elevation_file_broken")

    def test_pictures_with_no_end(self):
        data = tiff(pictures=(1,))
        last = len(data) - 18  # one tag, and then the link to the next picture
        self.good(data)
        self.assertEqual(self.fault(data[:-4] + struct.pack("<I", last)), "elevation_file_broken")

    def test_lzw_with_a_table_that_is_too_long(self):
        bits, count = f"{256:09b}", 257
        for _ in range(4500):
            wide = 9 if count < 511 else 10 if count < 1023 else 11 if count < 2047 else 12
            bits, count = bits + f"{7:0{wide}b}", count + 1
        bits += "0" * (-len(bits) % 8)
        data = bytes(int(bits[i : i + 8], 2) for i in range(0, len(bits), 8))
        self.assertEqual(elevation_file._from_lzw(data, 3000), bytes([7]) * 3000)
        with self.assertRaises(elevation_file._NotKnown):
            elevation_file._from_lzw(data, 4400)

    def test_no_file_gives_an_error(self):
        """A file with other bytes, or cut, is a fault or other heights. It is never an error,
        and it takes no large memory."""
        chance = random.Random(5)
        seen = set()
        for form in ({}, {"packing": 5, "step": 3, "tile": 16}, {"packing": 8, "big": True}):
            data = tiff(**form)
            starts = len(data) - 900  # the tags are at the end
            for i in range(700):
                new = bytearray(data)
                for _ in range(chance.choice((1, 1, 3))):
                    at = chance.randrange(16) if i % 9 == 0 else chance.randrange(starts, len(data))
                    new[at] = chance.choice((0, 1, 2, 127, 255, chance.randrange(256)))
                if i % 7 == 0:
                    del new[chance.randrange(len(new)) :]
                seen.add(self.fault(bytes(new)))
        self.assertGreaterEqual(len(seen), 8)

    def test_a_small_file_can_not_fill_the_memory(self):
        large = {256: (4, [1 << 30]), 257: (4, [1 << 30]), 278: (4, [1 << 30])}
        large |= {273: (4, [8]), 279: (4, [100])}
        self.assertEqual(self.fault(tiff(tags=large)), "too_many_cells")

    def test_a_small_block_can_not_fill_the_memory(self):
        """Each block has the real cells first and then 64 or 4 MB of zeros."""
        cells = b"".join(stepped(row, "f", "<", 1) for row in HILL)
        for packing, packed in (
            (8, zlib.compress(cells + bytes(64 << 20), 9)),
            (5, lzw(cells + bytes(4 << 20))),
        ):
            form = {"packing": packing, "strip": ROWS}
            at = len(tiff(**form))
            data = tiff(**form, tags={273: (4, [at]), 279: (4, [len(packed)])})
            self.assertEqual(len(data), at)
            data += packed
            self.assertLess(len(data), 100_000)
            tracemalloc.start()
            try:
                ground = self.good(data)
                most = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.same(ground)
            self.assertLess(most, 2_000_000, packing)


class Corner(Case):
    def test_rows_from_the_south(self):
        south = NORTH - ROWS * CELL
        matrix = [CELL, 0, 0, WEST, 0, CELL, 0, south, 0, 0, 0, 0, 0, 0, 0, 1]
        tags = {33550: None, 33922: None, 34264: (12, matrix)}
        ground = self.good(tiff(HILL[::-1], tags=tags))
        self.same(ground)
        self.assertEqual((ground.west_m, ground.north_m), (WEST, NORTH))
        box = (*degrees(WEST + 104, NORTH - 196), *degrees(WEST + 196, NORTH - 104))
        self.same(self.good(tiff(HILL[::-1], tags=tags), box=box), [r[10:20] for r in HILL[10:20]])
        matrix[5], matrix[7] = -CELL, NORTH
        self.same(self.good(tiff(tags=tags | {34264: (12, matrix)})))

    def test_a_file_that_is_upside_down_and_does_not_say_so(self):
        self.assertEqual(self.fault(tiff(HILL[::-1])), "known_point_missed")

    def test_a_direction_that_is_not_known(self):
        for tags in ({33550: (12, [CELL, -CELL, 0.0])}, {274: (3, [4])}):
            self.assertEqual(self.fault(tiff(tags=tags)), "row_direction_not_known")
        self.same(self.good(tiff(tags={274: (3, [1])})))

    def test_a_grid_that_is_turned_or_not_square(self):
        turned = [CELL, 0.1, 0, WEST, 0.1, -CELL, 0, NORTH, 0, 0, 0, 0, 0, 0, 0, 1]
        halves = [[0 if i == k else x for i, x in enumerate(turned)] for k in (1, 4)]
        for tags in (
            {33550: None, 33922: None, 34264: (12, turned)},
            {33550: (12, [CELL, CELL + 0.01, 0.0])},
            {33550: (12, [math.nan, math.nan, 0.0])},
            {33550: (12, [0.0, 0.0, 0.0])},
            {33550: None},
            {33922: (12, [0.0] * 12)},
            {33922: (12, [0.0, 0.0, 0.0, WEST, 1e9, 0.0])},
            {34264: (12, turned)},
            # Turned in one of the two numbers only.
            *({33550: None, 33922: None, 34264: (12, half)} for half in halves),
        ):
            self.assertIn(
                self.fault(tiff(tags=tags)), ("grid_not_known", "row_direction_not_known")
            )

    def test_edge_or_middle_of_the_cell(self):
        middle = {33922: (12, [0.0, 0.0, 0.0, WEST + 5, NORTH - 5, 0.0])}
        for data, stated in (
            (tiff(geo={1025: 2}, tags=middle), None),
            (tiff(geo={1025: None}, tags=middle), Stated(corner=MIDDLE)),
            (tiff(geo={1025: None}), Stated(corner=EDGE)),
            (tiff(tags={33922: (12, [3.0, 2.0, 0.0, WEST + 30, NORTH - 20, 0.0])}), None),
        ):
            ground = self.good(data, stated=stated)
            self.assertEqual((ground.west_m, ground.north_m), (WEST, NORTH))
        self.assertEqual(self.fault(tiff(geo={1025: None})), "corner_not_known")
        self.assertEqual(self.fault(tiff(geo={1025: 3})), "corner_not_known")
        for stated in (Stated(corner=MIDDLE), Stated(corner="center")):
            self.assertEqual(self.fault(tiff(), stated=stated), "corner_not_known")

    def test_a_wrong_corner_misses_the_points(self):
        # Half a cell on this hill is 5 m of height.
        self.assertEqual(self.fault(tiff(geo={1025: 2})), "known_point_missed")


class System(Case):
    def test_the_zone(self):
        for geo in ({1024: 2}, {3072: 4326}, {3072: 32710}, {3072: 32767}, {3072: None}):
            self.assertEqual(self.fault(tiff(geo=geo)), "grid_not_known", geo)
        self.assertEqual(self.fault(tiff(tags={34735: None})), "grid_not_known")
        self.assertEqual(self.fault(tiff(geo={3072: 32611})), "known_points_not_usable")

    def test_a_key_that_is_there_two_times(self):
        kind, values = geo_tag(GEO)
        for zone in (32610, 32611):
            twice = [*values[:3], values[3] + 1, 3072, 0, 1, zone, *values[4:]]
            self.assertEqual(self.fault(tiff(tags={34735: (kind, twice)})), "grid_not_known")

    def test_the_unit_of_the_grid(self):
        silent = {3076: None}
        for geo in (silent, {3076: 9002}, {3076: 9003}, {3076: 32767}, {3076: 9036}):
            self.assertEqual(self.fault(tiff(geo=geo)), "grid_unit_not_known", geo)
        self.same(self.good(tiff(geo=silent), stated=Stated(grid_unit=METRES)))
        for geo, unit in ((silent, FEET), (silent, "km"), ({}, FEET), ({3076: 9002}, METRES)):
            found = self.fault(tiff(geo=geo), stated=Stated(grid_unit=unit))
            self.assertEqual(found, "grid_unit_not_known", (geo, unit))

    def test_a_cell_in_feet_that_is_called_metres(self):
        feet = CELL / 0.3048  # 32.8, a size that a cell in metres can have too
        found = self.fault(tiff(tags={33550: (12, [feet, feet, 0.0])}))
        self.assertEqual(found, "known_point_missed")

    def test_the_datum(self):
        old, new = tiff(geo={3072: 26910}), tiff(geo={3072: 6339})
        self.assertEqual(self.fault(old), "datum_not_known")
        for data, datum in ((old, WGS84), (new, WGS84), (tiff(), NAD83_2011), (old, "NAD83")):
            self.assertEqual(self.fault(data, stated=Stated(datum=datum)), "datum_not_known")
        self.assertEqual(self.fault(tiff(geo={2048: 4269})), "datum_not_known")
        self.good(tiff(geo={2048: 4326}))
        grounds = [
            self.good(new, limit_m=3),
            self.good(new, stated=Stated(datum=NAD83_2011), limit_m=3),
        ]
        grounds.append(self.good(old, stated=Stated(datum=NAD83_2011), limit_m=3))
        for ground in grounds:
            # The ground is 1 to 2 m to the west and a little to the north.
            self.assertAlmostEqual(ground.west_m - WEST, -1.3, delta=0.1)
            self.assertAlmostEqual(ground.north_m - NORTH, 0.45, delta=0.1)
            self.same(ground)

    def test_the_change_of_the_datum_by_hand(self):
        # At 45 north and 123 west, the middle of the zone, so the grid is straight. The
        # three turns and moves of EPSG 8970, calculated apart from the code.
        east, north = to_grid(-123.0, 45.0)
        x, y, z = -2460420.9, -3788687.8, 4487348.4
        mas = math.pi / 180 / 3_600_000
        dx = 1.0053 + 10.93206 * mas * y + 0.42027 * mas * z
        dy = -1.90921 - 10.93206 * mas * x + 26.78138 * mas * z
        dz = -0.54157 - 0.42027 * mas * x - 26.78138 * mas * y
        side = math.sin(math.radians(123)) * dx + math.cos(math.radians(123)) * dy
        out = math.cos(math.radians(123)) * dx - math.sin(math.radians(123)) * dy
        up = (dz - out) * math.sqrt(0.5)
        found = elevation_file._from_nad83(UTM, east, north)
        self.assertAlmostEqual(found[0], -side, delta=0.005)
        self.assertAlmostEqual(found[1], -up, delta=0.005)

    def test_the_unit_of_the_heights(self):
        silent = {4096: None, 4099: None}
        for unit, metres, codes, word in (
            (METRES, 1.0, {4099: 9001}, "metre"),
            (FEET, 0.3048, {4099: 9002}, "foot"),
            (US_FEET, 1200 / 3937, {4099: 9003}, "US survey foot"),
        ):
            rows = [[h / metres for h in row] for row in HILL]
            text = {42112: (2, f'<GDALMetadata><Item role="unittype">{word}</Item></GDALMetadata>')}
            level = {4096: {METRES: 5703, FEET: 8228, US_FEET: 6360}[unit]}
            self.same(self.good(tiff(rows, "d", geo=silent | codes)))
            self.same(self.good(tiff(rows, "d", geo=silent | level)))
            self.same(self.good(tiff(rows, "d", geo=silent, tags=text)))
            self.same(self.good(tiff(rows, "d", geo=silent), stated=Stated(height_unit=unit)))
            other = FEET if unit == METRES else METRES
            for more in ({"geo": silent | codes}, {"geo": silent, "tags": text}):
                found = self.fault(tiff(rows, "d", **more), stated=Stated(height_unit=other))
                self.assertEqual(found, "height_unit_not_known")
        for geo in (silent, {4099: 9003}, {4099: 9999}, {4096: 5030}):
            self.assertEqual(self.fault(tiff(geo=geo)), "height_unit_not_known", geo)
        self.assertEqual(
            self.fault(tiff(geo=silent), stated=Stated(height_unit="yd")), "height_unit_not_known"
        )

    def test_a_wrong_unit_misses_the_points(self):
        for geo in ({4096: None, 4099: 9002}, {4096: 6360, 4099: 9003}):
            self.assertEqual(self.fault(tiff(geo=geo)), "known_point_missed")

    def test_a_text_that_does_not_end(self):
        start = time.monotonic()
        self.good(tiff(tags={42112: (2, "<Item" * 40_000)}))
        self.good(tiff(tags={42112: (2, "<Item " * 40_000 + '<Item role="unittype">m</Item>')}))
        self.assertLess(time.monotonic() - start, 5)

    def test_numbers_that_are_not_the_heights(self):
        for role, text in (("scale", "0.1"), ("scale", "0"), ("offset", "500"), ("offset", "x")):
            tags = {42112: (2, f'<Item name="X" sample="0" role="{role}">{text}</Item>')}
            self.assertEqual(self.fault(tiff(tags=tags)), "height_unit_not_known")
        tags = {42112: (2, '<Item role="scale">1</Item><Item role="offset">0</Item>')}
        self.same(self.good(tiff(tags=tags)))


class NoData(Case):
    def holes(self, value, row=10, column=10):
        rows = [list(r) for r in HILL]
        rows[row][column] = value
        return rows, [[None if h == value else h for h in r] for r in rows]

    def test_the_value_of_the_file(self):
        for value in (-9999.0, -999999.0, -3.4028234663852886e38, 1003.0, 1234.1):
            rows, want = self.holes(value)
            for code in "fd":
                data = tiff(rows, code, tags={42113: (2, repr(value))})
                self.same(self.good(data), want)
        rows, want = self.holes(math.nan)
        want[10][10] = None
        self.same(self.good(tiff(rows, tags={42113: (2, "nan")})), want)

    def test_a_value_that_is_not_declared(self):
        rows, want = self.holes(1234.0)
        silent = {42113: None}
        self.assertEqual(self.fault(tiff(rows, tags=silent)), "no_data_value_not_known")
        self.same(self.good(tiff(rows, tags=silent), stated=Stated(no_data=1234)), want)
        self.same(
            self.good(tiff(rows, tags={42113: (2, "1234")}), stated=Stated(no_data=1234)), want
        )
        found = self.fault(tiff(rows), stated=Stated(no_data=1234))
        self.assertEqual(found, "no_data_value_not_known")
        for text in ("", "none", "1e999999x"):
            found = self.fault(tiff(rows, tags={42113: (2, text)}))
            self.assertEqual(found, "no_data_value_not_known")
        for bad in ("0", 10**400, object()):
            found = self.fault(tiff(rows, tags=silent), stated=Stated(no_data=bad))
            self.assertEqual(found, "no_data_value_not_known")

    def test_an_other_mark_beside_the_declared_one(self):
        for mark in (0.0, -0.0, -1.0, -99.0, -32768.0, 9999.0, 32767.0, 1e20, math.inf, math.nan):
            rows, want = self.holes(mark)
            want[10][10] = None
            self.same(self.good(tiff(rows)), want)
        rows = [[h / 0.3048 for h in row] for row in self.holes(9999.0 * 0.3048)[0]]
        ground = self.good(tiff(rows, "d", geo={4096: None, 4099: 9002}))
        self.assertTrue(math.isnan(ground.heights[10][10]))

    def test_a_block_that_is_left_out(self):
        want = [[None] * COLUMNS if 7 <= r < 14 else HILL[r] for r in range(ROWS)]
        self.same(self.good(tiff(empty=(1,))), want)

    def test_a_block_with_a_place_or_a_length_only(self):
        """Only a block with none of the two is left out. The others are no hole."""
        blocks = -(-ROWS // 7)
        for packing in (1, 5, 8):
            whole = tiff(packing=packing)
            where, sizes = [8] * blocks, [COLUMNS * 7 * 4] * blocks
            for tag, values in ((273, where), (279, sizes)):
                new = list(values)
                new[2] = 0
                other = {273: (4, where), 279: (4, sizes), tag: (4, new)}
                data = tiff(packing=packing, tags=other)
                self.assertEqual(len(data), len(whole))
                known = (*POINTS, point(17.5, 20.5))
                found = self.fault(data, known=known)
                self.assertEqual(found, "elevation_file_broken", (packing, tag))

    def test_a_mask_is_not_read(self):
        self.assertEqual(self.fault(tiff(pictures=(1, 4))), "no_data_value_not_known")


class Points(Case):
    def test_the_limit_of_the_code(self):
        """With the real number, and on steep ground too: there is no exception for it."""
        self.assertEqual(elevation_file.LIMIT_M, 5.0)
        spots = ((4.2, 7.9), (20.5, 33.1), (35.0, 12.6))
        for down, right in ((7.0, 3.0), (70.0, 30.0)):
            rows = [[1000 + down * r + right * c for c in range(COLUMNS)] for r in range(ROWS)]
            self.path.write_bytes(tiff(rows))
            for more, fault in ((4.99, None), (-4.99, None), (5.01, MISS), (-5.01, MISS)):
                for bad in range(3):
                    known = []
                    for i, (r, c) in enumerate(spots):
                        lon, lat = degrees(WEST + c * CELL, NORTH - r * CELL)
                        high = 1000 + down * (r - 0.5) + right * (c - 0.5)
                        high += more if i == bad else 0
                        known.append(KnownPoint(lon, lat, high, WGS84))
                    found = load(self.path, known)
                    self.assertEqual(found.fault, fault, (down, more, bad))
                    self.assertEqual(found.ground is None, fault is not None)

    def test_a_small_shift_stays_unseen(self):
        """What the limit does not show. One cell to the side is 3 m of height on this ground."""
        self.path.write_bytes(tiff())
        for cells, fault in ((1, None), (5, MISS)):
            known = []
            for r, c in ((4.2, 7.9), (20.5, 33.1), (35.0, 12.6)):
                lon, lat = degrees(WEST + (c + cells) * CELL, NORTH - r * CELL)
                known.append(KnownPoint(lon, lat, height(r - 0.5, c - 0.5), WGS84))
            self.assertEqual(load(self.path, known).fault, fault, cells)

    def test_without_a_limit_no_file_is_read(self):
        """It is in the module, and no caller can give an other one."""
        self.assertEqual([*inspect.signature(load).parameters], ["path", "known", "stated", "box"])
        for bad in (None, 0, -1, math.nan, math.inf, "1", True, 10**400):
            self.assertEqual(self.fault(tiff(), limit_m=bad), "limit_not_decided", bad)

    def test_one_point_that_misses_refuses_the_file(self):
        for more, fault in ((0.49, None), (-0.49, None), (0.51, MISS), (-0.51, MISS)):
            for i in range(3):
                known = list(POINTS)
                known[i] = [point(4.2, 7.9, more), point(20.5, 33.1, more), point(35, 12.6, more)][
                    i
                ]
                self.assertEqual(self.fault(tiff(), known=known), fault)

    def test_points_that_can_not_be_used(self):
        rows = [list(r) for r in HILL]
        rows[20][33] = NOTHING
        self.assertEqual(self.fault(tiff(rows)), "known_points_not_usable")
        outside = [point(r, c) for r, c in ((-3, 5), (5, -3), (ROWS + 3, 5), (5, COLUMNS + 3))]
        outside += [KnownPoint(20.0, 46.9, 1100.0, WGS84), KnownPoint(-121.7, -46.9, 1100.0, WGS84)]
        outside += [KnownPoint(math.nan, 46.9, 1.0, WGS84), KnownPoint(-121.7, 46.9, None, WGS84)]
        outside += [(1, 2, 3), (1, 2, 3, WGS84)]
        for bad in outside:
            self.assertEqual(self.fault(tiff(), known=[*POINTS, bad]), "known_points_not_usable")
        for few in (None, (), POINTS[:2], (*POINTS[:2], POINTS[0])):
            self.assertEqual(self.fault(tiff(), known=few), "known_points_not_usable")

    def test_the_datum_of_a_point(self):
        """The same numbers are 1 to 2 m apart in the two systems: 1 m of height on this ground."""
        steep = [[1000 + 70.0 * r + 30.0 * c for c in range(COLUMNS)] for r in range(ROWS)]
        places = ((4.2, 7.9), (20.5, 33.1), (35.0, 12.6))

        def known(datum):
            for r, c in places:
                lon, lat = degrees(WEST + c * CELL, NORTH - r * CELL)
                yield KnownPoint(lon, lat, 1000 + 70 * (r - 0.5) + 30 * (c - 0.5), datum)

        files = {WGS84: tiff(steep), NAD83_2011: tiff(steep, geo={3072: 6339})}
        for of_file, data in files.items():
            for datum in files:
                fault = None if datum == of_file else MISS
                self.assertEqual(self.fault(data, known=[*known(datum)], limit_m=0.1), fault)
        for bad in ("NAD83", "NAD83(1991)", "wgs84", "", None, 7, [WGS84], math.nan):
            self.assertEqual(
                self.fault(files[WGS84], known=[*known(bad)]), "known_points_not_usable", bad
            )
            one = [*[*known(WGS84)], next(known(bad))]
            self.assertEqual(self.fault(files[WGS84], known=one), "known_points_not_usable", bad)
        with self.assertRaises(TypeError):
            KnownPoint(-121.7, 46.9, 1100.0)

    def test_points_that_do_not_see_a_shift(self):
        """The ground is flat on one side of all points. Feet and rows turned over do show."""
        places = ((9, 20), (20, 20), (20, 31), (31, 20))

        def ask(shape, at):
            rows = [[shape(r, c) for c in range(COLUMNS)] for r in range(ROWS)]
            known = [replace(point(r + 0.5, c + 0.5), height_m=shape(r, c)) for r, c in at]
            return self.fault(tiff(rows), known=known)

        def hill(r, c):
            return 1000.0 + 7 * r + 3 * c

        def south(r):  # flat for 8 rows, and not so far that the rows turned over fit too
            return min(r, 12) if r <= 20 else r - 8

        self.assertIsNone(ask(hill, places))
        flat = {
            "east": (lambda r, c: hill(r, min(c, 20)), ((9, 20), (20, 20), (31, 20))),
            "west": (lambda r, c: hill(r, max(c, 20)), ((9, 20), (20, 20), (31, 20))),
            "south": (lambda r, c: hill(south(r), c), ((12, 9), (12, 20), (12, 31))),
            "north": (lambda r, c: hill(39 - south(39 - r), c), ((27, 9), (27, 20), (27, 31))),
        }
        for side, (shape, at) in flat.items():
            self.assertEqual(ask(shape, at), "known_points_prove_nothing", side)
            # One more point that sees this side is enough.
            more = {"west": (9, 31), "north": (33, 9)}.get(side, (9, 9))
            self.assertIsNone(ask(shape, (*at, more)), side)

    def test_a_shift_out_of_the_file_shows_nothing(self):
        known = [point(3, c) for c in (10, 20, 30)]
        self.assertEqual(self.fault(tiff(), known=known), "known_points_prove_nothing")
        self.assertIsNone(self.fault(tiff(), known=[*known, point(12, 20)]))

    def test_points_that_fit_with_the_wrong_unit(self):
        """Each point is the top of a hill, or the bottom of a hole, and misses by almost the limit.
        So each other fault shows, and only one of the two wrong units does not."""
        places = ((8, 9), (17, 30), (27, 14))
        for up, miss in ((-20, 190.0), (20, -190.0)):
            rows = [
                [
                    150.0 + up * min(5.0, *(math.hypot(r - a, c - b) for a, b in places))
                    for c in range(COLUMNS)
                ]
                for r in range(ROWS)
            ]
            known = [replace(point(r + 0.5, c + 0.5), height_m=150 + miss) for r, c in places]
            found = self.fault(tiff(rows), known=known, limit_m=200)
            self.assertEqual(found, "known_points_prove_nothing", up)
            known = [replace(p, height_m=150 + math.copysign(35, miss)) for p in known]
            self.assertIsNone(self.fault(tiff(rows), known=known, limit_m=40), up)

    def test_points_that_prove_nothing(self):
        middle = [point(ROWS / 2, c) for c in (5, 20, 40)]
        self.assertEqual(self.fault(tiff(), known=middle), "known_points_prove_nothing")
        self.assertEqual(self.fault(tiff(), limit_m=5000), "known_points_prove_nothing")
        low = [[h - 999 for h in row] for row in HILL]
        known = [replace(p, height_m=p.height_m - 999) for p in POINTS]
        self.assertIsNone(self.fault(tiff(low), known=known))
        # Here the rows show, and feet and metres do not.
        found = self.fault(tiff(low), known=known, limit_m=200)
        self.assertEqual(found, "known_points_prove_nothing")


MISS = "known_point_missed"


class Box(Case):
    def test_only_the_cells_of_the_box(self):
        box = (*degrees(WEST + 104, NORTH - 296), *degrees(WEST + 196, NORTH - 204))
        for form in ({}, {"tile": 16, "packing": 5, "step": 3}):
            ground = self.good(tiff(**form), box=box)
            self.same(ground, [row[10:20] for row in HILL[20:30]])
            self.assertEqual((ground.west_m, ground.north_m), (WEST + 100, NORTH - 200))

    def test_the_box_has_four_corners(self):
        """A line of latitude is not a row: two corners alone would leave cells out."""
        west, south = degrees(WEST + 103, NORTH - 388)
        east, north = degrees(WEST + 488, NORTH - 24)
        corners = {(x, y): to_grid(x, y) for x in (west, east) for y in (south, north)}

        def cells(some):
            easts, norths = zip(*(corners[c] for c in some), strict=True)
            return (
                math.floor((NORTH - max(norths)) / CELL),
                math.ceil((NORTH - min(norths)) / CELL),
                math.floor((min(easts) - WEST) / CELL),
                math.ceil((max(easts) - WEST) / CELL),
            )

        top, bottom, left, right = cells(corners)
        self.assertNotEqual(cells([(west, south), (east, north)]), (top, bottom, left, right))
        self.assertNotEqual(cells([(west, north), (east, south)]), (top, bottom, left, right))
        ground = self.good(tiff(), box=(west, south, east, north))
        self.same(ground, [row[left:right] for row in HILL[top:bottom]])

    def test_a_box_past_the_file(self):
        west, south = degrees(WEST - 500, NORTH - 5000)
        east, north = degrees(WEST + 5000, NORTH + 500)
        self.same(self.good(tiff(), box=(west, south, east, north)))
        self.assertEqual(
            self.fault(tiff(), box=(west + 1, south, east + 1, north)), "box_outside_the_file"
        )

    def test_a_wrong_box(self):
        west, south = degrees(WEST, NORTH - 300)
        east, north = degrees(WEST + 300, NORTH)
        for bad in (
            (east, south, west, north),
            (west, north, east, south),
            (south, west, north, east),
            (west, south, east),
            (west, south, east, math.nan),
            "abcd",
            7,
        ):
            self.assertEqual(self.fault(tiff(), box=bad), "box_broken", bad)

    def test_too_many_cells(self):
        with mock.patch.object(elevation_file, "MOST_CELLS", ROWS * COLUMNS - 1):
            self.assertEqual(self.fault(tiff()), "too_many_cells")
            box = (*degrees(WEST + 104, NORTH - 296), *degrees(WEST + 196, NORTH - 204))
            self.good(tiff(), box=box)


class WithTheJoin(Case):
    def test_a_file_gives_the_bands(self):
        ground = self.good(tiff(packing=5, step=3, tile=16))
        ring = [degrees(WEST + x, NORTH - y) for x, y in ((-900, -900), (1500, -900), (1500, 1500))]
        ring += [degrees(WEST - 900, NORTH - 1500), ring[0]]
        zones = ZoneMap([Zone("a", "A", [[ring]], Limits(1150.0, 1400.0, METRES))])
        near = mock.patch.object(zone_join, "NEAR", Near(1e-6, 1e-6))
        near.start()
        self.addCleanup(near.stop)
        line = [degrees(WEST + 100, NORTH - 100), degrees(WEST + 150, NORTH - 250)]
        found = zone_join.join(Area([Leg(line, 20.0)]), zones, ground)
        self.assertIsNone(found.fault)
        self.assertEqual({t.band for t in found.touched}, {BELOW, NEAR_TREELINE})
        rows = [list(r) for r in HILL]
        rows[12][11] = 0.0
        ground = self.good(tiff(rows))
        found = zone_join.join(Area([Leg(line, 20.0)]), zones, ground)
        self.assertEqual((found.touched, found.fault), ((), "elevation_missing"))


class ItIsOff(unittest.TestCase):
    def test_it_has_no_way_out(self):
        allowed = {"math", "re", "struct", "sys", "zlib", "array", "collections.abc", "itertools"}
        allowed |= {"dataclasses", "numbers", "pathlib", "typing", "ski_planner"}
        for node in ast.walk(ast.parse(Path(elevation_file.__file__).read_text())):
            if isinstance(node, ast.ImportFrom):
                self.assertIn(node.module, allowed)
            elif isinstance(node, ast.Import):
                self.assertLessEqual({a.name for a in node.names}, allowed)


if __name__ == "__main__":
    unittest.main()
