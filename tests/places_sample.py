"""Made-up weather for the example places, and the two sample files.

    python3 tests/places_sample.py

writes examples/places.sample.json and examples/place-drives.sample.json again.
No value in them is a forecast. A test compares the files with this code.
"""

import json
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import parse_qs, urlsplit

from fakes import ROOT, FakeFetcher

from ski_planner import (
    open_meteo,
    place_page,
    place_past,
    place_weather,
    places,
    register,
    rules,
    snotel,
)
from ski_planner.web.api import Start

NOW = datetime(2026, 12, 30, 21, 37, tzinfo=UTC)  # 13:37 in the mountains
DAY = date(2027, 1, 1)
RUN = datetime(2026, 12, 30, 12, tzinfo=UTC)
FIRST = datetime(2026, 12, 26, tzinfo=UTC)
EXAMPLE = ROOT / "ski_planner" / "places.example.json"
if not EXAMPLE.is_file():  # in the image
    EXAMPLE = places.Path(places.__file__).with_name("places.example.json")
MODELS = {m.name: m for m in open_meteo.MODELS}
NO_FREEZING_LEVEL = (
    "ecmwf_ifs",
    "gem_hrdps_continental",
    "gem_global",
    "ukmo_global_deterministic_10km",
)
UNITS = {
    "time": "unixtime",
    "precipitation": "mm",
    "temperature_2m": "°C",
    "wind_speed_10m": "km/h",
    "wind_gusts_10m": "km/h",
    "freezing_level_height": "m",
    **{f"wind_speed_{p}hPa": "km/h" for p in place_weather.LEVELS},
    **{f"geopotential_height_{p}hPa": "m" for p in place_weather.LEVELS},
}


def values(name: str, place: int, hour: int) -> dict[str, float]:
    """Whole-number patterns, so that each computer makes the same file."""
    who = list(MODELS).index(name)
    storm = max(0, 12 - abs(hour % 60 - 30))  # one storm in each 60 hours
    day = abs(hour % 24 - 12)
    return {
        "precipitation": storm * (4 + who + place) / 40,
        "temperature_2m": -4 + (12 - day) / 3 - storm / 4 + who / 5 - place / 2,
        "wind_speed_10m": 10 + storm * 2 + who + place,
        "wind_gusts_10m": 18 + storm * 4 + who * 2 + place,
        "freezing_level_height": 900 + (12 - day) * 40 - storm * 20 + who * 30,
        "wind_speed_850hPa": 20 + storm * 3 + who,
        "wind_speed_700hPa": 40 + storm * 4 + who * 2,
        "wind_speed_500hPa": 70 + storm * 5 + who * 2,
        "geopotential_height_850hPa": 1400 + who,
        "geopotential_height_700hPa": 2900 + who,
        "geopotential_height_500hPa": 5400 + who,
    }


def forecast(name: str, count: int, change=lambda place, hour, row: row) -> list[dict]:
    """The shape that Open-Meteo gave for each model on 2026-12-31: a value that
    a model does not have is a column of nulls with the unit "undefined"."""
    total = (place_weather.FORECAST_DAYS + place_weather.PAST_DAYS) * 24
    times = [int((FIRST + timedelta(hours=h)).timestamp()) for h in range(total)]
    last = int((RUN + MODELS[name].length).timestamp())
    missing = {"freezing_level_height"} if name in NO_FREEZING_LEVEL else set()
    if name == "ecmwf_ifs":
        missing |= {k for k in UNITS if "hPa" in k}
    out = []
    for place in range(count):
        rows = [change(place, h, values(name, place, h)) for h in range(total)]
        columns = {
            k: [
                None if k in missing or t > last else r[k] for t, r in zip(times, rows, strict=True)
            ]
            for k in place_weather.HOURLY
        }
        given = {k: "undefined" if k in missing else u for k, u in UNITS.items()}
        out.append({"hourly_units": given, "hourly": {"time": times, **columns}})
    return out


def past(count: int, change=lambda place, hour, row: row) -> list[dict]:
    """The hours of the past days: whole dates in UTC, and today is the last one."""
    first = datetime.combine(NOW.date(), time(), UTC) - timedelta(days=place_past.PAST_DAYS)
    hours = range((place_past.PAST_DAYS + 1) * 24)
    out = []
    for place in range(count):
        rows = [change(place, h, values(place_past.MODEL.name, place, h)) for h in hours]
        times = [int((first + timedelta(hours=h)).timestamp()) for h in hours]
        columns = {k: [r[k] for r in rows] for k in place_past.HOURLY}
        given = {k: UNITS[k] for k in ("time", *place_past.HOURLY)}
        out.append({"hourly_units": given, "hourly": {"time": times, **columns}})
    return out


def meta(name: str) -> dict:
    end = RUN + MODELS[name].length + timedelta(hours=1)
    return {
        "last_run_initialisation_time": int(RUN.timestamp()),
        "data_end_time": int(end.timestamp()),
    }


def stations(url: str) -> list[dict]:
    """Water in inches, a tenth more for each three hours."""
    wanted = parse_qs(urlsplit(url).query)["stationTriplets"][0].split(",")
    begin = datetime(2026, 12, 26)
    rows = [
        {"date": (begin + timedelta(hours=h)).strftime("%Y-%m-%d %H:%M"), "value": 10 + h // 3 / 10}
        for h in range(110)
    ]
    element = {"stationElement": {"elementCode": "WTEQ", "storedUnitCode": "in"}, "values": rows}
    return [{"stationTriplet": s, "data": [element]} for s in wanted]


def is_past(url: str) -> bool:
    return f"past_days={place_past.PAST_DAYS}&" in url


def answers(url: str):
    parts = urlsplit(url)
    if parts.hostname == snotel.HOST:
        return stations(url)
    if parts.path.startswith("/data/"):
        folder = parts.path.split("/")[2]
        return meta(next(m.name for m in open_meteo.MODELS if m.run_file == folder))
    query = parse_qs(parts.query)
    count = len(query["latitude"][0].split(","))
    if is_past(url):
        return past(count)
    return forecast(query["models"][0], count)


class FakeRouter:
    """Minutes from a list, and it notes what it was asked."""

    depart = time(6, 0)

    def __init__(self, minutes):
        self.minutes, self.asked = dict(minutes), []

    def drive(self, start, end, day, closures):
        self.asked.append((start, end, day, tuple(closures)))
        value = self.minutes[end]
        if isinstance(value, Exception):
            raise value
        return value, None


def data(answer=answers) -> dict:
    listed = places.load(EXAMPLE)
    fetcher = FakeFetcher(answer)
    forecasts = place_weather.read_forecasts(fetcher, listed, NOW)
    before = place_past.Past()
    before.update(fetcher, listed, NOW)
    return place_weather.results(
        listed, forecasts, place_weather.read_stations(fetcher, listed, NOW), NOW, before.rows
    )


def ends() -> list[tuple[float, float]]:
    """The three points where a car stops on DAY. Both routes on Mount St.
    Helens start at one parking lot in winter."""
    routes = [r for p in places.load(EXAMPLE) for r in p.routes]
    stops = [r.winter_access.parking or r.trailhead for r in routes]
    return list(dict.fromkeys((s.lat, s.lon) for s in stops if s is not None))


def drives() -> dict:
    heads = ends()
    router = FakeRouter(zip(heads, (160, 115, rules.NO_ROUTE), strict=True))
    starts = [Start(47.0, -122.0, 180), Start(46.0, -122.0, 120)]
    return place_page.drives(data(), DAY, starts, router, register.load().closures)


def marked(value: dict) -> dict:
    return {"sample": "Sample data. No value here is a real forecast or a real drive.", **value}


def lines(value, indent: str = "") -> str:
    """JSON with each short part on one line. With one line for each number the
    file is so long that GitHub shows no diff of it."""
    flat = json.dumps(value, ensure_ascii=False)
    numbers = isinstance(value, list) and not any(isinstance(v, dict | list | str) for v in value)
    if not isinstance(value, dict | list) or numbers or len(flat) <= 110:
        return flat
    inside = indent + " "
    if isinstance(value, dict):
        rows = [f"{json.dumps(k)}: {lines(v, inside)}" for k, v in value.items()]
        return "{\n" + ",\n".join(inside + r for r in rows) + "\n" + indent + "}"
    return "[\n" + ",\n".join(inside + lines(v, inside) for v in value) + "\n" + indent + "]"


def text(value: dict) -> str:
    return lines(marked(value)) + "\n"


FILES = {"places.sample.json": data, "place-drives.sample.json": drives}

if __name__ == "__main__":
    for file, make in FILES.items():
        (ROOT / "examples" / file).write_text(text(make()), encoding="utf-8")
