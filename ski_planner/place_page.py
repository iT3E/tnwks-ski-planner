"""What the server needs for the backcountry places: the file, and the drives to
the trailheads (Design Doc, sections 4.1.3 and 4.1.4). docs/places.md describes
both answers. No route uses this module yet.

As in web/api.py, a start point stays in memory for one request, and no function
here logs, stores or caches one.
"""

import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from . import rules
from .place_weather import FILE, SCHEMA
from .register import Closure
from .router import Router
from .web import api

NO_ROUTE = "no_route"
DRIVE_NOTICE = (
    "Drives are without traffic. A drive in a storm takes longer.",
    "The route avoids the passes that close each winter.",
    "Nobody checked if the road to the trailhead is plowed or open.",
)


def load(folder: Path, now: datetime) -> dict:
    """places.json with the limits of its age. api.NoResults when there is none."""
    try:
        data = json.loads((folder / FILE).read_text(encoding="utf-8"))
        if data["schema"] != SCHEMA:
            raise api.NoResults("other_schema")
        old = api.age(data, now)
    except (OSError, ValueError, KeyError, TypeError):
        raise api.NoResults("no_places") from None
    return {
        **data,
        "old_after_hours": api.OLD_AFTER / timedelta(hours=1),
        "too_old_after_hours": api.TOO_OLD_AFTER / timedelta(hours=1),
        "too_old": old > api.TOO_OLD_AFTER,
    }


def drives(
    data: Mapping,
    day: date,
    starts: Sequence[api.Start],
    router: Router,
    closures: Sequence[Closure],
) -> dict:
    """The drive from each start to each trailhead. The first start is the
    person who asks: only that one gets minutes, as for the resorts."""
    listed = data["places"]
    if not any(d["date"] == day.isoformat() for p in listed for d in p["days"]):
        raise api.BadRequest("no_such_day")
    heads = [{"id": p["id"], **p["trailhead"]} for p in listed]
    minutes = api.drives(router, starts, heads, day, closures)

    def state(value: int | None, limit: int) -> str:
        if value is None:
            return rules.NOT_KNOWN
        return NO_ROUTE if value >= rules.NO_ROUTE else rules.drive_state(value, limit)

    def shown(value: int | None) -> int | None:
        return None if value is None or value >= rules.NO_ROUTE else value

    return {
        "date": day.isoformat(),
        "depart_at": router.depart.strftime("%H:%M"),
        "drives": [
            {
                "minutes": {k: shown(v) for k, v in row.items()} if i == 0 else None,
                "state": {k: state(v, starts[i].limit_min) for k, v in row.items()},
            }
            for i, row in enumerate(minutes)
        ],
        "closed_passes": [{"name": c.name, "url": c.source} for c in closures if c.closed_on(day)],
        "pass_status": rules.NOT_KNOWN,
        "notice": list(DRIVE_NOTICE),
    }
