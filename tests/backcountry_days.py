"""Writes ski_planner/web/backcountry_sample.json.

    python3 tests/backcountry_days.py

Everything that goes in is invented: places, areas, towns, routes, weather and ratings. The
avalanche part of each day then comes out of our own rules. The places have the fields of
docs/backcountry-page.md, and their points lie in the open sea, where nobody skis.
"""

import json
import math
import sys
from dataclasses import replace
from datetime import timedelta
from statistics import median

import backcountry_sample as make
from backcountry_sample import BANDS, CENTERS, DAY, LINK, NOW, ON

from ski_planner import backcountry_check, backcountry_page
from ski_planner.backcountry import slope_above
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.backcountry.view import view
from ski_planner.web import backcountry_sample as served

SEA = (45.0, -150.0)  # the corner from which all points are counted, in miles
MODERATE, CONSIDERABLE, HIGH, EXTREME = (1, 2, 2), (2, 3, 3), (3, 4, 4), (4, 5, 5)
LOW, NO_RATING = (1, 1, 1), (0, 0, 0)
CLEAR = make.ground(2, 2, 33.0)
SIMPLE = make.ground()
NOT_ABOVE = replace(make.ground(), slope_above=slope_above.NOT_KNOWN)
NO_CLASS = make.ground(None, 2)
COMPLEX = make.ground(3, 3, 41.0)

# ID: area, miles east and north, height in ft, share of the storm, share of the wind, ground
PLACES = {
    "meadow": ("Sample Crest", 58, 46, 5200, 1.0, 1.0, CLEAR),
    "bowl": ("Sample Crest", 67, 41, 6400, 1.0, 1.1, CLEAR),
    "creek": ("Sample Crest", 61, 36, 4100, 0.8, 0.5, NOT_ABOVE),
    "lake": ("Sample Pass", 70, 10, 4700, 0.9, 0.9, NO_CLASS),
    "woods": ("Sample Pass", 63, 4, 3600, 0.7, 0.5, SIMPLE),
    "peak": ("Sample Volcano", 50, -27, 8200, 1.1, 1.3, COMPLEX),
    "glacier": ("Sample Volcano", 58, -22, 7600, 1.1, 1.3, NO_CLASS),
    "ridge": ("Sample Hills", 27, 30, 3900, 0.6, 1.0, NO_CLASS),
    "glade": ("Sample Hills", 33, 23, 3300, 0.6, 0.5, SIMPLE),
    "hut": ("Sample Hills", 25, 20, 3500, 0.6, 0.6, SIMPLE),
    "saddle": ("Sample Plateau", 96, -12, 5900, 0.7, 1.0, CLEAR),
}
NAMES = {i: "Sample " + i.capitalize() for i in PLACES}
ZONES = {i: f"{name} Zone" for i, name in NAMES.items()}
INCOMPLETE = {"ridge"}  # its drawn area has gaps
NOT_READ = {"meadow": 2, "lake": 1, "peak": 3}
TOWNS = {
    "city": ("Sample City", 0, 0),
    "town": ("Sample Town", 30, -48),
    "harbor": ("Sample Harbor", 2, 50),
}

# ID of the place: name, climb in ft, miles up, class in the notes, minutes more than the nearest
ROUTES = {
    "meadow": [
        ("Lower meadow", 1400, 2.4, "challenging", 0),
        ("Upper meadow", 2300, 3.6, "challenging", 15),
        ("Meadow to the crest", 3200, 4.8, "complex", 15),
    ],
    "bowl": [
        ("Bowl by the south rib", 3300, 3.9, "complex", 0),
        ("Bowl shoulder", 2600, 3.1, "challenging", 0),
    ],
    "creek": [("Creek trail", 700, 2.9, "simple", 0)],
    "lake": [("Lake tour", 1450, 2.7, "challenging", 0), ("Far shore", 1900, 4.1, None, 10)],
    "woods": [("Woods road", 900, 3.0, "simple", 0), ("Woods knoll", 1250, 2.2, "simple", 0)],
    "peak": [
        ("South side of the peak", 4800, 4.4, "complex", 0),
        ("Peak to the saddle hut", 3100, 3.0, "complex", 0),
    ],
    "glacier": [("Glacier camp", 5400, 5.9, "complex", 0)],
    "ridge": [("Long ridge", 3400, 5.2, "challenging", 0)],
    "glade": [
        ("Glade laps", 1200, 1.4, "simple", 0),
        ("Glade and back by the road", 800, 3.3, "simple", 0),
    ],
    "hut": [
        ("Hut road", 1100, 3.8, "simple", 0),
        ("Hut to the hill behind", 1700, 4.5, "simple", 0),
    ],
    "saddle": [("Saddle from the east", None, 3.7, "challenging", 0)],
}
NOTES = {
    "simple": {
        "good_for": "A first tour, or a short day with low trees",
        "hazards": ["A short bank above the last turn can slide"],
        "turn_around": "Where the trees end",
        "steepest": "18 degrees",
        "aspects": ["N", "NE"],
        "season": "December to March",
        "source_confidence": "high",
    },
    "challenging": {
        "good_for": "People who know how to read a slope",
        "hazards": ["Wind slab under the ridge", "A gully below the way up"],
        "turn_around": "At the last flat spot before the open slope",
        "steepest": "33 degrees for 300 ft",
        "aspects": ["E", "SE", "S"],
        "season": "January to April",
        "source_confidence": "medium",
    },
    "complex": {
        "good_for": "A long day in spring with firm snow",
        "hazards": [
            "Steep open slopes on both sides",
            "Cornices on the ridge",
            "No easy way around",
        ],
        "turn_around": "At the bench, by 11 AM",
        "steepest": "41 degrees near the top",
        "aspects": ["S", "SW"],
        "season": "March to June",
        "source_confidence": "low",
    },
}
CLASS_TEXT = "{} terrain (our reading of the sources, not checked)"

# New snow per date in inches at the wettest forecast: two dates before the first day, then five.
STORM = (3.2, 2.9, 2.6, 1.7, 0.6, 0.2, 0.0)
WIND = (28.0, 25.0, 14.0, 12.0, 8.0)  # mph
WARM = (28, 26, 33, 44, 30)  # F at 5,000 ft
SHARES = {"ecmwf": 0.82, "noaa": 1.0, "canada": 0.71, "dwd": 0.9, "ukmo": 0.77}
PAST_SNOW = (0, 0, 1.2, 4.8, 2.1, 0, 0, 0, 0.6, 3.3, 7.4, 2.2, 0.4, 0, 0, 0, None, 1.9, 5.6, 0.8, 0)
PAST_WARM = (31, 34, 30, 25, 22, 24, 29, 35, 33, 28, 24, 21, 23, 27, 36, 38, None, 30, 26, 27, 31)
PAST_GUST = (12, 18, 30, 41, 35, 15, 10, 14, 22, 33, 47, 38, 20, 11, 9, 16, None, 28, 44, 26, 13)


def snow_in(i, number, share=1.0) -> float:
    """New snow of one date. 0 is two dates before the first ski day."""
    return round(STORM[number] * PLACES[i][4] * share, 1)


def three_days(i, number, share=1.0) -> float:
    return round(sum(snow_in(i, n, share) for n in range(number, number + 3)), 1)


def votes_of(i, number):
    """The weather for the cautions agrees with the one on the Weather tab."""
    cm = round(three_days(i, number) * 2.54, 1)
    wind = WIND[number] * PLACES[i][5] * 1.609
    return make.votes(snow_cm=cm, corrected_snow_cm=cm, water_mm=cm, wind_kmh=round(wind, 1))


def lists_of(number, ratings, more=()) -> dict:
    """Runs the rules and the second check for one day, and stops on any fault."""
    places = [
        Place(i, (), LINK, forecast="published", sources_not_read=0, incomplete=True)
        if i in INCOMPLETE
        else Place(
            i,
            tuple(Touch(ZONES[i], band, ("sample-center",)) for band in BANDS),
            LINK,
            bands_proven=True,
            sources_not_read=NOT_READ.get(i, 0),
        )
        for i in PLACES
    ]
    levels = [
        make.level(ZONES[i], danger, band)
        for i, numbers in ratings.items()
        for band, danger in zip(BANDS, numbers, strict=True)
    ]
    inputs = Inputs(
        [*levels, *more],
        {i: p[6] for i, p in PLACES.items()},
        {i: votes_of(i, number) for i in PLACES},
        longest_drive_min={i: float(max(drives("city")[i].values())) for i in PLACES},
    )
    answer = view(ON, places, lambda: inputs, DAY, NOW)
    part = backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS)
    faults = backcountry_check.faults(part, answer, DAY, NOW, NAMES, CENTERS)
    if faults or answer["failed_checks"]:
        raise SystemExit(f"fault in the rules: {faults}, {answer['failed_checks']}")
    return finished(part, {p["id"]: p for p in answer["places"]}, number)


def finished(part, rows, number) -> dict:
    """Adds the fields that the rules have and the page lists do not have yet."""
    items = [x for key in ("ranked", "high_or_extreme", "not_ranked") for x in part[key]]
    end = (NOW + timedelta(hours=22)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for item in items:
        row = rows[item["place"]]
        for key in ("incomplete", "high_may_apply", "sources_not_read"):
            item[key] = row[key]
        if item["published"]:
            item["published"]["bands_text"] = row["line"]["published"]["bands_text"]
        # Here all values last to the evening of the day. Live ones end with the age of the read.
        for key in ("remove_after", "remove_rank_after"):
            item[key] = item[key] and end
        if item["new_snow"]["remove_after"]:
            item["new_snow"]["remove_after"] = end
    part["good_until"] = end
    return served.moved(part, timedelta(days=number))


def days() -> list[dict]:
    usual = {
        "meadow": CONSIDERABLE,
        "bowl": CONSIDERABLE,
        "creek": MODERATE,
        "lake": MODERATE,
        "woods": NO_RATING,
        "peak": CONSIDERABLE,
        "glacier": CONSIDERABLE,
        "glade": MODERATE,
        "hut": MODERATE,
        "saddle": MODERATE,
    }
    top = {"peak": EXTREME, "glacier": EXTREME, "bowl": EXTREME}
    calm = {"creek": LOW, "woods": LOW, "glade": LOW, "hut": LOW}
    new_name = make.level(ZONES["meadow"], 4, band="a band with a new name")
    return [
        lists_of(0, usual),
        lists_of(1, usual | {"woods": MODERATE, "peak": HIGH, "glacier": HIGH}),
        lists_of(2, usual, more=[new_name]),
        lists_of(3, {i: HIGH for i in usual} | top),
        lists_of(4, {i: MODERATE for i in usual} | calm),
    ]


def point(east, north) -> dict:
    lat, lon = SEA
    return {
        "lat": round(lat + north / 69.0, 4),
        "lon": round(lon + east / (69.17 * math.cos(math.radians(lat))), 4),
    }


def drives(town) -> dict:
    """Minutes to the start of each route, for one town."""
    _, x, y = TOWNS[town]
    found = {}
    for i, (_, east, north, *_rest) in PLACES.items():
        base = 20 + round(math.hypot(east - x, north - y) * 1.62 / 5) * 5
        found[i] = {route_id(i, n): base + r[4] for n, r in enumerate(ROUTES[i])}
    return found


def route_id(i, number) -> str:
    return f"{i}-{number + 1}"


def route(i, number) -> dict:
    name, climb, up, kind, _ = ROUTES[i][number]
    _, east, north, height, *_rest = PLACES[i]
    notes = NOTES[kind or "challenging"]
    return {
        "id": route_id(i, number),
        "name": name,
        "trailhead": {"name": f"{NAMES[i]} parking", **point(east, north), "stand_in": None},
        "winter_access": {
            "plowed": None if kind is None else True,
            "text": None if kind is None else "Plowed to the parking. Chains can be needed.",
            "closures": [],
            "parking": None,
        },
        "aspects": notes["aspects"],
        "hazards": notes["hazards"],
        "distance": f"{2 * up:.1f} miles out and back",
        "gain": f"about {climb:,} ft" if climb else None,
        "high_point": f"{height:,} ft",
        "season": notes["season"],
        "steepest": notes["steepest"],
        "turn_around": notes["turn_around"],
        "sources_disagree": ["One says 30 degrees, another one 33"]
        if kind == "challenging"
        else [],
        "source_confidence": notes["source_confidence"],
        "sources": [
            {
                "title": "Sample trip report",
                "url": "https://example.org/sample-report",
                "read_on": "2027-01-10",
                "published": None,
                "opened": True,
            },
            {
                "title": "Sample guide page",
                "url": "https://example.org/sample-guide",
                "read_on": "2027-01-10",
                "published": None,
                "opened": kind != "complex",
            },
        ],
        "climb": climb and {"ft": climb, "from": "measured"},
        "miles_up": up,
        "terrain_class": kind
        and {"class": kind, "from": "our_reading", "text": CLASS_TEXT.format(kind.capitalize())},
        "good_for": notes["good_for"],
        "sources_not_opened": 1 if kind == "complex" else 0,
    }


def five_days(i) -> list[dict]:
    _, _, _, height, _, wind, _ = PLACES[i]
    found = []
    for n in range(5):
        fresh = [three_days(i, n, share) for c, share in SHARES.items() if (c, n) != ("canada", 4)]
        high = WARM[n] - round((height - 5000) / 290)
        found.append(
            {
                "date": (DAY + timedelta(days=n)).isoformat(),
                "fresh_snow_in": {
                    "median": round(median(fresh), 1),
                    "low": min(fresh),
                    "high": max(fresh),
                    "centers": len(fresh),
                },
                "forecasts": {
                    c: None
                    if (c, n) == ("canada", 4)
                    else {
                        "snow_in": snow_in(i, n + 2, share),
                        "high_f": high + k - 2,
                        "low_f": high - 9 - k,
                        "gust_mph": round(WIND[n] * wind * (1.38 - 0.05 * k)),
                        "model": "sample model",
                    }
                    for k, (c, share) in enumerate(SHARES.items())
                },
            }
        )
    return found


def past(i) -> dict:
    """Ends two dates before the first ski day, so that no day of it is still to come."""
    share, wind = PLACES[i][4:6]
    known = zip(PAST_SNOW, PAST_WARM, PAST_GUST, strict=True)
    return {
        "read_at": make.NOW.isoformat(),
        "model": "sample model",
        "days": [
            {
                "date": (DAY - timedelta(days=22 - n)).isoformat(),
                "snow_in": None if snow is None else round(snow * share, 1),
                "high_f": warm,
                "gust_mph": None if gust is None else round(gust * wind),
            }
            for n, (snow, warm, gust) in enumerate(known)
        ],
    }


def sample() -> dict:
    return {
        "note": make.NOTE,
        "days": days(),
        "places": [
            {
                "id": i,
                "name": NAMES[i],
                "area": PLACES[i][0],
                "height_ft": PLACES[i][3],
                "five_days": five_days(i),
                "past": past(i),
                "routes": [route(i, n) for n in range(len(ROUTES[i]))],
            }
            for i in PLACES
        ],
        "starts": [{"id": i, "name": t[0], **point(*t[1:])} for i, t in TOWNS.items()],
        "drives": {town: drives(town) for town in TOWNS},
        "forecast_names": {c: f"Forecast {n + 1}" for n, c in enumerate(SHARES)},
    }


def text() -> str:
    """One line for each place, so that a change is easy to see."""
    made = sample()
    line = json.JSONEncoder(ensure_ascii=False).encode
    lists = ("ranked", "high_or_extreme", "not_ranked")

    def rows(items, space) -> str:
        return ",".join(f"\n{space}{line(x)}" for x in items)

    parts = [
        "{"
        + ", ".join(
            f'"{k}": [{rows(v, "  ")}]' if k in lists else f'"{k}": {line(v)}' for k, v in d.items()
        )
        + "}"
        for d in made.pop("days")
    ]
    places = rows(made.pop("places"), " ")
    rest = ",\n".join(f'"{k}": {line(v)}' for k, v in made.items())
    return "{\n" + rest + f',\n"places": [{places}],\n"days": [\n' + ",\n".join(parts) + "\n]\n}\n"


if __name__ == "__main__":
    served.FILE.write_text(text(), encoding="utf-8")
    sys.exit(0)
