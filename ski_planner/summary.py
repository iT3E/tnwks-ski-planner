"""The summary of one day, as the page gets it. docs/summary.md has the shape.

    python3 -m ski_planner.summary results.json [--date 2026-12-31] [--now TIME]

prints the automatic summary of a file. It asks no model.
"""

import argparse
import json
import logging
import sys
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path

from ski_planner.backcountry.view import (
    HIGH_NOT_PLACED,
    NO_CALL_TODAY,
    Result,
    Settings,
    call_beside,
    fits,
    results,
    without_credit,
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
    MODEL: "Summary: a model selected the facts, and code wrote the text",
}
# The sentence gives the lowest and the highest center, not our middle.
NAMES_CENTERS = ("centers_agree", "centers_conflict")
TOO_OLD, NO_DAY, NOTHING = "forecasts_too_old", "no_such_day", "no_facts"
# avalanche_state of the results: is the avalanche part on, and does it have ratings?
OFF, OK, MISSING = "off", "ok", "missing"


@dataclass(frozen=True)
class Ratings:
    """Where the summary gets the avalanche part. It is off by default. "answer" makes
    the finished answer of backcountry.view for a ski day, at the time that it gets: with
    an older answer, a High that has ended since would end the whole summary."""

    setting: Settings = sf.OFF
    answer: Callable[[date, datetime], Mapping] | None = None
    names: Mapping[str, str] = field(default_factory=dict)  # of the backcountry places
    centers: Mapping[str, places_.Center] = field(default_factory=lambda: places_.AVALANCHE_CENTERS)

    def of(self, day: date, now: datetime) -> Mapping | None:
        """None while the settings are off: then nobody asks the rules."""
        return self.answer(day, now) if self.setting.on and self.answer else None


NO_RATINGS = Ratings()


def asked_once(ratings: Ratings) -> Ratings:
    """For one answer of the page: each ski day is asked one time, so that the summary and the
    list rest on the same finished answer, also when the rules fail."""
    if not (ratings.setting.on and ratings.answer):
        return ratings
    said: dict[tuple[date, datetime], tuple[Mapping | None, Exception | None]] = {}

    def answer(day: date, now: datetime) -> Mapping | None:
        if (day, now) not in said:
            try:
                said[day, now] = ratings.answer(day, now), None
            except Exception as e:  # noqa: BLE001  the next one to ask gets the same fault
                said[day, now] = None, e
        made, fault = said[day, now]
        if fault:
            raise fault
        return made

    return replace(ratings, answer=answer)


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


def _not_known(
    places: Collection[str], said: Mapping[str, Result], names: Mapping[str, str]
) -> str | None:
    """The words beside a rating of places with no terrain class, as on the page of the
    rules. With a High there and no rank at any place, the words say that there is no call."""
    without = [i for i in places if i in said and said[i].not_known]
    if not without:
        return None
    text = said[without[0]].not_known
    if len(without) < len(places):
        text += ": " + ", ".join(names.get(i, i) for i in without)
    if any(said[i].is_high and said[i].no_call for i in without):
        text += ". " + NO_CALL_TODAY
    return text


def _with_terrain(
    credit: dict, places: Collection[str], said: Mapping[str, Result], names: Mapping[str, str]
) -> dict:
    """The words for a missing class, the class of each place that has one, and how many sources
    of a place nobody read. Our class shows only here, beside a rating that the center
    published."""
    text = _not_known(places, said, names)
    with_class = [i for i in places if i in said and said[i].terrain]
    not_read = [
        {"place": i, "name": names.get(i, i), "text": said[i].sources_not_read}
        for i in places
        if i in said and said[i].sources_not_read
    ]
    classes = [{"place": i, "name": names.get(i, i), **said[i].terrain} for i in with_class]
    return {
        **credit,
        **({"terrain": text} if text else {}),
        **({"classes": classes} if classes else {}),
        **({"sources_not_read": not_read} if not_read else {}),
    }


def _row(
    item: sr.Item, world: sr.World, names: Mapping[str, str], said: Mapping[str, Result]
) -> dict | None:
    text = sr.write(item, world, names)
    found = world.get(item)
    avalanche = [f for f in found if sf.is_avalanche(f)]
    if text is None or any(f.credit is None for f in avalanche):
        return None
    places = list(dict.fromkeys(f.place_id for f in found if f.place_id))
    credit = _credit(avalanche[0].credit) if avalanche else None
    return {
        "kind": item.kind,
        "text": text,
        "conflict": sr.KINDS[item.kind].conflict
        or (item.kind == sf.DANGER and sr.differs(found, world)),
        "places": places,
        "fact_ids": list(item.ids),
        "sources": _sources(item, world),
        "credit": credit and _with_terrain(credit, places, said, names),
    }


def _ratings_not_shown(
    rows: list[dict], world: sr.World, names: Mapping[str, str], said: Mapping[str, Result]
) -> list[dict]:
    """Each published rating that no sentence shows, the highest danger first."""
    shown = {i for row in rows if row["kind"] == sf.DANGER for i in row["fact_ids"]}
    out = []
    for found in sr.ratings(world):
        rest = [f for f in found if f.id not in shown]
        if rest:
            credit = _credit(rest[0].credit)
            del credit["ours"]  # there is no sentence of ours
            places = list(dict.fromkeys(f.place_id for f in rest if f.place_id))
            row = {
                "places": places,
                "zone": rest[0].detail.get("zone"),
                "band": rest[0].detail.get("band"),
                "conflict": sr.differs(rest, world),
                "credit": _with_terrain(credit, places, said, names),
            }
            out.append(row)
    return out


def _not_out(high: Mapping | None, centers: Mapping[str, places_.Center]) -> tuple[bool, set]:
    """The rules prove that each High behind the row ends before the ski day, and the names
    of its centers. A center that is not in the fixed list has no credit here, so it proves
    nothing."""
    names = {x["center"] for x in high["sources"]} if high else set()
    known = names <= {c.name for c in centers.values()}
    return bool(high and names and known and high.get("not_out") is True), names


def _held(place_id: str, result: Result, centers: Mapping[str, places_.Center], call: str) -> dict:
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
    not_out, names = _not_out(high, centers)
    return {
        "places": [place_id],
        "zone": one["zone"] if one else None,
        "band": one["band"] if one else None,
        "may_be_high": bool(high),
        "not_out": not_out,
        "center": next(iter(names)) if not_out and len(names) == 1 else None,
        "text": high["text"] if high else result.high_may_apply,
        "call": NO_CALL_TODAY if high else call,
        "reasons": list(result.reasons),
        "official_forecast": result.official_forecast,
        "source": source,
    }


def _ratings_not_usable(
    left: list[sf.LeftOut],
    held: Mapping[str, Result],
    centers: Mapping[str, places_.Center],
    call: str,
) -> list[dict]:
    """Each rating that may not show, with the reasons, and those that may be High
    first. Then each place in held that no such rating names: it has no reading, and
    it must not go without a word. When the rules know of a possible High there, only a
    row with the warning names the place. The rating is in no field. Only one that may be High has its source, as on
    the page of the backcountry rules."""
    out = []
    for x in left:
        f, high = x.fact, x.judged.may_be_high
        center = sf.center_of(f, centers)
        source = None
        if high and x.judged.may_be_shown:
            source = {k: v for k, v in _credit(f.credit).items() if k not in RATING_WORDS}
        # The rating itself, and all that the rules know for its place.
        rules = held.get(f.place_id)
        not_out, names = _not_out(rules.not_placed if rules else None, centers)
        not_out = high and x.judged.not_out and not_out
        names = names | {f.credit.center} if not_out else set()
        row = {
            "places": [f.place_id] if f.place_id else [],
            "zone": f.detail.get("zone"),
            "band": f.detail.get("band"),
            "may_be_high": high,
            "not_out": not_out,
            "center": next(iter(names)) if len(names) == 1 else None,
            "text": HIGH_NOT_PLACED if high else None,
            "call": NO_CALL_TODAY if high else call,
            "reasons": list(x.reasons),
            "official_forecast": center.url if center else x.result.official_forecast,
            "source": source,
        }
        out.append(row)
    warned = {i for i, result in held.items() if result.not_placed}
    named = {p for r in out for p in r["places"] if r["may_be_high"] or p not in warned}
    out += [_held(i, result, centers, call) for i, result in held.items() if i not in named]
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
    run_at: datetime | None,
    now: datetime,
    setting: Settings = sf.OFF,
    answer: Mapping | None = None,
    centers: Mapping[str, places_.Center] = places_.AVALANCHE_CENTERS,
    choose: Callable[[sr.World], model.Outcome] | None = None,
    reason: str | None = None,
) -> dict:
    """The summary of any facts. Avalanche data is off by default: it needs both
    settings of the backcountry rules. answer is the finished answer of their view for
    the same day: a rating shows only where its place has a line there, and the ratings of
    that place come from the line. choose is the model step; None is off. With no run_at
    there is no weather, and reason says why."""
    said = results(setting, answer, day, now)
    found = sf.with_the_rules(found, said, day, now, setting, centers)
    found = [sf.with_the_name_of_the_center(f, centers) for f in found]
    good = sf.usable(found, day, now, setting, answer)
    # The summary never says less than the line of the rules.
    less = sf.less_than_the_line(good, said)
    good = [f for f in good if f.kind != sf.DANGER or f.place_id not in less]
    refused = sf.left_out(found, day, now, setting, answer)
    world = sr.World(good, day, [x.fact for x in refused if x.judged.may_be_high])
    too_old = run_at is None or now - run_at > sf.FORECAST_LIFE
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
            if all(_row(i, world, names, said) for i in outcome.items):
                items, made_by = chosen, MODEL
            else:
                log.warning("summary %s: fixed rules stand, word_check", day)
    rows = [row for i in items if (row := _row(i, world, names, said))]
    left = _ratings_not_shown(rows, world, names, said)
    held = {i: without_credit(r) if i in less else r for i, r in said.items()}
    held = {i: r for i, r in held.items() if not r.until}
    bad = _ratings_not_usable(refused, held, centers, call_beside(answer, day))
    # When a rating of the answer must go.
    ends = []
    for f in world.of(sf.DANGER):
        ends.append(sf.judged(f, day, now, setting).until)
        ends.append(sf.result_of(answer, f.place_id, day, now).until)
    ends += [x.judged.until for x in refused if x.judged.may_be_high and x.judged.may_be_shown]
    ends += [
        datetime.fromisoformat(source["valid_to"])
        for r in held.values()
        for source in (r.not_placed or {}).get("sources", ())
    ]
    # One that has ended since the answer was made must not hide the others.
    ends = [end for end in ends if end and end > now]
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
        reason = reason or (TOO_OLD if too_old else NOTHING)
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
    ratings: Ratings = NO_RATINGS,
) -> dict:
    """The summary of one day of results.json.

    places limits it to some resorts, for example the ones in the drive limits of
    a group. That list says something about the group, so the model never sees it:
    with places, the fixed rules select.

    The ratings do not wait for the weather: with no run time, or for a day that is not in
    the results, they and the places with no line are still there."""
    if places is not None and choose is not None:
        raise ValueError("the model step takes no list of places")
    run_at = sf.run_time(data)
    found = sf.from_results(data, day, now) if run_at else []
    reason = None if found else NO_DAY if run_at else TOO_OLD
    if reason and not ratings.setting.on:
        return _empty(day, run_at, reason)
    if places is not None:
        found = [f for f in found if f.place_id is None or f.place_id in places]
    names = {r["id"]: r["name"] for r in data["resorts"]} if found else {}
    return build(
        found,
        {**names, **ratings.names},
        day,
        run_at,
        now,
        ratings.setting,
        ratings.of(day, now),
        ratings.centers,
        choose,
        reason,
    )


def only_ratings(day: date, now: datetime, ratings: Ratings) -> dict:
    """The avalanche part alone, for a day whose summary has a fault. It has no sentence:
    each rating that counts is in ratings_not_shown."""
    answer = ratings.of(day, now)
    return build(
        [], ratings.names, day, None, now, ratings.setting, answer, ratings.centers, None, NOTHING
    )


def has_rating(made: Mapping) -> bool:
    """A published rating that a reader can see now."""
    return bool(made["ratings_not_shown"]) or any(i["credit"] for i in made["items"])


def for_page(
    data: Mapping, days: Iterable[str], now: datetime, ratings: Ratings = NO_RATINGS
) -> tuple[dict[str, dict | None], str]:
    """The summary of each day, or None, and avalanche_state. The forecasts matter more
    than the summary, so a fault in it does not stop the page. With the part on it is
    never silent: "ok" needs each day whole, and one rating that shows."""
    made: dict[str, dict | None] = {}
    whole = True
    for text in days:
        try:
            day = date.fromisoformat(text)
            said = ratings.of(day, now)
            part = replace(ratings, answer=lambda *_, said=said: said)
            made[text] = for_day(data, day, now, ratings=part)
            whole = whole and fits(said, day)
        except Exception as e:  # noqa: BLE001
            _log_fault("summary", e)
            whole = False
            made[text] = _half(data, text, now, ratings) if ratings.setting.on else None
    if not ratings.setting.on:
        return made, OFF
    return made, OK if whole and any(m and has_rating(m) for m in made.values()) else MISSING


def _log_fault(what: str, e: Exception) -> None:
    """Its class only: the text can hold words of a source, a level or a place."""
    log.warning("no %s: %s", what, type(e).__name__)


def _half(data: Mapping, text: str, now: datetime, ratings: Ratings) -> dict | None:
    """What is left after a fault: the ratings with no weather, or else the weather."""
    try:
        return only_ratings(date.fromisoformat(text), now, ratings)
    except Exception as e:  # noqa: BLE001
        _log_fault("avalanche ratings", e)
    try:
        return for_day(data, date.fromisoformat(text), now)
    except Exception as e:  # noqa: BLE001
        _log_fault("weather summary", e)
    return None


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
