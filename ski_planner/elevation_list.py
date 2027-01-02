"""The list of the elevation files, and the heights for each route (docs/zone-join.md).

Each file covers one tile. The list has its hash, its known points, and what the metadata of its
source says. elevation_file.py reads and checks the file.
"""

import hashlib
import json
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path

from ski_planner import elevation_file, zone_join
from ski_planner.area_file import Areas
from ski_planner.elevation_file import KnownPoint, Loaded, Stated
from ski_planner.place_join import Elevation
from ski_planner.places import Place

_TILE = {"file", "sha256", "box", "known", "stated"}
_M_PER_DEGREE = 111_000.0
_MORE_M = 200.0  # past the distance of NEAR, for the cells at the edge


class ListError(Exception):
    pass


@dataclass(frozen=True)
class Tile:
    path: Path = field(repr=False)
    sha256: str
    box: tuple[float, float, float, float]  # west, south, east and north of its good cells
    known: tuple[KnownPoint, ...] = field(repr=False)
    stated: Stated
    version: str  # of all that the list says about it


def load(path: Path) -> tuple[Tile, ...]:
    """All tiles or a fault: with one left out, a place would only look "not known"."""
    try:
        file = json.loads(path.read_bytes())
        if set(file) != {"schema", "files"} or file["schema"] != 1 or not file["files"]:
            raise ListError
        tiles = tuple(_tile(path.parent, entry) for entry in file["files"])
    except (ListError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
        raise ListError("elevation_list_broken") from None
    if len({tile.path for tile in tiles}) != len(tiles):
        raise ListError("elevation_list_broken")
    return tiles


def _tile(folder: Path, entry: Mapping) -> Tile:
    name, box = entry["file"], tuple(entry["box"])
    if (
        set(entry) != _TILE
        or not name
        or Path(name).name != name  # a file beside the list, and no way out of its folder
        or len(box) != 4
        or not all(type(x) in (int, float) and math.isfinite(x) for x in box)
        or not (box[0] < box[2] and box[1] < box[3])
        or not set(entry["stated"]) <= {f.name for f in fields(Stated)}
    ):
        raise ListError
    text = json.dumps(entry, sort_keys=True).encode()
    return Tile(
        folder / name,
        entry["sha256"],
        box,
        tuple(KnownPoint(**point) for point in entry["known"]),
        Stated(**entry["stated"]),
        hashlib.sha256(text).hexdigest(),
    )


def tile_of(areas: Areas, place: str, ways: Sequence[str], tiles: Sequence[Tile]) -> Tile | None:
    """The first tile of the list that has all the ground of the place. So a new tile goes to the
    end of the list: in front it could be the one of an old place, which then needs a new answer."""
    boxes = _boxes(areas, place, ways).values()
    return next((t for t in tiles if boxes and all(_is_in(b, t.box) for b in boxes)), None)


def _boxes(areas: Areas, place: str, ways: Sequence[str]) -> dict[str, tuple[float, ...]]:
    drawn = {way: areas.drawn[way] for way in ways if way in areas.drawn}
    return {way: _box(x.area) for way, x in drawn.items() if x.place_id == place and x.area}


class Heights(Mapping):
    """The elevation by the ID of the route, read when the join asks for it. Only the grids of one
    place are in the memory, because all of them together would not fit.

    All routes of a place get the same tile. With none that covers them all, there is no
    elevation, and the place is "not known"."""

    def __init__(self, places: Sequence[Place], areas: Areas, tiles: Sequence[Tile]):
        self._tile_of: dict[str, tuple[str, Tile, tuple[float, ...]]] = {}
        self._place: str | None = None
        self._read: dict[str, Elevation] = {}
        self._is_right: dict[Path, bool] = {}
        for place in places:
            ways = [r.id for r in place.routes]
            if tile := tile_of(areas, place.id, ways, tiles):
                boxes = _boxes(areas, place.id, ways)
                self._tile_of |= {way: (place.id, tile, box) for way, box in boxes.items()}

    def __getitem__(self, way: str) -> Elevation:
        place, tile, box = self._tile_of[way]
        if place != self._place:
            self._place, self._read = place, {}
        if way not in self._read:
            loaded = (
                elevation_file.load(tile.path, tile.known, tile.stated, box)
                if self._is_the_file(tile)
                else Loaded(fault=elevation_file.FILE_BROKEN)
            )
            self._read[way] = Elevation(loaded, tile.version)
        return self._read[way]

    def __iter__(self) -> Iterator[str]:
        return iter(self._tile_of)

    def __len__(self) -> int:
        return len(self._tile_of)

    def _is_the_file(self, tile: Tile) -> bool:
        if tile.path not in self._is_right:
            try:
                with tile.path.open("rb") as file:
                    found = hashlib.file_digest(file, "sha256").hexdigest()
            except OSError:
                found = None
            self._is_right[tile.path] = found == tile.sha256
        return self._is_right[tile.path]


def _box(area: zone_join.Area) -> tuple[float, float, float, float]:
    """West, south, east and north of the area, with the ground that is near it."""
    points = [p for leg in area.legs for p in leg.line] + [p for s in area.slopes for p in s]
    near = zone_join.NEAR.distance_m if zone_join.NEAR else 0.0
    wide = max(leg.each_side_m for leg in area.legs) + near + _MORE_M
    (west, east), (south, north) = ((min(x), max(x)) for x in zip(*points, strict=True))
    up = wide / _M_PER_DEGREE
    side = up / math.cos(math.radians(min(max(abs(south), abs(north)) + up, 89.0)))
    return west - side, south - up, east + side, north + up


def _is_in(box: Sequence[float], tile: Sequence[float]) -> bool:
    return tile[0] <= box[0] and tile[1] <= box[1] and box[2] <= tile[2] and box[3] <= tile[3]
