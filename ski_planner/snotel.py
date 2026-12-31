"""New water at the SNOTEL stations, for the score (section 4.1.2).

One request holds all stations. The times of the service are Pacific standard
time all year, with no daylight time.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import urlencode

from . import facts, skiday
from .fetch import Fetcher, SourceError
from .register import Station

HOST = "wcc.sc.egov.usda.gov"
SOURCE = "USDA SNOTEL"
STATION_TIME = timezone(timedelta(hours=-8))
IN_MM, IN_CM = 25.4, 2.54

# A station can miss an hour. The last value of the 3 hours before 07:00 still
# describes the day. An older one does not.
READING_MAX_GAP = timedelta(hours=3)
DAYS_BACK = 3

# Limits against a broken sensor, in inches. More than any station has had.
ELEMENTS = {
    "WTEQ": (facts.STATION_WATER, "mm", IN_MM, (0.0, 150.0)),
    "SNWD": (facts.STATION_DEPTH, "cm", IN_CM, (0.0, 400.0)),
}


def source_key(station_id: str) -> str:
    return "snotel:" + station_id


def url(stations: Iterable[Station], now: datetime) -> str:
    local = now.astimezone(STATION_TIME)
    query = {
        "stationTriplets": ",".join(s.id for s in stations),
        "elements": ",".join(ELEMENTS),
        "duration": "HOURLY",
        "beginDate": (local - timedelta(days=DAYS_BACK + 1)).strftime("%Y-%m-%d 00:00"),
        "endDate": local.strftime("%Y-%m-%d %H:00"),
        "periodRef": "END",
    }
    return f"https://{HOST}/awdbRestApi/services/v1/data?" + urlencode(query, safe=",:")


def _marks(now: datetime) -> list[datetime]:
    last = skiday.last_complete_day(now)
    return [skiday.window(last - timedelta(days=n))[1] for n in range(DAYS_BACK + 1)]


def _values(element: dict, unit_limits: tuple[float, float]) -> dict[datetime, float]:
    out = {}
    for v in element["values"]:
        value = v.get("value")
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        if unit_limits[0] <= value <= unit_limits[1]:
            at = datetime.strptime(v["date"], "%Y-%m-%d %H:%M").replace(tzinfo=STATION_TIME)
            out[at.astimezone(UTC)] = float(value)
    return out


def parse(answer, stations: Iterable[Station], now: datetime) -> dict[str, list[facts.Fact]]:
    """For each station: the value at 07:00 of the last days, and the newest."""
    by_id = {s.id: s for s in stations}
    found: dict[str, list[facts.Fact]] = {i: [] for i in by_id}
    try:
        for block in answer:
            station = by_id.get(block["stationTriplet"])
            if station is None:
                continue
            for element in block["data"]:
                about = element["stationElement"]
                if about["elementCode"] not in ELEMENTS:
                    continue
                kind, unit, factor, limits = ELEMENTS[about["elementCode"]]
                if about["storedUnitCode"] != "in":
                    raise SourceError("unknown_unit")
                values = _values(element, limits)
                times = set()
                for mark in _marks(now):
                    near = [t for t in values if mark - READING_MAX_GAP < t <= mark]
                    if near:
                        times.add(max(near))
                if values and now - max(values) <= timedelta(days=1):
                    times.add(max(values))
                for at in sorted(times):
                    found[station.id].append(
                        facts.Fact(
                            kind=kind,
                            source_key=source_key(station.id),
                            value=round(values[at] * factor, 2),
                            unit=unit,
                            source=SOURCE,
                            link=station.link,
                            source_time=at,
                            read_at=now,
                            station_id=station.id,
                            detail={"stated_value": values[at], "stated_unit": "in"},
                        )
                    )
    except (KeyError, TypeError, ValueError, AttributeError):
        raise SourceError("unknown_format") from None
    return found


def read(
    fetcher: Fetcher, stations: Iterable[Station], now: datetime
) -> dict[str, list[facts.Fact]]:
    stations = list(stations)
    return parse(fetcher.get_json(url(stations, now)), stations, now)


def day_readings(readings: Iterable[facts.Fact], ski_day) -> tuple[facts.Fact, facts.Fact] | None:
    """The two readings that stand for the start and the end of a ski day. Each
    one has its own time, which can be before 07:00."""
    ends = []
    for mark in skiday.window(ski_day):
        near = [
            f
            for f in readings
            if f.kind == facts.STATION_WATER and mark - READING_MAX_GAP < f.source_time <= mark
        ]
        if not near:
            return None
        # The newest reading, and the newest read of it: a station can correct
        # a value later.
        ends.append(max(near, key=lambda f: (f.source_time, f.read_at)))
    return ends[0], ends[1]


def new_water(readings: Iterable[facts.Fact], ski_day) -> float | None:
    """The gain of water in the snow in the 24 hours of a ski day, in mm. A
    loss is melt or a sensor that settles, and counts as no new water."""
    pair = day_readings(readings, ski_day)
    return None if pair is None else max(0.0, round(pair[1].value - pair[0].value, 2))
