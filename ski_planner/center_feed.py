"""The reader of the published avalanche forecast (docs/backcountry-feed.md).

Off by default: with the setting off it makes no request, and it gives back no
copy, so the caller deletes the old one. The page and its visitors never cause a
request. The collector calls `update`, and all others read the copy.
"""

import logging
import os
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

from ski_planner.backcountry.feed import (
    BAD_ITEM,
    HIGH,
    NO_RATING,
    NWAC,
    WORDS,
    Center,
    FeedError,
    Zone,
    age_of,
    has_all_bands,
    has_high,
    has_unknown_level,
    has_warning,
    high_ends,
    highest,
    highs_on_map,
    is_answer,
    is_calm,
    is_complete,
    is_newer,
    may_hold_high,
    possible_ends,
    reading,
    sounds_high,
    time_of,
    zones,
)
from ski_planner.backcountry.view import Settings
from ski_planner.fetch import SourceError

log = logging.getLogger(__name__)

HOST = "api.avalanche.org"
BASE = f"https://{HOST}/v2/public"

EVERY = timedelta(hours=3)  # section 4.1.3, "The age of a level"
# A loop of 3 hours starts a little early or late. Without this, one early start
# would skip a read, and the level would be 6 hours old before the next one.
EARLY = timedelta(minutes=10)
KEEP_HOURS = 48
SCHEMA = 1
CUT = "not_json"  # fetch.py: an answer that is no JSON, so nobody can read it


def keep_time(env: Mapping[str, str] = os.environ) -> timedelta:
    """How long a reading stays in the copy: 6 to 168 hours."""
    text = env.get("AVALANCHE_KEEP_HOURS") or str(KEEP_HOURS)
    if not text.isdecimal() or not 6 <= int(text) <= 168:
        raise ValueError("AVALANCHE_KEEP_HOURS is not a whole number from 6 to 168")
    return timedelta(hours=int(text))


def _fresh(copy: Mapping | None, now: datetime, keep: timedelta) -> list[dict]:
    """The readings of the old copy that may stay."""
    found = []
    for item in (copy or {}).get("readings", ()):
        try:
            if timedelta(0) <= age_of(item["read_at"], now) <= keep:
                found.append(item)
        except BAD_ITEM:
            continue
    return found


def _held(
    copy: Mapping | None,
    answers: Mapping[str, dict],
    newest: Mapping[str, dict],
    readings: list[dict],
    now: datetime,
) -> list[dict]:
    """The old readings with a High that is not over. A High does not go away
    because nobody can read the newest forecast, or because no place needs its
    zone just now. Only its own end time removes it, or an answer for its zone
    that is not older than it, or a forecast with no High that came out after we
    last saw it (is_calm), and not the keep time."""
    found: list[dict] = []
    for part in ("readings", "held"):
        for item in (copy or {}).get(part) or ():
            if item in readings or item in found or not has_high(item, now):
                continue
            zone = item.get("zone")
            if zone in answers and is_newer(answers[zone], item):
                continue
            if zone in newest and is_calm(newest[zone], item.get("read_at"), now):
                continue
            found.append(item)
    return found


def _get(fetcher, url: str) -> object:
    try:
        return fetcher.get_json(url)
    except RecursionError:  # too many levels of brackets for json.loads
        raise SourceError(CUT) from None


def _possible(
    center: Center,
    zone: str,
    word: str,
    now: datetime,
    *,
    is_guess: bool,
    until: str | None = None,
) -> dict:
    return {
        "center": center.id,
        "center_name": center.name,
        "zone": zone,
        "word": word,
        "is_guess": is_guess,  # the map does not say High, but it may be High
        "until": until,  # the end of this High in the forecast that has it too
        "read_at": now.isoformat(),
    }


def _still_possible(
    copy: Mapping | None,
    known: Mapping[str, Zone] | None,
    unanswered: Collection[str],
    newest: Mapping[str, dict],
    now: datetime,
) -> list[dict]:
    """The old ones that nothing has cleared: the map could not be read, or it
    does not have the zone, or a zone that we want has no answer yet, and no
    forecast without a High that came out after it."""
    found = []
    for item in (copy or {}).get("possible_high") or ():
        try:
            zone = known.get(item["zone"]) if known is not None else None
            is_clear = zone is not None and zone.has_level and zone.name not in unanswered
            # The map can be read, so a zone with no name is not on it now.
            is_clear = is_clear or (known is not None and not item["zone"])
            newer = newest.get(item["zone"])
            is_clear = is_clear or (newer is not None and is_calm(newer, item["read_at"], now))
            is_new = time_of(item["read_at"]) <= now <= possible_ends(item)
            if is_new and sounds_high(item["word"]) and not is_clear:
                found.append(item)
        except BAD_ITEM:
            continue
    return found


@dataclass(frozen=True)
class OtherMaps:
    """The maps of the other centers, for the outlines of their zones only. Each one is one more
    request in a read, so it has the same limit as the map of our center. read gets all maps by
    center, or none, and gives the hash of the outlines or None."""

    centers: tuple[Center, ...]
    read: Callable[[Mapping[str, object]], str | None]


def _outlines(fetcher, maps: OtherMaps, layer: object, center: Center) -> str | None:
    """One map that is missing makes all of it not known. So with no map of our center there is
    no other request."""
    found = {}
    if layer is not None:
        found[center.id] = layer
        for other in maps.centers:
            try:
                found[other.id] = _get(fetcher, f"{BASE}/products/map-layer/{other.feed_id}")
            except SourceError as error:
                log.warning("forecast: the map of an other center: %s", error)
                break
    return maps.read(found)


def _is_due(copy: Mapping | None, now: datetime) -> bool:
    try:
        since = age_of((copy or {})["tried_at"], now)
    except BAD_ITEM:
        return True
    return not timedelta(0) <= since < EVERY - EARLY


def update(
    setting: Settings,
    fetcher,
    copy: Mapping | None,
    wanted: Collection[str],
    now: datetime,
    keep: timedelta = timedelta(hours=KEEP_HOURS),
    center: Center = NWAC,
    maps: OtherMaps | None = None,
) -> dict | None:
    """The new copy. `wanted` has the names of the zones that our places touch.

    One read is one request for the map of the center and one for each wanted
    zone. When the center does not answer, the old reading stays with its old
    time, and the rules drop it after 6 hours. When the center answers and the
    answer gives no level, the old reading goes away at once.

    No answer loses a High without a word. An old High that is not over moves to
    `held`. A High on the map, or in an answer that nobody can read, goes to
    `possible_high`. Both give no level, and both stop the call. When the map is higher
    than the old reading and the zone does not answer, the old reading goes away.
    """
    if not setting.on:
        return None
    if now.utcoffset() is None:
        raise ValueError("now has no time zone")
    old = {item.get("zone"): item for item in _fresh(copy, now, keep)}
    if not wanted or not _is_due(copy, now):
        readings = list(old.values()) if wanted else []
        return {
            "schema": SCHEMA,
            "tried_at": (copy or {}).get("tried_at"),
            "readings": readings,
            "held": _held(copy, {}, {}, readings, now),
            "possible_high": _still_possible(copy, None, (), {}, now),
            "zones_on_map": (copy or {}).get("zones_on_map", []) if wanted else [],
            "faults": (copy or {}).get("faults", {}) if wanted else {},
            **({"outlines": (copy or {}).get("outlines")} if maps and wanted else {}),
        }

    readings, faults, words = [], {}, {}
    layer = known = None
    try:
        layer = _get(fetcher, f"{BASE}/products/map-layer/{center.feed_id}")
        known = zones(layer, center)
    except SourceError as error:
        faults = dict.fromkeys(wanted, str(error))
        if str(error) != CUT:
            readings = [old[name] for name in sorted(wanted) if name in old]
    except FeedError as error:
        faults = dict.fromkeys(wanted, str(error))
    for name in sorted(wanted) if known is not None else ():
        zone = known.get(name)
        if zone is None:
            faults[name] = "zone_not_found"
            continue
        query = urlencode({"type": "forecast", "center_id": center.feed_id, "zone_id": zone.id})
        product, is_odd = None, False
        try:
            product = _get(fetcher, f"{BASE}/product?{query}")
            readings.append(found := reading(product, zone, center, now))
            is_read = is_complete(found)
            if not is_read:
                faults[name], is_odd = "band_unreadable", has_unknown_level(product)
        except SourceError as error:
            faults[name], is_read, is_odd = str(error), False, str(error) == CUT
            if name in old and zone.has_level and str(error) != CUT:
                # The map is newer than the old reading. When it is higher, the
                # old reading must not come back in the next call.
                if zone.highest > highest(old[name]):
                    words[name] = WORDS[zone.highest]
                else:
                    readings.append(old[name])
        except FeedError as error:
            faults[name], is_read, is_odd = str(error), False, has_unknown_level(product)
        # With a text that we do not understand, only the map can say that the zone
        # is below High. When it does not, nobody has said so.
        is_high = may_hold_high(product) or has_warning(product)
        # The same when the map has no level that we can read. Then only an answer
        # with all bands can say it, and that place still has no level.
        is_open = not zone.has_level and not has_all_bands(product, zone, center, now)
        if not is_read and (is_high or is_open or (is_odd and not zone.is_below_high)):
            words[name] = WORDS[HIGH]
    newest = {x["zone"]: x for x in readings if x["zone"] not in faults}
    answers = {name: x for name, x in newest.items() if is_answer(x, now)}
    # Only an answer of now can stand for the High of the map. An old forecast can
    # end before the next update, and the High of the map would end with it.
    shown = {name for name, x in answers.items() if has_high(x, now)}
    map_highs = highs_on_map(layer, center)
    words |= dict.fromkeys(map_highs - shown, WORDS[HIGH])
    # When that forecast has the High too, the High of the map can still be the
    # one of the next forecast. So it stays, for each ski day that this forecast
    # does not cover (feed.is_covered). Its own High ends after 72 hours at the
    # latest, so a late end time covers nothing after that.
    until = {name: high_ends(answers[name]).isoformat() for name in map_highs & shown}
    words |= dict.fromkeys(until, WORDS[HIGH])
    on_map = {name: zone.highest for name, zone in (known or {}).items() if zone.has_level}
    possible = [
        _possible(
            center,
            name,
            words[name],
            now,
            is_guess=on_map.get(name, 0) < HIGH,
            until=until.get(name),
        )
        for name in sorted(words)
    ]
    unanswered = set(wanted) - set(answers)
    # A new High takes the place of the old one of its zone. A lower level does not.
    new = {name for name, word in words.items() if sounds_high(word)}
    still = _still_possible(copy, known, unanswered, newest, now)
    possible += [x for x in still if x["zone"] not in new]
    # Counts and codes only: no level, no zone.
    log.info("forecast: %d of %d zones read", len(wanted) - len(faults), len(wanted))
    for code in sorted(set(faults.values())):
        log.warning("forecast: %s", code)
    before = (copy or {}).get("faults") or {}
    if again := sum(name in before for name in faults):
        log.warning("forecast: %d zones could not be read in two updates in a row", again)
    more = {} if maps is None else {"outlines": _outlines(fetcher, maps, layer, center)}
    return {
        "schema": SCHEMA,
        "tried_at": now.isoformat(),
        "readings": readings,
        "held": _held(copy, answers, newest, readings, now),
        "possible_high": possible,
        "zones_on_map": [
            {"center": center.id, "zone": name, "danger": level, "read_at": now.isoformat()}
            for name, level in sorted(on_map.items())
            if name in wanted and NO_RATING < level < HIGH
        ],
        "faults": faults,
        **more,
    }
