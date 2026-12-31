"""The list of backcountry places, from a file (Design Doc, sections 4.1.3 and 7).

The real list is private to the group: it comes from the file that PLACES_FILE
names, and never from this repository. places.example.toml holds well-known
public places. No error of this module repeats a value of the file, because an
error goes to the log.
"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .register import FT, Station

MAX_BYTES = 100_000
# Seven models for 20 places, eight times a day, are about 1,200 of the 10,000
# calls a day that Open-Meteo permits. docs/places.md has the sum.
MAX_PLACES = 20
MAX_NAME = 60
LAT, LON = (41.5, 49.5), (-125.0, -116.0)  # Washington and Oregon, as in the page
HEIGHT_FT = (0, 14_500)
ASPECTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")

# Section 4.2: a request for the weather carries a point rounded to about 1 km.
POINT_DECIMALS = 2
# An exact height would name the summit inside that square.
HEIGHT_STEP_M = 50

_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_STATION = re.compile(r"\d{3,4}:(WA|OR):SNTL")


class PlaceError(Exception):
    """The list is not usable. The text is the number of the place and a code."""


@dataclass(frozen=True)
class Center:
    """An avalanche center. The app links to its public page and reads nothing."""

    id: str
    name: str
    url: str


AVALANCHE_CENTERS = {
    c.id: c
    for c in (
        Center("nwac", "Northwest Avalanche Center", "https://nwac.us/avalanche-forecast/"),
        Center("coaa", "Central Oregon Avalanche Center", "https://coavalanche.org/"),
        Center("wac", "Wallowa Avalanche Center", "https://wallowaavalanchecenter.org/"),
    )
}


@dataclass(frozen=True)
class Trailhead:
    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Point:
    """What an outside source may see of a place."""

    lat: float
    lon: float
    middle_m: int  # the name that open_meteo.link wants


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    lat: float
    lon: float
    height_ft: int
    center: Center
    trailhead: Trailhead
    aspect: str | None = None
    station: Station | None = None

    @property
    def height_m(self) -> float:
        return self.height_ft * FT

    @property
    def asked(self) -> Point:
        height = round(self.height_m / HEIGHT_STEP_M) * HEIGHT_STEP_M
        return Point(round(self.lat, POINT_DECIMALS), round(self.lon, POINT_DECIMALS), height)


def _keys(data, needed: set[str], optional: set[str], code: str) -> None:
    if not isinstance(data, Mapping) or not needed <= set(data) <= needed | optional:
        raise PlaceError(code)


def _name(value, code: str) -> str:
    if not isinstance(value, str) or value != value.strip() or not value.isprintable():
        raise PlaceError(code)
    if not 1 <= len(value) <= MAX_NAME:
        raise PlaceError(code)
    return value


def _number(value, limits: tuple[float, float], code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PlaceError(code)
    if not limits[0] <= value <= limits[1]:  # also refuses nan
        raise PlaceError(code)
    return value


def _place(data) -> Place:
    needed = {"id", "name", "lat", "lon", "height_ft", "center", "trailhead"}
    _keys(data, needed, {"aspect", "station"}, "wrong_fields")
    head = data["trailhead"]
    _keys(head, {"name", "lat", "lon"}, set(), "wrong_trailhead_fields")
    if not isinstance(data["id"], str) or not _ID.fullmatch(data["id"]):
        raise PlaceError("wrong_id")
    if len(data["id"]) > MAX_NAME:
        raise PlaceError("wrong_id")
    height = _number(data["height_ft"], HEIGHT_FT, "wrong_height")
    if height != int(height):
        raise PlaceError("wrong_height")
    aspect, station, center = data.get("aspect"), data.get("station"), data["center"]
    if aspect is not None and aspect not in ASPECTS:
        raise PlaceError("wrong_aspect")
    if station is not None and not (isinstance(station, str) and _STATION.fullmatch(station)):
        raise PlaceError("wrong_station")
    if not isinstance(center, str) or center not in AVALANCHE_CENTERS:
        raise PlaceError("unknown_center")
    return Place(
        id=data["id"],
        name=_name(data["name"], "wrong_name"),
        lat=float(_number(data["lat"], LAT, "wrong_point")),
        lon=float(_number(data["lon"], LON, "wrong_point")),
        height_ft=int(height),
        center=AVALANCHE_CENTERS[center],
        trailhead=Trailhead(
            _name(head["name"], "wrong_trailhead_name"),
            float(_number(head["lat"], LAT, "wrong_trailhead_point")),
            float(_number(head["lon"], LON, "wrong_trailhead_point")),
        ),
        aspect=aspect,
        station=None if station is None else Station(station, "SNOTEL " + station.split(":")[0]),
    )


def parse(text: str) -> tuple[Place, ...]:
    """The places in the order of their names. The order says nothing else."""
    try:
        data = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError):
        # The text of the error can hold a part of the file.
        raise PlaceError("not_toml") from None
    _keys(data, {"place"}, set(), "wrong_top_level")
    rows = data["place"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_PLACES:
        raise PlaceError("wrong_number_of_places")
    found = []
    for number, row in enumerate(rows, 1):
        try:
            found.append(_place(row))
        except PlaceError as e:
            raise PlaceError(f"place {number}: {e}") from None
    if len({p.id for p in found}) != len(found):
        raise PlaceError("two_places_have_the_same_id")
    return tuple(sorted(found, key=lambda p: (p.name.casefold(), p.id)))


def load(path: Path) -> tuple[Place, ...]:
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
        text = raw.decode("utf-8")
    except OSError:
        raise PlaceError("file_not_readable") from None
    except UnicodeDecodeError:
        raise PlaceError("not_utf_8") from None
    if len(raw) > MAX_BYTES:
        raise PlaceError("file_too_large")
    return parse(text)
