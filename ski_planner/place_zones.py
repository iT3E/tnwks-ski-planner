"""The table place_zones: what the join says about each place (Design Doc, section 4.1.3).

The names of the zones and bands come from the map of a center. So they are here only while the
avalanche part is on: tidy deletes all of them at switch-off, and the row of each place that left
the list. The outlines are never stored. docs/zone-join.md has the rules.

It is off: nothing calls "store", because nothing reads outlines yet. So the table is empty, and
then no place is known."""

import hashlib
import json
import logging
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, replace

from ski_planner import elevation_file, place_join, place_weather, zone_join
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.view import Place, Settings
from ski_planner.places import AVALANCHE_CENTERS, BANDS

log = logging.getLogger(__name__)

KNOWN, INCOMPLETE, NOT_KNOWN = "known", "incomplete", "not_known"
COLUMNS = ("place_id", "state", "touches", "sources_not_read", "faults", "listed", "versions")
_INSERT = f"INSERT INTO place_zones ({', '.join(COLUMNS)}) VALUES (%s, %s, %s::jsonb, %s, %s::jsonb, %s, %s::jsonb)"
_SELECT = f"SELECT {', '.join(COLUMNS)} FROM place_zones"


def has_table(db) -> bool:
    found = db.execute("SELECT to_regclass('place_zones') IS NOT NULL AS found").fetchone()
    return found["found"]


# --- the join writes ------------------------------------------------------------


def form_of(listed: Mapping) -> str:
    """One place as the list gives it, as a SHA-256. The page has the same fields, so it sees
    when an answer is for an older form of the place."""
    form = {name: listed[name] for name in place_weather.LISTED}
    return hashlib.sha256(json.dumps(form, sort_keys=True).encode()).hexdigest()


def rows_of(inputs: place_join.Inputs) -> list[dict]:
    """One row for each place, with its reasons when it is not known. Then nobody takes it for a
    place that the join did not look at."""
    rows = {}
    for place, found in zip(inputs.places, place_join.join_places(inputs), strict=True):
        state = KNOWN if found.is_known else INCOMPLETE if found.is_incomplete else NOT_KNOWN
        rows[place.id] = {
            "place_id": place.id,
            "state": state,
            "touches": [asdict(t) for t in found.touches],
            "sources_not_read": found.sources_not_read,
            "faults": {
                "place": list(found.faults),
                "routes": {r.route_id: r.fault for r in found.routes if r.fault},
            },
            "listed": form_of(place_weather.as_listed(place)),
            "versions": asdict(found.versions),
        }
    return list(rows.values())


def store(setting: Settings, db, inputs: place_join.Inputs) -> None:
    """All answers of one run go in together, or none. The rows of the last run go, and with them
    each place that left the list."""
    if not setting.on:
        clear(db)
        return
    rows = rows_of(inputs)
    with db.transaction():
        db.execute("DELETE FROM place_zones")
        for row in rows:
            values = [row[name] for name in COLUMNS]
            db.execute(
                _INSERT, [json.dumps(v) if isinstance(v, dict | list) else v for v in values]
            )
    counts = {state: sum(r["state"] == state for r in rows) for state in (KNOWN, INCOMPLETE)}
    log.info("place zones: %s of %s places", counts, len(rows))


# --- the loop deletes -----------------------------------------------------------


def clear(db) -> None:
    db.execute("DELETE FROM place_zones")


def tidy(setting: Settings, db, listed: Callable[[], Collection[str] | None]) -> None:
    """listed gives the IDs of the places, or None when nobody can read the list. Then the rows
    stay: the page takes no row of a place that it does not have."""
    if not has_table(db):
        return
    if not setting.on:
        clear(db)
    elif (ids := listed()) is not None:
        db.execute("DELETE FROM place_zones WHERE place_id <> ALL(%s::text[])", (list(ids),))


# --- the page reads -------------------------------------------------------------


def read(setting: Settings, uri: str) -> dict[str, Mapping]:
    """The rows by the ID of their place. A fault of the storage is raised."""
    if not setting.on:
        return {}
    from ski_planner.forecast_loop import connect

    with connect(uri, read_only=True) as db:
        if not has_table(db):  # the collector of this version has not run yet
            return {}
        return {row["place_id"]: row for row in db.execute(_SELECT).fetchall()}


def _is_of_now(row: Mapping, listed: Mapping) -> bool:
    """The answer is for this form of the place, and from the rule and the numbers of this code.
    The page does not have the files of the areas, the outlines and the elevation. So whoever
    calls store must do it after each change of them."""
    now = {
        "centers": sorted(AVALANCHE_CENTERS),
        "near": zone_join.NEAR and asdict(zone_join.NEAR),
        "limit_m": elevation_file.LIMIT_M,
        "shift_cells": elevation_file.SHIFT_CELLS,
        "least_points": elevation_file.LEAST_POINTS,
        "rule": place_join.RULE,
    }
    said = row["versions"]
    return row["listed"] == form_of(listed) and {k: said[k] for k in now} == now


def _touch(row: Mapping) -> Touch:
    zone, band, centers = row["zone"], row["band"], tuple(row["centers"])
    if (
        band not in BANDS
        or not centers
        or not all(isinstance(x, str) and x for x in (zone, *centers))
    ):
        raise ValueError("no touch")
    return Touch(zone, band, centers)


def place_of(listed: Mapping, row: Mapping | None) -> Place:
    """The place for the rules. With no row, or with one that is old or odd, nothing is proven:
    it has no level, and a High of a center stops the call for all places."""
    bare = Place(
        listed["id"],
        (),
        (listed["avalanche_center"] or {}).get("url"),  # null: no center is known
        forecast=listed["avalanche_forecast"],
    )
    try:
        if row is None or not _is_of_now(row, listed):
            return bare
        state, number = row["state"], row["sources_not_read"]
        touches = tuple(map(_touch, row["touches"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return bare
    if state == INCOMPLETE and not touches:
        return replace(bare, incomplete=True, sources_not_read=number)
    if state == KNOWN and touches and type(number) is int and number >= 0:
        return replace(bare, touches=touches, bands_proven=True, sources_not_read=number)
    return bare
