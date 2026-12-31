"""Both versions of the terrain model on one square, against the public map.

    python tools/terrain_model/run.py --code FOLDER --work FOLDER

FOLDER of --code holds the two repositories of frozen.json, as v2/ and v3/, at
the commits named there. Nothing upstream is patched. It needs the packages of
environment.yaml, and it reads the web. It is no part of the image of the app.

The last line is the result as JSON: counts, and a pass or a fail. Neither this
line nor the log has the class of a place. A failed download ends the run.
"""

import argparse
import configparser
import io
import json
import math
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

HERE = Path(__file__).resolve().parent
FROZEN = json.loads((HERE / "frozen.json").read_text())
NO_VALUE = -9999
CORES = 4
MOST_COUNTED = 20000  # version 2.0 has no class for a count above this
AGENT = "ski-planner-terrain-check/1"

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
    """Run in its own process. On a fault, the end of its output."""
    done = subprocess.run(
        [sys.executable, "-c", code, *words],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise SystemExit((done.stdout + done.stderr)[-3000:])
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
