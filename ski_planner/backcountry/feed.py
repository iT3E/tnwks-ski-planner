"""The published forecast of a center, from the answers of its feed (rules 2,
5 and 7). Pure functions: center_feed.py makes the requests.

Only what a level needs is copied: the ratings, the times, the zone, the name of
the center and the link. The name of the forecaster, the texts and the travel
advice are never copied.

A rating has no date in the feed, only "current" or "tomorrow". Only "current"
is read, and it counts for one ski day: the first one that starts after the issue
time. A forecast with a late end time says nothing on a second day.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from ski_planner.backcountry import shared
from ski_planner.backcountry.danger import (
    DAY_START,
    HIGH,
    ISSUE_MAX_AGE,
    NO_RATING,
    WORDS,
    Level,
)
from ski_planner.skiday import MOUNTAIN_TIME

BANDS = ("lower", "middle", "upper")
# The names of the rules for them, in the same order.
BAND_NAMES = dict(zip(BANDS, shared.BANDS, strict=True))
NO_RATING_WORD = "No rating"
NO_RATING_CODES = (-1, 0)


class FeedError(Exception):
    """An answer that gives no level. The text is a short code, and never text
    or a level of the center: it can go to a log."""


@dataclass(frozen=True)
class Center:
    id: str
    name: str


@dataclass(frozen=True)
class Zone:
    id: int
    name: str
    highest: int | None = field(repr=False)  # the level on the map of the center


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
    return at


def zones(layer: object, center: Center) -> dict[str, Zone]:
    """The zones of the center by name, from its map layer."""
    found: dict[str, Zone] = {}
    for item in _list(_map(layer).get("features")):
        item = _map(item)
        about = _map(item.get("properties"))
        if about.get("center_id") != center.id:
            continue
        number, name, level = item.get("id"), about.get("name"), about.get("danger_level")
        if type(number) is not int or not isinstance(name, str):
            raise FeedError("other_shape")
        if name in found:
            raise FeedError("zone_twice")
        found[name] = Zone(number, name, level if type(level) is int else None)
    return found


def _rating(value: object) -> dict:
    if type(value) is int and value in WORDS:
        return {"danger": value, "rating": WORDS[value]}
    if type(value) is int and value in NO_RATING_CODES:
        return {"danger": NO_RATING, "rating": NO_RATING_WORD}
    return {"danger": None, "rating": None}


def reading(product: object, zone: Zone, center: Center, read_at: datetime) -> dict:
    """One forecast as plain JSON (docs/backcountry-feed.md), or a FeedError."""
    product = _map(product)
    if product.get("product_type") != "forecast":
        raise FeedError("not_a_forecast")
    if product.get("status") != "published":
        raise FeedError("not_published")
    if _map(product.get("avalanche_center")).get("id") != center.id:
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
    if zone.highest is not None and zone.highest > highest:
        if zone.highest not in WORDS:
            raise FeedError("other_shape")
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
    """The one ski day of a "current" rating: the first that starts at or after
    the issue time."""
    local = issued.astimezone(MOUNTAIN_TIME)
    start = datetime.combine(local.date(), DAY_START, MOUNTAIN_TIME)
    return local.date() if local <= start else local.date() + timedelta(days=1)


def has_high(item: Mapping, now: datetime) -> bool:
    """A reading with a High or Extreme that is not over, and that is not older
    than the rules let it count."""
    try:
        numbers = [item["map_danger"], *(item["ratings"][band]["danger"] for band in BANDS)]
        if shared.age(time_of(item["issued"]), now) > ISSUE_MAX_AGE:
            return False
        return time_of(item["expires"]) > now and max(n or 0 for n in numbers) >= HIGH
    except (FeedError, KeyError, TypeError, AttributeError):
        return False


def read_age(item: Mapping, now: datetime) -> timedelta:
    return shared.age(time_of(item["read_at"]), now)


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


def levels(copy: Mapping | None, ski_day: date) -> list[Level]:
    """The levels of the copy for the rules. A reading that cannot be read gives
    none, so its place has no level."""
    found: list[Level] = []
    copy = copy or {}
    # A held reading is old: the newest forecast could not be read.
    items = [(item, False) for item in copy.get("readings", ())]
    items += [(item, True) for item in copy.get("held", ())]
    for item, is_held in items:
        try:
            of_item = _of_item(item, ski_day)
            found += [replace(x, newest_not_read=True) for x in of_item] if is_held else of_item
        except (FeedError, KeyError, TypeError):
            continue
    return found
