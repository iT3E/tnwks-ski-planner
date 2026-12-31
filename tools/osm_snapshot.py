"""Take a dated copy of the runs and lifts of resorts from OpenStreetMap.

  python3 tools/osm_snapshot.py mt-baker stevens-pass
  python3 tools/osm_snapshot.py --answer FILE.json mt-baker

A person runs this, and commits the files that it writes to mountains/. The image
build and the page never ask OpenStreetMap. All resorts go into one question, and
this asks each public server at most one time, because they are shared by all.
--answer reads an answer that somebody saved before, and asks nobody.

Data: (c) OpenStreetMap contributors, Open Database License 1.0. See
mountains/README.md.
"""

import argparse
import collections
import json
import sys
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "mountains"
# Degrees north and east of the point of the resort in resorts.toml.
REACH = (0.05, 0.07)
BOXES = {"crystal-mountain": "46.905,-121.525,46.965,-121.445"}
# The outline of the resort on the map. A line belongs to the resort when half of
# its points are inside, so that two neighbors never share a run. A resort with no
# entry has no other resort in its box.
OUTLINES = {
    "49-degrees-north": ("way/884007908",),
    "anthony-lakes": ("way/826310580",),
    "bluewood": ("way/186084312", "way/1458661286"),
    "hoodoo": ("way/1260579139",),
    "loup-loup": ("way/266484152",),
    "mt-ashland": ("way/1579069374",),
    "mt-bachelor": ("way/1306486693",),
    "mt-hood-meadows": ("way/866496711",),
    "mt-hood-skibowl": ("way/1155730256",),
    "mt-spokane": ("way/1263733813",),
    "stevens-pass": ("way/1564558952",),
    "timberline": ("way/679189584",),
    "white-pass": ("way/1254864194",),
    "willamette-pass": ("way/1278124828",),
}
# Lines in the box of a resort that are not of the resort.
OTHERS = {
    "way/901829265": "a tow of a private club",
}
SERVERS = (
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass-api.de/api/interpreter",
)
# The words of the map in North America: green, blue, black and double black.
LEVELS = {
    "novice": "easy",
    "easy": "easy",
    "intermediate": "medium",
    "advanced": "hard",
    "expert": "expert",
    "freeride": "expert",
    "extreme": "expert",
}
LIFTS = {
    "chair_lift",
    "gondola",
    "mixed_lift",
    "cable_car",
    "magic_carpet",
    "platter",
    "t-bar",
    "j-bar",
    "rope_tow",
    "drag_lift",
}
# Runs that the map marks only with the grooming "backcountry", and that the resort's
# own trail map names as a run. An entry takes away that one hint and nothing else: a
# line with any other mark against it, such as access=no, stays out.
IN_BOUNDS = {
    # Crystal Mountain: a difficulty mark with this name on the resort's own trail map
    "way/147068147": "Bear Pits: trail map of the resort",
    "way/388926561": "Niagaras: trail map of the resort",
    "way/391399428": "Snorting Elk Bowl: trail map of the resort",
    "way/388926556": "I-5: trail map of the resort",
    # Stevens Pass: a run line with this name on the resort's own winter trail map
    "way/386643147": "Wild Katz: trail map of the resort",
    "way/1350600826": "Roller Coaster: trail map of the resort",
    "way/386644888": "Rock Garden: trail map of the resort",
    "way/386644640": "Cloud 9: trail map of the resort",
    "way/386647632": "Bobby Chute: trail map of the resort",
    "way/386647505": "Nancy Chute: trail map of the resort",
    "way/386647555": "Solitude: trail map of the resort",
    "way/1144609744": "Parachute 2: trail map of the resort",
    "way/386638941": "Corona Bowl: trail map of the resort",
    # Summit at Snoqualmie: a designated run on the resort's own Alpental map
    "way/127125770": "Snake Dance: trail map of the resort",
    "way/130432051": "Rip Cord: trail map of the resort",
    "way/130432055": "Show Off: trail map of the resort",
    "way/130432057": "Revenge: trail map of the resort",
    "way/130432058": "Free Fall: trail map of the resort",
    "way/130432059": "Nose Dive: trail map of the resort",
}
GONE = ("disused", "abandoned", "proposed", "construction", "razed", "demolished", "removed")


def box_of(resort: str) -> str:
    if resort in BOXES:
        return BOXES[resort]
    register = tomllib.loads((ROOT / "ski_planner/resorts.toml").read_text())["resort"]
    lat, lon = next((r["lat"], r["lon"]) for r in register if r["id"] == resort)
    (up, side) = REACH
    return f"{lat - up:.4f},{lon - side:.4f},{lat + up:.4f},{lon + side:.4f}"


def ask(boxes: list[str]) -> dict:
    parts = "".join(
        f'way["piste:type"]({box});relation["piste:type"]({box});way["aerialway"]({box});'
        f'way["landuse"="winter_sports"]({box});relation["landuse"="winter_sports"]({box});'
        for box in boxes
    )
    query = f"[out:json][timeout:170];({parts});out tags geom;"
    body = urllib.parse.urlencode({"data": query}).encode()
    for server in SERVERS:
        request = urllib.request.Request(
            server, body, {"User-Agent": "tnwks-ski-planner/1 (one map copy for each resort)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=200) as answer:
                found = json.load(answer)
        except (OSError, ValueError) as e:
            print(f"{server}: {type(e).__name__} {e}", file=sys.stderr)
            continue
        if found.get("remark"):
            # The server puts a timeout here, next to a part of the data.
            print(f"{server}: {found['remark']}", file=sys.stderr)
            continue
        return found | {"server": server}
    raise SystemExit("no server gave the whole answer")


def why_not(tags: dict, key: str = "") -> str | None:
    """Why a line of the map is not on the page, or None."""
    if any(tags.get(k) in ("yes", "true") or f"{k}:piste:type" in tags for k in GONE):
        return "not in use"
    if tags.get("access") in ("no", "private"):
        return "no access"
    if "aerialway" in tags:
        return None if tags["aerialway"] in LIFTS else f"aerialway {tags['aerialway']}"
    if tags["piste:type"] != "downhill":
        return f"piste type {tags['piste:type']}"
    # The page must not send a person to land that nobody patrols. The map has no
    # sure word for it, so each hint is enough to leave a line out.
    name = tags.get("piste:name") or tags.get("name") or ""
    if (
        tags.get("backcountry") == "yes"
        or tags.get("piste:backcountry") == "yes"
        or (tags.get("piste:grooming") == "backcountry" and key not in IN_BOUNDS)
        or "backcountry" in name.lower()
    ):
        return "backcountry"
    if tags.get("piste:difficulty") not in LEVELS:
        return f"difficulty {tags.get('piste:difficulty', 'not given')}"
    return None


def pieces(element: dict) -> list[list[list[float]]]:
    def line(geometry):
        return [[round(p["lon"], 6), round(p["lat"], 6)] for p in geometry if p]

    if element["type"] == "way":
        return [line(element["geometry"])]
    return [
        line(m["geometry"])
        for m in element.get("members", ())
        if m["type"] == "way" and m.get("role") != "inner" and m.get("geometry")
    ]


def inside(ring: list[list[float]], x: float, y: float) -> bool:
    odd = False
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1], strict=True):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            odd = not odd
    return odd


def not_here(
    key: str, lines: list[list[list[float]]], outline: list[list[list[float]]]
) -> str | None:
    """Why a line is not of this resort, or None."""
    if key in OTHERS:
        return OTHERS[key]
    points = [p for line in lines for p in line]
    if outline and 2 * sum(any(inside(r, *p) for r in outline) for p in points) < len(points):
        return "outside the resort"
    return None


def snapshot(resort: str, box: str, found: dict) -> dict:
    runs, lifts, out = [], [], []
    others = collections.Counter()  # the lines of a neighbor are not "left out"
    south, west, north, east = (float(v) for v in box.split(","))
    wanted = OUTLINES.get(resort, ())
    outline = [
        line for e in found["elements"] if f"{e['type']}/{e['id']}" in wanted for line in pieces(e)
    ]
    if len(outline) != len(wanted):
        raise SystemExit(f"{resort}: the map has no outline {wanted} any more")
    for element in sorted(found["elements"], key=lambda e: (e["type"], e["id"])):
        tags = element.get("tags", {})
        if "piste:type" not in tags and "aerialway" not in tags:
            continue
        lines = pieces(element)
        # One answer can hold more than one resort.
        if not any(west <= x <= east and south <= y <= north for line in lines for x, y in line):
            continue
        name = tags.get("piste:name") or tags.get("name")
        key = f"{element['type']}/{element['id']}"
        other = not_here(key, lines, outline)
        if tags.get("piste:type") == "nordic":
            other = "a cross-country trail"
        if other:
            others[other] += 1
            continue
        if reason := why_not(tags, key):
            out.append({"id": key, "name": name, "reason": reason})
            continue
        for points in lines:
            if len(points) < 2:
                continue
            if "aerialway" in tags:
                seats = tags.get("aerialway:occupancy", "")
                lifts.append(
                    {
                        "id": key,
                        "name": name,
                        "kind": tags["aerialway"],
                        "seats": int(seats) if seats.isdigit() else None,
                        "points": points,
                    }
                )
                continue
            closed = points[0] == points[-1] and len(points) > 3
            runs.append(
                {
                    "id": key,
                    "name": name,
                    "level": LEVELS[tags["piste:difficulty"]],
                    "area": closed and (tags.get("area") == "yes" or element["type"] == "relation"),
                    "points": points,
                }
            )
    if others:
        print(f"{resort}: not of this resort: {dict(others)}")
    return {
        "resort": resort,
        "source": "OpenStreetMap",
        "credit": "(c) OpenStreetMap contributors",
        "license": "Open Database License (ODbL) 1.0",
        "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "credit_url": "https://www.openstreetmap.org/copyright",
        "taken_at": found["osm3s"]["timestamp_osm_base"],
        "server": found["server"],
        "box": [float(v) for v in box.split(",")],
        "runs": runs,
        "lifts": lifts,
        "left_out": out,
    }


def write(result: dict, file: Path) -> None:
    """One line for each run and lift, so that a new copy is easy to compare."""

    def rows(things: list[dict]) -> str:
        return "[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in things) + "\n]"

    lists = ("runs", "lifts", "left_out")
    head = {k: v for k, v in result.items() if k not in lists}
    text = json.dumps(head, ensure_ascii=False, indent=1)[:-2]
    text += "".join(f',\n"{key}": {rows(result[key])}' for key in lists) + "\n}\n"
    if json.loads(text) != result:
        raise ValueError("the file is not what was read")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("resort", nargs="+")
    parser.add_argument("--answer", type=Path, help="a saved answer of the server")
    parser.add_argument("--folder", type=Path, default=DATA)
    args = parser.parse_args()
    boxes = {resort: box_of(resort) for resort in args.resort}
    found = json.loads(args.answer.read_text()) if args.answer else ask(list(boxes.values()))
    for resort, box in boxes.items():
        result = snapshot(resort, box, found)
        write(result, args.folder / f"{resort}.osm.json")
        lifts = dict(collections.Counter(x["kind"] for x in result["lifts"]))
        why = collections.Counter(x["reason"] for x in result["left_out"])
        few = {k: why[k] for k in ("backcountry", "difficulty not given")}
        print(f"{resort}: {len(result['runs'])} runs, {lifts}, left out {few}")


if __name__ == "__main__":
    main()
