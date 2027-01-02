"""What the stored answer of each place must rest on: its own areas and its own elevation file
(docs/zone-join.md). The collector and the page ask the same code.

A new place, or a new route of one place, changes nothing at the others. So each place has its own
hash, and there is none for a whole file. Only an area of a place that the list does not have
changes the hash of each place, because then no place is known.
"""

import hashlib
import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ski_planner import area_file, elevation_list, place_join

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Files:
    areas: area_file.Areas = field(repr=False)
    tiles: tuple[elevation_list.Tile, ...] = field(repr=False)


def load(areas: Path | None, tiles: Path | None) -> Files:
    """A file that nobody can read has no area or no tile. Then no stored answer fits."""
    found: tuple[elevation_list.Tile, ...] = ()
    try:
        found = elevation_list.load(tiles) if tiles else ()
    except (OSError, elevation_list.ListError) as e:
        log.warning("zone join: the list of the elevation could not be read: %s", type(e).__name__)
    fault = area_file.Areas(fault=area_file.BROKEN)
    return Files(area_file.load(areas) if areas else fault, found)


def of_places(files: Files, listed: Sequence[tuple[str, Sequence[str]]]) -> dict[str, dict]:
    """listed has the ID of each place and the IDs of its routes."""
    counts = Counter(way for _, ways in listed for way in ways)
    has_strays = place_join.areas_of_nobody({place for place, _ in listed}, files.areas) > 0

    def one(place: str, ways: Sequence[str]) -> dict:
        tile = elevation_list.tile_of(files.areas, place, ways, files.tiles)
        return {
            "areas": place_join.areas_version(files.areas, place, ways, counts, has_strays),
            "elevation": [tile.version] if tile else [],
        }

    return {place: one(place, ways) for place, ways in listed}


class Reader:
    """For the page. It reads both files again for each answer, so that it sees new ground at
    once and by itself, also when no collector runs. The work on them is done one time for each
    form of the files and of the list."""

    def __init__(self, areas: Path | None, tiles: Path | None):
        self._paths = areas, tiles
        self._last: tuple[str, dict[str, dict]] | None = None

    def __call__(self, places: Sequence[Mapping]) -> dict[str, dict]:
        """places is the list of the collector (place_weather.as_listed)."""
        areas, tiles = self._paths
        if not (areas and tiles):
            return {}
        listed = [(p["id"], [r["id"] for r in p["routes"]]) for p in places]
        try:
            form = hashlib.sha256(json.dumps(listed).encode())
            for path in (areas, tiles):
                form.update(hashlib.sha256(path.read_bytes()).digest())
        except OSError as e:
            log.warning("zone join: a file could not be read: %s", type(e).__name__)
            return {}
        if self._last is None or self._last[0] != form.hexdigest():
            self._last = form.hexdigest(), of_places(load(areas, tiles), listed)
        return self._last[1]
