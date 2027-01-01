"""The 24 hours of a ski day (Design Doc, section 4.1.2). Pure functions.

A ski day is a date in the time zone of the mountains. Its snow is the snow of
the 24 hours that end at 07:00 on that date. The window is always 24 real
hours, so it starts at 06:00 or 08:00 on the two days when the clock changes.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# All 18 resorts are in this time zone.
MOUNTAIN_TIME = ZoneInfo("America/Los_Angeles")

WINDOW_END = time(7, 0)  # section 4.1.2
WINDOW_LENGTH = timedelta(hours=24)  # section 4.1.2
DAYS_SHOWN = 10  # section 4.1.2, the table of horizons

# The score judges the call that a group had in the evening before the trip.
# The design does not name the hour. A later call has already seen the snow.
SCORED_CALL_BEFORE = time(20, 0)


def window(ski_day: date) -> tuple[datetime, datetime]:
    """Start and end of the 24 hours, in UTC."""
    end = datetime.combine(ski_day, WINDOW_END, MOUNTAIN_TIME).astimezone(UTC)
    return end - WINDOW_LENGTH, end


def whole_date(day: date) -> tuple[datetime, datetime]:
    """From midnight to midnight in the mountains, in UTC. 23 or 25 hours on two days."""
    begin, end = (
        datetime.combine(d, time(), MOUNTAIN_TIME).astimezone(UTC)
        for d in (day, day + timedelta(days=1))
    )
    return begin, end


def local_date(at: datetime) -> date:
    return at.astimezone(MOUNTAIN_TIME).date()


def last_complete_day(now: datetime) -> date:
    """The newest ski day whose 24 hours are over."""
    today = local_date(now)
    return today if now >= window(today)[1] else today - timedelta(days=1)


def days_to_call(now: datetime) -> list[date]:
    """The ski days that still have snow to come, the next one first."""
    first = last_complete_day(now) + timedelta(days=1)
    return [first + timedelta(days=n) for n in range(DAYS_SHOWN)]


def scored_call_cutoff(ski_day: date) -> datetime:
    before = ski_day - timedelta(days=1)
    local = datetime.combine(before, SCORED_CALL_BEFORE, MOUNTAIN_TIME)
    return local.astimezone(UTC)
