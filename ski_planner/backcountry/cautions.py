"""The cautions (Design Doc, Appendix B; rules 3 and 5).

A caution has a name and a reason. Nothing here removes one. The highest wind,
snow and rain and the lowest temperature of the five votes count. A value that
is missing or old adds "Weather not known", which removes the rank, and an old
value can still add its caution.

The limits of the appendix are metric. Here they are in US units with one
decimal, rounded DOWN, and a value is rounded to one decimal with a half going
up. So each value at or above the metric limit meets the limit here.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from ski_planner.backcountry.terrain import is_number
from ski_planner.rules import CENTERS
from ski_planner.skiday import MOUNTAIN_TIME
from ski_planner.units import CM_PER_INCH, MILES_PER_KM, snow_in, tenth

WEATHER_MAX_AGE = timedelta(hours=12)  # Appendix B, "Weather not known"
# Appendix B: 1 mm of water is 1.5 cm of snow when it is cold. An assumption.
COLD_SNOW_CM_PER_MM = 1.5

SLF = "SLF avalanche leaflet, 2022 (WEB-030)"
LI_POMEROY = "Li and Pomeroy 1997 (WEB-031)"
MODEL = "Terrain model, long runout"
OURS = "Our own rule"
EXTRACT = "low: from a search extract, the original is not read"
READ = "medium: the passage in the original is read. An average, and the range starts at 4 m/s"
OWN = "none: our own choice"


@dataclass(frozen=True)
class Number:
    """One number of Appendix B: what the design says, what the code compares
    with, where it comes from, and how sure it is."""

    code: str
    design: str
    limit: Decimal | None
    unit: str
    source: str
    sureness: str


NUMBERS = {
    n.code: n
    for n in (
        Number("new_snow_careful", "10 cm in three days", Decimal("3.9"), "in", SLF, EXTRACT),
        Number("new_snow", "20 cm in three days", Decimal("7.8"), "in", SLF, EXTRACT),
        Number("much_new_snow", "30 cm in three days", Decimal("11.8"), "in", SLF, EXTRACT),
        Number("cold", "colder than -5 C", Decimal("23.0"), "F", SLF, EXTRACT),
        Number("strong_wind", "40 km/h or more", Decimal("24.8"), "mph", SLF, EXTRACT),
        Number("wind_moves_snow", "7.7 m/s or more", Decimal("17.2"), "mph", LI_POMEROY, READ),
        Number("steep_ground", "25 degrees or more", Decimal("25.0"), "degrees", SLF, EXTRACT),
        Number("slope_above", "a cell in the long runout", None, "", MODEL, OWN),
        Number("rain_on_snow", "any rain", Decimal("0.0"), "in", SLF, OWN),
        Number("weather_not_known", "older than 12 hours", Decimal(12), "hours", OURS, OWN),
    )
}


@dataclass(frozen=True)
class Vote:
    """The weather of one center for a place, over `window(ski_day)`.

    Metric, as the source gives it. None is a missing value. Without a
    correction, `corrected_snow_cm` is the same number as `snow_cm`.
    """

    center: str
    read_at: datetime | None
    snow_cm: float | None = field(repr=False)
    corrected_snow_cm: float | None = field(repr=False)
    water_mm: float | None = field(repr=False)  # rain and snow, as water
    rain_mm: float | None = field(repr=False)
    wind_kmh: float | None = field(repr=False)  # highest hourly average at 10 m
    coldest_c: float | None = field(repr=False)


@dataclass(frozen=True)
class Caution:
    code: str
    name: str
    reason: str
    value: Decimal | None = field(repr=False)
    limit: Decimal | None
    unit: str
    source: str
    sureness: str
    votes: int | None  # how many of the five votes meet the limit


def window(ski_day: date) -> tuple[datetime, datetime]:
    """The hours of "three days": from 07:00 three days before the ski day to
    17:00 on it. That is 82 hours, so it holds each 72 hours that end on the
    ski day before 17:00, and its snow is never less than theirs."""
    start = datetime.combine(ski_day - timedelta(days=3), time(7, 0), MOUNTAIN_TIME)
    return start, datetime.combine(ski_day, time(17, 0), MOUNTAIN_TIME)


def _amount(value: object) -> float | None:
    return value if is_number(value) and value >= 0 else None


def _temperature(value: object) -> float | None:
    return value if is_number(value) and -90 <= value <= 60 else None


def _mph(kmh: float | None) -> Decimal | None:
    return None if kmh is None else tenth(kmh * MILES_PER_KM)


def _fahrenheit(celsius: float) -> Decimal:
    return tenth(Decimal(str(celsius)) * 9 / 5 + 32)


def _rain_in(millimeters: float) -> Decimal:
    """Two decimals, and never 0.00 for real rain."""
    cent = Decimal("0.01")
    inches = Decimal(str(millimeters)) / 10 / CM_PER_INCH
    return max(cent, inches.quantize(cent, rounding=ROUND_HALF_UP))


def is_old(vote: Vote, now: datetime) -> bool:
    at = vote.read_at
    if not isinstance(at, datetime) or at.utcoffset() is None:
        return True
    return at > now or now - at > WEATHER_MAX_AGE


def _values(vote: Vote) -> tuple[float | None, ...]:
    return (
        _amount(vote.snow_cm),
        _amount(vote.corrected_snow_cm),
        _amount(vote.water_mm),
        _amount(vote.rain_mm),
        _amount(vote.wind_kmh),
        _temperature(vote.coldest_c),
    )


def weather_known(votes: Sequence[Vote], now: datetime) -> bool:
    """All five votes are here, new enough, and with each value."""
    return set(CENTERS) <= {vote.center for vote in votes} and not any(
        is_old(vote, now) or None in _values(vote) for vote in votes
    )


def _make(code: str, name: str, reason: str, value=None, votes=None, number=None) -> Caution:
    n = NUMBERS[number or code]
    return Caution(code, name, reason, value, n.limit, n.unit, n.source, n.sureness, votes)


def of_weather(votes: Sequence[Vote], now: datetime) -> list[Caution]:
    known = weather_known(votes, now)
    values = [_values(vote) for vote in votes]
    winds = [_mph(v[4]) for v in values if v[4] is not None]
    colds = [_fahrenheit(v[5]) for v in values if v[5] is not None]
    rains = [v[3] for v in values if v[3]]
    # "Colder than" is "at or colder than" here, and a missing value is cold.
    cold = not known or any(at <= NUMBERS["cold"].limit for at in colds)

    snows_cm = []
    for snow, corrected, water, *_ in values:
        parts = [part for part in (snow, corrected) if part is not None]
        if cold and water is not None:
            parts.append(water * COLD_SNOW_CM_PER_MM)
        if parts:
            snows_cm.append(max(parts))
    snows = [snow_in(cm) for cm in snows_cm]
    some_snow = not known or any(cm > 0 for cm in snows_cm)

    def meet(numbers: list[Decimal], code: str) -> int:
        return sum(1 for number in numbers if number >= NUMBERS[code].limit)

    found: list[Caution] = []
    strong = meet(winds, "strong_wind")
    # Strong wind, cold or a missing value: the more careful of the two limits.
    code = "new_snow_careful" if strong or cold or not known else "new_snow"
    if count := meet(snows, code):
        reason = "New snow in three days, and strong wind, cold or a missing value"
        if code == "new_snow":
            reason = "New snow in three days"
        found.append(_make("new_snow", "New snow", reason, max(snows), count, number=code))
    if count := meet(snows, "much_new_snow"):
        reason = "A large amount of new snow in three days"
        found.append(_make("much_new_snow", "Much new snow", reason, max(snows), count))
    if strong:
        reason = "The highest wind of the votes"
        found.append(_make("strong_wind", "Strong wind", reason, max(winds), strong))
    if some_snow and (count := meet(winds, "wind_moves_snow")):
        reason = "This wind can move snow, and there is new snow or the snow is not known"
        found.append(_make("wind_moves_snow", "Wind moves snow", reason, max(winds), count))
    if rains:
        reason = "Rain is in the forecast"
        found.append(
            _make("rain_on_snow", "Rain on snow", reason, _rain_in(max(rains)), len(rains))
        )
    if not known:
        reason = "A value is missing or older than 12 hours"
        found.append(_make("weather_not_known", "Weather not known", reason))
    return found


def of_terrain(max_slope_deg: float | None, long_runout: bool | None) -> list[Caution]:
    """A missing value gives no caution here. It gives the place "No data"."""
    found = []
    if slope_is_known(max_slope_deg):
        steepest = tenth(max_slope_deg)
        if steepest >= NUMBERS["steep_ground"].limit:
            reason = "Slab avalanches can start on ground this steep"
            found.append(_make("steep_ground", "Steep ground", reason, steepest))
    if long_runout is True:
        reason = "An avalanche from a slope above can reach this place"
        found.append(_make("slope_above", "Slope above", reason))
    return found


def slope_is_known(value: object) -> bool:
    return is_number(value) and 0 <= value <= 90
