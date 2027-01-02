"""The invented ground under the sample places, for the 3D view.

No file is read and nobody is asked: each shape comes from the formulas below and from noise with
a fixed seed. The routes get the climb and the miles of the sample, so the picture fits the notes.
The files have the form of the resort maps (docs/web.md, "The 3D view of a spot").
"""

import json
import math
import threading
from itertools import pairwise
from random import Random

from .mountains import STEP, pack_heights

PATH = "/api/backcountry-sample/land/"
SEED = 11
MILE, FOOT = 1609.344, 0.3048
MARGIN = 1000  # meters of land around the routes, so that the mist at the edge covers none
CELLS = (20, 25, 100 / 3, 50)  # meters between two heights
MOST_CELLS = 100_000
TREE_LINE = 4700 * FOOT
NO_CLIMB = 1800  # ft, for the shape of a route whose climb the notes do not have

Point = tuple[float, float]


# The page shows it under the view, and draws no ground that names no source.
MADE_UP = "Made up for this sample. It is no real mountain"


def soft(low: float, high: float, x: float) -> float:
    t = min(1.0, max(0.0, (x - low) / (high - low)))
    return t * t * (3 - 2 * t)


class Noise:
    """Gradient noise, about -0.7 to 0.7. It is smooth and shows no squares."""

    def __init__(self, random: Random):
        self.order = list(range(256))
        random.shuffle(self.order)
        self.order += self.order
        self.turns = [(math.cos(k * math.pi / 32), math.sin(k * math.pi / 32)) for k in range(64)]

    def at(self, x: float, y: float) -> float:
        i, j = math.floor(x), math.floor(y)
        u, v = x - i, y - j
        p, q = self.order[i & 255] + (j & 255), self.order[(i & 255) + 1] + (j & 255)
        order, turns = self.order, self.turns
        a, b = turns[order[p] & 63]
        c, d = turns[order[q] & 63]
        e, f = turns[order[p + 1] & 63]
        g, h = turns[order[q + 1] & 63]
        s = u * u * u * (u * (u * 6 - 15) + 10)
        t = v * v * v * (v * (v * 6 - 15) + 10)
        low = (a * u + b * v) * (1 - s) + (c * (u - 1) + d * v) * s
        high = (e * u + f * (v - 1)) * (1 - s) + (g * (u - 1) + h * (v - 1)) * s
        return low + (high - low) * t


class Hill:
    """A high point with a ridge across the way up. 1 at its top, 0 at the start of the route."""

    def __init__(self, top: Point, climb: float, ridge: float):
        self.x, self.y = top
        self.climb = climb
        far = math.hypot(*top)
        self.ahead = (top[0] / far, top[1] / far)
        self.far, self.ridge = far, ridge

    def height(self, x: float, y: float) -> float:
        dx, dy = x - self.x, y - self.y
        along = dx * self.ahead[0] + dy * self.ahead[1]
        across = (dy * self.ahead[0] - dx * self.ahead[1]) * self.ridge
        t = (math.hypot(along, across, 0.05 * self.far) / self.far - 0.05) / 0.9512
        return self.climb * (math.exp(-1.3 * t) - 0.27253) / 0.72747


def way(random: Random, bearing: float, miles: float) -> list[Point]:
    """A line from the start at 0, 0 that wanders a bit, with the right length in the end."""
    a, b, c = (random.uniform(0, 2 * math.pi) for _ in range(3))
    made = []
    for k in range(61):
        t = k / 60
        aside = math.sin(math.pi * t) * (
            0.075 * math.sin(2 * math.pi * t + a)
            + 0.026 * math.sin(6 * math.pi * t + b)
            + 0.010 * math.sin(16 * math.pi * t + c)
        )
        made.append((t, aside))
    size = miles * MILE / length(made)
    s, c = math.sin(bearing), math.cos(bearing)
    return [(size * (t * s + d * c), size * (t * c - d * s)) for t, d in made]


def length(line: list[Point]) -> float:
    return sum(math.dist(a, b) for a, b in pairwise(line))


def way_down(up: list[Point], side: int) -> list[Point]:
    """Back to the start beside the way up, farthest from it in the middle."""
    far = 0.12 * length(up) * side
    last = len(up) - 1
    out = []
    for k in range(last, -1, -1):
        (ax, ay), (bx, by) = up[max(0, k - 4)], up[min(last, k + 4)]
        long = math.hypot(bx - ax, by - ay) or 1.0
        aside = far * math.sin(math.pi * k / last) ** 1.5
        out.append((up[k][0] - (by - ay) / long * aside, up[k][1] + (bx - ax) / long * aside))
    return out


class Ground:
    """The land of one place. The start of all its routes is at 0, 0."""

    def __init__(self, place: dict):
        random = Random(f"{SEED} {place['id']}")
        self.noise = Noise(random)
        routes = place["routes"]
        climbs = [((r["climb"] or {}).get("ft") or NO_CLIMB) * FOOT for r in routes]
        main = climbs.index(max(climbs))
        bearing = random.uniform(-0.8, 0.8)
        side = random.choice((-1, 1))
        aside = [0.0, 0.95 * side, -0.9 * side, 1.9 * side]
        others = iter(aside[1:])
        turns = [0.0 if i == main else next(others) for i in range(len(routes))]
        self.ways = [
            way(random, bearing + turn, r["miles_up"])
            for turn, r in zip(turns, routes, strict=True)
        ]
        self.hills = [
            Hill(w[-1], c, 0.62 if i == main else 0.85)
            for i, (w, c) in enumerate(zip(self.ways, climbs, strict=True))
        ]
        self.start = place["height_ft"] * FOOT - max(climbs)  # above the sea
        self.rough = min(260.0, max(60.0, 0.27 * max(climbs)))
        self.base = 0.0
        # The hills touch each other, so their sizes are found in a few turns.
        for _ in range(6):
            self.base += self.plain(0, 0)
            for hill, climb in zip(self.hills, climbs, strict=True):
                hill.climb += climb - self.plain(hill.x, hill.y)

    def plain(self, x: float, y: float) -> float:
        """The hills alone, in meters above the start. Where two meet, the edge is soft."""
        values = [hill.height(x, y) for hill in self.hills]
        most = max(values)
        return most + 25 * math.log(sum(math.exp((v - most) / 25) for v in values)) - self.base

    def relief(self, x: float, y: float) -> float:
        """Spurs and gullies, with about as much above as below zero."""
        at = self.noise.at
        x, y = x + 190 * at(x / 900, y / 900 + 50), y + 190 * at(x / 900 + 70, y / 900)
        size, weight, total = 1.0, 1.0, 0.0
        for k, wide in enumerate((2600, 1250, 600, 290)):
            r = 1.55 * at(x / wide + 17.3 * k, y / wide + 9.7 * k)
            s = (1 - math.sqrt(r * r + 0.002)) ** 2 * weight
            total += s * size
            weight, size = min(1.0, s * 1.6), size * 0.42
        return total - 0.62


class Near:
    """How far a place is from the nearest route, from a coarse grid."""

    CELL = 100

    def __init__(self, ways: list[list[Point]], west: float, south: float, nx: int, ny: int):
        points = [
            (ax + (bx - ax) * k / 2, ay + (by - ay) * k / 2)
            for w in ways
            for (ax, ay), (bx, by) in pairwise(w)
            for k in (0, 1, 2)
        ]
        self.west, self.south = west, south
        self.rows = [
            [
                min(math.dist((west + i * self.CELL, south + j * self.CELL), p) for p in points)
                for i in range(nx + 2)
            ]
            for j in range(ny + 2)
        ]

    def at(self, x: float, y: float) -> float:
        u, v = (x - self.west) / self.CELL, (y - self.south) / self.CELL
        i, j = int(u), int(v)
        s, t = u - i, v - j
        a, b = self.rows[j], self.rows[j + 1]
        return (a[i] * (1 - s) + a[i + 1] * s) * (1 - t) + (b[i] * (1 - s) + b[i + 1] * s) * t


def build(place: dict) -> tuple[dict, bytes]:
    """The two files of a place: what it has, and the heights with the forest."""
    ground = Ground(place)
    # The last of several routes is a sketch, and one with no known climb is too. A sketch of the
    # sample has no way down, so that the page shows that case as well.
    count = len(place["routes"])
    sketch = [r["climb"] is None or i == count - 1 > 0 for i, r in enumerate(place["routes"])]
    downs = [
        None if s else way_down(w, 1 if i % 2 else -1)
        for i, (w, s) in enumerate(zip(ground.ways, sketch, strict=True))
    ]
    points = [p for w in (*ground.ways, *filter(None, downs)) for p in w]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    mid_x, mid_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    half_x = math.ceil(((max(xs) - min(xs)) / 2 + MARGIN) / 100) * 100
    half_y = math.ceil(((max(ys) - min(ys)) / 2 + MARGIN) / 100) * 100

    def size(cell: float) -> tuple[int, int]:
        return round(2 * half_x / cell) + 1, round(2 * half_y / cell) + 1

    cell = next((c for c in CELLS if math.prod(size(c)) <= MOST_CELLS), CELLS[-1])
    nx, ny = size(cell)
    west, south = mid_x - half_x, mid_y - half_y
    near = Near(ground.ways, west, south, 2 * half_x // Near.CELL, 2 * half_y // Near.CELL)
    rows, forest = [], []
    for j in range(ny):
        y = south + j * cell
        row = []
        for i in range(nx):
            x = west + i * cell
            # The ground is calm under a route, so that its climb stays the one of the notes.
            calm = 0.14 + 0.86 * soft(40, 800, near.at(x, y))
            h = ground.start + ground.plain(x, y) + ground.rough * calm * ground.relief(x, y)
            row.append(h)
            wood = 1.6 * ground.noise.at(x / 1300 + 31, y / 1300) + 0.5 * ground.noise.at(
                x / 420, y / 420 + 31
            )
            share = soft(-0.4, 0.2, wood + 0.2) * soft(140, -140, h - TREE_LINE + 200 * wood)
            forest.append(min(3, int(share * 3.99)))
        rows.append(row)
    low, packed = pack_heights(rows)
    forest += [0] * (-len(forest) % 4)
    body = bytes(
        a | b << 2 | c << 4 | d << 6 for a, b, c, d in zip(*(iter(forest),) * 4, strict=True)
    )

    def flat(line: list[Point]) -> list[int]:
        return [round(v) for x, y in line for v in (x - mid_x, y - mid_y)]

    about = {
        "schema": 1,
        "id": place["id"],
        "half_x": half_x,
        "half_y": half_y,
        "heights": {"cell": cell, "nx": nx, "ny": ny, "low_m": round(low, 2), "step_m": STEP},
        "trees": {"cell": cell, "nx": nx, "ny": ny, "photo_year": None},
        "runs": [],
        "lifts": [],
        "routes": [
            {
                "id": r["id"],
                "name": r["name"],
                "points": flat(w),
                "down": flat(d) if d else None,
                "sketch": s,
            }
            for r, w, d, s in zip(place["routes"], ground.ways, downs, sketch, strict=True)
        ],
        "ground_sources": [{"title": MADE_UP, "url": None}],
        "map_date": "2027-01-01",
    }
    return about, packed + body


class SampleLand:
    """Makes the files of a place when somebody opens its view, and keeps them."""

    def __init__(self, places: list[dict]):
        self._places = {p["id"]: p for p in places}
        self._made: dict[str, bytes] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> bytes | None:
        """The body for a name such as meadow.json. None: there is no such file."""
        if name == "index.json":
            return json.dumps(sorted(self._places)).encode()
        place, _, kind = name.partition(".")
        if place not in self._places or kind not in ("json", "bin"):
            return None
        with self._lock:
            if name not in self._made:
                about, body = build(self._places[place])
                text = json.dumps(about, ensure_ascii=False, separators=(",", ":"))
                self._made |= {f"{place}.json": text.encode(), f"{place}.bin": body}
            return self._made[name]
