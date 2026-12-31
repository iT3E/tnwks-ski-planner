"""TEMPORARY, goes away before the review (terrain_timing.sh)."""

import contextlib
import json
import math
import multiprocessing as mp
import os
import random
import statistics
import sys
import time
from pathlib import Path

sys.path[:0] = ["/tools/terrain_model", "/work/code/v2/FlowPy_detrainment"]
import numpy as np
import rasterio
import run
import trial

CODE, FULL = Path("/work/code"), run.FROZEN["square"]
HERE: dict = {}


class Enough(Exception):
    pass


def inputs(square: dict, work: Path) -> dict:
    """What run_v2 gives to the flow, with the real start zones."""
    given, real = {}, run.child

    def child(code, folder, *words):
        if code == run.FLOW_V2:
            given.update(dem=words[3], zones=words[4], forest=words[5].split("=")[1])
            raise Enough
        started = time.monotonic()
        done = real(code, folder, *words)
        given["zones_minutes"] = round((time.monotonic() - started) / 60, 2)
        return done

    run.FROZEN["square"], run.child = square, child
    try:
        run.run_v2(CODE / "v2", work)
    except Enough:
        return given
    finally:
        run.FROZEN["square"], run.child = FULL, real
    raise SystemExit("the flow was not reached")


def one(row: int, col: int) -> tuple[float, int]:
    import flow_core

    f = run.FROZEN["v2"]["flow"]
    release = np.zeros_like(HERE["release"])
    release[row, col] = 1
    words = [HERE["dem"], HERE["header"], HERE["forest"], release]
    words += [str(f["alpha"]), str(f["exponent"]), float(f["flux"]), str(f["max_z"])]
    started = time.perf_counter()
    with open(os.devnull, "w") as nowhere, contextlib.redirect_stdout(nowhere):
        found = flow_core.calculation_effect(words)
    return time.perf_counter() - started, int(found[2].sum())


def worker(_: int) -> list:
    found = []
    while time.monotonic() < HERE["end"]:
        with HERE["next"].get_lock():
            at = HERE["next"].value
            HERE["next"].value += 1
        if at >= len(HERE["order"]):
            break
        row, col = HERE["order"][at]
        found.append((col, *one(row, col)))
    return found


def look(name: str, square: dict, seconds: int) -> None:
    import flow_core
    import raster_io

    given = inputs(square, Path("/work") / name)
    dem, header = raster_io.read_raster(given["dem"])
    zones, _ = raster_io.read_raster(given["zones"])
    forest, _ = raster_io.read_raster(given["forest"])
    release = np.where(zones > 0, 1, 0).astype(zones.dtype)
    cells = [(int(r), int(c)) for r, c in zip(*np.where(release > 0), strict=True)]
    order = random.Random(1).sample(cells, len(cells))
    HERE.update(dem=dem, header=header, forest=forest, release=release, order=order)
    empty = min(one(0, 0)[0] for _ in range(5))
    HERE.update(next=mp.Value("i", 0), end=time.monotonic() + seconds)
    with mp.get_context("fork").Pool(4) as pool:
        found = [x for part in pool.map(worker, range(4), 1) for x in part]
    times = sorted(max(0, t - empty) for _, t, _ in found)
    mean = statistics.fmean(times)
    with open(os.devnull, "w") as nowhere, contextlib.redirect_stdout(nowhere):
        parts = flow_core.split_release(release.copy(), header, 16)
    free, share = [0.0] * 4, []
    for part in parts:
        cols = np.where(part.any(axis=0))[0]
        mine = [max(0, t - empty) for c, t, _ in found if len(cols) and cols[0] <= c <= cols[-1]]
        work = int(part.sum()) * (statistics.fmean(mine) if mine else mean)
        share.append(work)
        at = free.index(min(free))
        free[at] += work
    said = {
        "where": name,
        "side": dem.shape[0],
        "start_cells": len(cells),
        "zones_minutes": given["zones_minutes"],
        "sample": len(times),
        "mean_s": round(mean, 4),
        "standard_error_s": round(statistics.stdev(times) / math.sqrt(len(times)), 4),
        "median_s": round(statistics.median(times), 4),
        "p90_s": round(times[int(len(times) * 0.9)], 4),
        "max_s": round(times[-1], 2),
        "empty_call_s": round(empty, 4),
        "path_cells_mean": round(statistics.fmean(n for *_, n in found)),
        "flow_minutes_4_cores_even": round(len(cells) * mean / 4 / 60, 1),
        "flow_minutes_4_cores_16_parts": round(max(free) / 60, 1),
        "parts": len(parts),
    }
    print("TIMING", json.dumps(said), flush=True)


def main() -> None:
    kept, real = {}, run.get
    run.get = lambda address, size=None: (
        kept[address] if address in kept else kept.setdefault(address, real(address, size))
    )
    print("versions", sys.version.split()[0], np.__version__, rasterio.__version__, flush=True)
    look("tile", trial.tile(FULL), 120)
    look("full", FULL, 180)
    started = time.monotonic()
    good = run.made_up_hill(CODE, Path("/work/hill"), Path("/out/result.json"))
    print("HILL", good, round((time.monotonic() - started) / 60, 1), "minutes", flush=True)


if __name__ == "__main__":
    main()
