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
# From here on, the chunks of a flow tile are the same with 2 and with 4 processes.
SAME_CHUNKS_FROM = CHUNK_CELLS * PROCESSES
KEPT_BYTES = 13 * 4  # for each cell of a chunk
# The arrays that one process works on, for each cell. Our own number, on the
# high side: version 2.0 itself counts with 10 arrays for one process.
WORK_BYTES = 20 * 8
PROCESSES_V2 = 8

# For the minutes. The code does not tell what the ground outside the trial is like,
# so each part of it counts twice. Our own number.
DENSER = 2
# For each more flow tile of version 3.0, and each of its two scenarios: the files of
# the tile and the start of the processes. Our own number, on the high side.
TILE_MINUTES = 1

# What version 3.0 writes in its log for each step, and our word for it.
STEPS_V3 = {"1": "input", "2": "start zones", "3": "runout", "4": "classes", "5": "colors"}
SCENARIOS = ("frequent", "extreme")
RUNOUT_FILES = ("zDelta", "routFluxSum", "fpTravelAngleMax")

# The end of a fault may be shown for these. Of all others, only the name.
PLAIN_FAULTS = {
    "FileNotFoundError",
    "HTTPError",
    "ImportError",
    "MemoryError",
    "ModuleNotFoundError",
    "PermissionError",
    "URLError",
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
    """The counts in the log of the flow of version 3.0, and nothing else. It has one
    line of each kind for each flow tile and scenario."""
    cells = [int(x) for x in re.findall(r"Number of release cells: (\d+)", said)]
    used = re.findall(r"Cores/Processes/Chunks: \d+/(\d+)/(\d+)", said)
    if not cells or not used:
        return {}
    return {
        "release_cells": max(cells),
        "least_release_cells": min(cells),
        "chunks": max(int(x) for _, x in used),
        "processes": min(int(x) for x, _ in used),
    }


def fault_v3(counts: dict, cores: int) -> None:
    """Version 3.0 without a start cell, or with less than all cores."""
    if "release_cells" not in counts:
        raise SystemExit("version 3.0: its log has no counts of the flow")
    if counts["release_cells"] < 1:
        raise SystemExit("version 3.0: no start cell")
    if counts["processes"] != cores:
        raise SystemExit("version 3.0: the flow did not use all cores")


def old_minutes(trial: dict, sides: dict) -> float:
    """The first estimate: for version 3.0, the time grows with all cells of all flow
    tiles, and for version 2.0 with the area."""
    small, large = sides["v2"]
    minutes = trial["v2"]["minutes"] * large**2 / small**2
    small, large = (sum(flow_tiles(side)) for side in sides["v3"])
    return minutes + trial["v3"]["minutes"] * large / small


def more_work(small: int, large: int) -> float:
    """How much more a grid has of all that grows with the ground, as start cells."""
    return 1 + DENSER * (large**2 / small**2 - 1)


def new_minutes(trial: dict, sides: dict) -> float:
    """The estimate from what the code does. docs/terrain-model.md has the lines."""
    v2, v3 = trial["v2"], trial["v3"]
    if "classes_minutes" not in v2:
        raise SystemExit("version 2.0: the minutes of its classes are missing")
    # Version 2.0 compares the whole grid once for each patch of its map. All else
    # grows with the cells or the start cells.
    small, large = sides["v2"]
    more = more_work(small, large)
    patches = v2["classes_minutes"] * more * large**2 / small**2
    minutes = max(0, v2["minutes"] - v2["classes_minutes"]) * more + patches
    # Version 3.0 works on each start cell once, also where the tiles overlap. For
    # each one, and for each chunk, it makes and adds arrays as large as the tile.
    small, large = sides["v3"]
    more = more_work(small, large)
    tiles, one = flow_tiles(large), flow_tiles(small)
    parts = PROCESSES * len(tiles) + v3["release_cells"] * more / CHUNK_CELLS
    more = max(more, min(parts, MOST_CHUNKS * len(tiles)) / v3["chunks"])
    minutes += v3["minutes"] * more * max(tiles) / max(one)
    return minutes + 2 * TILE_MINUTES * (len(tiles) - len(one))


def full_square(trial: dict, sides: dict) -> dict:
    """Minutes and memory of the full square, from the trial.

    sides has the cells of one side, as (tile, full), for each version. The new
    estimate decides. The old one is only shown. A missing number is a fault."""
    old, new = old_minutes(trial, sides), new_minutes(trial, sides)
    minutes = {
        "minutes_old_estimate": math.ceil(old),
        "minutes_new_estimate": math.ceil(new),
        "minutes": math.ceil(new),
    }
    small, large = sides["v2"]
    memory = {
        "v2": trial["v2"]["peak_memory_mib"]
        + PROCESSES_V2 * WORK_BYTES * (large**2 - small**2) / 2**20
    }
    small, large = (flow_tiles(side) for side in sides["v3"])
    v3 = trial["v3"]
    share = v3["release_cells"] / max(small)
    kept = chunks(share * max(large)) * max(large) - v3["chunks"] * max(small)
    work = (PROCESSES + 1) * WORK_BYTES * (max(large) - max(small))
    memory["v3"] = v3["peak_memory_mib"] + (kept * KEPT_BYTES + work) / 2**20
    return {**minutes, "memory_mib": round(MARGIN * max(memory.values()))}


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


def step_v3(said: str) -> str:
    """The step in which version 3.0 stopped, in our words. Empty if unknown."""
    parts = re.split(r"\bStep ([1-5]): ", said)
    if len(parts) < 3:
        return ""
    scenarios = re.findall(r"(?:Running|Computing) (frequent|extreme) ", parts[-1], re.IGNORECASE)
    words = [f"step {parts[-2]} of 5", STEPS_V3[parts[-2]]]
    return ", ".join(words + [x.lower() for x in scenarios[-1:]])


def raster_v3(record: dict) -> str:
    """The path of the classes, from the record that version 3.0 writes of its run
    (run_*_manifest.json). It does not return the path.

    When the runout of one scenario breaks, version 3.0 only logs it, and makes the
    classes from the other one. Such a result is not the model, so it is a fault."""
    outputs = record.get("outputs") or {}
    wrong = []
    if record.get("status") != "completed" or not outputs:
        wrong.append("its record of the run has no end")
    else:
        for scenario in SCENARIOS:
            zones = (outputs.get("pra") or {}).get(scenario)
            runout = (outputs.get("runout") or {}).get(scenario) or {}
            if not zones:
                wrong.append(f"no start zones, {scenario}")
            if not runout:
                wrong.append(f"no runout, {scenario}")
            elif runout.get("status") != "success":
                wrong.append(f"the runout broke, {scenario}")
            elif not all(runout.get(name) for name in RUNOUT_FILES):
                wrong.append(f"the runout has no result, {scenario}")
        if not outputs.get("ates_raster"):
            wrong.append("no classes were made")
    if wrong:
        raise SystemExit("version 3.0: " + "; ".join(wrong))
    return outputs["ates_raster"]


def counts_v2(said: str, processes: int) -> dict:
    """The start cells of version 2.0, and the parts of them: made and expected.

    With fewer parts than expected, it has left out the start zones at the east
    edge. That is how the program is, so it is a count for the reader."""
    cells = re.search(r"Number of release pixels: +(\d+)", said)
    made = re.search(r"(\d+) Processes started", said)
    most = re.search(r"Max\. Nr\. of Processes = (\d+)", said)
    found = {"release_cells": int(cells[1])} if cells else {}
    if made and most:
        found |= {"parts": int(made[1]), "parts_expected": min(4 * processes, int(most[1]))}
    return found


def fault_v2(said: str, counts: dict) -> None:
    """The program only prints a fault, and ends as if all was well. Without a forest
    that it can read, it goes on with no forest. Both are a fault here, and so is a
    run without a start cell."""
    if "Calculation finished" not in said:
        raise SystemExit("version 2.0: the flow ended with no result")
    if "Forest Layer ok!" not in said:
        raise SystemExit("version 2.0: the flow did not read the forest")
    if "parts" not in counts or "release_cells" not in counts:
        raise SystemExit("version 2.0: the flow does not say its parts and start cells")
    if counts["release_cells"] < 1:
        raise SystemExit("version 2.0: no start cell")


def fault(said: str) -> str:
    """Where a program of others stopped. Its own words could have a value of the
    map, and the log is public, so only plain faults keep them."""
    places = re.findall(r'^ *File "([^"]+)", line (\d+)', said, re.MULTILINE)[-6:]
    ends = re.findall(r"^(?:[\w.]+\.)?(\w+)(: .*)?$", said, re.MULTILINE)
    named = [(name, rest) for name, rest in ends if re.search("(Error|Exception|Exit)$", name)]
    name, rest = named[-1] if named else ("a fault without a name", "")
    lines = [f"{path.rsplit('/', 1)[-1]}, line {line}" for path, line in places]
    return "\n".join([*lines, name + (rest[:300] if name in PLAIN_FAULTS else "")])
