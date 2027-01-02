"""The forecasts of the five votes and of NBM, from Open-Meteo (section 4.1.2).

One request for each model holds all resorts, so one model can fail alone.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlencode

from . import facts, skiday, snow
from .fetch import Fetcher, SourceError
from .register import ResortEntry
from .rules import RIVAL

HOST = "api.open-meteo.com"
SOURCE = "Open-Meteo"

# The oldest run that still counts. Each model has a new run every 6 or 12
# hours. Open-Meteo keeps the last run when a center stops, so an old run is a
# missing vote. Section 6 gives 24 hours for the alert on a stopped source.
RUN_MAX_AGE = timedelta(hours=24)
# The time from one run to the next. On 2026-12-30 the run files of five of the
# models gave 6 hours.
RUN_STEP = timedelta(hours=6)
FORECAST_DAYS = skiday.DAYS_SHOWN + 2
PAST_DAYS = 1

# Limits against a broken answer. The wettest hour on record is 305 mm.
WATER_MM = (0.0, 305.0)
TEMPERATURE_C = (-60.0, 50.0)
WIND_KMH = (0.0, 400.0)
HOURLY = "precipitation,temperature_2m,wind_speed_10m"
# For the day call only, and no part of a vote. The link of a vote does not name it.
GUSTS = "wind_gusts_10m"


@dataclass(frozen=True)
class Model:
    center: str
    name: str  # in the forecast API
    run_file: str  # in the files that give the time of the run
    horizon: timedelta  # section 4.1.2, or the length of the run
    length: timedelta  # of the longest run, to estimate a missing run time

    @property
    def source_key(self) -> str:
        return "open_meteo:" + self.name


def _model(center, name, run_file, horizon_h, length_h=None):
    return Model(
        center, name, run_file, timedelta(hours=horizon_h), timedelta(hours=length_h or horizon_h)
    )


# The order inside a center is the order of choice: the second model gives the
# vote for the days that the first one does not reach (section 4.1.2). ECMWF
# and GFS are longer than the 10 days shown, so they have their own length.
MODELS = (
    _model("ecmwf", "ecmwf_ifs", "ecmwf_ifs", 360),
    _model("noaa", "ncep_rrfs_conus", "ncep_rrfs_conus", 84),
    _model("noaa", "gfs_global", "ncep_gfs013", 384),
    _model("canada", "gem_hrdps_continental", "cmc_gem_hrdps", 48),
    _model("canada", "gem_global", "cmc_gem_gdps", 240),
    _model("dwd", "icon_global", "dwd_icon", 168, 180),
    _model("ukmo", "ukmo_global_deterministic_10km", "ukmo_global_deterministic_10km", 168),
    _model(RIVAL, "ncep_nbm_conus", "ncep_nbm_conus", 264),
)


def forecast_url(model: Model, resorts: tuple[ResortEntry, ...]) -> str:
    query = {
        "latitude": ",".join(str(r.lat) for r in resorts),
        "longitude": ",".join(str(r.lon) for r in resorts),
        "elevation": ",".join(str(r.middle_m) for r in resorts),
        "hourly": f"{HOURLY},{GUSTS}",
        "models": model.name,
        "forecast_days": FORECAST_DAYS,
        "past_days": PAST_DAYS,
        "timezone": "UTC",
        "timeformat": "unixtime",
    }
    return f"https://{HOST}/v1/forecast?" + urlencode(query, safe=",")


def run_url(model: Model) -> str:
    return f"https://{HOST}/data/{model.run_file}/static/meta.json"


def link(model: Model, resort: ResortEntry) -> str:
    query = {
        "latitude": resort.lat,
        "longitude": resort.lon,
        "elevation": resort.middle_m,
        "hourly": HOURLY,
        "models": model.name,
    }
    return "https://open-meteo.com/en/docs?" + urlencode(query, safe=",")


def _utc(seconds) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def _in(value, limits) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if limits[0] <= value <= limits[1] else None


def parse_hours(place: dict) -> dict[datetime, tuple[float | None, ...]]:
    """For each hour: water in mm, temperature in C, wind in km/h."""
    units, hourly = place["hourly_units"], place["hourly"]
    if units["precipitation"] != "mm" or units["temperature_2m"] != "°C":
        raise SourceError("unknown_unit")
    # The wind is no part of a vote, so a model without wind still votes.
    wind = hourly.get("wind_speed_10m")
    if wind is None or units.get("wind_speed_10m") != "km/h":
        wind = [None] * len(hourly["time"])
    columns = (hourly["time"], hourly["precipitation"], hourly["temperature_2m"], wind)
    return {
        _utc(at): (_in(p, WATER_MM), _in(c, TEMPERATURE_C), _in(w, WIND_KMH))
        for at, p, c, w in zip(*columns, strict=True)
    }


def parse_gusts(place: dict) -> dict[datetime, float | None]:
    """The gusts of each hour in km/h. They are no part of a vote, so a column that is missing
    or broken gives an empty answer, and the model still votes."""
    hourly = place["hourly"]
    gusts = hourly.get(GUSTS)
    is_good = isinstance(gusts, list) and len(gusts) == len(hourly["time"])
    if not is_good or place["hourly_units"].get(GUSTS) != "km/h":
        return {}
    return {_utc(at): _in(g, WIND_KMH) for at, g in zip(hourly["time"], gusts, strict=True)}


def strongest_gust(gusts: dict[datetime, float | None], day: date) -> float | None:
    """Of the whole date, as for the places. One missing hour gives None."""
    values = [gusts.get(at) for at in snow.hours_of(*skiday.whole_date(day))]
    return None if None in values else max(values)


@dataclass(frozen=True)
class Run:
    start: datetime
    basis: str
    end: datetime  # the first hour that the run does not reach

    def of(self, at: datetime) -> tuple[datetime, str]:
        """The time of the run that gave the value of this hour, and how we
        know it. After the end of a short run the values are from a run before."""
        if at < self.end:
            return self.start, self.basis
        return self.start - RUN_STEP, facts.RUN_BEFORE


def run_time(
    model: Model, meta: dict | None, last_hour: datetime, last_asked: datetime, now: datetime
) -> Run:
    """The newest run of the forecast.

    A forecast can go on after its newest run. The runs of ECMWF at 06 and 18
    UTC end after 144 hours, and Open-Meteo gives the later hours from the run
    before. So a fresh file is right also when it ends before the forecast.

    A file can also stop while the forecast goes on: on 2026-12-30 the file of
    GEM Global was from May. Such a file does not describe the forecast. The
    last hour minus the length of a run is then the time.
    """
    try:
        start, end = _utc(meta["last_run_initialisation_time"]), _utc(meta["data_end_time"])
        if end >= last_hour or now - start <= RUN_MAX_AGE:
            return Run(start, facts.STATED, end)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    if last_hour >= last_asked:
        # The forecast goes on after our request, so its end is not known.
        raise SourceError("run_time_not_known")
    return Run(last_hour - model.length, facts.ESTIMATED, last_hour + snow.HOUR)


def read(
    fetcher: Fetcher, model: Model, resorts: tuple[ResortEntry, ...], now: datetime
) -> list[facts.Fact]:
    try:
        meta = fetcher.get_json(run_url(model))
    except SourceError:
        meta = None
    answer = fetcher.get_json(forecast_url(model, resorts))
    try:
        places = answer if isinstance(answer, list) else [answer]
        if len(places) != len(resorts):
            raise SourceError("wrong_number_of_places")
        hours = [parse_hours(p) for p in places]
        gusts = [parse_gusts(p) for p in places]
        filled = [t for h in hours for t, (p, c, _) in h.items() if p is not None and c is not None]
        if not filled:
            raise SourceError("no_values")
        run = run_time(model, meta, max(filled), max(hours[0]), now)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        raise SourceError("unknown_format") from None
    if now - run.start > RUN_MAX_AGE:
        raise SourceError("old_run")

    out = []
    for resort, hourly, blows in zip(resorts, hours, gusts, strict=True):
        for day in skiday.days_to_call(now):
            begin, end = skiday.window(day)
            total = snow.window_snow(hourly, begin, end)
            source_time, basis = run.of(end)
            if total is None or end > source_time + model.horizon:
                continue
            if now - source_time > RUN_MAX_AGE:
                continue
            detail = {"water_mm": round(total[0], 2), "height_m": resort.middle_m}
            temperature, wind = snow.window_weather(hourly, begin, end)
            if temperature is not None:
                detail["temp_c"] = round(temperature, 1)
            if wind is not None:
                detail["wind_kmh"] = round(wind, 1)
            gust = strongest_gust(blows, day)
            if gust is not None and skiday.whole_date(day)[1] <= source_time + model.horizon:
                detail["gust_kmh"] = round(gust, 1)
            out.append(
                facts.Fact(
                    kind=facts.FORECAST_SNOW,
                    source_key=model.source_key,
                    # 6 decimals remove the noise of the sum and no more: the
                    # one real rounding is units.snow_in.
                    value=round(total[1], 6),
                    unit="cm",
                    source=SOURCE,
                    link=link(model, resort),
                    source_time=source_time,
                    source_time_basis=basis,
                    read_at=now,
                    resort_id=resort.id,
                    center=model.center,
                    model=model.name,
                    ski_day=day,
                    detail=detail,
                )
            )
    return out
