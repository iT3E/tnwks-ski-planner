"""Snow of one vote, from water and temperature (Design Doc, section 4.1.2).

Pure functions: no network, no clock, no database.
"""

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

# Section 4.1.2, step 2: all water is snow at 0 C or colder, none at 2 C or
# warmer, and a straight line between the two.
ALL_SNOW_AT_C = 0.0
NO_SNOW_AT_C = 2.0

# Section 4.1.2, step 3: 1 mm of water is 1 cm of snow.
SNOW_CM_PER_MM = 1.0

# Section 4.1.2, step 4: after 30 days of scores, correct each vote by its own
# error at the station, with a factor between 0.5 and 2.
CORRECTION_AFTER_DAYS = 30
CORRECTION_MIN = 0.5
CORRECTION_MAX = 2.0

HOUR = timedelta(hours=1)
# The page shows one decimal, so the rule uses one decimal too. A person can
# then check each step of the rule with the numbers of the page.
SHOWN_CM = Decimal("0.1")


def shown(value_cm: float | Decimal) -> Decimal:
    """The value with one decimal, and a half goes up."""
    return Decimal(str(value_cm)).quantize(SHOWN_CM, rounding=ROUND_HALF_UP)


def snow_share(temperature_c: float) -> float:
    """The share of the water that falls as snow at this temperature."""
    if temperature_c <= ALL_SNOW_AT_C:
        return 1.0
    if temperature_c >= NO_SNOW_AT_C:
        return 0.0
    return (NO_SNOW_AT_C - temperature_c) / (NO_SNOW_AT_C - ALL_SNOW_AT_C)


def snow_cm(water_mm: float, temperature_c: float) -> float:
    return water_mm * snow_share(temperature_c) * SNOW_CM_PER_MM


def hours_of(start: datetime, end: datetime) -> list[datetime]:
    """The end of each hour in the window. A value at 08:00 is the water from
    07:00 to 08:00, so the start itself is not in the list."""
    hours, at = [], start + HOUR
    while at <= end:
        hours.append(at)
        at += HOUR
    return hours


def window_snow(
    hourly: Mapping[datetime, tuple[float | None, ...]],
    start: datetime,
    end: datetime,
) -> tuple[float, float] | None:
    """Water in mm and snow in cm of the window. None when one hour is missing:
    a sum with a gap looks like a forecast of less snow."""
    water = snow = 0.0
    for at in hours_of(start, end):
        precipitation, temperature = hourly.get(at, (None, None))[:2]
        if precipitation is None or temperature is None:
            return None
        water += precipitation
        snow += snow_cm(precipitation, temperature)
    return water, snow


def correction(days: Iterable[tuple[float, float]]) -> float:
    """The factor of one vote at one station, from pairs of (forecast in cm,
    new water at the station in mm). It is 1 until there are 30 days."""
    pairs = list(days)
    if len(pairs) < CORRECTION_AFTER_DAYS:
        return 1.0
    forecast = sum(f for f, _ in pairs)
    if forecast <= 0:
        return 1.0
    measured = sum(w for _, w in pairs) * SNOW_CM_PER_MM
    return min(CORRECTION_MAX, max(CORRECTION_MIN, measured / forecast))


# Our own estimate, and no part of the rule: the air is 6.5 C colder for each
# 1,000 m (the standard atmosphere), and the snow line is where half of the
# water counts as snow.
LAPSE_C_PER_M = 0.0065
SNOW_LINE_C = (ALL_SNOW_AT_C + NO_SNOW_AT_C) / 2


def snow_line_m(temperature_c: float, height_m: float) -> int:
    """The height of the snow line, to 50 m, from the temperature at a height."""
    line = height_m + (temperature_c - SNOW_LINE_C) / LAPSE_C_PER_M
    return max(0, round(line / 50) * 50)


def window_weather(
    hourly: Mapping[datetime, tuple[float | None, ...]], start: datetime, end: datetime
) -> tuple[float | None, float | None]:
    """The mean temperature and the strongest wind of one hour in the window.
    One missing hour gives None."""
    rows = [hourly.get(at, (None, None, None)) for at in hours_of(start, end)]
    temperatures, winds = [r[1] for r in rows], [r[2] for r in rows]
    return (
        None if None in temperatures else sum(temperatures) / len(temperatures),
        None if None in winds else max(winds),
    )
