"""Does a published level count? (section 4.1.3, rules 2, 5 and 7)

A level is what an avalanche center published. Nothing here makes a level: the
result is one of the inputs, or nothing.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from ski_planner.skiday import MOUNTAIN_TIME

# Rule 7: the valid time covers all of the ski day.
DAY_START = time(7, 0)
DAY_END = time(17, 0)
# Rule 7: a good read in the last 6 hours.
LEVEL_MAX_AGE = timedelta(hours=6)
# Our own number, not from the design. To check against real forecasts: a level
# for a day or two is normal, and a level for a season is not a level of a day.
MAX_VALID = timedelta(hours=72)

NO_RATING = 0  # the center published "No rating"
WORDS = {1: "Low", 2: "Moderate", 3: "Considerable", 4: "High", 5: "Extreme"}
HIGH = 4

# Why a level does not count.
NO_BAND = "no_band"  # the place names no zone and band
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


@dataclass(frozen=True)
class Touch:
    """A zone and elevation band that the area of the place touches, with the
    centers that must have a reading for it."""

    zone: str
    band: str
    centers: tuple[str, ...]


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
    return isinstance(value, datetime) and value.utcoffset() is not None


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
    if level.read_at > now or level.issued > now or level.valid_to <= level.valid_from:
        return UNREADABLE
    return None


def may_be_shown(level: Level, now: datetime) -> bool:
    """A rating that a reader can see as it is: readable, with its credit, and
    not past its end. It says nothing about the rank, which needs fault()."""
    return _broken(level, now) is None and level.valid_to > now


def may_be_high(level: Level, now: datetime) -> bool:
    """High or Extreme, by its number or by its words, and not proven to be
    over. It counts for "No call today" also when the level itself does not
    count: a rating from noon on, an old read, or a part that is missing."""
    by_number = type(level.danger) is int and level.danger in (HIGH, 5)
    rating = level.rating if isinstance(level.rating, str) else ""
    by_word = bool({"high", "extreme"} & set(re.findall("[a-z]+", rating.lower())))
    is_over = _is_time(level.valid_to) and level.valid_to <= now
    return (by_number or by_word) and not is_over


def fault(level: Level, ski_day: date, now: datetime) -> str | None:
    """Why this level does not count for a line and a rank, or None."""
    if level.newest_not_read is not False:
        return NEWEST_NOT_READ
    if code := _broken(level, now):
        return code
    if now - level.read_at > LEVEL_MAX_AGE:
        return OLD_READ
    if level.valid_to <= now:
        return EXPIRED
    if level.valid_to - level.valid_from > MAX_VALID:
        return TOO_LONG
    start, end = ski_hours(ski_day)
    if level.valid_to <= start:
        return NOT_OUT
    if level.valid_to < end:
        return ENDS_EARLY
    if level.valid_from > start:
        return NOT_ALL_DAY
    return None


def of_touches(touches: Sequence[Touch], levels: Iterable[Level], proven: bool) -> list[Level]:
    """The readings of these zones and bands. When the list is not proven, a
    band of the zone can be missing in it, so all bands of the zone count."""
    if proven:
        named = {(touch.zone, touch.band) for touch in touches}
        return [x for x in levels if (x.zone, x.band) in named]
    zones = {touch.zone for touch in touches}
    return [x for x in levels if x.zone in zones]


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
    beside a new "Low" must not turn into "Low". The list of touched bands must
    be proven: a list by hand can miss the zone or the band that is higher.
    """
    levels = tuple(levels)
    if not touches:
        return Published(None, (NO_BAND,))
    faults: list[str] = [] if proven is True else [NOT_PROVEN]
    used: list[Level] = []
    conflicts = []
    for touch in touches:
        here = [x for x in levels if (x.zone, x.band) == (touch.zone, touch.band)]
        if not touch.centers or set(touch.centers) - {x.center for x in here}:
            faults.append(NOT_READ)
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
        valid_from=max(x.valid_from for x in used),
        valid_to=min(x.valid_to for x in used),
        read_at=min(x.read_at for x in used),
        sources=tuple(sorted({x.center for x in used})),
        used=tuple(used),
        conflicts=tuple(conflicts),
    )
