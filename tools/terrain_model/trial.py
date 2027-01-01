"""Stage 2: the minutes and the memory that the full square would need.

Pure functions, no packages. Nothing here changes a setting of frozen.json, and
nothing here compares with the public map. docs/terrain-model.md has the reasons.
"""

import math
import re

# The stop rules. A full square above one of them does not start.
MOST_MINUTES = 300
MOST_MEMORY_MIB = 12 * 1024
MARGIN = 1.1  # on the memory. Our own number
# What the sample cannot show, 0.7 GiB (unseen_mib)
LEAST_UNSEEN_MIB = 717

# AvaFrame 1.13, com4FlowPy, with the settings that version 3.0 gives it. It cuts
# the grid into tiles that overlap, and the start cells of a tile into chunks.
FLOW_TILE_CELLS = 15000 // 30
FLOW_OVERLAP_CELLS = 6000 // 30
CHUNK_CELLS = 50
PROCESSES = 4
# Two settings for the memory of the computer, not of the model. The parent process keeps
# the results of all chunks of a tile, and its own number of 500 needs more than 8 GiB.
# Freed memory goes back at once: each piece above this number of bytes.
MOST_CHUNKS = 200
RETURN_FROM_BYTES = 65536
SETTINGS_V3 = {"most_chunks": MOST_CHUNKS, "return_from_bytes": RETURN_FROM_BYTES}
# From here on, the chunks of a flow tile are the same with 2 and with 4 processes.
SAME_CHUNKS_FROM = CHUNK_CELLS * PROCESSES

# The sample, fixed before the run. The seed is the day on which we wrote this rule.
SEED = 20261231
KEPT = {"v2": 500, "v3": 12}  # start cells of each part
LEAST_SAMPLE = 5000  # start cells of each version. Below it, the sample is too small
RANGE = 1.96  # standard errors, for the high end of a range of 95%
WIDEST_RANGE = 0.1  # of the mean. Above it, the sample is too small
# All that is no start cell runs once, as in stage 3. One measure has no range, so it
# counts twice.
ONCE_COUNTS = 2
# The classes of version 2.0 go over the whole grid for each patch of the map. Few start
# cells do not give the real patches. So: a patch for each 20 cells of the grid, or the
# number in the sample, if that is higher.
MOST_PATCHES = 100_000
# Two runners are not equally fast. Stage 3 times its own machine first, so this is for
# what changes after that. Never lower it after a run of stage 2.
MACHINE = 1.25
SPEED_EACH = 5  # the speed check times every fifth start cell of the sample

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
        "flow_runs": len(used),
        "finished_runs": len(re.findall(r"finished +tile \d+ of \d+", said)),
        "all_chunks": sum(int(x) for _, x in used),
        "chunks_expected": sum(map(chunks, cells)),
    }


def fault_v3(counts: dict, cores: int, side: int) -> None:
    """Version 3.0 without a start cell, with less than all cores, or with a flow tile or
    a chunk that it did not work through. side is the cells of one side of its grid."""
    if "release_cells" not in counts:
        raise SystemExit("version 3.0: its log has no counts of the flow")
    if counts["release_cells"] < 1:
        raise SystemExit("version 3.0: no start cell")
    if counts["processes"] != cores:
        raise SystemExit("version 3.0: the flow did not use all cores")
    if not counts["flow_runs"] == counts["finished_runs"] == flow_runs("v3", side):
        raise SystemExit("version 3.0: a run of the flow is missing")
    if counts["all_chunks"] != counts["chunks_expected"]:
        raise SystemExit("version 3.0: the flow had other chunks than its start cells need")


def flow_runs(version: str, side: int) -> int:
    """How often the flow of a version runs."""
    return 1 if version == "v2" else len(SCENARIOS) * len(flow_tiles(side))


def fault_of_sample(version: str, runs: list, side: int, counts: dict) -> None:
    """Is the sample all that it should be? runs is the answer of flow_sample.read,
    and counts is what the program says of itself."""
    if len(runs) != flow_runs(version, side):
        raise SystemExit(f"{version}: a run of the flow is missing in the sample")
    cells = [sum(part["cells"] for part in run) for run in runs]
    if max(cells) != counts["release_cells"] or not min(cells):
        raise SystemExit(f"{version}: the sample has other start cells than the program")
    for run, whole in zip(runs, cells, strict=True):
        if version == "v3" and (whole < SAME_CHUNKS_FROM or len(run) != chunks(whole)):
            raise SystemExit("v3: a flow tile has other chunks than expected")
        for part in run:
            if len(part["seconds"]) != min(part["cells"], KEPT[version]):
                raise SystemExit(f"{version}: a part of the sample is missing")
            if any(x <= 0 for x in part["seconds"]) or (part["cells"] and part["clean_up"] <= 0):
                raise SystemExit(f"{version}: a time of the sample is wrong")
    if version == "v2" and len(runs[0]) != counts["parts"]:
        raise SystemExit("v2: the sample has other parts than the program")
    if sum(len(part["seconds"]) for run in runs for part in run) < LEAST_SAMPLE:
        raise SystemExit(f"{version}: the sample is too small")


def all_cells(runs: list) -> tuple[float, float]:
    """The seconds of all start cells on one core: the mean, and the high end of its
    range of 95%.

    The start cells of a part are chosen by chance, so its mean stands for the part.
    The error of the sum comes from the spread in each part (a stratified sample)."""
    total = error = 0.0
    for part in (part for run in runs for part in run if part["cells"]):
        cells, seconds = part["cells"], part["seconds"]
        n = len(seconds)
        mean = sum(seconds) / n
        total += cells * mean
        if n == cells:
            continue
        if n < 2:
            raise SystemExit("the sample is too small for a range")
        spread = sum((x - mean) ** 2 for x in seconds) / (n - 1)
        error += cells**2 * spread / n * (1 - n / cells)
    return total, total + RANGE * math.sqrt(error)


def wall(seconds: list[float], processes: int = PROCESSES) -> float:
    """How long a pool needs for its parts. pool.map hands them out in their order, in
    16 packs or fewer, and at the end some processes have nothing left to do."""
    pack = math.ceil(len(seconds) / (4 * processes))
    ends = [0.0] * processes
    for at in range(0, len(seconds), pack):
        ends[ends.index(min(ends))] += sum(seconds[at : at + pack])
    return max(ends)


def flow_minutes(runs: list) -> dict:
    """The minutes of all start cells with all processes, and of the few."""
    mean, high = all_cells(runs)
    if high - mean > WIDEST_RANGE * mean:
        raise SystemExit("the sample is too small: its range is too wide")
    parts = [
        [p["cells"] * sum(p["seconds"]) / len(p["seconds"]) if p["cells"] else 0.0 for p in run]
        for run in runs
    ]
    minutes = sum(map(wall, parts)) / 60
    few = [x for run in runs for part in run for x in part["seconds"]]
    clean_up = sum(wall([part["clean_up"] for part in run]) for run in runs) / 60
    return {
        "flow_runs": len(runs),
        "all_release_cells": sum(part["cells"] for run in runs for part in run),
        "sample_cells": len(few),
        "sample_minutes": round(sum(few) / PROCESSES / 60, 2),
        "flow_minutes": round(minutes, 1),
        "flow_minutes_high": round(minutes * high / mean, 1),
        "clean_up_minutes": round(clean_up, 2),
    }


def unseen_mib(version: str, runs: list) -> int:
    """The memory that the sample cannot show. Version 3.0 keeps one array of 4 bytes for
    each cell of the flow tile, for each start cell, until its chunk ends. So: the start
    cells of the largest chunk, in all processes at once. Never less than 0.7 GiB. With
    200 chunks, 178 start cells give 679 MiB, or 712 with 1 MiB for an array."""
    found = 0.0
    if version == "v3":
        most = max(part["cells"] for run in runs for part in run)
        found = most * FLOW_TILE_CELLS**2 * 4 / 2**20 * PROCESSES
    return max(LEAST_UNSEEN_MIB, math.ceil(found))


def forecast(version: str, found: dict) -> dict:
    """The minutes of one version in the full square, before the machine factor. A
    missing number is a fault."""
    classes = found["classes_minutes"] if version == "v2" else 0.0
    clean_up = found["clean_up_minutes"]
    other = found["minutes"] - found["sample_minutes"] - clean_up - classes
    if other <= 0:
        raise SystemExit(f"{version}: the minutes do not add up")
    parts = {"start_cells": found["flow_minutes_high"], "clean_up": ONCE_COUNTS * clean_up}
    parts["other_steps"] = ONCE_COUNTS * other
    if version == "v2":
        patches = max(MOST_PATCHES, found["patches"]) * found["patch_ms"] / 1000 / 60
        if patches <= 0:
            raise SystemExit("v2: the time of a patch is missing")
        parts["classes"] = max(ONCE_COUNTS * classes, patches)
    return {name: round(minutes, 1) for name, minutes in parts.items()}


def verdict(found: dict, bar_mib: float) -> dict:
    """Stage 2 passes when the full square stays below both stop rules, and below the
    memory that stage 3 may use for a pass (bar_mib)."""
    parts = {version: forecast(version, found[version]) for version in ("v3", "v2")}
    before = round(sum(sum(x.values()) for x in parts.values()), 1)
    minutes = math.ceil(MACHINE * before)
    peaks = {version: MARGIN * found[version]["peak_memory_mib"] for version in parts}
    memory = math.ceil(max(peaks[version] + found[version]["unseen_mib"] for version in parts))
    return {
        "versions": found,
        "full_square": {
            **parts,
            "minutes_before_factor": before,
            "machine_factor": MACHINE,
            "minutes": minutes,
            "memory_mib": memory,
            "limit_minutes": MOST_MINUTES,
            "limit_memory_mib": min(MOST_MEMORY_MIB, bar_mib),
        },
        "pass": minutes <= MOST_MINUTES and memory < min(MOST_MEMORY_MIB, bar_mib),
    }


def speed(before: dict, seconds: float, mark: str) -> dict:
    """The forecast of stage 2, for the machine that needed so many seconds for the same
    start cells. before is the result of stage 2."""
    if before["settings"] != SETTINGS_V3:
        raise SystemExit("stage 2 had other settings for version 3.0")
    there = before["versions"]["v2"]
    if mark != there["speed_mark"]:
        raise SystemExit("the speed check had other start cells than stage 2")
    if min(seconds, there["speed_seconds"]) <= 0:
        raise SystemExit("the speed check has no time")
    share = seconds / there["speed_seconds"]
    minutes = math.ceil(MACHINE * share * before["full_square"]["minutes_before_factor"])
    return {
        "seconds": round(seconds, 2),
        "share": round(share, 3),
        "minutes": minutes,
        "limit_minutes": MOST_MINUTES,
        "pass": minutes <= MOST_MINUTES,
    }


def same_machine(share: float) -> bool:
    """In stage 2 the speed check runs on the machine of the sample. Then the times must
    agree, or the check says nothing."""
    return 1 / MACHINE <= share <= MACHINE


def step_v3(said: str) -> str:
    """The step in which version 3.0 stopped, in our words. Empty if unknown."""
    parts = re.split(r"\bStep ([1-5]): ", said)
    if len(parts) < 3:
        return ""
    scenarios = re.findall(r"(?:Running|Computing) (frequent|extreme) ", parts[-1], re.IGNORECASE)
    words = [f"step {parts[-2]} of 5", STEPS_V3[parts[-2]]]
    return ", ".join(words + [x.lower() for x in scenarios[-1:]])


def left_out(zones: list, passed: list, empty: float | None) -> tuple[int, int]:
    """The start cells, and those of them that the flow never passed. Not at the edge of
    the grid: both programs leave out a cell without 8 neighbours."""
    starts = missing = 0
    for zone, flow in zip(zones[1:-1], passed[1:-1], strict=True):
        for start, value in zip(zone[1:-1], flow[1:-1], strict=True):
            if start > 0 and start != empty:
                starts += 1
                missing += not value > 0
    return starts, missing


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

    With fewer parts than expected, it has left out the start zones at the east edge."""
    cells = re.search(r"Number of release pixels: +(\d+)", said)
    made = re.search(r"(\d+) Processes started", said)
    most = re.search(r"Max\. Nr\. of Processes = (\d+)", said)
    found = {"release_cells": int(cells[1])} if cells else {}
    if made and most:
        found |= {"parts": int(made[1]), "parts_expected": min(4 * processes, int(most[1]))}
    if done := said.count("Calculating Startcell: "):
        found["done_cells"] = done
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
    if counts["parts"] != counts["parts_expected"]:
        raise SystemExit("version 2.0: the flow has left out a part of the start zones")


def fault(said: str) -> str:
    """Where a program of others stopped. Its own words could have a value of the
    map, and the log is public, so only plain faults keep them."""
    places = re.findall(r'^ *File "([^"]+)", line (\d+)', said, re.MULTILINE)[-6:]
    ends = re.findall(r"^(?:[\w.]+\.)?(\w+)(: .*)?$", said, re.MULTILINE)
    named = [(name, rest) for name, rest in ends if re.search("(Error|Exception|Exit)$", name)]
    name, rest = named[-1] if named else ("a fault without a name", "")
    lines = [f"{path.rsplit('/', 1)[-1]}, line {line}" for path, line in places]
    return "\n".join([*lines, name + (rest[:300] if name in PLAIN_FAULTS else "")])
