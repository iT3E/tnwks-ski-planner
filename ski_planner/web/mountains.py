"""The map of a resort for the 3D scene: terrain, trees, runs and lifts.

  python3 -m ski_planner.web.mountains FOLDER

The image build runs this. It reads mountains/<resort>.osm.json (runs and lifts,
a dated copy of OpenStreetMap) and mountains/<resort>.trees.bin (tree cover, made
by tools/tree_cover.py), and fetches the elevation tiles. It writes two files for
each resort: <resort>.json with the shapes and the credits, and <resort>.bin with
the heights and the trees. The browser gets only these two.

The plane of a resort is flat: x is meters to the east and y is meters to the
north, from the middle of its runs and lifts.
"""

import argparse
import hashlib
import json
import math
import struct
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .assets import THREADS, TILES, download

DATA = Path(__file__).resolve().parent.parent.parent / "mountains"
CELLS = (10, 12.5, 20)  # meters between two heights
# The grid of Crystal Mountain, the one that a person tried on a phone. A resort on
# more land takes the next cell, so that no page gets more data than that one.
MOST_CELLS = 401 * 621
MARGIN = 420  # meters of land around the runs and lifts
STEP = 0.1  # meters in one unit of height
# Zoom 14 has about 6.5 m to a pixel here, and zoom 13 about 13 m. The source of
# both is the 10 m model of the USGS, so zoom 14 keeps all of it.
ZOOM = 14
SIDE = 256
M_LAT = 111_132.0
M_LON = 111_320.0

# One checksum over the elevation tiles of each resort. After a change of the
# runs, the command prints the new one.
TERRAIN_SHA256 = {
    "49-degrees-north": "7eb02ad83cc0640f621b75bf3e079c2ab4d74ec68f81a886bb9bc4d6c172fc6a",
    "anthony-lakes": "fc876b0512bb8b952206fa3623f4b1b7869efe89e66d673ecfb72e19a38bc477",
    "bluewood": "a4a8a3be00f61b6a9f0f53cec33ba970424502cce29d3401c22d5534ff7e3566",
    "hoodoo": "e77de7e6456c22837f3ba2834fea2cf14a7c6fad28e0565a6d8dbc13bc9dde7f",
    "loup-loup": "afcff18f11e5bae49f296f52e9910b10588b616744e626bde59e60e915536d88",
    "mission-ridge": "02937e9aebe4eadd74ade74e8e0f5c0696a6aa1bb6de744ec24dec8376712c61",
    "mt-ashland": "5d6415bd8b1c1bc88ecb8ee58b9cd3470ee10395821863617699450806d24c58",
    "mt-bachelor": "6e2c3cec15337d8264515e3d786176eaa3d659cd1832046be7c1cd113ac93dcc",
    "mt-baker": "05076e296f3cf1e58e4c2ff85fa9ea11148eca8664236a03161d1728f1d302aa",
    "mt-hood-meadows": "97b9eb055d4d7f1c54859ef09d0dac28080e9cb070e35e5c55df0a25be41b862",
    "mt-hood-skibowl": "b721ccb0ffbd3ccc17ebb44faf47365e4430bbf851d2a2258568b527bd987e58",
    "mt-spokane": "ae3cceb08a62fc85c6adafe5a77413b14025ffaf9b86e104aeff2769d8bf6878",
    "stevens-pass": "5a9378c7477e19fa30d994e8b99ed6dab1f4af74b327dd9c6c5b5d4292c94221",
    "summit-at-snoqualmie": "975bca44d1e508511d3c357ab9dff9ddecd57507e20645ad34ef0a0301744069",
    "timberline": "74dc8ba6a787e1e314b94da6739778c38c711d62fa12a28a1d446e21807357f2",
    "white-pass": "0730c04d57738feb6e81dcf6afe9a64434971392ae6ee80b49ea708e3a50d8a9",
    "willamette-pass": "610f207d4d66290a7f0b71663b2fad74e0f0fb373ea546f2740f2ae75a58fe09",
    "crystal-mountain": "87d1064acaf37279fe25e880782a50e1ec405a25d60d95e1d45163d51ce02287",
}


@dataclass(frozen=True)
class Frame:
    """The piece of land of a resort, and the change from degrees to meters."""

    lat: float
    lon: float
    half_x: int
    half_y: int

    @property
    def m_lon(self) -> float:
        return M_LON * math.cos(math.radians(self.lat))

    def plane(self, lon: float, lat: float) -> tuple[float, float]:
        return (lon - self.lon) * self.m_lon, (lat - self.lat) * M_LAT

    def degrees(self, x: float, y: float) -> tuple[float, float]:
        return self.lon + x / self.m_lon, self.lat + y / M_LAT

    def size(self, cell: float) -> tuple[int, int]:
        return int(2 * self.half_x / cell) + 1, int(2 * self.half_y / cell) + 1

    @property
    def cell(self) -> float:
        return next(c for c in CELLS if math.prod(self.size(c)) <= MOST_CELLS)

    @property
    def tree_cell(self) -> float:
        """Meters between two values of tree cover."""
        return self.cell / 2


def frame(snapshot: dict) -> Frame:
    points = [p for one in snapshot["runs"] + snapshot["lifts"] for p in one["points"]]
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    lat, lon = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2

    def half(meters: float) -> int:
        return math.ceil((meters / 2 + MARGIN) / 100) * 100

    return Frame(
        round(lat, 5),
        round(lon, 5),
        half((max(lons) - min(lons)) * M_LON * math.cos(math.radians(lat))),
        half((max(lats) - min(lats)) * M_LAT),
    )


def world(lon: float, lat: float, zoom: int) -> tuple[float, float]:
    """The place in pixels of the tile grid."""
    n = SIDE * 2**zoom
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2
    return (lon + 180) / 360 * n, y * n


def tiles_of(land: Frame, zoom: int = ZOOM) -> list[tuple[int, int, int]]:
    west, south = land.degrees(-land.half_x, -land.half_y)
    east, north = land.degrees(land.half_x, land.half_y)
    left, top = world(west, north, zoom)
    right, bottom = world(east, south, zoom)
    return [
        (zoom, x, y)
        for x in range(int(left - 2) // SIDE, int(right + 2) // SIDE + 1)
        for y in range(int(top - 2) // SIDE, int(bottom + 2) // SIDE + 1)
    ]


def decode_png(body: bytes) -> list[bytes]:
    """The rows of a picture with 8 bits for each of red, green and blue."""
    if body[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    at, data, head = 8, b"", None
    while at < len(body):
        (length,), kind = struct.unpack(">I", body[at : at + 4]), body[at + 4 : at + 8]
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body[at + 8 : at + 8 + length])
        elif kind == b"IDAT":
            data += body[at + 8 : at + 8 + length]
        at += 12 + length
    if head is None or head[2] != 8 or head[3] != 2 or head[6] != 0:
        raise ValueError("a PNG of a kind that this reader does not know")
    width, height = head[0], head[1]
    raw, stride, rows = zlib.decompress(data), width * 3, []
    before = bytearray(stride)
    for n in range(height):
        at = n * (stride + 1)
        kind, row = raw[at], bytearray(raw[at + 1 : at + 1 + stride])
        if kind == 1:
            for i in range(3, stride):
                row[i] = (row[i] + row[i - 3]) & 255
        elif kind == 2:
            for i in range(stride):
                row[i] = (row[i] + before[i]) & 255
        elif kind == 3:
            for i in range(stride):
                row[i] = (row[i] + ((row[i - 3] if i > 2 else 0) + before[i]) // 2) & 255
        elif kind == 4:
            for i in range(stride):
                a, c = (row[i - 3], before[i - 3]) if i > 2 else (0, 0)
                b = before[i]
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                near = a if pa <= pb and pa <= pc else b if pb <= pc else c
                row[i] = (row[i] + near) & 255
        elif kind != 0:
            raise ValueError("a PNG with an unknown filter")
        rows.append(bytes(row))
        before = row
    return rows


def fetch_terrain(land: Frame) -> tuple[dict, int, str]:
    """The tiles, their size, and one checksum over their names and content."""
    tiles = tiles_of(land)

    def one(tile: tuple[int, int, int]) -> bytes:
        return download(TILES + "{}/{}/{}.png".format(*tile))

    with ThreadPoolExecutor(THREADS) as pool:
        bodies = list(pool.map(one, tiles))
    names = "".join(
        f"{z}/{x}/{y} {hashlib.sha256(body).hexdigest()}\n"
        for (z, x, y), body in zip(tiles, bodies, strict=True)
    )
    found = hashlib.sha256(names.encode()).hexdigest()
    rows = {(x, y): decode_png(b) for (_, x, y), b in zip(tiles, bodies, strict=True)}
    return rows, sum(map(len, bodies)), found


def heights(land: Frame, tiles: dict) -> list[list[float]]:
    """The height in meters of each cell, from the four pixels around it."""

    def pixel(px: int, py: int) -> float:
        row = tiles[px // SIDE, py // SIDE][py % SIDE]
        i = px % SIDE * 3
        return row[i] * 256 + row[i + 1] + row[i + 2] / 256 - 32768

    nx, ny = land.size(land.cell)
    across = []
    for i in range(nx):
        lon, _ = land.degrees(-land.half_x + i * land.cell, 0)
        across.append(world(lon, land.lat, ZOOM)[0] - 0.5)
    out = []
    for j in range(ny):
        _, lat = land.degrees(0, -land.half_y + j * land.cell)
        py = world(land.lon, lat, ZOOM)[1] - 0.5
        y0 = math.floor(py)
        t, row = py - y0, []
        for px in across:
            x0 = math.floor(px)
            s = px - x0
            top = pixel(x0, y0) * (1 - s) + pixel(x0 + 1, y0) * s
            low = pixel(x0, y0 + 1) * (1 - s) + pixel(x0 + 1, y0 + 1) * s
            row.append(top * (1 - t) + low * t)
        out.append(row)
    return out


def pack_heights(rows: list[list[float]]) -> tuple[float, bytes]:
    """Each height as the difference from what its three neighbors suggest.

    The low bytes come first and the high bytes second, so that gzip makes the
    file small. src/scene/pack.ts reads it.
    """
    low = min(map(min, rows))
    units = [[round((h - low) / STEP) for h in row] for row in rows]
    small, large = bytearray(), bytearray()
    for j, row in enumerate(units):
        for i, value in enumerate(row):
            left = row[i - 1] if i else 0
            under = units[j - 1][i] if j else 0
            corner = units[j - 1][i - 1] if i and j else 0
            rest = value - (left + under - corner if i and j else left + under)
            zigzag = rest * 2 if rest >= 0 else -rest * 2 - 1
            if zigzag > 65535:
                raise ValueError("the land is too steep for the file")
            small.append(zigzag & 255)
            large.append(zigzag >> 8)
    return low, bytes(small + large)


def shapes(land: Frame, things: list[dict], keep: tuple[str, ...]) -> list[dict]:
    out = []
    for one in things:
        flat: list[int] = []
        for lon, lat in one["points"]:
            flat += [round(v) for v in land.plane(lon, lat)]
        out.append({k: one[k] for k in keep if one.get(k) is not None} | {"points": flat})
    return out


def build(resort: str, folder: Path) -> tuple[int, int, bool]:
    """Write the two files. Returns the bytes fetched and written, and if the
    checksum is the known one."""
    snapshot = json.loads((DATA / f"{resort}.osm.json").read_text())
    land = frame(snapshot)
    tiles, fetched, found = fetch_terrain(land)
    low, packed = pack_heights(heights(land, tiles))
    nx, ny = land.size(land.cell)
    about = {
        "schema": 1,
        "id": resort,
        "half_x": land.half_x,
        "half_y": land.half_y,
        "heights": {"cell": land.cell, "nx": nx, "ny": ny, "low_m": round(low, 2), "step_m": STEP},
        "trees": None,
        "runs": shapes(land, snapshot["runs"], ("id", "name", "level", "area")),
        "lifts": shapes(land, snapshot["lifts"], ("id", "name", "kind", "seats")),
        "map_date": snapshot["taken_at"][:10],
        # The page says how many lines it does not show.
        "left_out": sum(x["reason"] == "backcountry" for x in snapshot.get("left_out", ())),
    }
    cover = DATA / f"{resort}.trees.bin"
    if cover.is_file():
        trees = json.loads((DATA / f"{resort}.trees.json").read_text())
        body = zlib.decompress(cover.read_bytes())
        tx, ty = land.size(land.tree_cell)
        if (trees["nx"], trees["ny"]) != (tx, ty) or len(body) != (tx * ty + 3) // 4:
            raise ValueError(f"{resort}: the tree cover is of another piece of land")
        about["trees"] = {
            "cell": land.tree_cell,
            "nx": tx,
            "ny": ty,
            "photo_year": trees["photo_year"],
        }
        packed += body
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(about, ensure_ascii=False, separators=(",", ":"))
    (folder / f"{resort}.json").write_text(text)
    (folder / f"{resort}.bin").write_bytes(packed)
    good = found == TERRAIN_SHA256.get(resort)
    if not good:
        print(f"the terrain of {resort} is different: {found} now", file=sys.stderr)
    return fetched, len(packed) + len(text), good


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    good = True
    resorts = sorted(f.name.removesuffix(".osm.json") for f in DATA.glob("*.osm.json"))
    for resort in resorts:
        fetched, size, same = build(resort, args.folder)
        good &= same
        print(f"{resort}: {fetched / 1e6:.1f} MB of tiles, {size / 1e6:.2f} MB for the page")
    (args.folder / "index.json").write_text(json.dumps(resorts))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
