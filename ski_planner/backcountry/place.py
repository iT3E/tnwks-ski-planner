"""One line for a place, and the rank (section 4.1.3, rules 1, 3 and 7)."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime

from ski_planner.backcountry import cautions, danger, terrain, words
from ski_planner.backcountry.cautions import Caution, Vote
from ski_planner.backcountry.danger import Level, Published, Touch
from ski_planner.backcountry.terrain import Found, Terrain

TERRAIN_NO_DATA = "terrain_no_data"
WEATHER_NOT_KNOWN = "weather_not_known"
DAY_IS_OVER = "day_is_over"
RANK_HELD_BACK = "rank_held_back"
PLACE_UNREADABLE = "place_unreadable"

# Where a place stands on the page.
RANKED = "ranked"
AT_THE_END = "high_or_extreme"  # after the ranked places, with no rank number
NOT_RANKED = "not_ranked"  # a separate list with no order, and the reason


@dataclass(frozen=True)
class Place:
    id: str
    touches: tuple[Touch, ...]
    link: str  # the official forecast, always on the page
    # True only when `touches` comes from the area of the place and the published
    # zone map, and covers all of the area. A list by hand is never proven.
    bands_proven: bool = False


@dataclass(frozen=True)
class Inputs:
    """All that the rules read. A place with no entry has no data."""

    levels: Sequence[Level] = ()
    terrain: Mapping[str, Terrain] = field(default_factory=dict)
    votes: Mapping[str, Sequence[Vote]] = field(default_factory=dict)
    longest_drive_min: Mapping[str, float] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class Line:
    """Rule 1: the published danger with its valid time, and our class."""

    danger: int = field(repr=False)
    terrain_class: int = field(repr=False)
    published: Published = field(repr=False)
    found: Found = field(repr=False)


@dataclass(frozen=True)
class Row:
    place: Place
    line: Line | None = field(repr=False)
    cautions: tuple[Caution, ...] = field(repr=False)
    reasons: tuple[str, ...]
    where: str = field(repr=False)
    rank: int | None = field(repr=False)
    # High or Extreme for a place without a line. It stops the call and each rank.
    high_not_placed: tuple[Level, ...] = field(default=(), repr=False)
    weather_until: datetime | None = None  # when the first vote is too old


def line_of(published: Published, found: Found) -> Line | None:
    """The one function that joins the two parts: both of them, or neither."""
    if published.danger is None or found.value is None:
        return None
    return Line(published.danger, found.value, published, found)


def look_at(place: Place, inputs: Inputs, ski_day: date, now: datetime) -> Row:
    """A place without its rank number."""
    published = danger.published(
        place.touches, inputs.levels, ski_day, now, proven=place.bands_proven
    )
    ground = inputs.terrain.get(place.id)
    found = terrain.place_class(ground)
    if (
        ground is None
        or not cautions.slope_is_known(ground.max_slope_deg)
        or type(ground.long_runout) is not bool
        or cautions.contradicts(found.model, ground.max_slope_deg)
    ):
        found = terrain.NOTHING
    votes = tuple(inputs.votes.get(place.id, ()))
    listed = cautions.of_weather(votes, ski_day, now)
    # Without a published danger, nothing of ours on the terrain shows.
    if ground is not None and published.danger is not None:
        listed += cautions.of_terrain(ground.max_slope_deg, ground.long_runout)

    line = line_of(published, found)
    reasons = list(published.faults)
    if found.value is None:
        reasons.append(TERRAIN_NO_DATA)
    known = cautions.weather_known(votes, ski_day, now)
    if not known:
        reasons.append(WEATHER_NOT_KNOWN)
    if now >= danger.ski_hours(ski_day)[1]:
        reasons.append(DAY_IS_OVER)
    if reasons or line is None:
        where = NOT_RANKED
    else:
        where = AT_THE_END if line.danger >= danger.HIGH else RANKED
    return Row(
        place=place,
        line=line,
        cautions=tuple(listed),
        reasons=tuple(reasons),
        where=where,
        rank=None,
        high_not_placed=() if line else highs(place, inputs, now),
        weather_until=cautions.known_until(votes) if known else None,
    )


def highs(place: Place, inputs: Inputs, now: datetime) -> tuple[Level, ...]:
    """Each High or Extreme for the zones of the place. One reading that cannot
    be read does not hide the others."""
    found = []
    for level in inputs.levels:
        try:
            if danger.of_touches(
                place.touches, [level], place.bands_proven is True
            ) and danger.may_be_high(level, now):
                found.append(level)
        except Exception:  # noqa: BLE001, S112  the text of the error can hold a value
            continue
    return tuple(found)


def unreadable(place: Place, reason: str = PLACE_UNREADABLE, high: tuple[Level, ...] = ()) -> Row:
    return Row(place, None, (), (reason,), NOT_RANKED, None, high)


def order(row: Row) -> tuple[int, int]:
    """The two values of the order, and no third one. The terrain class and the
    new snow are never part of it."""
    return row.line.danger, len(row.cautions)


def rank(rows: Iterable[Row], longest_drive_min: Mapping[str, float]) -> list[Row]:
    """Ranked places, then High and Extreme, then the list with no order.

    Places with the same order share one number. The next number counts them:
    1, 1, 3. The drive only sorts places that share a number.
    """
    rows = list(rows)
    if any(row.high_not_placed for row in rows):
        rows = [
            replace(row, where=NOT_RANKED, reasons=(*row.reasons, RANK_HELD_BACK))
            if row.where == RANKED
            else row
            for row in rows
        ]

    def drive(row: Row) -> float:
        minutes = longest_drive_min.get(row.place.id)
        known = terrain.is_number(minutes) and minutes >= 0
        return minutes if known else float("inf")

    ranked = [row for row in rows if row.where == RANKED]
    ranked.sort(key=lambda row: (*order(row), drive(row), row.place.id))
    numbered = [
        replace(row, rank=1 + sum(1 for other in ranked if order(other) < order(row)))
        for row in ranked
    ]
    by_id = sorted(rows, key=lambda row: row.place.id)
    return [
        *numbered,
        *(row for row in by_id if row.where == AT_THE_END),
        *(row for row in by_id if row.where == NOT_RANKED),
    ]


def call(rows: Sequence[Row]) -> str:
    """The sentence above the list."""
    if any(row.where == RANKED for row in rows):
        return words.RANKED
    if any(row.high_not_placed or (row.line and row.line.danger >= danger.HIGH) for row in rows):
        return words.NO_CALL_TODAY
    if rows and all(DAY_IS_OVER in row.reasons for row in rows):
        return words.DAY_IS_OVER
    if rows and all(danger.NOT_OUT in row.reasons for row in rows):
        return words.NOT_OUT
    return words.NO_RANK
