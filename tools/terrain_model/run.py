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
