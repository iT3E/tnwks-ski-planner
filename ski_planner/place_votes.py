"""The five votes of each backcountry place, as the cautions need them (Design Doc,
section 4.1.3 and Appendix B). docs/places.md describes what is stored.

Nothing here asks a source: the hours are those that place_weather.py has read. It
is weather only: no caution and no danger comes from here, and this module does not
know the rules of the avalanche part. Off by default.
"""

import logging
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta

from . import place_weather, poc, rules, skiday, snow
from .place_weather import Hours, Series
from .places import Place

log = logging.getLogger(__name__)

KEY = "caution_votes"  # in places.json. place_page.py takes it out of the answer.
VALUES = ("snow_cm", "water_mm", "rain_mm", "wind_kmh", "coldest_c")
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


def whole(hours: Hours, begin: datetime, end: datetime) -> Values | None:
    values = weather(hours, begin, end)
    return None if None in values else values


def part(hours: Hours, begin: datetime, end: datetime) -> Values | None:
    values = weather(hours, begin, end)
    return None if set(values) == {None} else values


def of_place(found: Sequence[Series], ski_day: date, now: datetime) -> dict[str, dict | None]:
    """All five centers, and None for a center with no value.

    As for a resort, the first model of a center that has the whole window gives the
    vote. When no model has it, the parts of the first one stay: the rules do not
    count such a vote, but its snow or its wind can still give a caution."""
    begin, end = window(ski_day)
    given = {
        **place_weather.each_center(found, begin, end, now, part),
        **place_weather.each_center(found, begin, end, now, whole),
    }
    out: dict[str, dict | None] = dict.fromkeys(rules.CENTERS)
    for center, (values, series) in given.items():
        run, basis = series.run.of(end)
        out[center] = {
            "model": series.model.name,
            "run": poc._time(run),
            "run_basis": basis,
            **{
                name: None if value is None else round(value, DIGITS)
                for name, value in zip(VALUES, values, strict=True)
            },
        }
    return out


def is_whole(votes: Mapping[str, Mapping | None]) -> bool:
    """All five centers are here with each value."""
    return all(v is not None and None not in v.values() for v in votes.values())


def collected(listed: Sequence[Place], forecasts: Mapping, now: datetime) -> dict:
    """What place_weather.Newest adds to places.json."""
    days = {}
    for day in skiday.days_to_call(now)[: place_weather.DAYS]:
        begin, end = window(day)
        days[day.isoformat()] = {
            "from": poc._time(begin),
            "to": poc._time(end),
            "places": {p.id: of_place(forecasts[p.id], day, now) for p in listed},
        }
    counts = [sum(map(is_whole, d["places"].values())) for d in days.values()]
    log.info("places, all five votes by day: %s of %s places", counts, len(listed))
    return {KEY: {"read_at": poc._time(now), "days": days}}


# --- the web service ----------------------------------------------------------


def _time(text: str) -> datetime:
    at = datetime.fromisoformat(text)
    if at.utcoffset() is None:
        raise ValueError("no time zone")
    return at


def read(data: Mapping, ski_day: date) -> dict[str, tuple[dict, ...]]:
    """The votes of a day for each place, with the names of the fields that the rules
    use. A center with no vote, or with one that cannot be read, is not in the list,
    and the rules then say "not known"."""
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
                row = votes[center]
                vote = {
                    "center": center,
                    "ski_day": ski_day,
                    "window": hours,
                    "run": _time(row["run"]),
                    "read_at": read_at,
                    # No correction by a station, so both are the same number.
                    "corrected_snow_cm": row["snow_cm"],
                    **{name: row[name] for name in VALUES},
                }
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            good.append(vote)
        out[place] = tuple(good)
    return out
