"""Stage 2 and the speed check: would the full square fit on this kind of machine?

    python tools/terrain_model/sample.py --code FOLDER --work FOLDER --stage sample
    python tools/terrain_model/sample.py ... --stage speed --before COUNTS --speed FILE

--stage sample runs both versions on the inputs of the full square, but with few start
cells (flow_sample.py). It tells what the full square would need (trial.py).

--stage speed times every fifth of the same start cells of version 2.0 again, for about
a minute. COUNTS is the result of stage 2, and FILE gets the answer. Stage 3 does it
before its work, because GitHub gives each run another machine. Stage 2 does it too, so
that a fault in it shows there.

What the programs make here is no map. Nothing reads it, nothing is compared, and it is
deleted at the end. run.py makes the map, and does not know this file.
"""

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import flow_sample
import run
import trial

HERE = Path(__file__).resolve().parent
# The line of run.py after which the sample goes in, the module of the flow, its function
# for one part, and the place of the start cells in the words that this function gets.
SAMPLED = {
    "v2": ("import main\n", "main.fc", "calculation_effect", 3),
    "v3": (
        "import load_config, runAutoATES\n",
        "avaframe.com4FlowPy.flowCore",
        "calculation",
        2,
    ),
}
CLASSES = "import AutoATES_classifier as model\n"
# The number of patches in the classes of version 2.0, and nothing of the patches.
COUNT_PATCHES = """
import pathlib
def label(*words, real=model.morphology.label, **named):
    found = real(*words, **named)
    pathlib.Path({folder!r}, "patches").write_text(str(int(found[1])))
    return found
model.morphology.label = label
"""


def after(code: str, line: str, new: str) -> str:
    if code.count(line) != 1:
        raise SystemExit("no place for the sample")
    return code.replace(line, line + new)


def with_sample(code: str, version: str, folder: Path, each: int) -> str:
    """The same start of a program, with few start cells (flow_sample.py)."""
    line, flow, name, at = SAMPLED[version]
    words = f"{name!r}, {at}, {trial.KEPT[version]}, {trial.SEED}, {str(folder)!r}, {each}"
    lines = [f"sys.path.append({str(HERE)!r})", "import flow_sample"]
    lines += [f"import {flow}"] if version == "v3" else []
    return after(code, line, "\n".join([*lines, f"flow_sample.install({flow}, {words})", ""]))


def few_only(work: Path, each: int = 1) -> dict[str, Path]:
    """From here on, this process and all that it starts calculate few start cells. The
    folder of each version gets their times."""
    few = {version: work / f"few_{version}" for version in SAMPLED}
    for folder in few.values():
        folder.mkdir(parents=True)
    run.FLOW_V2 = with_sample(run.FLOW_V2, "v2", few["v2"], each)
    run.RUN_V3 = with_sample(run.RUN_V3, "v3", few["v3"], each)
    run.CLASSES_V2 = after(run.CLASSES_V2, CLASSES, COUNT_PATCHES.format(folder=str(few["v2"])))
    run.every_start_cell = lambda *_: None  # it would stop here, as it should in stage 3
    return few


def patch_ms() -> float:
    """The milliseconds for one patch in the classes of version 2.0, on this machine:
    the loop of AutoATES_classifier.py 329-332, on made-up patches."""
    import numpy as np

    asked = run.FROZEN["v2"]
    side = run.grid(run.FROZEN["square"], asked["cell_m"], asked["buffer_m"])[2]
    patches = np.arange(side * side).reshape(1, side, side) // 20 + 1
    started = time.perf_counter()
    for number in range(1, 301):
        if np.count_nonzero(patches == number) < 300:
            patches[np.where(patches == number)] = 0
    return round((time.perf_counter() - started) / 300 * 1000, 2)


def mark(places: list[list[int]]) -> str:
    """The same start cells have the same mark. It shows no place."""
    return hashlib.sha256(json.dumps(places).encode()).hexdigest()[:16]


def counts_of_sample(version: str, raster: Path, few: Path) -> dict:
    """The times and counts of the sample. The raster is no map: only its grid is
    looked at, and none of its values is read."""
    import rasterio

    with rasterio.open(raster) as file:
        run.same_grid(version, file)
    asked = run.FROZEN[version]
    side = run.grid(run.FROZEN["square"], asked["cell_m"], asked["buffer_m"])[2]
    runs = flow_sample.read(few)
    trial.fault_of_sample(version, runs, side, run.FLOW)
    found = {**trial.flow_minutes(runs), "unseen_mib": trial.unseen_mib(version, runs)}
    if version == "v3":
        return found
    each = trial.SPEED_EACH
    return {
        **found,
        "patches": int((few / "patches").read_text()),
        "patch_ms": patch_ms(),
        "speed_seconds": round(sum(sum(p["seconds"][::each]) for p in runs[0]), 2),
        "speed_mark": mark([p["places"][::each] for p in runs[0]]),
    }


def gone(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)
    if work.exists():
        raise SystemExit("the files of the sample are still there")


def sample(code: Path, work: Path, result: Path | None = None) -> dict:
    """Both programs on the inputs of stage 3, with few start cells."""
    try:
        few = few_only(work)
        found, finished = run.both(
            code,
            work,
            2,
            result,
            lambda version, raster: counts_of_sample(version, raster, few[version]),
        )
    finally:
        gone(work)
    if not finished:
        return run.not_finished(2, found)
    return {**run.head(2), **trial.verdict(found, run.FROZEN["pass"]["memory_limit_mib"])}


def speed(code: Path, work: Path, before: dict) -> dict:
    """Every fifth start cell of the sample of version 2.0 again, on this machine."""
    try:
        few = few_only(work, trial.SPEED_EACH)["v2"]
        at = run.zones_v2(code / "v2", work)
        run.flow_v2(at, work)
        runs = flow_sample.read(few)
    finally:
        gone(work)
    if len(runs) != 1:
        raise SystemExit("the speed check has no times")
    seconds = sum(sum(part["seconds"]) for part in runs[0])
    return trial.speed(before, seconds, mark([part["places"] for part in runs[0]]))


def speed_check(code: Path, work: Path, before: Path, answer: Path, result: Path) -> int:
    """Its answer goes into a file for run.py, and into the result of the stage."""
    old = json.loads(before.read_text())
    stage = 2 if before == result else 3
    if stage == 3:
        run.keep(result, run.not_finished(3, {}))
    try:
        found = speed(code, work, old)
    except (Exception, SystemExit) as error:  # noqa: BLE001  the log is public
        run.say(f"BROKE. Step: {run.NOW['step']}\n{run.words_of(error)}")
        if stage == 2:
            run.keep(result, {**old, "finished": False, "pass": False})
        return 1
    run.keep(answer, found)
    run.say(f"Speed: {json.dumps(found)}")
    passed = found["pass"] and (stage == 3 or trial.same_machine(found["share"]))
    if stage == 2:
        run.keep(result, {**old, "speed": found, "pass": old["pass"] and passed})
    else:
        run.keep(result, {**run.not_finished(3, {}), "speed": found})
    run.say("This machine may start." if passed else "STOPPED by the speed check. No map was made.")
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--code", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--stage", choices=("sample", "speed"), required=True)
    parser.add_argument("--before", type=Path, help="the result of stage 2")
    parser.add_argument("--speed", type=Path, help="a file for the answer of the speed check")
    parser.add_argument("--result", type=Path, help="a file for the counts")
    given = parser.parse_args()
    code, work = given.code.resolve(), given.work.resolve()
    run.say(f"Processor: {run.cpu()}")
    run.same_programs(code)
    if given.stage == "speed":
        return speed_check(code, work, given.before, given.speed, given.result)
    return run.ended(sample(code, work, given.result), given.result)


if __name__ == "__main__":
    sys.exit(main())
