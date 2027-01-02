"""Hand-made inputs for the backcountry rules. Nothing here is real: the
centers, zones, places, levels and weather are invented.

    python3 tests/backcountry_sample.py    write the two sample files again
"""

import json
import sys
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if (ROOT / "ski_planner").is_dir():  # in the image the package is on the path
    sys.path.insert(0, str(ROOT))

from ski_planner import backcountry_page
from ski_planner.backcountry import slope_above
from ski_planner.backcountry.cautions import Vote, window
from ski_planner.backcountry.danger import WORDS, Level, Touch
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.backcountry.shared import BANDS
from ski_planner.backcountry.terrain import Terrain
from ski_planner.backcountry.view import Settings, view
from ski_planner.places import Center
from ski_planner.rules import CENTERS as WEATHER_CENTERS

DAY = date(2027, 1, 16)
NOW = datetime(2027, 1, 16, 4, 0, tzinfo=UTC)  # 20:00 on the evening before
# The tests and the sample need the rule for the slope above a place as it is after its check.
# The app never loads this file. Its own state is in test_slope_above.ItIsOff.
slope_above.CHECK = slope_above.PASSED

ON = Settings(avalanche_data=True, terrain_class=True)
SIZE = 11  # cells of 30 m: the place is in the middle, with the margin around it
LINK = "https://example.org/sample-forecast"

SAMPLE_ON = ROOT / "examples" / "backcountry-sample-on.json"
SAMPLE_OFF = ROOT / "examples" / "backcountry-sample-off.json"
SAMPLE_PAGE = ROOT / "examples" / "backcountry-sample-page.json"
CENTERS = {"sample-center": Center("sample-center", "Sample Avalanche Center", LINK)}
# Not in the order of the IDs, so that a list by name and one by ID differ.
NAMES = {
    "sample-a": "Sample Meadow",
    "sample-b": "Sample Bowl",
    "sample-c": "Sample Peak",
    "sample-d": "Sample Woods",
    "sample-e": "Sample Lake",
    "sample-f": "Sample Ridge",
    "sample-g": "Sample Creek",
}
NOTE = "SAMPLE DATA, made by hand. No center, place, level or weather here is real."


def level(zone: str, danger: int = 2, band: str = BANDS[0], **changes) -> Level:
    base = Level(
        center="sample-center",
        zone=zone,
        band=band,
        danger=danger,
        issued=NOW - timedelta(hours=2),
        valid_from=NOW - timedelta(hours=2),
        valid_to=NOW + timedelta(hours=22),
        read_at=NOW - timedelta(hours=1),
        center_name="Sample Avalanche Center",
        rating=WORDS.get(danger, "No rating") if type(danger) is int else "No rating",
        link=LINK,
        latest_now=NOW,
    )
    return replace(base, **changes)


def place(name: str, bands=BANDS[:1]) -> Place:
    touches = tuple(Touch("zone-" + name, band, ("sample-center",)) for band in bands)
    return Place(name, touches, LINK, bands_proven=True, sources_not_read=0)


def ground(v2: int = 1, v3: int = 1, slope: float = 10.0, runout: bool = False) -> Terrain:
    middle = range(SIZE // 2 - 1, SIZE // 2 + 2)
    return Terrain(
        cell_m=30.0,
        v2=[[v2] * SIZE for _ in range(SIZE)],
        v3=[[v3] * SIZE for _ in range(SIZE)],
        inside=[[r in middle and c in middle for c in range(SIZE)] for r in range(SIZE)],
        max_slope_deg=slope,
        runout_v2=False,
        runout_v3=runout,
        # As if the rule had passed its check. It has not (slope_above.CHECK).
        slope_above=slope_above.NO,
        slope_above_from_deg=slope_above.LIMIT_DEG,
        max_slope_way=slope_above.CAREFUL,
    )


def votes(**changes) -> tuple[Vote, ...]:
    calm = {
        "ski_day": DAY,
        "window": window(DAY),
        "run": changes.get("read_at", NOW) - timedelta(hours=7),
        "read_at": NOW - timedelta(hours=1),
        "snow_cm": 0.0,
        "corrected_snow_cm": 0.0,
        "water_mm": 0.0,
        "rain_mm": 0.0,
        "wind_kmh": 5.0,
        "coldest_c": -2.0,
    }
    return tuple(Vote(center, **{**calm, **changes}) for center in WEATHER_CENTERS)


def sample() -> tuple[list[Place], Inputs]:
    """Seven places: one of each case of the page."""
    names = ("a", "b", "c", "d", "e", "f", "g")
    places = [place("sample-" + n, BANDS if n == "b" else BANDS[:1]) for n in names]
    zone = "zone-sample-"
    levels = [
        level(zone + "a", 2),
        level(zone + "b", 2),
        level(zone + "b", 3, band=BANDS[1]),
        level(zone + "b", 3, band=BANDS[2]),
        level(zone + "c", 4),
        # d: the last read is seven hours old
        level(zone + "d", 1, read_at=NOW - timedelta(hours=7)),
        level(zone + "e", 2),
        level(zone + "f", 2),
        level(zone + "g", 1),
    ]
    snowy = {"snow_cm": 22.0, "corrected_snow_cm": 22.0, "water_mm": 22.0, "wind_kmh": 45.0}
    terrain = {
        "sample-a": ground(1, 2, 27.0),
        "sample-b": ground(2, 4, 38.0, runout=True),
        "sample-c": ground(3, 3, 41.0),
        "sample-d": ground(),
        "sample-e": ground(None, 2),  # e: a cell with no value
        "sample-f": ground(2, 2, 33.0),
        # g: an elevation is missing above the place
        "sample-g": replace(ground(), slope_above=slope_above.NOT_KNOWN),
    }
    weather = {"sample-" + n: votes() for n in names}
    weather["sample-b"] = votes(**snowy)
    weather["sample-f"] = votes()[:4]  # f: one vote did not come
    return places, Inputs(levels, terrain, weather, {"sample-a": 150, "sample-b": 120})


def documents() -> dict[Path, str]:
    places, inputs = sample()
    answer = view(ON, places, lambda: inputs, DAY, NOW)
    found = {
        SAMPLE_ON: answer,
        SAMPLE_OFF: view(Settings(), places, lambda: inputs, DAY, NOW),
        SAMPLE_PAGE: backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS),
    }
    return {
        path: json.dumps({"sample": NOTE, **body}, indent=2) + "\n" for path, body in found.items()
    }


if __name__ == "__main__":
    for path, text in documents().items():
        path.write_text(text)
