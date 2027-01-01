"""The forecast copy as the page will read it (docs/backcountry-copy.md). Nothing
calls it yet.

The page calls it for each view and keeps no result: a copy in memory gets old, and
what comes from it must never go into a stored result.
"""

from datetime import date, datetime

from ski_planner import center_feed, forecast_store
from ski_planner.backcountry.feed import NWAC, Center, ended, levels, zones_on_map
from ski_planner.backcountry.view import Settings


def inputs(
    setting: Settings, uri: str, ski_day: date, now: datetime, center: Center = NWAC
) -> dict:
    """The parts of Inputs that come from the copy: levels, zones_on_map and ended.
    With the setting off it opens no connection. A fault of the storage is raised,
    so that "load" of view.view fails and no place has a level."""
    copy = None
    if setting.on:
        from ski_planner.forecast_loop import connect

        keep = center_feed.keep_time()
        with connect(uri, read_only=True) as db:
            rows = forecast_store.PostgresRows(db, center)
            copy = forecast_store.for_page(setting, rows.read, now, keep, center)
    return {
        "levels": levels(copy, ski_day),
        "zones_on_map": zones_on_map(copy),
        "ended": ended(copy),
    }
