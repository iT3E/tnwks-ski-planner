"""The ground of one real backcountry place for the 3D view: heights, trees and route lines.

  python3 -m ski_planner.spot_ground --places FILE --elevation LIST --sources FILE
      --out FOLDER [--trees FOLDER] ID [ID ...]

It is for the picture only. Nothing here feeds a class, a caution or a rank, and the picture is no
avalanche rating. It asks nobody: each input is a file, and the folders come from outside. The same
input gives the same bytes. docs/spot-ground.md has the forms and what the checks do not show.
"""

import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import sys
import time
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ski_planner import elevation_file, elevation_list, places, utm
from ski_planner.elevation_list import Tile
from ski_planner.places import Place, PlaceError
from ski_planner.web import mountains

CELLS = (10, 12.5, 20, 25, 50)  # meters between two heights. The source has cells of 10 m
MARGIN = 1000  # meters of land around the lines, so that the mist at the edge covers none
LEAST_HALF = 1500  # meters from the middle to each side, also for a place with no line
MOST_HALF = 12_400  # a line that goes farther is a wrong point, or too much for one picture
_BESIDE_M = 100.0  # more ground around the land, for the four cells at its edge
_SHA256 = re.compile(r"[0-9a-f]{64}")
# The rules of tools/tree_cover.py. Files with other rules, or with none, count as no trees: the first
# rules took a lake and a cliff in the shade for forest. A change of a rule there needs a new number.
TREE_RULES = 2
# The USGS makes each lake and pond of 0.8 hectares or more flat in its elevation data (Lidar Base
# Specification, hydro-flattening). No land is flat to 5 mm over such an area. Half of the size is
# enough here, because the cells at the shore lie between the water and the bank.
FLAT_M = 0.005
LEAST_WATER_M2 = 4000
INDEX = "index"

NO_ENTRY = "place_not_in_the_list"
TWICE = "place_two_times_in_the_list"
RESERVED = "id_is_reserved"
TOO_LARGE = "land_too_large"
NO_TILE = "no_elevation_file_for_this_land"
NO_SOURCE = "elevation_has_no_source"
OTHER_FILE = "elevation_is_an_other_file"
HOLE = "ground_has_a_hole"
TOO_COARSE = "ground_too_coarse"
TOO_STEEP = "ground_too_steep"
DISK = "disk_error"
NOT_CLEAN = "disk_error_folder_not_clean"
TREES = "trees_broken"
OTHER_LAND = "trees_of_an_other_land"


# The source has cells of 10 m. The rest is for a number that was rounded.
MOST_READ_M = 10.001


class InputError(Exception):
    """A file that all places need is wrong, so no place is made and nothing changes."""


class NoGround(Exception):
    """This place gets no files. The reason has no name and no point of the place."""


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    date: str

    def for_page(self) -> dict:
        return {"title": self.title, "url": self.url}


@dataclass(frozen=True)
class Land(mountains.Frame):
    """The piece of land of a place. The plane is the one of the resorts."""

    @property
    def cell(self) -> float:
        return next(c for c in CELLS if math.prod(self.size(c)) <= mountains.MOST_CELLS)


def land_of(place: Place) -> Land:
    """The land around the lines and the point of the place."""
    lines = [r.line for r in place.routes if r.line]
    points = [(place.lon, place.lat), *(p for x in lines for p in (*x.up, *(x.down or ())))]
    (west, east), (south, north) = ((min(x), max(x)) for x in zip(*points, strict=True))
    lat, lon = round((south + north) / 2, 5), round((west + east) / 2, 5)
    plane = Land(lat, lon, 0, 0)

    def half(meters: float) -> int:
        return max(LEAST_HALF, math.ceil((meters + MARGIN) / 100) * 100)

    flat = [plane.plane(*p) for p in points]
    half_x, half_y = (half(max(abs(p[i]) for p in flat)) for i in (0, 1))
    if max(half_x, half_y) > MOST_HALF:
        raise NoGround(TOO_LARGE)
    return Land(lat, lon, half_x, half_y)


def read_source(data: object) -> Source:
    """Title, address and date. A source that lacks one of them is none."""
    try:
        if set(data) != {"title", "url", "date"} or not all(type(x) is str for x in data.values()):
            raise ValueError
        places.check_source(data["title"], data["url"])
        if date.fromisoformat(data["date"]).isoformat() != data["date"]:
            raise ValueError
    except (TypeError, ValueError, AttributeError, PlaceError):
        raise ValueError("a source needs a title, an https address and a date") from None
    return Source(**data)


def read_sources(path: Path) -> dict[str, Source]:
    """The source of each elevation file, by the SHA-256 of the file."""
    try:
        file = json.loads(path.read_bytes())
        if set(file) != {"schema", "files"} or file["schema"] != 1:
            raise ValueError
        if not all(_SHA256.fullmatch(name) for name in file["files"]):
            raise ValueError
        return {name: read_source(source) for name, source in file["files"].items()}
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        raise InputError("sources_broken") from None


class Maker:
    """All inputs but the place. It can make many places, and each one alone."""

    def __init__(
        self,
        listed: Path,
        elevation: Path,
        sources: Path,
        out: Path,
        trees: Path | None = None,
    ):
        try:
            self.listed = places.entries(listed)
        except (OSError, PlaceError):
            raise InputError("place_list_broken") from None
        try:
            self.tiles = elevation_list.load(elevation)
        except (OSError, elevation_list.ListError):
            raise InputError("elevation_list_broken") from None
        self.sources, self.out, self.trees = read_sources(sources), out, trees
        if trees and not trees.is_dir():
            raise InputError("trees_folder_missing")
        if trees and trees.resolve() == out.resolve():
            raise InputError("trees_and_out_are_one_folder")
        self._is_right: dict[Path, bool] = {}

    def make(self, place_id: str) -> dict:
        """Write the files of this place, and say what they hold. After a fault this place has no
        files, also none of an older run: the folder shows only what today's input gives."""
        if not places.is_id(place_id) or place_id == INDEX:
            raise NoGround(RESERVED if place_id == INDEX else NO_ENTRY)
        try:
            about, body, more = self.build(self.entry(place_id))
            text = json.dumps(about, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            self.save(place_id, body, text.encode())
        except (NoGround, OSError) as fault:
            try:
                self.remove(place_id)
            except OSError:
                raise NoGround(NOT_CLEAN) from None
            if isinstance(fault, OSError):  # its text has the path
                raise NoGround(DISK) from None
            raise
        return about | more | {"bytes": len(body) + len(text.encode())}

    def save(self, place_id: str, body: bytes, text: bytes) -> None:
        """The index loses the place first and gets it back last, and the text is away while the
        heights change. So a run that stops in between leaves no old text with new heights, and no
        place in the index without its files. A page that has the old text already can still get
        the new heights."""
        self.out.mkdir(parents=True, exist_ok=True)
        self.write_index(without=place_id)
        (self.out / f"{place_id}.json").unlink(missing_ok=True)
        _write(self.out / f"{place_id}.bin", body)
        _write(self.out / f"{place_id}.json", text)
        self.write_index()

    def remove(self, place_id: str) -> None:
        if self.out.is_dir():
            # The index first, as in save. A full disk takes no new index, and then the files still go.
            with contextlib.suppress(OSError):
                self.write_index(without=place_id)
            for kind in ("json", "bin"):
                (self.out / f"{place_id}.{kind}").unlink(missing_ok=True)
            self.write_index()

    def write_index(self, without: str = INDEX) -> None:
        """The places that have both files, from the folder itself."""
        found = {f.stem for f in self.out.glob("*.json")} & {f.stem for f in self.out.glob("*.bin")}
        names = sorted(x for x in found - {INDEX, without} if places.is_id(x))
        _write(self.out / f"{INDEX}.json", json.dumps(names).encode())

    def entry(self, place_id: str) -> Place:
        """Only this entry is read in full, so a fault in an other one does not count here."""
        found = [x for x in self.listed if isinstance(x, dict) and x.get("id") == place_id]
        if len(found) != 1:
            raise NoGround(TWICE if found else NO_ENTRY)
        try:
            return places.one(found[0])
        except PlaceError as fault:
            raise NoGround(f"entry_broken ({fault})") from None

    def build(self, place: Place) -> tuple[dict, bytes, dict]:
        """The text and the numbers for the page, and what only the one who runs this reads."""
        land = land_of(place)
        rows, source, read_m = self.heights(land)
        try:
            low, body = mountains.pack_heights(rows)
        except ValueError:  # a jump of thousands of meters from cell to cell
            raise NoGround(TOO_STEEP) from None
        nx, ny = land.size(land.cell)
        trees, cover, tree_source, said = self.forest(place.id, land)
        if trees:
            water = level_water(rows, land.cell)
            cover = without_water(cover, trees["nx"], trees["ny"], water)
            said = f"{said}, {sum(map(sum, water)) / (nx * ny):.1%} is level water with no trees"
        about = {
            "schema": 1,
            "id": place.id,
            "half_x": land.half_x,
            "half_y": land.half_y,
            "heights": {
                "cell": land.cell,
                "nx": nx,
                "ny": ny,
                "low_m": round(low, 2),
                "step_m": mountains.STEP,
            },
            "trees": trees,
            "runs": [],
            "lifts": [],
            "routes": [
                {
                    "id": r.id,
                    "name": r.name,
                    "points": _flat(land, r.line.up),
                    "down": _flat(land, r.line.down) if r.line.down else None,
                    "sketch": r.line.is_sketch,
                }
                for r in place.routes
                if r.line
            ],
            "ground_sources": [s.for_page() for s in (source, tree_source) if s],
            "map_date": source.date,
        }
        return about, body + cover, {"read_m": read_m, "trees_said": said}

    def heights(self, land: Land) -> tuple[list[list[float]], Source, float]:
        """The height of each cell in meters, rows from south to north, where they come from, and the
        size of the cells in the file.

        elevation_file checks the whole file with its known points first. This is the check of the
        avalanche part, and no second and weaker one."""
        west, south = land.degrees(-land.half_x - _BESIDE_M, -land.half_y - _BESIDE_M)
        east, north = land.degrees(land.half_x + _BESIDE_M, land.half_y + _BESIDE_M)
        tile = next(
            (
                t
                for t in self.tiles
                if t.box[0] <= west and t.box[1] <= south and east <= t.box[2] and north <= t.box[3]
            ),
            None,
        )
        if tile is None:
            raise NoGround(NO_TILE)
        source = self.sources.get(tile.sha256)
        if source is None:
            raise NoGround(NO_SOURCE)
        if not self._is_the_file(tile):
            raise NoGround(OTHER_FILE)
        box = (west, south, east, north)
        loaded = elevation_file.load(tile.path, tile.known, tile.stated, box)
        if loaded.ground is None:
            raise NoGround(loaded.fault)
        read_m = loaded.ground.cell_m
        if read_m > MOST_READ_M:
            raise NoGround(f"{TOO_COARSE} ({read_m:g} m)")
        return list(_rows(land, loaded.ground)), source, read_m

    def _is_the_file(self, tile: Tile) -> bool:
        if tile.path not in self._is_right:
            try:
                with tile.path.open("rb") as file:
                    found = hashlib.file_digest(file, "sha256").hexdigest()
            except OSError:
                found = None
            self._is_right[tile.path] = found == tile.sha256
        return self._is_right[tile.path]

    def forest(self, place_id: str, land: Land) -> tuple[dict | None, bytes, Source | None, str]:
        """The tree cover that tools/tree_cover.py made for this land, and one line about it. No
        file, or one of other rules: no trees, and the ground without them is a full result. Trees
        of an other land or with no source are a fault."""
        file = self.trees / f"{place_id}.trees.json" if self.trees else None
        if file is None or not file.exists():
            return None, b"", None, "no trees"
        nx, ny = land.size(land.tree_cell)
        size = (nx * ny + 3) // 4
        try:
            about = json.loads(file.read_bytes())
            if about.get("rules") != TREE_RULES:
                return None, b"", None, "no trees (the files have other rules, make them again)"
            source, year = read_source(about["source"]), about["photo_year"]
            not_told = f"{about['share_not_told']:.1%}"
            is_same = [about[k] for k in ("lat", "lon", "half_x", "half_y", "nx", "ny")] == [
                land.lat,
                land.lon,
                land.half_x,
                land.half_y,
                nx,
                ny,
            ]
            unpack = zlib.decompressobj()
            body = unpack.decompress(file.with_suffix(".bin").read_bytes(), size + 1)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            zlib.error,
        ):
            raise NoGround(TREES) from None
        if not is_same:
            raise NoGround(OTHER_LAND)
        if len(body) != size or not isinstance(year, str) or not year:
            raise NoGround(TREES)
        cover = {"cell": land.tree_cell, "nx": nx, "ny": ny, "photo_year": year}
        said = f"with trees, {not_told} is dark and not told, so without trees"
        return cover, body, source, said


def level_water(rows: Sequence[Sequence[float]], cell: float) -> list[bytearray]:
    """1 for each height that is part of a level area as large as a lake. It is the ground that
    tells it, not the color: a lake can be dark, green or white with ice."""
    ny, nx = len(rows), len(rows[0])
    water = [bytearray(nx) for _ in range(ny)]
    # A height counts with the 8 around it. So a line of equal heights along a slope is no lake.
    level = set()
    for j, i in ((j, i) for j in range(1, ny - 1) for i in range(1, nx - 1)):
        nine = [z for row in rows[j - 1 : j + 2] for z in row[i - 1 : i + 2]]
        if max(nine) - min(nine) <= FLAT_M:
            level.add((j, i))
    while level:
        grow = [level.pop()]
        for j, i in grow:  # it gets longer while it runs
            beside = {(j - 1, i), (j + 1, i), (j, i - 1), (j, i + 1)} & level
            level -= beside
            grow.extend(beside)
        area = {(j + b, i + a) for j, i in grow for b in (-1, 0, 1) for a in (-1, 0, 1)}
        if len(area) * cell**2 >= LEAST_WATER_M2:
            for j, i in area:
                water[j][i] = 1
    return water


def without_water(cover: bytes, nx: int, ny: int, water: list[bytearray]) -> bytes:
    """The same trees, and none where one of the heights beside the cell is level water. There are two
    cells of trees for each height. So a tree on the bank can go too: a tree less is no harm."""
    trees, rows, columns = bytearray(cover), len(water), len(water[0])
    for j in range(ny):
        low, high = (water[min(k, rows - 1)] for k in (j // 2, (j + 1) // 2))
        if not (any(low) or any(high)):
            continue
        for i in range(nx):
            a, b = min(i // 2, columns - 1), min((i + 1) // 2, columns - 1)
            if low[a] or low[b] or high[a] or high[b]:
                k = j * nx + i
                trees[k >> 2] &= ~(3 << (k & 3) * 2) & 255
    return bytes(trees)


def _rows(land: Land, ground) -> Iterator[list[float]]:
    """The height between the middles of the four cells around each point."""
    to_grid, cells = utm.to_grid(ground.utm_zone), ground.heights
    nx, ny = land.size(land.cell)
    for j in range(ny):
        row = []
        for i in range(nx):
            lon, lat = land.degrees(-land.half_x + i * land.cell, -land.half_y + j * land.cell)
            east, north = to_grid(lon, lat)
            across = (east - ground.west_m) / ground.cell_m - 0.5
            down = (ground.north_m - north) / ground.cell_m - 0.5
            c, r = math.floor(across), math.floor(down)
            if not (0 <= r < len(cells) - 1 and 0 <= c < len(cells[0]) - 1):
                raise NoGround(HOLE)
            four = (cells[r][c], cells[r][c + 1], cells[r + 1][c], cells[r + 1][c + 1])
            if any(x is None or not math.isfinite(x) for x in four):
                raise NoGround(HOLE)
            s, t = across - c, down - r
            row.append(
                (four[0] * (1 - s) + four[1] * s) * (1 - t) + (four[2] * (1 - s) + four[3] * s) * t
            )
        yield row


def _flat(land: Land, line: Sequence[tuple[float, float]]) -> list[int]:
    return [round(v) for p in line for v in land.plane(*p)]


def _write(path: Path, body: bytes) -> None:
    """All of the file or nothing, for a page that reads the folder at the same time."""
    new = path.with_name(f".{path.name}.new")
    try:
        new.write_bytes(body)
        os.replace(new, path)
    except OSError:
        with contextlib.suppress(OSError):
            new.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--places", type=Path, required=True, help="the list of places")
    parser.add_argument("--elevation", type=Path, required=True, help="the list of elevation files")
    parser.add_argument("--sources", type=Path, required=True, help="the sources of these files")
    parser.add_argument("--trees", type=Path, help="a folder from tools/tree_cover.py")
    parser.add_argument("--out", type=Path, required=True, help="the folder that the page reads")
    parser.add_argument("ids", nargs="+", metavar="ID")
    args = parser.parse_args(argv)
    try:
        maker = Maker(args.places, args.elevation, args.sources, args.out, args.trees)
    except InputError as fault:
        print(f"nothing is made and nothing changed: {fault}", file=sys.stderr)
        return 2
    is_good = True
    for place_id in args.ids:
        start = time.perf_counter()
        try:
            made = maker.make(place_id)
        except NoGround as fault:
            is_good = False
            print(f"{place_id}: no view, {fault}", file=sys.stderr)
            continue
        size = made["heights"]
        print(
            f"{place_id}: {made['bytes'] / 1e6:.2f} MB, {size['nx']} x {size['ny']} cells of "
            f"{size['cell']} m, read from cells of {made['read_m']:g} m, "
            f"{len(made['routes'])} lines, {made['trees_said']}, "
            f"{time.perf_counter() - start:.1f} s"
        )
    return 0 if is_good else 1


if __name__ == "__main__":
    sys.exit(main())
