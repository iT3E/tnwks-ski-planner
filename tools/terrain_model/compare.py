"""Our run against the public map, on one square. Pure functions, no packages.

The result has counts and a pass or a fail. It never has a class or a place.
"""

from collections.abc import Iterable

# The legend of the public map. A clear pixel has no color.
COLORS = {
    (0x2E, 0x9E, 0x3E): 1,
    (0x2F, 0x6F, 0xD6): 2,
    (0x11, 0x11, 0x11): 3,
    (0xCC, 0x2B, 0x8F): 4,
}
CLEAR = 0  # version 3.0: no avalanche terrain. Version 2.0: no value
UNREADABLE = -1


def code_of(pixel: tuple[int, int, int, int]) -> int:
    """The class code of a pixel. Another color is not guessed."""
    *color, alpha = pixel
    return CLEAR if alpha == 0 else COLORS.get(tuple(color), UNREADABLE)


def summary(ours: Iterable[int | None], public: Iterable[int], min_share: float) -> dict:
    """Counts of equal cells. No value of ours is CLEAR, as on the public map.

    A pixel that cannot be read counts as not equal, so it can only fail."""
    cells = equal = easier = unreadable = 0
    for mine, theirs in zip(ours, public, strict=True):
        mine = CLEAR if mine is None else mine
        cells += 1
        unreadable += theirs == UNREADABLE
        equal += mine == theirs
        easier += theirs != UNREADABLE and mine < theirs
    share = equal / cells if cells else 0.0
    return {
        "cells": cells,
        "equal": equal,
        "ours_easier": easier,
        "ours_harder": cells - equal - easier - unreadable,
        "public_unreadable": unreadable,
        "share_equal": round(share, 4),
        "pass": bool(cells) and share >= min_share,
    }


def verdict(versions: dict[str, dict], peak_mib: float, limit_mib: float) -> dict:
    """Both versions must match, and the memory must stay below the limit."""
    memory = 0 < peak_mib < limit_mib
    return {
        "versions": versions,
        "peak_memory_mib": round(peak_mib),
        "memory_limit_mib": limit_mib,
        "memory_pass": memory,
        "pass": memory
        and set(versions) == {"v2", "v3"}
        and all(v["pass"] for v in versions.values()),
    }
