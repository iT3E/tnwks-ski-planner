"""The rules of the resort call and its score (Design Doc, section 4.1.2).

Pure functions: no network, no clock, no database. Each limit is a constant
with the section of the design that sets it. Snow is in inches: each vote
comes in with the one decimal of units.snow_in, and the rule never rounds a
vote again. The limits stay fixed for the
first 30 days, so a change to one of them needs a new RULES_VERSION and a
change of the design.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from . import units
from .snow import SNOW_CM_PER_MM

# Version 2: the limits in inches, and no backing by a center with too little
# snow at its best resort.
RULES_VERSION = "2"

# Section 4.1.2: five weather centers vote, and each center has one vote.
CENTERS = ("ecmwf", "noaa", "canada", "dwd", "ukmo")
RIVAL = "nbm"  # reads along for the score, and never votes

# Section 4.1.2, step 3 of the call.
BACKER_SHARE_OF_BEST = Decimal("0.5")
CLOSE_IN = Decimal("2.0")
CLOSE_SHARE = Decimal("0.25")
# Step 4 of the call, and the first case with no pick. A center with less than
# this at its best resort backs nobody, and its vote still counts.
FLOOR_IN = Decimal("2.0")
# Step 5 of the call. The table of confidence uses the same number for high.
ENOUGH_BACKERS = 4
# Section 4.1.2, the table of confidence.
MEDIUM_BACKERS = 3
VOTES_NEEDED = 3
REPORT_MAX_AGE = timedelta(hours=24)
MISS_FACTOR = 2
CONFIDENCE = ("low", "medium", "high")

# Section 4.1.4, rounding.
DRIVE_ROUNDING_MIN = 5
CLOSE_TO_LIMIT_MIN = 20

# A drive that the router says does not exist. It is past each limit.
NO_ROUTE = 10**6

OPEN, CLOSED, NOT_KNOWN = "open", "closed", "not_known"

# The steps of confidence, one for each line of the table in 4.1.2, and the
# line on the pass status in 4.1.4.
STEP_REPORT = "report_old_or_contradicts_itself"
STEP_MISSED = "missed_yesterday"
STEP_OPEN = "open_status_not_known"
STEP_PASS = "pass_status_not_known"

# Outcomes. The first three are in the design. The others are cases where the
# app lacks an input, and the design names no text for them.
PICK = "pick"
NO_NEW_SNOW = "no_new_snow"
NO_RESORT_IN_LIMITS = "no_resort_in_limits"
NO_OPEN_RESORT = "no_open_resort"
NO_PEOPLE = "no_people"
DRIVES_NOT_KNOWN = "drives_not_known"
NO_FORECAST = "no_forecast"


@dataclass(frozen=True)
class Resort:
    """What the rule knows about one resort for one day."""

    id: str
    votes: Mapping[str, Decimal | None]  # inches, from units.snow_in
    # Minutes for each person, rounded up. None is a drive that nobody knows.
    drives: Mapping[str, int | None]
    open_status: str = NOT_KNOWN
    pass_status_known: bool = False
    report_doubtful: bool = False
    missed_yesterday: bool = False
    rival_in: Decimal | None = None


@dataclass
class Row:
    """The result for one resort. The page shows it beside the call."""

    id: str
    removed: str | None = None  # closed, over_limit or drive_not_known
    median_in: Decimal | None = None
    votes_arrived: int = 0
    backers: list[str] = field(default_factory=list)
    kept: bool = False
    longest_drive_min: int | None = None
    rank: int = 0


@dataclass
class Call:
    outcome: str
    rows: list[Row]
    pick: str | None = None
    nearest: str | None = None
    confidence: str | None = None
    confidence_before_steps: str | None = None
    steps: list[str] = field(default_factory=list)
    # The best value of each center at the resorts that remain, in inches.
    best: dict[str, Decimal | None] = field(default_factory=dict)


def round_drive(seconds: float) -> int:
    """Minutes, up to the next 5 (section 4.1.4)."""
    step = DRIVE_ROUNDING_MIN * 60
    return int(-(-seconds // step)) * DRIVE_ROUNDING_MIN


def drive_state(minutes: int, limit: int) -> str:
    """What the group may see of the drive of one person (section 4.1.4)."""
    if minutes > limit:
        return "over_the_limit"
    if limit - minutes <= CLOSE_TO_LIMIT_MIN:
        return "close_to_the_limit"
    return "in_the_limit"


def backs(value: Decimal, best: Decimal) -> bool:
    """Is this value at least half of the best, and close to it? A best value
    below the floor backs nobody: all resorts get about nothing there."""
    if best < FLOOR_IN:
        return False
    close = max(CLOSE_IN, best * CLOSE_SHARE)
    return value >= best * BACKER_SHARE_OF_BEST and value >= best - close


def median_in(votes: Iterable[Decimal]) -> Decimal | None:
    """The middle value. With an even number of votes it can have two decimals,
    so it gets one decimal here: the floor then sees the number of the page."""
    values = list(votes)
    return units.tenth(median(values)) if values else None


def lower(level: str, steps: int) -> str:
    return CONFIDENCE[max(0, CONFIDENCE.index(level) - steps)]


def confidence(backers: int, votes_arrived: int) -> str:
    if votes_arrived < VOTES_NEEDED or backers < MEDIUM_BACKERS:
        return "low"
    return "high" if backers >= ENOUGH_BACKERS else "medium"


def steps_down(resort: Resort) -> list[str]:
    lines = (
        (STEP_REPORT, resort.report_doubtful),
        (STEP_MISSED, resort.missed_yesterday),
        (STEP_OPEN, resort.open_status == NOT_KNOWN),
        (STEP_PASS, not resort.pass_status_known),
    )
    return [name for name, applies in lines if applies]


def report_contradicts_itself(new_24h, new_48h, new_72h) -> bool:
    """More snow in a short time than in a longer time that contains it."""
    known = [v for v in (new_24h, new_48h, new_72h) if v is not None]
    return any(a > b for a, b in zip(known, known[1:], strict=False))


def report_is_old(report_time: datetime | None, now: datetime) -> bool:
    """A report with no time is old: nobody can tell that it is new."""
    return report_time is None or now - report_time > REPORT_MAX_AGE


def missed(forecast_in: float | Decimal, measured_in: float | Decimal) -> bool:
    """Was the forecast wrong by more than a factor of two? Two amounts that
    are both below the floor of 2 in are the same answer: not much new snow."""
    small, large = sorted((float(forecast_in), float(measured_in)))
    return large >= float(FLOOR_IN) and large > MISS_FACTOR * small


def _removed(resort: Resort, limits: Mapping[str, int]) -> str | None:
    if resort.open_status == CLOSED:
        return "closed"
    minutes = {p: resort.drives.get(p) for p in limits}
    if any(m is not None and m > limits[p] for p, m in minutes.items()):
        return "over_limit"
    if any(m is None for m in minutes.values()):
        return "drive_not_known"
    return None


def decide(resorts: Sequence[Resort], limits: Mapping[str, int]) -> Call:
    """The call for one day. limits holds the drive limit of each person."""
    by_id = {r.id: r for r in resorts}
    votes = {r.id: {c: v for c in CENTERS if (v := r.votes.get(c)) is not None} for r in resorts}
    rows = []
    for r in resorts:
        row = Row(id=r.id, votes_arrived=len(votes[r.id]))
        row.median_in = median_in(votes[r.id].values())
        # Step 1: remove each resort that is closed or past a limit.
        row.removed = _removed(r, limits)
        known = [r.drives.get(p) for p in limits]
        if known and None not in known and max(known) < NO_ROUTE:
            row.longest_drive_min = max(known)
        rows.append(row)
    remain = [row for row in rows if row.removed is None]

    # Step 2: the best value of each vote among the resorts that remain.
    best = {
        c: max((votes[row.id][c] for row in remain if c in votes[row.id]), default=None)
        for c in CENTERS
    }
    # Step 3: the backers.
    for row in remain:
        row.backers = [c for c, v in votes[row.id].items() if backs(v, best[c])]

    def by_drive(row: Row):
        drive = NO_ROUTE if row.longest_drive_min is None else row.longest_drive_min
        return drive, -(row.median_in or Decimal(0)), row.id

    call = Call(outcome=PICK, rows=rows, best=best)
    # Step 4: the floor.
    candidates = [r for r in remain if r.median_in is not None and r.median_in >= FLOOR_IN]
    if not limits:
        call.outcome = NO_PEOPLE
    elif not remain:
        reasons = {row.removed for row in rows}
        if "drive_not_known" in reasons:
            call.outcome = DRIVES_NOT_KNOWN
        elif "over_limit" in reasons:
            call.outcome = NO_RESORT_IN_LIMITS
            near = [
                r for r in rows if r.removed == "over_limit" and r.longest_drive_min is not None
            ]
            call.nearest = min(near, key=by_drive).id if near else None
        else:
            call.outcome = NO_OPEN_RESORT
    elif all(row.median_in is None for row in remain):
        call.outcome = NO_FORECAST
    elif not candidates:
        call.outcome = NO_NEW_SNOW
    else:
        # Step 5: four or five backers, or else the most backers.
        most = max(len(row.backers) for row in candidates)
        needed = min(ENOUGH_BACKERS, most)
        for row in candidates:
            row.kept = len(row.backers) >= needed
        # Step 6: the shortest longest drive, then the higher median. The ID is
        # last, so that the same input always gives the same pick.
        chosen = min((row for row in candidates if row.kept), key=by_drive)
        call.pick = chosen.id
        call.confidence_before_steps = confidence(len(chosen.backers), chosen.votes_arrived)
        call.steps = steps_down(by_id[chosen.id])
        call.confidence = lower(call.confidence_before_steps, len(call.steps))

    order = sorted(rows, key=lambda r: (r.removed is not None, not r.kept, by_drive(r)))
    for n, row in enumerate(order, 1):
        row.rank = n
    return call


# --- the daily score --------------------------------------------------------


def much_water(water_mm: float) -> bool:
    """Section 4.1.2, the daily score: on a day with no pick, record if a
    station got the water of 2 in of snow or more. A station counts in steps of
    0.1 in of water, so this limit is often met exactly."""
    return units.snow_in(water_mm * SNOW_CM_PER_MM) >= FLOOR_IN


SCORED, SCORE_NO_PICK, SCORE_NO_STATION, SCORE_NO_DATA, SCORE_NO_WATER = (
    "scored",
    "no_pick",
    "no_station",
    "no_station_data",
    "no_new_water",
)
# The page showed no call at that time, so there is nothing to judge.
SCORE_TOO_OLD = "results_too_old"
# The page showed newer results, and the calls of that run are not in the storage.
SCORE_CALLS_MISSING = "calls_missing"


@dataclass(frozen=True)
class Score:
    picker: str
    status: str
    resort_id: str | None = None
    station_id: str | None = None
    water_mm: float | None = None
    best_water_mm: float | None = None
    ratio: float | None = None
    much_water: bool | None = None


def rivals(resorts: Sequence[Resort], rows: Sequence[Row]) -> dict[str, str | None]:
    """The resort that each other method would choose, from the same resorts:
    the highest median, NBM, and each single vote."""
    remain = {row.id: row for row in rows if row.removed is None}
    values: dict[str, dict[str, Decimal]] = {
        "highest_median": {i: r.median_in for i, r in remain.items() if r.median_in is not None},
        RIVAL: {r.id: r.rival_in for r in resorts if r.id in remain and r.rival_in is not None},
    }
    for c in CENTERS:
        values["vote:" + c] = {
            r.id: r.votes[c] for r in resorts if r.id in remain and r.votes.get(c) is not None
        }

    def best(of: dict[str, Decimal]) -> str | None:
        def key(i):
            drive = remain[i].longest_drive_min
            return -of[i], NO_ROUTE if drive is None else drive, i

        return min(of, key=key) if of else None

    return {picker: best(of) for picker, of in values.items()}


def score(
    picks: Mapping[str, str | None],
    station_of: Mapping[str, str | None],
    new_water_mm: Mapping[str, float | None],
) -> list[Score]:
    """The new water at the station of each pick, divided by the most at any
    station (section 4.1.2)."""
    known = {s: w for s, w in new_water_mm.items() if w is not None}
    most = max(known.values(), default=None)
    much = None if most is None else much_water(most)
    out = []
    for picker, resort in picks.items():
        station = station_of.get(resort) if resort else None
        water = known.get(station) if station else None
        if resort is None:
            status = SCORE_NO_PICK
        elif station is None:
            status = SCORE_NO_STATION
        elif water is None:
            status = SCORE_NO_DATA
        elif not most:
            status = SCORE_NO_WATER
        else:
            status = SCORED
        ratio = water / most if status == SCORED else None
        out.append(Score(picker, status, resort, station, water, most, ratio, much))
    return out
