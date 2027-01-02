"""The past 21 days of the backcountry places: new snow, the warmest hour and the strongest
gust of each date. From one weather model, and no measurement. docs/places.md.

One request a day has all places. A place that is new in the list is asked for alone.
"""

import logging
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from . import open_meteo, poc, skiday, snow, units
from .fetch import SourceError
from .places import Place, Point

log = logging.getLogger(__name__)

DAYS = 21
# In the evening it is the next date in UTC already, so one more.
PAST_DAYS = DAYS + 1
# After a failed read. A read of all places is about 100 calls at the weather service.
RETRY = timedelta(hours=1)
HOURLY = ("precipitation", "temperature_2m", "wind_gusts_10m")
# It had each hour of 22 days on 2027-01-01, also the gusts. The short models have holes.
MODEL = next(m for m in open_meteo.MODELS if m.name == "ecmwf_ifs")

Hours = Mapping[datetime, tuple[float | None, float | None]]


def url(points: Sequence[Point]) -> str:
    """One request for all points. They are rounded, and no name goes with them."""
    query = {
        "latitude": ",".join(str(p.lat) for p in points),
        "longitude": ",".join(str(p.lon) for p in points),
        "elevation": ",".join(str(p.middle_m) for p in points),
        "hourly": ",".join(HOURLY),
        "models": MODEL.name,
        "forecast_days": 1,
        "past_days": PAST_DAYS,
        "timezone": "UTC",
        "timeformat": "unixtime",
    }
    return f"https://{open_meteo.HOST}/v1/forecast?" + urlencode(query, safe=",")


def dates(now: datetime) -> list[date]:
    """The dates that are over, the oldest one first."""
    today = skiday.local_date(now)
    return [today - timedelta(days=n) for n in range(DAYS, 0, -1)]


def _gusts(answer: Mapping) -> list[float | None]:
    hourly = answer["hourly"]
    if answer["hourly_units"].get("wind_gusts_10m") != "km/h":
        return [None] * len(hourly["time"])
    return [open_meteo._in(v, open_meteo.WIND_KMH) for v in hourly["wind_gusts_10m"]]


def _day(day: date, hours: Hours, gusts: Mapping[datetime, float | None]) -> dict:
    """One missing hour gives null, and never a smaller number."""
    window = skiday.whole_date(day)
    ends = snow.hours_of(*window)
    total = snow.window_snow(hours, *window)
    warm = [hours.get(at, (None, None))[1] for at in ends]
    strong = [gusts.get(at) for at in ends]
    return {
        "date": day.isoformat(),
        "snow_in": None if total is None else float(units.snow_in(total[1])),
        "high_f": None if None in warm else units.fahrenheit(max(warm)),
        "gust_mph": None if None in strong else units.mph(max(strong)),
    }


def read(fetcher, points: Sequence[Point], now: datetime) -> dict[Point, dict]:
    answer = fetcher.get_json(url(points))
    try:
        rows = answer if isinstance(answer, list) else [answer]
        if len(rows) != len(points):
            raise SourceError("wrong_number_of_places")
        out = {}
        for point, row in zip(points, rows, strict=True):
            hours = open_meteo.parse_hours(row)
            gusts = dict(zip(hours, _gusts(row), strict=True))
            out[point] = {
                "read_at": poc._time(now),
                "model": MODEL.name,
                "days": [_day(day, hours, gusts) for day in dates(now)],
            }
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        raise SourceError("unknown_format") from None
    if all(d["snow_in"] is None for row in out.values() for d in row["days"]):
        raise SourceError("no_values")
    return out


class Past:
    """The newest answer for each point, in memory. After a start it is asked for again."""

    def __init__(self):
        self.rows: dict[Point, dict] = {}
        self._read_on: dict[Point, date] = {}
        self._failed_at: datetime | None = None

    def wanted(self, listed: Sequence[Place], now: datetime) -> list[Point]:
        """The points with no answer of today. None of them for an hour after a failed read."""
        if self._failed_at is not None and now - self._failed_at < RETRY:
            return []
        today, points = skiday.local_date(now), dict.fromkeys(x.asked for x in listed)
        # A point that left the list and came back has a date, and no row.
        return [p for p in points if p not in self.rows or self._read_on.get(p) != today]

    def update(self, fetcher, listed: Sequence[Place], now: datetime) -> None:
        """After a failed read the rows of an earlier day stay. They have their dates."""
        points = {place.asked for place in listed}
        self.rows = {p: row for p, row in self.rows.items() if p in points}
        wanted = self.wanted(listed, now)
        if not wanted:
            return
        self._failed_at = now  # until the answer is there, so a fault of any kind counts
        try:
            found = read(fetcher, wanted, now)
        except SourceError as e:
            log.warning("places, the past days: %s", e)
            return
        self._failed_at = None
        self.rows |= found
        self._read_on |= dict.fromkeys(found, skiday.local_date(now))
