"""Measure the model step by the exit check of phase 7 (Design Doc, section 9).

    python3 -m ski_planner.summary_eval [--blind FOLDER]

asks the model of the settings (docs/summary.md) about ten frozen cases:
one warm-up call that does not count, then one call for each case. It passes with
nine accepted answers, no missed conflict, and each answer in 30 seconds. The
last part of the exit check needs people: --blind writes both summaries of each
case with no label, and the key to a second file.

At an answer 429 the test stops at once. The result is then "limit_reached": the
model was not measured. Exit codes: 0 passed, 1 measured and not passed, 2 wrong
settings, 3 limit reached.

The cases are made up. No number in them is a forecast or a report.
"""

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path

from . import rules, summary
from . import summary_facts as sf
from . import summary_model as model
from . import summary_rules as sr
from .config import ConfigError

CASES = Path(__file__).with_name("summary_cases.json")
NEEDED = 9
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


def measure(
    cases: Sequence[Mapping], choose: Callable[[sr.World], model.Outcome]
) -> tuple[list[Row], dict[str, model.Outcome]]:
    rows, outcomes = [], {}
    for case in cases:
        got = outcomes[case["id"]] = choose(world(case))
        rows.append(Row(case["id"], got.refused, got.seconds))
        if got.refused == model.LIMIT_REACHED:
            break
    return rows, outcomes


def verdict(rows: Sequence[Row], limited: bool = False) -> dict:
    limited = limited or any(r.refused == model.LIMIT_REACHED for r in rows)
    accepted = sum(r.refused is None for r in rows)
    missed = sum(r.refused == "missed_conflict" for r in rows)
    slowest = max((r.seconds for r in rows), default=0.0)
    passed = (
        not limited
        and len(rows) >= 10
        and accepted >= NEEDED
        and missed == 0
        and slowest <= model.TIME_LIMIT_S
    )
    return {
        "result": "limit_reached" if limited else "passed" if passed else "not_passed",
        "cases": len(rows),
        "accepted": accepted,
        "missed_conflicts": missed,
        "slowest_seconds": round(slowest, 1),
        "refused": {r.case: r.refused for r in rows if r.refused},
        "passed": passed,
        "still_open": "Two of three blind readings prefer the model",
    }


def blind(cases: Sequence[Mapping], outcomes: Mapping[str, model.Outcome], folder: Path) -> None:
    """Two summaries for each accepted case, in an order that the text does not show."""
    text, key = ["# Which summary helps more to decide where to ski?", ""], {}
    for case in cases:
        got = outcomes[case["id"]]
        if got.refused:
            continue
        here = partial(summary.for_day, results(case), DAY, NOW)
        pair = [("rules", here()), ("model", here(choose=lambda _, got=got: got))]
        if hashlib.sha256(case["id"].encode()).digest()[0] % 2:
            pair.reverse()
        text += [f"## {case['id']}", ""]
        for letter, (who, made) in zip("AB", pair, strict=True):
            key.setdefault(case["id"], {})[letter] = who
            text += [f"{letter}:", "", *(f"- {i['text']}" for i in made["items"]), ""]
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
    cases = load()
    choose = partial(model.choose, s=s)
    warm_up = choose(world(cases[0]))
    limited = warm_up.refused == model.LIMIT_REACHED
    rows, outcomes = ([], {}) if limited else measure(cases, choose)
    result = verdict(rows, limited)
    found = {"model": s.model, "warm_up_seconds": round(warm_up.seconds, 1), **result}
    print(json.dumps(found, indent=2))
    if result["result"] == "limit_reached":
        return 3
    if args.blind:
        blind(cases, outcomes, args.blind)
    return 0 if found["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
