"""TEMPORARY, goes away before the review (terrain_timing.sh). Version 3.0 in the sample of
stage 2, with 200 and with 500 chunks, on one machine. Seconds and counts only."""

import json
import sys
from pathlib import Path

sys.path[:0] = ["/tools/terrain_model"]
import run
import sample
import trial

most = int(sys.argv[1])
work = Path("/work/why") / str(most)
few = sample.few_only(work)["v3"]
assert run.RUN_V3.count("MOST_CHUNKS = 200\n") == 1
run.RUN_V3 = run.RUN_V3.replace("MOST_CHUNKS = 200\n", f"MOST_CHUNKS = {most}\n")
trial.MOST_CHUNKS = most
needed: dict = {}
run.measured(run.run_v3, Path("/work/code/v3"), work / "v3", needed, lambda now: None)
runs = sample.flow_sample.read(few)
parts = [part for one in runs for part in one]
mean, high = trial.all_cells(runs)
cells = sum(part["cells"] for part in parts)
times = [x for part in parts for x in part["seconds"]]
groups = {}
for part in parts:
    size = min(part["cells"] // 50 * 50, 150)
    group = groups.setdefault(size, [0, 0, 0.0, 0])
    group[0] += 1
    group[1] += part["cells"]
    group[2] += sum(part["seconds"])
    group[3] += len(part["seconds"])
said = {
    "most_chunks": most,
    **needed,
    "chunks": len(parts),
    "largest": max(part["cells"] for part in parts),
    "core_minutes_by_part": round(mean / 60, 2),
    "core_minutes_by_part_high": round(high / 60, 2),
    "core_minutes_plain_mean": round(sum(times) / len(times) * cells / 60, 2),
    "ms_by_size": {k: [v[0], v[1], round(v[2] / v[3] * 1000, 2)] for k, v in sorted(groups.items())},
    **trial.flow_minutes(runs),
    "unseen_mib": trial.unseen_mib("v3", runs),
}
print("WHY", json.dumps(said), flush=True)
sample.gone(work)
