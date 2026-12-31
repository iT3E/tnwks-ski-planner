"""The setting, and the JSON of the backcountry page (docs/backcountry.md).

This is the only door to the rules. With the setting off, the inputs are not
loaded, so no danger, class, caution or rank exists that could leak.
"""

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from ski_planner.backcountry import check, danger, terrain, words
from ski_planner.backcountry import place as places_
from ski_planner.backcountry.cautions import WEATHER_MAX_AGE, Caution
from ski_planner.backcountry.danger import Level
from ski_planner.backcountry.place import Inputs, Place, Row

SCHEMA = 1


@dataclass(frozen=True)
class Settings:
    """Both are off by default. The class never shows without the danger and
    the danger never without the class, so one "off" turns both off."""

    avalanche_consent: bool = False
    terrain_class: bool = False

    @property
    def on(self) -> bool:
        return self.avalanche_consent is True and self.terrain_class is True


def settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Only the exact word "on" turns a setting on."""
    return Settings(
        avalanche_consent=env.get("AVALANCHE_CONSENT") == "on",
        terrain_class=env.get("TERRAIN_CLASS") == "on",
    )


def view(
    setting: Settings,
    places: Sequence[Place],
    load: Callable[[], Inputs],
    ski_day: date,
    now: datetime,
) -> dict:
    if not setting.on:
        return {
            "schema": SCHEMA,
            "state": "off",
            "ski_day": ski_day.isoformat(),
            "call": {"text": words.OFF_CALL},
            "places": [
                {"id": p.id, "official_forecast": p.link, "notes": list(words.PLACE_NOTES)}
                for p in sorted(places, key=lambda p: p.id)
            ],
        }
    if now.utcoffset() is None:
        raise ValueError("now has no time zone")

    failed: list[str] = []
    try:
        inputs = load()
    except Exception:  # noqa: BLE001  any fault of a source is "No data"
        inputs = Inputs()
        failed.append("inputs_not_loaded")
    rows = []
    for item in places:
        try:
            rows.append(places_.look_at(item, inputs, ski_day, now))
        except Exception:  # noqa: BLE001  the text of the error can hold a value
            rows.append(places_.unreadable(item))
            failed.append("place_unreadable")
    try:
        rows = places_.rank(rows, inputs.longest_drive_min)
        found = check.faults(rows, inputs, ski_day, now)
    except Exception:  # noqa: BLE001
        found = ["check_not_finished"]
    if found:
        failed += found
        rows = [places_.unreadable(item, "check_failed") for item in places]
        rows.sort(key=lambda row: row.place.id)
    return _json(rows, ski_day, now, sorted(set(failed)))


def _json(rows: Sequence[Row], ski_day: date, now: datetime, failed: list[str]) -> dict:
    text = places_.call(rows)
    behind = []
    if text in (words.RANKED, words.NO_CALL_TODAY):
        for row in rows:
            behind += row.line.published.used if row.line else row.high_credits
    behind = list(dict.fromkeys(behind))
    return {
        "schema": SCHEMA,
        "state": "on",
        "ski_day": ski_day.isoformat(),
        "computed_at": _time(now),
        "call": {"text": text, "credits": [_credit(x) for x in behind], "ours": _ours(behind)},
        "late": words.LATE,
        "failed_checks": failed,
        "places": [_place(row) for row in rows],
    }


def _time(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def _credit(level: Level) -> dict:
    """The rating of the center, unchanged, with all that must stand beside it."""
    return {
        "center": level.center_name,
        "zone": level.zone,
        "band": level.band,
        "rating": level.rating,
        "danger": level.danger,
        "issued": _time(level.issued),
        "valid_from": _time(level.valid_from),
        "valid_to": _time(level.valid_to),
        "read_at": _time(level.read_at),
        "link": level.link,
    }


def _ours(levels: Sequence[Level]) -> str | None:
    """The sentence that keeps our result and the center apart."""
    names = sorted({x.center_name for x in levels})
    if not names:
        return None
    return f"Our own result from published ratings. It is not a statement of {', '.join(names)}"


def _place(row: Row) -> dict:
    line = row.line
    return {
        "id": row.place.id,
        "official_forecast": row.place.link,
        "where": row.where,
        "rank": row.rank,
        "line": _line(row) if line else None,
        "reasons": [{"code": code, "text": words.REASONS[code]} for code in row.reasons],
        "cautions": [_caution(c) for c in row.cautions],
        "no_caution": words.NO_CAUTION if line and not row.cautions else None,
        "notes": list(words.PLACE_NOTES),
    }


def _line(row: Row) -> dict:
    line, published = row.line, row.line.published
    until = min(published.read_at + danger.LEVEL_MAX_AGE, published.valid_to)
    rank_until = None
    if row.rank is not None:
        rank_until = _time(min(until, row.weather_read_at + WEATHER_MAX_AGE))
    conflicts: list[dict] = [
        {"kind": "published_danger", "zone": zone, "band": band, "danger": list(values)}
        for zone, band, values in published.conflicts
    ]
    if line.found.cells_differ:
        conflicts.append(
            {
                "kind": "terrain_versions",
                "cells_differ": line.found.cells_differ,
                "cells": line.found.cells,
            }
        )
    return {
        "published": {
            "danger": line.danger,
            "word": danger.WORDS[line.danger],
            "valid_from": _time(published.valid_from),
            "valid_to": _time(published.valid_to),
            "credits": [_credit(x) for x in published.used],
        },
        "terrain": {
            "class": terrain.NAMES[line.terrain_class],
            "ours": _ours_terrain(published.used),
            "notes": list(words.CLASS_NOTES),
        },
        "ours": _ours(published.used),
        "conflicts": conflicts,
        "remove_after": _time(until),
        "remove_rank_after": rank_until,
    }


def _ours_terrain(levels: Sequence[Level]) -> str:
    names = ", ".join(sorted({x.center_name for x in levels}))
    return f"Our own class from a terrain model. It is not a statement of {names}"


def _caution(caution: Caution) -> dict:
    return {
        "code": caution.code,
        "name": caution.name,
        "reason": caution.reason,
        "value": None if caution.value is None else float(caution.value),
        "limit": None if caution.limit is None else float(caution.limit),
        "unit": caution.unit,
        "source": caution.source,
        "sureness": caution.sureness,
        "votes": caution.votes,
        "ours": "Our own caution",
    }
