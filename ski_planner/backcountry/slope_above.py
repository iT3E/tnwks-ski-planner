"""Is there a slope above a place that an avalanche can come down from? (Design Doc 0024,
version 1.6, section 4.1.3, "The slope above a place".)

slope_above() is the whole rule: an elevation grid and the cells of a place in, and "yes",
"no" or "not known" out. It has no state, reads no file, and needs the standard library only,
so the app and tools/terrain_model use the same code.

**The rule.** Ground of 16 degrees or steeper stands above a cell of the place, and the
straight line from there down to the cell is 16 degrees or steeper. It looks at no ridge
between them, and at no forest: it still warns. An avalanche that runs out flatter than 16
degrees is not seen.

**Why 16.** Until version 1.5 it was 18. Our elevation smooths away short steep parts, so ground of
18 degrees can read as 16. The 16 was measured on cells of 10 m, and larger cells smooth more. Some
steep parts are still not seen, and the page says so.

**How far up it looks.** A line of 16 degrees from a cell at height z meets no ground farther
away than (HIGHEST_M - z) / tan(16 degrees), because no ground is higher than HIGHEST_M. That
is 15.4 km for a cell at sea level, 11.9 km at 1,000 m and 8.4 km at 2,000 m. The rule has no
other limit, so it cuts off nothing. A grid that ends before that gives "not known", and not
"no".
"""

import math
from array import array
from collections.abc import Sequence
from heapq import heappop, heappush

YES, NO, NOT_KNOWN = "yes", "no", "not known"

# The rule is used only after a check against our own run of the terrain model: each cell in
# a runout of that run must get "yes". With one missed cell it stays off. Nothing has made
# this check yet. Only a change of this line, with the result of the check, turns the rule on.
NOT_CHECKED, PASSED = "not checked yet", "passed"
CHECK = NOT_CHECKED
# What an answer says about a place with a class. The first one also counts for each value of
# CHECK that is not PASSED, and for an answer with no state or with an unknown one.
STATES = STATE_NOT_CHECKED, STATE_NOT_KNOWN, STATE_KNOWN = "not_checked", "not_known", "known"

# For the ground and for the line. A stored answer says which limit it was made with, and one with
# an other limit is old (terrain.slope_above).
LIMIT_DEG = 16.0
# A slope is rounded to one decimal before the code compares it (shared.steepness), so 15.95
# counts as 16. The last factor is for the rounding of the computer, to the careful side.
_RISE = math.tan(math.radians(LIMIT_DEG - 0.05)) * (1 - 1e-12)
# The steepest slope of a place comes from cells of this size only: the 25 degrees of "Steep
# ground" were measured on them, and larger cells hide more.
STEEPEST_CELL_M = 10.0
# A stored slope says how it was read. With another way, or with none, it is not known.
CAREFUL = "plane or steepest line, cells of 10 m"
# No ground of Washington and Oregon is higher: Mount Rainier has 4,392 m.
HIGHEST_M = 4400.0
# Below this, a number is a mark for "no data", such as -9999 or -32768.
LOWEST_M = -100.0
_STEP = 4  # a block of the pyramid has 4 x 4 blocks of the level below
_NONE = -math.inf

Rows = Sequence[Sequence[float | None]]


def reach_m(elevation_m: float) -> float:
    """How far from a cell at this height the rule has to look."""
    return max(0.0, HIGHEST_M - elevation_m) / _RISE


def slope_above(elevation: Rows, inside: Sequence[Sequence[bool]], cell_m: float) -> str:
    """ "yes" when one cell of the place has such a slope above it. Else "not known" when one
    cell can have it, because an elevation is missing or the grid ends. Else "no". The cells are
    square, and cell_m is their size in metres on the ground, never in a web map projection."""
    if not _is_one_grid(elevation, inside) or not _is_number(cell_m) or cell_m <= 0:
        return NOT_KNOWN
    cells = [(r, c) for r, row in enumerate(inside) for c, is_in in enumerate(row) if is_in]
    ground = Ground(elevation, cell_m)
    found = NO if cells else NOT_KNOWN
    for r, c in cells:
        answer = ground.above(r, c)
        if answer == YES:
            return YES
        if answer == NOT_KNOWN:
            found = NOT_KNOWN
    return found


def steepest(elevation: Rows, inside: Sequence[Sequence[bool]], cell_m: float) -> float | None:
    """The steepest slope of the cells of a place, in degrees, for the caution "Steep ground". It
    is read as in Ground._is_steep: the larger of the plane through the 8 cells around (Horn) and
    the steepest line to one of them. None when a height is missing in the place or beside it, or
    with cells of another size: then nobody knows the steepest one."""
    if not _is_one_grid(elevation, inside) or not _is_number(cell_m) or cell_m != STEEPEST_CELL_M:
        return None
    heights = [[_height(x) for x in row] for row in elevation]
    found = None
    for r, row in enumerate(inside):
        for c, is_in in enumerate(row):
            if not is_in:
                continue
            if not (0 < r < len(heights) - 1 and 0 < c < len(row) - 1):
                return None
            (a, b, d), (e, z, f), (g, h, i) = (heights[y][c - 1 : c + 2] for y in (r - 1, r, r + 1))
            if any(map(math.isnan, (a, b, d, e, z, f, g, h, i))):
                return None
            line = max(abs(z - x) for x in (b, e, f, h))
            diagonal = max(abs(z - x) for x in (a, d, g, i)) / math.sqrt(2)
            east = (d + 2 * f + i) - (a + 2 * e + g)
            south = (g + 2 * h + i) - (a + 2 * b + d)
            found = max(found or 0.0, line, diagonal, math.hypot(east, south) / 8)
    return None if found is None else math.degrees(math.atan(found / cell_m))


def _is_one_grid(elevation: Rows, inside: Sequence[Sequence[bool]]) -> bool:
    shapes = [[len(row) for row in rows] for rows in (elevation, inside)]
    return shapes[0] == shapes[1] and len(set(shapes[0])) == 1


def state_of(answer: str) -> str:
    """One of STATES, for this answer of the rule."""
    if CHECK != PASSED:
        return STATE_NOT_CHECKED
    return STATE_KNOWN if answer in (YES, NO) else STATE_NOT_KNOWN


class Ground:
    """One grid that is asked for many cells, one by one: the check against our own run needs
    the answer of each cell. slope_above() asks the same object."""

    def __init__(self, elevation: Rows, cell_m: float):
        self.rows, self.columns = len(elevation), len(elevation[0])
        self.cell_m = cell_m
        self._heights = [array("d", (_height(x) for x in row)) for row in elevation]
        steep, unclear = self._ground()
        # Steep ground, and ground that can be steep: its height or its slope is not known.
        self._steep, self._unclear = _pyramid(steep), _pyramid(unclear)

    def above(self, r: int, c: int) -> str:
        height = self._heights[r][c]
        if math.isnan(height):
            return NOT_KNOWN
        if self._meets(self._steep, r, c, height):
            return YES
        edge = min(r + 1, self.rows - r, c + 1, self.columns - c) * self.cell_m
        if edge <= reach_m(height) or self._meets(self._unclear, r, c, height):
            return NOT_KNOWN
        return NO

    def _ground(self) -> tuple[list[array], list[array]]:
        """The height of each cell that is steep, and of each one that can be. A cell with no
        height can be as high as the highest ground."""
        steep = [array("d", [_NONE]) * self.columns for _ in range(self.rows)]
        unclear = [array("d", [_NONE]) * self.columns for _ in range(self.rows)]
        for r, row in enumerate(self._heights):
            for c, height in enumerate(row):
                if math.isnan(height):
                    unclear[r][c] = HIGHEST_M
                    continue
                is_steep = self._is_steep(r, c, height)
                if is_steep is None:
                    unclear[r][c] = height
                elif is_steep:
                    steep[r][c] = height
        return steep, unclear

    def _is_steep(self, r: int, c: int, z: float) -> bool | None:
        """16 degrees or more, by the larger of two ways. The slope of the plane through the 8
        cells around (Horn) makes a short step flat. The steepest line to one of them makes a
        slope flat that falls between two of them. None when a cell around has no height, and
        the others do not show that it is steep."""
        rise, diagonal = _RISE * self.cell_m, _RISE * self.cell_m * math.sqrt(2)
        if 0 < r < self.rows - 1 and 0 < c < self.columns - 1:
            above, here, below = self._heights[r - 1], self._heights[r], self._heights[r + 1]
            a, b, d = above[c - 1 : c + 2]
            e, f = here[c - 1], here[c + 1]
            g, h, i = below[c - 1 : c + 2]
        else:
            a, b, d, e, f, g, h, i = (self._at(r + y, c + x) for y, x in _AROUND)
        # A comparison with a height that is not a number is false.
        if abs(z - b) >= rise or abs(z - e) >= rise or abs(z - f) >= rise or abs(z - h) >= rise:
            return True
        if any(abs(z - x) >= diagonal for x in (a, d, g, i)):
            return True
        east = (d + 2 * f + i) - (a + 2 * e + g)
        south = (g + 2 * h + i) - (a + 2 * b + d)
        plane = east * east + south * south
        if math.isnan(plane):
            return None
        return plane >= (8 * rise) ** 2

    def _at(self, r: int, c: int) -> float:
        is_here = 0 <= r < self.rows and 0 <= c < self.columns
        return self._heights[r][c] if is_here else math.nan

    def _meets(self, pyramid: list[list[array]], r: int, c: int, height: float) -> bool:
        """Does a line of 16 degrees up from this cell meet one of the heights? It looks at
        the block first that reaches highest over the line, and leaves out only a block whose
        highest ground is under the line at its nearest cell."""
        top = len(pyramid) - 1
        rise = _RISE * self.cell_m
        heap: list[tuple[float, int, int, int]] = []

        def add(level: int, y: int, x: int) -> None:
            highest = pyramid[level][y][x]
            if highest <= height:
                return
            size = _STEP**level
            down = max(y * size - r, r - (y + 1) * size + 1, 0)
            right = max(x * size - c, c - (x + 1) * size + 1, 0)
            over = highest - height - rise * math.sqrt(down * down + right * right)
            if over >= 0:
                heappush(heap, (-over, level, y, x))

        for y, row in enumerate(pyramid[top]):
            for x in range(len(row)):
                add(top, y, x)
        while heap:
            _, level, y, x = heappop(heap)
            if level == 0:
                return True
            rows = pyramid[level - 1]
            for y2 in range(y * _STEP, min((y + 1) * _STEP, len(rows))):
                for x2 in range(x * _STEP, min((x + 1) * _STEP, len(rows[y2]))):
                    add(level - 1, y2, x2)
        return False


_AROUND = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and type(value) is not bool and math.isfinite(value)


def _height(value: object) -> float:
    """The height in metres, or "not a number" for each value that can not be one."""
    try:
        height = float(value) if type(value) is not bool else math.nan  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return math.nan
    return height if LOWEST_M <= height <= HIGHEST_M else math.nan


def _pyramid(rows: list[array]) -> list[list[array]]:
    """The highest value of each block, and of the blocks of these blocks."""
    levels = [rows]
    while len(levels[-1]) > _STEP or len(levels[-1][0]) > _STEP:
        below = levels[-1]
        columns = range(0, len(below[0]), _STEP)
        found = []
        for y in range(0, len(below), _STEP):
            some = below[y : y + _STEP]
            found.append(
                array("d", (max(max(row[x : x + _STEP]) for row in some) for x in columns))
            )
        levels.append(found)
    return levels
