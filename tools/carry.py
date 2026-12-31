"""Temporary: brings map data out of the page job, as text in numbered blocks."""

import base64
import hashlib
import json
import lzma
import sys
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

SERVERS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
SIDE = 15000


def ask() -> bytes:
    resorts = tomllib.loads(Path("ski_planner/resorts.toml").read_text())["resort"]
    parts = []
    for r in resorts:
        if r["id"] == "crystal-mountain":
            continue
        box = f"{r['lat'] - 0.05:.4f},{r['lon'] - 0.07:.4f},{r['lat'] + 0.05:.4f},{r['lon'] + 0.07:.4f}"
        parts += [f'{kind}["piste:type"]({box});' for kind in ("way", "relation")]
        parts += [f'way["aerialway"]({box});']
        parts += [f'{kind}["landuse"="winter_sports"]({box});' for kind in ("way", "relation")]
    query = "[out:json][timeout:170];(" + "".join(parts) + ");out tags geom;"
    body = urllib.parse.urlencode({"data": query}).encode()
    for server in SERVERS:
        request = urllib.request.Request(
            server, body, {"User-Agent": "tnwks-ski-planner/1 (one map copy for each resort)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=200) as answer:
                found = json.load(answer)
        except (OSError, ValueError) as e:
            print(server, type(e).__name__, e)
            continue
        if found.get("remark"):
            print(server, found["remark"])
            continue
        print(server, len(found["elements"]), "elements", found["osm3s"]["timestamp_osm_base"])
        return json.dumps(found | {"server": server}, separators=(",", ":")).encode()
    raise SystemExit("no server gave the whole answer")


def main() -> None:
    raw = ask()
    text = base64.b64encode(lzma.compress(raw, preset=9)).decode()
    blocks = [text[i : i + SIDE] for i in range(0, len(text), SIDE)]
    head = json.dumps({"blocks": len(blocks), "chars": len(text), "sha256": hashlib.sha256(raw).hexdigest()})
    page = f'<!doctype html><meta charset="utf-8"><pre id="head">{head}</pre>'
    page += "".join(f'<pre id="p{i}">{b}</pre>' for i, b in enumerate(blocks))
    Path(sys.argv[1]).write_text(page)
    print(head, len(raw))


if __name__ == "__main__":
    main()
