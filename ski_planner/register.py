"""The register of resorts, stations and winter closures, from the TOML files."""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from importlib.resources import files

FT = 0.3048
LINK_ONLY, READ = "link_only", "read"


@dataclass(frozen=True)
class ResortEntry:
    id: str
    name: str
    state: str
    lat: float
    lon: float
    base_ft: int
    top_ft: int
    link: str
    station: str | None = None
    report: str = LINK_ONLY

    @property
    def middle_m(self) -> int:
        """The middle height, where the forecast is read (section 4.1.2)."""
        return round((self.base_ft + self.top_ft) / 2 * FT)

    @property
    def base_m(self) -> int:
        return round(self.base_ft * FT)

    @property
    def top_m(self) -> int:
        return round(self.top_ft * FT)


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    water: bool = True

    @property
    def link(self) -> str:
        return "https://wcc.sc.egov.usda.gov/nwcc/site?sitenum=" + self.id.split(":")[0]


@dataclass(frozen=True)
class Closure:
    id: str
    name: str
    lat: float
    lon: float
    from_: str
    until: str
    source: str

    def closed_on(self, day: date) -> bool:
        """from and until are both closed days, over New Year."""
        at = day.strftime("%m-%d")
        if self.from_ <= self.until:
            return self.from_ <= at <= self.until
        return at >= self.from_ or at <= self.until


@dataclass(frozen=True)
class Register:
    resorts: tuple[ResortEntry, ...]
    stations: Mapping[str, Station]
    closures: tuple[Closure, ...]

    def score_station(self, resort_id: str) -> str | None:
        """The station for the score. A station with depth only gives none."""
        entry = next(r for r in self.resorts if r.id == resort_id)
        if entry.station is None or not self.stations[entry.station].water:
            return None
        return entry.station


def _toml(name: str) -> dict:
    return tomllib.loads((files("ski_planner") / name).read_text("utf-8"))


def load() -> Register:
    data = _toml("resorts.toml")
    resorts = tuple(ResortEntry(**r) for r in data["resort"])
    stations = {s["id"]: Station(**s) for s in data["station"]}
    closures = tuple(Closure(from_=c.pop("from"), **c) for c in _toml("closures.toml")["closure"])
    for r in resorts:
        if r.report not in (LINK_ONLY, READ):
            raise ValueError(f"{r.id}: report is {r.report!r}")
        if r.station is not None and r.station not in stations:
            raise ValueError(f"{r.id}: station {r.station} is not in the register")
        if not r.base_ft < r.top_ft:
            raise ValueError(f"{r.id}: the base is not below the top")
    if len({r.id for r in resorts}) != len(resorts):
        raise ValueError("two resorts have the same id")
    return Register(resorts, stations, closures)
