"""The zones and bands that a place touches, from the areas of all its routes.

It is off: no code calls it, and while zone_join.NEAR is not decided no place is known. It
sends no request and opens no file. docs/zone-join.md has the rules and what is open.

It starts from the list of places and never from the file of the areas, so that a route
with no area is seen. A place is known only when each of its routes is. If not, it has no
zone and no band at all, and each route has its reason."""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ski_planner import elevation_file, zone_join
from ski_planner.area_file import BROKEN, MISSING, Areas, Drawn
from ski_planner.elevation_file import Loaded
from ski_planner.places import BANDS, Place, PlaceError, Route
from ski_planner.zone_join import Ground, Near, ZoneMap

# The version of the rule: of this module, of zone_join and of the two readers. It goes up
# when one of them can give an other answer for the same input.
RULE = 1

# The faults of a route, beside those of zone_join and of the readers.
ROUTE_TWICE = "route_twice_in_the_list"
OTHER_PLACE = "area_of_an_other_place"  # the file has the area under an other place
# The faults of a place.
PLACE_TWICE = "place_twice_in_the_list"
NO_ROUTE = "place_without_a_route"
NOT_LISTED = "area_not_in_the_list"
TWO_UTM_ZONES = "two_utm_zones"
TWO_ELEVATIONS = "two_elevation_versions"
VERSION_MISSING = "version_missing"

# A SHA-256. A name like "latest" stays the same when the input changes.
_VERSION = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Elevation:
    """The elevation for one route. The version is that of the file and of all that changes
    how it is read: the known points, and what the caller states about the file."""

    loaded: Loaded = field(repr=False)
    version: str


@dataclass(frozen=True)
class Inputs:
    """Each input with its version, the SHA-256 of what was read."""

    places: Sequence[Place] = field(repr=False)
    places_version: str
    areas: Areas = field(repr=False)
    areas_version: str
    outlines: ZoneMap = field(repr=False)
    outlines_version: str
    elevation: Mapping[str, Elevation] = field(repr=False)  # by the ID of the route


@dataclass(frozen=True)
class Versions:
    """What an answer rests on. An answer with other versions than those of now is old, and
    nobody may use it."""

    places: str
    areas: str
    outlines: str
    elevation: tuple[str, ...]  # of the routes of this place: one when the place is known
    near: Near | None
    # The check of an elevation file with known points. When it gets stricter, an answer from a
    # file that it would refuse now is old.
    limit_m: float | None
    shift_cells: int
    least_points: int
    rule: int


@dataclass(frozen=True)
class Touch:
    """A zone and band that the place touches, and each center that has a zone of this name
    there. The fields are those of the Touch of the rules."""

    zone: str
    band: str
    centers: tuple[str, ...]


@dataclass(frozen=True)
class RouteJoined:
    """The fault of one route, or None. The texts say what its area does not cover. Nobody
    here reads them, and None is "the file does not say it"."""

    route_id: str = field(repr=False)
    fault: str | None
    not_covered: tuple[str, ...] | None = field(default=None, repr=False)


@dataclass(frozen=True)
class PlaceJoined:
    """All that the place touches, or nothing and why."""

    place_id: str = field(repr=False)
    touches: tuple[Touch, ...]
    faults: tuple[str, ...]  # of the place as a whole
    routes: tuple[RouteJoined, ...]
    versions: Versions

    @property
    def is_known(self) -> bool:
        return bool(self.touches)


def join_places(inputs: Inputs) -> tuple[PlaceJoined, ...]:
    """One answer for each place of the list, in its order. A list that is none is an error,
    because there is no place to give a fault to."""
    places = _checked(inputs.places)
    drawn, file_fault = _drawn(inputs.areas)
    place_ids = Counter(p.id for p in places)
    route_ids = Counter(r.id for p in places for r in p.routes)
    listed = {(p.id, r.id) for p in places for r in p.routes}
    # An area that the list does not know: a route of this place can be lost in the list.
    strays = [(d.place_id, way) for way, d in drawn.items() if (d.place_id, way) not in listed]
    stray_places = {place_id for place_id, _ in strays}
    # If the list has neither the place nor the route, it can be of each place.
    is_of_any = any(p not in place_ids and way not in route_ids for p, way in strays)

    def route(place: Place, way: str) -> tuple[str | None, tuple[zone_join.Touched, ...]]:
        if route_ids[way] > 1:
            return ROUTE_TWICE, ()
        if file_fault or way not in drawn:
            return file_fault or MISSING, ()
        if drawn[way].place_id != place.id:
            return OTHER_PLACE, ()
        if drawn[way].fault:
            return drawn[way].fault, ()
        height = _elevation(inputs, way)
        if height is None or height.loaded.fault:
            return height.loaded.fault if height else zone_join.ELEVATION_MISSING, ()
        found = zone_join.join(drawn[way].area, inputs.outlines, height.loaded.ground)
        return found.fault, found.touched

    def one(place: Place) -> PlaceJoined:
        heights = [h for r in place.routes if (h := _elevation(inputs, r.id))]
        versions = Versions(
            inputs.places_version,
            inputs.areas_version,
            inputs.outlines_version,
            tuple(sorted({h.version for h in heights if _is_version(h.version)})),
            zone_join.NEAR,
            elevation_file.LIMIT_M,
            elevation_file.SHIFT_CELLS,
            elevation_file.LEAST_POINTS,
            RULE,
        )
        stated = (versions.places, versions.areas, versions.outlines)
        faults = {
            PLACE_TWICE: place_ids[place.id] > 1,
            NO_ROUTE: not place.routes,
            NOT_LISTED: is_of_any or place.id in stray_places,
            TWO_UTM_ZONES: _differ([g.utm_zone for h in heights if (g := _ground(h))]),
            TWO_ELEVATIONS: len(versions.elevation) > 1,
            VERSION_MISSING: not all(map(_is_version, (*stated, *(h.version for h in heights)))),
        }
        found = [(r.id, *route(place, r.id)) for r in place.routes]
        is_good = not any(faults.values()) and not any(fault for _, fault, _ in found)
        return PlaceJoined(
            place.id,
            _together([t for *_, touched in found for t in touched]) if is_good else (),
            tuple(name for name, is_there in faults.items() if is_there),
            tuple(
                RouteJoined(way, fault, drawn[way].not_covered if (place.id, way) in own else None)
                for way, fault, _ in found
            ),
            versions,
        )

    own = {(d.place_id, way) for way, d in drawn.items()}
    return tuple(one(place) for place in places)


def _together(touched: Sequence[zone_join.Touched]) -> tuple[Touch, ...]:
    """Two centers can have a zone with the same name. Then both must have a level."""
    centers: dict[tuple[str, str], set[str]] = {}
    for t in touched:
        centers.setdefault((t.zone, t.band), set()).add(t.center)
    order = sorted(centers, key=lambda key: (key[0], BANDS.index(key[1])))
    return tuple(Touch(zone, band, tuple(sorted(centers[zone, band]))) for zone, band in order)


def _checked(places: object) -> Sequence[Place]:
    if (
        not isinstance(places, list | tuple)
        or not places
        or not all(isinstance(p, Place) and isinstance(p.routes, list | tuple) for p in places)
        or not all(isinstance(r, Route) for p in places for r in p.routes)
    ):
        raise PlaceError("no_list_of_places")
    return places


def _drawn(areas: object) -> tuple[Mapping[str, Drawn], str | None]:
    """With a fault of the file no area is missing: nobody knows which ones it has."""
    if not isinstance(areas, Areas) or not isinstance(areas.drawn, Mapping):
        return {}, BROKEN
    if areas.fault or not all(isinstance(d, Drawn) for d in areas.drawn.values()):
        return {}, areas.fault or BROKEN
    return areas.drawn, None


def _elevation(inputs: Inputs, way: str) -> Elevation | None:
    found = inputs.elevation.get(way) if isinstance(inputs.elevation, Mapping) else None
    is_good = isinstance(found, Elevation) and isinstance(found.loaded, Loaded)
    return found if is_good else None


def _ground(height: Elevation) -> Ground | None:
    return height.loaded.ground if isinstance(height.loaded.ground, Ground) else None


def _differ(values: list) -> bool:
    return any(value != values[0] for value in values)


def _is_version(value: object) -> bool:
    return isinstance(value, str) and _VERSION.fullmatch(value) is not None
