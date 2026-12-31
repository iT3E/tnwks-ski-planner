"""Take a dated copy of the runs and lifts of a resort from OpenStreetMap.

  python3 tools/osm_snapshot.py crystal-mountain 46.905,-121.525,46.965,-121.445

A person runs this, and commits the file that it writes to mountains/. The image
build and the page never ask OpenStreetMap. The box is south, west, north, east.
The public servers are shared by all, so this asks each one at most one time.

Data: (c) OpenStreetMap contributors, Open Database License 1.0. See
mountains/README.md.
"""

import argparse
import collections
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "mountains"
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
# Runs that the map marks only with the grooming "backcountry", and that public run
# lists of the resort name. An entry takes away that one hint and nothing else: a
# line with any other mark against it, such as access=no, stays out.
IN_BOUNDS = {
    # Crystal Mountain
    "way/147068147": "Bear Pits: steepseeker.com, and double black on zrankings.com",
    "way/388926561": "Niagaras: steepseeker.com",
    "way/391399428": "Snorting Elk Bowl: expert on mountainmap.com",
}
GONE = ("disused", "abandoned", "proposed", "construction", "razed", "demolished", "removed")


def ask(box: str) -> dict:
    query = (
        "[out:json][timeout:120];"
        f'(way["piste:type"]({box});relation["piste:type"]({box});way["aerialway"]({box}););'
        "out tags geom;"
    )
    body = urllib.parse.urlencode({"data": query}).encode()
    for server in SERVERS:
        request = urllib.request.Request(
            server, body, {"User-Agent": "tnwks-ski-planner/1 (one map copy for each resort)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=150) as answer:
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


def snapshot(resort: str, box: str, found: dict) -> dict:
    runs, lifts, out = [], [], []
    for element in sorted(found["elements"], key=lambda e: (e["type"], e["id"])):
        tags = element.get("tags", {})
        name = tags.get("piste:name") or tags.get("name")
        key = f"{element['type']}/{element['id']}"
        if reason := why_not(tags, key):
            out.append({"id": key, "name": name, "reason": reason})
            continue
        for points in pieces(element):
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
    parser.add_argument("resort")
    parser.add_argument("box")
    parser.add_argument("--folder", type=Path, default=DATA)
    parser.add_argument("--tags", action="store_true", help="print each element with its tags")
    args = parser.parse_args()
    found = ask(args.box)
    if args.tags:
        for e in found["elements"]:
            print(e["type"], e["id"], json.dumps(e.get("tags", {}), sort_keys=True))
    ways = sum(e["type"] == "way" and "piste:type" in e.get("tags", {}) for e in found["elements"])
    result = snapshot(args.resort, args.box, found)
    print(f"{ways} ways with piste:type, {len(found['elements'])} elements in all")
    print(f"kept: {len(result['runs'])} runs, {sum(r['area'] for r in result['runs'])} as areas")
    print("lifts:", dict(collections.Counter(x["kind"] for x in result["lifts"])))
    print("left out:", dict(collections.Counter(x["reason"] for x in result["left_out"])))
    write(result, args.folder / f"{args.resort}.osm.json")


if __name__ == "__main__":
    main()
