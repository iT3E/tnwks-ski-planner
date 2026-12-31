"""TEMPORARY, goes away before the review (terrain_timing.sh). Does version 3.0 make the
same of the same start cells on real ground, with 200 and with 500 chunks? It says only
how many cells differ. No class, no place."""

import json
import sys
import time
from pathlib import Path

sys.path[:0] = ["/tools/terrain_model"]
import numpy as np
import rasterio
import run
import trial

WORK, SHARE = Path("/work/same"), 0.25
# The same quarter of the start cells for both, chosen before they are cut into chunks.
QUARTER = """
import numpy as np
cut, turn = flow_of_v3.split_release, [0]
def quarter(release, pieces):
    keep = np.random.default_rng([SEED, turn[0]]).random(release.shape) < SHARE
    turn[0] += 1
    parts = [(part * keep).astype(part.dtype) for part in cut(release, pieces)]
    print("START", int(sum((part > 0).sum() for part in parts)), len(parts), flush=True)
    return parts
flow_of_v3.split_release = quarter
"""


def make(most: int) -> None:
    code = run.RUN_V3
    assert code.count("MOST_CHUNKS = 200\n") == 1
    code = code.replace("MOST_CHUNKS = 200\n", f"MOST_CHUNKS = {most}\n")
    at = code.index("runAutoATES(config=")
    hook = QUARTER.replace("SEED", str(trial.SEED)).replace("SHARE", str(SHARE))
    run.RUN_V3, trial.MOST_CHUNKS = code[:at] + hook + code[at:], most
    run.every_start_cell = lambda *_: None  # three quarters are left out
    real, seen = run.child, []

    def child(*words, **more):
        done = real(*words, **more)
        seen.extend(x.split()[-2:] for x in done.stdout.splitlines() if "START " in x)
        return done

    run.child = child
    work = WORK / str(most)
    work.mkdir(parents=True)
    memory = run.Memory()
    memory.start()
    started = time.monotonic()
    classes = run.run_v3(Path("/work/code/v3"), work)
    minutes = round((time.monotonic() - started) / 60, 1)
    memory.over.set()
    memory.join()
    (work / "classes").write_text(str(classes))
    calculated = sum(int(x) for x, _ in seen)
    said = {"most_chunks": most, "calculated": calculated, "runs": len(seen), "minutes": minutes}
    said |= {"counted_mib": round(memory.peak_mib)} | run.FLOW
    print("MADE", json.dumps(said), flush=True)


def files(most: int) -> dict:
    work = WORK / str(most)
    found = {"class": Path((work / "classes").read_text())}
    for path in sorted(work.glob("**/com4_*.tif")):
        scenario = "extreme" if "extreme" in str(path.relative_to(work)) else "frequent"
        found[f"{scenario} {path.stem.split('_')[-1]}"] = path
    return found


def compare() -> None:
    old, new = files(500), files(200)
    assert set(old) == set(new)
    for name in old:
        with rasterio.open(old[name]) as one, rasterio.open(new[name]) as two:
            a, b = one.read(1).astype("float64"), two.read(1).astype("float64")
        assert a.shape == b.shape
        a, b = np.nan_to_num(a, nan=-9999), np.nan_to_num(b, nan=-9999)
        far = np.abs(a - b)
        share = float((far[a != 0] / np.abs(a[a != 0])).max())
        said = {"cells": a.size, "differ": int((a != b).sum())}
        if name != "class":
            said |= {"most": float(far.max()), "most_share": share, "above_0": int((a > 0).sum())}
        print("SAME", name, json.dumps(said), flush=True)


if sys.argv[1] == "compare":
    compare()
else:
    make(int(sys.argv[1]))
