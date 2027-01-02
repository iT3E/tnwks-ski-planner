"""The cautions (Design Doc, Appendix B; rules 3 and 5).

A caution has a name and a reason. Nothing here removes one. The highest wind,
snow and rain and the lowest temperature of the five votes count. A value that
is missing or old adds "Weather not known", which removes the rank, and an old
value can still add its caution.

The limits of the appendix are metric. Here they are in US units with one
decimal, rounded DOWN, and a value is rounded to one decimal with a half going
up. So each value at or above the metric limit meets the limit here.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from ski_planner.backcountry import shared, words
from ski_planner.backcountry import slope_above as slopes
from ski_planner.backcountry.shared import age, steepness, utc
from ski_planner.backcountry.terrain import CHALLENGING, SIMPLE, is_number
from ski_planner.skiday import MOUNTAIN_TIME
from ski_planner.units import CM_PER_INCH, MILES_PER_KM, snow_in, tenth

WEATHER_MAX_AGE = timedelta(hours=12)  # Appendix B, "Weather not known"
RUN_MAX_AGE = timedelta(hours=24)  # the limit of open_meteo.py for each vote
# Appendix B: 1 mm of water is 1.5 cm of snow when it is cold. An assumption.
COLD_SNOW_CM_PER_MM = 1.5
# Our own limits for values that contradict each other. The slack is for the
# rounding of the hours. 1 mm of water is 0.2 cm of very dense snow at least and
# 5 cm of very light snow at most.
SLACK_MM = 1.0
LEAST_CM_PER_MM = 0.2
MOST_CM_PER_MM = 5.0

# The page shows these texts, so each one names only what was read, and has no number of our own
# notes. Those numbers are here: the leaflet is WEB-030, and that edition, of 2022, was not read.
# The edition of 2012 names rain as a sign and has no amount. Li and Pomeroy is WEB-031. Of Perla
# only the abstract was read.
LEAFLET_SNOW = "Swiss avalanche leaflet, 2005 and 2026"
LEAFLET_WIND = "Swiss avalanche leaflet, 2012"
RAIN = "Our own rule. The sign is in the Swiss avalanche leaflet, 2012"
LI_POMEROY = "Li and Pomeroy 1997"
PERLA = "Perla 1977, Slab avalanche measurements, abstract"
SHAPE = "Our own rule from the shape of the ground, or a runout of the terrain model"
OURS = "Our own rule"
READ_SNOW = (
    "medium: read in the original. A rule of thumb from Switzerland, not tested in the Cascades"
)
READ_WIND = "medium: read in the original, a rule of thumb"
READ = "medium: the passage in the original is read. The start of the range, the average is 7.7 m/s"
ABSTRACT = "medium: the abstract is read. 205 slab avalanches"
OWN = "none: our own choice"


@dataclass(frozen=True)
class Number:
    """One number of a caution: the metric limit, what the code compares with,
    where it comes from, and how sure it is."""

    code: str
    design: str
    limit: Decimal | None
    unit: str
    source: str
    sureness: str


NUMBERS = {
    n.code: n
    for n in (
        Number("new_snow", "10 cm in three days", Decimal("3.9"), "in", LEAFLET_SNOW, READ_SNOW),
        Number(
            "much_new_snow", "30 cm in three days", Decimal("11.8"), "in", LEAFLET_SNOW, READ_SNOW
        ),
        Number("cold", "colder than -5 C", Decimal("23.0"), "F", LEAFLET_WIND, READ_WIND),
        Number("strong_wind", "40 km/h or more", Decimal("24.8"), "mph", LEAFLET_WIND, READ_WIND),
        Number("wind_moves_snow", "4 m/s or more", Decimal("8.9"), "mph", LI_POMEROY, READ),
        Number(
            "steep_ground",
            "25 degrees or more, read the careful way",
            Decimal("25.0"),
            "degrees",
            PERLA,
            ABSTRACT,
        ),
        Number("slope_from_18", "not in the design", Decimal("18.0"), "degrees", OURS, OWN),
        Number(
            "slope_above", "16 degrees, the ground above and the line down", None, "", SHAPE, OWN
        ),
        Number("harder_terrain_near", "less than 120 m away", None, "", OURS, OWN),
        Number("rain_on_snow", "any rain", Decimal("0.0"), "in", RAIN, OWN),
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
    ski_day: date | None
    window: tuple[datetime, datetime] | None  # the hours that the values are for
    run: datetime | None  # the start of the model run
    read_at: datetime | None
    snow_cm: float | None = field(repr=False)
    corrected_snow_cm: float | None = field(repr=False)
    water_mm: float | None = field(repr=False)  # rain and snow, as water
    rain_mm: float | None = field(repr=False)
    wind_kmh: float | None = field(repr=False)  # highest hourly average at 10 m
    coldest_c: float | None = field(repr=False)
    # The highest hour at the height of the place. Not each model has it, so the vote is complete
    # without it. Then the wind at 10 m counts alone.
    wind_at_height_kmh: float | None = field(default=None, repr=False)


@dataclass(frozen=True)
class KnownSnow:
    """The snow of the known hours of one center, when its vote has a gap. The whole window
    has at least this much. It is no vote: it can only add a caution for snow."""

    center: str
    ski_day: date | None
    window: tuple[datetime, datetime] | None
    run: datetime | None
    read_at: datetime | None
    snow_cm: float | None = field(repr=False)
    missing_hours: int | None
    water_mm: float | None = field(default=None, repr=False)
    # Of the hours with this water. None: one of them has no temperature.
    coldest_c: float | None = field(default=None, repr=False)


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
    for at, limit in ((vote.read_at, WEATHER_MAX_AGE), (vote.run, RUN_MAX_AGE)):
        if not isinstance(at, datetime) or at.utcoffset() is None:
            return True
        if not timedelta(0) <= age(at, now) <= limit:
            return True
    return utc(vote.run) > utc(vote.read_at)


def _values(vote: Vote) -> tuple[float | None, ...]:
    return (
        _amount(vote.snow_cm),
        _amount(vote.corrected_snow_cm),
        _amount(vote.water_mm),
        _amount(vote.rain_mm),
        _amount(vote.wind_kmh),
        _temperature(vote.coldest_c),
    )


def _wind_kmh(vote: Vote) -> float | None:
    """The higher one of the wind at 10 m and the wind at the height of the place (Appendix B)."""
    found = [_amount(vote.wind_kmh), _amount(vote.wind_at_height_kmh)]
    return max((x for x in found if x is not None), default=None)


def fits(vote: Vote) -> bool:
    """The snow, the rain and the water of one vote can be true together."""
    snow, _, water, rain, *_ = _values(vote)
    if snow is None or water is None or rain is None:
        return False
    frozen = water - rain
    if frozen < -SLACK_MM:
        return False
    least = LEAST_CM_PER_MM * (frozen - SLACK_MM)
    return least <= snow <= MOST_CM_PER_MM * (max(frozen, 0) + SLACK_MM)


def counts(vote: Vote, ski_day: date, now: datetime) -> bool:
    """This vote is for this ski day and its hours, new enough and complete."""
    return (
        vote.ski_day == ski_day
        and vote.window == window(ski_day)
        and not is_old(vote, now)
        and None not in _values(vote)
        and fits(vote)
    )


def weather_known(votes: Sequence[Vote], ski_day: date, now: datetime) -> bool:
    """All five votes are here, and each one counts."""
    return shared.all_centers_voted(votes) and all(counts(vote, ski_day, now) for vote in votes)


def known_until(votes: Sequence[Vote]) -> datetime:
    """The time when the first of these votes is too old."""
    return min(min(utc(v.read_at) + WEATHER_MAX_AGE, utc(v.run) + RUN_MAX_AGE) for v in votes)


def _make(code: str, name: str, reason: str, value=None, votes=None) -> Caution:
    n = NUMBERS[code]
    return Caution(code, name, reason, value, n.limit, n.unit, n.source, n.sureness, votes)


def _snows_cm(values: Iterable[Sequence[float | None]], cold: bool) -> list[float]:
    """The snow of each vote that has one: the higher of its two numbers. When it is cold,
    its water counts as snow too."""
    found = []
    for snow, corrected, water, *_ in values:
        parts = [part for part in (snow, corrected) if part is not None]
        if cold and water is not None:
            parts.append(water * COLD_SNOW_CM_PER_MM)
        if parts:
            found.append(max(parts))
    return found


def _parts_in(at_least: Iterable[KnownSnow], values: Iterable | None = None) -> list[Decimal]:
    """The same for the known hours of each center that has a gap. With the values of the votes
    their water counts too, when it may be cold. Without them it is the plain snow."""
    found = []
    for part in at_least:
        row = (_amount(part.snow_cm), None, _amount(part.water_mm))
        found += _snows_cm([row], values is not None and _may_be_cold(part, values))
    return [snow_in(cm) for cm in found]


def _may_be_cold(part: KnownSnow, values: Iterable[Sequence[float | None]]) -> bool:
    """Water is snow at 23 F or colder (Appendix B). One cold hour is enough, here or in any vote,
    as for a whole vote. Water with no known temperature may be cold."""
    own = _temperature(part.coldest_c)
    return own is None or _fahrenheit(own) <= NUMBERS["cold"].limit or _is_cold(values)


def _is_cold(values: Iterable[Sequence[float | None]]) -> bool:
    """ "Colder than" is "at or colder than" here."""
    return any(_fahrenheit(v[5]) <= NUMBERS["cold"].limit for v in values if v[5] is not None)


# What the number on the line has in it besides the snow of the five forecasts.
COLD_WATER = "cold_water"
KNOWN_HOURS = "known_hours"


def new_snow(
    votes: Sequence[Vote], ski_day: date, now: datetime, at_least: Sequence[KnownSnow] = ()
) -> tuple[Decimal | None, str | None]:
    """The number for the line of a place, and what makes it higher than the snow of each
    forecast, or None. It is made for the same hours and in the same way as for the cautions
    for snow, so it is an upper number. Not known when a vote is missing or does not count. It
    is never part of the order."""
    if not weather_known(votes, ski_day, now):
        return None, None
    values = [_values(vote) for vote in votes]
    of_snow = max(snow_in(cm) for cm in _snows_cm(values, False))
    cold = _is_cold(values)
    number = max(snow_in(cm) for cm in _snows_cm(values, cold))
    if (part := max(_parts_in(at_least, values), default=number)) > number:
        return part, KNOWN_HOURS
    return number, COLD_WATER if number > of_snow else None


# The end of a reason when the number is made of water and not of snow.
WATER_AS_SNOW = (
    "is counted as snow, because it may be cold. That can include rain, so the real number can be "
    "lower or higher"
)


def of_weather(
    votes: Sequence[Vote], ski_day: date, now: datetime, at_least: Sequence[KnownSnow] = ()
) -> list[Caution]:
    """at_least goes into the two cautions for snow and into nothing else. So "Weather not
    known" comes from the votes alone."""
    known = weather_known(votes, ski_day, now)
    values = [_values(vote) for vote in votes]
    winds = [_mph(kmh) for vote in votes if (kmh := _wind_kmh(vote)) is not None]
    rains = [v[3] for v in values if v[3]]
    # A missing value is cold.
    cold = not known or _is_cold(values)
    snows_cm = _snows_cm(values, cold)
    snows = [snow_in(cm) for cm in snows_cm]
    some_snow = not known or any(cm > 0 for cm in snows_cm)
    parts_in = _parts_in(at_least, values)
    plain = [*(snow_in(cm) for cm in _snows_cm(values, False)), *_parts_in(at_least)]

    def meet(numbers: list[Decimal], code: str) -> int:
        return sum(1 for number in numbers if number >= NUMBERS[code].limit)

    def add_snow(code: str, name: str, reason: str) -> None:
        """The highest number counts. Only a vote is counted as a vote."""
        if not meet(snows + parts_in, code):
            return
        most = max(snows + parts_in)
        if most > max(snows, default=Decimal(-1)):
            if most > max(_parts_in(at_least), default=Decimal(-1)):
                reason += (
                    ". Some hours of this forecast are missing. The water of its other hours "
                    + WATER_AS_SNOW
                )
            else:
                reason += ". It is at least this much: some hours of this forecast are missing"
        elif most > max(plain, default=Decimal(-1)):
            # Water is in the number: one forecast has a cold hour, or one is missing.
            reason += ". The water of this forecast " + WATER_AS_SNOW
        found.append(_make(code, name, reason, most, meet(snows, code)))

    found: list[Caution] = []
    strong = meet(winds, "strong_wind")
    # The design has 20 cm when the wind is weak and it is warm. The app cannot
    # see the old snow surface, so the more careful 10 cm always counts.
    add_snow("new_snow", "New snow", "New snow in three days")
    add_snow("much_new_snow", "Much new snow", "A large amount of new snow in three days")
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
        reason = (
            "A value is missing, too old, for another day or other hours, "
            "or it does not fit the other values"
        )
        found.append(_make("weather_not_known", "Weather not known", reason))
    return found


def of_terrain(max_slope_deg: float, has_slope_above: bool, harder_near: bool) -> list[Caution]:
    """Only for a place whose line has our class. Without it, nothing of ours on the
    terrain shows."""
    found = []
    steepest = steepness(max_slope_deg)
    if steepest >= NUMBERS["steep_ground"].limit:
        # One caution for both: the limit for slabs, and the one for ground of 30 degrees close by.
        reason = (
            "Slab avalanches can start on ground this steep. "
            f"{words.GROUND_OF_30} {words.SHORT_PARTS}"
        )
        found.append(_make("steep_ground", "Steep ground", reason, steepest))
    elif steepest >= NUMBERS["slope_from_18"].limit:
        reason = "The terrain data can miss a short part that is steeper"
        found.append(_make("slope_from_18", "Slope of 18 degrees or more", reason, steepest))
    if has_slope_above:
        reason = f"An avalanche from a slope above can reach this place. {words.SHORT_PARTS}"
        found.append(_make("slope_above", "Slope above", reason))
    if harder_near and shared.HARDER_NEAR_ADDS_A_CAUTION:
        name = "Challenging or complex terrain within 390 ft"
        reason = "It is in this place or less than 390 ft away, or the ground there has no data"
        found.append(_make("harder_terrain_near", name, reason))
    return found


def slope_is_known(value: object) -> bool:
    return is_number(value) and 0 <= value <= 90


def terrain_fits(model: int | None, max_slope_deg: float | None, above: str) -> bool:
    """Can the class, the slope and the slope above be true together? If not, the
    terrain of the place is "No data". The first match counts.

    `model` is the hardest class before the margin. Each harder class that passes
    has a caution that says why: a slope above, steep ground, or 18 degrees. Or the slope
    above is not known: then the class shows, because it is the harder one, with no rank.
    """
    if model is None or not slope_is_known(max_slope_deg):
        return False  # 1. an input is missing
    slope = steepness(max_slope_deg)
    if model == SIMPLE:
        return True  # 2.
    if above == slopes.YES:
        return True  # 3.
    if slope >= NUMBERS["steep_ground"].limit:
        return True  # 4.
    if model == CHALLENGING and slope >= NUMBERS["slope_from_18"].limit:
        return True  # 5.
    return above == slopes.NOT_KNOWN  # 6. and 7.
