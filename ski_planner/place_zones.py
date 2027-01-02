"""The table place_zones: what the join says about each place (Design Doc, section 4.1.3).

The names of the zones and bands come from the map of a center. So they are here only while the
avalanche part is on: tidy deletes all of them at switch-off, and the row of each place that left
the list. The outlines are never stored. docs/zone-join.md has the rules.

It is off: nothing calls "store", because nothing reads outlines yet. So the table is empty, and
then no place is known."""

import hashlib
import json
import logging
from collections import Counter
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, replace

from ski_planner import elevation_file, place_join, place_weather, places, zone_join
from ski_planner.backcountry.view import Place, Settings, Touch
from ski_planner.places import AVALANCHE_CENTERS, BANDS

log = logging.getLogger(__name__)

KNOWN, INCOMPLETE, NOT_KNOWN = "known", "incomplete", "not_known"
COLUMNS = ("place_id", "state", "touches", "sources_not_read", "faults", "listed", "versions")
_INSERT = f"INSERT INTO place_zones ({', '.join(COLUMNS)}) VALUES (%s, %s, %s::jsonb, %s, %s::jsonb, %s, %s::jsonb)"
_SELECT = f"SELECT {', '.join(COLUMNS)} FROM place_zones"
_DELETE = "DELETE FROM place_zones WHERE place_id = ANY(%s::text[])"


def has_table(db) -> bool:
    found = db.execute("SELECT to_regclass('place_zones') IS NOT NULL AS found").fetchone()
    return found["found"]


# --- the join writes ------------------------------------------------------------


# What a route says about the effort and the kind of the tour. It changes no ground, so the zones
# stay right. Each other field counts, also one that nobody knows yet. "climb" is the form in the
# answer of the two climbs of the list.
NOT_THE_GROUND = frozenset(
    {"climb", "climb_measured_ft", "climb_published_ft", "miles_up", "terrain_class", "good_for"}
)


def form_of(listed: Mapping) -> str:
    """One place as the list gives it, as a SHA-256. The page has the same fields, so it sees
    when an answer is for an older form of the place."""
    form = {name: listed[name] for name in place_weather.LISTED}
    form["routes"] = [
        {name: x for name, x in route.items() if name not in NOT_THE_GROUND}
        for route in form["routes"]
    ]
    return hashlib.sha256(json.dumps(form, sort_keys=True).encode()).hexdigest()


def form_of_place(place: places.Place) -> str:
    return form_of(place_weather.as_listed(place))


def rows_of(inputs: place_join.Inputs) -> list[dict]:
    """One row for each place that gets an answer, with its reasons when it is not known. Then
    nobody takes it for a place that the join did not look at. An ID that is two times in the list
    has one row, because both places have that fault."""
    listed = {place.id: place for place in inputs.places}
    rows = {}
    for found in place_join.join_places(inputs):
        state = KNOWN if found.is_known else INCOMPLETE if found.is_incomplete else NOT_KNOWN
        row = {
            "place_id": found.place_id,
            "state": state,
            "touches": [asdict(t) for t in found.touches],
            "sources_not_read": found.sources_not_read,
            "faults": {
                "place": list(found.faults),
                "routes": {r.route_id: r.fault for r in found.routes if r.fault},
            },
            "listed": form_of_place(listed[found.place_id]),
            "versions": asdict(found.versions),
        }
        # As the storage gives it back: a list where the code has a tuple.
        rows[found.place_id] = json.loads(json.dumps(row))
    return list(rows.values())


class OldError(Exception):
    """The map has changed while the join was at work."""


def store(
    setting: Settings, db, rows: Collection[Mapping], is_of_now: Callable[[], bool] = lambda: True
) -> None:
    """All these rows go in together, or none. Each one takes the place of the old row of its
    place, and no other row changes. is_of_now has the last word, in the same transaction."""
    if not setting.on:
        clear(db)
        return
    with db.transaction():
        db.execute(_DELETE, ([row["place_id"] for row in rows],))
        for row in rows:
            values = [row[name] for name in COLUMNS]
            db.execute(
                _INSERT, [json.dumps(v) if isinstance(v, dict | list) else v for v in values]
            )
        if not is_of_now():
            raise OldError
    states = Counter(row["state"] for row in rows)
    log.info("place zones: new answers: %s", dict(sorted(states.items())))


# --- the loop deletes -----------------------------------------------------------


def clear(db) -> None:
    db.execute("DELETE FROM place_zones")


def tidy(setting: Settings, db, wanted: Callable[[], Mapping[str, Mapping] | None]) -> None:
    """wanted gives what the answer of each place must rest on, by its ID. A row that rests on
    something else goes at once, and so does the row of a place that is not there. None: nobody
    can read the list. Then the rows stay, and the page looks at each one by itself."""
    if not has_table(db):
        return
    if not setting.on:
        clear(db)
    elif (now := wanted()) is not None:
        rows = {row["place_id"]: row for row in db.execute(_SELECT).fetchall()}
        if old := [k for k, row in rows.items() if k not in now or not fits(row, now[k])]:
            db.execute(_DELETE, (old,))


def old_ones(db, wanted: Mapping[str, Mapping]) -> list[str]:
    """The places with no answer, or with one that is not from these inputs and this code."""
    rows = {row["place_id"]: row for row in db.execute(_SELECT).fetchall()}
    return [
        place
        for place, want in wanted.items()
        if place not in rows or not (fits(rows[place], want) and _has_numbers(rows[place]))
    ]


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


def _numbers_now() -> dict:
    """What the code of this release puts into the versions."""
    return {
        "centers": sorted(AVALANCHE_CENTERS),
        "near": zone_join.NEAR and asdict(zone_join.NEAR),
        "limit_m": elevation_file.LIMIT_M,
        "shift_cells": elevation_file.SHIFT_CELLS,
        "least_points": elevation_file.LEAST_POINTS,
        "rule": place_join.RULE,
    }


def _has_numbers(row: Mapping) -> bool:
    """A number that the code does not have yet is None here and there, and that is the same. A
    row from before a release that added a number does not have it at all, and so it is old."""
    now, said = _numbers_now(), row["versions"]
    return all(k in said and said.get(k) == value for k, value in now.items())


def _is_of_now(row: Mapping, listed: Mapping) -> bool:
    """The answer is for this form of the place, and from the rule and the numbers of this code.
    of_these_inputs looks at the rest."""
    return row["listed"] == form_of(listed) and _has_numbers(row)


def fits(row: Mapping, want: Mapping) -> bool:
    """The row rests on all of this. "listed" is beside the versions. In doubt it does not."""
    said = row.get("versions")
    return isinstance(said, Mapping) and all(
        value is not None and (row if name == "listed" else said).get(name) == value
        for name, value in want.items()
    )


def of_these_inputs(
    rows: Mapping[str, Mapping], outlines: str | None, wanted: Mapping[str, Mapping]
) -> dict[str, Mapping]:
    """The rows that the page may use. outlines is the hash in the copy of the forecast, and
    wanted has the areas and the elevation of each place from the files of now. When one of them
    is not known, nobody can say that an answer is of now."""
    return {
        place: row
        for place, row in rows.items()
        if place in wanted and fits(row, {"outlines": outlines, **wanted[place]})
    }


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
