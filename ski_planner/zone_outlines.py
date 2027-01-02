"""The outlines of the forecast zones, from the maps of the centers (docs/zone-join.md).

They come with the answer that the forecast loop has just read. This module sends no request and
writes nothing: the outlines stay in the memory of the collector, and only their hash is stored.

It looks at the form of a map and at the names of its zones. zone_join.ZoneMap checks the lines.
"""

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from ski_planner import zone_join
from ski_planner.backcountry.feed import MAPS

MAP_MISSING = "map_of_a_center_missing"
OTHER_SHAPE = "map_with_an_other_shape"
ZONE_TWICE = "zone_twice_in_a_map"
OTHER_ZONES = "zones_are_not_those_of_the_setting"


class OutlinesError(Exception):
    """A code of ours, and no text of a center."""


@dataclass(frozen=True)
class Outlines:
    """Center, zone and parts of each zone, in the order of the names."""

    zones: tuple[tuple[str, str, list], ...] = field(repr=False)
    version: str


def read(maps: Mapping[str, object], expected: Collection[tuple[str, str]]) -> Outlines:
    """maps has the answer for each center, by our ID of it. expected has the center and the name
    of each zone that a person has seen. With one zone missing, or with a new one, nobody knows
    what the ground there belongs to, so there is no outline at all until a person looks."""
    found: dict[tuple[str, str], list] = {}
    for center in MAPS:
        if center.id not in maps:
            raise OutlinesError(MAP_MISSING)
        layer = maps[center.id]
        items = layer.get("features") if isinstance(layer, Mapping) else None
        if not isinstance(items, list):
            raise OutlinesError(OTHER_SHAPE)
        for item in items:
            about = item.get("properties") if isinstance(item, Mapping) else None
            if not isinstance(about, Mapping):
                raise OutlinesError(OTHER_SHAPE)
            if about.get("center_id") != center.feed_id:
                continue
            name = about.get("name")
            if not isinstance(name, str):
                raise OutlinesError(OTHER_SHAPE)
            if (center.id, name) in found:
                raise OutlinesError(ZONE_TWICE)
            found[center.id, name] = _parts(item.get("geometry"))
    if not found or set(found) != set(expected):
        raise OutlinesError(OTHER_ZONES)
    zones = tuple((*key, found[key]) for key in sorted(found))
    return Outlines(zones, hashlib.sha256(json.dumps(zones).encode()).hexdigest())


def _parts(geometry: object) -> list:
    """The form of a MultiPolygon. One polygon is one part."""
    kind, lines = (
        (geometry.get("type"), geometry.get("coordinates"))
        if isinstance(geometry, Mapping)
        else (None, None)
    )
    if kind not in ("Polygon", "MultiPolygon") or not isinstance(lines, list) or not lines:
        raise OutlinesError(OTHER_SHAPE)
    return [lines] if kind == "Polygon" else lines


def zone_map(zones: Collection[tuple[str, str, list]]) -> zone_join.ZoneMap:
    """No zone has heights of the bands, so all bands count."""
    return zone_join.ZoneMap([zone_join.Zone(*zone) for zone in zones])
