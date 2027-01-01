"""Measure the model step by the exit check of phase 7 (Design Doc, section 9).

    python3 -m ski_planner.summary_eval [--blind FOLDER]

asks the model of the settings (docs/summary.md) about ten frozen cases:
one warm-up call that does not count, then one call for each case. It passes with
nine accepted answers, no missed conflict, and each answer in 30 seconds. The
last part of the exit check needs people: --blind writes both summaries of each
case with no label, and the key to a second file.

When the warm-up gets no answer of the model, it has one second try, but not after a
clear no of the gateway. When that fails too, nothing more is asked. The result is
"could_not_answer" for a call that was late or had no answer in it, which can be the
fault of the model, and "did_not_run" for all else, with the kind of the fault. At an
answer 429 the test stops at once, with "limit_reached". But a 429 right after a call
that was late or an error of the gateway is the gateway that rests after that failure, so
it has the word of that failure. In all of these the model was not measured to the end.
When the cases before the stop already rule a pass out, the result is "not_passed" all
the same. But when no case got an answer of the model, nobody saw a bad answer, so the
result has the word of the failed calls. Exit codes:
0 passed, 1 measured and not passed, 2 wrong settings, 3 limit reached, 4 did not run,
5 could not answer. summary_run.py does this for each model in one run.

The cases are made up. No number in them is a forecast or a report.
"""

import argparse
import json
import random
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from string import ascii_uppercase

from . import rules, summary
from . import summary_facts as sf
from . import summary_model as model
from . import summary_rules as sr
from .config import ConfigError

CASES = Path(__file__).with_name("summary_cases.json")
NEEDED = 9
OF = 10
# The codes of a call with no answer of the model. All other codes are about an answer.
NO_ANSWER = {"late", "no_answer", "other_model", "other_address", "fault", "nothing_to_select"}
# These two can be the fault of the model itself, so they never read as a missing model.
COULD_NOT = {"late", "no_answer"}
EXIT_CODES = {
    "passed": 0,
    "not_passed": 1,
    "limit_reached": 3,
    "did_not_run": 4,
    "could_not_answer": 5,
}
# Before the second try: the gateway rests for some seconds after a failed call.
REST_S = 30
DAY = date(2027, 1, 14)
RUN_AT = datetime(2027, 1, 13, 20, 0, tzinfo=UTC)
NOW = datetime(2027, 1, 13, 21, 0, tzinfo=UTC)
MORNING, MODEL_RUN = "2027-01-13T15:00:00Z", "2027-01-13T12:00:00Z"
BASE_M = 1000.0


def load() -> list[dict]:
    return json.loads(CASES.read_text(encoding="utf-8"))["cases"]


def _cm(value: float | None) -> float | None:
    return None if value is None else value * 2.54


def results(case: Mapping) -> dict:
    """The case as a results.json, so the test takes the same way as real data."""
    page = "https://example.org/"
    rows = []
    for place, votes in case["votes_in"].items():
        report = case.get("report_in", {}).get(place)
        fields = {}
        if report or place in case.get("none_open", ()):
            fields = {"time": MORNING, "read_at": MORNING}
            fields |= {
                f"new_{h}h_cm": _cm(v) for h, v in zip((24, 48, 72), report or (), strict=False)
            }
            fields["none_open"] = "lifts" if place in case.get("none_open", ()) else None
        station = case.get("station_in", {}).get(place)
        rows.append(
            {
                "id": place,
                "votes": {
                    c: None if v is None else {"cm": _cm(v), "url": page, "source_time": MODEL_RUN}
                    for c, v in zip(rules.CENTERS, votes, strict=True)
                },
                "wind_kmh": case.get("wind_mph", {}).get(place, 10) * 1.609344,
                "snow_line_m": case.get("snow_line_ft", {}).get(place, 1000) * 0.3048,
                "station": None
                if station is None
                else {"cm": _cm(station), "url": page, "time": MORNING},
                "report": {
                    "state": "read" if fields else "link_only",
                    "url": page,
                    "fields": fields,
                },
            }
        )
    return {
        "run_at": RUN_AT.isoformat(),
        "resorts": [
            {"id": p, "name": "Resort " + p[-1].upper(), "base_m": BASE_M, "url": page}
            for p in case["votes_in"]
        ],
        "days": [{"date": DAY.isoformat(), "resorts": rows}],
    }


def world(case: Mapping) -> sr.World:
    return sr.World(sf.usable(sf.from_results(results(case), DAY, NOW), DAY, NOW), DAY)


@dataclass(frozen=True)
class Row:
    case: str
    refused: str | None
    seconds: float


def failed(code: str | None) -> bool:
    """The call got no answer of the model. A wrong answer is no failed call."""
    return code is not None and (code.startswith("http_") or code in NO_ANSWER)


def rests(code: str | None) -> bool:
    """The gateway rests after this call, so a 429 right after it is no limit. An answer
    with nothing in it is no failure for the gateway, and it does not rest after one."""
    return (
        code is not None
        and code != model.LIMIT_REACHED
        and (code == "late" or code.startswith("http_"))
    )


def try_again(code: str | None) -> bool:
    """A second warm-up can help. A clear no of the gateway stays a no."""
    return code is not None and (
        code in COULD_NOT or code == "http_408" or code.startswith("http_5")
    )


def measure(
    cases: Sequence[Mapping],
    choose: Callable[[sr.World], model.Outcome],
    seen: Callable[[Row], None] = lambda row: None,
) -> tuple[list[Row], dict[str, model.Outcome]]:
    rows, outcomes = [], {}
    for case in cases:
        got = outcomes[case["id"]] = choose(world(case))
        rows.append(Row(case["id"], got.refused, got.seconds))
        seen(rows[-1])
        if got.refused == model.LIMIT_REACHED:
            break
    return rows, outcomes


def ruled_out(rows: Sequence[Row]) -> bool:
    """No answer to the cases that are left can still make a pass of these."""
    asked = [r for r in rows if r.refused != model.LIMIT_REACHED]
    return (
        sum(r.refused is not None for r in asked) > OF - NEEDED
        or any(r.refused == "missed_conflict" for r in asked)
        or any(r.seconds > model.TIME_LIMIT_S for r in asked)
    )


def verdict(rows: Sequence[Row], limited: bool = False, fault: str | None = None) -> dict:
    for before, row in zip([None, *rows], rows, strict=False):
        if row.refused == model.LIMIT_REACHED:
            if before and rests(before.refused):
                fault = before.refused
            else:
                limited = True
    accepted = sum(r.refused is None for r in rows)
    silent = [r.refused for r in rows if failed(r.refused) and r.refused != model.LIMIT_REACHED]
    answered = any(not failed(r.refused) for r in rows)
    missed = sum(r.refused == "missed_conflict" for r in rows)
    slowest = max((r.seconds for r in rows), default=0.0)
    passed = (
        not limited
        and not fault
        and len(rows) >= OF
        and accepted >= NEEDED
        and missed == 0
        and slowest <= model.TIME_LIMIT_S
    )
    result = "passed" if passed else "not_passed"
    if ruled_out(rows):
        # Measured far enough, whatever stopped it. With no answer at all it is no measure of
        # the model: then the word is the one of its calls, and never "passed".
        fault = None if answered else next((c for c in silent if c in COULD_NOT), silent[-1])
    if fault:
        result = "could_not_answer" if fault in COULD_NOT else "did_not_run"
    elif limited and not ruled_out(rows):
        result = "limit_reached"
    return {
        "result": result,
        "fault": fault,
        "cases": len(rows),
        "accepted": accepted,
        "missed_conflicts": missed,
        "no_answer": len(silent),
        "stopped_by_limit": limited,
        "slowest_seconds": round(slowest, 1),
        "refused": {r.case: r.refused for r in rows if r.refused},
        "passed": passed,
        "still_open": "Two of three blind readings prefer the model",
    }


def run(
    s: model.Settings,
    seen: Callable[[Row], None] = lambda row: None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[dict, dict[str, model.Outcome]]:
    """One model: the warm-up, then the cases. The warm-up counts only when it fails."""
    cases = load()
    choose = partial(model.choose, s=s)
    warm_up, tries, first = choose(world(cases[0])), 1, None
    if try_again(warm_up.refused):
        first = warm_up.refused
        sleep(REST_S)
        warm_up, tries = choose(world(cases[0])), 2
    limited = warm_up.refused == model.LIMIT_REACHED and not rests(first)
    fault = warm_up.refused if failed(warm_up.refused) and not limited else None
    if fault == model.LIMIT_REACHED:
        fault = first
    rows, outcomes = ([], {}) if limited or fault else measure(cases, choose, seen)
    result = verdict(rows, limited, fault)
    warm = {"warm_up_seconds": round(warm_up.seconds, 1), "warm_up_tries": tries}
    warm["warm_up_first_fault"] = first
    return {"model": s.model, **warm, **result}, outcomes


class NotWritten(Exception):
    """Whose text of a case could not be made, with the kind of each error. Never its own
    text, which can repeat an answer."""

    def __init__(self, faults: Mapping[str, str]):
        super().__init__(", ".join(f"{who}: {kind}" for who, kind in faults.items()))
        self.faults = dict(faults)


def whose(e: Exception) -> dict[str, str]:
    """Who failed, and the kind of the error. An error outside of one text has no name."""
    return e.faults if isinstance(e, NotWritten) else {"unknown": type(e).__name__}


def texts(
    case: Mapping,
    by: Mapping[str, Mapping[str, model.Outcome]],
    order: random.Random,
) -> list[tuple[str, list[str], list[str]]]:
    """A letter, who made it, and the sentences: the rules once, and each one of "by" with
    an accepted answer. Equal texts are one text with more than one maker, because a text
    that comes again would tell something about who made it. When one can not be made, the
    case has none, and NotWritten names each that failed."""
    here = partial(summary.for_day, results(case), DAY, NOW)
    write = {"rules": here}
    for who, outcomes in by.items():
        got = outcomes.get(case["id"])
        if got and not got.refused:
            write[who] = partial(here, choose=lambda _, got=got: got)
    if len(write) == 1:
        return []
    makers: dict[tuple[str, ...], list[str]] = {}
    faults: dict[str, str] = {}
    for who, one in write.items():
        try:
            makers.setdefault(tuple(i["text"] for i in one()["items"]), []).append(who)
        except Exception as e:
            faults[who] = type(e).__name__
    if faults:
        raise NotWritten(faults)  # with no "from": a trace would print the text of the error
    found = list(makers.items())
    order.shuffle(found)
    return [(a, who, list(said)) for a, (said, who) in zip(ascii_uppercase, found, strict=False)]


def blind(
    cases: Sequence[Mapping],
    outcomes: Mapping[str, model.Outcome],
    folder: Path,
    order: random.Random | None = None,
) -> None:
    """The summaries of each accepted case, in an order that is new in each run. A case whose
    texts can not be made has none, and the key says who failed."""
    order = order or random.SystemRandom()
    text, key = ["# Which summary helps more to decide where to ski?", ""], {}
    for case in cases:
        try:
            made = texts(case, {"model": outcomes}, order)
        except Exception as e:
            key[case["id"]] = {"failed-by": whose(e)}
            text += [f"## {case['id']}", "", "No text of this case could be made.", ""]
            continue
        for letter, who, sentences in made:
            if case["id"] not in key:
                text += [f"## {case['id']}", ""]
            key.setdefault(case["id"], {})[letter] = "+".join(who)
            text += [f"{letter}:", "", *(f"- {one}" for one in sentences), ""]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "readings.md").write_text("\n".join(text), encoding="utf-8")
    (folder / "key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blind", type=Path, metavar="FOLDER")
    args = parser.parse_args(argv)
    try:
        s = model.settings()
    except ConfigError as e:
        print(f"summary_eval: {e}", file=sys.stderr)
        return 2
    if s is None:
        print("summary_eval: SUMMARY_MODEL is not set", file=sys.stderr)
        return 2
    found, outcomes = run(s)
    print(json.dumps(found, indent=2))
    if args.blind and found["result"] in ("passed", "not_passed"):
        blind(load(), outcomes, args.blind)
    return EXIT_CODES[found["result"]]


if __name__ == "__main__":
    sys.exit(main())
