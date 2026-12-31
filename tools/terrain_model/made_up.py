"""A made-up hill, for a quick run of both versions from start to end.

No map and no real place is in it. It is one long slope: flat ground, a steep band
that can release, a run-out and a valley with forest. Pure functions, no packages.
"""

import math

SIZE_M = 2000
BUFFER_M = 500  # shorter than the frozen one, so that the check takes minutes
WEST, SOUTH = 500000, 5000000
WAVE_M = 600
# From the north edge: where a part starts, and its fall for each meter.
PARTS = ((0, 0.09), (900, 0.84), (1050, 0.20), (1500, 0.05))
TREES_FROM_M = 1600
TREES_PERCENT = 60


def square(real: dict) -> dict:
    """In the same map projection as the real one."""
    return {
        "name": "a made-up hill",
        "crs": real["crs"],
        "west": WEST,
        "south": SOUTH,
        "size_m": SIZE_M,
    }


def height(east: float, down: float) -> float:
    """Meters, for a point east of the west edge and down from the north edge."""
    found = 2200 + 10 * math.sin(2 * math.pi * east / WAVE_M)
    ends = [start for start, _ in PARTS[1:]] + [math.inf]
    for (start, fall), end in zip(PARTS, ends, strict=True):
        found -= fall * (min(max(down, start), end) - start)
    return found


def heights(side: int, cell_m: int) -> list[list[float]]:
    middle = [(n + 0.5) * cell_m for n in range(side)]
    return [[height(east, down) for east in middle] for down in middle]


def trees(side: int, cell_m: int) -> list[list[int]]:
    """Tree canopy in percent."""
    return [
        [TREES_PERCENT if (row + 0.5) * cell_m >= TREES_FROM_M else 0] * side for row in range(side)
    ]
