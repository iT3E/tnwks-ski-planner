"""The drawn areas (a JSON file) as the Area of zone_join, or "area_broken".

It is off: no code calls it. It opens one file and sends no request. docs/zone-join.md has
the form. The file has the widths in feet, and from here on they are metres. No value is
repaired: what is not right makes that area "not known", and only that one. A file that is
not right as a whole gives no area at all."""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ski_planner import units, zone_join

BROKEN = zone_join.AREA_BROKEN
MISSING = "area_missing"  # the file says that this way has no area

# The form of the file, and the version of the written method for it. They say what the width
# is: feet on EACH side of the line. An other version can mean an other thing.
SCHEMA = METHOD = 2
_WIDTH = "width_ft"  # the name is the unit


@dataclass(frozen=True)
class Drawn:
    """One area or its fault. A place can have more than one, and then all of them count."""

    place_id: str = field(repr=False)
    area: zone_join.Area | None = None
    fault: str | None = None
    # What the area does not cover, in the words of the file. It is no part of a fault and no
    # rule reads it. None: the file does not say it in a form that is whole.
    not_covered: tuple[str, ...] | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Areas:
    """All areas by the ID of their way, those with a fault too. With a fault of the file
    there is none."""

    drawn: Mapping[str, Drawn] = field(default_factory=dict, repr=False)
    fault: str | None = None


class _Broken(Exception):
    pass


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
            texts = _texts(record.get("not_covered"))
            try:
                area = _area(record) if name == "corridors" else None
                found[ids[0]] = Drawn(ids[1], area, None if area else MISSING, texts)
            except _Broken:
                found[ids[0]] = Drawn(ids[1], fault=BROKEN, not_covered=texts)
    return found


def _texts(value: object) -> tuple[str, ...] | None:
    """All texts as they are, or None. With one left out, the others would look complete."""
    is_whole = isinstance(value, list) and all(isinstance(x, str) for x in value)
    return tuple(value) if is_whole else None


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
