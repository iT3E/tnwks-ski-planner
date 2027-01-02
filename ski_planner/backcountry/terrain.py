"""The terrain class of a place (sections 4.1.3 and 5.3, ADR-106).

The class of a cell is the harder one of the two versions of the terrain model.
Simple terrain close to harder terrain counts as challenging. The class of a
place is its hardest cell. Each step can only make a class harder, and a cell
with no value gives the place no class.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from ski_planner.backcountry import slope_above as slope

SIMPLE, CHALLENGING, COMPLEX = 1, 2, 3
NAMES = {SIMPLE: "simple", CHALLENGING: "challenging", COMPLEX: "complex"}

# The codes of the source. Its fourth and hardest class has a name that is also
# a word of the danger scale, so here it is only a number, and it shows as
# complex. Version 2.0 has no code for "no avalanche terrain": a cell with no
# value is outside its zones.
V2_CODES = (1, 2, 3, 4)
V3_NO_AVALANCHE_TERRAIN = 0
V3_CODES = (V3_NO_AVALANCHE_TERRAIN, 1, 2, 3, 4)

MARGIN_M = 120.0  # section 4.1.3: less than 120 m from harder terrain
# The cells of the coarser map. With another size the margin would be wrong, so
# a grid of another size gives no class.
CELL_M = 30.0

Rows = Sequence[Sequence[int | None]]


@dataclass(frozen=True)
class Terrain:
    """The cells of both versions on one grid, and which cells are the place.

    The grid reaches past the place by the margin or more. The slope and the
    runout are over the cells of the place: the steepest cell, and if any cell is
    in the runout of that version of the model. None: we do not have that runout.
    """

    cell_m: float
    v2: Rows = field(repr=False)
    v3: Rows = field(repr=False)
    inside: Sequence[Sequence[bool]] = field(repr=False)
    max_slope_deg: float | None = field(repr=False)  # slope_above.steepest gives it
    runout_v2: bool | None = field(repr=False)
    runout_v3: bool | None = field(repr=False)
    # The answer of slope_above.slope_above for the cells of the place.
    slope_above: str = field(default=slope.NOT_KNOWN, repr=False)
    # The limit that this answer was made with. With an other one, or with none, it is old.
    slope_above_from_deg: float | None = field(default=None, repr=False)
    # How the steepest slope was read: slope_above.CAREFUL. With another way it is not known.
    max_slope_way: str | None = field(default=None, repr=False)
    # If that rule has passed its check is not in here: slope_above.CHECK alone says it. So a
    # stored record can not turn the rule on, and one that brings such a field is refused.


@dataclass(frozen=True)
class Found:
    """`value` is None when the place has no class."""

    value: int | None = field(repr=False)
    cells: int
    cells_no_data: int
    cells_differ: int  # the two versions do not agree (rule 5)
    # The hardest class before the margin: what the model says of the place.
    model: int | None = field(default=None, repr=False)
    # Terrain that is not simple, or a cell with no value, is less than the margin
    # away. From the distance: it is 0 when that terrain is in the place.
    harder_near: bool | None = field(default=None, repr=False)


NOTHING = Found(None, 0, 0, 0)


def cell_class(v2: int | None, v3: int | None) -> int | None:
    """The harder one of the two versions, or None when one has no value."""
    if type(v2) is not int or v2 not in V2_CODES:
        return None
    if type(v3) is not int or v3 not in V3_CODES:
        return None
    return min(max(v2, v3), COMPLEX)


def _near() -> tuple[tuple[int, int], ...]:
    """The cells whose nearest edge is less than the margin away. That is four
    cells to each side, as the design says."""
    reach = math.ceil(MARGIN_M / CELL_M) + 1
    steps = range(-reach, reach + 1)

    def gap(step: int) -> float:
        return max(abs(step) - 1, 0) * CELL_M

    return tuple(
        (row, col)
        for row in steps
        for col in steps
        if (row, col) != (0, 0) and math.hypot(gap(row), gap(col)) < MARGIN_M
    )


NEAR = _near()


def with_margin(classes: Rows, cells: Iterable[tuple[int, int]]) -> list[int | None]:
    """The classes of these cells. Simple terrain near harder terrain becomes
    challenging. A near cell with no value, or past the edge of the grid, could
    be harder, so it counts too."""
    return [
        CHALLENGING if classes[r][c] == SIMPLE and _harder_near(classes, r, c) else classes[r][c]
        for r, c in cells
    ]


def _harder_near(classes: Rows, r: int, c: int) -> bool:
    return any(_is_harder(classes, r + dr, c + dc) for dr, dc in NEAR)


def _is_harder(classes: Rows, r: int, c: int) -> bool:
    if not (0 <= r < len(classes) and 0 <= c < len(classes[r])):
        return True
    value = classes[r][c]
    return value is None or value > SIMPLE


def steepest(terrain: Terrain) -> float | None:
    """The steepest slope of the place, when it was read the careful way."""
    return terrain.max_slope_deg if terrain.max_slope_way == slope.CAREFUL else None


def slope_above(terrain: Terrain) -> str:
    """ "yes", "no" or "not known" (section 4.1.3, "The slope above a place"). The first line
    of its table that applies counts. A runout that we do not have says nothing. One that
    nobody can read can be a yes."""
    runouts = (terrain.runout_v2, terrain.runout_v3)
    if any(x is True for x in runouts):
        return slope.YES
    if slope.CHECK != slope.PASSED:
        return slope.NOT_KNOWN
    if any(x is not None and x is not False for x in runouts):
        return slope.NOT_KNOWN
    # An answer with an other limit is old: the ground between the two limits is not in it.
    is_of_now = terrain.slope_above_from_deg == slope.LIMIT_DEG
    is_clear = is_of_now and terrain.slope_above in (slope.YES, slope.NO)
    return terrain.slope_above if is_clear else slope.NOT_KNOWN


def _shapes_match(terrain: Terrain) -> bool:
    shapes = {
        tuple(len(line) for line in rows) for rows in (terrain.v2, terrain.v3, terrain.inside)
    }
    return len(shapes) == 1 and len(set(next(iter(shapes)))) == 1


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and type(value) is not bool and math.isfinite(value)


def place_class(terrain: Terrain | None) -> Found:
    """The hardest class of any cell inside the area of the place."""
    if terrain is None or not is_number(terrain.cell_m) or terrain.cell_m != CELL_M:
        return NOTHING
    if not _shapes_match(terrain):
        return NOTHING
    merged = [
        [cell_class(a, b) for a, b in zip(row2, row3, strict=True)]
        for row2, row3 in zip(terrain.v2, terrain.v3, strict=True)
    ]
    inside = [
        (r, c) for r, line in enumerate(terrain.inside) for c, is_in in enumerate(line) if is_in
    ]
    values = with_margin(merged, inside)
    no_data = values.count(None)
    differ = sum(
        1
        for r, c in inside
        if merged[r][c] is not None
        and min(terrain.v2[r][c], COMPLEX) != min(terrain.v3[r][c], COMPLEX)
    )
    value = None if no_data or not values else max(values)
    model = None if value is None else max(merged[r][c] for r, c in inside)
    near = any(_is_harder(merged, r, c) or _harder_near(merged, r, c) for r, c in inside)
    return Found(value, len(values), no_data, differ, model, near)
