"""One line for a place, and the rank (section 4.1.3, rules 1, 3 and 7)."""

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from ski_planner.backcountry import cautions, danger, slope_above, terrain, words
from ski_planner.backcountry.cautions import Caution, KnownSnow, Vote
from ski_planner.backcountry.danger import Level, MapZone, Published, Touch
from ski_planner.backcountry.shared import age, utc
from ski_planner.backcountry.terrain import Found, Terrain
from ski_planner.skiday import MOUNTAIN_TIME

TERRAIN_NO_DATA = "terrain_no_data"
SLOPE_NOT_KNOWN = "slope_above_not_known"
SLOPE_NOT_CHECKED = "slope_above_not_checked"
WEATHER_NOT_KNOWN = "weather_not_known"
DAY_IS_OVER = "day_is_over"
RANK_HELD_BACK = "rank_held_back"
CHECK_FAILED = "check_failed"
RANK_CHECK_FAILED = "rank_check_failed"  # the check of another place failed
PLACE_UNREADABLE = "place_unreadable"
PLACE_INCOMPLETE = "place_incomplete"

# Where a place stands on the page.
RANKED = "ranked"
AT_THE_END = "high_or_extreme"  # after the ranked places, with no rank number
NOT_RANKED = "not_ranked"  # a separate list with no order, and the reason


PUBLISHED, NONE, NOT_KNOWN = "published", "none", "not_known"
# Our own choice: the zones of a center can change from one season to the next, so
# a proof counts from 1 October on for one year.
SEASON_START = (10, 1)
# An https address with the full name of a host.
_ADDRESS = re.compile(
    r"https://(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?::[0-9]+)?(?:[/?#][!-~]*)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NoCenterProof:
    """The source and the date for "no center publishes a forecast here"."""

    source: str  # the published zones of the centers
    read_on: date
    outside_all_zones: bool = False  # all of the area, not only one point


@dataclass(frozen=True)
class Place:
    id: str
    touches: tuple[Touch, ...]
    link: str  # the official forecast, always on the page
    # True only when `touches` comes from the area of the place and the published
    # zone map, and covers all of the area. A list by hand is never proven.
    bands_proven: bool = False
    # Does a center publish a forecast here? Only NONE has a meaning for the
    # rules, and only with its proof. All else is "not known".
    forecast: str = NOT_KNOWN
    no_center_proof: NoCenterProof | None = None
    # How many of its listed sources nobody read in full. None: not known, and then the zones
    # and bands count as not proven (section 4.1.3).
    sources_not_read: int | None = None
    # Only an area that is not drawn in full is missing here. No other reason sets it.
    incomplete: bool = False


@dataclass(frozen=True)
class Ended:
    """A reading of this zone and band was here, and it ended. It has no rating, so
    no level can come from it. Only the reason of a missing level depends on it."""

    center: str
    zone: str
    band: str
    at: datetime


@dataclass(frozen=True)
class Inputs:
    """All that the rules read. A place with no entry has no data."""

    levels: Sequence[Level] = ()
    terrain: Mapping[str, Terrain] = field(default_factory=dict)
    votes: Mapping[str, Sequence[Vote]] = field(default_factory=dict)
    longest_drive_min: Mapping[str, float] = field(default_factory=dict, repr=False)
    # From the last answer of the map of a center, and empty when it failed.
    zones_on_map: Sequence[MapZone] = ()
    ended: Sequence[Ended] = ()  # readings that the storage has deleted at their end
    # The zones that our places touch, each with its center. view.py fills it in from the places.
    known_zones: frozenset[tuple[str, str]] = frozenset()
    # The snow of the known hours, for a vote with a gap. Never a vote.
    at_least: Mapping[str, Sequence[KnownSnow]] = field(default_factory=dict)


def levels_of(inputs: Inputs) -> tuple[Level, ...]:
    """No list of levels is a list with nothing in it, so it is "No data"."""
    try:
        return tuple(inputs.levels)
    except TypeError:
        return ()


def zones_of(places: Iterable[Place]) -> frozenset[tuple[str, str]]:
    """The center and the name of each zone that these places touch. Two centers can have a
    zone of the same name, and only one of them is known then."""
    found = set()
    for place in places:
        try:
            found |= {(center, t.zone) for t in place.touches for center in t.centers}
        except (TypeError, AttributeError):  # a list that nobody can read
            continue
    return frozenset(found)


@dataclass(frozen=True)
class Line:
    """Rule 1: the published danger with its valid time, and our class. The approved
    exception: with no class, the published danger stands alone, and the place has no
    rank. Our class never stands alone."""

    danger: int = field(repr=False)
    terrain_class: int | None = field(repr=False)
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
    # The same for an incomplete place. It stops no rank. With no rank at all it stops the call.
    high_may_apply: tuple[Level, ...] = field(default=(), repr=False)
    weather_until: datetime | None = None  # when the first vote is too old
    # Each High in high_not_placed is proven to end before the ski day starts, and the
    # forecast of the place for this day is not out. It changes no call: it only says why
    # the High is there. False when anything is in doubt.
    not_out: bool = False
    # One of slope_above.STATES. It says something only for a line with a class.
    slope_state: str = slope_above.STATE_NOT_CHECKED
    # In inches. None is "not known". It is on the line, and never part of the order.
    new_snow: Decimal | None = field(default=None, repr=False)
    # What makes it higher than each forecast: a key of words.NEW_SNOW_COUNTS, or None.
    new_snow_counts: str | None = field(default=None, repr=False)


def _is_of_this_season(read_on: object, now: datetime) -> bool:
    if type(read_on) is not date:
        return False
    today = utc(now).astimezone(MOUNTAIN_TIME).date()
    start = date(today.year, *SEASON_START)
    if today < start:
        start = date(today.year - 1, *SEASON_START)
    return start <= read_on <= today


def has_no_center(place: Place, now: datetime) -> bool:
    """It is written out, it is proven, and no zone is listed. Then a High of a
    center is not about this place. In doubt it is, and it stops the call."""
    proof = place.no_center_proof
    return (
        place.forecast == NONE
        and place.touches == ()
        and isinstance(proof, NoCenterProof)
        and proof.outside_all_zones is True
        and isinstance(proof.source, str)
        and _ADDRESS.fullmatch(proof.source) is not None
        and _is_of_this_season(proof.read_on, now)
    )


def is_proven(place: Place) -> bool:
    """The zones and bands cover all of the area, and the page can say how many sources nobody
    read. With no number the data of the place is incomplete (section 4.1.3)."""
    number = place.sources_not_read
    return place.bands_proven is True and type(number) is int and number >= 0


def is_incomplete(place: Place) -> bool:
    """Only for a place with a center and with no zone at all. In doubt it is not, and then a
    High stops the call for all places."""
    return (
        place.incomplete is True
        and place.bands_proven is False
        and place.touches == ()
        and place.forecast == PUBLISHED
    )


def line_of(published: Published, found: Found) -> Line | None:
    """The one function that joins the two parts. With no published danger there is no
    line, so our class never shows alone. With no class the line has the published danger
    only, and nothing that the terrain model says of the place."""
    if published.danger is None:
        return None
    if found.value is None:
        return Line(published.danger, None, published, terrain.NOTHING)
    return Line(published.danger, found.value, published, found)


def _reasons(place: Place, published: Published, inputs: Inputs, now: datetime) -> list[str]:
    """The rules have said already that there is no level. When each reading that
    is not here has ended, "past its end time" is the better reason than "no data".
    The two mean the same for the line, the rank and a High."""
    faults = list(published.faults)
    if danger.NOT_READ not in faults:
        return faults
    try:
        here = {(x.center, x.zone, x.band) for x in levels_of(inputs)}
        wanted = {(center, t.zone, t.band) for t in place.touches for center in t.centers}
        ended = {
            (x.center, x.zone, x.band)
            for x in inputs.ended
            if timedelta(0) <= age(x.at, now) <= danger.ISSUE_MAX_AGE
        }
        gone = wanted - here
        is_ended = bool(gone) and gone <= ended and all(t.centers for t in place.touches)
    except Exception:  # noqa: BLE001  a mark that nobody can read changes nothing
        return faults
    if not is_ended:
        return faults
    return list(dict.fromkeys(danger.EXPIRED if x == danger.NOT_READ else x for x in faults))


def look_at(place: Place, inputs: Inputs, ski_day: date, now: datetime) -> Row:
    """A place without its rank number."""
    published = danger.published(
        place.touches, levels_of(inputs), ski_day, now, proven=is_proven(place)
    )
    if has_no_center(place, now):
        published = Published(None, (danger.NO_CENTER,))
    incomplete = is_incomplete(place)
    if incomplete:
        published = Published(None, (PLACE_INCOMPLETE,))
    ground = inputs.terrain.get(place.id)
    found = terrain.place_class(ground)
    above = terrain.slope_above(ground) if ground else slope_above.NOT_KNOWN
    steepest = terrain.steepest(ground) if ground else None
    if not ground or not cautions.terrain_fits(found.model, steepest, above):
        found = terrain.NOTHING
    votes = tuple(inputs.votes.get(place.id, ()))
    at_least = tuple(inputs.at_least.get(place.id, ()))
    listed = cautions.of_weather(votes, ski_day, now, at_least)
    line = line_of(published, found)
    has_class = line is not None and line.terrain_class is not None
    # Each High that has no place in the order, as if the place had no line.
    high, not_out = ((), False) if has_class else _highs(place, inputs, ski_day, now)
    if line and any(x not in published.used for x in high):
        line = None  # the published danger alone could be less than this High
    elif line:
        high = ()  # the line shows it, and only this place goes behind the others
    may_apply: tuple[Level, ...] = ()
    if incomplete:
        may_apply, high, not_out = high, (), False
    # Without a class, nothing of ours on the terrain shows.
    if has_class:
        listed += cautions.of_terrain(steepest, above == slope_above.YES, found.harder_near)
    reasons = _reasons(place, published, inputs, now)
    if found.value is None and not incomplete:
        reasons.append(TERRAIN_NO_DATA)
    # The class shows with it, and the place has no rank.
    state = slope_above.state_of(above)
    if has_class and state != slope_above.STATE_KNOWN:
        is_checked = state == slope_above.STATE_NOT_KNOWN
        reasons.append(SLOPE_NOT_KNOWN if is_checked else SLOPE_NOT_CHECKED)
    known = cautions.weather_known(votes, ski_day, now)
    new_snow, new_snow_counts = cautions.new_snow(votes, ski_day, now, at_least)
    if not known:
        reasons.append(WEATHER_NOT_KNOWN)
    if now >= danger.ski_hours(ski_day)[1]:
        reasons.append(DAY_IS_OVER)
    # A High needs no class for its list: it has no rank there.
    ends_high = line is not None and line.danger >= danger.HIGH
    missing = set(reasons) - ({TERRAIN_NO_DATA} if ends_high else set())
    if missing or not (has_class or ends_high):
        where = NOT_RANKED
    else:
        where = AT_THE_END if ends_high else RANKED
    # Also each band and center of the place has a reading, and all of them are over. One
    # with no reading, or with another fault, can have a High for this day.
    not_out = not_out and set(published.faults) == {danger.NOT_OUT}
    return Row(
        place=place,
        line=line,
        cautions=tuple(listed),
        reasons=tuple(reasons),
        where=where,
        rank=None,
        high_not_placed=high,
        high_may_apply=may_apply,
        weather_until=cautions.known_until(votes) if known else None,
        new_snow=new_snow,
        new_snow_counts=new_snow_counts,
        not_out=not_out,
        slope_state=state,
    )


def highs(place: Place, inputs: Inputs, ski_day: date, now: datetime) -> tuple[Level, ...]:
    """Each High or Extreme that can be about the place. One reading that cannot
    be read does not hide the others. An incomplete place has them here too: this is for a
    place that failed in an other way, and such a place stops the call.

    A touched zone with no reading can have a new name, so then each High of the
    centers counts. When the map still has the zone, with a level below High, only
    a High in a zone that no place of ours knows can be this new name.
    """
    return _highs(place, inputs, ski_day, now)[0]


def ends_before_day(level: Level, ski_day: date, now: datetime) -> bool:
    """It is proven that this reading is over before the ski day starts at 07:00. fault()
    says so only for the newest forecast, read in time, with its credit and its times."""
    return (
        level.is_guess is False
        and danger.fault(level, ski_day, now) == danger.NOT_OUT
        and utc(level.valid_to) < utc(danger.ski_hours(ski_day)[0])
    )


def _highs(
    place: Place, inputs: Inputs, ski_day: date, now: datetime
) -> tuple[tuple[Level, ...], bool]:
    """The Highs, and if each of them ends before the ski day. So does each other reading
    for the place: one that counts for the day is the forecast that is out."""
    if has_no_center(place, now):
        return (), False
    found = []
    not_out = True
    levels = levels_of(inputs)
    try:
        sure = is_proven(place) and danger.zones_are_read(place.touches, levels, ski_day, now)
    except Exception:  # noqa: BLE001  a list that nobody can read is not proven
        sure = False
    try:
        on_map = is_proven(place) and danger.zones_are_on_map(
            place.touches, inputs.zones_on_map, now
        )
    except Exception:  # noqa: BLE001  a map that nobody can read proves nothing
        on_map = False
    for level in levels:
        try:
            # A name that is no text is not known, and its High must not get lost here.
            is_text = isinstance(level.center, str) and isinstance(level.zone, str)
            known = is_text and (level.center, level.zone) in inputs.known_zones
            proven = sure or (on_map and known)
            if not danger.concerns(place.touches, level, proven=proven):
                continue
            if danger.may_be_high(level, ski_day, now):
                found.append(level)
                not_out = not_out and ends_before_day(level, ski_day, now)
            elif not danger.is_apart(level, ski_day, now):
                not_out = not_out and danger.fault(level, ski_day, now) == danger.NOT_OUT
        except Exception:  # noqa: BLE001  the text of the error can hold a value
            not_out = False
    return tuple(found), bool(found) and not_out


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
        rows = [_without_rank(row, RANK_HELD_BACK) for row in rows]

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
    return [*numbered, *_no_number(rows)]


def _without_rank(row: Row, reason: str) -> Row:
    if row.where != RANKED:
        return row
    return replace(row, where=NOT_RANKED, rank=None, reasons=(*row.reasons, reason))


def _no_number(rows: Iterable[Row]) -> list[Row]:
    by_id = sorted(rows, key=lambda row: row.place.id)
    return [row for where in (AT_THE_END, NOT_RANKED) for row in by_id if row.where == where]


def hold_back(
    rows: Iterable[Row],
    failed: Collection[str],
    inputs: Inputs,
    ski_day: date,
    now: datetime,
    unseen: Mapping[str, tuple[Level, ...]] | None = None,
) -> list[Row]:
    """After a failed check: no line for these places, and no rank for any. A
    High of a failed place still stops the call, also one that only its row showed, and one
    that only the check saw: "unseen" has those by the ID of the place."""

    def each_high(row: Row) -> tuple[Level, ...]:
        found = list(highs(row.place, inputs, ski_day, now))
        in_line = row.line.published.used if row.line else ()
        shown = [*row.high_not_placed, *row.high_may_apply]
        shown += [x for x in in_line if x.danger >= danger.HIGH]
        for x in (*shown, *(unseen or {}).get(row.place.id, ())):
            if x not in found:  # no set here: a name that nobody can read may be a list
                found.append(x)
        return tuple(found)

    return _no_number(
        unreadable(row.place, CHECK_FAILED, each_high(row))
        if row.place.id in failed
        else _without_rank(row, RANK_CHECK_FAILED)
        for row in rows
    )


def is_high(row: Row) -> bool:
    return row.line is not None and row.line.danger >= danger.HIGH


def call(rows: Sequence[Row]) -> str:
    """The sentence above the list."""
    if any(row.where == RANKED for row in rows):
        return words.RANKED
    if any(row.high_not_placed or row.high_may_apply or is_high(row) for row in rows):
        return words.NO_CALL_TODAY
    if rows and all(DAY_IS_OVER in row.reasons for row in rows):
        return words.DAY_IS_OVER
    if rows and all(danger.NOT_OUT in row.reasons for row in rows):
        return words.NOT_OUT
    return words.NO_RANK
