"""The trial on one small tile: what the full square would need.

Pure functions, no packages. Nothing here changes a setting of frozen.json, and
nothing here compares with the public map.
"""

import math
import re

TILE_M = 2000
# The stop rules. A full square above one of them does not start.
MOST_MINUTES = 300
MOST_MEMORY_MIB = 12 * 1024
MARGIN = 1.1  # on the memory. Our own number

# AvaFrame 1.13, com4FlowPy, with the settings that version 3.0 gives it. It cuts
# the grid into tiles that overlap, and the parent process keeps these arrays for
# each chunk until the tile is done.
FLOW_TILE_CELLS = 15000 // 30
FLOW_OVERLAP_CELLS = 6000 // 30
CHUNK_CELLS = 50
MOST_CHUNKS = 500
PROCESSES = 4
KEPT_BYTES = 13 * 4  # for each cell of a chunk
# The arrays that one process works on, for each cell. Our own number, on the
# high side: version 2.0 itself counts with 10 arrays for one process.
WORK_BYTES = 20 * 8
PROCESSES_V2 = 8

# The end of a fault may be shown for these. Of all others, only the name.
PLAIN_FAULTS = {
    "FileNotFoundError",
    "ImportError",
    "MemoryError",
    "ModuleNotFoundError",
    "PermissionError",
}


def tile(square: dict) -> dict:
    """The small tile in the middle of the square."""
    step = (square["size_m"] - TILE_M) // 2
    return {
        **square,
        "name": "2 km in the middle of the square",
        "west": square["west"] + step,
        "south": square["south"] + step,
        "size_m": TILE_M,
    }


def flow_tiles(side: int) -> list[int]:
    """The cells of each tile that com4FlowPy makes of a grid (tileRaster)."""
    widths, start, end = [], 0, 0
    while end < side:
        end = start + FLOW_TILE_CELLS
        widths.append(min(end, side) - start)
        start = end - 2 * FLOW_OVERLAP_CELLS
    return [a * b for a in widths for b in widths]


def chunks(release_cells: float) -> int:
    """The number of chunks of one tile (calculateMultiProcessingOptions)."""
    if release_cells <= PROCESSES:
        return max(1, math.ceil(release_cells))
    return min(MOST_CHUNKS, max(PROCESSES, int(release_cells / CHUNK_CELLS)))


def flow_counts(said: str) -> dict:
    """Two numbers from the log of the flow of version 3.0, and nothing else."""
    cells = [int(x) for x in re.findall(r"Number of release cells: (\d+)", said)]
    parts = [int(x) for x in re.findall(r"Cores/Processes/Chunks: \d+/\d+/(\d+)", said)]
    return {"release_cells": max(cells), "chunks": max(parts)} if cells and parts else {}


def full_square(trial: dict, sides: dict) -> dict:
    """Minutes and memory of the full square, from the trial.

    sides has the cells of one side, as (tile, full), for each version. The time
    grows with the cells that the flow works on. A missing number is a fault."""
    small, large = sides["v2"]
    minutes = trial["v2"]["minutes"] * large**2 / small**2
    memory = {
        "v2": trial["v2"]["peak_memory_mib"]
        + PROCESSES_V2 * WORK_BYTES * (large**2 - small**2) / 2**20
    }
    small, large = (flow_tiles(side) for side in sides["v3"])
    v3 = trial["v3"]
    minutes += v3["minutes"] * sum(large) / sum(small)
    share = v3["release_cells"] / max(small)
    kept = chunks(share * max(large)) * max(large) - v3["chunks"] * max(small)
    work = (PROCESSES + 1) * WORK_BYTES * (max(large) - max(small))
    memory["v3"] = v3["peak_memory_mib"] + (kept * KEPT_BYTES + work) / 2**20
    return {"minutes": round(minutes), "memory_mib": round(MARGIN * max(memory.values()))}


def verdict(trial: dict, sides: dict, bar_mib: float) -> dict:
    """The trial passes when the full square stays below both stop rules."""
    need = full_square(trial, sides)
    return {
        "versions": trial,
        "full_square": {
            **need,
            "limit_minutes": MOST_MINUTES,
            "limit_memory_mib": MOST_MEMORY_MIB,
            "may_miss_memory_bar": need["memory_mib"] >= bar_mib,
        },
        "pass": need["minutes"] <= MOST_MINUTES and need["memory_mib"] <= MOST_MEMORY_MIB,
    }


def fault(said: str) -> str:
    """Where a program of others stopped. Its own words could have a value of the
    map, and the log is public, so only plain faults keep them."""
    places = re.findall(r'^ *File "([^"]+)", line (\d+)', said, re.MULTILINE)[-6:]
    ends = re.findall(r"^(?:[\w.]+\.)?(\w+)(: .*)?$", said, re.MULTILINE)
    named = [(name, rest) for name, rest in ends if re.search("(Error|Exception|Exit)$", name)]
    name, rest = named[-1] if named else ("a fault without a name", "")
    lines = [f"{path.rsplit('/', 1)[-1]}, line {line}" for path, line in places]
    return "\n".join([*lines, name + (rest[:300] if name in PLAIN_FAULTS else "")])
