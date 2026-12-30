"""Fetch what the pages need, so that the browser calls no third party.

  python3 -m ski_planner.web.assets FOLDER [--write-lock]

The image build runs this. It writes the map library and the fonts to
FOLDER/vendor, and the elevation tiles to FOLDER/tiles. Each package has the
checksum of its registry here, and each tile has one in tiles.lock. A file
that changed stops the build.
"""

import argparse
import base64
import hashlib
import io
import json
import math
import sys
import tarfile
import urllib.error
import urllib.request
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import register

LOCK = Path(__file__).resolve().parent / "tiles.lock"

NPM = "https://registry.npmjs.org/"
# Package, version, checksum of the registry, and its files.
PACKAGES = (
    (
        "maplibre-gl",
        "6.23.1",
        "sha512-9vAWeyIugeEHxp64//YDmnQmM7jEBzpxrw6iZVqwYrDo8BSz1/9H5Dy3OzlaizwDVaZEXP5pf3BvNHZOlkMm9Q==",
        {
            "dist/maplibre-gl.mjs": "maplibre-gl.mjs",
            "dist/maplibre-gl-worker.mjs": "maplibre-gl-worker.mjs",
            "dist/maplibre-gl.css": "maplibre-gl.css",
            "LICENSE.txt": "maplibre-gl.LICENSE.txt",
        },
    ),
    (
        "@fontsource/barlow-condensed",
        "6.0.2",
        "sha512-aUEP1DM6ot/sG3wNwPseY0nNSoxZgDehH8K1sCXFWqEGJ1J+7gk0hLI5QIbjhGOAiVHTlweMaEtqg1ZpJamwKQ==",
        {
            "files/barlow-condensed-latin-600-normal.woff2": "barlow-condensed-600.woff2",
            "files/barlow-condensed-latin-700-normal.woff2": "barlow-condensed-700.woff2",
            "LICENSE": "barlow-condensed.LICENSE.txt",
        },
    ),
    (
        "@fontsource-variable/atkinson-hyperlegible-next",
        "6.0.1",
        "sha512-otWIsmqLws0zFW/rWBAbwx4O12u3w+Q9qqY8O63YOGrmVGxJ02bdqBLsbxsI4L6jZdq8tbd+9XwxB56tr8/QaA==",
        {
            "files/atkinson-hyperlegible-next-latin-wght-normal.woff2": "atkinson-next.woff2",
            "LICENSE": "atkinson-next.LICENSE.txt",
        },
    ),
)

# Terrain Tiles on AWS Open Data. The page and docs/web.md hold the credits.
TILES = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/"
# The map of the starts: Washington and Oregon.
REGION = (41.9, 49.1, -124.9, -116.6)  # south, north, west, east
REGION_ZOOMS = (5, 6, 7, 8)
# Around each resort: zoom, and km from its point to each side.
RESORT_ZOOMS = ((9, 10), (10, 10), (11, 8), (12, 6), (13, 4.5))
KM_PER_DEGREE = 111.32
THREADS = 12
TRIES = 4

Tile = tuple[int, int, int]


def tile_at(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    n = 2**zoom
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2
    return int((lon + 180) / 360 * n), int(y * n)


def tiles_in(south: float, north: float, west: float, east: float, zoom: int) -> set[Tile]:
    left, top = tile_at(north, west, zoom)
    right, bottom = tile_at(south, east, zoom)
    return {(zoom, x, y) for x in range(left, right + 1) for y in range(top, bottom + 1)}


def wanted(resorts: Iterable[register.ResortEntry]) -> list[Tile]:
    tiles: set[Tile] = set()
    for zoom in REGION_ZOOMS:
        tiles |= tiles_in(*REGION, zoom)
    for r in resorts:
        for zoom, km in RESORT_ZOOMS:
            up = km / KM_PER_DEGREE
            side = up / math.cos(math.radians(r.lat))
            tiles |= tiles_in(r.lat - up, r.lat + up, r.lon - side, r.lon + side, zoom)
    return sorted(tiles)


def download(url: str) -> bytes:
    for attempt in range(1, TRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as answer:
                return answer.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == TRIES:
                raise
        except OSError:
            if attempt == TRIES:
                raise
    raise AssertionError


def fetch_packages(folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    size = 0
    for name, version, checksum, names in PACKAGES:
        packed = download(f"{NPM}{name}/-/{name.split('/')[-1]}-{version}.tgz")
        found = "sha512-" + base64.b64encode(hashlib.sha512(packed).digest()).decode()
        if found != checksum:
            raise SystemExit(f"{name} {version}: the checksum is different")
        with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as archive:
            for source, target in names.items():
                # Read by name and write under our name: no path of the
                # archive reaches the disk.
                body = archive.extractfile(f"package/{source}").read()
                (folder / target).write_bytes(body)
                size += len(body)
    return size


def read_lock() -> dict[Tile, str]:
    lines = LOCK.read_text().split("\n") if LOCK.is_file() else []
    lock = {}
    for line in lines:
        if line and not line.startswith("#"):
            name, checksum = line.split()
            z, x, y = map(int, name.split("/"))
            lock[z, x, y] = checksum
    return lock


def fetch_tiles(folder: Path, tiles: list[Tile], write_lock: bool) -> int:
    lock = read_lock()
    if not write_lock and set(lock) != set(tiles):
        raise SystemExit("tiles.lock does not match the register: run with --write-lock")

    def one(tile: Tile) -> tuple[str, int]:
        z, x, y = tile
        body = download(f"{TILES}{z}/{x}/{y}.png")
        checksum = hashlib.sha256(body).hexdigest()
        if not write_lock and checksum != lock[tile]:
            raise SystemExit(f"tile {z}/{x}/{y}: the checksum is different")
        place = folder / str(z) / str(x)
        place.mkdir(parents=True, exist_ok=True)
        (place / f"{y}.png").write_bytes(body)
        return checksum, len(body)

    with ThreadPoolExecutor(THREADS) as pool:
        done = list(pool.map(one, tiles))
    if write_lock:
        rows = [f"{z}/{x}/{y} {c}" for (z, x, y), (c, _) in zip(tiles, done, strict=True)]
        LOCK.write_text("# zoom/x/y and sha256 of each elevation tile\n" + "\n".join(rows) + "\n")
    size = sum(n for _, n in done)
    index = {"bytes": size, "tiles": [f"{z}/{x}/{y}" for z, x, y in tiles]}
    (folder / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    return size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--write-lock", action="store_true")
    args = parser.parse_args(argv)
    tiles = wanted(register.load().resorts)
    library = fetch_packages(args.folder / "vendor")
    size = fetch_tiles(args.folder / "tiles", tiles, args.write_lock)
    print(f"library and fonts: {library / 1e6:.1f} MB, {len(tiles)} tiles: {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
