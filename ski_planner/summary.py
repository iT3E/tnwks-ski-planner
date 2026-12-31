"""The summary of one day, as the page gets it. docs/summary.md has the shape.

    python3 -m ski_planner.summary results.json [--date 2026-12-31] [--now TIME]

prints the automatic summary of a file. It asks no model.
"""

import argparse
import json
import logging
import sys
from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path

from ski_planner.backcountry.view import (
    HIGH_NOT_PLACED,
    NO_CALL_TODAY,
    Result,
    Settings,
    held_places,
)

from . import places as places_
from . import skiday
from . import summary_facts as sf
from . import summary_model as model
from . import summary_rules as sr

log = logging.getLogger(__name__)

SCHEMA = 1
OUT_OF_DATE = "The ratings here are out of date. Read the official forecast"
# The parts of a credit that say the rating, or that belong to a sentence.
RATING_WORDS = ("rating", "line", "ours")
RULES, MODEL = "rules", "model"
LABEL = {
    RULES: "Automatic summary",
    MODEL: "Summary: a local model selected the facts, and code wrote the text",
}
# The sentence gives the lowest and the highest center, not our middle.
NAMES_CENTERS = ("centers_agree", "centers_conflict")
TOO_OLD, NO_DAY, NOTHING = "forecasts_too_old", "no_such_day", "no_facts"


def _iso(at: datetime | None) -> str | None:
    return None if at is None else at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _behind(fact: sf.Fact, kind: str, world: sr.World) -> list[sf.Fact]:
    """The facts to show for one fact, the ones that the sentence names first.
    The page shows only the first source before a tap."""
    votes = [world.by_id[i] for i in fact.of if i in world.by_id]
    if not votes:
        return [fact]
    if kind not in NAMES_CENTERS:
        return [fact, *votes]  # the sentence gives our computed value
    named = [fact.detail.get("low_center"), fact.detail.get("high_center")]
    return sorted(votes, key=lambda v: named.index(v.source) if v.source in named else len(named))


def _sources(item: sr.Item, world: sr.World) -> list[dict]:
    """Each link one time, and a computed value one time for each place."""
    out: dict[tuple, dict] = {}
    for fact in world.get(item):
        for f in _behind(fact, item.kind, world):
            name = f.credit.center if f.credit else sr.SOURCE.get(f.source, "Source")
            row = {
                "name": name,
                "place": f.place_id,
                "url": f.link,
                "time": _iso(f.time),
                "time_basis": f.time_basis,
            }
            out.setdefault((name, f.link, f.place_id if f.of else None), row)
    return list(out.values())


def _credit(c: sf.Credit) -> dict:
    return {
        "center": c.center,
        "rating": c.rating,
        "issued_at": _iso(c.issued),
        "valid_from": _iso(c.valid_from),
        "valid_to": _iso(c.valid_to),
        "read_at": _iso(c.read_at),
        "url": c.link,
        "line": f"Source: {c.center}. Published rating: {c.rating}. Issued {_when(c.issued)}. "
        f"Valid {_when(c.valid_from)} to {_when(c.valid_to)}.",
        "ours": f"This sentence is ours. {c.center} did not write or check it.",
    }


def _when(at: datetime) -> str:
    here = at.astimezone(skiday.MOUNTAIN_TIME)
    return f"{sr.clock(at)}, {here:%B} {here.day}"


def _row(item: sr.Item, world: sr.World, names: Mapping[str, str]) -> dict | None:
    text = sr.write(item, world, names)
    found = world.get(item)
    avalanche = [f for f in found if sf.is_avalanche(f)]
    if text is None or any(f.credit is None for f in avalanche):
        return None
    return {
        "kind": item.kind,
        "text": text,
        "conflict": sr.KINDS[item.kind].conflict
        or (item.kind == sf.DANGER and sr.differs(found, world)),
        "places": list(dict.fromkeys(f.place_id for f in found if f.place_id)),
        "fact_ids": list(item.ids),
        "sources": _sources(item, world),
        "credit": _credit(avalanche[0].credit) if avalanche else None,
    }


def _ratings_not_shown(rows: list[dict], world: sr.World) -> list[dict]:
    """Each published rating that no sentence shows, the highest danger first."""
    shown = {i for row in rows if row["kind"] == sf.DANGER for i in row["fact_ids"]}
    out = []
    for found in sr.ratings(world):
        rest = [f for f in found if f.id not in shown]
        if rest:
            credit = _credit(rest[0].credit)
            del credit["ours"]  # there is no sentence of ours
            row = {
                "places": list(dict.fromkeys(f.place_id for f in rest if f.place_id)),
                "zone": rest[0].detail.get("zone"),
                "band": rest[0].detail.get("band"),
                "conflict": sr.differs(rest, world),
                "credit": credit,
            }
            out.append(row)
    return out


def _held(place_id: str, result: Result, centers: Mapping[str, places_.Center]) -> dict:
    """The row of a place with no line and no reading in the facts. The rules can still
    know of a High there."""
    high = result.not_placed
    # Two sources do not fit in one row. The link to the official forecast stays.
    one = high["sources"][0] if high and len(high["sources"]) == 1 else None
    if one and one["center"] not in {c.name for c in centers.values()}:
        one = None
    source = one and {
        "center": one["center"],
        "issued_at": one["issued"],
        "valid_from": one["valid_from"],
        "valid_to": one["valid_to"],
        "read_at": one["read_at"],
        "url": one["link"],
    }
    return {
        "places": [place_id],
        "zone": one["zone"] if one else None,
        "band": one["band"] if one else None,
        "may_be_high": bool(high),
        "text": high["text"] if high else None,
        "call": NO_CALL_TODAY,
        "reasons": list(result.reasons),
        "official_forecast": result.official_forecast,
        "source": source,
    }


def _ratings_not_usable(
    left: list[sf.LeftOut], held: Mapping[str, Result], centers: Mapping[str, places_.Center]
) -> list[dict]:
    """Each rating that may not show, with the reasons, and those that may be High
    first. Then each place in held that no such rating names: it has no reading, and
    it must not go without a word. The rating is in no field. Only one that may be High has its source, as on
    the page of the backcountry rules."""
    out = []
    for x in left:
        f, high = x.fact, x.judged.may_be_high
        center = sf.center_of(f, centers)
        source = None
        if high and x.judged.may_be_shown:
            source = {k: v for k, v in _credit(f.credit).items() if k not in RATING_WORDS}
        row = {
            "places": [f.place_id] if f.place_id else [],
            "zone": f.detail.get("zone"),
            "band": f.detail.get("band"),
            "may_be_high": high,
            "text": HIGH_NOT_PLACED if high else None,
            "call": NO_CALL_TODAY,
            "reasons": list(x.reasons),
            "official_forecast": center.url if center else x.result.official_forecast,
            "source": source,
        }
        out.append(row)
    named = {p for r in out for p in r["places"]}
    out += [_held(i, result, centers) for i, result in held.items() if i not in named]
    return sorted(
        out,
        key=lambda r: (
            not r["may_be_high"],
            *(str(r[k] or "") for k in ("places", "zone", "band")),
        ),
    )


def _after_good_until(rows: list[dict], left: list[dict], bad: list[dict]) -> dict | None:
    """What the page shows in place of the ratings when their time is over."""
    links = [r["credit"]["url"] for r in (*rows, *left) if r["credit"]]
    links += [r["official_forecast"] for r in bad if r["official_forecast"]]
    if not (bad or links):
        return None
    return {"text": OUT_OF_DATE, "official_forecasts": list(dict.fromkeys(links))}


def _good_until(rows: list[dict], world: sr.World, run_at: datetime) -> datetime:
    """The first moment when a fact of the summary is too old to show."""
    ends = [run_at + sf.FORECAST_LIFE]
    for f in (world.by_id[i] for row in rows for i in row["fact_ids"]):
        if f.time and (f.kind in sf.REPORTED.values() or f.kind == sf.NONE_OPEN):
            ends.append(f.time + sf.REPORT_LIFE)
    return min(ends)


def _empty(day: date, run_at: datetime | None, reason: str) -> dict:
    return {
        "schema": SCHEMA,
        "date": day.isoformat(),
        "run_at": _iso(run_at),
        "made_by": RULES,
        "label": LABEL[RULES],
        "version": sr.SUMMARY_VERSION,
        "good_until": None,
        "reason": reason,
        "items": [],
        "more_conflicts": 0,
        "places_not_shown": [],
        "ratings_not_shown": [],
        "ratings_not_usable": [],
        "after_good_until": None,
    }


def build(
    found: Iterable[sf.Fact],
    names: Mapping[str, str],
    day: date,
    run_at: datetime,
    now: datetime,
    setting: Settings = sf.OFF,
    answer: Mapping | None = None,
    centers: Mapping[str, places_.Center] = places_.AVALANCHE_CENTERS,
    choose: Callable[[sr.World], model.Outcome] | None = None,
) -> dict:
    """The summary of any facts. Avalanche data is off by default: it needs both
    settings of the backcountry rules. answer is the finished answer of their view for
    the same day: a rating shows only where its place has a line there. choose is the
    model step; None is off."""
    found = [sf.with_the_name_of_the_center(f, centers) for f in found]
    good = sf.usable(found, day, now, setting, answer)
    refused = sf.left_out(found, day, now, setting, answer)
    world = sr.World(good, day, [x.fact for x in refused if x.judged.may_be_high])
    too_old = now - run_at > sf.FORECAST_LIFE
    # Old weather makes no sentence. The ratings have their own times.
    items, made_by = [] if too_old else sr.select(world), RULES
    if choose is not None and items:
        outcome = choose(world)
        if outcome.refused:
            log.warning("summary %s: fixed rules stand, %s", day, outcome.refused)
        else:
            log.info("summary %s: the model selected, %.1f s", day, outcome.seconds)
            pinned = [i for i in items if i.kind == "published_danger"]
            chosen = [*pinned, *outcome.items]
            # The word check is the last one, and it refuses all of the answer.
            if all(_row(i, world, names) for i in outcome.items):
                items, made_by = chosen, MODEL
            else:
                log.warning("summary %s: fixed rules stand, word_check", day)
    rows = [row for i in items if (row := _row(i, world, names))]
    left = _ratings_not_shown(rows, world)
    held = held_places(setting, answer, day, now)
    bad = _ratings_not_usable(refused, held, centers)
    # When a rating of the answer must go.
    ends = []
    for f in world.of(sf.DANGER):
        ends.append(sf.judged(f, day, now, setting).until)
        ends.append(sf.result_of(answer, f.place_id, day, now).until)
    ends += [x.judged.until for x in refused if x.judged.may_be_high and x.judged.may_be_shown]
    ends += [datetime.fromisoformat(r["source"]["valid_to"]) for r in bad if r["source"]]
    unnamed = {
        # The page must name these. A summary never drops a rating in silence.
        "places_not_shown": sorted({p for r in (*left, *bad) for p in r["places"]}),
        "ratings_not_shown": left,
        "ratings_not_usable": bad,
        "after_good_until": _after_good_until(rows, left, bad),
    }
    if not rows:
        if bad and not too_old:
            ends.append(run_at + sf.FORECAST_LIFE)
        until = _iso(min(ends)) if ends else None
        reason = TOO_OLD if too_old else NOTHING
        return {**_empty(day, run_at, reason), "good_until": until, **unnamed}
    shown = {(r["kind"], tuple(r["fact_ids"])) for r in rows}
    return {
        **_empty(day, run_at, ""),
        "made_by": made_by,
        "label": LABEL[made_by],
        "good_until": _iso(min([_good_until(rows, world, run_at), *ends])),
        "reason": None,
        "items": rows,
        "more_conflicts": sum((i.kind, i.ids) not in shown for i in sr.conflicts(world)),
        **unnamed,
    }


def for_day(
    data: Mapping,
    day: date,
    now: datetime,
    places: Collection[str] | None = None,
    choose: Callable[[sr.World], model.Outcome] | None = None,
) -> dict:
    """The summary of one day of results.json.

    places limits it to some resorts, for example the ones in the drive limits of
    a group. That list says something about the group, so the model never sees it:
    with places, the fixed rules select."""
    if places is not None and choose is not None:
        raise ValueError("the model step takes no list of places")
    run_at = sf.run_time(data)
    if run_at is None:
        return _empty(day, None, TOO_OLD)
    found = sf.from_results(data, day, now)
    if not found:
        return _empty(day, run_at, NO_DAY)
    if places is not None:
        found = [f for f in found if f.place_id is None or f.place_id in places]
    names = {r["id"]: r["name"] for r in data["resorts"]}
    return build(found, names, day, run_at, now, choose=choose)


def for_all_days(data: Mapping, now: datetime) -> dict[str, dict]:
    days = [d["date"] for d in data["days"]]
    return {d: for_day(data, date.fromisoformat(d), now) for d in days}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--date", type=date.fromisoformat, help="one day, else each day")
    parser.add_argument("--now", type=datetime.fromisoformat, help="else the time of the file")
    args = parser.parse_args(argv)
    data = json.loads(args.file.read_text(encoding="utf-8"))
    now = args.now or sf.run_time(data)
    if now is None or now.tzinfo is None:
        parser.error("no time with a zone")
    out = for_day(data, args.date, now) if args.date else for_all_days(data, now)
    json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
