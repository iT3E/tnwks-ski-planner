"""The drawn areas (a JSON file) as the Area of zone_join, or "area_broken".

It is off: no code calls it. It opens one file and sends no request. docs/zone-join.md has
the form. The file has the widths in feet, and from here on they are metres. No value is
repaired: what is not right makes that area "not known", and only that one. A file that is
not right as a whole gives no area at all."""

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ski_planner import units, zone_join
from ski_planner.places import Place, Route

BROKEN = zone_join.AREA_BROKEN
MISSING = "area_missing"  # the file says that this way has no area

# The form of the file, and the version of the written method for it. They say what the width
# is: feet on EACH side of the line. An other version can mean an other thing.
SCHEMA = METHOD = 2
_WIDTH = "width_ft"  # the name is the unit
_MARK = "way_missing"  # of a text in not_covered


@dataclass(frozen=True)
class NotCovered:
    """A text on what the area does not cover, and its mark: is this a way of the route that is
    missing in the area? No code reads the text. With no mark the way is missing."""

    text: str = field(repr=False)
    is_way_missing: bool = True


@dataclass(frozen=True)
class Drawn:
    """One area or its fault. A place can have more than one, and then all of them count."""

    place_id: str = field(repr=False)
    area: zone_join.Area | None = None
    fault: str | None = None
    # None: the file does not say it in a form that is whole, so a way can be missing.
    not_covered: tuple[NotCovered, ...] | None = field(default=None, repr=False)
    # The fingerprint of the route that the area was drawn for, as the file states it.
    drawn_for: str | None = None
    # Each listed source of the route by its address: did somebody read all of it? None: the file
    # does not say it in a form that is whole. A source that was read in part is not read.
    sources_read: Mapping[str, bool] | None = field(default=None, repr=False)
    # The text that it was drawn from was cut. It changes no answer, and the person who sets the
    # marks should know it. None: the file does not say it.
    text_was_cut: bool | None = None

    @property
    def has_all_ways(self) -> bool:
        return self.not_covered is not None and not any(x.is_way_missing for x in self.not_covered)


@dataclass(frozen=True)
class Areas:
    """All areas by the ID of their way, those with a fault too. With a fault of the file
    there is none."""

    drawn: Mapping[str, Drawn] = field(default_factory=dict, repr=False)
    fault: str | None = None


class _Broken(Exception):
    pass


# The fields of the list that say where the way goes, or which ground is on it or beside it. A
# test asks for a decision on each new field of the list.
_OF_PLACE = ("name", "lat", "lon", "height_ft")  # the goal
_OF_ROUTE = ("id", "name", "trailhead", "distance", "gain", "high_point", "turn_around")
_OF_ROUTE += ("steepest", "aspects", "elevation_bands", "hazards", "sources_disagree")
_OF_WINTER = ("plowed", "text", "parking")  # where the way starts then


def fingerprint(place: Place, route: Route) -> str:
    """The way of a route as the list describes it, as one SHA-256. With a change of one of these
    fields somebody must look at the area again."""
    way = {
        "form": 1,  # an other choice of fields is an other form
        "place": {name: getattr(place, name) for name in _OF_PLACE},
        "route": {name: getattr(route, name) for name in _OF_ROUTE},
        "winter": {name: getattr(route.winter_access, name) for name in _OF_WINTER},
    }
    return hashlib.sha256(json.dumps(way, sort_keys=True, default=asdict).encode()).hexdigest()


def load(path: Path) -> Areas:
    try:
        file = json.loads(path.read_bytes(), object_pairs_hook=_record)
        return Areas(_drawn(file))
    except (OSError, ValueError, RecursionError, _Broken):  # ValueError: no JSON, or no text
        return Areas(fault=BROKEN)


def _record(pairs: list[tuple[str, object]]) -> dict | None:
    """None when a name is there two times: nobody knows which value is the right one."""
    found = dict(pairs)
    return found if len(found) == len(pairs) else None


def _drawn(file: object) -> dict[str, Drawn]:
    if not isinstance(file, dict) or not _is(file.get("schema"), SCHEMA):
        raise _Broken
    found: dict[str, Drawn] = {}
    for name in ("corridors", "no_corridor"):
        records = file.get(name)
        if not isinstance(records, list):
            raise _Broken
        for record in records:
            ids = (
                [record.get(k) for k in ("route_id", "place_id")]
                if isinstance(record, dict)
                else [None]
            )
            # With no ID nobody would miss the area.
            if not all(isinstance(x, str) and x.strip() for x in ids) or ids[0] in found:
                raise _Broken
            more = {
                "not_covered": _not_covered(record.get("not_covered")),
                "drawn_for": _only(str, record.get("drawn_for")),
                "sources_read": _sources_read(record.get("sources_read")),
                "text_was_cut": _only(bool, record.get("text_was_cut")),
            }
            try:
                area = _area(record) if name == "corridors" else None
                found[ids[0]] = Drawn(ids[1], area, None if area else MISSING, **more)
            except _Broken:
                found[ids[0]] = Drawn(ids[1], fault=BROKEN, **more)
    return found


def _not_covered(value: object) -> tuple[NotCovered, ...] | None:
    """All texts as they are, or None. With one left out, the others would look complete."""
    found = [_marked(x) for x in value] if isinstance(value, list) else [None]
    return None if None in found else tuple(found)


def _marked(value: object) -> NotCovered | None:
    """Only the exact form takes the mark. All else with a text is a text with no mark."""
    if isinstance(value, str):
        return NotCovered(value)
    text = value.get("text") if isinstance(value, dict) else None
    if not isinstance(text, str):
        return None
    is_good = set(value) == {"text", _MARK} and text.strip() and type(value[_MARK]) is bool
    return NotCovered(text, value[_MARK]) if is_good else NotCovered(text)


def _sources_read(value: object) -> dict[str, bool] | None:
    """All or nothing: with one left out, the number of the others would be too low."""
    is_good = isinstance(value, dict) and all(
        url.strip() and type(is_read) is bool for url, is_read in value.items()
    )
    return value if is_good else None


def _only[T](kind: type[T], value: object) -> T | None:
    return value if isinstance(value, kind) else None


def _is(value: object, number: int) -> bool:
    return type(value) is int and value == number


def _area(record: dict) -> zone_join.Area:
    legs, slopes = record.get("legs"), record.get("slopes")
    # A list that is not there is not an empty one: a part of the area can be lost.
    if not _is(record.get("method_version"), METHOD) or not all(
        isinstance(part, list) and all(isinstance(x, dict) for x in part) for part in (legs, slopes)
    ):
        raise _Broken
    area = zone_join.Area(
        tuple(zone_join.Leg(leg.get("line"), _width_m(leg)) for leg in legs),
        tuple(slope.get("polygon") for slope in slopes),
    )
    if zone_join.fault_of(area):
        raise _Broken
    return area


def _width_m(leg: dict) -> float:
    """A width with an other name has an other unit, or none."""
    width = leg.get(_WIDTH)
    if [k for k in leg if "width" in k.lower()] != [_WIDTH] or type(width) not in (int, float):
        raise _Broken
    if not 0 < width < math.inf or width > 1e300:
        raise _Broken
    return width / units.FEET_PER_METER
