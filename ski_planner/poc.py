"""The POC: read the forecasts and the stations, and write results.json.

No database and no secret. docs/results-json.md describes the file. A missing
value is null: never 0, and never the value of an earlier read.
"""

import json
import logging
import os
import tempfile
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from types import MappingProxyType

from . import facts, open_meteo, reports, rules, skiday, snotel, snow
from .facts import Fact
from .fetch import Fetcher, SourceError
from .register import Register, ResortEntry

log = logging.getLogger(__name__)

SCHEMA = 1
DAYS = 7
FILE = "results.json"

# Each outside host, and the ones whose terms count and not the robots file.
HOSTS = frozenset({open_meteo.HOST, snotel.HOST}) | reports.HOSTS
API_HOSTS = frozenset({open_meteo.HOST}) | reports.API_HOSTS

AMOUNTS = {
    "new_24h_cm": facts.REPORT_NEW_24H,
    "new_48h_cm": facts.REPORT_NEW_48H,
    "new_72h_cm": facts.REPORT_NEW_72H,
    "base_cm": facts.REPORT_DEPTH_BASE,
    "top_cm": facts.REPORT_DEPTH_TOP,
}
COUNTS = {"lifts_open": facts.REPORT_LIFTS_OPEN, "trails_open": facts.REPORT_TRAILS_OPEN}


def _time(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _median(values: list[float]) -> float | None:
    return round(median(values), 1) if values else None


def read_votes(
    fetcher: Fetcher, register: Register, now: datetime
) -> dict[tuple[date, str, str], Fact]:
    """For each day, resort and center: the first model that reaches the day."""
    votes: dict[tuple[date, str, str], Fact] = {}
    for model in open_meteo.MODELS:
        if model.center not in rules.CENTERS:
            continue  # NBM is for the score, and the POC has no score
        try:
            found = open_meteo.read(fetcher, model, register.resorts, now)
        except SourceError as e:
            log.warning("source %s: %s", model.source_key, e)
            continue
        log.info("source %s: %s values", model.source_key, len(found))
        for f in found:
            votes.setdefault((f.ski_day, f.resort_id, f.center), f)
    return votes


def read_stations(fetcher: Fetcher, register: Register, now: datetime) -> dict[str, dict]:
    """For each station: the new snow of the last 24 hours that are complete."""
    try:
        found = snotel.read(fetcher, register.stations.values(), now)
    except SourceError as e:
        log.warning("source snotel: %s", e)
        return {}
    day = skiday.last_complete_day(now)
    out = {}
    for station, readings in found.items():
        water, pair = snotel.new_water(readings, day), snotel.day_readings(readings, day)
        if water is None or pair is None:
            log.warning("source %s: no value for %s", snotel.source_key(station), day)
            continue
        out[station] = {
            "cm": float(snow.shown(water * snow.SNOW_CM_PER_MM)),
            "url": register.stations[station].link,
            "time": _time(pair[1].source_time),
        }
    return out


def report_fields(found: Mapping[str, Fact], day: date, now: datetime) -> dict:
    """What a resort says, for one ski day. A report tells about today, so its
    open status counts for the next ski day only. Of an old report only the
    time stays: its numbers and its status are not known any more."""
    if not found:
        return {}
    first = next(iter(found.values()))
    old = rules.report_is_old(first.source_time, now)
    status = rules.NOT_KNOWN if old else reports.open_status(found)

    def value(kind: str) -> float | None:
        return None if old or kind not in found else round(found[kind].value, 1)

    # Zero at night says that the lifts stand still, and nothing on the day.
    counts = {
        name: None if (n := value(kind)) is None or (n == 0 and status != rules.CLOSED) else int(n)
        for name, kind in COUNTS.items()
    }
    return {
        "open_status": status if day == skiday.days_to_call(now)[0] else rules.NOT_KNOWN,
        "time": None if first.source_time is None else _time(first.source_time),
        "read_at": _time(first.read_at),
        **{name: value(kind) for name, kind in AMOUNTS.items()},
        **counts,
    }


def results(
    register: Register,
    votes: dict,
    stations: dict[str, dict],
    now: datetime,
    said: Mapping[str, Mapping[str, Fact]] = MappingProxyType({}),
) -> dict:
    days = [d for d in skiday.days_to_call(now)[:DAYS] if any(k[0] == d for k in votes)]
    return {
        "schema": SCHEMA,
        "run_at": _time(now),
        "resorts": [
            {
                "id": r.id,
                "name": r.name,
                "state": r.state,
                "lat": r.lat,
                "lon": r.lon,
                "base_m": r.base_m,
                "mid_m": r.middle_m,
                "top_m": r.top_m,
                "url": r.link,
            }
            for r in register.resorts
        ],
        "days": [
            {
                "date": day.isoformat(),
                "resorts": [
                    _resort(r, day, votes, stations, report_fields(said.get(r.id, {}), day, now))
                    for r in register.resorts
                ],
            }
            for day in days
        ],
    }


def _resort(
    resort: ResortEntry, day: date, votes: dict, stations: dict[str, dict], fields: dict
) -> dict:
    found = {c: votes.get((day, resort.id, c)) for c in rules.CENTERS}
    given = [f for f in found.values() if f is not None]
    # The median takes the values with one decimal, as rules.decide does.
    values = [snow.shown(f.value) for f in given]
    middle = median(values) if values else None
    temperature = _median([f.detail["temp_c"] for f in given if "temp_c" in f.detail])
    return {
        "id": resort.id,
        "votes": {
            c: None
            if f is None
            else {
                "cm": float(snow.shown(f.value)),
                "model": f.model,
                "source_time": None if f.source_time is None else _time(f.source_time),
                "source_time_basis": f.source_time_basis,
                "read_at": _time(f.read_at),
                "url": f.link,
            }
            for c, f in found.items()
        },
        "median_cm": None if middle is None else float(middle),
        "temp_c": temperature,
        "wind_kmh": _median([f.detail["wind_kmh"] for f in given if "wind_kmh" in f.detail]),
        "snow_line_m": None
        if temperature is None
        else snow.snow_line_m(temperature, resort.middle_m),
        "station": stations.get(resort.station) if resort.station else None,
        "report": {"state": resort.report, "url": resort.link, "fields": fields},
    }


def write(folder: Path, data: dict) -> Path:
    """Write to a temporary name in the same folder, and then rename. A reader
    sees the old file or the new one, and never a half."""
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    handle, name = tempfile.mkstemp(dir=folder, prefix="." + FILE, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        # mkstemp gives 0600, and the web service can run as another user.
        os.chmod(name, 0o644)
        os.replace(name, folder / FILE)
    except BaseException:
        os.unlink(name)
        raise
    return folder / FILE


def run(
    fetcher: Fetcher,
    register: Register,
    folder: Path,
    now: datetime,
    newest: reports.Newest | None = None,
) -> dict:
    votes = read_votes(fetcher, register, now)
    stations = read_stations(fetcher, register, now)
    said = (newest or reports.Newest()).get(fetcher, register.resorts, now)
    data = results(register, votes, stations, now, said)
    write(folder, data)
    return {
        "days": len(data["days"]),
        "votes": sorted({center for _, _, center in votes}),
        "reports": sorted(said),
        "requests": dict(fetcher.requests),
    }


def next_run(started: datetime, now: datetime, interval: timedelta) -> float:
    """Seconds to the next run. A slow run does not start the next at once."""
    return max(60.0, (started + interval - now).total_seconds())
