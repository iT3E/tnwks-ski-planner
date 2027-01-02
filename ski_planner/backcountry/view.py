"""The setting, and the JSON of the backcountry page (docs/backcountry.md).

This is the only door to the rules. With the setting off, the inputs are not
loaded, so no danger, class, caution or rank exists that could leak.
"""

import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime

from ski_planner import forbidden_words
from ski_planner.backcountry import check, danger, slope_above, terrain, words
from ski_planner.backcountry import place as places_
from ski_planner.backcountry.cautions import Caution, KnownSnow, Vote
from ski_planner.backcountry.danger import Level
from ski_planner.backcountry.place import Inputs, Place, Row
from ski_planner.backcountry.shared import BANDS, utc

SCHEMA = 1
Touch = danger.Touch  # for place_zones.py: no other module reaches past this one


@dataclass(frozen=True)
class Settings:
    """Both are off by default, and one "off" turns both off. The published danger alone
    is only for a place whose class is missing, not for a setting that is off."""

    avalanche_data: bool = False
    terrain_class: bool = False

    @property
    def on(self) -> bool:
        return self.avalanche_data is True and self.terrain_class is True


def settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Only the exact word "on" turns a setting on."""
    return Settings(
        avalanche_data=env.get("AVALANCHE_DATA") == "on",
        terrain_class=env.get("TERRAIN_CLASS") == "on",
    )


def view(
    setting: Settings,
    places: Sequence[Place],
    load: Callable[[], Inputs],
    ski_day: date,
    now: datetime,
) -> dict:
    if len({p.id for p in places}) != len(places):
        raise ValueError("two places have the same id")
    if not setting.on:
        return {
            "schema": SCHEMA,
            "state": "off",
            "ski_day": ski_day.isoformat(),
            "call": {"text": words.OFF_CALL},
            "places": [
                {"id": p.id, "official_forecast": p.link, "notes": list(words.PLACE_NOTES)}
                for p in sorted(places, key=lambda p: p.id)
            ],
        }
    if now.utcoffset() is None:
        raise ValueError("now has no time zone")

    failed: list[str] = []
    try:
        inputs = load()
        inputs = replace(
            inputs, levels=places_.levels_of(inputs), known_zones=places_.zones_of(places)
        )
    except Exception:  # noqa: BLE001  any fault of a source is "No data"
        inputs = _nothing_loaded(now)
        failed.append("inputs_not_loaded")
    rows = []
    for item in places:
        try:
            rows.append(places_.look_at(item, inputs, ski_day, now))
        except Exception:  # noqa: BLE001  the text of the error can hold a value
            high = places_.highs(item, inputs, ski_day, now)
            rows.append(places_.unreadable(item, high=high))
            failed.append("place_unreadable")
    try:
        rows = places_.rank(rows, inputs.longest_drive_min)
        found = check.faults(rows, inputs, ski_day, now)
    except Exception:  # noqa: BLE001
        found = check.Faults(whole=("check_not_finished",))
    if found.whole or found.places:
        failed += found.names()
        # A fault of the whole list holds back each line.
        held = [item.id for item in places] if found.whole else list(found.places)
        rows = places_.hold_back(rows, held, inputs, ski_day, now, found.highs)
    return _json(rows, ski_day, now, sorted(set(failed)))


def _nothing_loaded(now: datetime) -> Inputs:
    """Nobody can say what the centers publish, so a High of any zone is possible. It
    stops the call and each rank, and the page says that the forecast could not be read."""
    unknown = Level(
        center="",
        zone="",
        band="",
        danger=None,
        issued=None,
        valid_from=None,
        valid_to=None,
        read_at=now,
        center_name="",
        rating=danger.WORDS[danger.HIGH],
        link="",
        newest_not_read=True,
        is_guess=True,
    )
    return Inputs(levels=(unknown,))


def _json(rows: Sequence[Row], ski_day: date, now: datetime, failed: list[str]) -> dict:
    text = places_.call(rows)
    behind = []
    if text in (words.RANKED, words.NO_CALL_TODAY):
        for row in rows:
            behind += row.line.published.used if row.line else ()
    behind = list(dict.fromkeys(behind))
    not_placed = _unique(x for row in rows for x in _shown(row, now))
    if text == words.NO_CALL_TODAY:  # the same for a High at an incomplete place
        may_apply = (x for row in rows for x in row.high_may_apply)
        not_placed = _unique([*not_placed, *(x for x in may_apply if danger.may_be_shown(x, now))])
        not_placed = [x for x in not_placed if x not in behind]
    ends = [x.valid_to for x in not_placed]
    if behind:
        ends += [_until(row) for row in rows if row.line]
        ends += [_rank_until(row, ski_day) for row in rows if row.rank is not None]
    return {
        "schema": SCHEMA,
        "state": "on",
        "ski_day": ski_day.isoformat(),
        "computed_at": _time(now),
        "call": {
            "text": text,
            "credits": [_credit(x) for x in behind],
            "not_placed": [_source(x) for x in not_placed],
            "ours": _ours([*behind, *not_placed]),
            "remove_after": _time(min(ends, key=utc)) if ends else None,
        },
        "late": words.LATE,
        "failed_checks": failed,
        "places": [_place(row, ski_day, now) for row in rows],
    }


def _time(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def _credit(level: Level) -> dict:
    """The rating of the center, unchanged, with all that must stand beside it."""
    return {
        "center": level.center_name,
        "zone": level.zone,
        "band": level.band,
        "rating": level.rating,
        "danger": level.danger,
        "issued": _time(level.issued),
        "valid_from": _time(level.valid_from),
        "valid_to": _time(level.valid_to),
        "read_at": _time(level.read_at),
        "link": level.link,
    }


def _source(level: Level) -> dict:
    """Where a rating stands, without the rating: the place has no line that shows it."""
    return {k: v for k, v in _credit(level).items() if k not in ("rating", "danger")}


def _unique(levels: Iterable[Level]) -> list[Level]:
    """Compared and not hashed: a name that is a list has no hash."""
    found: list[Level] = []
    for level in levels:
        if level not in found:
            found.append(level)
    return found


def _shown(row: Row, now: datetime) -> list[Level]:
    """The sources of a High with no line. A line shows its High itself, with the credit."""
    if row.line:
        return []
    return [x for x in row.high_not_placed if danger.may_be_shown(x, now)]


def _not_placed(row: Row, now: datetime) -> dict | None:
    if not row.high_not_placed or row.line:
        return None
    only_guesses = all(x.is_guess is True for x in row.high_not_placed)
    return {
        "text": words.HIGH_POSSIBLE if only_guesses else words.HIGH_NOT_PLACED,
        "official_forecast": row.place.link,
        "sources": [_source(x) for x in _shown(row, now)],
        "not_out": row.not_out,
    }


def _until(row: Row) -> datetime:
    published = row.line.published
    return min(
        utc(published.read_at) + danger.LEVEL_MAX_AGE,
        min(utc(x.issued) for x in published.used) + danger.ISSUE_MAX_AGE,
        utc(published.valid_to),
    )


def _rank_until(row: Row, ski_day: date) -> datetime:
    return min(_until(row), row.weather_until, utc(danger.ski_hours(ski_day)[1]))


def _ours(levels: Sequence[Level]) -> str | None:
    """The sentence that keeps our result and the center apart."""
    return ours(x.center_name for x in levels)


def ours(centers: Iterable[str]) -> str | None:
    names = sorted(set(centers))
    if not names:
        return None
    return f"Our own result from published ratings. It is not a statement of {', '.join(names)}"


def _place(row: Row, ski_day: date, now: datetime) -> dict:
    line = row.line
    has_class = line is not None and line.terrain_class is not None
    is_known = has_class and row.slope_state == slope_above.STATE_KNOWN
    return {
        "id": row.place.id,
        "official_forecast": row.place.link,
        "where": row.where,
        "rank": row.rank,
        "line": _line(row, ski_day) if line else None,
        "not_placed": _not_placed(row, now),
        "incomplete": places_.is_incomplete(row.place),
        "high_may_apply": words.HIGH_MAY_APPLY if places_.is_incomplete(row.place) else None,
        # The words above are always there, so this says if a High is in force that may apply. It
        # is for the call alone, and the page does not show it.
        "high_is_possible": bool(row.high_may_apply),
        "sources_not_read": _sources_not_read(row.place),
        "reasons": [{"code": code, "text": words.REASONS[code]} for code in row.reasons],
        "cautions": [_caution(c) for c in row.cautions],
        "new_snow": _new_snow(row),
        # With no class nobody looked at the terrain, so the text would say too much.
        # Nor when the slope above is not known.
        "no_caution": words.NO_CAUTION if is_known and not row.cautions else None,
        "notes": list(words.PLACE_NOTES),
    }


def _sources_not_read(place: Place) -> dict:
    """The number, and the line for a place that counts as complete although it is over 0."""
    number = place.sources_not_read
    has_text = places_.is_proven(place) and type(number) is int and number > 0
    return {"count": number, "text": words.SOURCES_NOT_READ.format(number) if has_text else None}


def _bands_text(place: Place) -> str | None:
    """Only when all bands of each zone counted."""
    zones = {(t.zone, t.centers) for t in place.touches}
    every = {(*zone, band) for zone in zones for band in BANDS}
    found = {(t.zone, t.centers, t.band) for t in place.touches}
    return words.ALL_BANDS if zones and found == every else None


def _line(row: Row, ski_day: date) -> dict:
    line, published = row.line, row.line.published
    until = _until(row)
    rank_until = None if row.rank is None else _time(_rank_until(row, ski_day))
    conflicts: list[dict] = [
        {"kind": "published_danger", "zone": zone, "band": band, "danger": list(values)}
        for zone, band, values in published.conflicts
    ]
    if line.found.cells_differ:
        conflicts.append(
            {
                "kind": "terrain_versions",
                "cells_differ": line.found.cells_differ,
                "cells": line.found.cells,
            }
        )
    return {
        "published": {
            "danger": line.danger,
            "word": danger.WORDS[line.danger],
            "bands_text": _bands_text(row.place),
            "valid_from": _time(published.valid_from),
            "valid_to": _time(published.valid_to),
            "credits": [_credit(x) for x in published.used],
        },
        "terrain": _terrain(row),
        "ours": _ours(published.used),
        "conflicts": conflicts,
        "remove_after": _time(until),
        "remove_rank_after": rank_until,
    }


def _terrain(row: Row) -> dict:
    line = row.line
    if line.terrain_class is None:
        return {
            "class": None,
            "not_known": words.TERRAIN_NOT_KNOWN,
            "slope_above": None,
            "ours": None,
            "notes": [],
        }
    return {
        "class": terrain.NAMES[line.terrain_class],
        "not_known": None,
        "slope_above": _slope_above(row),
        "ours": _ours_terrain(line.published.used),
        "notes": list(words.CLASS_NOTES),
    }


def _slope_above(row: Row) -> dict:
    """The state, and the words that stand beside the class. A place can have the caution before
    the check has passed, from a runout of the terrain model. Then the caution is the notice."""
    caution = next((_notice(c.name) for c in row.cautions if c.code == "slope_above"), None)
    is_known = row.slope_state == slope_above.STATE_KNOWN
    return {
        "state": row.slope_state,
        "notice": caution or (None if is_known else words.SLOPE_NOT_KNOWN),
    }


def _notice(name: str) -> str:
    """The caution beside the class, and never without what it can not see."""
    return f"{name}. {words.SHORT_PARTS}"


def _ours_terrain(levels: Sequence[Level]) -> str:
    names = ", ".join(sorted({x.center_name for x in levels}))
    return f"Our own class from a terrain model. It is not a statement of {names}"


def weather_of(
    votes: Mapping[str, Iterable[Mapping]], at_least: Mapping[str, Iterable[Mapping]]
) -> dict[str, dict]:
    """The weather for Inputs, from the rows of place_votes.read and read_at_least. A place
    whose rows do not fit has no votes, and so its weather is not known."""

    def each(rows_of: Mapping[str, Iterable[Mapping]], make: Callable) -> dict[str, tuple]:
        found = {}
        for place, rows in rows_of.items():
            try:
                found[place] = tuple(make(**row) for row in rows)
            except TypeError:
                continue
        return found

    return {"votes": each(votes, Vote), "at_least": each(at_least, KnownSnow)}


def _new_snow(row: Row) -> dict:
    if row.new_snow is None:
        return dict(words.NEW_SNOW_NOT_KNOWN)
    return {
        "value": float(row.new_snow),
        "unit": "in",
        "text": words.NEW_SNOW,
        "counted": row.new_snow_counts
        and {"code": row.new_snow_counts, "text": words.NEW_SNOW_COUNTS[row.new_snow_counts]},
        "remove_after": row.weather_until.isoformat(),
    }


def _caution(caution: Caution) -> dict:
    return {
        "code": caution.code,
        "name": caution.name,
        "reason": caution.reason,
        "value": None if caution.value is None else float(caution.value),
        "limit": None if caution.limit is None else float(caution.limit),
        "unit": caution.unit,
        "source": caution.source,
        "sureness": caution.sureness,
        "votes": caution.votes,
        "ours": "Our own caution",
    }


# --- for the summary and the list of the page ----------------------------------
# No other module reaches past this one. This part only passes on what danger.py,
# words.py and forbidden_words.py say. It has no rule of its own.

HIGH_NOT_PLACED = words.HIGH_NOT_PLACED
NEW_SNOW_NOT_KNOWN = words.NEW_SNOW_NOT_KNOWN
NO_CALL_TODAY = words.NO_CALL_TODAY
NOT_READ = danger.NOT_READ
BAND_WORDS = words.BAND_WORDS
HIGH_POSSIBLE = words.HIGH_POSSIBLE
RANKED = words.RANKED
NO_RANK = words.NO_RANK
LATE = words.LATE
PLACE_NOTES = words.PLACE_NOTES
TERRAIN_NOT_KNOWN = words.TERRAIN_NOT_KNOWN
TERRAIN_CAUTIONS = check.TERRAIN_CAUTIONS
SLOPE_KNOWN = slope_above.STATE_KNOWN
# The codes of a reason.
TERRAIN_NO_DATA = places_.TERRAIN_NO_DATA
SLOPE_NOT_CHECKED = places_.SLOPE_NOT_CHECKED
PLACE_INCOMPLETE = places_.PLACE_INCOMPLETE
CHECK_FAILED = places_.CHECK_FAILED
RANK_HELD_BACK = places_.RANK_HELD_BACK
RANK_CHECK_FAILED = places_.RANK_CHECK_FAILED


@dataclass(frozen=True)
class Result:
    """What the finished answer of view() says about one place."""

    until: datetime | None  # a rating may show until then. None: no rating may show
    reasons: tuple[dict, ...]  # why no rating may show, each with code and text
    official_forecast: str | None
    not_placed: Mapping | None = None  # a High that may be there, with text and sources
    # The danger of the line, and the credits of the readings behind it. Not in the text
    # of the object, so that a log cannot show them.
    danger: int | None = field(default=None, repr=False)
    credits: tuple[Mapping, ...] = field(default=(), repr=False)
    # The words that must stand beside the danger when our class is missing.
    not_known: str | None = None
    # Our class, with all that must stand beside it. None when it is missing. Not in the text
    # of the object either.
    terrain: Mapping | None = field(default=None, repr=False)
    # For an incomplete place: the words that a High may apply there.
    high_may_apply: str | None = None
    # Beside the danger: the words on the sources that nobody read, and on the bands.
    sources_not_read: str | None = None
    bands_text: str | None = None
    # The call of this day is "No call for this day".
    no_call: bool = field(default=False, repr=False)

    @property
    def is_high(self) -> bool:
        return self.danger is not None and self.danger >= danger.HIGH


def fits(answer: Mapping | None, day: date) -> bool:
    """A finished answer of view() for this ski day."""
    return bool(answer) and answer["state"] == "on" and answer["ski_day"] == day.isoformat()


def result_of(answer: Mapping | None, place_id: str | None, day: date, now: datetime) -> Result:
    """The one spot that says if a rating of a place may show: only where the place
    has a line. When the line has no class, not_known has the words that go with the
    rating. With no answer, or one of another day or for another place, nothing may show."""
    rows = answer.get("places", ()) if answer else ()
    place = next((p for p in rows if p["id"] == place_id), {})
    is_for_day = fits(answer, day)
    line = place.get("line") if is_for_day else None
    until = None
    if line:
        end = datetime.fromisoformat(line["remove_after"])
        until = end if utc(end) > utc(now) else None
    # The reasons of another day say nothing about this one.
    reasons = tuple(place.get("reasons") or ()) if is_for_day and not until else ()
    if not until and not reasons:
        reasons = (reason(NOT_READ),)
    not_placed = place.get("not_placed") if is_for_day else None
    published = (line.get("published") or {}) if until else {}
    return Result(
        until,
        reasons,
        place.get("official_forecast"),
        not_placed,
        published.get("danger"),
        tuple(published.get("credits") or ()),
        (line.get("terrain") or {}).get("not_known") if until else None,
        _class_of(line.get("terrain"), place.get("reasons") or (), place.get("cautions") or ())
        if until
        else None,
        high_may_apply=place.get("high_may_apply") if is_for_day else None,
        sources_not_read=(place.get("sources_not_read") or {}).get("text") if until else None,
        bands_text=published.get("bands_text"),
        no_call=is_for_day and (answer.get("call") or {}).get("text") == words.NO_CALL_TODAY,
    )


def _class_of(
    land: Mapping | None, reasons: Sequence[Mapping], cautions: Sequence[Mapping]
) -> Mapping | None:
    """The class for the page, with the state of the slope above and why there is no rank. A
    state that is missing or unknown counts as not checked, and so does a "known" that the rest
    of the answer contradicts. With no notes, or without the words that the class is ours, it
    does not show."""
    if not land or not (land.get("class") and land.get("ours") and land.get("notes")):
        return None
    slope = land.get("slope_above")
    slope = slope if isinstance(slope, Mapping) else {}
    state, notice = slope.get("state"), slope.get("notice")
    texts = [r["text"] for r in reasons]
    codes = {r["code"] for r in reasons}
    if state == slope_above.STATE_KNOWN and places_.SLOPE_NOT_KNOWN in codes:
        state, notice = slope_above.STATE_NOT_KNOWN, words.SLOPE_NOT_KNOWN
    is_odd = state == slope_above.STATE_KNOWN and (
        places_.SLOPE_NOT_CHECKED in codes or notice == words.SLOPE_NOT_KNOWN
    )
    if is_odd or state not in slope_above.STATES:
        state, notice = slope_above.STATE_NOT_CHECKED, words.SLOPE_NOT_KNOWN
        texts.insert(0, words.REASONS[places_.SLOPE_NOT_CHECKED])
    is_known = state == slope_above.STATE_KNOWN
    # The caution is the stronger word, so it is the notice also when the answer has none.
    caution = next((_notice(c["name"]) for c in cautions if c["code"] == "slope_above"), None)
    notice = caution or notice or (None if is_known else words.SLOPE_NOT_KNOWN)
    no_rank = [x for x in dict.fromkeys(texts) if x != notice]
    if (no_rank or not is_known) and not any(x.startswith("No rank") for x in no_rank):
        no_rank.insert(0, words.NO_RANK_WORD)
    return {
        "class": land["class"],
        "text": f"{words.CLASS}: {land['class'].capitalize()}",
        "slope_above": {"state": state, "notice": notice},
        "no_rank": no_rank,
        "ours": land["ours"],
        "notes": list(land["notes"]),
    }


def reason(code: str) -> dict:
    return {"code": code, "text": words.REASONS[code]}


def results(
    setting: Settings, answer: Mapping | None, day: date, now: datetime
) -> dict[str, Result]:
    """What the answer says about each of its places. Empty while the settings are off."""
    ids = [p["id"] for p in answer.get("places", ())] if setting.on and answer else []
    return {i: result_of(answer, i, day, now) for i in ids}


def without_credit(result: Result) -> Result:
    """The place has a line, and its danger can not show with a complete credit. The
    place is then held back like one with no line, and a High keeps its warning."""
    high = {"text": words.HIGH_NOT_PLACED, "sources": []} if result.is_high else None
    return Result(None, (reason(danger.NO_CREDIT),), result.official_forecast, high)


def call_beside(answer: Mapping | None, day: date) -> str:
    """The call of the rules for this day, as it can stand beside a place with no line.
    The text over a ranked list is no text for a place that is not in the list."""
    text = (answer.get("call") or {}).get("text") if fits(answer, day) else None
    return words.NO_RANK if text == words.RANKED else text or words.NO_CALL_TODAY


@dataclass(frozen=True)
class Judged:
    """What the rules say about one reading. The danger is not in the text of the
    object, so that a log cannot show it."""

    apart: bool  # it says nothing about this ski day
    reason: str | None  # why it does not count. None: it counts
    text: str | None  # the fixed text of the reason
    may_be_high: bool = field(repr=False)
    may_be_shown: bool  # a reader can see the rating as it is, with its credit
    not_out: bool  # it is proven to end before the ski day starts
    until: datetime | None  # no reader may see it after this time


def judge(setting: Settings, level: Level, ski_day: date, now: datetime) -> Judged | None:
    """None while the settings are off. That is never the same as "it counts"."""
    if not setting.on:
        return None
    reason = danger.fault(level, ski_day, now)
    shown = danger.may_be_shown(level, now)
    ends = [utc(level.valid_to)] if shown else []
    if reason is None:
        ends.append(utc(level.read_at) + danger.LEVEL_MAX_AGE)
        ends.append(utc(level.issued) + danger.ISSUE_MAX_AGE)
    return Judged(
        apart=danger.is_apart(level, ski_day, now),
        reason=reason,
        text=None if reason is None else words.REASONS[reason],
        may_be_high=danger.may_be_high(level, ski_day, now),
        may_be_shown=shown,
        not_out=places_.ends_before_day(level, ski_day, now),
        until=min(ends, default=None),
    )


def number_of(rating: object) -> int | None:
    """The number of a published word, or None when it is not on the scale."""
    scale = {word.lower(): number for number, word in danger.WORDS.items()}
    scale["no rating"] = danger.NO_RATING
    return scale.get(rating.strip().lower()) if isinstance(rating, str) else None


def refused_words(text: str) -> list[str]:
    """The parts that a text on a backcountry place may not have."""
    return forbidden_words.refused_in_backcountry(text)
