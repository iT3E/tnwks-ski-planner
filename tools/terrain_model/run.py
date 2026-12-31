"""Both versions of the terrain model on one square, against the public map.

    python tools/terrain_model/run.py --code FOLDER --work FOLDER [--stage tile]

FOLDER of --code holds the two repositories of frozen.json, as v2/ and v3/, at
the commits named there. Nothing upstream is patched. It needs the packages of
environment.yaml, and it reads the web. It is no part of the image of the app.

The last line is the result as JSON: counts, and a pass or a fail. Neither this
line nor the log has the class of a place. A failed download ends the run.

With --stage tile it runs both versions on one small tile, does not compare it
with the public map, and tells what the full square would need (trial.py).

With --stage check it looks if each source answers, and runs both versions from
start to end on a made-up hill (made_up.py). It takes some minutes and has no
result: a fault of a program shows here, and not after the long part.

A version that breaks does not stop the other one. The minutes and the memory of
both stay in the result, which is then not finished: no pass and no fail.
"""

import argparse
import configparser
import copy
import io
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import compare
import made_up
import trial

HERE = Path(__file__).resolve().parent
FROZEN = json.loads((HERE / "frozen.json").read_text())
NO_VALUE = -9999
CORES = 4
MOST_COUNTED = 20000  # version 2.0 has no class for a count above this
AGENT = "ski-planner-terrain-check/1"
FLOW: dict[str, float] = {}  # what the last version tells of its run
NOW = {"step": "", "made_up": False}
EVENTS = Path("/sys/fs/cgroup/memory.events")

# Both are started with the number of cores of the job. Else they would start
# one process for each core of the node.
CORES_SET = f"""
import multiprocessing, os, psutil, sys, types
multiprocessing.cpu_count = lambda: {CORES}
os.cpu_count = lambda: {CORES}
psutil.cpu_count = lambda logical=True: {CORES}
"""
# Flow-Py loads its window at the start. These empty names stand in for it.
FLOW_V2 = (
    CORES_SET
    + """
class Empty(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return type(name, (), {"__init__": lambda *a, **k: None, "__call__": lambda self, f: f})
for name in ("PyQt5", "PyQt5.QtCore", "PyQt5.QtWidgets", "Flow_GUI"):
    sys.modules[name] = Empty(name)
sys.path.insert(0, os.getcwd())
import main
named = dict(x.split("=", 1) for x in sys.argv[1:] if "=" in x)
main.main([x for x in sys.argv[1:] if "=" not in x], named)
"""
)
ZONES_V2 = """
import runpy, sys
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
CLASSES_V2 = """
import json, sys
sys.path.insert(0, ".")
import AutoATES_classifier as model
given = json.loads(sys.argv[1])
model.SZ = given.pop("SZ")
model.AutoATES(**given)
"""
# AvaFrame takes half of the cores that this function names (CPUPercent = 50). With
# twice the number it starts one process for each core of the job. From 200 start
# cells on, the chunks and so the result are the same (docs/terrain-model.md).
RUN_V3 = (
    CORES_SET
    + f"""
multiprocessing.cpu_count = lambda: {2 * CORES}
"""
    + """
sys.path.insert(0, os.getcwd())
from autoates.comAutoATES.comAutoATES import load_config, runAutoATES
runAutoATES(config=load_config(sys.argv[1]))
"""
)


def grid(square: dict, cell_m: int, buffer_m: int) -> tuple[int, int, int]:
    """West and north edge, and the cells of one side, with the buffer. The
    buffer is never less than asked for."""
    steps = math.ceil(buffer_m / cell_m)
    west = square["west"] - steps * cell_m
    north = square["south"] + square["size_m"] + steps * cell_m
    return west, north, 2 * steps + math.ceil(square["size_m"] / cell_m)


def inside(square: dict, cell_m: int, buffer_m: int) -> list[tuple[int, int, float, float]]:
    """Row, column and center of each cell whose center is in the square."""
    west, north, side = grid(square, cell_m, buffer_m)
    size = square["size_m"]
    found = []
    for row in range(side):
        y = north - (row + 0.5) * cell_m
        for col in range(side):
            x = west + (col + 0.5) * cell_m
            if 0 < x - square["west"] < size and 0 < y - square["south"] < size:
                found.append((row, col, x, y))
    return found


def canopy_share(percent: int) -> float:
    """Flow-Py of version 2.0 multiplies its friction by this value, so it goes
    from 0 to 1. With 0 to 100, a forest would stop each avalanche. A value
    above 100 is no data, and counts as no trees."""
    return percent / 100 if 0 <= percent <= 100 else 0.0


def pixel(lon: float, lat: float, zoom: int) -> tuple[int, int, int, int]:
    """Tile column and row, and the pixel in the tile, on the web map grid."""
    n = 256 * 2**zoom
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return int(x) // 256, int(y) // 256, int(x) % 256, int(y) % 256


def settings_v3(text: str, work: Path, dem: Path, canopy: Path) -> str:
    """The settings of the commit, with the paths and no other change."""
    config = configparser.ConfigParser()
    config.read_string(text)
    config["General"]["working_dir"] = str(work)
    config["General"]["aoi_path"] = str(work / "no-outline.shp")  # the whole grid
    config["Input"]["dem_path"] = str(dem)
    config["Input"]["forest_canopy_path"] = str(canopy)
    with (work / "settings.ini").open("w") as file:
        config.write(file)
    return str(work / "settings.ini")


def say(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


def step(text: str) -> None:
    NOW["step"] = text
    say(text)


def opened(address: str):
    request = urllib.request.Request(address, headers={"User-Agent": AGENT})
    return urllib.request.urlopen(request, timeout=300)


def get(address: str, size: int | None = None) -> bytes:
    with opened(address) as answer:
        body = answer.read()
    if size is not None and len(body) != size:
        raise SystemExit(f"{address}: {len(body)} bytes, expected {size}")
    return body


def child(code: str, folder: Path, *words: str) -> subprocess.CompletedProcess:
    """Run in its own process. On a fault, the place of it (trial.fault)."""
    done = subprocess.run(
        [sys.executable, "-c", code, *words],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
    )
    # Before the fault, so that the counts of a flow stay when a later part breaks.
    FLOW.update(trial.flow_counts(done.stderr + done.stdout))
    if done.returncode:
        where = [trial.step_v3(done.stderr), trial.fault(done.stderr)]
        raise SystemExit("\n".join([f"exit code {done.returncode}", *filter(None, where)]))
    return done


def elevation(name: str, work: Path, cell_m: int, buffer_m: int) -> Path:
    """The elevation file on the grid of a version."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject

    if NOW["made_up"]:
        side = grid(FROZEN["square"], cell_m, buffer_m)[2]
        hill = np.array(made_up.heights(side, cell_m), "float32")
        return write(work / f"{name}.tif", hill, cell_m, buffer_m)
    data = FROZEN["data"][name]
    ((file, size),) = data["files"].items()
    path = work / Path(file).name
    path.write_bytes(get(f"{data['base']}/{file}", size))
    west, north, side = grid(FROZEN["square"], cell_m, buffer_m)
    out = np.full((side, side), NO_VALUE, "float32")
    with rasterio.open(path) as source:
        reproject(
            rasterio.band(source, 1),
            out,
            dst_transform=from_origin(west, north, cell_m, cell_m),
            dst_crs=FROZEN["square"]["crs"],
            dst_nodata=NO_VALUE,
            resampling=Resampling.bilinear,
        )
    if (out == NO_VALUE).any():
        raise SystemExit(f"{name}: a cell has no elevation")
    return write(work / f"{name}.tif", out, cell_m, buffer_m)


def write(path: Path, values, cell_m: int, buffer_m: int) -> Path:
    import rasterio
    from rasterio.transform import from_origin

    west, north, side = grid(FROZEN["square"], cell_m, buffer_m)
    with rasterio.open(
        path,
        "w",
        height=side,
        width=side,
        count=1,
        dtype=values.dtype,
        crs=FROZEN["square"]["crs"],
        transform=from_origin(west, north, cell_m, cell_m),
        nodata=NO_VALUE,
    ) as file:
        file.write(values, 1)
    return path


def canopy(cell_m: int, buffer_m: int):
    """Tree canopy in percent, cut out by the service on our own grid."""
    import numpy as np
    from rasterio.io import MemoryFile

    data = FROZEN["data"]["canopy"]
    west, north, side = grid(FROZEN["square"], cell_m, buffer_m)
    if NOW["made_up"]:
        return np.array(made_up.trees(side, cell_m), "int16")
    edge = side * cell_m
    code = FROZEN["square"]["crs"].split(":")[1]
    rule = {"mosaicMethod": "esriMosaicAttribute", "where": f"name = '{data['layer']}'"}
    query = {
        "bbox": f"{west},{north - edge},{west + edge},{north}",
        "bboxSR": code,
        "imageSR": code,
        "size": f"{side},{side}",
        "format": "tiff",
        "pixelType": "U8",
        "interpolation": "RSP_NearestNeighbor",
        "mosaicRule": json.dumps(rule),
        "f": "image",
    }
    body = get(f"{data['service']}/exportImage?{urllib.parse.urlencode(query)}")
    with MemoryFile(body) as memory, memory.open() as file:
        values = file.read(1).astype("int16")
    if values.shape != (side, side):
        raise SystemExit("canopy: the answer has another size")
    if not ((values > 0) & (values <= 100)).any():
        raise SystemExit("canopy: the answer has no tree")
    return np.where((values < 0) | (values > 100), 0, values).astype("int16")


def one(folder: Path, pattern: str) -> Path:
    found = sorted(folder.glob(pattern))
    if len(found) != 1:
        raise SystemExit(f"{pattern}: {len(found)} files, expected 1")
    return found[0]


def run_v2(code: Path, work: Path) -> Path:
    import numpy as np
    import rasterio

    asked = FROZEN["v2"]
    size = asked["cell_m"], asked["buffer_m"]
    model = work / "model"
    shutil.copytree(code, model)
    # The commit has the start zones of another place in the file that we read.
    zones = model / "PRA" / "PRA_binary.tif"
    zones.unlink(missing_ok=True)
    step("version 2.0: input")
    dem = elevation("dem_v2", work, *size)
    trees = canopy(*size)
    percent = write(work / "canopy.tif", trees, *size)
    share = np.vectorize(canopy_share, otypes=["float32"])(trees)
    forest = write(work / "forest.tif", share, *size)

    step("version 2.0: start zones")
    s = asked["start_zone"]
    numbers = ("radius_cells", "prob", "wind_dir", "wind_tolerance", "cutoff", "sieve_cells")
    words = [s["forest_type"], str(dem), str(percent), *(str(s[n]) for n in numbers)]
    child(ZONES_V2, model, "PRA/PRA_AutoATES-v2.0.py", *words)
    if not zones.exists():
        raise SystemExit("version 2.0: no start zones were made")

    step("version 2.0: flow")
    f = asked["flow"]
    flow = work / "flow"
    flow.mkdir()
    words = [str(x) for x in (f["alpha"], f["exponent"], flow, dem, zones)]
    words += [f"forest={forest}", f"flux={f['flux']}", f"max_z={f['max_z']}"]
    done = child(FLOW_V2, model / "FlowPy_detrainment", *words)
    FLOW.update(trial.counts_v2(done.stdout, CORES))
    trial.fault_v2(done.stdout, FLOW)
    with rasterio.open(one(flow, "res_*/cell_counts.tif")) as file:
        counts = np.minimum(file.read(1), MOST_COUNTED).astype("int16")
    with rasterio.open(one(flow, "res_*/FP_travel_angle.tif")) as file:
        angle = file.read(1).astype("int16")

    step("version 2.0: classes")
    out = work / "classes"
    out.mkdir()
    given = {
        "wd": str(out),
        "DEM": str(dem),
        "canopy": str(percent),
        "cell_count": str(write(work / "counts.tif", counts, *size)),
        "FP": str(write(work / "angle.tif", angle, *size)),
        "SZ": str(zones),
        **asked["classes"],
    }
    started = time.monotonic()
    child(CLASSES_V2, model, json.dumps(given))
    # Rounded up: a second here is about a minute in the full square.
    FLOW["classes_minutes"] = math.ceil((time.monotonic() - started) / 60 * 100) / 100
    return out / "ates_gen.tif"


def run_v3(code: Path, work: Path) -> Path:
    asked = FROZEN["v3"]
    size = asked["cell_m"], asked["buffer_m"]
    step("version 3.0: input")
    dem = elevation("dem_v3", work, *size)
    percent = write(work / "canopy.tif", canopy(*size), *size)
    text = (code / asked["settings"].split()[0]).read_text()
    step("version 3.0: all steps")
    done = child(RUN_V3, code, settings_v3(text, work, dem, percent))
    trial.fault_v3(FLOW, CORES)
    step("version 3.0: its record of the run")
    try:
        return Path(trial.raster_v3(json.loads(one(work, "run_*_manifest.json").read_text())))
    except SystemExit as error:
        # It logs the fault of a runout and goes on, so the place is in the log.
        place = trial.fault(done.stderr) if "Traceback" in done.stderr else ""
        raise SystemExit(f"{error}\n{place}".rstrip()) from None


def tile_of_map(version: str, zoom: int, column: int, row: int) -> bytes:
    """One picture of the public map. For the made-up hill, a made-up one."""
    if not NOW["made_up"]:
        tiles = FROZEN["data"]["public_map"]["tiles"]
        return get(f"{tiles}/{version}/{zoom}/{column}/{row}.png")
    from PIL import Image

    picture = Image.new("RGBA", (256, 256))
    for n, color in enumerate(compare.COLORS):
        picture.paste((*color, 255), (40 * n, 0, 40 * n + 40, 256))
    body = io.BytesIO()
    picture.save(body, "PNG")
    return body.getvalue()


def public(version: str, cells: list) -> tuple[list[int], int]:
    """The code of the public map at the center of each cell, and the number of
    tiles that do not exist. Such a tile has no color, so it is clear."""
    from PIL import Image
    from rasterio.warp import transform

    data = FROZEN["data"]["public_map"]
    zoom, tiles, missing = data["zoom"][version], {}, 0
    lon, lat = transform(
        FROZEN["square"]["crs"], "EPSG:4326", [c[2] for c in cells], [c[3] for c in cells]
    )
    found = []
    for at in zip(lon, lat, strict=True):
        column, row, x, y = pixel(*at, zoom)
        if (column, row) not in tiles:
            try:
                body = tile_of_map(version, zoom, column, row)
                tiles[column, row] = Image.open(io.BytesIO(body)).convert("RGBA").load()
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
                tiles[column, row] = None
                missing += 1
        tile = tiles[column, row]
        found.append(compare.CLEAR if tile is None else compare.code_of(tile[x, y]))
    return found, missing


def classes(version: str, raster: Path) -> tuple:
    """The classes, and the value for none. A raster on another grid, or with no
    class at all, is a fault."""
    import rasterio
    from rasterio.transform import from_origin

    asked = FROZEN[version]
    west, north, side = grid(FROZEN["square"], asked["cell_m"], asked["buffer_m"])
    expected = from_origin(west, north, asked["cell_m"], asked["cell_m"])
    with rasterio.open(raster) as file:
        values, empty, place = file.read(1), file.nodata, file.transform
    away = max(abs(getattr(place, n) - getattr(expected, n)) for n in "abcdef")
    if values.shape != (side, side) or away > 0.001:
        raise SystemExit(f"{version}: the result has another grid")
    known = values != NO_VALUE
    if empty is not None:
        known &= values != empty
    if not known.any():
        raise SystemExit(f"{version}: the result has no class in any cell")
    return values, empty


def check(version: str, raster: Path) -> dict:
    asked = FROZEN[version]
    cells = inside(FROZEN["square"], asked["cell_m"], asked["buffer_m"])
    values, empty = classes(version, raster)
    ours = [int(values[r, c]) for r, c, *_ in cells]
    ours = [None if v in (empty, NO_VALUE) else v for v in ours]
    theirs, missing = public(version, cells)
    found = compare.summary(ours, theirs, FROZEN["pass"]["min_share_equal"])
    return {**found, "no_value_of_ours": ours.count(None), "public_tiles_missing": missing}


def killed(events: str) -> int:
    """How many processes the kernel ended for memory in this container."""
    found = [x.split() for x in events.splitlines()]
    return sum(int(x[1]) for x in found if len(x) == 2 and x[0] == "oom_kill")


class Memory(threading.Thread):
    """The highest memory of this process and its children, once a second.
    Shared pages count for each process, so this makes it higher, never lower.

    A pool of processes waits forever for one that the kernel ended. So a kill
    ends the run here.

    each_minute gets the full minutes so far. A time limit ends the container with
    no word, and then this is all that is left."""

    def __init__(self, each_minute=lambda minutes: None):
        super().__init__(daemon=True)
        self.peak_mib = 0.0
        self.is_whole = False  # it measured from the start to the end
        self.each_minute = each_minute
        self.over = threading.Event()

    def run(self):
        import psutil

        me = psutil.Process()
        started, told, is_over = time.monotonic(), 0, False
        while not is_over:
            is_over = self.over.wait(1)
            minutes = int((time.monotonic() - started) / 60)
            if minutes > told:
                told = minutes
                self.each_minute(minutes)
            total = 0
            for process in (me, *me.children(recursive=True)):
                try:
                    total += process.memory_info().rss
                except psutil.Error:
                    continue
            self.peak_mib = max(self.peak_mib, total / 2**20)
            if EVENTS.exists() and killed(EVENTS.read_text()):
                say("The kernel ended a process for memory. No pass and no fail.")
                os._exit(3)
        self.is_whole = True


def measured(run, code: Path, work: Path, needed: dict, save) -> Path:
    """The raster of one version. Its minutes and its highest memory go into
    needed, also when it breaks. While it runs, each full minute is saved."""

    def each_minute(minutes: int) -> None:
        save({**needed, "more_than_minutes": minutes})

    work.mkdir(parents=True)
    each_minute(0)
    memory = Memory(each_minute)
    memory.start()
    started = time.monotonic()
    try:
        raster = run(code, work)
    finally:
        memory.over.set()
        memory.join()  # it must not save after this
        needed["minutes"] = round((time.monotonic() - started) / 60, 1)
        needed["peak_memory_mib"] = round(memory.peak_mib)
    if not memory.is_whole or needed["peak_memory_mib"] <= 0:
        raise SystemExit("the memory was not measured to the end")
    return raster


def keep(path: Path | None, result: dict) -> None:
    if path:
        # In one move: a time limit can end the container at any moment.
        part = path.with_suffix(".part")
        part.write_text(json.dumps(result))
        part.replace(path)


def words_of(error: BaseException) -> str:
    """What the public log may say of a fault. SystemExit has our own words."""
    if isinstance(error, SystemExit):
        return str(error)
    return trial.fault("".join(traceback.format_exception(error)))


def not_finished(stage: int, versions: dict) -> dict:
    """A result that is no pass and no fail."""
    where = {"made_up_hill": True} if NOW["made_up"] else {}
    return {"stage": stage, **where, "finished": False, "versions": versions}


def both(code: Path, work: Path, stage: int, result: Path | None, then) -> tuple[dict, bool]:
    """Both versions, and if both came to the end. then gets the raster of each and
    gives back its counts. What is there is printed and kept after each version: a
    later one can break or run into the time limit."""
    found = {}
    for version, run in (("v3", run_v3), ("v2", run_v2)):
        one = found[version] = {"finished": False}

        def save(now: dict, version=version) -> None:
            keep(result, not_finished(stage, {**found, version: now}))

        FLOW.clear()
        NOW["step"] = "start"
        try:
            raster = measured(run, code / version, work / version, one, save)
            one.update(FLOW)
            NOW["step"] = "result"
            one.update(then(version, raster))
            one["finished"] = True
        except (Exception, SystemExit) as error:  # noqa: BLE001  the other one still runs
            one.update(FLOW)
            say(f"{version} BROKE. Step: {NOW['step']}\n{words_of(error)}")
        say(f"{version}: {json.dumps(one)}")
        save(one)
    return found, all(x["finished"] for x in found.values())


def counts_of_tile(version: str, raster: Path) -> dict:
    """No comparison, and nothing of the classes. Only that they are there."""
    classes(version, raster)
    few = FLOW.get("least_release_cells", 0) < trial.SAME_CHUNKS_FROM
    if version == "v3" and few and not NOW["made_up"]:
        raise SystemExit("version 3.0: too few start cells for the same chunks")
    return {}


def small_tile(code: Path, work: Path, result: Path | None = None) -> dict:
    """The trial. The settings stay: only the place and the size are others."""
    full = FROZEN["square"]
    FROZEN["square"] = trial.tile(full)
    try:
        found, finished = both(code, work, 2, result, counts_of_tile)
    finally:
        FROZEN["square"] = full
    if not finished:
        return not_finished(2, found)
    sides = {
        version: tuple(
            grid(square, FROZEN[version]["cell_m"], FROZEN[version]["buffer_m"])[2]
            for square in (trial.tile(full), full)
        )
        for version in found
    }
    return {"stage": 2, **trial.verdict(found, sides, FROZEN["pass"]["memory_limit_mib"])}


def full_square(code: Path, work: Path, result: Path | None) -> dict:
    found, finished = both(code, work, 3, result, check)
    if not finished:
        return not_finished(3, found)
    peak = max(x["peak_memory_mib"] for x in found.values())
    return {"stage": 3, **compare.verdict(found, peak, FROZEN["pass"]["memory_limit_mib"])}


def sources() -> None:
    """Does each source answer? It reads no file to the end, and of the public map
    only that some pictures are there, not what they show."""
    from PIL import Image
    from rasterio.warp import transform

    for name in ("dem_v2", "dem_v3"):
        step(f"source {name}")
        data = FROZEN["data"][name]
        ((file, size),) = data["files"].items()
        with opened(f"{data['base']}/{file}") as answer:
            said = answer.headers.get("Content-Length")
        if said is not None and int(said) != size:
            raise SystemExit(f"{name}: {said} bytes, expected {size}")
    square = FROZEN["square"]
    at = [square["size_m"] * share for share in (0.25, 0.5, 0.75)]
    east = [square["west"] + x for x in at for _ in at]
    north = [square["south"] + y for _ in at for y in at]
    places = list(zip(*transform(square["crs"], "EPSG:4326", east, north), strict=True))
    for version, zoom in FROZEN["data"]["public_map"]["zoom"].items():
        step(f"source public map, {version}")
        there = 0
        for column, row in {pixel(*place, zoom)[:2] for place in places}:
            try:
                picture = Image.open(io.BytesIO(tile_of_map(version, zoom, column, row)))
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
                continue
            if picture.size != (256, 256):
                raise SystemExit("the pictures of the public map have another size")
            there += 1
        if not there:
            raise SystemExit("the public map has no picture in the square")


def counts_of_hill(version: str, raster: Path) -> dict:
    """The same way as in the full square, with a made-up public map."""
    counts_of_tile(version, raster)
    found = check(version, raster)
    if not found["cells"] or found["public_unreadable"]:
        raise SystemExit(f"{version}: the made-up public map was not read")
    return {}


def made_up_hill(code: Path, work: Path, result: Path | None = None) -> bool:
    """Both versions from start to end, with their own settings. The file that it
    leaves always says "not finished": the hill is no trial of the tile."""
    kept = copy.deepcopy(FROZEN)
    FROZEN["square"] = made_up.square(FROZEN["square"])
    for version in ("v2", "v3"):
        FROZEN[version] = {**FROZEN[version], "buffer_m": made_up.BUFFER_M}
    NOW["made_up"] = True
    try:
        return both(code, work, 2, result, counts_of_hill)[1]
    finally:
        NOW["made_up"] = False
        FROZEN.update(kept)


def quick_check(code: Path, work: Path, result: Path | None = None) -> int:
    keep(result, {**not_finished(2, {}), "made_up_hill": True})
    try:
        sources()
    except (Exception, SystemExit) as error:  # noqa: BLE001  the log is public
        say(f"BROKE. Step: {NOW['step']}\n{words_of(error)}")
        return 1
    finished = made_up_hill(code, work, result)
    say("The quick check has passed." if finished else "The quick check has failed.")
    return 0 if finished else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--code", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--stage", choices=("check", "tile", "full"), default="full")
    parser.add_argument("--result", type=Path, help="a file for the counts")
    given = parser.parse_args()
    code, work = given.code.resolve(), given.work.resolve()
    if given.stage == "check":
        return quick_check(code, work, given.result)
    if given.stage == "tile":
        found = small_tile(code, work, given.result)
    else:
        found = full_square(code, work, given.result)
    found = {"frozen_version": FROZEN["version"], "finished": True, **found}
    keep(given.result, found)
    print("RESULT", json.dumps(found), flush=True)
    return 0 if found["finished"] and found["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
