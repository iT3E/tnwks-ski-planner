"""TEMPORARY, goes away before the review (terrain_timing.sh)."""

import json
import sys
import time
from pathlib import Path

sys.path[:0] = ["/tools/terrain_model"]
import numpy as np
import run
import trial

CODE, FULL = Path("/work/code"), run.FROZEN["square"]
# Only some chunks of each flow tile, by chance. What comes out is no map.
SAMPLE = """
import random, time
import avaframe.com4FlowPy.flowCore as fc
real_split, real_run, real_work = fc.split_release, fc.run, fc.calculation
now = {}
def split(release, pieces):
    parts = real_split(release, pieces)
    some = random.Random(1).sample(parts, min(len(parts), KEPT))
    now.update(cells=int(release.sum()), chunks=len(parts), sample=len(some))
    return some
def work(args):
    started = time.perf_counter()
    found = real_work(args)
    with open("/tmp/chunks", "a") as file:
        print(time.perf_counter() - started, file=file)
    return found
def timed(option):
    open("/tmp/chunks", "w").close()
    started = time.perf_counter()
    real_run(option)
    now["run_s"] = round(time.perf_counter() - started, 1)
    now["chunks_s"] = round(sum(map(float, open("/tmp/chunks"))), 1)
    print("SAMPLE", now, flush=True)
fc.split_release, fc.run, fc.calculation = split, timed, work
"""


def look(name: str, square: dict, kept: int, cores: int) -> None:
    lines, real = [], run.child
    code = run.RUN_V3.replace("cpu_count = lambda: 8", f"cpu_count = lambda: {2 * cores}")
    code = code.replace("runAutoATES(config", SAMPLE.replace("KEPT", str(kept)) + "runAutoATES(config")

    def child(_, folder, *words):
        done = real(code, folder, *words)
        lines.extend(x[7:] for x in done.stdout.splitlines() if x.startswith("SAMPLE "))
        run.FLOW["processes"] = run.CORES
        return done

    run.FROZEN["square"], run.child = square, child
    work = Path("/work") / name
    work.mkdir()
    started = time.monotonic()
    try:
        run.run_v3(CODE / "v3", work)
    except SystemExit as error:
        print("ENDED", str(error)[:300], flush=True)
    finally:
        run.FROZEN["square"], run.child = FULL, real
    all_s = time.monotonic() - started
    found = [json.loads(x.replace("'", '"')) for x in lines]
    flow = sum(x["chunks_s"] * x["chunks"] / x["sample"] for x in found) / cores / 60
    flow_high = sum(x["run_s"] * x["chunks"] / x["sample"] for x in found) / 60
    said = {
        "where": name,
        "processes": cores,
        "flow_runs": len(found),
        "start_cells": [x["cells"] for x in found],
        "chunks": [x["chunks"] for x in found],
        "sample": sum(x["sample"] for x in found),
        "chunk_mean_s": round(
            sum(x["chunks_s"] for x in found) / sum(x["sample"] for x in found), 2
        ),
        "flow_minutes_low": round(flow, 1),
        "flow_minutes_high": round(flow_high, 1),
        "other_steps_minutes": round((all_s - sum(x["run_s"] for x in found)) / 60, 1),
    }
    print("TIMING", json.dumps(said), flush=True)


def patches() -> None:
    """The loop of the classes of version 2.0, on an invented grid."""
    for side in (600, 1400):
        grid = np.arange(side * side, dtype="int64").reshape(1, side, side) // 40
        started = time.perf_counter()
        for i in range(1, 201):
            if np.count_nonzero(grid == i) < 300:
                grid[np.where(grid == i)] = 0
        each = (time.perf_counter() - started) / 200
        print("TIMING", json.dumps({"side": side, "minutes_for_10000_patches": round(each * 1e4 / 60, 2)}))


def main() -> None:
    kept, real = {}, run.get
    run.get = lambda address, size=None: (
        kept[address] if address in kept else kept.setdefault(address, real(address, size))
    )
    patches()
    look("tile2", trial.tile(FULL), 16, 2)
    look("tile4", trial.tile(FULL), 24, 4)
    look("full4", FULL, 14, 4)


if __name__ == "__main__":
    main()
