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
    Center,
    FeedError,
    has_high,
    is_complete,
    read_age,
    reading,
    time_of,
    zones,
)
from ski_planner.backcountry.view import Settings
from ski_planner.fetch import SourceError

log = logging.getLogger(__name__)

HOST = "api.avalanche.org"
BASE = f"https://{HOST}/v2/public"
NWAC = Center("NWAC", "Northwest Avalanche Center")

EVERY = timedelta(hours=3)  # section 4.1.3, "The age of a level"
# A loop of 3 hours starts a little early or late. Without this, one early start
# would skip a read, and the level would be 6 hours old before the next one.
EARLY = timedelta(minutes=10)
KEEP_HOURS = 48
SCHEMA = 1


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
            if timedelta(0) <= read_age(item, now) <= keep:
                found.append(item)
        except (FeedError, KeyError, TypeError):
            continue
    return found


def _held(
    copy: Mapping | None, zones_: Collection[str], readings: list[dict], now: datetime
) -> list[dict]:
    """The old readings with a High that is not over, for these zones. A High
    does not go away because nobody can read the newest forecast. Only a
    readable answer or its own end time removes it, and not the keep time."""
    found: list[dict] = []
    for part in ("readings", "held"):
        for item in (copy or {}).get(part, ()):
            is_new = item not in readings and item not in found
            if is_new and has_high(item, now) and item.get("zone") in zones_:
                found.append(item)
    return found


def _is_due(copy: Mapping | None, now: datetime) -> bool:
    try:
        tried = time_of((copy or {})["tried_at"])
    except (FeedError, KeyError):
        return True
    return not timedelta(0) <= now - tried < EVERY - EARLY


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
    answer gives no level, the old reading goes away at once. An old High that is
    not over moves to `held` instead: it gives no level, and it stops the call.
    """
    if setting.avalanche_data is not True:
        return None
    if now.utcoffset() is None:
        raise ValueError("now has no time zone")
    old = {item.get("zone"): item for item in _fresh(copy, now, keep)}
    if not wanted:
        return {"schema": SCHEMA, "tried_at": None, "readings": [], "held": [], "faults": {}}
    if not _is_due(copy, now):
        readings = list(old.values())
        return {**copy, "readings": readings, "held": _held(copy, wanted, readings, now)}

    readings, faults = [], {}
    try:
        known = zones(fetcher.get_json(f"{BASE}/products/map-layer/{center.id}"), center)
    except SourceError as error:
        known, faults = None, dict.fromkeys(wanted, str(error))
        readings = [old[name] for name in sorted(wanted) if name in old]
    except FeedError as error:
        known, faults = None, dict.fromkeys(wanted, str(error))
    for name in sorted(wanted) if known is not None else ():
        zone = known.get(name)
        if zone is None:
            faults[name] = "zone_not_found"
            continue
        query = urlencode({"type": "forecast", "center_id": center.id, "zone_id": zone.id})
        try:
            product = fetcher.get_json(f"{BASE}/product?{query}")
            readings.append(reading(product, zone, center, now))
        except SourceError as error:
            faults[name] = str(error)
            if name in old:
                readings.append(old[name])
        except FeedError as error:
            faults[name] = str(error)
    # A new reading with each band is an answer, so nothing old stays beside it.
    answered = {x["zone"] for x in readings if x["zone"] not in faults and is_complete(x)}
    held = _held(copy, set(wanted) - answered, readings, now)
    # Counts and codes only: no level, no zone.
    log.info("forecast: %d of %d zones read", len(wanted) - len(faults), len(wanted))
    for code in sorted(set(faults.values())):
        log.warning("forecast: %s", code)
    return {
        "schema": SCHEMA,
        "tried_at": now.isoformat(),
        "readings": readings,
        "held": held,
        "faults": faults,
    }
