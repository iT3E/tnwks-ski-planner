"""Does a published level count? (section 4.1.3, rules 2, 5 and 7)

A level is what an avalanche center published. Nothing here makes a level: the
result is one of the inputs, or nothing.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from ski_planner.backcountry.shared import BANDS, age, utc
from ski_planner.skiday import MOUNTAIN_TIME

# Rule 7: the valid time covers all of the ski day.
DAY_START = time(7, 0)
DAY_END = time(17, 0)
# Rule 7: a good read in the last 6 hours.
LEVEL_MAX_AGE = timedelta(hours=6)
# Our own number, not from the design. To check against real forecasts: a level
# for a day or two is normal, and a level for a season is not a level of a day.
MAX_VALID = timedelta(hours=72)
# Also our own number, to check in the same way: how old the issue time can be.
ISSUE_MAX_AGE = timedelta(hours=72)

NO_RATING = 0  # the center published "No rating"
WORDS = {1: "Low", 2: "Moderate", 3: "Considerable", 4: "High", 5: "Extreme"}
HIGH = 4

# Why a level does not count.
NO_BAND = "no_band"  # the place names no zone and band
NO_CENTER = "no_center"  # it is proven that no center publishes a forecast there
NOT_READ = "level_not_read"  # no reading at all
UNREADABLE = "level_unreadable"
NOT_RATED = "level_no_rating"
OLD_READ = "level_read_too_old"
NOT_PROVEN = "zones_not_proven"  # the list of zones and bands may miss one
NOT_OUT = "forecast_not_out"  # it ends before the ski day starts
ENDS_EARLY = "level_ends_too_early"  # it ends during the ski day
TOO_LONG = "level_valid_too_long"
NOT_ALL_DAY = "level_starts_too_late"
NO_CREDIT = "level_without_credit"
NEWEST_NOT_READ = "newest_forecast_not_read"  # an old level, and no readable new one
OLD_ISSUE = "level_issued_too_long_ago"
NAME_NOT_KNOWN = "level_name_not_known"  # the name of its zone or band
EXPIRED = "level_expired"


@dataclass(frozen=True)
class Level:
    """One reading: the level of one center for one zone and elevation band.

    `danger` is 1 to 5, NO_RATING, or None when the reader could not read it.
    The level is not in the text of the object, so that a log cannot show it.

    The credit is required: the name of the center, its rating as published,
    the issue time, the valid time and the link. A level without all of them
    does not count, so it is never shown and nothing of ours is built on it.
    """

    center: str
    zone: str
    band: str
    danger: int | None = field(repr=False)
    issued: datetime | None
    valid_from: datetime | None
    valid_to: datetime | None
    read_at: datetime | None  # the last good read
    center_name: str
    rating: str = field(repr=False)  # as published, for example "Moderate"
    link: str
    # True for an old level when the newest forecast could not be read. It never
    # counts for a line, and a High still stops the call.
    newest_not_read: bool = False
    # True when nobody could read a High, and an unreadable answer may hold one.
    # Only the text on the page depends on it.
    is_guess: bool = False
    # The latest time that it can be now, when the clock of the page is late. The age of the
    # read counts up to it, so that a level never counts more than 6 hours after its read.
    # Without it nobody can tell how old the read is, and the level does not count.
    latest_now: datetime | None = None


@dataclass(frozen=True)
class Touch:
    """A zone and elevation band that the area of the place touches, with the
    centers that must have a reading for it."""

    zone: str
    band: str
    centers: tuple[str, ...]


@dataclass(frozen=True)
class MapZone:
    """A zone on the map of its center, with the one level that the map has for
    it. It is never a level of a place: it only shows that the zone still has
    this name, and that the map does not have it as High."""

    center: str
    zone: str
    danger: int = field(repr=False)
    read_at: datetime
    latest_now: datetime | None = None  # as in Level


@dataclass(frozen=True)
class Published:
    """The published danger of a place. `danger` is None when one touched band
    has no level that counts, and `faults` says why."""

    danger: int | None = field(repr=False)
    faults: tuple[str, ...]
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    read_at: datetime | None = None
    sources: tuple[str, ...] = ()
    # The readings behind the result. Each one is a credit line of the page.
    used: tuple[Level, ...] = field(default=(), repr=False)
    # Different levels for one band (rule 5). The highest one counts.
    conflicts: tuple[tuple[str, str, tuple[int, ...]], ...] = field(default=(), repr=False)


def ski_hours(ski_day: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(ski_day, DAY_START, MOUNTAIN_TIME),
        datetime.combine(ski_day, DAY_END, MOUNTAIN_TIME),
    )


def _is_time(value: object) -> bool:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        return False
    try:
        utc(value)
    except OverflowError:  # a year that UTC cannot hold
        return False
    return True


def credit_is_complete(level: Level) -> bool:
    texts = (level.center_name, level.rating, level.link)
    if not all(isinstance(text, str) and text.strip() for text in texts):
        return False
    if not level.link.startswith("https://"):
        return False
    # Exactly the word of the published scale for this number. Any other word is
    # not known, and a word that is not known never counts as a level.
    return level.rating.strip().lower() == WORDS.get(level.danger, "").lower()


def _broken(level: Level, now: datetime) -> str | None:
    """Why nobody can read this level, or None."""
    times = (level.issued, level.valid_from, level.valid_to, level.read_at)
    if not all(_is_time(at) for at in times):
        return UNREADABLE
    # `type`, because True is an int and would read as 1, the lowest level.
    if type(level.danger) is not int:
        return UNREADABLE
    if level.danger == NO_RATING:
        return NOT_RATED
    if level.danger not in WORDS:
        return UNREADABLE
    if not credit_is_complete(level):
        return NO_CREDIT
    # A time that is not here yet, or an end before the start, is a bad read.
    issued, start, end, read_at = (utc(at) for at in times)
    if read_at > utc(now) or issued > utc(now) or end <= start:
        return UNREADABLE
    return None


def may_be_shown(level: Level, now: datetime) -> bool:
    """A rating that a reader can see as it is: readable, with its credit, and
    not past its end. It says nothing about the rank, which needs fault()."""
    return _broken(level, now) is None and utc(level.valid_to) > utc(now)


def is_apart(level: Level, ski_day: date, now: datetime) -> bool:
    """This reading says nothing about the ski day: it is past its end, or it
    starts when the ski day is over. A reading with times that nobody can read
    is never apart."""
    if not _is_time(level.valid_to):
        return False
    end = utc(level.valid_to)
    if not _is_time(level.valid_from):
        return end <= utc(now)
    start = utc(level.valid_from)
    return start < end and (end <= utc(now) or start >= utc(ski_hours(ski_day)[1]))


def _is_4_or_5(value: object) -> bool:
    """Also as text or with a decimal point. Only for "it may be High": a level
    that counts must be a whole number."""
    if isinstance(value, str):
        return re.search(r"(?<![\d.])[45](?:\.\d+)?(?!\d)", value) is not None
    try:
        return type(value) is not bool and HIGH <= value <= max(WORDS)
    except TypeError:
        return False


def sounds_high(value: object) -> bool:
    """High or Extreme as a number, as text or as a word."""
    words = re.findall("[a-z]+", value.lower()) if isinstance(value, str) else ()
    return _is_4_or_5(value) or bool({"high", "extreme"} & set(words))


def may_be_high(level: Level, ski_day: date, now: datetime) -> bool:
    """High or Extreme, by its number or by its words, and not proven to be
    apart from the ski day. It counts for "No call today" also when the level
    itself does not count: a rating from noon on, an old read, or a part that is
    missing. An old level that only stays because the newest forecast could not
    be read counts for 72 hours after its issue time, also when its end time is
    later: that time can be wrong."""
    if level.newest_not_read is True:
        # A High that only the map showed has no issue time, only a read time.
        since = level.issued if _is_time(level.issued) else level.read_at
        if _is_time(since) and age(since, now) > ISSUE_MAX_AGE:
            return False
    text = " ".join(x for x in (level.rating, level.danger) if isinstance(x, str))
    by_word = bool({"high", "extreme"} & set(re.findall("[a-z]+", text.lower())))
    by_number = _is_4_or_5(level.danger) or _is_4_or_5(text)
    return (by_number or by_word) and not is_apart(level, ski_day, now)


def read_age(item: Level | MapZone, now: datetime) -> timedelta | None:
    """How old the read can be: to the time of now, or to the latest time that it can be.
    None when that one is missing. The clock of the page never stands in for it."""
    if not _is_time(item.latest_now):
        return None
    return max(age(item.read_at, now), age(item.read_at, item.latest_now))


def fault(level: Level, ski_day: date, now: datetime) -> str | None:
    """Why this level does not count for a line and a rank, or None."""
    if level.newest_not_read is not False:
        return NEWEST_NOT_READ
    if code := _broken(level, now):
        return code
    # A touch with an empty name needs a reading with that name, so it gives no line either.
    if not (_name(level.center) and _name(level.zone)):
        return UNREADABLE
    how_old = read_age(level, now)
    if how_old is None:
        return UNREADABLE
    if how_old > LEVEL_MAX_AGE:
        return OLD_READ
    valid_from, valid_to = utc(level.valid_from), utc(level.valid_to)
    if valid_to <= utc(now):
        return EXPIRED
    if age(level.issued, now) > ISSUE_MAX_AGE:
        return OLD_ISSUE
    if valid_to - valid_from > MAX_VALID:
        return TOO_LONG
    start, end = (utc(at) for at in ski_hours(ski_day))
    if valid_to <= start:
        return NOT_OUT
    if valid_to < end:
        return ENDS_EARLY
    if valid_from > start:
        return NOT_ALL_DAY
    return None


def _name(value: object) -> str:
    """To see that two names differ only in spaces and capitals. Empty when
    nobody can read it."""
    return " ".join(value.split()).casefold() if isinstance(value, str) else ""


def _is_unclear(level: Level, zones: Sequence[str]) -> bool:
    """In one of these zones, or in a zone that nobody can read, and its zone or
    band has a name that is not known. So nobody can say where it belongs."""
    if _name(level.zone) not in {"", *map(_name, zones)}:
        return False
    return level.zone not in zones or level.band not in BANDS


def _centers(touches: Sequence[Touch]) -> set[str]:
    """The centers of the place. Empty when the list, or a part of it, has no
    center that can be read."""
    try:
        lists = [touch.centers for touch in touches]
    except (TypeError, AttributeError):
        return set()
    if not all(isinstance(centers, tuple) and centers for centers in lists):
        return set()
    names = {_name(center) for centers in lists for center in centers}
    return set() if "" in names else names


def zones_are_read(
    touches: Sequence[Touch], levels: Iterable[Level], ski_day: date, now: datetime
) -> bool:
    """Each touched zone has a reading of each of its centers that is not apart from the ski
    day. If not, the zone can have a new name, and its High stands under that name. Two centers
    can have a zone of the same name, so the reading of one says nothing about the other."""
    live = set()
    for level in levels:
        try:
            # An old one that stayed does not show that the zone was read.
            if level.newest_not_read is False and not is_apart(level, ski_day, now):
                live.add((level.center, level.zone))
        except Exception:  # noqa: BLE001, S112  the text of the error can hold a value
            continue
    return all(
        bool(touch.centers) and all((center, touch.zone) in live for center in touch.centers)
        for touch in touches
    )


def zones_are_on_map(touches: Sequence[Touch], on_map: Iterable[MapZone], now: datetime) -> bool:
    """Each touched zone is on a map of each of its centers that was read in the
    last 6 hours, with a level from Low to Considerable."""
    found = {
        (x.center, x.zone)
        for x in on_map
        if type(x.danger) is int
        and NO_RATING < x.danger < HIGH
        and _is_time(x.read_at)
        and age(x.read_at, now) >= timedelta(0)
        and (how_old := read_age(x, now)) is not None
        and how_old <= LEVEL_MAX_AGE
    }
    return all((center, touch.zone) in found for touch in touches for center in touch.centers)


def concerns(touches: Sequence[Touch], level: Level, *, proven: bool) -> bool:
    """Can this reading be about the place?

    No center is known: each reading. A list that is not proven: each reading of
    the centers of the place. Each list, also a proven one: its zones and bands, and the
    readings of its zones that nobody can say where they belong. Here the name of a zone
    counts at each center, so that less proof never leaves out a reading.
    """
    centers = _centers(touches)
    if not centers:
        return True
    is_proven = proven is True and all(_name(t.zone) and t.band in BANDS for t in touches)
    if not is_proven and _name(level.center) in {"", *centers}:
        return True
    if _is_unclear(level, [touch.zone for touch in touches]):
        return True
    return any((level.zone, level.band) == (t.zone, t.band) for t in touches)


def published(
    touches: Sequence[Touch],
    levels: Iterable[Level],
    ski_day: date,
    now: datetime,
    *,
    proven: bool,
) -> Published:
    """The highest published level of all touched bands.

    Each touched band needs a level that counts from each of its centers. A
    second reading that does not count makes the band missing too: an old "High"
    beside a new "Low" must not turn into "Low". A reading that is apart from the
    ski day says nothing, so it is left out: tomorrow's, or yesterday's. The list
    of touched bands must be proven: a list by hand can miss the zone or the band
    that is higher.
    """
    levels = tuple(levels)
    if not touches:
        return Published(None, (NO_BAND,))
    proven = proven is True and all(touch.band in BANDS for touch in touches)
    faults: list[str] = [] if proven else [NOT_PROVEN]
    live = [x for x in levels if not is_apart(x, ski_day, now)]
    for level in live:
        if _is_unclear(level, [touch.zone for touch in touches]):
            faults.append(NEWEST_NOT_READ if level.newest_not_read else NAME_NOT_KNOWN)
    used: list[Level] = []
    conflicts = []
    for touch in touches:
        read = [x for x in levels if (x.zone, x.band) == (touch.zone, touch.band)]
        here = [x for x in live if x in read]
        missing = set(touch.centers) - {x.center for x in here}
        if missing or not touch.centers:
            # What is wrong with a reading that was left out, or no reading at all.
            left_out = [fault(x, ski_day, now) for x in read if x.center in missing]
            faults += [code for code in left_out if code] or [NOT_READ]
        bad = [fault(x, ski_day, now) for x in here]
        faults += [code for code in bad if code]
        good = [x for x, code in zip(here, bad, strict=True) if not code]
        used += good
        values = tuple(sorted({x.danger for x in good}))
        if len(values) > 1:
            conflicts.append((touch.zone, touch.band, values))
    if faults:
        return Published(None, tuple(dict.fromkeys(faults)))
    return Published(
        danger=max(x.danger for x in used),
        faults=(),
        valid_from=max((x.valid_from for x in used), key=utc),
        valid_to=min((x.valid_to for x in used), key=utc),
        read_at=min((x.read_at for x in used), key=utc),
        sources=tuple(sorted({x.center for x in used})),
        used=tuple(used),
        conflicts=tuple(conflicts),
    )
