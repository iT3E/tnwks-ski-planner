"""Write the sample files of the summary, from examples/results.json.

    python3 tools/summary_samples.py

summary.json comes from the recorded answers of 2026-12-30. The backcountry one
is made up from start to end: no center, place, rating or number in it is real.
"""

import json
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if (ROOT / "ski_planner").is_dir():
    sys.path.insert(0, str(ROOT))

from ski_planner import summary
from ski_planner import summary_facts as sf
from ski_planner.backcountry.view import Settings
from ski_planner.places import Center

DAY = date(2027, 1, 14)
RUN_AT = datetime(2027, 1, 14, 2, 0, tzinfo=UTC)
PAGE = "https://example.org/forecast"
ON = Settings(avalanche_data=True, terrain_class=True)
CENTERS = {"example": Center("example", "Example Avalanche Center", PAGE)}


def answer(day: date, until: datetime, *places: str) -> dict:
    """The parts of an answer of backcountry.view that the summary reads, with a line
    for each of these places."""
    rows = [
        {
            "id": place,
            "official_forecast": PAGE,
            "line": {"remove_after": until.isoformat()},
            "reasons": [],
        }
        for place in places
    ]
    return {"state": "on", "ski_day": day.isoformat(), "places": rows}


def danger(place: str) -> sf.Fact:
    credit = sf.Credit(
        center="Example Avalanche Center",
        rating="Considerable",
        issued=datetime(2027, 1, 14, 1, 0, tzinfo=UTC),
        valid_from=datetime(2027, 1, 14, 2, 0, tzinfo=UTC),
        valid_to=datetime(2027, 1, 15, 2, 0, tzinfo=UTC),
        link=PAGE,
        read_at=RUN_AT,
    )
    return sf.Fact(
        kind=sf.DANGER,
        place_id=place,
        value=credit.rating,
        unit="",
        source="avalanche:example",
        link=PAGE,
        time=credit.issued,
        place_kind=sf.BACKCOUNTRY,
        detail={"zone": "Example Zone", "band": "above the trees"},
        credit=credit,
    )


def weather(place: str) -> list[sf.Fact]:
    def fact(kind, value, unit, **detail) -> sf.Fact:
        return sf.Fact(
            kind,
            place,
            value,
            unit,
            "median",
            "https://example.org/weather",
            RUN_AT,
            place_kind=sf.BACKCOUNTRY,
            detail=detail,
        )

    return [
        fact(sf.WIND, 46, "mph"),
        fact(
            sf.FORECAST,
            Decimal("9.0"),
            "in",
            low=Decimal("3.0"),
            high=Decimal("13.0"),
            low_center="ukmo",
            high_center="noaa",
            centers=5,
        ),
    ]


def make(results: dict) -> dict[str, dict]:
    names = {"p-1": "Example Place"}
    found = [danger("p-1"), *weather("p-1")]
    lines = answer(DAY, datetime(2027, 1, 14, 8, 0, tzinfo=UTC), "p-1")
    made = summary.build(found, names, DAY, RUN_AT, RUN_AT, ON, answer=lines, centers=CENTERS)
    return {
        "summary.json": {
            "sample": True,
            "note": "Sample data, from answers recorded on 2026-12-30. Not a forecast of today.",
            "days": summary.for_all_days(results, sf.run_time(results)),
        },
        "summary-backcountry.json": {
            "sample": True,
            "note": "Sample data, made up. The center, the place, the rating and the numbers "
            "do not exist.",
            "days": {DAY.isoformat(): made},
        },
    }


def main() -> None:
    folder = ROOT / "examples"
    results = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    for name, made in make(results).items():
        text = json.dumps(made, indent=1, ensure_ascii=False) + "\n"
        (folder / name).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
