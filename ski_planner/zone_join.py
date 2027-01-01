"""Which zones and elevation bands of the avalanche centers the area of a place touches.

It is off: only place_join.py calls it, and nothing calls that one. It sends no request.
docs/zone-join.md has the rules and what is open.

The ground is the cells of the elevation grid. A cell belongs to the area as soon as the
area touches it. Each fault gives no zone and no band at all, so that nobody takes half
a list for the whole one."""

import math
from bisect import bisect_left
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from numbers import Real

from ski_planner import units, utm
from ski_planner.places import BANDS

BELOW, NEAR_TREELINE, ABOVE = BANDS
FEET, METRES = "ft", "m"  # the units of the limits

NEAR_NOT_DECIDED = "near_not_decided"
NEAR_TOO_WIDE = "near_wider_than_the_grid"
AREA_BROKEN = "area_broken"
OUTLINE_BROKEN = "outline_broken"
GROUND_BROKEN = "ground_broken"
OUTSIDE = "outside_the_outlines"  # all of the area
PARTLY_OUTSIDE = "partly_outside_the_outlines"  # it touches a zone, and also other ground
ELEVATION_MISSING = "elevation_missing"
LIMITS_MISSING = "band_limits_missing"

# No ground of Washington and Oregon is outside these, so such a height is a mark of
# "no data", for example -9999.
LOWEST_M, HIGHEST_M = -100.0, 4400.0
# A line that is straight in longitude and latitude is bent on the grid. In pieces of
# this length it is off by less than 2 mm.
_PIECE_M = 250.0
# The precision of the calculation, and no limit for "near": a gap between two outlines
# that is wider than about two times this is always ground outside. A narrower one can be.
_PRECISION_M = 0.01
# So far from the middle of its zone a UTM grid is still good.
_MOST_DEGREES = 7.0
# What the corner of a UTM grid can be. To the sides: as far as _MOST_DEGREES goes at the
# equator, where a degree is widest. To the north: from the equator to 84 degrees, where UTM
# ends. Other numbers are no place on this grid.
_MOST_EAST_M = utm.to_grid(1)(utm.middle(1) + _MOST_DEGREES, 0.0)[0] - utm.EAST_M
_MOST_NORTH_M = utm.to_grid(1)(utm.middle(1), 84.0)[1]
# The cells that we can use. The finest elevation that is public for whole states has 1 m.
# The common coarse ones have 30 and about 90 m, and a larger cell hides a ridge or a gully.
_LEAST_CELL_M, _MOST_CELL_M = 1.0, 100.0
# A line far from the place is cut too, in pieces of this length at most. In one piece, a
# line of more than 9 degrees is bent so much that it can come to the wrong side of the
# place. The bend goes down with the square of the length.
_LONG_DEGREES = 1.0
# So far around the place an outline is in short pieces. A long piece must bend less than this.
_MARGIN_DEGREES = 0.1
# An outline that goes farther from the middle of the grid is none of a center. About 90
# degrees from there, close to the equator, the grid has no good numbers: a line would have
# no end, or it would be lost.
_FAR_DEGREES = 45.0

Ring = Sequence[Sequence[float]]  # [longitude, latitude], as in GeoJSON
Line = tuple[float, float, float, float]  # in cells: column and row, two times
Cells = dict[int, set[int]]  # the columns of each row


@dataclass(frozen=True)
class Near:
    """So close to an edge counts as both sides of it. A number that is there is over 0. With
    no height, no height decides a band: all bands of a zone count."""

    distance_m: float
    height_m: float | None = None


# Section 4.1.3 of the Design Doc: 10,000 ft from the border between two zones, and both count.
# The same distance from the outer edge of all zones is "not known", because nobody has decided
# that yet. The Design Doc has no number for the height. NEAR is here and no argument of join, so
# no caller can take an other one, for example one that is stored.
BORDER_FT = 10_000
NEAR: Near | None = Near(BORDER_FT / units.FEET_PER_METER)


@dataclass(frozen=True)
class Leg:
    """A way, and how far the area reaches on EACH side of it."""

    line: Ring = field(repr=False)
    each_side_m: float


@dataclass(frozen=True)
class Area:
    """The area of a place. A slope is one ring, and its last point can be left out. There is
    always a leg: with the legs lost, the answer for a slope alone would look complete."""

    legs: Sequence[Leg] = field(repr=False)
    slopes: Sequence[Ring] = field(default=(), repr=False)


@dataclass(frozen=True)
class Limits:
    """Below low is below treeline, from low to high is near treeline, and over high is
    above treeline. The unit is the one that the source states, FEET or METRES. With no
    unit or an other one, the limits are not known."""

    low: float
    high: float
    unit: str


@dataclass(frozen=True)
class Zone:
    """One zone of a center. Its parts have the form of a GeoJSON MultiPolygon: each part
    is its outer ring, and then its holes. The last point of a ring is its first one."""

    center: str
    zone: str
    parts: Sequence[Sequence[Ring]] = field(repr=False)
    limits: Limits | None = None


@dataclass(frozen=True)
class Ground:
    """The elevation in metres on a UTM grid, rows from north to south. west_m and north_m
    are the outer corner of the first cell. It must reach one cell past the area."""

    utm_zone: int
    west_m: float
    north_m: float
    cell_m: float
    heights: Sequence[Sequence[float | None]] = field(repr=False)


@dataclass(frozen=True)
class Touched:
    center: str
    zone: str
    band: str


@dataclass(frozen=True)
class Joined:
    """All that the area touches, or a fault and nothing. A fault is "not known". It is
    never "no zone", and there is no nearest zone."""

    touched: tuple[Touched, ...] = ()
    fault: str | None = None


class _NotKnown(Exception):
    pass


class ZoneMap:
    """The outlines, checked one time for all places. One broken outline makes the whole map
    not known, because nobody can say where that zone is."""

    def __init__(self, zones: Iterable[Zone]):
        self.is_broken = not isinstance(zones, Iterable)
        self.zones = () if self.is_broken else tuple(zones)
        self.parts: list[tuple[int, list[list[tuple[float, float]]]]] = []
        try:
            for i, zone in enumerate(self.zones):
                self.parts += [(i, rings) for rings in _parts(zone)]
        except _NotKnown:
            self.is_broken = True


def join(area: Area, zones: ZoneMap, ground: Ground) -> Joined:
    """Each input is checked before its use, and one of a wrong kind is a fault of the
    answer. So an error that comes out of here is a fault of this code."""
    try:
        return Joined(_join(area, zones, ground, NEAR))
    except _NotKnown as fault:
        return Joined(fault=str(fault))


def fault_of(thing: Area | Ground) -> str | None:
    """The fault that join gives for this input alone. The loaders ask it, so that each rule
    on an input is in one place."""
    try:
        _Grid(thing) if isinstance(thing, Ground) else _shapes(thing)
    except _NotKnown as fault:
        return str(fault)
    return None


def _join(area: Area, zones: ZoneMap, ground: Ground, near: Near | None) -> tuple[Touched, ...]:
    if (
        not isinstance(near, Near)
        or not (_is_number(near.distance_m) and near.distance_m > 0)
        or not (near.height_m is None or (_is_number(near.height_m) and near.height_m > 0))
    ):
        raise _NotKnown(NEAR_NOT_DECIDED)
    if not isinstance(zones, ZoneMap) or zones.is_broken:
        raise _NotKnown(OUTLINE_BROKEN)
    grid = _Grid(ground)
    shapes = _shapes(area)
    cells = grid.cells(shapes)
    heights = {(r, c): grid.heights(r, c) for r, row in cells.items() for c in row}
    if grid.reach(near.distance_m) > max(grid.rows, grid.columns):
        raise _NotKnown(NEAR_TOO_WIDE)
    parts = grid.parts(zones, shapes, near.distance_m)
    # Ground outside each outline counts from the same distance as a zone does.
    if not _is_all_covered(grid, parts, _grown(cells, grid.reach(near.distance_m))):
        is_in_a_zone = any(True for _ in _touches(grid, parts, cells, near.distance_m))
        raise _NotKnown(PARTLY_OUTSIDE if is_in_a_zone else OUTSIDE)
    found = set()
    for i, r, c in _touches(grid, parts, cells, near.distance_m):
        zone, (low, high) = zones.zones[i], heights[r, c]
        found |= {
            Touched(zone.center, zone.zone, band) for band in _bands(zone, low, high, near.height_m)
        }
    return tuple(sorted(found, key=lambda t: (t.center, t.zone, BANDS.index(t.band))))


def _bands(zone: Zone, low: float, high: float, near_m: float | None) -> Iterator[str]:
    """All bands of the zone, until it has published heights and the Design Doc has a number for
    near them (section 4.1.3). So no band that is higher can get lost.

    Then the bands of the ground from low to high. On a limit, or near it, both count. Ground
    below all heights that the center publishes is below treeline, and ground above all of
    them is above treeline."""
    # Heights that nobody can read are a fault, also while no band depends on them.
    limits = None if zone.limits is None else _limits_m(zone.limits)
    if limits is None or near_m is None:
        yield from BANDS
        return
    lower, upper = limits
    if low <= lower + near_m:
        yield BELOW
    if high >= lower - near_m and low <= upper + near_m:
        yield NEAR_TREELINE
    if high >= upper - near_m:
        yield ABOVE


_PER_METRE = {FEET: units.FEET_PER_METER, METRES: 1.0}


def _limits_m(limits: Limits) -> tuple[float, float]:
    """The limits in metres. No other place changes their unit."""
    if (
        not isinstance(limits, Limits)
        or not (_is_number(limits.low) and _is_number(limits.high))
        or not isinstance(limits.unit, str)
        or limits.unit not in _PER_METRE
    ):
        raise _NotKnown(LIMITS_MISSING)
    low, high = (x / _PER_METRE[limits.unit] for x in (limits.low, limits.high))
    if not LOWEST_M <= low <= high <= HIGHEST_M:
        raise _NotKnown(LIMITS_MISSING)
    return low, high


# The form of the outlines and of the area.


def _is_number(value: object) -> bool:
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # a whole number that is too large for a float
        return False


def _is_list(value: object) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray)


def _points(line: Ring, fault: str) -> list[tuple[float, float]]:
    """The points, with no point two times in a row."""
    if not _is_list(line):
        raise _NotKnown(fault)
    found: list[tuple[float, float]] = []
    for point in line:
        if not _is_list(point) or len(point) < 2:
            raise _NotKnown(fault)
        lon, lat = point[0], point[1]
        if not (_is_number(lon) and _is_number(lat) and abs(lon) <= 180 and 0 <= lat <= 84):
            raise _NotKnown(fault)
        if not found or found[-1] != (lon, lat):
            found.append((float(lon), float(lat)))
    return found


def _parts(zone: Zone) -> list[list[list[tuple[float, float]]]]:
    if not isinstance(zone, Zone) or not all(
        isinstance(x, str) and x.strip() for x in (zone.center, zone.zone)
    ):
        raise _NotKnown(OUTLINE_BROKEN)
    if not _is_list(zone.parts) or not zone.parts or not all(map(_is_list, zone.parts)):
        raise _NotKnown(OUTLINE_BROKEN)
    parts = [[_points(ring, OUTLINE_BROKEN) for ring in part] for part in zone.parts]
    for rings in parts:
        # A ring that is open can be one that was cut off.
        if not rings or any(len(ring) < 4 or ring[0] != ring[-1] for ring in rings):
            raise _NotKnown(OUTLINE_BROKEN)
        if _has_contact(rings):
            raise _NotKnown(OUTLINE_BROKEN)
        outer, *holes = rings
        for i, hole in enumerate(holes):
            others = holes[:i] + holes[i + 1 :]
            if not _is_in(outer, *hole[0]) or any(_is_in(x, *hole[0]) for x in others):
                raise _NotKnown(OUTLINE_BROKEN)
    return parts


def _is_in(ring: list[tuple[float, float]], x: float, y: float) -> bool:
    found = False
    for (x0, y0), (x1, y1) in pairwise(ring):
        if (y0 > y) != (y1 > y) and x0 + (y - y0) * (x1 - x0) / (y1 - y0) < x:
            found = not found
    return found


def _has_contact(rings: list[list[tuple[float, float]]]) -> bool:
    """Do two lines of these rings cross or touch, other than one line and the next?"""
    lines = []
    for k, ring in enumerate(rings):
        last = len(ring) - 2
        for i in range(last + 1):
            (x0, y0), (x1, y1) = ring[i], ring[i + 1]
            x2, y2 = ring[(i + 1) % (last + 1) + 1]
            # Straight back on the same line.
            if (
                _side(x0, y0, x1, y1, x2, y2) == 0
                and (x1 - x0) * (x2 - x1) + (y1 - y0) * (y2 - y1) < 0
            ):
                return True
            lines.append((min(x0, x1), max(x0, x1), k, i, last, x0, y0, x1, y1))
    lines.sort()
    active: list[tuple] = []
    for line in lines:
        active = [other for other in active if other[1] >= line[0]]
        for other in active:
            is_next = line[2] == other[2] and abs(line[3] - other[3]) in (1, line[4])
            if not is_next and _touch(line[5:], other[5:]):
                return True
        active.append(line)
    return False


def _side(ax, ay, bx, by, px, py) -> float:
    return (bx - ax) * (py - ay) - (by - ay) * (px - ax)


def _touch(a: Line, b: Line) -> bool:
    ax, ay, bx, by = a
    cx, cy, dx, dy = b
    if max(ay, by) < min(cy, dy) or max(cy, dy) < min(ay, by):
        return False
    if max(ax, bx) < min(cx, dx) or max(cx, dx) < min(ax, bx):
        return False
    one, two = _side(ax, ay, bx, by, cx, cy), _side(ax, ay, bx, by, dx, dy)
    three, four = _side(cx, cy, dx, dy, ax, ay), _side(cx, cy, dx, dy, bx, by)
    return min(one, two) <= 0 <= max(one, two) and min(three, four) <= 0 <= max(three, four)


Shape = tuple[list[tuple[float, float]], float, bool]  # points, metres on each side, is a ring


def _shapes(area: Area) -> list[Shape]:
    if not isinstance(area, Area) or not (_is_list(area.legs) and _is_list(area.slopes)):
        raise _NotKnown(AREA_BROKEN)
    if not area.legs:
        raise _NotKnown(AREA_BROKEN)
    found: list[Shape] = []
    for leg in area.legs:
        if not isinstance(leg, Leg) or not (_is_number(leg.each_side_m) and leg.each_side_m > 0):
            raise _NotKnown(AREA_BROKEN)
        line = _points(leg.line, AREA_BROKEN)
        if len(line) < 2:
            raise _NotKnown(AREA_BROKEN)
        found.append((line, float(leg.each_side_m), False))
    for slope in area.slopes:
        ring = _points(slope, AREA_BROKEN)
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        if len(ring) < 4 or _has_contact([ring]):
            raise _NotKnown(AREA_BROKEN)
        found.append((ring, 0.0, True))
    return found


# The grid. All lengths from here on are in cells, and a cell is the square from its row
# and column to the next ones.


class _Part:
    """One part of a zone on the grid."""

    def __init__(self, zone: int, lines: list[Line]):
        self.zone, self.lines = zone, lines
        self._rows: dict[int, list[Line]] = {}
        for line in lines:
            low, high = sorted((line[1], line[3]))
            for r in range(math.floor(low), math.floor(high) + 1):
                self._rows.setdefault(r, []).append(line)
        self._middles: dict[int, list[float]] = {}

    def has(self, x: float, y: float) -> bool:
        return sum(at < x for at in self._crossings(y, self._rows.get(math.floor(y), ()))) % 2 == 1

    def has_middle(self, r: int, c: int) -> bool:
        if r not in self._middles:
            self._middles[r] = sorted(self._crossings(r + 0.5, self._rows.get(r, ())))
        return bisect_left(self._middles[r], c + 0.5) % 2 == 1

    @staticmethod
    def _crossings(y: float, lines: Iterable[Line]) -> Iterator[float]:
        for x0, y0, x1, y1 in lines:
            if (y0 > y) != (y1 > y):
                yield x0 + (y - y0) * (x1 - x0) / (y1 - y0)


class _Grid:
    def __init__(self, ground: Ground):
        if not isinstance(ground, Ground) or not _is_list(ground.heights) or not ground.heights:
            raise _NotKnown(GROUND_BROKEN)
        if not all(map(_is_list, ground.heights)):
            raise _NotKnown(GROUND_BROKEN)
        numbers = (ground.west_m, ground.north_m, ground.cell_m)
        self.rows, self.columns = len(ground.heights), len(ground.heights[0])
        is_even = all(len(row) == self.columns for row in ground.heights)
        if (
            not (is_even and self.columns and all(map(_is_number, numbers)))
            or not _LEAST_CELL_M <= ground.cell_m <= _MOST_CELL_M
            or abs(ground.west_m - utm.EAST_M) > _MOST_EAST_M
            or not 0 < ground.north_m <= _MOST_NORTH_M
            or type(ground.utm_zone) is not int
            or not 1 <= ground.utm_zone <= 60
        ):
            raise _NotKnown(GROUND_BROKEN)
        self._ground = ground
        self._convert = utm.to_grid(ground.utm_zone)
        east = ground.west_m + self.columns * ground.cell_m
        # A metre of ground can be a little more than a metre of the grid.
        self._stretch = max(1.0, utm.stretch(ground.west_m), utm.stretch(east))
        self.precision = _PRECISION_M / ground.cell_m

    def reach(self, metres: float) -> float:
        return metres * self._stretch / self._ground.cell_m

    def _lines(self, points: list[tuple[float, float]], box: tuple | None = None) -> list[Line]:
        """The line on the grid. Outside the box it is in long pieces."""
        found = []
        middle = utm.middle(self._ground.utm_zone)
        ground, old = self._ground, None
        for i, (lon, lat) in enumerate(points):
            if box and abs(lon - middle) > _FAR_DEGREES:
                raise _NotKnown(OUTLINE_BROKEN)
            steps = 1
            if i:
                lon0, lat0 = points[i - 1]
                steps = math.ceil(max(abs(lon - lon0), abs(lat - lat0)) / _LONG_DEGREES)
                if box is None or _meet(_box([(lon0, lat0), (lon, lat)]), box):
                    wide = (lon - lon0) * math.cos(math.radians(min(lat, lat0)))
                    steps = math.ceil(math.hypot(wide, lat - lat0) * 111700 / _PIECE_M) or 1
            for k in range(1, steps + 1):
                x = lon if k == steps else lon0 + (lon - lon0) * k / steps
                y = lat if k == steps else lat0 + (lat - lat0) * k / steps
                if box is None and abs(x - middle) > _MOST_DEGREES:
                    raise _NotKnown(GROUND_BROKEN)
                east, north = self._convert(x, y)
                new = (
                    (east - ground.west_m) / ground.cell_m,
                    (ground.north_m - north) / (ground.cell_m),
                )
                if old:
                    found.append((*old, *new))
                old = new
        return found

    def cells(self, shapes: list[Shape]) -> Cells:
        """Each cell that the area touches."""
        found: Cells = {}
        made = [(self._lines(points), self.reach(side), ring) for points, side, ring in shapes]
        # Before the first cell: an area that goes far past the grid has no end of cells.
        for lines, reach, _ in made:
            west, north, east, south = _box([p for line in lines for p in (line[:2], line[2:])])
            if min(west, north) - reach < 0:
                raise _NotKnown(ELEVATION_MISSING)
            if east + reach > self.columns or south + reach > self.rows:
                raise _NotKnown(ELEVATION_MISSING)
        for lines, reach, is_ring in made:
            for line in lines:
                for r, c in _around(line, reach):
                    row = found.setdefault(r, set())
                    if c not in row and _is_near(line, r, c, reach):
                        row.add(c)
            if is_ring:
                part = _Part(0, lines)
                rows = [y for line in lines for y in (line[1], line[3])]
                columns = [x for line in lines for x in (line[0], line[2])]
                wide = range(math.floor(min(columns)), math.floor(max(columns)) + 1)
                for r in range(math.floor(min(rows)), math.floor(max(rows)) + 1):
                    found.setdefault(r, set()).update(c for c in wide if part.has_middle(r, c))
        return found

    def parts(self, zones: ZoneMap, shapes: list[Shape], near_m: float) -> list[_Part]:
        """The parts of the zones that are not far away."""
        west, south, east, north = _box([p for points, _, _ in shapes for p in points])
        most = max(side for _, side, _ in shapes) + near_m + 3 * self._ground.cell_m
        up = most / 110000
        # A margin: a long line that is bent on the grid must not get in.
        side = up / math.cos(math.radians(north + up)) + _MARGIN_DEGREES
        box = (west - side, south - up - _MARGIN_DEGREES, east + side, north + up + _MARGIN_DEGREES)
        return [
            _Part(i, [line for ring in rings for line in self._lines(ring, box)])
            for i, rings in zones.parts
            if _meet(_box(rings[0]), box)
        ]

    def heights(self, r: int, c: int) -> tuple[float, float]:
        """The lowest and the highest ground of a cell. Between the middles of the cells
        the ground is a smooth surface, so the cells around count too."""
        if not (0 < r < self.rows - 1 and 0 < c < self.columns - 1):
            raise _NotKnown(ELEVATION_MISSING)
        rows = self._ground.heights
        around = [(row[c - 1], row[c], row[c + 1]) for row in (rows[r - 1], rows[r], rows[r + 1])]
        for row in around:
            for height in row:
                if not (_is_number(height) and LOWEST_M <= height <= HIGHEST_M):
                    raise _NotKnown(ELEVATION_MISSING)
        (a, b, d), (e, here, f), (g, h, i) = around
        all_ = (
            *(here, (here + b) / 2, (here + e) / 2, (here + f) / 2, (here + h) / 2),
            *((a + b + e + here) / 4, (b + d + here + f) / 4),
            *((e + here + g + h) / 4, (here + f + h + i) / 4),
        )
        return min(all_), max(all_)


def _grown(cells: Cells, reach: float) -> Cells:
    """These cells, and each cell with ground that is closer to one of them than the reach."""
    # How far the reach goes to each side, in the same row and in each row up and down.
    sides, side = [], math.ceil(reach)
    for down in range(side + 1):
        while side >= 0 and not math.hypot(max(down - 1, 0), max(side - 1, 0)) < reach:
            side -= 1
        if side < 0:
            break
        sides.append(side)
    spans: dict[int, list[tuple[int, int]]] = {}
    for r, row in cells.items():
        for low, high in _runs(row):
            for down, side in enumerate(sides):
                for at in {r - down, r + down}:
                    spans.setdefault(at, []).append((low - side, high + side))
    found = {r: set(row) for r, row in cells.items()}
    for r, listed in spans.items():
        row, at = found.setdefault(r, set()), None
        for low, high in sorted(listed):
            row.update(range(low if at is None else max(low, at), high + 1))
            at = high + 1 if at is None else max(at, high + 1)
    return found


def _runs(row: set[int]) -> Iterator[tuple[int, int]]:
    """The columns of a row as runs with no gap: the first and the last column of each."""
    first = last = None
    for c in sorted(row):
        if first is None:
            first = c
        elif c != last + 1:
            yield first, last
            first = c
        last = c
    if first is not None:
        yield first, last


def _box(points: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs, ys = zip(*points, strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def _meet(a: tuple, b: tuple) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _around(line: Line, reach: float) -> Iterator[tuple[int, int]]:
    """The cells in the box of the line. A line on the border of two cells is in both."""
    x0, y0, x1, y1 = line
    columns = range(math.ceil(min(x0, x1) - reach) - 1, math.floor(max(x0, x1) + reach) + 1)
    for r in range(math.ceil(min(y0, y1) - reach) - 1, math.floor(max(y0, y1) + reach) + 1):
        for c in columns:
            yield r, c


def _clip(line: Line, r: int, c: int) -> tuple[float, float] | None:
    """From where to where the line is in the cell with its border, as parts of its length."""
    x0, y0, x1, y1 = line
    low, high = 0.0, 1.0
    for start, way, least in ((x0, x1 - x0, c), (y0, y1 - y0, r)):
        if way == 0:
            if not least <= start <= least + 1:
                return None
            continue
        a, b = sorted(((least - start) / way, (least + 1 - start) / way))
        low, high = max(low, a), min(high, b)
        if low > high:
            return None
    return low, high


def _to_line(line: Line, x: float, y: float) -> float:
    x0, y0, x1, y1 = line
    wide, high = x1 - x0, y1 - y0
    length = wide * wide + high * high
    t = min(1.0, max(0.0, ((x - x0) * wide + (y - y0) * high) / length)) if length else 0.0
    return math.hypot(x0 + t * wide - x, y0 + t * high - y)


def _is_near(line: Line, r: int, c: int, reach: float) -> bool:
    """Is a point of the cell within the reach of the line?"""
    middle = _to_line(line, c + 0.5, r + 0.5)
    if middle <= reach:
        return True
    if middle > reach + 0.7072:
        return False
    if _clip(line, r, c):
        return True
    corners = ((c, r), (c + 1, r), (c, r + 1), (c + 1, r + 1))
    ends = (line[:2], line[2:])
    return any(_to_line(line, x, y) <= reach for x, y in corners) or any(
        math.hypot(max(c - x, 0, x - c - 1), max(r - y, 0, y - r - 1)) <= reach for x, y in ends
    )


def _touches(
    grid: _Grid, parts: list[_Part], cells: Cells, near_m: float
) -> Iterator[tuple[int, int, int]]:
    """Each zone with each cell of the area that it holds, touches or comes near to."""
    reach = grid.reach(near_m)
    # The cells that a zone does not have yet. One time is enough, and with a large near
    # most lines are close to the same cells.
    zone, left = None, {}
    for part in parts:
        if part.zone != zone:
            zone, left = part.zone, {r: set(row) for r, row in cells.items()}
        for r, row in left.items():
            for c in [c for c in row if part.has_middle(r, c)]:
                row.remove(c)
                yield zone, r, c
        for line in part.lines:
            for r, c in list(_around_in(line, reach, left)):
                if _is_near(line, r, c, reach):
                    left[r].remove(c)
                    yield zone, r, c


def _around_in(line: Line, reach: float, cells: Mapping[int, set[int]]):
    """As _around, and only the cells of the area. Most lines are far from it."""
    x0, y0, x1, y1 = line
    low, high = math.ceil(min(x0, x1) - reach) - 1, math.floor(max(x0, x1) + reach)
    top, bottom = math.ceil(min(y0, y1) - reach) - 1, math.floor(max(y0, y1) + reach)
    for r in cells.keys() & range(top, bottom + 1) if bottom - top < len(cells) else cells:
        if top <= r <= bottom:
            row = cells[r]
            for c in range(low, high + 1) if high - low < len(row) else row:
                if low <= c <= high and c in row:
                    yield r, c


def _is_all_covered(grid: _Grid, parts: list[_Part], cells: Cells) -> bool:
    """Is each piece of these cells in an outline?"""
    lines: dict[tuple[int, int], list[Line]] = {}
    for part in parts:
        for line in part.lines:
            for r, c in _around_in(line, 0, cells):
                at = _clip(line, r, c)
                if at:
                    lines.setdefault((r, c), []).append(_piece(line, *at))
    for r, row in cells.items():
        for c in row:
            inside = lines.get((r, c))
            if inside:
                is_covered = _is_covered(parts, r, c, inside, grid.precision)
            else:
                is_covered = any(part.has_middle(r, c) for part in parts)
            if not is_covered:
                return False
    return True


def _piece(line: Line, low: float, high: float) -> Line:
    x0, y0, x1, y1 = line
    wide, tall = x1 - x0, y1 - y0
    return x0 + low * wide, y0 + low * tall, x0 + high * wide, y0 + high * tall


def _is_covered(parts: list[_Part], r: int, c: int, lines: list[Line], step: float) -> bool:
    """A hole between the outlines in this cell has a border, and the border is a piece of
    these lines. So a look at both sides of each piece finds it, however small it is."""
    has_looked = False
    for i, line in enumerate(lines):
        x0, y0, x1, y1 = line
        length = math.hypot(x1 - x0, y1 - y0)
        if length == 0:
            continue
        cuts = {0.0, 1.0}
        for k, other in enumerate(lines):
            if k != i:
                cuts.update(_cuts(line, other, length, step))
        ordered = sorted(cuts)
        across = (-(y1 - y0) / length * step, (x1 - x0) / length * step)
        for a, b in pairwise(ordered):
            x, y = x0 + (a + b) / 2 * (x1 - x0), y0 + (a + b) / 2 * (y1 - y0)
            for way in (1, -1):
                px, py = x + way * across[0], y + way * across[1]
                if c <= px <= c + 1 and r <= py <= r + 1:
                    has_looked = True
                    if not any(part.has(px, py) for part in parts):
                        return False
    return has_looked or any(part.has_middle(r, c) for part in parts)


def _cuts(line: Line, other: Line, length: float, step: float) -> Iterator[float]:
    """Where the other line crosses this one, or ends on it, as parts of its length."""
    x0, y0, x1, y1 = line
    one, two = _side(*line, *other[:2]) / length, _side(*line, *other[2:]) / length
    for off, (x, y) in ((one, other[:2]), (two, other[2:])):
        if abs(off) <= 2 * step:
            t = ((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / length**2
            if 0 < t < 1:
                yield t
    if (one > 0) != (two > 0):
        part = one / (one - two)
        x, y = other[0] + part * (other[2] - other[0]), other[1] + part * (other[3] - other[1])
        t = ((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / length**2
        if 0 < t < 1:
            yield t
