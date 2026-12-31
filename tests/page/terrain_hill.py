"""TEMPORARY, goes away before the review. Does a lower limit of chunks change what version
3.0 makes of the made-up hill? Counts of cells only."""

import json
import sys
from pathlib import Path

sys.path[:0] = ["/tools/terrain_model"]
import made_up
import numpy as np
import rasterio
import run
import trial

CAP = '\nimport avaframe.com4FlowPy.flowCore as capped\noptions = capped.calculateMultiProcessingOptions\ncapped.calculateMultiProcessingOptions = lambda *a, **k: options(*a, **{**k, "maxChunks": CAP})\n'
run.FROZEN["square"] = made_up.square(run.FROZEN["square"])
run.FROZEN["v3"] = {**run.FROZEN["v3"], "buffer_m": made_up.BUFFER_M}
run.NOW["made_up"] = True
plain, found = run.RUN_V3, {}
for cap in (500, 4):
    at = plain.index("runAutoATES(config=")
    run.RUN_V3 = plain[:at] + CAP.replace("CAP", str(cap)) + plain[at:]
    trial.MOST_CHUNKS = cap
    work = Path("/work/hill") / str(cap)
    work.mkdir(parents=True)
    classes = run.run_v3(Path("/work/code/v3"), work)
    files = {"classes": classes}
    for path in sorted(work.glob("**/com4_*.tif")):
        scenario = "extreme" if "extreme" in str(path) else "frequent"
        files[f"{scenario} {path.stem.split('_')[-1]}"] = path
    found[cap] = {name: rasterio.open(path).read(1) for name, path in files.items()}
    print("CHUNKS", cap, run.FLOW, flush=True)
for name, old in found[500].items():
    new = found[4][name]
    far = np.abs(old.astype("float64") - new).max()
    print("HILL", name, json.dumps({"cells": old.size, "differ": int((old != new).sum()), "most": float(far)}))
