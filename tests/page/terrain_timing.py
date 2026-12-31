"""TEMPORARY, goes away before the review (terrain_timing.sh). The memory of version 3.0
in the sample, counted in three ways, with some numbers of processes. No class."""

import json
import re
import sys
import threading
import time
from pathlib import Path

sys.path[:0] = ["/tools/terrain_model"]
import psutil
import run
import sample
import trial

PROCESSES, KEPT, NAME = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
WORK, TIMES = Path("/work/timing") / NAME, Path("/tmp") / f"times_{NAME}"
# When does the loop over the start cells begin and end in a chunk?
LOOP = """
import time
import avaframe.com4FlowPy.flowCore as fc
END, few_work = [0.0], fc.calculation
def length(self):
    END[0] = time.perf_counter()
    return list.__len__(self)
flow_sample.Clocked.__len__ = length
def timed_work(args):
    start = time.perf_counter()
    found = few_work(args)
    end, times = time.perf_counter(), flow_sample.NOW["times"]
    if len(times) > 1:
        with open(PATH, "a") as file:
            print(times[0] - start, END[0] - times[0], end - END[0], len(times) - 1, file=file)
    return found
fc.calculation = timed_work
"""
seen = {"rss_sum": 0.0, "pss_sum": 0.0, "anon": 0.0, "parent_rss": 0.0, "child_rss": 0.0}


def look(over: threading.Event) -> None:
    me = psutil.Process()
    while not over.wait(0.5):
        rss, pss = [], 0
        for process in (me, *me.children(recursive=True)):
            try:
                rss.append(process.memory_info().rss / 2**20)
                text = Path(f"/proc/{process.pid}/smaps_rollup").read_text()
                pss += int(re.search(r"^Pss: +(\d+)", text, re.MULTILINE)[1]) / 1024
            except (psutil.Error, OSError, TypeError):
                continue
        stat = Path("/sys/fs/cgroup/memory.stat").read_text()
        anon = int(re.search(r"^anon (\d+)", stat, re.MULTILINE)[1]) / 2**20
        now = {"rss_sum": sum(rss), "pss_sum": pss, "anon": anon}
        now |= {"parent_rss": sorted(rss)[-1], "child_rss": sorted(rss)[0]}
        for name, value in now.items():
            seen[name] = max(seen[name], value)


trial.KEPT["v3"] = KEPT
sample.few_only(WORK)
hook = LOOP.replace("PATH", repr(str(TIMES)))
hook += '\nimport avaframe.com4FlowPy.flowCore as capped\noptions = capped.calculateMultiProcessingOptions\ncapped.calculateMultiProcessingOptions = lambda *a, **k: options(*a, **{**k, "maxChunks": CAP})\n'.replace("CAP", sys.argv[4])
trial.MOST_CHUNKS = int(sys.argv[4])
code = sample.after(run.RUN_V3, "import load_config, runAutoATES\n", "# HERE\n")
code = code.replace("# HERE\n", "")
at = code.index("runAutoATES(config=")
code = code[:at] + hook + code[at:]
assert code.count("cpu_count = lambda: 8") == 1
run.RUN_V3 = code.replace("cpu_count = lambda: 8", f"cpu_count = lambda: {2 * PROCESSES}")
run.CORES = PROCESSES
(WORK / "v3").mkdir()
over = threading.Event()
thread = threading.Thread(target=look, args=(over,))
thread.start()
started = time.monotonic()
try:
    run.run_v3(Path("/work/code/v3"), WORK / "v3")
except SystemExit as error:
    print("ENDED", str(error)[:300], flush=True)
finally:
    minutes = (time.monotonic() - started) / 60
    over.set()
    thread.join()
lines = [[float(x) for x in line.split()] for line in TIMES.read_text().splitlines()]
head, loop, tail, cells = (sum(x) for x in zip(*lines, strict=True))
runs = sample.flow_sample.read(WORK / "few_v3")
real = sum(part["cells"] for one in runs for part in one)
said = {
    "name": NAME,
    "processes": PROCESSES,
    "minutes": round(minutes, 1),
    **{name: round(value) for name, value in seen.items()},
    "cgroup_peak": round(int(Path("/sys/fs/cgroup/memory.peak").read_text()) / 2**20),
    "chunks": len(lines),
    "sample_cells": cells,
    "head_s": round(head, 1),
    "loop_s": round(loop, 1),
    "tail_s": round(tail, 1),
    "loop_minutes_all_cells": round(loop / cells * real / PROCESSES / 60, 1),
    "forecast_code_minutes": trial.flow_minutes(runs)["flow_minutes_high"],
}
print("TIMING", json.dumps(said), flush=True)
