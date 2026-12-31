"""The reader of the published avalanche forecast (docs/backcountry-feed.md).

Off by default: with the setting off it makes no request, and it gives back no
copy, so the caller deletes the old one. The page and its visitors never cause a
request. The collector calls `update`, and all others read the copy.
"""

import logging
import os
from collections.abc import Collection, Mapping
from datetime import datetime, timedelta
from urllib.parse import urlencode

from ski_planner.backcountry.feed import (
    BAD_ITEM,
    HIGH,
    ISSUE_MAX_AGE,
    NWAC,
    WORDS,
    Center,
    FeedError,
    Zone,
    age_of,
    has_high,
    highest,
    highs_on_map,
    is_answer,
    is_complete,
    is_newer,
    may_hold_high,
    reading,
    sounds_high,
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
    copy: Mapping | None, answers: Mapping[str, dict], readings: list[dict], now: datetime
) -> list[dict]:
    """The old readings with a High that is not over. A High does not go away
    because nobody can read the newest forecast, or because no place needs its
    zone just now. Only its own end time removes it, or an answer for its zone
    that is not older than it, and not the keep time."""
    found: list[dict] = []
    for part in ("readings", "held"):
        for item in (copy or {}).get(part) or ():
            if item in readings or item in found or not has_high(item, now):
                continue
            answer = answers.get(item.get("zone"))
            if answer is None or not is_newer(answer, item):
                found.append(item)
    return found


def _possible(center: Center, zone: str, word: str, now: datetime) -> dict:
    return {
        "center": center.id,
        "center_name": center.name,
        "zone": zone,
        "word": word,
        "read_at": now.isoformat(),
    }


def _still_possible(
    copy: Mapping | None,
    known: Mapping[str, Zone] | None,
    unanswered: Collection[str],
    now: datetime,
) -> list[dict]:
    """The old ones that nothing has cleared: the map could not be read, or it
    does not have the zone, or a zone that we want has no answer yet."""
    found = []
    for item in (copy or {}).get("possible_high") or ():
        try:
            zone = known.get(item["zone"]) if known is not None else None
            is_clear = zone is not None and zone.has_level and zone.name not in unanswered
            # The map can be read, so a zone with no name is not on it now.
            is_clear = is_clear or (known is not None and not item["zone"])
            is_new = timedelta(0) <= age_of(item["read_at"], now) <= ISSUE_MAX_AGE
            if is_new and sounds_high(item["word"]) and not is_clear:
                found.append(item)
        except BAD_ITEM:
            continue
    return found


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
) -> dict | None:
    """The new copy. `wanted` has the names of the zones that our places touch.

    One read is one request for the map of the center and one for each wanted
    zone. When the center does not answer, the old reading stays with its old
    time, and the rules drop it after 6 hours. When the center answers and the
    answer gives no level, the old reading goes away at once.

    No answer loses a High without a word. An old High that is not over moves to
    `held`. A High on the map, or in an answer that nobody can read, goes to
    `possible_high`. Both give no level, and both stop the call.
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
            "held": _held(copy, {}, readings, now),
            "possible_high": _still_possible(copy, None, (), now),
            "faults": (copy or {}).get("faults", {}) if wanted else {},
        }

    readings, faults, words = [], {}, {}
    layer = known = None
    try:
        layer = fetcher.get_json(f"{BASE}/products/map-layer/{center.feed_id}")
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
        product = None
        try:
            product = fetcher.get_json(f"{BASE}/product?{query}")
            readings.append(found := reading(product, zone, center, now))
            is_read = is_complete(found)
        except SourceError as error:
            faults[name], is_read = str(error), False
            if name in old and zone.has_level and str(error) != CUT:
                readings.append(old[name])
                # The map is newer than the old reading. Higher counts.
                if zone.highest > highest(old[name]):
                    words[name] = WORDS[zone.highest]
        except FeedError as error:
            faults[name], is_read = str(error), False
        if not is_read and may_hold_high(product):
            words[name] = WORDS[HIGH]
    answers = {x["zone"]: x for x in readings if x["zone"] not in faults and is_answer(x, now)}
    shown = {x["zone"] for x in readings if has_high(x, now)}
    words |= dict.fromkeys(highs_on_map(layer, center) - shown, WORDS[HIGH])
    possible = [_possible(center, name, words[name], now) for name in sorted(words)]
    unanswered = set(wanted) - set(answers)
    possible += [x for x in _still_possible(copy, known, unanswered, now) if x["zone"] not in words]
    # Counts and codes only: no level, no zone.
    log.info("forecast: %d of %d zones read", len(wanted) - len(faults), len(wanted))
    for code in sorted(set(faults.values())):
        log.warning("forecast: %s", code)
    return {
        "schema": SCHEMA,
        "tried_at": now.isoformat(),
        "readings": readings,
        "held": _held(copy, answers, readings, now),
        "possible_high": possible,
        "faults": faults,
    }
