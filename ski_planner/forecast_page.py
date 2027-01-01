"""The forecast copy as the page reads it (docs/backcountry-copy.md). ratings_page.py
calls it for each answer and stores no result: a copy in memory gets old, and what
comes from it must never go into a stored result.
"""

from datetime import date, datetime

from ski_planner import center_feed, forecast_store
from ski_planner.backcountry.feed import NWAC, Center, ended, levels, zones_on_map
from ski_planner.backcountry.view import Settings


def read(setting: Settings, uri: str, now: datetime, center: Center = NWAC) -> dict | None:
    """The copy, without what is over. With the setting off it opens no connection. A
    fault of the storage is raised."""
    if not setting.on:
        return None
    if not uri:  # the library would look for a database of its own choice
        raise LookupError("no database")
    from ski_planner.forecast_loop import connect

    keep = center_feed.keep_time()
    with connect(uri, read_only=True) as db:
        rows = forecast_store.PostgresRows(db, center)
        return forecast_store.for_page(setting, rows.read, now, keep, center)


def parts(copy: dict | None, ski_day: date) -> dict:
    """The parts of Inputs that come from the copy: levels, zones_on_map and ended."""
    return {
        "levels": levels(copy, ski_day),
        "zones_on_map": zones_on_map(copy),
        "ended": ended(copy),
    }


def inputs(
    setting: Settings, uri: str, ski_day: date, now: datetime, center: Center = NWAC
) -> dict:
    """Both, for one ski day. A fault is raised, so that "load" of view.view fails and no
    place has a level."""
    return parts(read(setting, uri, now, center), ski_day)
