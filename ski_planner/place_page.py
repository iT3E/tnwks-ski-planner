"""What the server needs for the backcountry places: the file, and the drives to
the trailheads (Design Doc, sections 4.1.3 and 4.1.4). docs/places.md describes
both answers. web/server.py gives them to the page.

As in web/api.py, a start point stays in memory for one request, and no function
here logs, stores or caches one.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from . import backcountry_ties, place_votes, rules
from .place_weather import FILE, SCHEMA
from .register import Closure
from .router import Router
from .web import api

NO_ROUTE = "no_route"
ROAD_CLOSED = "road_closed"
# Words of the backcountry part (section 4.1.4).
OVER_LIMIT = "over your limit"
LONGEST = "longest route"
DRIVE_NOTICE = (
    "Drives are without traffic. A drive in a storm takes longer.",
    "The route avoids the passes that close each winter.",
    "The winter dates of a road are from the list of places. Nobody checked the road today.",
)


class PlacesFile:
    """places.json of the collector, when it runs in the same pod as the page."""

    def __init__(self, folder: Path):
        self.path = folder / FILE

    def get(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise api.NoResults("no_places") from None


def load(folder: Path, now: datetime) -> dict:
    """places.json with the limits of its age. api.NoResults when there is none."""
    return with_age(PlacesFile(folder).get(), now)


def with_age(data: Mapping, now: datetime) -> dict:
    """The same for places that are read already, as from the database."""
    try:
        if data["schema"] != SCHEMA:
            raise api.NoResults("other_schema")
        old = api.age(data, now)
    except (ValueError, KeyError, TypeError):
        raise api.NoResults("no_places") from None
    return {
        **{k: v for k, v in data.items() if k != place_votes.KEY},  # for the rules only
        "old_after_hours": api.OLD_AFTER / timedelta(hours=1),
        "too_old_after_hours": api.TOO_OLD_AFTER / timedelta(hours=1),
        "too_old": old > api.TOO_OLD_AFTER,
    }


def _stop(route: Mapping, day: date) -> tuple[dict | None, bool | None]:
    """Where the drive of this day ends, and if the road to the trailhead is
    closed. There is no drive with a closed road and no known parking, with no
    known trailhead, or on a road that is not plowed and has no known dates."""
    access, head = route["winter_access"], route["trailhead"]
    if head is None or (access["plowed"] is False and not access["closures"]):
        return None, None
    closed = any(
        Closure("", c["name"], head["lat"], head["lon"], c["from"], c["until"], c["url"]).closed_on(
            day
        )
        for c in access["closures"]
    )
    return (access["parking"] if closed else head), closed


def drives(
    data: Mapping,
    day: date,
    starts: Sequence[api.Start],
    router: Router,
    closures: Sequence[Closure],
    part: Mapping | None = None,
) -> dict:
    """The drive from each start for each route. The first start is the person
    who asks: only that one gets minutes, as for the resorts. "part" is the backcountry
    part of this day. It is None while that is off, and then the answer has no "ties"."""
    listed = data["places"]
    if not any(d["date"] == day.isoformat() for p in listed for d in p["days"]):
        raise api.BadRequest("no_such_day")
    ends = {(p["id"], r["id"]): _stop(r, day) for p in listed for r in p["routes"]}

    def key(stop: Mapping) -> str:
        return f"{stop['lat']},{stop['lon']}"

    # Routes often share a parking lot. The router gets each point one time.
    points = {key(s): {"id": key(s), **s} for s, _ in ends.values() if s is not None}
    minutes = api.drives(router, starts, list(points.values()), day, closures)

    def by_route(value: Callable) -> dict:
        out: dict[str, dict] = {p["id"]: {} for p in listed}
        for (place_id, route_id), (stop, closed) in ends.items():
            out[place_id][route_id] = value(stop, closed)
        return out

    def state(row: Mapping, limit: int) -> Callable:
        def of(stop: Mapping | None, closed: bool | None) -> str:
            if stop is None:
                return ROAD_CLOSED if closed else rules.NOT_KNOWN
            value = row[key(stop)]
            if value is None:
                return rules.NOT_KNOWN
            return NO_ROUTE if value >= rules.NO_ROUTE else rules.drive_state(value, limit)

        return of

    def shown(row: Mapping) -> Callable:
        def of(stop: Mapping | None, _: bool | None) -> int | None:
            value = None if stop is None else row[key(stop)]
            return None if value is None or value >= rules.NO_ROUTE else value

        return of

    def longest(place_id: str) -> int | None:
        """Of all starts and all routes. One drive that nobody knows, and it is not known."""
        stops = [stop for (place, _), (stop, _) in ends.items() if place == place_id]
        found = [shown(row)(stop, None) for row in minutes for stop in stops]
        return max(found) if found and None not in found else None

    def longest_of(row: Mapping, start: int) -> Callable:
        """The longest drive of one start to a place with all its routes. One route over the
        limit is enough for the mark, also when nobody knows another one."""

        def of(place_id: str) -> dict:
            stops = [end for (place, _), end in ends.items() if place == place_id]
            states = [state(row, starts[start].limit_min)(*stop) for stop in stops]
            found = [shown(row)(*stop) for stop in stops]
            most = max(found) if found and None not in found else None
            if "over_the_limit" in states:
                said = "over_the_limit"
            elif most is not None:
                said = rules.drive_state(most, starts[start].limit_min)
            else:
                said = states[0] if len(set(states)) == 1 else rules.NOT_KNOWN
            return {
                "minutes": most if start == 0 else None,
                "state": said,
                "over_limit": OVER_LIMIT if said == "over_the_limit" else None,
                "text": LONGEST if len(stops) > 1 else None,
            }

        return of

    ties = {}
    if part is not None:
        each = [longest_of(row, i) for i, row in enumerate(minutes)]
        ties["longest"] = [{p["id"]: of(p["id"]) for p in listed} for of in each]
        ties["ties"] = backcountry_ties.for_page(part, {p["id"]: longest(p["id"]) for p in listed})
    return {
        "date": day.isoformat(),
        "depart_at": router.depart.strftime("%H:%M"),
        "ends": by_route(
            lambda stop, closed: {
                "name": stop and stop["name"],
                "stand_in": stop and stop["stand_in"],
                "road_to_trailhead_closed": closed,
            }
        ),
        "drives": [
            {
                "minutes": by_route(shown(row)) if i == 0 else None,
                "state": by_route(state(row, starts[i].limit_min)),
            }
            for i, row in enumerate(minutes)
        ],
        "closed_passes": [{"name": c.name, "url": c.source} for c in closures if c.closed_on(day)],
        "pass_status": rules.NOT_KNOWN,
        "notice": list(DRIVE_NOTICE),
        **ties,
    }
