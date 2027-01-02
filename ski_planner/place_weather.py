"""The weather of the backcountry places (Design Doc, section 4.1.3): new
snow, wind, temperature and freezing level, how far the weather centers are
apart, and the last days.

Weather only. Nothing here speaks about avalanche danger, orders the places by
weather, or asks an avalanche center. docs/places.md describes the file.

The votes, the time of a run, the snow of a window and the rounding are those of
the resorts: open_meteo.py, snow.py, rules.py, snotel.py and units.py.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from statistics import median
from time import sleep
from urllib.parse import urlencode

from . import open_meteo, place_past, places, poc, rules, skiday, snotel, snow, units
from .fetch import SourceError
from .open_meteo import Model, Run
from .places import Place, PlaceError, Route

log = logging.getLogger(__name__)

SCHEMA = 1
FILE = "places.json"
DAYS = poc.DAYS
RECENT_DAYS = 3
FIVE_DAYS = 5
FRESH_DAYS = 3  # the chosen date and the two before it
HOURS = 72

# A model has a new run every 6 hours, and the next read can be just before it.
MIN_INTERVAL = timedelta(hours=3)

# The run of GEM Global ends after 10 days, and open_meteo.run_time needs to see
# that end. The 72 hours of the last days can start 4 dates ago in UTC.
FORECAST_DAYS = 11
PAST_DAYS = 4
# Open-Meteo counts the calls of a minute. The resorts have asked just before.
PAUSE = timedelta(seconds=61)

# The hours of a day outside (section 4.1.3, rule 7).
OUT_FROM, OUT_UNTIL = time(7, 0), time(17, 0)

# The wind at the height of the place is between two of these pressure levels:
# about 5,000, 10,000 and 18,000 feet.
LEVELS = (850, 700, 500)
LEVEL_M = (0.0, 7000.0)
FREEZING_M = (0.0, 7000.0)
# Eleven values. Open-Meteo counts a request with more than ten as more calls: 1.1 here.
HOURLY = (
    "precipitation",
    "temperature_2m",
    "wind_speed_10m",
    "freezing_level_height",
    *(f"wind_speed_{p}hPa" for p in LEVELS),
    *(f"geopotential_height_{p}hPa" for p in LEVELS),
    "wind_gusts_10m",
)
HEIGHT_STEP_FT = 100  # no exact number for a height from a model

NO_CALL = "No call. Read the official forecast."
NOTICE = (
    "The numbers are weather only. They say nothing about avalanche danger.",
    "Read the official avalanche forecast before each trip. Each place says if there is one.",
    "The places are in the order of their names. The order says nothing about where to go.",
    "The notes on a route are from its linked sources. No list of hazards is complete.",
)
FORECAST_TEXT = {
    places.PUBLISHED: "Read the official forecast of the {}.",
    places.NONE: "No avalanche center publishes a forecast for this place. "
    "That does not mean less danger.",
    places.NOT_KNOWN: "We do not know if an avalanche center publishes a forecast for this place.",
}

# For each hour: water in mm, temperature in C, wind at 10 m in km/h, and then
# the freezing level in m, the wind at the height of the place and the gusts at 10 m in km/h.
Hours = Mapping[datetime, tuple[float | None, ...]]
TEMPERATURE, WIND, FREEZING, WIND_ALOFT, GUST = 1, 2, 3, 4, 5


@dataclass(frozen=True)
class Series:
    """What one model says about one place."""

    model: Model
    run: Run
    hours: Hours

    def reaches(self, end: datetime, now: datetime) -> bool:
        """The same two limits as for a vote on a resort."""
        source_time, _ = self.run.of(end)
        in_reach = end <= source_time + self.model.horizon
        return in_reach and now - source_time <= open_meteo.RUN_MAX_AGE


# --- the read -----------------------------------------------------------------


def forecast_url(model: Model, listed: Sequence[Place]) -> str:
    """One request for all places. It carries rounded points and no name."""
    points = [p.asked for p in listed]
    query = {
        "latitude": ",".join(str(p.lat) for p in points),
        "longitude": ",".join(str(p.lon) for p in points),
        "elevation": ",".join(str(p.middle_m) for p in points),
        "hourly": ",".join(HOURLY),
        "models": model.name,
        "forecast_days": FORECAST_DAYS,
        "past_days": PAST_DAYS,
        "timezone": "UTC",
        "timeformat": "unixtime",
    }
    return f"https://{open_meteo.HOST}/v1/forecast?" + urlencode(query, safe=",")


def wind_at(height_m: float, levels: Sequence[tuple[float | None, float | None]]) -> float | None:
    """The wind at a height, on a straight line between two pressure levels,
    each a pair of height and wind. Below the lowest level its own wind counts.
    Above the highest one nobody knows."""
    if any(h is None or w is None for h, w in levels):
        return None
    ordered = sorted(levels)
    if height_m <= ordered[0][0]:
        return ordered[0][1]
    for (low, below), (high, above) in pairwise(ordered):
        if height_m <= high:
            return below + (above - below) * (height_m - low) / (high - low)
    return None


def parse_hours(answer: Mapping, place: Place) -> Hours:
    base = open_meteo.parse_hours(answer)
    given, hourly = answer["hourly_units"], answer["hourly"]

    def column(name: str, unit: str, limits: tuple[float, float]) -> list[float | None]:
        # A model without this value gives the unit "undefined".
        if name not in hourly or given.get(name) != unit:
            return [None] * len(hourly["time"])
        return [open_meteo._in(v, limits) for v in hourly[name]]

    freezing = column("freezing_level_height", "m", FREEZING_M)
    pairs = [
        zip(
            column(f"geopotential_height_{p}hPa", "m", LEVEL_M),
            column(f"wind_speed_{p}hPa", "km/h", open_meteo.WIND_KMH),
            strict=True,
        )
        for p in LEVELS
    ]
    aloft = [wind_at(place.height_m, levels) for levels in zip(*pairs, strict=True)]
    gusts = column("wind_gusts_10m", "km/h", open_meteo.WIND_KMH)
    return {
        at: (*row, level, wind, gust)
        for (at, row), level, wind, gust in zip(base.items(), freezing, aloft, gusts, strict=True)
    }


def read_model(fetcher, model: Model, listed: Sequence[Place], now: datetime) -> dict[str, Series]:
    try:
        meta = fetcher.get_json(open_meteo.run_url(model))
    except SourceError:
        meta = None
    answer = fetcher.get_json(forecast_url(model, listed))
    try:
        rows = answer if isinstance(answer, list) else [answer]
        if len(rows) != len(listed):
            raise SourceError("wrong_number_of_places")
        hours = [parse_hours(row, place) for row, place in zip(rows, listed, strict=True)]
        filled = [t for h in hours for t, v in h.items() if v[0] is not None and v[1] is not None]
        if not filled:
            raise SourceError("no_values")
        run = open_meteo.run_time(model, meta, max(filled), max(hours[0]), now)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        raise SourceError("unknown_format") from None
    if now - run.start > open_meteo.RUN_MAX_AGE:
        raise SourceError("old_run")
    return {place.id: Series(model, run, h) for place, h in zip(listed, hours, strict=True)}


def read_forecasts(fetcher, listed: Sequence[Place], now: datetime) -> dict[str, list[Series]]:
    """For each place, the series in the order of choice of open_meteo.MODELS."""
    found: dict[str, list[Series]] = {p.id: [] for p in listed}
    for model in open_meteo.MODELS:
        if model.center not in rules.CENTERS:
            continue
        try:
            for place_id, series in read_model(fetcher, model, listed, now).items():
                found[place_id].append(series)
        except SourceError as e:
            log.warning("places, source %s: %s", model.source_key, e)
    return found


def read_stations(fetcher, listed: Sequence[Place], now: datetime) -> dict[str, dict[date, float]]:
    """For each station: the new snow in cm of the last days, from its water."""
    stations = {p.station.id: p.station for p in listed if p.station is not None}
    if not stations:
        return {}
    try:
        found = snotel.read(fetcher, stations.values(), now)
    except SourceError as e:
        log.warning("places, source snotel: %s", e)
        return {}
    return {
        station: {
            day: water * snow.SNOW_CM_PER_MM
            for day in recent_days(now)
            if (water := snotel.new_water(readings, day)) is not None
        }
        for station, readings in found.items()
    }


# --- the numbers --------------------------------------------------------------


def recent_days(now: datetime) -> list[date]:
    """The last ski days whose 24 hours are over, the oldest one first."""
    last = skiday.last_complete_day(now)
    return [last - timedelta(days=n) for n in reversed(range(RECENT_DAYS))]


def hours_outside(day: date) -> tuple[datetime, datetime]:
    begin, end = (
        datetime.combine(day, t, skiday.MOUNTAIN_TIME).astimezone(skiday.UTC)
        for t in (OUT_FROM, OUT_UNTIL)
    )
    return begin, end


def _snow_cm(hours: Hours, begin: datetime, end: datetime) -> float | None:
    total = snow.window_snow(hours, begin, end)
    return None if total is None else total[1]


def _mean_temperature(hours: Hours, begin: datetime, end: datetime) -> float | None:
    return snow.window_weather(hours, begin, end)[0]


def _of(column: int, choose: Callable) -> Callable[[Hours, datetime, datetime], float | None]:
    """The lowest or the highest hour of a window. One missing hour gives None."""

    def value(hours: Hours, begin: datetime, end: datetime) -> float | None:
        values = [hours[at][column] if at in hours else None for at in snow.hours_of(begin, end)]
        return None if None in values else choose(values)

    return value


def _height_ft(meters: float) -> int:
    return units.feet(meters, HEIGHT_STEP_FT)


MEASURES = {
    "temp_low_f": (_of(TEMPERATURE, min), units.fahrenheit),
    "temp_high_f": (_of(TEMPERATURE, max), units.fahrenheit),
    "wind_mph": (_of(WIND, max), units.mph),
    "wind_at_height_mph": (_of(WIND_ALOFT, max), units.mph),
    "freezing_level_low_ft": (_of(FREEZING, min), _height_ft),
    "freezing_level_high_ft": (_of(FREEZING, max), _height_ft),
}


def each_center(
    found: Sequence[Series], begin: datetime, end: datetime, now: datetime, value: Callable
) -> dict[str, tuple[float, Series]]:
    """One value for each center: its first model that has the whole window."""
    out: dict[str, tuple[float, Series]] = {}
    for series in found:
        if series.model.center in out or not series.reaches(end, now):
            continue
        given = value(series.hours, begin, end)
        if given is not None:
            out[series.model.center] = (given, series)
    return out


def spread(values: Sequence[float], convert: Callable) -> dict | None:
    """The middle of the centers, the lowest and the highest one, and how many."""
    if not values:
        return None
    return {
        "median": convert(median(values)),
        "low": convert(min(values)),
        "high": convert(max(values)),
        "centers": len(values),
    }


def snow_spread(centimeters: Sequence[float]) -> dict | None:
    """As on the resort page: round each vote once, then take the middle."""
    votes = [units.snow_in(v) for v in centimeters]
    if not votes:
        return None
    return {
        "median": float(rules.median_in(votes)),
        "low": float(min(votes)),
        "high": float(max(votes)),
        "centers": len(votes),
    }


def window(found: Sequence[Series], begin: datetime, end: datetime, now: datetime) -> dict:
    snows = each_center(found, begin, end, now, _snow_cm)
    out = {
        "from": poc._time(begin),
        "to": poc._time(end),
        "snow_in": snow_spread([v for v, _ in snows.values()]),
    }
    for name, (value, convert) in MEASURES.items():
        given = each_center(found, begin, end, now, value)
        out[name] = spread([v for v, _ in given.values()], convert)
    return out


def votes(found: Sequence[Series], begin: datetime, end: datetime, now: datetime) -> dict:
    """The new snow of each center, with its model and the time of its run."""
    given = each_center(found, begin, end, now, _snow_cm)
    out: dict[str, dict | None] = dict.fromkeys(rules.CENTERS)
    for center, (value, series) in given.items():
        source_time, basis = series.run.of(end)
        out[center] = {
            "snow_in": float(units.snow_in(value)),
            "model": series.model.name,
            "source_time": poc._time(source_time),
            "source_time_basis": basis,
        }
    return out


def whole_date(found: Sequence[Series], day: date, now: datetime) -> dict:
    """One date from midnight to midnight: what each forecast says, and the fresh snow up to
    its end. Each forecast adds its own three dates, and then the middle counts."""
    begin, end = skiday.whole_date(day)
    first, _ = skiday.whole_date(day - timedelta(days=FRESH_DAYS - 1))
    fresh = each_center(found, first, end, now, _snow_cm)
    forecasts: dict[str, dict | None] = dict.fromkeys(rules.CENTERS)
    for center, (centimeters, series) in each_center(found, begin, end, now, _snow_cm).items():
        # All numbers of a center are from one model.
        forecasts[center] = {
            "snow_in": float(units.snow_in(centimeters)),
            "high_f": units.fahrenheit(_of(TEMPERATURE, max)(series.hours, begin, end)),
            "low_f": units.fahrenheit(_of(TEMPERATURE, min)(series.hours, begin, end)),
            "gust_mph": units.mph(_of(GUST, max)(series.hours, begin, end)),
            "model": series.model.name,
        }
    return {
        "date": day.isoformat(),
        "fresh_snow_in": snow_spread([v for v, _ in fresh.values()]),
        "forecasts": forecasts,
    }


def by_hour(found: Sequence[Series], now: datetime) -> dict | None:
    """The next hours, from one model of each center that has all of them. A
    center that ends in the middle would make a step that is no weather."""
    begin = now.replace(minute=0, second=0, microsecond=0)
    end = begin + timedelta(hours=HOURS)
    chosen = [s for _, s in each_center(found, begin, end, now, _snow_cm).values()]
    if not chosen:
        return None
    ends = snow.hours_of(begin, end)

    def middle(column: int, convert: Callable) -> list:
        rows = ([s.hours[at][column] for s in chosen] for at in ends)
        known = ([v for v in row if v is not None] for row in rows)
        return [convert(median(row)) if row else None for row in known]

    totals = [[_snow_cm(s.hours, begin, at) for s in chosen] for at in ends]
    return {
        "from": poc._time(begin),
        "hours": HOURS,
        "centers": len(chosen),
        "snow_sum_in": [snow_spread(row)["median"] for row in totals],
        "temp_f": middle(TEMPERATURE, units.fahrenheit),
        "wind_mph": middle(WIND, units.mph),
        "wind_at_height_mph": middle(WIND_ALOFT, units.mph),
        "freezing_level_ft": middle(FREEZING, _height_ft),
    }


def recent(found: Sequence[Series], station: Mapping[date, float] | None, now: datetime) -> dict:
    """The last days. The models give these hours too, so only the value of the
    station is measured."""
    days = recent_days(now)
    windows = [skiday.window(d) for d in days]
    first, last = (
        each_center(found, *w, now, _mean_temperature) for w in (windows[0], windows[-1])
    )
    change = [last[c][0] - first[c][0] for c in rules.CENTERS if c in first and c in last]
    known = station or {}
    return {
        "days": [
            {
                "date": day.isoformat(),
                "station_snow_in": float(units.snow_in(known[day])) if day in known else None,
                **window(found, *w, now),
            }
            for day, w in zip(days, windows, strict=True)
        ],
        "all": window(found, windows[0][0], windows[-1][1], now),
        "temp_change_f": spread(change, units.fahrenheit_change),
    }


def _day(found: Sequence[Series], day: date, now: datetime) -> dict:
    before = skiday.window(day)
    return {
        "date": day.isoformat(),
        "before": {**window(found, *before, now), "votes": votes(found, *before, now)},
        "outside": window(found, *hours_outside(day), now),
    }


TERRAIN_TEXT = {
    "simple": "Simple terrain",
    "challenging": "Challenging terrain",
    "complex": "Complex terrain",
}
TERRAIN_FROM_TEXT = {
    "published": "published",
    "our_reading": "our reading of the sources, not checked",
}


def _climb(route: Route) -> dict | None:
    """The measured one first. None when nobody knows."""
    for feet, origin in (
        (route.climb_measured_ft, "measured"),
        (route.climb_published_ft, "published"),
    ):
        if feet is not None:
            return {"ft": feet, "from": origin}
    return None


def _terrain_class(given: places.TerrainClass | None) -> dict | None:
    if given is None:
        return None
    text = f"{TERRAIN_TEXT[given.name]} ({TERRAIN_FROM_TEXT[given.from_]})"
    return {"class": given.name, "from": given.from_, "text": text}


def _route(route: Route) -> dict:
    """The route as the list gives it. Nothing here is looked up or guessed."""
    access = route.winter_access
    return {
        "id": route.id,
        "name": route.name,
        "trailhead": None if route.trailhead is None else asdict(route.trailhead),
        "winter_access": {
            "plowed": access.plowed,
            "text": access.text,
            "closures": [
                {"name": c.name, "from": c.from_, "until": c.until, "url": c.source}
                for c in access.closures
            ],
            "parking": None if access.parking is None else asdict(access.parking),
        },
        "elevation_bands": [asdict(b) for b in route.elevation_bands],
        "aspects": list(route.aspects),
        "hazards": list(route.hazards),
        **{k: getattr(route, k) for k in places.DETAILS},
        "climb": _climb(route),
        "miles_up": None if route.miles_up is None else round(route.miles_up, 1),
        "terrain_class": _terrain_class(route.terrain_class),
        "sources_disagree": list(route.sources_disagree),
        "source_confidence": route.source_confidence,
        "sources": [{**asdict(s), "read_on": s.read_on.isoformat()} for s in route.sources],
        "sources_not_opened": sum(not s.opened for s in route.sources),
    }


# The fields of a place in the file that the list gives, and no source changes.
LISTED = ("id", "name", "lat", "lon", "height_ft", "routes", "avalanche_center")
LISTED += ("avalanche_forecast",)


def as_listed(place: Place) -> dict:
    center = place.center
    return {
        "id": place.id,
        "name": place.name,
        "lat": place.lat,
        "lon": place.lon,
        "height_ft": place.height_ft,
        "routes": [_route(r) for r in place.routes],
        "avalanche_center": None if center is None else {"name": center.name, "url": center.url},
        "avalanche_forecast": place.forecast,
    }


def _place(
    place: Place,
    found: Sequence[Series],
    stations: Mapping,
    now: datetime,
    past: Mapping | None = None,
) -> dict:
    station, asked, center = place.station, place.asked, place.center
    listed = as_listed(place)
    days = skiday.days_to_call(now)
    return {
        **{k: listed[k] for k in ("id", "name", "lat", "lon", "height_ft")},
        "area": place.area,  # not in LISTED: the zones of a place do not depend on it
        "forecast_height_ft": units.feet(asked.middle_m),
        "routes": listed["routes"],
        "avalanche_center": listed["avalanche_center"],
        "avalanche_forecast": listed["avalanche_forecast"],
        "avalanche_text": FORECAST_TEXT[place.forecast].format(center and center.name),
        "station": None if station is None else {"name": station.name, "url": station.link},
        "model_urls": {s.model.name: open_meteo.link(s.model, asked) for s in found},
        "recent": recent(found, stations.get(station.id) if station else None, now),
        "days": [_day(found, d, now) for d in days[:DAYS]],
        "five_days": [whole_date(found, d, now) for d in days[:FIVE_DAYS]],
        "past": past,
        "hourly": by_hour(found, now),
    }


def results(
    listed: Sequence[Place],
    forecasts: Mapping,
    stations: Mapping,
    now: datetime,
    past: Mapping[places.Point, Mapping] | None = None,
) -> dict:
    known = past or {}
    return {
        "schema": SCHEMA,
        "kind": "weather_only",
        "call": NO_CALL,
        "notice": list(NOTICE),
        "run_at": poc._time(now),
        "source": open_meteo.SOURCE,
        "places": [_place(p, forecasts[p.id], stations, now, known.get(p.asked)) for p in listed],
    }


# --- the step of the collector ------------------------------------------------


class Newest:
    """Writes places.json, eight times a day at most, or when the list changed.
    It never raises: the resorts do not wait for the places."""

    def __init__(
        self,
        wait: Callable[[float], object] = sleep,
        extra: Callable[[Sequence[Place], Mapping, datetime], Mapping] | None = None,
    ):
        """extra makes more parts of the file from the same read (place_votes.py)."""
        self.wait, self.extra = wait, extra
        self.read_at: datetime | None = None
        self.listed: tuple[Place, ...] | None = None
        self.past = place_past.Past()

    def _more(self, listed: Sequence[Place], forecasts: Mapping, now: datetime) -> Mapping:
        try:
            return self.extra(listed, forecasts, now) if self.extra else {}
        except Exception as e:  # the weather of the places does not wait for it
            log.error("the votes of the places stopped: %s", type(e).__name__)
            return {}

    def _past(self, fetcher, listed: Sequence[Place], now: datetime) -> Mapping:
        """One request a day, in a minute of its own. The forecast does not depend on it."""
        try:
            if self.past.wanted(listed, now) and not self.wait(PAUSE.total_seconds()):
                self.past.update(fetcher, listed, now)
        except Exception as e:
            log.error("the past days of the places stopped: %s", type(e).__name__)
        return self.past.rows

    def update(self, fetcher, file: Path | None, folder: Path, now: datetime) -> str:
        """What happened, as a short code with no name of a place."""
        try:
            if file is None:
                # A list that is off leaves no places behind.
                (folder / FILE).unlink(missing_ok=True)
                return "off"
            listed = places.load(file)
            new = self.read_at is None or now - self.read_at >= MIN_INTERVAL
            if not new and listed == self.listed:
                return "kept"
            if self.wait(PAUSE.total_seconds()):
                return "stopped"
            forecasts = read_forecasts(fetcher, listed, now)
            if not any(forecasts.values()):
                # The old file stays and tells its age. The next run asks again.
                return "no_forecast"
            stations = read_stations(fetcher, listed, now)
            past = self._past(fetcher, listed, now)
            data = results(listed, forecasts, stations, now, past)
            poc.write(folder, {**data, **self._more(listed, forecasts, now)}, FILE)
        except PlaceError as e:
            log.error("the list of places: %s", e)
            return "list_refused"
        except Exception as e:
            log.error("the places stopped: %s", type(e).__name__)
            return "failed"
        self.read_at, self.listed = now, listed
        return "written"
