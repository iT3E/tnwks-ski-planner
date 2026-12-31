"""The published forecast of a center, from the answers of its feed (rules 2,
5 and 7). Pure functions: center_feed.py makes the requests.

Only what a level needs is copied: the ratings, the times, the zone, the name of
the center and the link. The name of the forecaster, the texts and the travel
advice are never copied.

A rating has no date in the feed, only "current" or "tomorrow". Only "current"
is read, and it counts for one ski day: the first one that starts after the issue
time. A forecast with a late end time says nothing on a second day.

An answer that nobody can read gives no level. When it may hold a High, that
High is kept: see possible_high in center_feed.py.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from ski_planner.backcountry import shared
from ski_planner.backcountry.danger import (
    DAY_END,
    HIGH,
    ISSUE_MAX_AGE,
    NO_RATING,
    WORDS,
    Level,
    sounds_high,
)
from ski_planner.skiday import MOUNTAIN_TIME


class FeedError(Exception):
    """An answer that gives no level. The text is a short code, and never text
    or a level of the center: it can go to a log."""


BANDS = ("lower", "middle", "upper")
# The names of the rules for them, in the same order.
BAND_NAMES = dict(zip(BANDS, shared.BANDS, strict=True))
NO_RATING_WORD = "No rating"
NO_RATING_CODES = (-1, 0)
# What a value of a stored copy can raise. One bad reading never hides another.
BAD_ITEM = (FeedError, KeyError, TypeError, AttributeError, ValueError, OverflowError)
# Longer texts are prose, and "high" in prose is no rating.
LONGEST_RATING = 40
NO_RATING_KEYS = ("id", "name", "url", "link", "author")


@dataclass(frozen=True)
class Center:
    id: str  # in our data
    feed_id: str  # in the feed
    name: str


NWAC = Center(shared.NWAC, "NWAC", "Northwest Avalanche Center")


@dataclass(frozen=True)
class Zone:
    id: int
    name: str
    highest: object = field(repr=False)  # the level on the map, as it came

    @property
    def has_level(self) -> bool:
        """A whole number of the scale, or a number for "No rating"."""
        return type(self.highest) is int and self.highest in (*NO_RATING_CODES, *WORDS)


def _map(value: object) -> Mapping:
    if not isinstance(value, Mapping):
        raise FeedError("other_shape")
    return value


def _list(value: object) -> list:
    if not isinstance(value, list):
        raise FeedError("other_shape")
    return value


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FeedError("credit_missing")
    return value.strip()


def time_of(value: object) -> datetime:
    """A time with its offset. A time without one is not guessed."""
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise FeedError("time_unreadable") from None
    if at.utcoffset() is None:
        raise FeedError("time_unreadable")
    try:
        shared.utc(at)
    except OverflowError:  # a year that UTC cannot hold
        raise FeedError("time_unreadable") from None
    return at


def zones(layer: object, center: Center) -> dict[str, Zone]:
    """The zones of the center by name, from its map layer."""
    found: dict[str, Zone] = {}
    for item in _list(_map(layer).get("features")):
        item = _map(item)
        about = _map(item.get("properties"))
        if about.get("center_id") != center.feed_id:
            continue
        number, name, level = item.get("id"), about.get("name"), about.get("danger_level")
        if type(number) is not int or not isinstance(name, str):
            raise FeedError("other_shape")
        if name in found:
            raise FeedError("zone_twice")
        found[name] = Zone(number, name, level)
    return found


def _rating(value: object) -> dict:
    if type(value) is int and value in WORDS:
        return {"danger": value, "rating": WORDS[value]}
    if type(value) is int and value in NO_RATING_CODES:
        return {"danger": NO_RATING, "rating": NO_RATING_WORD}
    # Not a level. Its word stays when it may be High, and then it stops the call.
    return {"danger": None, "rating": WORDS[HIGH] if sounds_high(value) else None}


def _dicts(answer: object) -> Iterator[Mapping]:
    if isinstance(answer, Mapping):
        yield answer
    parts = answer.values() if isinstance(answer, Mapping) else answer
    if isinstance(answer, Mapping | list):
        for part in parts:
            yield from _dicts(part)


def _is_on_danger(key: object) -> bool:
    return "danger" in str(key).lower()


def _holds_high(value: object) -> bool:
    if isinstance(value, Mapping):
        # A rating for the day after is not read, also not here.
        return value.get("valid_day") != "tomorrow" and any(
            _holds_high(part)
            for key, part in value.items()
            if key not in NO_RATING_KEYS and not str(key).endswith("_id")
        )
    if isinstance(value, list):
        return any(_holds_high(part) for part in value)
    if isinstance(value, str) and len(value) > LONGEST_RATING:
        return False
    return sounds_high(value)


def may_hold_high(answer: object) -> bool:
    """For an answer that nobody can read: is there a High or an Extreme in it?
    All that stands under a name with "danger" counts. When no name has that
    word, the danger has a new name, and then all values count."""
    under = [v for d in _dicts(answer) for key, v in d.items() if _is_on_danger(key)]
    return any(_holds_high(v) for v in under) if under else _holds_high(answer)


def highs_on_map(layer: object, center: Center) -> set[str]:
    """The names of the zones of the center that may be High on its map, also
    when the rest of the map cannot be read. "" is a zone with no name."""
    found = set()
    for about in _dicts(layer):
        whose = about.get("center_id")
        if isinstance(whose, str) and whose.strip() and whose != center.feed_id:
            continue
        if any(_is_on_danger(key) and _holds_high(value) for key, value in about.items()):
            name = about.get("name")
            found.add(name if isinstance(name, str) else "")
    return found


def reading(product: object, zone: Zone, center: Center, read_at: datetime) -> dict:
    """One forecast as plain JSON (docs/backcountry-feed.md), or a FeedError."""
    product = _map(product)
    if not zone.has_level:
        raise FeedError("map_level_unreadable")
    if product.get("product_type") != "forecast":
        raise FeedError("not_a_forecast")
    if product.get("status") != "published":
        raise FeedError("not_published")
    if _map(product.get("avalanche_center")).get("id") != center.feed_id:
        raise FeedError("other_center")
    mine = [z for z in _list(product.get("forecast_zone")) if _map(z).get("id") == zone.id]
    if len(mine) != 1:
        raise FeedError("other_zone")
    current = [d for d in _list(product.get("danger")) if _map(d).get("valid_day") == "current"]
    if len(current) != 1:
        raise FeedError("no_single_current_rating")
    issued, expires = time_of(product.get("published_time")), time_of(product.get("expires_time"))
    if expires <= issued:
        raise FeedError("time_unreadable")
    link = _text(mine[0].get("url"))
    if not link.startswith("https://"):
        raise FeedError("credit_missing")
    ratings = {band: _rating(current[0].get(band)) for band in BANDS}
    # The map of the center shows one level for each zone. If it is higher than
    # each band here, one of the two is not up to date, and we do not choose: no
    # band has a level then. The level of the map stays, so a High stops the call.
    highest = max((r["danger"] or 0 for r in ratings.values()), default=0)
    map_danger = None
    if zone.highest > highest:
        map_danger = zone.highest
    return {
        "center": center.id,
        "center_name": center.name,
        "zone": zone.name,
        "link": link,
        "issued": issued.isoformat(),
        "expires": expires.isoformat(),
        "read_at": read_at.isoformat(),
        "ratings": ratings,
        "map_danger": map_danger,  # only when it is higher than each band
    }


def last_ski_day(issued: datetime) -> date:
    """The last ski day that a "current" rating can speak for. From 17:00 on it
    is the next day. Before that it is the day itself, and a rating that comes
    out after 07:00 does not cover all of it, so it gives no level at all."""
    local = issued.astimezone(MOUNTAIN_TIME)
    is_evening = local.time() >= DAY_END
    return local.date() + timedelta(days=1) if is_evening else local.date()


def has_high(item: Mapping, now: datetime) -> bool:
    """A reading that may hold a High or Extreme that is not over, and that is
    not older than the rules let it count."""
    try:
        ratings = [item["ratings"][band] for band in BANDS]
        values = [item["map_danger"], *(r[key] for r in ratings for key in ("danger", "rating"))]
        if age_of(item["issued"], now) > ISSUE_MAX_AGE:
            return False
        return time_of(item["expires"]) > now and any(map(sounds_high, values))
    except BAD_ITEM:
        return False


def highest(item: Mapping) -> int:
    return max(item["ratings"][band]["danger"] or 0 for band in BANDS)


def is_answer(item: Mapping, now: datetime) -> bool:
    """A forecast that says what the danger is now: each band can be read, the
    map agrees, and it is out and not over."""
    return (
        is_complete(item)
        and item["map_danger"] is None
        and time_of(item["issued"]) <= now < time_of(item["expires"])
    )


def is_newer(item: Mapping, old: Mapping) -> bool:
    """Issued at the same time as the old one, or later."""
    return time_of(item["issued"]) >= time_of(old["issued"])


def age_of(at: object, now: datetime) -> timedelta:
    """The age of a time of the copy, which is a text there."""
    return shared.age(time_of(at), now)


def is_complete(item: Mapping) -> bool:
    """Each band could be read. "No rating" is an answer too."""
    return all(item["ratings"][band]["danger"] is not None for band in BANDS)


def _of_item(item: Mapping, ski_day: date) -> list[Level]:
    issued = time_of(item["issued"])
    other_day = ski_day > last_ski_day(issued)
    on_map = item["map_danger"]
    found = []
    for band in BANDS:
        rating = item["ratings"][band]
        level = Level(
            center=item["center"],
            zone=item["zone"],
            band=BAND_NAMES[band],
            danger=rating["danger"],
            issued=issued,
            valid_from=issued,
            valid_to=time_of(item["expires"]),
            read_at=time_of(item["read_at"]),
            center_name=item["center_name"],
            rating=rating["rating"],
            link=item["link"],
        )
        # With no number, a level gives no line and no rank, and does not show.
        # Its word still stops the call when it is High or Extreme.
        if on_map is not None:
            level = replace(level, danger=None, rating=WORDS[on_map])
        if other_day:
            number = rating["danger"] if on_map is None else on_map
            if number is None or number < HIGH:
                continue
            level = replace(level, danger=None)
        found.append(level)
    return found


def _of_possible(item: Mapping) -> Level:
    """No number, no times and no band: it gives no line, and its place has no
    level. The word stops the call when it is High."""
    return Level(
        center=item["center"],
        zone=item["zone"],
        band="",
        danger=None,
        issued=None,
        valid_from=None,
        valid_to=None,
        read_at=time_of(item["read_at"]),
        center_name=item["center_name"],
        rating=item["word"],
        link="",
        newest_not_read=True,
    )


def levels(copy: Mapping | None, ski_day: date) -> list[Level]:
    """The levels of the copy for the rules. A reading that cannot be read gives
    none, so its place has no level."""
    found: list[Level] = []
    copy = copy or {}
    for item in copy.get("possible_high") or ():
        try:
            found.append(_of_possible(item))
        except BAD_ITEM:
            continue
    # A held reading is old: the newest forecast could not be read.
    items = [(item, False) for item in copy.get("readings") or ()]
    items += [(item, True) for item in copy.get("held") or ()]
    for item, is_held in items:
        try:
            of_item = _of_item(item, ski_day)
            found += [replace(x, newest_not_read=True) for x in of_item] if is_held else of_item
        except BAD_ITEM:
            continue
    return found
