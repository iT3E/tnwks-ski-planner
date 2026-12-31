"""Both programs run as in stage 3, but with few of their start cells (sample.py).

A program cuts its start cells into parts. Here each part keeps a few of them, chosen
by chance with a fixed seed, and the program does all else as always: the same grids,
the same number of parts and arrays, the merging, the reading and the writing. So the
memory and all that is not a start cell is measured, and only the start cells are
extrapolated (trial.py).

This file runs in the process of the program. What the program makes of so few start
cells is no map: nothing reads it, and sample.py deletes it. Only sample.py knows this
file. If it ever ran in stage 3, the map would be far too easy.
"""

import itertools
import json
import random
import time
from pathlib import Path

NOW: dict = {}


class Clocked(list):
    """Both programs read the row of a start cell once, when they begin with it. Before
    each one, and after the last one, they ask how many there are."""

    def __len__(self):
        NOW["end"] = time.perf_counter()
        return super().__len__()

    def __getitem__(self, at):
        NOW["times"].append(time.perf_counter())
        return super().__getitem__(at)


class Cleaner:
    """In place of the module gc in the flow of version 3.0. It cleans up once, at the end
    of a part. What comes before that call is for the start cells: it adds up one array for
    each of them. So their time ends here, and not after the last one."""

    def __init__(self, real):
        self.real = real

    def collect(self):
        NOW["end"] = time.perf_counter()
        return self.real.collect()


def chosen(cells: int, kept: int, seed: int, run: int, part: int) -> list[int]:
    """Which start cells of a part stay: all of a small part."""
    return sorted(random.Random(f"{seed}-{run}-{part}").sample(range(cells), min(cells, kept)))


def split(*args):
    """In place of split_release. The program has made its parts, and we thin each."""
    import numpy as np

    parts, first, cells = [], {}, []
    for part, whole in enumerate(NOW["split"](*args)):
        found = np.flatnonzero(whole > 0)
        few = np.zeros_like(whole)
        few_of_them = chosen(len(found), NOW["kept"], NOW["seed"], NOW["run"], part)
        stay = [found[n] for n in few_of_them[:: NOW["each"]]]
        few.reshape(-1)[stay] = 1
        if stay:
            first[int(stay[0])] = part
        cells.append(len(found))
        parts.append(few)
    NOW.update(first=first, name=f"{NOW['run']:03d}", run=NOW["run"] + 1)
    (NOW["folder"] / f"{NOW['name']}.json").write_text(json.dumps(cells))
    return parts


def start(*args):
    """In place of get_start_idx."""
    rows, columns = NOW["start"](*args)
    width = args[1].shape[1]
    NOW["places"] = [int(r) * width + int(c) for r, c in zip(rows, columns, strict=True)]
    return Clocked(rows), columns


def work(args):
    """In place of the function that works on one part."""
    import numpy as np

    stay = np.flatnonzero(args[NOW["release_at"]] > 0)
    NOW["times"] = []
    found = NOW["work"](args)
    done = time.perf_counter()
    if len(stay):
        # What comes after the end runs once for the part, not once for each start cell.
        times = [*NOW["times"], NOW["end"]]
        seconds = [b - a for a, b in itertools.pairwise(times)]
        name = f"{NOW['name']}-{NOW['first'][int(stay[0])]:03d}.json"
        timed = dict(zip(NOW["places"], seconds, strict=True))
        (NOW["folder"] / name).write_text(json.dumps([timed, done - NOW["end"]]))
    return found


def install(flow, name: str, release_at: int, kept: int, seed: int, folder: str, each: int) -> None:
    """flow is the module of the program, and name its function for one part. With each
    = 5, only every fifth of the kept start cells stays."""
    NOW.update(split=flow.split_release, start=flow.get_start_idx, work=getattr(flow, name))
    NOW.update(release_at=release_at, kept=kept, seed=seed, folder=Path(folder))
    NOW.update(each=each, run=0)
    flow.split_release, flow.get_start_idx = split, start
    if hasattr(flow, "gc"):
        flow.gc = Cleaner(flow.gc)
    setattr(flow, name, work)


def read(folder: Path) -> list[list[dict]]:
    """For each flow run and each part: its start cells, the places and the seconds of the
    few, in the order of their places, and the seconds of the clean-up after them."""
    runs = []
    for plan in sorted(folder.glob("[0-9][0-9][0-9].json")):
        parts = []
        for part, cells in enumerate(json.loads(plan.read_text())):
            path = folder / f"{plan.stem}-{part:03d}.json"
            timed, clean_up = json.loads(path.read_text()) if path.exists() else ({}, 0.0)
            places = sorted(map(int, timed))
            seconds = [timed[str(place)] for place in places]
            one = {"cells": cells, "places": places, "seconds": seconds}
            parts.append({**one, "clean_up": clean_up})
        runs.append(parts)
    return runs
