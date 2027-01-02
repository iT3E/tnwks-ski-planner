"""Resort or backcountry: the call for one day (docs/day-call.md).

Pure functions: no network, no clock, no database. It compares one resort, the pick of the
resort rule or else the closest one, with the closest tour that fits. It never looks for the
best tour. Three things come before the sum, so no weight can change them: a High is a resort
day with no tour, a group without gear and training has no tour, and a day without a rating and
a rank is never a go.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from . import rules

# The start values of the rule. "matters" is one time this size.
SNOW_EDGE_IN = Decimal(2)
SNOW_DOUBLE_IN = Decimal(6)
DRIVE_EDGE_MIN = 30
GUST_MPH = 40
FORECASTS_NEEDED = rules.VOTES_NEEDED  # on both sides, for the snow
CLEAR_EDGE = 2

CONSIDERABLE, HIGH, EXTREME = 3, 4, 5
# As in the lists. The rules of the avalanche part are not read here, and a test compares both.
NO_CALL_TODAY = "No call for this day"

NO, MATTERS, A_LOT = "no", "matters", "a_lot"
TIMES = {NO: 0, MATTERS: 1, A_LOT: 2}

SNOW, DRIVE, WIND = "new_snow", "drive", "wind"
DANGER, WEEKEND, TICKET = "avalanche_danger", "weekend_or_holiday", "ticket_cost"
LABELS = {
    SNOW: "New snow",
    DRIVE: "Drive",
    WIND: "Wind",
    DANGER: "Avalanche danger",
    WEEKEND: "Weekend or holiday",
    TICKET: "Ticket cost",
}
DEFAULT_WEIGHTS = {
    SNOW: MATTERS,
    DRIVE: MATTERS,
    WIND: MATTERS,
    DANGER: MATTERS,
    WEEKEND: NO,
    TICKET: NO,
}

RESORT, BACKCOUNTRY = "resort", "backcountry"
# "backcountry_if" is no go: at least one condition is open.
BACKCOUNTRY_IF, CLOSE, NO_CALL = "backcountry_if", "close", "no_call"

COMPARED = "compared"
HIGH_DANGER, GROUP_NOT_READY = "high_danger", "group_not_ready"
NO_TOUR_FITS, NO_RESORT, NOTHING = "no_tour_fits", "no_resort", "nothing_in_reach"
DRIVES_NOT_KNOWN = "drives_not_known"

KINDS = ("gentler", "chill", "workout", "fresh", "any")
CHILL_CLIMB_FT, WORKOUT_CLIMB_FT = 1500, 3000
FRESH_IN = 4


@dataclass(frozen=True)
class Resort:
    id: str
    drive_min: int  # the longest one of the group
    votes: Mapping[str, Decimal | None]
    gusts: Mapping[str, int | None]


@dataclass(frozen=True)
class Tour:
    place: str
    route: str
    drive_min: int  # the longest one of the group
    votes: Mapping[str, Decimal | None]
    gusts: Mapping[str, int | None]


@dataclass(frozen=True)
class Danger:
    """What the lists of the avalanche part say about one place on one day."""

    state: str = "not_known"  # ranked, not_ranked, high or not_known
    level: int | None = None
    until: datetime | None = None

    @property
    def is_high(self) -> bool:
        return self.state == "high"

    @property
    def can_go(self) -> bool:
        """Only a place with a rank, and a level that is known and under High."""
        return self.state == "ranked" and self.level in (1, 2, CONSIDERABLE)


@dataclass(frozen=True)
class Fact:
    factor: str
    weight: str
    side: str | None = None
    size: int = 0
    missing: bool = False
    resort: object = None
    tour: object = None


@dataclass(frozen=True)
class Call:
    call: str
    reason: str
    facts: tuple[Fact, ...] = ()
    conditions: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    # The call again with each forecast alone.
    each: Mapping[str, str] = field(default_factory=dict)

    @property
    def score(self) -> int:
        """Over 0 helps the tour, under 0 the resort."""
        return sum(f.size if f.side == BACKCOUNTRY else -f.size for f in self.facts if f.side)

    @property
    def edge(self) -> str | None:
        if self.reason != COMPARED or not self.score:
            return None
        return "clear" if abs(self.score) >= CLEAR_EDGE else "small"

    @property
    def others(self) -> int:
        """How many forecasts alone give another call."""
        return sum(call != self.call for call in self.each.values())


# --- the tour ------------------------------------------------------------------


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def fits(kind: str, route: Mapping, weather: Mapping | None) -> bool:
    """If a route fits the kind of day, as on the page. What is not known never fits."""
    climb = (route.get("climb") or {}).get("ft")
    terrain = (route.get("terrain_class") or {}).get("class")
    if kind == "gentler":
        return terrain == "simple"
    if kind == "chill":
        is_low = _is_number(climb) and climb <= CHILL_CLIMB_FT
        return is_low and terrain in ("simple", "challenging")
    if kind == "workout":
        return _is_number(climb) and climb >= WORKOUT_CLIMB_FT
    if kind == "fresh":
        fresh = ((weather or {}).get("fresh_snow_in") or {}).get("median")
        gust = strongest(gusts_of(weather))
        return _is_number(fresh) and fresh >= FRESH_IN and gust is not None and gust < GUST_MPH
    return kind == "any"


def gusts_of(weather: Mapping | None) -> dict[str, int | None]:
    """The strongest gust of the whole date, for each forecast."""
    forecasts = (weather or {}).get("forecasts") or {}
    return {c: (forecasts.get(c) or {}).get("gust_mph") for c in rules.CENTERS}


def strongest(gusts: Mapping[str, int | None]) -> int | None:
    return max((g for g in gusts.values() if g is not None), default=None)


def danger_of(part: Mapping | None, place: str, now: datetime) -> Danger:
    """The danger at a place, from the finished lists of this day. Every doubt is "not known",
    and a High counts first, also in a list that is not good for anything else."""
    if not part:
        return Danger()
    items = [
        item
        for name in ("ranked", "high_or_extreme", "not_ranked")
        for item in part.get(name) or ()
        if item["place"] == place
    ]
    found = [_danger(item, now) for item in items]
    if high := next((d for d in found if d.is_high), None):
        return high
    if len(found) != 1 or part.get("list_missing") or part.get("failed_checks"):
        return Danger()
    one = found[0]
    if one.state == "ranked" and (part.get("call") or {}).get("text") in (None, "", NO_CALL_TODAY):
        return replace(one, state="not_ranked")
    return one


def _danger(item: Mapping, now: datetime) -> Danger:
    if item.get("high"):
        return Danger("high", None, _time(item.get("remove_after")))
    level = (item.get("published") or {}).get("danger")
    until = _time(item.get("remove_after"))
    if isinstance(level, bool) or level not in (1, 2, CONSIDERABLE, HIGH, EXTREME):
        return Danger()
    if until is not None and until <= now:
        return Danger()
    if level >= HIGH:
        return Danger("high", level, until)
    if until is None:
        return Danger()
    rank, rank_until = item.get("rank"), _time(item.get("remove_rank_after"))
    if rank is None or rank_until is None or rank_until <= now:
        return Danger("not_ranked", level, until)
    return Danger("ranked", level, min(until, rank_until))


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def closest(tours: Sequence[tuple[Tour, Danger]]) -> tuple[Tour, Danger] | None:
    """The shortest drive. Two with the same drive: the one that says more against a tour
    comes first, so that an equal drive never hides a High."""

    def key(one: tuple[Tour, Danger]):
        tour, danger = one
        against = 9 if danger.is_high else 8 if danger.level is None else danger.level
        return tour.drive_min, -against, danger.can_go, tour.place, tour.route

    return min(tours, key=key, default=None)


# --- the calendar --------------------------------------------------------------


def is_weekend_or_holiday(day: date) -> bool:
    """A Saturday, a Sunday or a US federal holiday. It says nothing about how many people
    come: there is no source for that."""
    if day.weekday() >= 5:
        return True
    return any(day in _holidays(year) for year in (day.year, day.year + 1))


def _holidays(year: int) -> set[date]:
    """5 U.S.C. 6103. A fixed date on a Saturday is free on the Friday before, and one on a
    Sunday on the Monday after."""

    def nth(month: int, weekday: int, n: int) -> date:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))

    fixed = [date(year, m, d) for m, d in ((1, 1), (6, 19), (7, 4), (11, 11), (12, 25))]
    shift = {5: -1, 6: 1}
    last_of_may = date(year, 5, 31)
    return {
        *(d + timedelta(days=shift.get(d.weekday(), 0)) for d in fixed),
        nth(1, 0, 3),
        nth(2, 0, 3),
        last_of_may - timedelta(days=last_of_may.weekday()),
        nth(9, 0, 1),
        nth(10, 0, 2),
        nth(11, 3, 4),
    }


# --- the sum -------------------------------------------------------------------


def times(factor: str, weight: str) -> int:
    """How often a factor counts. The danger counts one time at least."""
    return max(1, TIMES[weight]) if factor == DANGER else TIMES[weight]


def _snow(resort: Resort, tour: Tour, needed: int) -> tuple:
    both = [
        c
        for c in rules.CENTERS
        if resort.votes.get(c) is not None and tour.votes.get(c) is not None
    ]
    if len(both) < needed:
        return None, 0, True, None, None
    here, there = (rules.median_in(s.votes[c] for c in both) for s in (resort, tour))
    more = there - here
    size = 2 if abs(more) >= SNOW_DOUBLE_IN else 1 if abs(more) >= SNOW_EDGE_IN else 0
    return (BACKCOUNTRY if more > 0 else RESORT), size, False, here, there


def _drive(resort: Resort, tour: Tour) -> tuple:
    shorter = resort.drive_min - tour.drive_min
    size = int(abs(shorter) >= DRIVE_EDGE_MIN)
    side = BACKCOUNTRY if shorter > 0 else RESORT
    return side, size, False, resort.drive_min, tour.drive_min


def _wind(resort: Resort, tour: Tour) -> tuple:
    gust = strongest(tour.gusts)
    size = int(gust is not None and gust >= GUST_MPH)
    return RESORT, size, gust is None, strongest(resort.gusts), gust


def _level(danger: Danger) -> tuple:
    return RESORT, int(danger.level == CONSIDERABLE), danger.level is None, None, danger.level


def facts(
    resort: Resort,
    tour: Tour,
    danger: Danger,
    weights: Mapping[str, str],
    day: date,
    passes: Sequence[str] | None,
    needed: int = FORECASTS_NEEDED,
) -> tuple[Fact, ...]:
    free = is_weekend_or_holiday(day)
    has_pass = None if passes is None else resort.id in passes
    found = {
        SNOW: _snow(resort, tour, needed),
        DRIVE: _drive(resort, tour),
        WIND: _wind(resort, tour),
        DANGER: _level(danger),
        WEEKEND: (BACKCOUNTRY, int(free), False, free, None),
        TICKET: (BACKCOUNTRY, int(has_pass is False), has_pass is None, has_pass, None),
    }
    out = []
    for factor, (side, size, missing, here, there) in found.items():
        counted = 0 if missing else size * times(factor, weights[factor])
        out.append(
            Fact(factor, weights[factor], side if counted else None, counted, missing, here, there)
        )
    return tuple(out)


def _conditions(danger: Danger, is_ready: bool | None) -> tuple[str, ...]:
    return (
        *(() if danger.can_go else ("danger_not_known",)),
        *(() if is_ready is True else ("group_not_answered",)),
    )


def decide(
    resort: Resort | None,
    tour: Tour | None,
    danger: Danger,
    weights: Mapping[str, str],
    day: date,
    is_ready: bool | None,
    passes: Sequence[str] | None = None,
    needed: int = FORECASTS_NEEDED,
) -> Call:
    """The call for one day. "is_ready": everyone has avalanche gear and training."""
    if tour is None:
        return Call(NO_CALL, NOTHING) if resort is None else Call(RESORT, NO_TOUR_FITS)
    if danger.is_high:
        return Call(RESORT, HIGH_DANGER)
    if is_ready is False:
        return Call(RESORT, GROUP_NOT_READY)
    open_points = _conditions(danger, is_ready)
    if resort is None:
        return Call(NO_CALL, NO_RESORT, conditions=open_points)
    found = facts(resort, tour, danger, weights, day, passes, needed)
    out = Call(CLOSE, COMPARED, found, open_points, _warnings(found, danger))
    if out.score > 0:
        return replace(out, call=BACKCOUNTRY_IF if open_points else BACKCOUNTRY)
    return replace(out, call=RESORT) if out.score < 0 else out


def _warnings(found: Sequence[Fact], danger: Danger) -> tuple[str, ...]:
    by = {f.factor: f for f in found}
    more = not by[SNOW].missing and by[SNOW].tour > by[SNOW].resort
    missing = any(f.missing and f.weight != NO and f.factor != DANGER for f in found)
    return (
        *(("snow_raises_danger",) if more else ()),
        *(("considerable",) if danger.level == CONSIDERABLE else ()),
        *(("facts_missing",) if missing else ()),
    )


def with_each_forecast(call: Call, resort: Resort | None, tour: Tour | None, *rest, **more) -> Call:
    """The same two places again, with the snow and the gusts of one forecast at a time."""
    if call.reason != COMPARED:
        return call
    both = [
        c
        for c in rules.CENTERS
        if resort.votes.get(c) is not None and tour.votes.get(c) is not None
    ]
    if len(both) < FORECASTS_NEEDED:
        return call

    def alone(side, c: str):
        return replace(side, votes={c: side.votes[c]}, gusts={c: side.gusts.get(c)})

    each = {
        c: decide(alone(resort, c), alone(tour, c), *rest, **{**more, "needed": 1}).call
        for c in both
    }
    return replace(call, each=each)
