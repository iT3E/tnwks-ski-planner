"""The zones and bands that a place touches, from the areas of all its routes.

It is off: nothing calls it but place_zones.py, and nothing calls that one. It sends no request
and opens no file. docs/zone-join.md has the rules and what is open.

It starts from the list of places and never from the file of the areas, so that a route
with no area is seen. A place is known only when each of its routes is. If not, it has no
zone and no band at all, and each route has its reason.

A place that is not known can be incomplete (section 4.1.3): all that is wrong is that an area is
not drawn in full. Only such a place does not stop the call for the others."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field

from ski_planner import elevation_file, zone_join
from ski_planner.area_file import BROKEN, MISSING, Areas, Drawn, NotCovered, fingerprint
from ski_planner.elevation_file import Loaded
from ski_planner.places import AVALANCHE_CENTERS, BANDS, NONE, Place, PlaceError, Route
from ski_planner.zone_join import Ground, Near, Zone, ZoneMap

# The version of the rule: of this module, zone_join.py, zone_outlines.py, area_file.py,
# elevation_file.py, elevation_list.py, utm.py, units.py, and BANDS of places.py. It goes up when
# one of them can give an other answer for the same input. A test has the hash of each, and fails
# until somebody has decided that.
RULE = 3

# The faults of a route, beside those of zone_join and of the readers.
ROUTE_TWICE = "route_twice_in_the_list"
OTHER_PLACE = "area_of_an_other_place"  # the file has the area under an other place
CHANGED = "area_not_for_this_form_of_the_route"  # or the area does not say for which one
WAY_MISSING = "way_of_the_route_missing"  # the area says so, or does not say that it is whole
NO_NUMBER = "sources_not_read_not_known"  # how many sources of the route nobody read
NO_SOURCE = "no_source_of_the_route_read"  # so nothing that we read can cover the way
# Section 4.1.3: these say that the area is not drawn in full, and nothing else.
INCOMPLETE = frozenset({MISSING, BROKEN, CHANGED, WAY_MISSING, NO_NUMBER, NO_SOURCE})
# The faults of a place.
PLACE_TWICE = "place_twice_in_the_list"
NO_ROUTE = "place_without_a_route"
NOT_LISTED = "area_not_in_the_list"
OF_NOBODY = "area_of_nobody"  # the list does not have its place
NO_OUTLINE = "center_with_no_outline"
OTHER_CENTER = "center_of_the_list_not_touched"
LIST_SAYS_NONE = "center_touched_and_the_list_says_none"
LIST_SAYS_NOT_KNOWN = "center_touched_and_the_list_says_not_known"
TWO_UTM_ZONES = "two_utm_zones"
TWO_ELEVATIONS = "two_elevation_versions"
VERSION_MISSING = "version_missing"
LIMITS_VERSION = "limits_version_does_not_fit"

# A SHA-256. A name like "latest" stays the same when the input changes.
_VERSION = re.compile(r"[0-9a-f]{64}")
# The version of the heights of the bands when no zone has any.
NO_LIMITS = "no_limits"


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
    areas: Areas = field(repr=False)
    outlines: ZoneMap = field(repr=False)
    outlines_version: str
    limits_version: str  # of the heights of the bands, or NO_LIMITS
    elevation: Mapping[str, Elevation] = field(repr=False)  # by the ID of the route
    # The places that get an answer, or None for all. The others still count as neighbours.
    only: Collection[str] | None = None


@dataclass(frozen=True)
class Versions:
    """What the answer of one place rests on. An answer with other versions than those of now is
    old, and nobody may use it. The form of the place in the list is beside it (place_zones.py)."""

    areas: str  # of this place, and if the file has an area of nobody (areas_version)
    outlines: str
    limits: str
    centers: tuple[str, ...]  # that must have an outline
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
    """The fault of one route, or None. The texts say what its area does not cover, and None is
    "the file does not say it". Only their marks count here."""

    route_id: str = field(repr=False)
    fault: str | None
    not_covered: tuple[NotCovered, ...] | None = field(default=None, repr=False)
    text_was_cut: bool | None = None  # only to read, as in Drawn


@dataclass(frozen=True)
class PlaceJoined:
    """All that the place touches, or nothing and why."""

    place_id: str = field(repr=False)
    touches: tuple[Touch, ...]
    faults: tuple[str, ...]  # of the place as a whole
    routes: tuple[RouteJoined, ...]
    versions: Versions
    # The listed sources of the place that nobody read in full, each one time. None: not known.
    sources_not_read: int | None = None
    # Not known, and only because an area is not drawn in full.
    is_incomplete: bool = False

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
    # With no place for it in the list, it can be the lost route of each place.
    has_strays = areas_of_nobody(place_ids, inputs.areas) > 0
    zones = _zones(inputs.outlines)
    # All that we know, and no choice of the caller. Where the zones of two centers lie over each
    # other, nothing else shows that one of them is missing.
    centers = tuple(sorted(AVALANCHE_CENTERS))
    has_all_centers = set(centers) <= {z.center for z in zones}
    has_limits = any(z.limits is not None for z in zones)

    def route(place: Place, listed: Route) -> tuple[str | None, tuple[zone_join.Touched, ...]]:
        way = listed.id
        if route_ids[way] > 1:
            return ROUTE_TWICE, ()
        if file_fault or way not in drawn:
            return file_fault or MISSING, ()
        if drawn[way].place_id != place.id:
            return OTHER_PLACE, ()
        if drawn[way].fault:
            return drawn[way].fault, ()  # no area, so there is nothing to join
        gap = _gap(place, listed, drawn[way])
        height = _elevation(inputs, way)
        if height is None or height.loaded.fault:
            return height.loaded.fault if height else zone_join.ELEVATION_MISSING, ()
        found = zone_join.join(drawn[way].area, inputs.outlines, height.loaded.ground)
        # A gap is the milder fault: it stops no other place. So it must not hide the other one.
        return found.fault or gap, found.touched

    def one(place: Place) -> PlaceJoined:
        heights = [h for r in place.routes if (h := _elevation(inputs, r.id))]
        versions = Versions(
            areas_version(
                inputs.areas, place.id, [r.id for r in place.routes], route_ids, has_strays
            ),
            inputs.outlines_version,
            inputs.limits_version,
            centers,
            tuple(sorted({h.version for h in heights if _is_version(h.version)})),
            zone_join.NEAR,
            elevation_file.LIMIT_M,
            elevation_file.SHIFT_CELLS,
            elevation_file.LEAST_POINTS,
            RULE,
        )
        stated = [versions.outlines]
        if versions.limits != NO_LIMITS:
            stated.append(versions.limits)
        faults = {
            PLACE_TWICE: place_ids[place.id] > 1,
            NO_ROUTE: not place.routes,
            NOT_LISTED: place.id in stray_places,
            OF_NOBODY: has_strays,
            NO_OUTLINE: not has_all_centers,
            TWO_UTM_ZONES: _differ([g.utm_zone for h in heights if (g := _ground(h))]),
            TWO_ELEVATIONS: len(versions.elevation) > 1,
            VERSION_MISSING: not all(map(_is_version, (*stated, *(h.version for h in heights)))),
            LIMITS_VERSION: has_limits == (versions.limits == NO_LIMITS),
        }
        found = [(r.id, *route(place, r)) for r in place.routes]
        is_good = not any(faults.values()) and not any(fault for _, fault, _ in found)
        if is_good and (wrong := _wrong_center(place, [t for *_, ts in found for t in ts])):
            # Before all routes are known nobody can say it.
            is_good, faults[wrong] = False, True
        # With a fault of the file nobody knows which areas it has. With no center in the list,
        # a drawn area alone would not make the place known.
        is_incomplete = (
            not (is_good or file_fault or any(faults.values()))
            and place.center is not None
            and all(fault is None or fault in INCOMPLETE for _, fault, _ in found)
        )
        return PlaceJoined(
            place.id,
            _together([t for *_, touched in found for t in touched]) if is_good else (),
            tuple(name for name, is_there in faults.items() if is_there),
            tuple(
                RouteJoined(way, fault, of_way.not_covered, of_way.text_was_cut)
                for way, fault, _ in found
                for of_way in [own.get((place.id, way), Drawn(place.id))]
            ),
            versions,
            _not_read(place, {} if file_fault else drawn),
            is_incomplete,
        )

    own = {(d.place_id, way): d for way, d in drawn.items()}
    return tuple(one(p) for p in places if inputs.only is None or p.id in inputs.only)


def areas_of_nobody(place_ids: Collection[str], areas: Areas) -> int:
    """How many areas name a place that the list does not have. The place has left the list, or an
    ID is wrong. Nobody can say which, and a route can be lost in the list too. So one of them makes
    each place "not known"."""
    drawn, _ = _drawn(areas)
    return sum(d.place_id not in place_ids for d in drawn.values())


def areas_version(
    areas: Areas, place: str, ways: Sequence[str], counts: Mapping[str, int], has_strays: bool
) -> str:
    """A SHA-256 of all that the file says about this place and its routes, and of nothing about
    the others. counts says how many places have each route: an ID that is there two times is a
    fault of both. has_strays says if the file has an area of nobody, which is a fault of all."""
    drawn, fault = _drawn(areas)
    own = {
        "fault": fault,
        "areas": {way: asdict(x) for way, x in drawn.items() if x.place_id == place or way in ways},
        "twice": sorted(way for way in ways if counts[way] > 1),
        "has_strays": has_strays,
    }
    return hashlib.sha256(json.dumps(own, sort_keys=True).encode()).hexdigest()


def _gap(place: Place, listed: Route, drawn: Drawn) -> str | None:
    """Why an area that is there is not drawn in full, or None."""
    if drawn.drawn_for != fingerprint(place, listed):
        return CHANGED
    return _fault_of_sources(drawn, listed) if drawn.has_all_ways else WAY_MISSING


def _has_each_source(drawn: Drawn, listed: Route) -> bool:
    """The file speaks of the sources that the list has now, and of no other."""
    return drawn.sources_read is not None and set(drawn.sources_read) == {
        s.url for s in listed.sources
    }


def _fault_of_sources(drawn: Drawn, listed: Route) -> str | None:
    if not _has_each_source(drawn, listed):
        return NO_NUMBER
    return None if any(drawn.sources_read.values()) else NO_SOURCE


def _not_read(place: Place, drawn: Mapping[str, Drawn]) -> int | None:
    """Two routes can list the same source. It counts one time, and one "not read" is enough."""
    found = set()
    for r in place.routes:
        own = drawn.get(r.id)
        if own is None or own.place_id != place.id or not _has_each_source(own, r):
            return None
        found |= {url for url, is_read in own.sources_read.items() if not is_read}
    return len(found)


def _wrong_center(place: Place, touched: Sequence[zone_join.Touched]) -> str | None:
    """The page links to the center of the list, so it must be one that the place touches. With
    no center there, the list is wrong: a person must put it in."""
    if place.center:
        return None if place.center.id in {t.center for t in touched} else OTHER_CENTER
    return LIST_SAYS_NONE if place.forecast == NONE else LIST_SAYS_NOT_KNOWN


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


def _zones(outlines: object) -> list[Zone]:
    zones = outlines.zones if isinstance(outlines, ZoneMap) else ()
    return [z for z in zones if isinstance(z, Zone) and isinstance(z.center, str)]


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
