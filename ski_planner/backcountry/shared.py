"""What the rules and the second check both use, so that they cannot differ on
it. check.py takes nothing else from the rules."""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from ski_planner.rules import CENTERS
from ski_planner.units import tenth

# The only names of an elevation band. A reader changes the names of its source
# into these. Any other name is not known, and is never "not this place".
BANDS = ("below_treeline", "near_treeline", "above_treeline")

# The Northwest Avalanche Center in our data: in a place, in a reading and in the
# list of the centers (places.py). The feed has its own name for it.
NWAC = "nwac"

# False takes the caution "harder_terrain_near" out of the rules and the check.
HARDER_NEAR_ADDS_A_CAUTION = True


def steepness(degrees: float) -> Decimal:
    """The one rounding of a slope: one decimal, and a half goes up."""
    return tenth(degrees)


def all_centers_voted(votes: Iterable) -> bool:
    """The one rule for which votes must be there: all five. A vote more than
    these is no fault, and it must be complete like the others."""
    return {vote.center for vote in votes} >= set(CENTERS)


def utc(at: datetime) -> datetime:
    return at.astimezone(UTC)


def age(then: datetime, now: datetime) -> timedelta:
    """In UTC. Two times of one time zone subtract as clock times, and that is
    one hour wrong when the clock changes between them."""
    return utc(now) - utc(then)
