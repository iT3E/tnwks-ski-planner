"""The list of backcountry places and their routes, from a file (Design Doc,
sections 4.1.3 and 7). docs/places.md has each field.

The real list is private to the group: it comes from the file that PLACES_FILE
names, and never from this repository. places.example.json holds well-known
public places. No error of this module repeats a value of the file, because an
error goes to the log.
"""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .register import FT, Closure, Station

LIST_SCHEMA = 1
MAX_BYTES = 500_000
# Seven models for 20 places, eight times a day, are about 1,300 of the 10,000
# calls a day that Open-Meteo permits. docs/places.md has the sum. A route adds
# no call, because the weather is for the place.
MAX_PLACES = 20
MAX_ROUTES = 8  # of one place
MAX_ITEMS = 12  # of one list in a route
MAX_NAME = 80
MAX_TEXT = 400
MAX_URL = 500
LAT, LON = (41.5, 49.5), (-125.0, -116.0)  # Washington and Oregon, as in the page
HEIGHT_FT = (0, 14_500)
ASPECTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
BANDS = ("below_treeline", "near_treeline", "above_treeline")
CONFIDENCE = ("low", "medium", "high")

# Section 4.2: a request for the weather carries a point rounded to about 1 km.
POINT_DECIMALS = 2
# An exact height would name the summit inside that square.
HEIGHT_STEP_M = 50

_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_STATION = re.compile(r"\d{3,4}:(WA|OR):SNTL")
_MONTH_DAY = re.compile(r"\d\d-\d\d")
# Section 4.1.3, rule 6: no text of ours calls a place safe, or sounds like it.
_SOUNDS_SAFE = re.compile(
    r"\bsafe(r|st|ly|ty)?\b|\bstable\b|\b(low|no) (risk|danger|hazards?)\b|\bgo ahead\b",
    re.IGNORECASE,
)


class PlaceError(Exception):
    """The list is not usable. The text is a position in the file and a code."""


@dataclass(frozen=True)
class Center:
    """An avalanche center. This module holds its public page and reads nothing."""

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
class Stop:
    """Where a car stops: a trailhead, or the parking in winter."""

    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class WinterAccess:
    plowed: bool | None = None  # None: nobody knows
    text: str | None = None
    # The road to the trailhead. A closed day sends the drive to the parking.
    closures: tuple[Closure, ...] = ()
    parking: Stop | None = None


@dataclass(frozen=True)
class Band:
    band: str
    low_ft: int
    high_ft: int


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    read_on: date


@dataclass(frozen=True)
class Route:
    id: str
    name: str
    trailhead: Stop
    source_confidence: str
    sources: tuple[Source, ...]
    winter_access: WinterAccess = WinterAccess()
    elevation_bands: tuple[Band, ...] = ()
    aspects: tuple[str, ...] = ()
    hazards: tuple[str, ...] = ()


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
    routes: tuple[Route, ...]
    station: Station | None = None

    @property
    def height_m(self) -> float:
        return self.height_ft * FT

    @property
    def asked(self) -> Point:
        height = round(self.height_m / HEIGHT_STEP_M) * HEIGHT_STEP_M
        return Point(round(self.lat, POINT_DECIMALS), round(self.lon, POINT_DECIMALS), height)


# --- one value ----------------------------------------------------------------


def _keys(data, needed: set[str], optional: set[str], code: str) -> None:
    if not isinstance(data, Mapping) or not needed <= set(data) <= needed | optional:
        raise PlaceError(code)


def _text(value, code: str, most: int = MAX_NAME) -> str:
    if not isinstance(value, str) or value != value.strip() or not value.isprintable():
        raise PlaceError(code)
    if not 1 <= len(value) <= most:
        raise PlaceError(code)
    return value


def _note(value, code: str) -> str:
    """A sentence for the page, so the word check of rule 6 reads it."""
    text = _text(value, code, MAX_TEXT)
    if _SOUNDS_SAFE.search(text):
        raise PlaceError("word_sounds_safe")
    return text


def _number(value, limits: tuple[float, float], code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PlaceError(code)
    if not limits[0] <= value <= limits[1]:  # also refuses nan
        raise PlaceError(code)
    return value


def _height(value, code: str) -> int:
    found = _number(value, HEIGHT_FT, code)
    if found != int(found):
        raise PlaceError(code)
    return int(found)


def _id(value) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value) or len(value) > MAX_NAME:
        raise PlaceError("wrong_id")
    return value


def _one_of(value, known, code: str) -> str:
    if not isinstance(value, str) or value not in known:
        raise PlaceError(code)
    return value


def _url(value, code: str) -> str:
    text = _text(value, code, MAX_URL)
    try:
        parts = urlsplit(text)
    except ValueError:
        raise PlaceError(code) from None
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc or " " in text:
        raise PlaceError(code)
    return text


def _list(value, code: str, least: int = 0) -> list:
    if not isinstance(value, list) or not least <= len(value) <= MAX_ITEMS:
        raise PlaceError(code)
    return value


def _month_day(value, code: str) -> str:
    if not isinstance(value, str) or not _MONTH_DAY.fullmatch(value):
        raise PlaceError(code)
    try:
        date.fromisoformat("2028-" + value)  # a year with 29 February
    except ValueError:
        raise PlaceError(code) from None
    return value


def _date(value, code: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise PlaceError(code)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise PlaceError(code) from None


# --- one part of the list -----------------------------------------------------


def _stop(data, code: str) -> Stop:
    _keys(data, {"name", "lat", "lon"}, set(), code)
    lat, lon = _number(data["lat"], LAT, code), _number(data["lon"], LON, code)
    return Stop(_text(data["name"], code), float(lat), float(lon))


def _closure(data, route_id: str, trailhead: Stop) -> Closure:
    code = "wrong_closure"
    _keys(data, {"name", "from", "until", "url"}, set(), code)
    return Closure(
        id=route_id,
        name=_text(data["name"], code),
        lat=trailhead.lat,
        lon=trailhead.lon,
        from_=_month_day(data["from"], code),
        until=_month_day(data["until"], code),
        source=_url(data["url"], code),
    )


def _winter_access(data, route_id: str, trailhead: Stop) -> WinterAccess:
    _keys(data, set(), {"plowed", "text", "closures", "parking"}, "wrong_winter_access_fields")
    plowed, text, parking = data.get("plowed"), data.get("text"), data.get("parking")
    if plowed is not None and not isinstance(plowed, bool):
        raise PlaceError("wrong_plowed")
    rows = _list(data.get("closures", []), "wrong_closure")
    return WinterAccess(
        plowed=plowed,
        text=None if text is None else _note(text, "wrong_winter_access_text"),
        closures=tuple(_closure(row, route_id, trailhead) for row in rows),
        parking=None if parking is None else _stop(parking, "wrong_parking"),
    )


def _band(data) -> Band:
    code = "wrong_elevation_band"
    _keys(data, {"band", "low_ft", "high_ft"}, set(), code)
    low, high = _height(data["low_ft"], code), _height(data["high_ft"], code)
    if low >= high:
        raise PlaceError(code)
    return Band(_one_of(data["band"], BANDS, code), low, high)


def _source(data) -> Source:
    code = "wrong_source"
    _keys(data, {"title", "url", "read_on"}, set(), code)
    return Source(
        _text(data["title"], code, MAX_TEXT), _url(data["url"], code), _date(data["read_on"], code)
    )


def _route(data) -> Route:
    needed = {"id", "name", "trailhead", "source_confidence", "sources"}
    optional = {"winter_access", "elevation_bands", "aspects", "hazards"}
    _keys(data, needed, optional, "wrong_route_fields")
    route_id, trailhead = _id(data["id"]), _stop(data["trailhead"], "wrong_trailhead")
    bands = _list(data.get("elevation_bands", []), "wrong_elevation_band")
    aspects = _list(data.get("aspects", []), "wrong_aspect")
    found = Route(
        id=route_id,
        name=_text(data["name"], "wrong_name"),
        trailhead=trailhead,
        source_confidence=_one_of(data["source_confidence"], CONFIDENCE, "wrong_source_confidence"),
        sources=tuple(_source(row) for row in _list(data["sources"], "wrong_source", 1)),
        winter_access=_winter_access(data.get("winter_access", {}), route_id, trailhead),
        elevation_bands=tuple(_band(row) for row in bands),
        aspects=tuple(_one_of(a, ASPECTS, "wrong_aspect") for a in aspects),
        hazards=tuple(
            _note(h, "wrong_hazard") for h in _list(data.get("hazards", []), "wrong_hazard")
        ),
    )
    if len({b.band for b in found.elevation_bands}) != len(found.elevation_bands):
        raise PlaceError("wrong_elevation_band")
    if len(set(found.aspects)) != len(found.aspects):
        raise PlaceError("wrong_aspect")
    return found


def _place(data) -> Place:
    needed = {"id", "name", "lat", "lon", "height_ft", "center", "routes"}
    _keys(data, needed, {"station"}, "wrong_fields")
    station, rows = data.get("station"), data["routes"]
    if station is not None and not (isinstance(station, str) and _STATION.fullmatch(station)):
        raise PlaceError("wrong_station")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROUTES:
        raise PlaceError("wrong_number_of_routes")
    return Place(
        id=_id(data["id"]),
        name=_text(data["name"], "wrong_name"),
        lat=float(_number(data["lat"], LAT, "wrong_point")),
        lon=float(_number(data["lon"], LON, "wrong_point")),
        height_ft=_height(data["height_ft"], "wrong_height"),
        center=AVALANCHE_CENTERS[_one_of(data["center"], AVALANCHE_CENTERS, "unknown_center")],
        routes=_each(rows, _route, "route"),
        station=None if station is None else Station(station, "SNOTEL " + station.split(":")[0]),
    )


def _each(rows: list, read: Callable, what: str) -> tuple:
    """All rows, in the order of their names. The order says nothing else."""
    found = []
    for number, row in enumerate(rows, 1):
        try:
            found.append(read(row))
        except PlaceError as e:
            raise PlaceError(f"{what} {number}: {e}") from None
    if len({r.id for r in found}) != len(found):
        raise PlaceError(f"two_{what}s_have_the_same_id")
    return tuple(sorted(found, key=lambda r: (r.name.casefold(), r.id)))


def parse(text: str) -> tuple[Place, ...]:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        # The text of the error can hold a part of the file.
        raise PlaceError("not_json") from None
    _keys(data, {"schema", "places"}, {"about"}, "wrong_top_level")
    if data["schema"] != LIST_SCHEMA:
        raise PlaceError("other_schema")
    if not isinstance(data["places"], list) or not 1 <= len(data["places"]) <= MAX_PLACES:
        raise PlaceError("wrong_number_of_places")
    return _each(data["places"], _place, "place")


def load(path: Path) -> tuple[Place, ...]:
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError:
        raise PlaceError("file_not_readable") from None
    if len(raw) > MAX_BYTES:
        raise PlaceError("file_too_large")
    try:
        return parse(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise PlaceError("not_utf_8") from None
