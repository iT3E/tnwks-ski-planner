"""The order of the places that share one rank number: by the longest drive (Design Doc,
section 4.1.3). docs/backcountry-page.md describes it.

The rank comes from the rules. Nothing here makes or changes one, and no order goes from one
rank number to another. The drives are the ones of one request, and nothing keeps them.
"""

import logging
from collections.abc import Mapping

from . import backcountry_check

log = logging.getLogger(__name__)


def make(part: Mapping, longest: Mapping[str, int | None]) -> list[dict]:
    """Each rank number that two or more places share. A place with no known longest drive
    is in "not_known": it has no position, and nobody guesses one."""
    numbers: dict[int, list[str]] = {}
    for row in part["ranked"]:
        numbers.setdefault(row["rank"], []).append(row["place"])
    ties = []
    for places in (numbers[n] for n in sorted(numbers) if len(numbers[n]) > 1):
        known = [p for p in places if longest.get(p) is not None]
        ties.append(
            {
                "places": sorted(known, key=lambda p: longest[p]),
                "not_known": [p for p in places if p not in known],
            }
        )
    return ties


def for_page(part: Mapping, longest: Mapping[str, int | None]) -> list[dict] | None:
    """None when there is no order that passed its check. The drives do not need it."""
    try:
        ties = make(part, longest)
        failed = backcountry_check.tie_faults(ties, part, longest)
    except Exception as e:  # noqa: BLE001  its text can hold a place
        log.warning("no order of the drives: %s", type(e).__name__)
        return None
    if failed:
        log.warning("a check of the order of the drives failed: %s", ", ".join(failed))
        return None
    return ties
