"""Version 3.0 against itself: how much does another input change its classes?

    python tools/terrain_model/self_check.py --code FOLDER --work FOLDER --result FILE

Stage 4 of the terrain check. It runs version 3.0 on the square of frozen.json with each
input of self_check.json, in the same way as stage 3 (run.run_v3), and counts the cells
that are not equal to those with the first input. It has no pass and no fail, and it
chooses no value: docs/terrain-model.md says what it can tell.

**It can not read the public map.** In this program the address of the map is gone, each
function of run.py that reads it is a fault, and only the sources of the input can be
opened (no_public_map). The log and the result have counts, and no class and no place.

With --stage self_hill it looks if each source answers, and runs all inputs on the
made-up hill. That shows a fault before the long part.
"""

import argparse
import contextlib
import hashlib
import json
import math
import re
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path

import made_up
import run

SETUP = json.loads((Path(__file__).resolve().parent / "self_check.json").read_text())
FIRST = SETUP["compared_with"]
STAGE = 4
# All that reads the public map in run.py, or that calls such a function.
READERS = ("public", "tile_of_map", "check", "counts_of_hill", "sources", "full_square")
READERS += ("both", "made_up_hill", "quick_check")
# All that the result says of an input.
KEPT = ("finished", "minutes", "peak_memory_mib", "more_than_minutes")
KEPT += ("cells", "equal", "easier", "harder")
KEPT += ("canopy_without_value", "canopy_equal_to_service")
# So many entries of the canopy file get a line in the log.
MOST_NAMED = 5
# An input starts only when the longest one so far, and a quarter more, still fits.
ROOM = 1.25


@contextlib.contextmanager
def changed(target, **names):
    """Other attributes of a module for a while."""
    kept = {name: getattr(target, name) for name in names}
    try:
        for name, value in names.items():
            setattr(target, name, value)
        yield
    finally:
        for name, value in kept.items():
            setattr(target, name, value)


@contextlib.contextmanager
def frozen_as(**names):
    """Other values in the frozen settings of this process for a while."""
    kept = dict(run.FROZEN)
    run.FROZEN.update(names)
    try:
        yield
    finally:
        run.FROZEN.clear()
        run.FROZEN.update(kept)


def never(*_, **__):
    raise SystemExit("this stage may not read the public map")


@contextlib.contextmanager
def no_public_map():
    """From here on, nothing in this process can read the public map."""
    data = {name: one for name, one in run.FROZEN["data"].items() if name != "public_map"}
    ours = (data["dem_v3"]["base"] + "/", data["canopy"]["service"])
    ours += (SETUP["canopy_file"]["address"],)

    def opened(address: str, real=run.opened):
        if not address.startswith(ours):
            raise SystemExit("this stage may not open this address")
        return real(address)

    with frozen_as(data=data), changed(run, opened=opened, **dict.fromkeys(READERS, never)):
        yield


def moved(square: dict, one: dict) -> dict:
    """The square with the grid of this input. Only the grid lines move: the cells that
    are compared are always those of the frozen square."""
    return {
        **square,
        "west": square["west"] + one["east_m"],
        "south": square["south"] + one["north_m"],
    }


def size() -> tuple[int, int]:
    return run.FROZEN["v3"]["cell_m"], run.FROZEN["v3"]["buffer_m"]


def map_of(values, empty, centers: list) -> list:
    """The class at each of these points, on the grid of now."""
    west, north, _ = run.grid(run.FROZEN["square"], *size())
    cell = size()[0]
    found = [int(values[int((north - y) // cell)][int((x - west) // cell)]) for x, y in centers]
    if any(x in (empty, run.NO_VALUE) for x in found):
        raise SystemExit("a cell of the square has no value")
    return found


def counts(first: list, other: list) -> dict:
    """Easier and harder: the other input, seen from the first one."""
    pairs = list(zip(first, other, strict=True))
    equal = sum(a == b for a, b in pairs)
    easier = sum(b < a for a, b in pairs)
    return {
        "cells": len(pairs),
        "equal": equal,
        "easier": easier,
        "harder": len(pairs) - equal - easier,
    }


# --- the inputs -----------------------------------------------------------------


def onto(source: Path, target: Path, kind: str, way: str) -> object:
    """A raster on the grid of now: its values, NO_VALUE where it has none."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject

    cell, buffer = size()
    west, north, side = run.grid(run.FROZEN["square"], cell, buffer)
    out = np.full((side, side), run.NO_VALUE, kind)
    with rasterio.open(source) as file:
        if abs(abs(file.transform.a) - cell) > 0.001 or abs(abs(file.transform.e) - cell) > 0.001:
            raise SystemExit(f"{target.stem}: its source has other cells than {cell} m")
        reproject(
            rasterio.band(file, 1),
            out,
            dst_transform=from_origin(west, north, cell, cell),
            dst_crs=run.FROZEN["square"]["crs"],
            dst_nodata=run.NO_VALUE,
            resampling=Resampling[way],
        )
    return out


def wider(square: dict, cells: int) -> dict:
    """A square whose grid has the same lines, and so many cells more on each side."""
    cell = size()[0]
    side = math.ceil(square["size_m"] / cell) * cell + 2 * cells * cell
    south = square["south"] + square["size_m"] + cells * cell - side
    return {**square, "west": square["west"] - cells * cell, "south": south, "size_m": side}


def elevation_twice(name: str, work: Path, cell: int, buffer: int, square: dict, real) -> Path:
    """First onto the frozen grid, and from there onto the grid of now."""
    first = work / "first"
    first.mkdir()
    with frozen_as(square=wider(square, 2)):
        path = real(name, first, cell, buffer)
    out = onto(path, work / f"{name}.tif", "float32", "bilinear")
    if (out == run.NO_VALUE).any():
        raise SystemExit(f"{name}: a cell has no elevation")
    return run.write(work / f"{name}.tif", out, cell, buffer)


def download(address: str, path: Path, most_bytes: int, most_minutes: float) -> None:
    """In parts, onto the disk. Its sum goes into the log: nobody had it before."""
    end, done, total = time.monotonic() + 60 * most_minutes, hashlib.sha256(), 0
    with run.opened(address) as answer, path.open("wb") as file:
        # read1 gives what is there. read would wait for the full part, on a slow server
        # far longer than the limit.
        while part := answer.read1(2**20):
            total += len(part)
            if total > most_bytes or time.monotonic() > end:
                raise SystemExit("the file of the tree canopy is too large, or too slow")
            done.update(part)
            file.write(part)
    run.say(f"canopy file: {total} bytes, its sum is {done.hexdigest()}")


def clean(text: object, most: int = 120) -> str:
    """A text of a file of others, for one line of the public log."""
    return re.sub(r"[^A-Za-z0-9 _.,:+=()\[\]-]", "?", str(text))[:most]


def tell_form(packed: Path, entries: list) -> None:
    """What the canopy file is, before anything is asked of it. Nobody had seen it when
    this was written, so a file of another form must tell in one run what it is."""
    import rasterio

    found = [x for x in entries if x.filename.endswith(".tif")]
    run.say(f"canopy file: {len(entries)} entries, {len(found)} of them .tif")
    for one in (found or entries)[:MOST_NAMED]:
        line = f"canopy file: {clean(one.filename)}, {one.file_size} bytes"
        try:
            with rasterio.open(f"/vsizip/{packed}/{one.filename}") as file:
                cells = f"{abs(file.transform.a):.6g} x {abs(file.transform.e):.6g}"
                line += f", cells of {cells}, {file.width} x {file.height} cells"
                line += f", projection {clean(file.crs, 400)}"
        except Exception as error:  # noqa: BLE001  the check after this decides
            line += f", no raster that can be read ({clean(type(error).__name__)})"
        run.say(line)


def canopy_file(folder: Path) -> tuple:
    """The tree canopy of the frozen grid, from the file of the Forest Service, and the
    number of cells for which it has no value. Nothing of it stays on the disk."""
    folder.mkdir(parents=True)
    try:
        return canopy_in(folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def canopy_in(folder: Path) -> tuple:
    import numpy as np

    data = SETUP["canopy_file"]
    packed, source = folder / "canopy.zip", folder / "canopy-source.tif"
    download(data["address"], packed, data["most_bytes"], data["most_minutes"])
    with zipfile.ZipFile(packed) as file:
        tell_form(packed, file.infolist())
        names = [x for x in file.infolist() if x.filename.endswith(".tif")]
        # Edition and year are in the name, which the image service writes with "_".
        layer = run.FROZEN["data"]["canopy"]["layer"]
        if [Path(x.filename).stem.replace("-", "_") for x in names] != [layer]:
            raise SystemExit("the file of the tree canopy has another edition or year")
        if names[0].file_size + 2**30 > shutil.disk_usage(folder).free:
            raise SystemExit("no room on the disk for the file of the tree canopy")
        with file.open(names[0]) as part, source.open("wb") as whole:
            shutil.copyfileobj(part, whole, 2**20)  # a wrong sum in the archive is a fault
    values = onto(source, folder / "canopy.tif", "int16", "nearest")
    if not ((values > 0) & (values <= 100)).any():
        raise SystemExit("canopy: the file has no tree")
    # They count as no trees, as with the image service. Many of them mean that the file
    # covers only a part, or was read at a wrong place.
    without = (values < 0) | (values > 100)
    missing = int(without.sum())
    run.say(f"canopy file: {missing} cells without a value, with the edge around the square")
    return np.where(without, 0, values).astype("int16"), missing


def hill_on(square: dict) -> dict:
    """The made-up hill stays where it is when the grid moves."""
    west, north, _ = run.grid(square, *size())

    def away(cell: int) -> tuple[float, float]:
        now = run.grid(run.FROZEN["square"], *size())
        return now[0] - west + cell / 2, north - now[1] + cell / 2

    def heights(side: int, cell: int) -> list[list[float]]:
        east, down = away(cell)
        line = range(side)
        return [[made_up.height(east + c * cell, down + r * cell) for c in line] for r in line]

    def trees(side: int, cell: int) -> list[list[int]]:
        down = away(cell)[1]
        rows = (down + r * cell >= made_up.TREES_FROM_M for r in range(side))
        return [[made_up.TREES_PERCENT if x else 0] * side for x in rows]

    return {"heights": heights, "trees": trees}


@contextlib.contextmanager
def input_of(one: dict, square: dict, from_file):
    """run.run_v3 gets this input. from_file gives the canopy of the file."""
    elevation, canopy, same_input = run.elevation, run.canopy, run.same_input
    names = {}
    if one["elevation_twice"]:
        names["elevation"] = lambda *words: elevation_twice(*words, square, elevation)
    if one["canopy"] == "file":
        names["canopy"] = lambda *_: from_file()
    if one["east_m"] or one["north_m"]:

        def told(name: str, data: bytes) -> None:
            """The sum of the frozen canopy is for the frozen grid only."""
            if not name.startswith("canopy"):
                return same_input(name, data)
            return run.say(f"{name}, moved grid: its sum is {hashlib.sha256(data).hexdigest()}")

        names["same_input"] = told
    with frozen_as(square=moved(square, one)), changed(run, **{"canopy": canopy, **names}):
        yield


# --- the limits -----------------------------------------------------------------


def end_children() -> None:
    import psutil

    for process in psutil.Process().children(recursive=True):
        with contextlib.suppress(psutil.Error):
            process.kill()


class Limits(threading.Thread):
    """Ends the running program at the limit of the memory or of the time. Then run.child
    sees a program that broke, and the counts of the inputs before it are there."""

    def __init__(self, minutes: float, most_mib: float):
        super().__init__(daemon=True)
        self.end, self.most_mib = time.monotonic() + 60 * minutes, most_mib
        self.memory, self.why, self.over = None, "", threading.Event()
        self.measure = run.Memory

    def watched(self, *words):
        self.memory, self.why = self.measure(*words), ""
        return self.memory

    def left(self) -> float:
        return (self.end - time.monotonic()) / 60

    def look(self) -> None:
        if self.memory is None or self.memory.over.is_set():
            return
        if self.memory.peak_mib > self.most_mib:
            self.why = f"more memory than {self.most_mib} MiB"
        elif self.left() <= 0:
            self.why = "the time of this stage is over"
        if self.why:
            end_children()

    def run(self):
        while not self.over.wait(0.2):
            self.look()


# --- the stage ------------------------------------------------------------------


def not_finished(found: dict) -> dict:
    """What is known of each input, and nothing that is not in KEPT."""
    inputs = {n: {k: v for k, v in one.items() if k in KEPT} for n, one in found.items()}
    where = {"made_up_hill": True} if run.NOW["made_up"] else {}
    version = {"frozen_version": run.FROZEN["version"]}
    return {**run.head(STAGE), **version, **where, "finished": False, "inputs": inputs}


def all_inputs(code: Path, work: Path, result: Path | None, limits: Limits, from_file) -> dict:
    """Version 3.0 with each input. One that breaks does not stop the next one, but
    without the first one there is nothing to compare with."""
    square, longest, first = run.FROZEN["square"], 0.0, None
    centers = [(x, y) for *_, x, y in run.inside(square, *size())]
    found: dict[str, dict] = {name: {"finished": False} for name in SETUP["inputs"]}
    run.keep(result, not_finished(found))
    for name, asked in SETUP["inputs"].items():
        one = found[name]
        if name != FIRST and first is None:
            run.say(f"{name}: not started. {FIRST} has no result to compare with.")
            continue
        if ROOM * longest > limits.left():
            run.say(f"{name}: not started. {limits.left():.0f} minutes are left.")
            continue

        def save(now: dict, name=name) -> None:
            run.keep(result, not_finished({**found, name: now}))

        run.FLOW.clear()
        run.NOW["step"] = "start"
        run.say(f"{name}: {asked['what']}.")
        try:
            with input_of(asked, square, from_file), changed(run, Memory=limits.watched):
                raster = run.measured(run.run_v3, code / "v3", work / name, one, save)
                if one["peak_memory_mib"] > limits.most_mib:
                    raise SystemExit(f"more memory than {limits.most_mib} MiB")
                classes = map_of(*run.classes("v3", raster), centers)
            if name == FIRST:
                first = classes
                one["cells"] = len(classes)
            else:
                one.update(counts(first, classes))
            one["finished"] = True
        except (Exception, SystemExit) as error:  # noqa: BLE001  the next one still runs
            run.say(f"{name} BROKE. Step: {run.NOW['step']}\n{limits.why or run.words_of(error)}")
        longest = max(longest, one.get("minutes", 0.0))
        shutil.rmtree(work / name, ignore_errors=True)
        save(one)
        run.say(f"{name}: {json.dumps({k: v for k, v in one.items() if k in KEPT})}")
    return found


def hill(code: Path, work: Path, result: Path | None, limits: Limits) -> bool:
    """All inputs on the made-up hill. There, the canopy is no file, so input_4 is
    input_0 once more: each cell must be equal. Else the program does not repeat itself,
    and the counts of the real square would say nothing."""
    square = made_up.square(run.FROZEN["square"])
    version = {**run.FROZEN["v3"], "buffer_m": made_up.BUFFER_M}
    run.NOW["made_up"] = True
    try:
        with frozen_as(square=square, v3=version), changed(made_up, **hill_on(square)):
            found = all_inputs(
                code, work, result, limits, lambda canopy=run.canopy: canopy(*size())
            )
    finally:
        run.NOW["made_up"] = False
    if not all(x["finished"] for x in found.values()):
        return False
    same = [x for name, x in found.items() if name != FIRST and as_first(SETUP["inputs"][name])]
    if not same or any(x["equal"] != x["cells"] for x in same):
        run.say("The same input gave other classes.")
        return False
    return True


def as_first(one: dict) -> bool:
    """On the hill this input is the first one again."""
    return not (one["east_m"] or one["north_m"] or one["elevation_twice"])


def sources() -> None:
    """Does each source answer? It reads one byte of each."""
    dem = run.FROZEN["data"]["dem_v3"]
    service = run.FROZEN["data"]["canopy"]["service"]
    for address in (
        *(f"{dem['base']}/{file}" for file in dem["files"]),
        f"{service}?f=json",
        SETUP["canopy_file"]["address"],
    ):
        run.step(f"source {address.split('/')[2]}")
        with run.opened(address) as answer:
            if not answer.read(1):
                raise SystemExit("the source is empty")


def real_square(code: Path, work: Path, result: Path | None, limits: Limits) -> bool:
    """The file of the canopy comes first: a fault of it shows at once, and stops only
    the input that needs it."""
    run.keep(result, not_finished({name: {"finished": False} for name in SETUP["inputs"]}))
    try:
        run.step("the file of the tree canopy")
        (canopy, missing), fault = canopy_file(work / "canopy"), ""
    except (Exception, SystemExit) as error:  # noqa: BLE001  the other inputs still run
        canopy, missing, fault = None, 0, run.words_of(error)
        run.say(f"BROKE. {fault}")

    def from_file():
        if fault:
            raise SystemExit(f"no canopy from the file: {fault}")
        return canopy

    square, answers = run.FROZEN["square"], []

    def service(*size, real=run.canopy):
        """The answers for the frozen grid stay, to compare the file with."""
        values = real(*size)
        if run.FROZEN["square"] == square:
            answers.append(values)
        return values

    with changed(run, canopy=service):
        found = all_inputs(code, work, result, limits, from_file)
    more = {} if fault else {"canopy_without_value": missing}
    if answers and not fault:
        same, cells = int((answers[0] == canopy).sum()), run.grid(square, *size())[2] ** 2
        run.say(f"canopy file: {same} of {cells} cells are equal to the image service")
        more["canopy_equal_to_service"] = same
    for name, asked in SETUP["inputs"].items():
        if asked["canopy"] == "file":
            found[name] |= more
    finished = all(x["finished"] for x in found.values())
    last = {**not_finished(found), "finished": finished}
    run.keep(result, last)
    print("RESULT", json.dumps(last), flush=True)
    return finished


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--code", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--stage", choices=("self_hill", "self"), default="self")
    parser.add_argument("--result", type=Path, help="a file for the counts")
    given = parser.parse_args()
    code, work = given.code.resolve(), given.work.resolve()
    limits = Limits(SETUP["limits"]["minutes"], SETUP["limits"]["memory_mib"])
    with no_public_map():
        run.say(f"Processor: {run.cpu()}")
        run.same_programs(code)
        limits.start()
        try:
            if given.stage == "self":
                return 0 if real_square(code, work, given.result, limits) else 1
            sources()
            done = hill(code, work, given.result, limits)
            run.say("The hill has passed." if done else "The hill has failed.")
            return 0 if done else 1
        finally:
            limits.over.set()


if __name__ == "__main__":
    sys.exit(main())
