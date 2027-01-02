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
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .register import FT, Closure, Station

LIST_SCHEMA = 1
MAX_BYTES = 2_000_000  # the lines of the routes are most of it
# Open-Meteo permits 600 calls a minute and 10,000 a day, and counts each place.
# A read of 60 places is about 460 calls. The 170 of the resorts are in another
# minute: place_weather.PAUSE. docs/places.md has the sum. A route adds no call, because the weather
# is for the place.
MAX_PLACES = 60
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
DETAILS = ("distance", "gain", "high_point", "season", "steepest", "turn_around", "good_for")
CLIMB_FT = (1, 14_500)
MILES = (0.1, 50)
MAX_LINE = 5000  # points of one line
TERRAIN = ("simple", "challenging", "complex")
# Who gave a route its class: a source, or we from the words of the sources.
TERRAIN_FROM = ("published", "our_reading")

# Section 4.2: a request for the weather carries a point rounded to about 1 km.
POINT_DECIMALS = 2
# An exact height would name the summit inside that square.
HEIGHT_STEP_M = 50

_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_STATION = re.compile(r"\d{3,4}:(WA|OR):SNTL")
_MONTH_DAY = re.compile(r"\d\d-\d\d")
_PUBLISHED = re.compile(r"\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?")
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


# What we know about the official forecast for a place.
PUBLISHED, NONE, NOT_KNOWN = "published", "none", "not_known"


@dataclass(frozen=True)
class Stop:
    """Where a car stops: a trailhead, or the parking in winter."""

    name: str
    lat: float
    lon: float
    # What the point is, when it is near the parking and not the parking itself.
    stand_in: str | None = None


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
    low_ft: int | None = None
    high_ft: int | None = None


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    read_on: date
    published: str | None = None
    opened: bool = True  # False: only the text of a search result was read


@dataclass(frozen=True)
class Line:
    """The way of a route as points of longitude and latitude, from the start to the end."""

    up: tuple[tuple[float, float], ...]
    down: tuple[tuple[float, float], ...] | None = None  # from the end to the start
    is_sketch: bool = True  # False only when the list says that the line comes from a source


@dataclass(frozen=True)
class TerrainClass:
    """Of the list. The slope map of the app is another thing and never goes in here."""

    name: str  # one of TERRAIN
    from_: str  # one of TERRAIN_FROM


@dataclass(frozen=True)
class Route:
    id: str
    name: str
    trailhead: Stop | None  # None: nobody knows the point, and there is no drive
    source_confidence: str
    sources: tuple[Source, ...]
    winter_access: WinterAccess = WinterAccess()
    elevation_bands: tuple[Band, ...] = ()
    aspects: tuple[str, ...] = ()
    hazards: tuple[str, ...] = ()
    # Texts for the page, as the sources give them. None is "not known".
    distance: str | None = None
    gain: str | None = None
    high_point: str | None = None
    season: str | None = None
    steepest: str | None = None
    turn_around: str | None = None
    good_for: str | None = None
    sources_disagree: tuple[str, ...] = ()
    climb_measured_ft: int | None = None  # on our line of the route
    climb_published_ft: int | None = None
    miles_up: float | None = None  # one way, on our line
    terrain_class: TerrainClass | None = None
    # Only for the 3D view (spot_ground.py). It is in no answer, and the zones do not depend on it.
    line: Line | None = field(default=None, repr=False)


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
    center: Center | None  # None: forecast says if nobody publishes one or knows
    routes: tuple[Route, ...]
    station: Station | None = None
    forecast: str = PUBLISHED
    area: str | None = None  # a name for a group of places. No code knows the names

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
    _keys(data, {"name", "lat", "lon"}, {"stand_in"}, code)
    lat, lon = _number(data["lat"], LAT, code), _number(data["lon"], LON, code)
    stand_in = data.get("stand_in")
    return Stop(
        _text(data["name"], code),
        float(lat),
        float(lon),
        None if stand_in is None else _note(stand_in, code),
    )


def _closure(data, route_id: str, trailhead: Stop | None) -> Closure:
    code = "wrong_closure"
    if trailhead is None:
        raise PlaceError(code)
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


def _winter_access(data, route_id: str, trailhead: Stop | None) -> WinterAccess:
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
    _keys(data, {"band"}, {"low_ft", "high_ft"}, code)
    low, high = (
        None if data.get(k) is None else _height(data[k], code) for k in ("low_ft", "high_ft")
    )
    if low is not None and high is not None and low >= high:
        raise PlaceError(code)
    return Band(_one_of(data["band"], BANDS, code), low, high)


def _source(data) -> Source:
    code = "wrong_source"
    _keys(data, {"title", "url", "read_on"}, {"published", "opened"}, code)
    published, opened = data.get("published"), data.get("opened", True)
    if published is not None and not (
        isinstance(published, str) and _PUBLISHED.fullmatch(published)
    ):
        raise PlaceError(code)
    if not isinstance(opened, bool):
        raise PlaceError(code)
    title, url = _text(data["title"], code, MAX_TEXT), _url(data["url"], code)
    return Source(title, url, _date(data["read_on"], code), published, opened)


def _terrain_class(data) -> TerrainClass:
    code = "wrong_terrain_class"
    _keys(data, {"class", "from"}, set(), code)
    return TerrainClass(
        _one_of(data["class"], TERRAIN, code), _one_of(data["from"], TERRAIN_FROM, code)
    )


def _line(data) -> Line:
    code = "wrong_line"
    _keys(data, {"up"}, {"down", "sketch"}, code)

    def points(rows) -> tuple[tuple[float, float], ...]:
        if not isinstance(rows, list) or not 2 <= len(rows) <= MAX_LINE:
            raise PlaceError(code)
        if not all(isinstance(p, list) and len(p) == 2 for p in rows):
            raise PlaceError(code)
        return tuple((float(_number(x, LON, code)), float(_number(y, LAT, code))) for x, y in rows)

    sketch = data.get("sketch", True)
    if not isinstance(sketch, bool):
        raise PlaceError(code)
    down = data.get("down")
    return Line(points(data["up"]), None if down is None else points(down), sketch)


def _climb(value, code: str) -> int:
    found = _number(value, CLIMB_FT, code)
    if found != int(found):
        raise PlaceError(code)
    return int(found)


def _route(data) -> Route:
    needed = {"id", "name", "trailhead", "source_confidence", "sources"}
    optional = {"winter_access", "elevation_bands", "aspects", "hazards", "sources_disagree"}
    optional |= {*DETAILS, "climb_measured_ft", "climb_published_ft", "miles_up", "terrain_class"}
    optional |= {"line"}
    _keys(data, needed, optional, "wrong_route_fields")
    route_id, head = _id(data["id"]), data["trailhead"]
    trailhead = None if head is None else _stop(head, "wrong_trailhead")
    disagree = _list(data.get("sources_disagree", []), "wrong_sources_disagree")
    bands = _list(data.get("elevation_bands", []), "wrong_elevation_band")
    aspects = _list(data.get("aspects", []), "wrong_aspect")
    climbs = ("climb_measured_ft", "climb_published_ft")
    miles, terrain = data.get("miles_up"), data.get("terrain_class")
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
        **{k: None if data.get(k) is None else _note(data[k], "wrong_" + k) for k in DETAILS},
        sources_disagree=tuple(_note(v, "wrong_sources_disagree") for v in disagree),
        **{k: None if data.get(k) is None else _climb(data[k], "wrong_" + k) for k in climbs},
        miles_up=None if miles is None else float(_number(miles, MILES, "wrong_miles_up")),
        terrain_class=None if terrain is None else _terrain_class(terrain),
        line=None if data.get("line") is None else _line(data["line"]),
    )
    if len({b.band for b in found.elevation_bands}) != len(found.elevation_bands):
        raise PlaceError("wrong_elevation_band")
    if len(set(found.aspects)) != len(found.aspects):
        raise PlaceError("wrong_aspect")
    return found


def _place(data) -> Place:
    needed = {"id", "name", "lat", "lon", "height_ft", "center", "routes"}
    _keys(data, needed, {"station", "area"}, "wrong_fields")
    station, rows, area = data.get("station"), data["routes"], data.get("area")
    if station is not None and not (isinstance(station, str) and _STATION.fullmatch(station)):
        raise PlaceError("wrong_station")
    center = _one_of(data["center"], (*AVALANCHE_CENTERS, NONE, NOT_KNOWN), "unknown_center")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROUTES:
        raise PlaceError("wrong_number_of_routes")
    return Place(
        id=_id(data["id"]),
        name=_text(data["name"], "wrong_name"),
        lat=float(_number(data["lat"], LAT, "wrong_point")),
        lon=float(_number(data["lon"], LON, "wrong_point")),
        height_ft=_height(data["height_ft"], "wrong_height"),
        center=AVALANCHE_CENTERS.get(center),
        routes=_each(rows, _route, "route"),
        station=None if station is None else Station(station, "SNOTEL " + station.split(":")[0]),
        forecast=PUBLISHED if center in AVALANCHE_CENTERS else center,
        area=None if area is None else _text(area, "wrong_area"),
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


def _rows(text: str) -> list:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        # The text of the error can hold a part of the file.
        raise PlaceError("not_json") from None
    _keys(data, {"schema", "places"}, {"about"}, "wrong_top_level")
    if data["schema"] != LIST_SCHEMA:
        raise PlaceError("other_schema")
    if not isinstance(data["places"], list):
        raise PlaceError("wrong_number_of_places")
    return data["places"]


def parse(text: str) -> tuple[Place, ...]:
    rows = _rows(text)
    if not 1 <= len(rows) <= MAX_PLACES:
        raise PlaceError("wrong_number_of_places")
    return _each(rows, _place, "place")


def load(path: Path) -> tuple[Place, ...]:
    return parse(_read(path))


def entries(path: Path) -> list:
    """The entries as they are in the file, not checked, for a reader of one place. MAX_PLACES is for
    the calls to the weather service, so it does not count here."""
    return _rows(_read(path))


def one(entry) -> Place:
    """One entry, with the checks of the whole list."""
    return _place(entry)


def is_id(value) -> bool:
    try:
        return _id(value) == value
    except PlaceError:
        return False


def check_source(title, url) -> None:
    _text(title, "wrong_source", MAX_TEXT)
    _url(url, "wrong_source")


def _read(path: Path) -> str:
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError:
        raise PlaceError("file_not_readable") from None
    if len(raw) > MAX_BYTES:
        raise PlaceError("file_too_large")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise PlaceError("not_utf_8") from None
