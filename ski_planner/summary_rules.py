"""The items of the summary: which facts fit together, and the sentence for them.

An item is a kind and the IDs of its facts. This module says if the facts fit the
kind, which items the fixed rules select, and how code writes each sentence. The
model step (summary_model.py) returns kinds and IDs only, and goes through the
same check. Design Doc, section 4.1.6.

Pure functions: no network, no clock, no database.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from ski_planner.backcountry.view import BAND_WORDS, refused_words

from . import facts, forbidden_words, rules, skiday
from .summary_facts import (
    BACKCOUNTRY,
    DANGER,
    FORECAST,
    MEASURED,
    MISSING,
    NO_REPORT,
    NO_STATION,
    NO_VOTE,
    NONE_OPEN,
    REPORTED,
    RESORT,
    SNOW_LINE,
    WIND,
    Fact,
    is_avalanche,
    level,
    spot,
)

SUMMARY_VERSION = "1"
MAX_ITEMS = 5  # section 4.1.6
MAX_CONFLICTS = 2  # so many conflicts must be in each summary
TOP = 3  # places in one sentence

# The limits of rules.py say when a center is close to a value. These two say
# when the lowest and the highest vote tell a group two different stories.
CONFLICT_IN = Decimal("4.0")
CONFLICT_FACTOR = rules.MISS_FACTOR
AGREE_CENTERS = rules.ENOUGH_BACKERS
STRONG_WIND_MPH = 40  # ours: lifts often stop near this wind
SAME_HOURS = timedelta(hours=6)  # a report and a station of the same morning

CENTER = {
    "ecmwf": "Europe",
    "noaa": "the US",
    "canada": "Canada",
    "dwd": "Germany",
    "ukmo": "the UK",
}
SOURCE = {
    "ecmwf": "Forecast of Europe (ECMWF), by Open-Meteo",
    "noaa": "Forecast of the US (NOAA), by Open-Meteo",
    "canada": "Forecast of Canada, by Open-Meteo",
    "dwd": "Forecast of Germany (DWD), by Open-Meteo",
    "ukmo": "Forecast of the UK (Met Office), by Open-Meteo",
    "median": "Our middle of the forecasts, by Open-Meteo",
    "station": "Snow station (USDA SNOTEL)",
    "resort": "Report of the resort",
    "report": "Page of the resort",
}


@dataclass(frozen=True)
class Item:
    kind: str
    ids: tuple[str, ...]


class World:
    """The facts of one summary, by ID and by kind."""

    def __init__(self, found: Sequence[Fact], day: date, maybe_high: Sequence[Fact] = ()):
        self.day = day
        # Ratings that do not count, and may be High. Only for a word beside others.
        self.maybe_high = tuple(maybe_high)
        self.by_id = {f.id: f for f in found}
        self.facts = tuple(self.by_id.values())
        # Only resorts get an order. Backcountry places never do (4.1.3, rule 7).
        self.forecasts = self.ranked(FORECAST)
        self.measured = self.ranked(MEASURED)
        self.top = tuple(f.place_id for f in self.forecasts[:TOP])

    def of(self, kind: str) -> list[Fact]:
        return [f for f in self.facts if f.kind == kind]

    def ranked(self, kind: str) -> list[Fact]:
        found = [f for f in self.of(kind) if f.place_kind == RESORT]
        return sorted(found, key=lambda f: (-f.value, f.place_id))

    def get(self, item: Item) -> list[Fact]:
        return [self.by_id[i] for i in item.ids]


# --- which facts fit a kind -----------------------------------------------------


def _are_top(found: Sequence[Fact], ranked: Sequence[Fact]) -> bool:
    """No other place has more."""
    ids = {f.id for f in found}
    rest = [f.value for f in ranked if f.id not in ids]
    return ids <= {f.id for f in ranked} and (not rest or min(f.value for f in found) >= max(rest))


def _most_snow(found, world) -> bool:
    return (
        len(found) <= TOP
        and _are_top(found, world.forecasts)
        and all(f.value >= rules.FLOOR_IN for f in found)
    )


def _little_snow(found, world) -> bool:
    return len(found) == 1 and _are_top(found, world.forecasts) and found[0].value < rules.FLOOR_IN


def _spread(f: Fact) -> Decimal:
    return f.detail["high"] - f.detail["low"]


def _agree(found, world) -> bool:
    if len(found) != 1 or found[0].kind != FORECAST:
        return False
    f = found[0]
    close = max(rules.CLOSE_IN, f.detail["high"] * rules.CLOSE_SHARE)
    return (
        f.detail["centers"] >= AGREE_CENTERS and f.value >= rules.FLOOR_IN and _spread(f) <= close
    )


def _conflict(found, world) -> bool:
    if len(found) != 1 or found[0].kind != FORECAST:
        return False
    f = found[0]
    return _spread(f) >= CONFLICT_IN and f.detail["high"] > CONFLICT_FACTOR * f.detail["low"]


def _one_place(found) -> bool:
    return len({f.place_id for f in found}) == 1


def _report_station(found, world) -> bool:
    if [f.kind for f in found] != [REPORTED[24], MEASURED] or not _one_place(found):
        return False
    said, measured = found
    if said.time is None or measured.time is None or abs(said.time - measured.time) > SAME_HOURS:
        return False
    return rules.missed(said.value, measured.value)


def _hours(f: Fact) -> int:
    return next((h for h, kind in REPORTED.items() if kind == f.kind), 0)


def _contradicts(found, world) -> bool:
    if len(found) != 2 or not _one_place(found):
        return False
    short, long = found
    return 0 < _hours(short) < _hours(long) and short.value > long.value


def _measured(found, world) -> bool:
    return (
        len(found) <= TOP
        and _are_top(found, world.measured)
        and all(f.value >= rules.FLOOR_IN for f in found)
    )


def _wind(found, world) -> bool:
    return len(found) <= TOP and all(f.kind == WIND and f.value >= STRONG_WIND_MPH for f in found)


def _snow_line(found, world) -> bool:
    return (
        len(found) == 1
        and found[0].kind == SNOW_LINE
        and found[0].value > found[0].detail["base_ft"]
    )


def _none_open(found, world) -> bool:
    return len(found) == 1 and found[0].kind == NONE_OPEN


def _missing(found, world) -> bool:
    same = len({f.value for f in found}) == 1
    return len(found) <= MAX_ITEMS and all(f.kind == MISSING for f in found) and same


def _danger(found, world) -> bool:
    """One published rating, for each place that it names."""
    return all(f.kind == DANGER and f.credit == found[0].credit for f in found) and (
        len({(f.detail.get("zone"), f.detail.get("band")) for f in found}) == 1
    )


# --- the sentences ----------------------------------------------------------------


def inches(value: Decimal) -> str:
    return f"{value:.1f}".removesuffix(".0")


def feet(value: int) -> str:
    return f"{value:,}"


def _and(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def clock(at: datetime) -> str:
    here = at.astimezone(skiday.MOUNTAIN_TIME)
    return f"{here:%I:%M %p}".lstrip("0") + f" {here:%A}"


def _by(world: World) -> str:
    return f"in the 24 hours to {clock(skiday.window(world.day)[1])}".replace(":00", "")


Names = Callable[[Fact], str]


def _w_most_snow(found, world, name: Names) -> str:
    places = _and([f"{name(f)} {inches(f.value)} in" for f in found])
    return f"Most new snow {_by(world)}: {places}, by the middle of the forecasts."


def _w_little_snow(found, world, name) -> str:
    floor = inches(rules.FLOOR_IN)
    f = found[0]
    return (
        f"Little new snow {_by(world)}: none of the {len(world.forecasts)} resorts gets {floor} in "
        f"by the middle of the forecasts. The most is {inches(f.value)} in at {name(f)}."
    )


def _w_agree(found, world, name) -> str:
    f = found[0]
    n = f.detail["centers"]
    who = f"all {n} give" if n == len(rules.CENTERS) else f"the {n} that we have give"
    low, high = inches(f.detail["low"]), inches(f.detail["high"])
    return f"The weather centers agree on {name(f)}: {who} {low} to {high} in of new snow."


def _w_conflict(found, world, name) -> str:
    f = found[0]
    low, high = CENTER[f.detail["low_center"]], CENTER[f.detail["high_center"]]
    return (
        f"The weather centers disagree on {name(f)}: {low} gives {inches(f.detail['low'])} in "
        f"of new snow, and {high} gives {inches(f.detail['high'])} in."
    )


def _w_report_station(found, world, name) -> str:
    said, measured = found
    return (
        f"At {name(said)} the resort reports {inches(said.value)} in of new snow in 24 hours, "
        f"but the water at the station near it makes about {inches(measured.value)} in."
    )


def _w_contradicts(found, world, name) -> str:
    short, long = found
    return (
        f"The report of {name(short)} contradicts itself: {inches(short.value)} in of new snow in "
        f"{_hours(short)} hours, but {inches(long.value)} in in {_hours(long)} hours."
    )


def _w_measured(found, world, name) -> str:
    places = _and([f"{name(f)} {inches(f.value)} in" for f in found])
    return f"Most new snow in the last 24 hours, from the water at the stations: {places}."


def _w_wind(found, world, name) -> str:
    places = _and([f"up to {f.value} mph at {name(f)}" for f in found])
    lifts = " Wind can stop lifts." if all(f.place_kind == RESORT for f in found) else ""
    return f"Strong wind in the forecast: {places}.{lifts}"


def _w_snow_line(found, world, name) -> str:
    f = found[0]
    low = "the base" if f.place_kind == RESORT else "its lowest point"
    return (
        f"New snow at {name(f)} can be rain at {low}: we estimate the snow line at about "
        f"{feet(f.value)} ft, and {low} is at {feet(f.detail['base_ft'])} ft."
    )


def _w_none_open(found, world, name) -> str:
    f = found[0]
    when = "the count of" if f.time_basis == facts.STATED else "when we read it at"
    return (
        f"The report of {name(f)} shows no open {f.value}, {when} {clock(f.time)}. "
        "Check that it opens before you drive."
    )


def _w_missing(found, world, name) -> str:
    what = found[0].value
    if what == NO_VOTE:
        who = _and([CENTER[f.source] for f in found])
        rest = len(rules.CENTERS) - len(found)
        return f"No forecast from {who} for this day, so only {rest} of 5 weather centers count."
    places = _and([name(f) for f in found])
    if what == NO_STATION:
        return f"We have no station value for {places}, so nothing checks the forecast there."
    pages = "its page" if len(found) == 1 else "their pages"
    return f"We have no fresh snow report from {places}. Look at {pages} before you drive."


def _w_danger(found, world, name) -> str:
    f = found[0]
    zone, band = f.detail.get("zone"), f.detail.get("band")
    where = ", ".join(str(x) for x in (zone, BAND_WORDS.get(band, band)) if x)
    places = _and([name(f) for f in found])
    beside = ""
    if differs(found, world):
        beside += " Another rating for this zone and band is different. The higher one counts."
    # Only the place counts here: the zone or the band can be what is missing. A
    # rating with no place can be about each place.
    if {f.place_id for f in world.maybe_high} & {None, *(f.place_id for f in found)}:
        beside += " We could not use another rating for this place, and it may be higher."
    return (
        f"{f.credit.center} published {f.credit.rating} for {places}"
        f"{f' ({where})' if where else ''}.{beside} Read the official forecast."
    )


# --- the kinds ----------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    fits: Callable[[Sequence[Fact], World], bool]
    write: Callable[[Sequence[Fact], World, Names], str]
    about: str  # one line for the model
    conflict: bool = False
    model: bool = True  # may the model select it?


KINDS: dict[str, Kind] = {
    "most_snow": Kind(_most_snow, _w_most_snow, "the 1 to 3 places with the most new snow"),
    "little_snow": Kind(_little_snow, _w_little_snow, "no place gets much new snow"),
    "centers_agree": Kind(_agree, _w_agree, "the weather centers agree on one place"),
    "centers_conflict": Kind(
        _conflict, _w_conflict, "the weather centers disagree on one place", conflict=True
    ),
    "report_conflicts_with_station": Kind(
        _report_station,
        _w_report_station,
        "the resort and the station differ. Two IDs: the report, then the station",
        conflict=True,
    ),
    "report_contradicts_itself": Kind(
        _contradicts,
        _w_contradicts,
        "two numbers of one report cannot both be right. Two IDs: fewer hours first",
        conflict=True,
    ),
    "measured_snow": Kind(_measured, _w_measured, "1 to 3 stations with the most new snow"),
    "strong_wind": Kind(_wind, _w_wind, "1 to 3 places with strong wind"),
    "rain_at_base": Kind(_snow_line, _w_snow_line, "rain is possible at the base of one place"),
    "nothing_open": Kind(_none_open, _w_none_open, "one report shows no open lifts or trails"),
    "missing": Kind(_missing, _w_missing, "1 to 5 missing values with the same value"),
    "published_danger": Kind(_danger, _w_danger, "", model=False),
}


def fits(item: Item, world: World) -> bool:
    if item.kind not in KINDS or not item.ids or len(set(item.ids)) != len(item.ids):
        return False
    if any(i not in world.by_id for i in item.ids):
        return False
    found = world.get(item)
    # Avalanche data goes into its own kind only, so it always has its credit.
    if item.kind != "published_danger" and any(is_avalanche(f) for f in found):
        return False
    return KINDS[item.kind].fits(found, world)


# --- the fixed rules -----------------------------------------------------------------


def conflicts(world: World) -> list[Item]:
    """Each conflict, the largest difference in inches first."""
    out = []

    def add(size, kind, *found) -> None:
        item = Item(kind, tuple(f.id for f in found))
        if fits(item, world):
            out.append((-size, kind, found[0].place_id, item))

    for f in world.of(FORECAST):
        add(_spread(f), "centers_conflict", f)
    said = {(f.kind, f.place_id): f for f in world.facts}
    for (kind, place), f in said.items():
        if kind == REPORTED[24] and (m := said.get((MEASURED, place))):
            add(abs(f.value - m.value), "report_conflicts_with_station", f, m)
        for longer in REPORTED.values():
            if kind in REPORTED.values() and (other := said.get((longer, place))):
                add(f.value - other.value, "report_contradicts_itself", f, other)
    return [item for *_, item in sorted(out, key=lambda row: row[:3])]


def required(world: World, room: int = MAX_ITEMS) -> list[Item]:
    """The conflicts that no summary may leave out, one for each place and kind."""
    out: list[Item] = []
    seen = set()
    for item in conflicts(world):
        key = item.kind, world.get(item)[0].place_id
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out[: min(MAX_CONFLICTS, room)]


def differs(found: Sequence[Fact], world: World) -> bool:
    """Another published rating for the same place, zone and band is not the same."""
    here = {spot(f) for f in found}
    return len({level(f).danger for f in world.of(DANGER) if spot(f) in here}) > 1


def ratings(world: World) -> list[tuple[Fact, ...]]:
    """The published ratings, one group for each center, zone and band. The highest
    danger is first. Then the name of the center, the zone and the band count."""
    groups: dict[tuple, list[Fact]] = {}
    for f in world.of(DANGER):
        key = f.credit, f.detail.get("zone"), f.detail.get("band")
        groups.setdefault(key, []).append(f)

    def order(found):
        f = found[0]
        where = [str(f.detail.get(k) or "") for k in ("zone", "band")]
        return -level(f).danger, f.credit.center, *where, f.place_id or ""

    return sorted((tuple(g) for g in groups.values()), key=order)


def danger(world: World) -> list[Item]:
    """One item for each published rating, the highest danger first. Code always
    shows these, and never the model."""
    items = [Item("published_danger", tuple(f.id for f in found)) for found in ratings(world)]
    return [i for i in items if fits(i, world)]


def offers(world: World) -> dict[str, list[Item]]:
    """The items that fit, for the kinds that are no conflict. The best is first."""

    def fit(kind, groups) -> list[Item]:
        items = [Item(kind, tuple(f.id for f in g)) for g in groups if g]
        return [i for i in items if fits(i, world)]

    def tops(ranked):
        enough = [f for f in ranked if f.value >= rules.FLOOR_IN]
        return [enough[:TOP]]

    # The resorts with the most snow first, then the other places in a fixed order.
    order = {f.place_id: n for n, f in enumerate(world.forecasts)}

    def near(found):
        return sorted(found, key=lambda f: (order.get(f.place_id, len(order)), f.place_id or ""))

    gaps = world.of(MISSING)
    windy = [f for f in near(world.of(WIND)) if f.value >= STRONG_WIND_MPH]
    out = {
        "most_snow": fit("most_snow", tops(world.forecasts)),
        "little_snow": fit("little_snow", [world.forecasts[:1]]),
        "nothing_open": fit("nothing_open", [[f] for f in near(world.of(NONE_OPEN))]),
        "centers_agree": fit("centers_agree", [[f] for f in near(world.of(FORECAST))]),
        "strong_wind": fit("strong_wind", [windy[:TOP]]),
        "rain_at_base": fit("rain_at_base", [[f] for f in near(world.of(SNOW_LINE))]),
        "measured_snow": fit("measured_snow", tops(world.measured)),
    }
    lost = [f for f in gaps if f.value == NO_VOTE]
    top = world.top or tuple(sorted({f.place_id for f in gaps if f.place_id}))[:TOP]
    out["missing"] = fit(
        "missing",
        [lost]
        + [
            near(f for f in gaps if f.value == w and f.place_id in top)
            for w in (NO_REPORT, NO_STATION)
        ],
    )
    return out


def select(world: World) -> list[Item]:
    """Step 5 of section 4.1.6: up to five items, by a fixed order."""
    pinned = danger(world)[:MAX_ITEMS]
    room = MAX_ITEMS - len(pinned)
    offer = offers(world)
    top = [i for i in offer["nothing_open"] if world.get(i)[0].place_id in world.top]
    head = (offer["most_snow"] or offer["little_snow"])[:1]
    last = offer["missing"][:1]
    must = required(world, room)
    # Rain and wind count for the places at the top of the list only.
    rain = [i for i in offer["rain_at_base"] if world.get(i)[0].place_id in world.top]
    fill = (
        top[:1]
        + offer["strong_wind"]
        + rain[:1]
        + offer["centers_agree"][:1]
        + offer["measured_snow"]
    )
    # The conflicts first take their places, then the headline, then what is
    # missing. The rest fills up. The reader gets the headline first.
    left = room - len(must)
    head = head[: max(0, left)]
    left -= len(head)
    last = last[: max(0, left)]
    left -= len(last)
    return pinned + head + must + fill[: max(0, left)] + last


def write(item: Item, world: World, names: Mapping[str, str]) -> str | None:
    """The sentence, or None when a place has no name or the word check refuses it."""
    for f in world.get(item):
        if f.place_id not in names and (f.place_id is not None or f.kind == DANGER):
            return None
    text = KINDS[item.kind].write(
        world.get(item), world, lambda f: " ".join(names[f.place_id].split())[:60]
    )
    found = world.get(item)
    strict = any(f.kind == DANGER or f.place_kind == BACKCOUNTRY for f in found)
    refused = refused_words if strict else forbidden_words.refused
    # The words of the center are its own, and they stay as published.
    ours = text
    for f in found:
        if f.credit:
            ours = ours.replace(f"{f.credit.center} published {f.credit.rating} for", "")
    return None if refused(ours) else text
