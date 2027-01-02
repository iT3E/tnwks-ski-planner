"""An elevation file (GeoTIFF) as the Ground of zone_join, or the reason why it is not known.

It is off: no code calls it. It opens one file and sends no request. docs/zone-join.md has
the rules. The standard library reads the file, because the package has no numpy and no GDAL.

Nothing here is a guess. What the file does not say, the caller states from the metadata of
the source. If both speak and do not agree, the file is refused. At the end known points
must fit, because a file can say a wrong thing about itself."""

import math
import re
import struct
import sys
import zlib
from array import array
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from itertools import accumulate
from numbers import Real
from pathlib import Path
from typing import BinaryIO

from ski_planner import utm, zone_join

FILE_BROKEN = "elevation_file_broken"
FORM = "elevation_form_not_known"  # a good file, but of a form that we do not read
GRID = "grid_not_known"
GRID_UNIT = "grid_unit_not_known"
DATUM = "datum_not_known"
CORNER = "corner_not_known"
ROWS = "row_direction_not_known"
UNIT = "height_unit_not_known"
NO_DATA = "no_data_value_not_known"
BOX = "box_broken"
OUTSIDE = "box_outside_the_file"
TOO_LARGE = "too_many_cells"
LIMIT = "limit_not_decided"
POINTS = "known_points_not_usable"
MISSED = "known_point_missed"
NO_PROOF = "known_points_prove_nothing"

METRES, FEET, US_FEET = "m", "ft", "us_ft"
_IN_METRES = {METRES: 1.0, FEET: 0.3048, US_FEET: 1200 / 3937}
WGS84, NAD83_2011 = "WGS84", "NAD83(2011)"
EDGE, MIDDLE = "edge", "middle"  # what the corner of the file is: of the first cell

# The most that a known point may miss, in metres. It is our own choice, and was fixed before the
# runs that tried it. It finds a wrong or a shifted file, and it says nothing about steep ground or
# a slope: docs/zone-join.md. With None no file is read. It is here and no argument of load, so no
# caller can take a wider one.
LIMIT_M: float | None = 5.0
# Two points can both be right by chance, and "a few" are asked for.
LEAST_POINTS = 3
# The known points must see a shift of this many cells to each side. This is our own choice and
# has no source. A shift of fewer cells can stay unseen.
SHIFT_CELLS = 5
# The memory for 8 bytes a cell is 200 MB. A square of 24 km has 5.8 million cells of 10 m.
MOST_CELLS = 25_000_000
# Marks of "no data" that a file can have and not declare. Most are 0, negative or far too
# high, and no ground of a place is at the level of the sea. 9999 is a mark too, and in feet it
# would be a height that exists.
_MARK = 9999.0


@dataclass(frozen=True)
class KnownPoint:
    """A point of an other source, for example a survey mark. datum is WGS84 or NAD83_2011, as
    the source says it. They are 1 to 2 m apart, and nobody would see that in the file."""

    lon: float = field(repr=False)
    lat: float = field(repr=False)
    height_m: float = field(repr=False)
    datum: str


@dataclass(frozen=True)
class Stated:
    """What the metadata of the source says. It fills a gap, and it never wins over the file."""

    datum: str | None = None
    grid_unit: str | None = None
    height_unit: str | None = None
    corner: str | None = None
    no_data: float | None = None


@dataclass(frozen=True)
class Loaded:
    """The ground, or a fault and nothing."""

    ground: zone_join.Ground | None = None
    fault: str | None = None


class _NotKnown(Exception):
    pass


def load(
    path: Path,
    known: Sequence[KnownPoint],
    stated: Stated | None = None,
    box: Sequence[float] | None = None,
) -> Loaded:
    """box is west, south, east and north in degrees: only these cells are read. Each known
    point must fit the file to LIMIT_M, in the box or not."""
    if not _is_number(LIMIT_M) or LIMIT_M <= 0:
        return Loaded(fault=LIMIT)
    try:
        with path.open("rb") as file:
            return Loaded(_load(_Tiff(file), known, LIMIT_M, stated or Stated(), box))
    except _NotKnown as fault:
        return Loaded(fault=str(fault))
    except OSError:
        return Loaded(fault=FILE_BROKEN)


def _load(tiff: "_Tiff", known, limit_m, stated: Stated, box) -> zone_join.Ground:
    grid = _Grid(tiff, stated)
    _check_points(grid, known, limit_m)
    top, bottom, left, right = (0, tiff.height, 0, tiff.width) if box is None else grid.window(box)
    if (bottom - top) * (right - left) > MOST_CELLS:
        raise _NotKnown(TOO_LARGE)
    return zone_join.Ground(
        grid.zone,
        grid.west_m + left * grid.cell_m,
        grid.north_m - top * grid.cell_m,
        grid.cell_m,
        list(grid.heights(top, bottom, left, right)),
    )


def _is_number(value: object) -> bool:
    try:
        return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:  # a whole number that is too large for a float
        return False


def _only(said: set, stated: object, good: Sequence, fault: str):
    """The one answer of the file and of the caller, or the fault."""
    found = said if stated is None else said | {stated}
    if len(found) != 1 or not found <= set(good):
        raise _NotKnown(fault)
    return found.pop()


# The codes of the EPSG register.
_ZONES = {
    **{32600 + n: (n, WGS84) for n in range(1, 61)},
    **{6329 + n: (n, NAD83_2011) for n in range(1, 20)},
    **{26900 + n: (n, None) for n in range(1, 24)},  # NAD 83, and not which version of it
}
_DEGREES = {4326: WGS84, 6318: NAD83_2011, 4269: None}
_LENGTHS = {9001: METRES, 9002: FEET, 9003: US_FEET}
# Heights over the sea level of 1988. A height over the ellipsoid is about 20 m off there.
_LEVELS = {5703: METRES, 8228: FEET, 6360: US_FEET}
_WORDS = {
    **dict.fromkeys(("m", "metre", "meter", "metres", "meters"), METRES),
    **dict.fromkeys(("ft", "foot", "feet", "international foot"), FEET),
    **dict.fromkeys(("us survey foot", "us_survey_foot", "us-ft", "ftus"), US_FEET),
}


# With an other scale or offset, a number in the file is not a height.
_PLAIN = {"scale": ("1", "1.0"), "offset": ("0", "0.0")}


class _Grid:
    """Where the cells of the file are, in WGS 84 and from north to south, and their heights."""

    def __init__(self, tiff: "_Tiff", stated: Stated):
        self._tiff, keys = tiff, tiff.geo_keys()
        self.zone, datum = self._system(keys, stated)
        west, north, self.cell_m, self._is_upside_down = self._corner(keys, stated)
        here = zone_join.Ground(self.zone, west, north, self.cell_m, [[0.0]])
        if zone_join.fault_of(here):
            raise _NotKnown(GRID)
        self.to_grid = utm.to_grid(self.zone)
        if datum == NAD83_2011:
            half = self.cell_m / 2
            x, y = west + tiff.width * half, north - tiff.height * half
            east_m, north_m = _from_nad83(self.zone, x, y)
            west, north = west + east_m, north + north_m
        self.west_m, self.north_m = west, north
        self.unit = self._unit(keys, stated)
        self._no_data = self._mark(stated)

    def _system(self, keys: dict, stated: Stated) -> tuple[int, str]:
        code = keys.get(3072)
        if keys.get(1024) != 1 or code not in _ZONES:
            raise _NotKnown(GRID)
        # The size of a cell in feet can look like one in metres, so the file or the source must
        # say it. A grid in feet is known and not read.
        said = {_LENGTHS.get(keys[3076], "")} if 3076 in keys else set()
        _only(said, stated.grid_unit, (METRES,), GRID_UNIT)
        zone, datum = _ZONES[code]
        if 2048 in keys and _DEGREES.get(keys[2048], "") != datum:
            raise _NotKnown(DATUM)
        # The versions of NAD 83 are up to about 1 m apart. With only "NAD 83" in the file,
        # the source must say which one it is.
        good = (WGS84, NAD83_2011) if datum else (NAD83_2011,)
        return zone, _only({datum} - {None}, stated.datum, good, DATUM)

    def _corner(self, keys: dict, stated: Stated) -> tuple[float, float, float, bool]:
        tiff = self._tiff
        said = {{1: EDGE, 2: MIDDLE}.get(keys[1025], "")} if 1025 in keys else set()
        corner = _only(said, stated.corner, (EDGE, MIDDLE), CORNER)
        if tiff.get(274, (1,)) != (1,):
            raise _NotKnown(ROWS)
        scale, ties, matrix = map(tiff.numbers, (33550, 33922, 34264))
        if matrix and not (scale or ties) and len(matrix) == 16:
            wide, turn, _, x, turn2, high, _, y = matrix[:8]
            if turn or turn2:
                raise _NotKnown(GRID)
            column = row = 0.0
        elif scale and ties and not matrix and len(scale) == 3 and len(ties) == 6:
            # By the standard the rows go south when the number is over 0. Programs do not
            # agree on a negative one.
            if not scale[1] > 0:
                raise _NotKnown(ROWS)
            wide, high, (column, row, _, x, y, _) = scale[0], -scale[1], ties
        else:
            raise _NotKnown(GRID)
        # One number for both sides: 10,000 cells of 1 m are then off by 1 mm at most.
        if not all(map(math.isfinite, (wide, high, x, y, column, row))) or not (
            wide > 0 and math.isclose(wide, abs(high), rel_tol=1e-7)
        ):
            raise _NotKnown(GRID)
        middle = 0.5 if corner == MIDDLE else 0.0
        west, first = x - (column + middle) * wide, y - (row + middle) * high
        return west, first if high < 0 else first + tiff.height * high, wide, high > 0

    def _unit(self, keys: dict, stated: Stated) -> str:
        said = set()
        if 4099 in keys:
            said.add(_LENGTHS.get(keys[4099], ""))
        if 4096 in keys:
            said.add(_LEVELS.get(keys[4096], ""))
        for role, text in self._tiff.items():
            if role == "unittype":
                said.add(_WORDS.get(text.strip().lower(), ""))
            elif role in _PLAIN and text.strip() not in _PLAIN[role]:
                raise _NotKnown(UNIT)  # the numbers in the file are not the heights
        return _only(said, stated.height_unit, tuple(_IN_METRES), UNIT)

    def _mark(self, stated: Stated) -> float:
        """The value that means "no data", as the cells have it."""
        text = self._tiff.get(42113)
        values = [] if stated.no_data is None else [stated.no_data]
        if not all(isinstance(v, Real) for v in values):
            raise _NotKnown(NO_DATA)
        try:
            values += [] if text is None else [float(text)]
            found = {self._tiff.as_cell(float(v)) for v in values}
        except (TypeError, ValueError, OverflowError):
            raise _NotKnown(NO_DATA) from None
        if len(found) != 1 and not (found and all(map(math.isnan, found))):
            raise _NotKnown(NO_DATA)
        return found.pop()

    def heights(self, top: int, bottom: int, left: int, right: int) -> Iterator[array]:
        """In metres, from north to south. A cell with no height is NaN, and zone_join takes
        that for "not known"."""
        tiff, times, none = self._tiff, _IN_METRES[self.unit], self._no_data
        most, nan = zone_join.HIGHEST_M / times, math.nan
        rows = range(top, bottom)
        if self._is_upside_down:
            rows = range(tiff.height - 1 - top, tiff.height - 1 - bottom, -1)
        for row in tiff.rows(rows, left, right):
            yield array(
                "d",
                [h * times if 0 < h <= most and h != none and h != _MARK else nan for h in row],
            )

    def place(self, lon: float, lat: float, datum: str = WGS84) -> tuple[float, float]:
        """The row and the column, with the part of the cell."""
        east, north = self.to_grid(lon, lat)
        if datum == NAD83_2011:
            east_m, north_m = _from_nad83(self.zone, east, north)
            east, north = east + east_m, north + north_m
        return (self.north_m - north) / self.cell_m, (east - self.west_m) / self.cell_m

    def window(self, box: Sequence[float]) -> tuple[int, int, int, int]:
        if not isinstance(box, Sequence) or len(box) != 4 or not all(map(_is_number, box)):
            raise _NotKnown(BOX)
        west, south, east, north = box
        middle = utm.middle(self.zone)
        if not (middle - 7 <= west < east <= middle + 7 and 0 <= south < north <= 84):
            raise _NotKnown(BOX)
        corners = [self.place(x, y) for x in (west, east) for y in (south, north)]
        rows, columns = zip(*corners, strict=True)
        top, left = max(0, math.floor(min(rows))), max(0, math.floor(min(columns)))
        bottom = min(self._tiff.height, math.ceil(max(rows)))
        right = min(self._tiff.width, math.ceil(max(columns)))
        if top >= bottom or left >= right:
            raise _NotKnown(OUTSIDE)
        return top, bottom, left, right

    def height_at(self, row: float, column: float, is_mirrored: bool = False) -> float:
        """The height between the middles of four cells, or NaN. With is_mirrored, as if the
        rows went the other way."""
        row, column = row - 0.5, column - 0.5
        r, c = math.floor(row), math.floor(column)
        if not (0 <= r < self._tiff.height - 1 and 0 <= c < self._tiff.width - 1):
            return math.nan
        down, side = row - r, column - c
        if is_mirrored:
            r, down = self._tiff.height - 2 - r, 1 - down
        (a, b), (d, e) = self.heights(r, r + 2, c, c + 2)
        return (a * (1 - side) + b * side) * (1 - down) + (d * (1 - side) + e * side) * down


def _check_points(grid: _Grid, known: Sequence[KnownPoint], limit_m: float) -> None:
    """Each point must fit. And the points must be able to find a fault: with the rows the
    other way, with feet for metres, or some cells to one side, one of them must miss. Points on
    flat ground, or a limit that is too wide, prove nothing."""
    if not isinstance(known, Sequence) or len({_as_tuple(p)[:2] for p in known}) < LEAST_POINTS:
        raise _NotKnown(POINTS)
    pairs, mirrored, places = [], [], []
    for point in known:
        lon, lat, height, datum = _as_tuple(point)
        if not (abs(lon - utm.middle(grid.zone)) <= 7 and 0 <= lat <= 84):
            raise _NotKnown(POINTS)
        place = grid.place(lon, lat, datum)
        found = grid.height_at(*place)
        if math.isnan(found):
            raise _NotKnown(POINTS)  # outside the file, or beside a cell with no height
        pairs.append((found, height))
        places.append((*place, height))
        mirrored.append((grid.height_at(*place, is_mirrored=True), height))

    def fits(those: list[tuple[float, float]], times: float = 1.0) -> bool:
        return all(abs(found * times - height) <= limit_m for found, height in those)

    if not fits(pairs):
        raise _NotKnown(MISSED)
    if fits(mirrored) or fits(pairs, 0.3048) or fits(pairs, 1 / 0.3048):
        raise _NotKnown(NO_PROOF)
    for down, right in ((-SHIFT_CELLS, 0), (SHIFT_CELLS, 0), (0, -SHIFT_CELLS), (0, SHIFT_CELLS)):
        moved = [(grid.height_at(r + down, c + right), height) for r, c, height in places]
        # A point that leaves the file or comes to a hole shows nothing.
        if fits([pair for pair in moved if not math.isnan(pair[0])]):
            raise _NotKnown(NO_PROOF)


def _as_tuple(point: KnownPoint) -> tuple[float, float, float, str]:
    found = (point.lon, point.lat, point.height_m) if isinstance(point, KnownPoint) else ()
    if not found or not all(map(_is_number, found)) or point.datum not in (WGS84, NAD83_2011):
        raise _NotKnown(POINTS)
    return *found, point.datum


# From ITRF2014 to NAD83(2011) at 2010.0, EPSG 8970: metres, thousandths of a second of arc,
# and parts per billion. WGS 84 is the same as ITRF2014 to some centimetres. The ground moves
# about 2 cm a year against it, so after 2010 the result is some tenths of a metre off. That is
# much less than a cell, and without the change it is 1 to 2 m.
_MOVE = (1.0053, -1.90921, -0.54157)
_TURN = tuple(math.radians(x / 3_600_000) for x in (26.78138, -0.42027, 10.93206))
_GROW = 0.36891e-9


def _from_nad83(zone: int, east_m: float, north_m: float) -> tuple[float, float]:
    """What to add to east and north of NAD83(2011) to get WGS 84, at this place. It is the
    same to less than 1 cm for all of a file."""
    to_grid = utm.to_grid(zone)
    lon, lat = utm.middle(zone), north_m / 111_000
    for _ in range(30):
        east, north = to_grid(lon, lat)
        lat += (north_m - north) / 111_200
        lon += (east_m - east) / (111_300 * math.cos(math.radians(lat)))
    a, b = math.radians(lon), math.radians(lat)
    flat = 1 / 298.257223563
    square = flat * (2 - flat)
    radius = 6378137.0 / math.sqrt(1 - square * math.sin(b) ** 2)
    x, y = radius * math.cos(b) * math.cos(a), radius * math.cos(b) * math.sin(a)
    z = radius * (1 - square) * math.sin(b)
    (mx, my, mz), (rx, ry, rz) = _MOVE, _TURN
    dx = mx + _GROW * x + rz * y - ry * z
    dy = my + _GROW * y - rz * x + rx * z
    dz = mz + _GROW * z + ry * x - rx * y
    to_east = -math.sin(a) * dx + math.cos(a) * dy
    to_north = -math.sin(b) * (math.cos(a) * dx + math.sin(a) * dy) + math.cos(b) * dz
    new = to_grid(
        lon - math.degrees(to_east / (radius * math.cos(b))),
        lat - math.degrees(to_north / (radius * (1 - square) / (1 - square * math.sin(b) ** 2))),
    )
    return new[0] - east_m, new[1] - north_m


# The file. A TIFF has a list of tags, and the cells are in blocks: strips or tiles.

_KINDS = {1: "B", 2: "B", 3: "H", 4: "I", 5: "II", 6: "b", 7: "B", 8: "h", 9: "i", 10: "ii"}
_KINDS |= {11: "f", 12: "d", 13: "I", 16: "Q", 17: "q", 18: "Q"}
# The kind and the bits of a number: a height needs 16 bits or more.
_CELLS = {(1, 16): "H", (1, 32): "I", (2, 16): "h", (2, 32): "i", (3, 32): "f", (3, 64): "d"}
_MOST_TAG_BYTES = 1 << 24


class _Tiff:
    def __init__(self, file: BinaryIO):
        self._file = file
        self._size = file.seek(0, 2)
        head = self._take(0, 8)
        self._order = {b"II": "<", b"MM": ">"}.get(head[:2])
        if self._order is None:
            raise _NotKnown(FILE_BROKEN)
        (version,) = self._unpack("H", head[2:4])
        if version == 42:
            self._entry, self._inline, first = ("H", "HHI"), 4, self._unpack("I", head[4:])[0]
        elif version == 43 and self._unpack("HH", head[4:]) == (8, 0):
            self._entry, self._inline, first = (
                ("Q", "HHQ"),
                8,
                self._unpack("Q", self._take(8, 8))[0],
            )
        else:
            raise _NotKnown(FILE_BROKEN)
        self._tags, after = self._list(first)
        if self.get(254, (0,)) != (0,):
            raise _NotKnown(FORM)
        self._check_others(after)
        self.width, self.height = self._one(256), self._one(257)
        kind = (self._one(339, 1), self._one(258, 1))
        if kind not in _CELLS or self._one(277, 1) != 1:
            raise _NotKnown(FORM)
        self._code = _CELLS[kind]
        self._packing, self._step = self._one(259, 1), self._one(317, 1)
        if self._packing not in (1, 5, 8, 32946) or self._step not in (1, 2, 3):
            raise _NotKnown(FORM)
        if self._step == 3 and self._code not in "fd":
            raise _NotKnown(FORM)
        self._tiles = 322 in self._tags
        if self._tiles:
            self._wide, self._high = self._one(322), self._one(323)
            offsets, lengths = self.numbers(324), self.numbers(325)
        else:
            self._wide, self._high = self.width, min(self._one(278, self.height), self.height)
            offsets, lengths = self.numbers(273), self.numbers(279)
        if not all((self.width, self.height, self._wide, self._high, offsets, lengths)):
            raise _NotKnown(FILE_BROKEN)
        if self._wide * self._high > MOST_CELLS:
            raise _NotKnown(TOO_LARGE)
        self._across = -(-self.width // self._wide)
        blocks = self._across * -(-self.height // self._high)
        if not len(offsets) == len(lengths) == blocks:
            raise _NotKnown(FILE_BROKEN)
        self._offsets, self._lengths = offsets, lengths

    def _take(self, at: int, length: int) -> bytes:
        if not 0 <= at <= at + length <= self._size:
            raise _NotKnown(FILE_BROKEN)
        self._file.seek(at)
        found = self._file.read(length)
        if len(found) != length:
            raise _NotKnown(FILE_BROKEN)
        return found

    def _unpack(self, form: str, data: bytes) -> tuple:
        return struct.unpack(self._order + form, data)

    def _list(self, at: int) -> tuple[dict[int, tuple[int, int, bytes]], int]:
        """The tags of one picture, and where the next picture is."""
        count, entry = self._entry
        wide = struct.calcsize("<" + count)
        (length,) = self._unpack(count, self._take(at, wide))
        size = struct.calcsize("<" + entry) + self._inline
        if length > 1000:
            raise _NotKnown(FILE_BROKEN)
        data, tags = self._take(at + wide, length * size), {}
        for i in range(0, len(data), size):
            tag, kind, n = self._unpack(entry, data[i : i + size - self._inline])
            if tag in tags:
                raise _NotKnown(FILE_BROKEN)
            tags[tag] = (kind, n, data[i + size - self._inline : i + size])
        last = self._take(at + wide + length * size, self._inline)
        return tags, self._unpack("I" if self._inline == 4 else "Q", last)[0]

    def _check_others(self, at: int) -> None:
        """Smaller copies of the picture are fine. A mask says "no data" in a way that we do
        not read, and with a second picture it is open which one has the heights."""
        count = 0
        while at:
            count += 1
            if count > 100:  # a list with no end
                raise _NotKnown(FILE_BROKEN)
            tags, at = self._list(at)
            kind = self.get(254, (0,), tags)
            if kind[0] & 4:
                raise _NotKnown(NO_DATA)
            if not kind[0] & 1:
                raise _NotKnown(FORM)

    def get(self, tag: int, other=None, tags: dict | None = None):
        """The numbers of a tag, or its text."""
        tags = self._tags if tags is None else tags
        if tag not in tags:
            return other
        kind, n, data = tags[tag]
        form = _KINDS.get(kind)
        length = n * struct.calcsize("<" + form) if form else 0
        if not length or length > _MOST_TAG_BYTES:
            raise _NotKnown(FILE_BROKEN)
        if length > self._inline:
            data = self._take(self._unpack("I" if self._inline == 4 else "Q", data)[0], length)
        if kind == 2:
            return data[:length].split(b"\0")[0].decode("latin-1")
        return self._unpack(form[0] * (n * len(form)), data[:length])

    def numbers(self, tag: int, other: tuple = ()) -> tuple:
        found = self.get(tag, other)
        if not isinstance(found, tuple):
            raise _NotKnown(FILE_BROKEN)
        return found

    def _one(self, tag: int, other: int | None = None) -> int:
        found = self.get(tag, None if other is None else (other,))
        if not isinstance(found, tuple) or len(found) != 1 or not isinstance(found[0], int):
            raise _NotKnown(FORM if found else FILE_BROKEN)
        return found[0]

    def geo_keys(self) -> dict[int, int]:
        """The keys of the GeoTIFF standard that have one whole number."""
        data = self.get(34735)
        if not isinstance(data, tuple) or len(data) < 4 or len(data) < 4 + 4 * data[3]:
            raise _NotKnown(GRID)
        found: dict[int, int] = {}
        for i in range(4, 4 + 4 * data[3], 4):
            key, where, _, value = data[i : i + 4]
            if where == 0:
                if key in found:
                    raise _NotKnown(GRID)
                found[key] = value
        return found

    def items(self) -> list[tuple[str, str]]:
        """What GDAL writes on the heights: the role and the text."""
        text = self.get(42112, "")
        if not isinstance(text, str):
            raise _NotKnown(UNIT)
        found = []
        for head, body in re.findall(r"<Item\b([^<>]*)>([^<]*)<", text):
            role = re.search(r"""\brole\s*=\s*["']([^"']*)["']""", head)
            if role:
                found.append((role[1].lower(), body))
        return found

    def as_cell(self, value: float) -> float:
        """A number as a cell of this file has it: 32 bits do not hold each number."""
        if self._code == "f" and math.isfinite(value):
            return struct.unpack("<f", struct.pack("<f", value))[0]
        return value

    def rows(self, rows: range, left: int, right: int) -> Iterator[array]:
        now, blocks = None, []
        first = left // self._wide
        for r in rows:
            if r // self._high != now:
                now = r // self._high
                blocks = [
                    self._block(now * self._across + k)
                    for k in range(first, (right - 1) // self._wide + 1)
                ]
            at, row = r % self._high * self._wide, array("d")
            for block in blocks:
                row.extend(array("d", block[at : at + self._wide]))
            yield row[left - first * self._wide : right - first * self._wide]

    def _block(self, i: int) -> array:
        high = self._high
        if not self._tiles:  # the last strip can be lower
            high = min(high, self.height - i * self._high)
        cells = self._wide * high
        if not self._offsets[i] and not self._lengths[i]:
            return array("d", [math.nan]) * cells  # left out: no cell has a height
        if not self._offsets[i] or not self._lengths[i]:
            raise _NotKnown(FILE_BROKEN)
        size = array(self._code).itemsize
        want = cells * size
        data = self._take(self._offsets[i], self._lengths[i])
        if self._packing == 5:
            data = _from_lzw(data, want)
        elif self._packing != 1:
            try:
                data = zlib.decompressobj().decompress(data, want)
            except zlib.error:
                raise _NotKnown(FILE_BROKEN) from None
        if len(data) < want:
            raise _NotKnown(FILE_BROKEN)
        return self._cells(data[:want], size)

    def _cells(self, data: bytes, size: int) -> array:
        found, line = array(self._code), self._wide * size
        if self._step == 3:
            # Each row has the first bytes of all numbers, then the second ones, and so on.
            # A byte is the difference to the one before.
            for at in range(0, len(data), line):
                row, turned = _summed(data[at : at + line], 255), bytearray(line)
                for k in range(size):
                    turned[k::size] = bytes(row[k * self._wide : (k + 1) * self._wide])
                found.frombytes(turned)
            if sys.byteorder == "little":
                found.byteswap()
            return found
        if self._step == 2:
            whole = array({2: "H", 4: "I", 8: "Q"}[size], data)
            if self._is_swapped():
                whole.byteswap()
            most = (1 << 8 * size) - 1
            for at in range(0, len(whole), self._wide):
                whole[at : at + self._wide] = array(
                    whole.typecode, _summed(whole[at : at + self._wide], most)
                )
            found.frombytes(whole.tobytes())
            return found
        found.frombytes(data)
        if self._is_swapped():
            found.byteswap()
        return found

    def _is_swapped(self) -> bool:
        return (self._order == "<") != (sys.byteorder == "little")


def _summed(values: Sequence[int], most: int) -> list[int]:
    return list(accumulate(values, lambda a, b: (a + b) & most))


_BYTES = [*(bytes((i,)) for i in range(256)), b"", b""]


def _from_lzw(data: bytes, want: int) -> bytes:
    """LZW as TIFF has it: codes of 9 to 12 bits, the first bit first."""
    out, table, old = bytearray(), list(_BYTES), b""
    bits, have, wide = 0, 0, 9
    for byte in data:
        bits, have = bits << 8 | byte, have + 8
        if have < wide:
            continue
        have -= wide
        code, bits = bits >> have, bits & ((1 << have) - 1)
        if code == 257:
            break
        if code == 256:
            table, old, wide = list(_BYTES), b"", 9
            continue
        if code < len(table):
            new = table[code]
            if old:
                table.append(old + new[:1])
        elif code == len(table) and old:
            new = old + old[:1]
            table.append(new)
        else:
            raise _NotKnown(FILE_BROKEN)
        out += new
        old = new
        if len(out) >= want:
            break
        n = len(table)
        if n > 4097:
            raise _NotKnown(FILE_BROKEN)
        # One code early: the writer is one entry ahead.
        wide = 9 if n < 511 else 10 if n < 1023 else 11 if n < 2047 else 12
    return bytes(out)
