"""The five votes of each backcountry place, as the cautions need them (Design Doc,
section 4.1.3 and Appendix B). docs/places.md describes what is stored.

Nothing here asks a source: the hours are those that place_weather.py has read. It
is weather only: no caution and no danger comes from here, and this module does not
know the rules of the avalanche part. Off by default.
"""

import logging
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from . import place_weather, poc, rules, skiday, snow
from .place_weather import Hours, Series
from .places import Place

log = logging.getLogger(__name__)

KEY = "caution_votes"  # in places.json. place_page.py takes it out of the answer.
# Only to choose the model whose known hours are kept. What counts is for the rules to say, and a
# test compares these two numbers with theirs (Appendix B: 23 F with one decimal).
COLD_BELOW_F = 23.05
COLD_SNOW_CM_PER_MM = 1.5
AT_LEAST = "at_least"  # in a vote with no snow, and never a part of the vote
VALUES = ("snow_cm", "water_mm", "rain_mm", "wind_kmh", "coldest_c")
# In a vote when its model has it, and only then. A vote is whole without it.
WIND_AT_HEIGHT = "wind_at_height_kmh"
DIGITS = 6  # only the noise of a sum goes: a little rain must stay more than zero

# Appendix B: the snow counts from 07:00 three days before the ski day to 17:00 on it.
DAYS_BEFORE = timedelta(days=3)

Values = tuple[float | None, ...]


def window(ski_day: date) -> tuple[datetime, datetime]:
    """In UTC: a sum of hours in local time is wrong when the clock changes. A test
    compares it with the window of the rules."""
    begin, _ = place_weather.hours_outside(ski_day - DAYS_BEFORE)
    _, end = place_weather.hours_outside(ski_day)
    return begin, end


# --- the collector ------------------------------------------------------------


def weather(hours: Hours, begin: datetime, end: datetime) -> Values:
    """The VALUES of one model. One missing hour gives None, and never zero."""
    wind = place_weather.MEASURES["wind_mph"][0](hours, begin, end)
    coldest = place_weather.MEASURES["temp_low_f"][0](hours, begin, end)
    total = snow.window_snow(hours, begin, end)
    if total is None:
        return None, None, None, wind, coldest
    water, snow_cm = total
    rows = (hours[at] for at in snow.hours_of(begin, end))
    # Hour by hour, so that it is exactly zero when all of the water is snow.
    rain = sum(row[0] * (1 - snow.snow_share(row[1])) for row in rows)
    return snow_cm, water, rain, wind, coldest


def wind_at_height(hours: Hours, begin: datetime, end: datetime) -> float | None:
    """The highest hour that the model has at the height of the place. An hour with no value takes
    nothing from the others: this wind can only make a caution stronger."""
    rows = (hours[at] for at in snow.hours_of(begin, end) if at in hours)
    return max(
        (w for row in rows if (w := row[place_weather.WIND_ALOFT]) is not None), default=None
    )


def whole(hours: Hours, begin: datetime, end: datetime) -> Values | None:
    values = weather(hours, begin, end)
    return None if None in values else values


def part(hours: Hours, begin: datetime, end: datetime) -> Values | None:
    values = weather(hours, begin, end)
    return None if set(values) == {None} else values


@dataclass(frozen=True)
class Known:
    """What fell in the hours that are known, so the whole window has this or more."""

    snow_cm: float | None  # None when each known hour lacks its temperature
    water_mm: float
    coldest_c: float | None  # of these hours. None when one with water lacks its temperature
    missing_hours: int  # with no snow that we know
    last: datetime  # the last hour in it


def known(series: Series, begin: datetime, end: datetime, now: datetime) -> Known | None:
    """Only the hours that the run reaches, and only of a run that is new enough. So a run
    that ends before the window does counts up to its end, and the hours after it are
    missing. Where just the temperature is not there, the hour still gives its water. None
    when the water is not there in any hour."""
    hours = snow.hours_of(begin, end)
    rows = [(at, *series.hours.get(at, (None, None))[:2]) for at in hours]
    rows = [row for row in rows if row[1] is not None and series.reaches(row[0], now)]
    if not rows:
        return None
    snows = [snow.snow_cm(water, at_c) for _, water, at_c in rows if at_c is not None]
    degrees = [at_c for _, _, at_c in rows if at_c is not None]
    has_all = all(at_c is not None for _, water, at_c in rows if water > 0)
    return Known(
        snow_cm=sum(snows) if snows else None,
        water_mm=sum(water for _, water, _ in rows),
        coldest_c=min(degrees) if degrees and has_all else None,
        missing_hours=len(hours) - len(snows),
        last=rows[-1][0],
    )


def _row(series: Series, end: datetime, values: Mapping[str, float | None]) -> dict:
    run, basis = series.run.of(end)
    return {
        "model": series.model.name,
        "run": poc._time(run),
        "run_basis": basis,
        **{k: None if v is None else round(v, DIGITS) for k, v in values.items()},
    }


def _is_cold(coldest_c: float) -> bool:
    return coldest_c * 9 / 5 + 32 < COLD_BELOW_F


def at_least(
    found: Sequence[Series],
    center: str,
    begin: datetime,
    end: datetime,
    now: datetime,
    has_cold_vote: bool,
) -> dict | None:
    """The known hours of the model of this center that can give the most snow for a caution,
    and then of the wettest one. So warm rain of one model does not hide the cold water of
    another. One model gives all sums. They can only add a caution for snow: this is no vote,
    and the vote stays incomplete.

    has_cold_vote: a vote of any center is cold. Then the rules count the water of each model as
    snow, so the choice does too."""

    def amounts(part: Known) -> tuple[float, float, float]:
        may_be_cold = has_cold_vote or part.coldest_c is None or _is_cold(part.coldest_c)
        snows = part.snow_cm or 0, part.water_mm * COLD_SNOW_CM_PER_MM if may_be_cold else 0
        return max(snows), part.water_mm, part.snow_cm or 0

    most = None
    for series in found:
        if series.model.center != center or (part := known(series, begin, end, now)) is None:
            continue
        if most is None or amounts(part) > amounts(most[0]):
            most = part, series
    if most is None:
        return None
    part, series = most
    names = ("snow_cm", "water_mm", "coldest_c")
    values = {name: getattr(part, name) for name in names}
    return {**_row(series, part.last, values), "missing_hours": part.missing_hours}


def of_place(found: Sequence[Series], ski_day: date, now: datetime) -> dict[str, dict | None]:
    """All five centers, and None for a center with no value.

    As for a resort, the first model of a center that has the whole window gives the
    vote. When no model has it, the parts of the first one stay, and the rules do not
    count such a vote. With no snow in it, AT_LEAST has the snow of the known hours."""
    begin, end = window(ski_day)
    given = {
        **place_weather.each_center(found, begin, end, now, part),
        **place_weather.each_center(found, begin, end, now, whole),
    }
    out: dict[str, dict | None] = dict.fromkeys(rules.CENTERS)
    for center, (values, series) in given.items():
        out[center] = _row(series, end, dict(zip(VALUES, values, strict=True)))
        if (wind := wind_at_height(series.hours, begin, end)) is not None:
            out[center][WIND_AT_HEIGHT] = round(wind, DIGITS)
    degrees = [row["coldest_c"] for row in out.values() if row is not None]
    has_cold_vote = any(_is_cold(at_c) for at_c in degrees if at_c is not None)
    for center, row in out.items():
        if row is not None and row["snow_cm"] is not None:
            continue
        if least := at_least(found, center, begin, end, now, has_cold_vote):
            empty = {k: least[k] for k in ("model", "run", "run_basis")} | dict.fromkeys(VALUES)
            out[center] = {**(row or empty), AT_LEAST: least}
    return out


def is_whole(votes: Mapping[str, Mapping | None]) -> bool:
    """All five centers are here with each value."""
    return all(v is not None and None not in v.values() for v in votes.values())


def collected(listed: Sequence[Place], forecasts: Mapping, now: datetime) -> dict:
    """What place_weather.Newest adds to places.json. A place with a fault loses its
    own votes only, and the log does not name it."""
    days, broken = {}, defaultdict(set)
    for day in skiday.days_to_call(now)[: place_weather.DAYS]:
        rows = {}
        for place in listed:
            try:
                rows[place.id] = of_place(forecasts[place.id], day, now)
            except Exception as e:  # noqa: BLE001
                rows[place.id] = dict.fromkeys(rules.CENTERS)
                broken[type(e).__name__].add(place.id)
        begin, end = window(day)
        days[day.isoformat()] = {"from": poc._time(begin), "to": poc._time(end), "places": rows}
    for name, ids in sorted(broken.items()):
        log.error("the votes of %s of %s places stopped: %s", len(ids), len(listed), name)
    counts = [sum(map(is_whole, d["places"].values())) for d in days.values()]
    log.info("places, all five votes by day: %s of %s places", counts, len(listed))
    return {KEY: {"read_at": poc._time(now), "days": days}}


# --- the web service ----------------------------------------------------------


def _time(text: str) -> datetime:
    at = datetime.fromisoformat(text)
    if at.utcoffset() is None:
        raise ValueError("no time zone")
    return at


def _each(data: Mapping, ski_day: date, make: Callable[[Mapping], dict | None]) -> dict:
    """For each place, what make finds in the row of each center."""
    out = {}
    try:
        stored = data[KEY]
        day = stored["days"][ski_day.isoformat()]
        read_at, hours = _time(stored["read_at"]), (_time(day["from"]), _time(day["to"]))
        rows = list(day["places"].items())
    except (KeyError, TypeError, ValueError, AttributeError):
        return {}
    for place, votes in rows:
        good = []
        for center in rules.CENTERS:
            try:
                row = make(votes[center])
                if row is not None:
                    about = {"center": center, "ski_day": ski_day, "window": hours}
                    good.append({**about, **row, "run": _time(row["run"]), "read_at": read_at})
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        out[place] = tuple(good)
    return out


def _vote(row: Mapping) -> dict | None:
    values = {name: row[name] for name in VALUES}
    if set(values.values()) == {None}:
        return None
    # No correction by a station, so both values of the snow are the same number.
    more = {WIND_AT_HEIGHT: row[WIND_AT_HEIGHT]} if row.get(WIND_AT_HEIGHT) is not None else {}
    return {"run": row["run"], "corrected_snow_cm": row["snow_cm"], **values, **more}


def _least(row: Mapping) -> dict | None:
    least = row.get(AT_LEAST)
    if least is None:
        return None
    # A file that an older version wrote has no water here.
    sums = {"snow_cm": least["snow_cm"], "water_mm": least.get("water_mm")}
    given = [value for value in sums.values() if value is not None]
    if not given or not all(x >= 0 for x in (*given, least["missing_hours"])):
        return None
    # Without a temperature the rules take the water as cold.
    more = {"missing_hours": least["missing_hours"], "coldest_c": least.get("coldest_c")}
    return {"run": least["run"], **more, **sums}


def read(data: Mapping, ski_day: date) -> dict[str, tuple[dict, ...]]:
    """The votes of a day for each place, with the names of the fields that the rules
    use. A center with no vote, or with one that cannot be read, is not in the list,
    and the rules then say "not known"."""
    return _each(data, ski_day, _vote)


def read_at_least(data: Mapping, ski_day: date) -> dict[str, tuple[dict, ...]]:
    """The snow of the known hours, for each center whose vote has no snow. These are no
    votes. They can only add a caution for snow: "Weather not known" stays, and so the
    place has no rank."""
    return _each(data, ski_day, _least)
