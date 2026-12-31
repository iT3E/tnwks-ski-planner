"""Both versions of the terrain model on one square, against the public map.

    python tools/terrain_model/run.py --code FOLDER --work FOLDER [--stage tile]

FOLDER of --code holds the two repositories of frozen.json, as v2/ and v3/, at
the commits named there. Nothing upstream is patched. It needs the packages of
environment.yaml, and it reads the web. It is no part of the image of the app.

The last line is the result as JSON: counts, and a pass or a fail. Neither this
line nor the log has the class of a place. A failed download ends the run.

With --stage tile it runs both versions on one small tile, does not compare it
with the public map, and tells what the full square would need (trial.py).
"""

import argparse
import configparser
import io
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import compare
import trial

HERE = Path(__file__).resolve().parent
FROZEN = json.loads((HERE / "frozen.json").read_text())
NO_VALUE = -9999
CORES = 4
MOST_COUNTED = 20000  # version 2.0 has no class for a count above this
AGENT = "ski-planner-terrain-check/1"
FLOW: dict[str, int] = {}  # the counts of the last flow of version 3.0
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
RUN_V3 = (
    CORES_SET
    + """
sys.path.insert(0, os.getcwd())
from autoates.comAutoATES.comAutoATES import load_config, runAutoATES
print("RASTER", runAutoATES(config=load_config(sys.argv[1]))["_outputs"]["ates_raster"])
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


def get(address: str, size: int | None = None) -> bytes:
    request = urllib.request.Request(address, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=300) as answer:
        body = answer.read()
    if size is not None and len(body) != size:
        raise SystemExit(f"{address}: {len(body)} bytes, expected {size}")
    return body


def child(code: str, folder: Path, *words: str) -> str:
    """Run in its own process. On a fault, the place of it (trial.fault)."""
    done = subprocess.run(
        [sys.executable, "-c", code, *words],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise SystemExit(f"exit code {done.returncode}\n{trial.fault(done.stderr)}")
    FLOW.update(trial.flow_counts(done.stderr + done.stdout))
    return done.stdout


def elevation(name: str, work: Path, cell_m: int, buffer_m: int) -> Path:
    """The elevation file on the grid of a version."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject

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
    dem = elevation("dem_v2", work, *size)
    trees = canopy(*size)
    percent = write(work / "canopy.tif", trees, *size)
    share = np.vectorize(canopy_share, otypes=["float32"])(trees)
    forest = write(work / "forest.tif", share, *size)

    say("version 2.0: start zones")
    s = asked["start_zone"]
    numbers = ("radius_cells", "prob", "wind_dir", "wind_tolerance", "cutoff", "sieve_cells")
    words = [s["forest_type"], str(dem), str(percent), *(str(s[n]) for n in numbers)]
    child(ZONES_V2, model, "PRA/PRA_AutoATES-v2.0.py", *words)
    zones = model / "PRA" / "PRA_binary.tif"

    say("version 2.0: flow")
    f = asked["flow"]
    flow = work / "flow"
    flow.mkdir()
    words = [str(x) for x in (f["alpha"], f["exponent"], flow, dem, zones)]
    words += [f"forest={forest}", f"flux={f['flux']}", f"max_z={f['max_z']}"]
    child(FLOW_V2, model / "FlowPy_detrainment", *words)
    with rasterio.open(one(flow, "res_*/cell_counts.tif")) as file:
        counts = np.minimum(file.read(1), MOST_COUNTED).astype("int16")
    with rasterio.open(one(flow, "res_*/FP_travel_angle.tif")) as file:
        angle = file.read(1).astype("int16")

    say("version 2.0: classes")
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
    child(CLASSES_V2, model, json.dumps(given))
    return out / "ates_gen.tif"


def run_v3(code: Path, work: Path) -> Path:
    asked = FROZEN["v3"]
    size = asked["cell_m"], asked["buffer_m"]
    dem = elevation("dem_v3", work, *size)
    percent = write(work / "canopy.tif", canopy(*size), *size)
    text = (code / asked["settings"].split()[0]).read_text()
    say("version 3.0: all steps")
    said = child(RUN_V3, code, settings_v3(text, work, dem, percent))
    return Path([x for x in said.splitlines() if x.startswith("RASTER ")][-1].split(" ", 1)[1])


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
                body = get(f"{data['tiles']}/{version}/{zoom}/{column}/{row}.png")
                tiles[column, row] = Image.open(io.BytesIO(body)).convert("RGBA").load()
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
                tiles[column, row] = None
                missing += 1
        tile = tiles[column, row]
        found.append(compare.CLEAR if tile is None else compare.code_of(tile[x, y]))
    return found, missing


def check(version: str, raster: Path) -> dict:
    import rasterio

    asked = FROZEN[version]
    size = asked["cell_m"], asked["buffer_m"]
    cells = inside(FROZEN["square"], *size)
    side = grid(FROZEN["square"], *size)[2]
    with rasterio.open(raster) as file:
        values, empty = file.read(1), file.nodata
    if values.shape != (side, side):
        raise SystemExit(f"{version}: the result has another grid")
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
    ends the run here."""

    def __init__(self):
        super().__init__(daemon=True)
        self.peak_mib = 0.0
        self.over = threading.Event()

    def run(self):
        import psutil

        me = psutil.Process()
        while not self.over.wait(1):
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


def measured(run, code: Path, work: Path) -> tuple[Path, dict]:
    """The raster of one version, with its minutes and its highest memory."""
    work.mkdir(parents=True)
    memory = Memory()
    memory.start()
    started = time.monotonic()
    raster = run(code, work)
    memory.over.set()
    return raster, {
        "minutes": round((time.monotonic() - started) / 60, 1),
        "peak_memory_mib": round(memory.peak_mib),
    }


def keep(path: Path | None, result: dict) -> None:
    if path:
        path.write_text(json.dumps(result))


def small_tile(code: Path, work: Path) -> dict:
    """The trial. The settings stay: only the place and the size are others."""
    full = FROZEN["square"]
    found = {}
    FROZEN["square"] = trial.tile(full)
    try:
        for version, run in (("v3", run_v3), ("v2", run_v2)):
            found[version] = measured(run, code / version, work / version)[1]
            if version == "v3":
                found[version].update(FLOW)
            say(f"{version}: {json.dumps(found[version])}")
        sides = {
            version: tuple(
                grid(square, FROZEN[version]["cell_m"], FROZEN[version]["buffer_m"])[2]
                for square in (FROZEN["square"], full)
            )
            for version in found
        }
    finally:
        FROZEN["square"] = full
    return {"stage": 2, **trial.verdict(found, sides, FROZEN["pass"]["memory_limit_mib"])}


def full_square(code: Path, work: Path, result: Path | None) -> dict:
    found = {}
    for version, run in (("v3", run_v3), ("v2", run_v2)):
        raster, needed = measured(run, code / version, work / version)
        found[version] = {**check(version, raster), **needed}
        # Printed and kept at once: a later version can run into the time limit.
        say(f"{version}: {json.dumps(found[version])}")
        keep(result, {"stage": 3, "finished": False, "versions": found})
    peak = max(x["peak_memory_mib"] for x in found.values())
    return {"stage": 3, **compare.verdict(found, peak, FROZEN["pass"]["memory_limit_mib"])}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--code", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--stage", choices=("tile", "full"), default="full")
    parser.add_argument("--result", type=Path, help="a file for the counts")
    given = parser.parse_args()
    code, work = given.code.resolve(), given.work.resolve()
    if given.stage == "tile":
        found = small_tile(code, work)
    else:
        found = full_square(code, work, given.result)
    found = {"frozen_version": FROZEN["version"], "finished": True, **found}
    keep(given.result, found)
    print("RESULT", json.dumps(found), flush=True)
    return 0 if found["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
