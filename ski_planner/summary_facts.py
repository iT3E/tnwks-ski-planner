"""The facts of the summary: one value with its ID, place, time and source.

facts.py holds what a source said, in the unit of the source. A fact here is
what a sentence may say, in the unit of the page. It comes from results.json
today. Weather and avalanche facts of a backcountry place use the same class:
docs/summary.md has the rules for them.

Pure functions: no network, no clock, no database.
"""

import hashlib
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

from ski_planner.backcountry.view import (
    NOT_READ,
    Judged,
    Level,
    Result,
    Settings,
    judge,
    number_of,
    result_of,
)

from . import facts, places, rules, units

VOTE = "vote"  # one center, one place
FORECAST = "forecast"  # the middle of the votes, with the lowest and the highest
WIND = "wind"
SNOW_LINE = "snow_line"
MEASURED = "station_new_24h"
REPORTED = {24: "report_new_24h", 48: "report_new_48h", 72: "report_new_72h"}
NONE_OPEN = "report_none_open"
MISSING = "missing"
DANGER = "published_danger"

RESORT, BACKCOUNTRY = "resort", "backcountry"

# The value of a missing fact.
NO_VOTE, NO_REPORT, NO_STATION = "vote", "report", "station"

# No source gives more in a day or in three. A higher number is a fault.
MOST_SNOW_IN = Decimal(200)
MOST_WIND_MPH = 250
SNOW_LINE_STEP_FT = 100  # an estimate, so no exact number
FORECAST_PAGE = "https://open-meteo.com/en/docs"

# A source of avalanche data by its name, or by the host of its link.
AVALANCHE = "avalanche:"
# Two sites publish for many centers, and are no center of a place in our list.
SHARED_HOSTS = ("avalanche.org", "avalanche.ca")
AVALANCHE_HOSTS = SHARED_HOSTS + tuple(
    urlsplit(c.url).hostname.removeprefix("www.") for c in places.AVALANCHE_CENTERS.values()
)
OFF = Settings()


@dataclass(frozen=True)
class Credit:
    """What each sentence with data of an avalanche center must show."""

    center: str
    rating: str  # as published, never changed
    issued: datetime
    valid_from: datetime
    valid_to: datetime
    link: str
    read_at: datetime | None = None  # the last good read. Without it, it does not count


@dataclass(frozen=True)
class Fact:
    kind: str
    place_id: str | None  # None: about all places
    value: Decimal | int | str
    unit: str
    source: str
    link: str
    time: datetime | None
    time_basis: str = facts.STATED
    place_kind: str = RESORT
    detail: Mapping[str, Decimal | int | str] = field(default_factory=dict)
    of: tuple[str, ...] = ()  # the facts that this one is computed from
    credit: Credit | None = None

    @property
    def id(self) -> str:
        parts = (
            self.kind,
            self.place_id,
            str(self.value),
            self.unit,
            self.source,
            self.time.timestamp() if self.time else None,
            sorted((k, str(v)) for k, v in self.detail.items()),
            self.of,
        )
        return "s_" + hashlib.sha256(repr(parts).encode()).hexdigest()[:24]


# --- avalanche data -----------------------------------------------------------


def is_avalanche(fact: Fact) -> bool:
    """Any sign is enough. A fact that hides its origin must not lose its credit."""
    host = (urlsplit(fact.link).hostname or "").rstrip(".")
    return (
        fact.kind == DANGER
        or fact.credit is not None
        or fact.source.startswith(AVALANCHE)
        or any(host == h or host.endswith("." + h) for h in AVALANCHE_HOSTS)
    )


def level(fact: Fact) -> Level:
    """The rating of the fact, as the rules of the backcountry places read it."""
    c = fact.credit
    number = c and number_of(c.rating)
    if fact.kind == DANGER and (number is None or fact.of or fact.value != c.rating):
        # Not a word that a center published. As a text it never counts, but a
        # "High" or a 4 in it still says that the rating may be high.
        number = str(fact.value)
    return Level(
        center=fact.source.removeprefix(AVALANCHE),
        zone=str(fact.detail.get("zone") or ""),
        band=str(fact.detail.get("band") or ""),
        danger=number,
        issued=c and c.issued,
        valid_from=c and c.valid_from,
        valid_to=c and c.valid_to,
        read_at=c and c.read_at,
        center_name=c.center if c else "",
        rating=c.rating if c else "",
        link=c.link if c else "",
    )


def judged(fact: Fact, day: date, now: datetime, setting: Settings) -> Judged | None:
    """What the backcountry rules say about it, or None while they are off. The answer of the
    page has no latest time. The rules have used it there, for this same "now", and usable()
    and left_out() ask for the line that they made. So the age counts to now here."""
    return judge(setting, replace(level(fact), latest_now=now), day, now)


def center_of(fact: Fact, centers: Mapping[str, places.Center]) -> places.Center | None:
    """The center in the fixed list, by the source of the fact."""
    if not fact.source.startswith(AVALANCHE):
        return None
    return centers.get(fact.source.removeprefix(AVALANCHE))


def with_the_name_of_the_center(fact: Fact, centers: Mapping[str, places.Center]) -> Fact:
    """The name comes from the fixed list only. With no name there, the credit is not
    complete, so the rating does not count."""
    if fact.credit is None:
        return fact
    center = center_of(fact, centers)
    return replace(fact, credit=replace(fact.credit, center=center.name if center else ""))


def with_the_rules(
    found: Iterable[Fact],
    results: Mapping[str, Result],
    day: date,
    now: datetime,
    setting: Settings,
    centers: Mapping[str, places.Center],
) -> list[Fact]:
    """The facts, with the ratings of a place that has a line taken from that line. So
    the summary and the rules speak about the same readings. Another rating of the place
    that counts stays only when it is higher than the line."""
    ids = {center.name: center_id for center_id, center in centers.items()}
    lines = {i: r for i, r in results.items() if r.until and r.danger is not None}

    def stays(f: Fact) -> bool:
        if f.kind != DANGER or f.place_id not in lines:
            return True
        said = judged(f, day, now, setting)
        if said is None or said.reason:
            return True  # it does not count, and left_out() names it
        return level(f).danger > lines[f.place_id].danger

    return [f for f in found if stays(f)] + [
        _of_line(place_id, credit, ids)
        for place_id, result in lines.items()
        for credit in result.credits
    ]


def _of_line(place_id: str, c: Mapping, ids: Mapping[str, str]) -> Fact:
    """One reading behind a line. A center that is not in the fixed list has no ID here,
    so its credit is not complete and the rating does not count."""
    issued, start, end, read_at = (
        datetime.fromisoformat(c[k]) for k in ("issued", "valid_from", "valid_to", "read_at")
    )
    return Fact(
        kind=DANGER,
        place_id=place_id,
        value=c["rating"],
        unit="",
        source=AVALANCHE + ids.get(c["center"], ""),
        link=c["link"],
        time=issued,
        place_kind=BACKCOUNTRY,
        detail={"zone": c["zone"], "band": c["band"]},
        credit=Credit(c["center"], c["rating"], issued, start, end, c["link"], read_at),
    )


def less_than_the_line(good: Iterable[Fact], results: Mapping[str, Result]) -> set[str]:
    """The places whose line has a higher danger than each rating that may show."""
    most: dict[str | None, int] = {}
    for f in good:
        if f.kind == DANGER:
            most[f.place_id] = max(most.get(f.place_id, 0), level(f).danger)
    return {i for i, r in results.items() if r.until and r.danger and most.get(i, 0) < r.danger}


@dataclass(frozen=True)
class LeftOut:
    """A rating that no sentence may show. The rating is not in the text of the object."""

    fact: Fact = field(repr=False)
    judged: Judged
    result: Result
    reasons: tuple[dict, ...]


def usable(
    found: Iterable[Fact],
    day: date,
    now: datetime,
    setting: Settings = OFF,
    answer: Mapping | None = None,
) -> list[Fact]:
    """The facts that a summary may use. Avalanche data needs both settings of
    the backcountry rules, a rating that counts there, and a place that has a line in
    the finished answer of the backcountry view. A fact that is computed from it
    goes away, over any number of steps. So does a fact that names an origin that
    is not in the list: nobody can tell where it comes from."""
    found = list(found)
    clear = _clear_origins(found)

    def shown(f: Fact) -> bool:
        if not all(i in clear for i in f.of):
            return False
        if not is_avalanche(f):
            return True
        said = judged(f, day, now, setting)
        if said is None or said.reason:
            return False
        return result_of(answer, f.place_id, day, now).until is not None

    return [f for f in found if shown(f)]


def spot(fact: Fact) -> tuple:
    return fact.place_id, fact.detail.get("zone"), fact.detail.get("band")


def left_out(
    found: Iterable[Fact],
    day: date,
    now: datetime,
    setting: Settings = OFF,
    answer: Mapping | None = None,
) -> list[LeftOut]:
    """Each rating that usable() leaves out, and why. One of another day is here only
    when its place, zone and band has no reading for this day. So it does not end
    without a word."""
    pairs = [(f, judged(f, day, now, setting)) for f in found if f.kind == DANGER]
    pairs = [(f, said) for f, said in pairs if said is not None]
    read = {spot(f) for f, said in pairs if not said.apart}
    out = []
    for f, said in pairs:
        result = result_of(answer, f.place_id, day, now)
        if (said.apart and spot(f) in read) or (said.reason is None and result.until):
            continue
        # Its own reason first, then the others of the place. "No data" is not one of
        # them: there is a reading.
        own = ({"code": said.reason, "text": said.text},) if said.reason else ()
        rest = [r for r in result.reasons if r["code"] not in (said.reason, NOT_READ)]
        out.append(LeftOut(f, said, result, (*own, *rest) if own else result.reasons))
    return out


def _clear_origins(found: Iterable[Fact]) -> set[str]:
    """The IDs of the facts with no avalanche data in them or anywhere behind them.
    A fact gets in only after all that it is computed from, so a missing origin and
    a circle stay out."""
    clear: set[str] = set()
    left = {f.id: f for f in found if not is_avalanche(f)}
    while more := {i for i, f in left.items() if clear.issuperset(f.of)}:
        clear |= more
        left = {i: f for i, f in left.items() if i not in more}
    return clear


# --- from results.json --------------------------------------------------------


def _time(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at.astimezone(UTC) if at.tzinfo else None


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value if math.isfinite(value) else None


def _inches(cm) -> Decimal | None:
    value = _number(cm)
    if value is None or not 0 <= value < float(MOST_SNOW_IN * units.CM_PER_INCH):
        return None
    return units.snow_in(value)


def _forecast(row: Mapping, base_m: float) -> list[Fact]:
    place = row["id"]
    votes = {}
    for center in rules.CENTERS:
        given = row["votes"].get(center)
        inches = _inches(given["cm"]) if given else None
        if inches is not None:
            votes[center] = Fact(
                VOTE,
                place,
                inches,
                "in",
                center,
                given["url"],
                _time(given.get("source_time")),
                given.get("source_time_basis") or facts.STATED,
            )
    if not votes:
        return []
    low = min(votes, key=lambda c: votes[c].value)
    high = max(votes, key=lambda c: votes[c].value)
    of = tuple(v.id for v in votes.values())
    # The oldest run: the middle of the votes is not newer than that.
    times = [v.time for v in votes.values()]
    oldest = None if None in times else min(times)

    def computed(kind, value, unit, **detail) -> Fact:
        return Fact(
            kind,
            place,
            value,
            unit,
            "median",
            FORECAST_PAGE,
            oldest,
            facts.ESTIMATED,
            detail=detail,
            of=of,
        )

    out = [
        *votes.values(),
        computed(
            FORECAST,
            rules.median_in(v.value for v in votes.values()),
            "in",
            low=votes[low].value,
            high=votes[high].value,
            low_center=low,
            high_center=high,
            centers=len(votes),
        ),
    ]
    wind = units.mph(_number(row.get("wind_kmh")))
    if wind is not None and 0 <= wind <= MOST_WIND_MPH:
        out.append(computed(WIND, wind, "mph"))
    line = units.feet(_number(row.get("snow_line_m")), SNOW_LINE_STEP_FT)
    if line is not None:
        out.append(computed(SNOW_LINE, line, "ft", base_ft=units.feet(base_m)))
    return out


def _now(row: Mapping, page: str, now: datetime) -> list[Fact]:
    """What a station and a report say about today."""
    place, out = row["id"], []

    def missing(what: str, link: str) -> Fact:
        # The link is the page of the resort, for a missing station value too.
        return Fact(MISSING, place, what, "", "report", link, None, facts.NOT_GIVEN)

    station = row.get("station")
    inches = _inches(station["cm"]) if station else None
    if inches is None:
        out.append(missing(NO_STATION, page))
    else:
        out.append(
            Fact(MEASURED, place, inches, "in", "station", station["url"], _time(station["time"]))
        )
    report = row["report"]
    given = report.get("fields") or {}
    at, link = _time(given.get("time")), report["url"]
    if rules.report_is_old(at, now):
        out.append(missing(NO_REPORT, link))
    else:
        for hours, kind in REPORTED.items():
            inches = _inches(given.get(f"new_{hours}h_cm"))
            if inches is not None:
                out.append(Fact(kind, place, inches, "in", "resort", link, at))
    none = given.get("none_open")
    if none in ("lifts", "trails"):
        counted, read = _time(given.get("none_open_time")), _time(given.get("read_at"))
        seen = counted or read
        if not rules.report_is_old(seen, now):
            basis = facts.STATED if counted else facts.NOT_GIVEN
            out.append(Fact(NONE_OPEN, place, none, "", "resort", link, seen, basis))
    return out


def from_results(data: Mapping, day: date, now: datetime) -> list[Fact]:
    """The facts of one day of results.json (docs/results-json.md). A station and
    a report speak about today, so they count for the first day of the file."""
    days = [d for d in data["days"] if d["date"] == day.isoformat()]
    if not days:
        return []
    places = {r["id"]: r for r in data["resorts"]}
    first = days[0] is data["days"][0]
    out: list[Fact] = []
    for row in days[0]["resorts"]:
        out += _forecast(row, places[row["id"]]["base_m"])
        if first:
            out += _now(row, places[row["id"]]["url"], now)
    came = {f.source for f in out if f.kind == VOTE}
    for center in rules.CENTERS:
        if came and center not in came:
            out.append(
                Fact(MISSING, None, NO_VOTE, "", center, FORECAST_PAGE, None, facts.NOT_GIVEN)
            )
    return out


def run_time(data: Mapping) -> datetime | None:
    return _time(data.get("run_at"))


REPORT_LIFE = rules.REPORT_MAX_AGE
FORECAST_LIFE = timedelta(hours=24)  # as the page: no call from an older file
