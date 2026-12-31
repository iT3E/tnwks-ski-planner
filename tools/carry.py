"""Temporary: brings the trees and the terrain checksums out of the page job."""

import base64
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SIDE = 15000
# The south-west and north-east corner of the runs and lifts, and nothing else.
CORNERS = {
    "49-degrees-north": [[-117.594019, 48.282345], [-117.529115, 48.302295]],
    "anthony-lakes": [[-118.245236, 44.952992], [-118.233849, 44.96575]],
    "bluewood": [[-117.866805, 46.068981], [-117.842769, 46.083101]],
    "hoodoo": [[-121.890405, 44.396168], [-121.870814, 44.412201]],
    "loup-loup": [[-119.926881, 48.38767], [-119.909751, 48.396034]],
    "mission-ridge": [[-120.431732, 47.273625], [-120.387703, 47.293108]],
    "mt-ashland": [[-122.720884, 42.079987], [-122.70114, 42.088592]],
    "mt-bachelor": [[-121.717883, 43.965438], [-121.649761, 44.002974]],
    "mt-baker": [[-121.684376, 48.848282], [-121.648584, 48.862196]],
    "mt-hood-meadows": [[-121.683833, 45.324394], [-121.640328, 45.350447]],
    "mt-hood-skibowl": [[-121.79131, 45.286693], [-121.754285, 45.302014]],
    "mt-spokane": [[-117.130788, 47.914172], [-117.09426, 47.941564]],
    "stevens-pass": [[-121.108403, 47.725431], [-121.068789, 47.744387]],
    "summit-at-snoqualmie": [[-121.445396, 47.381125], [-121.396211, 47.448372]],
    "timberline": [[-121.72628, 45.312909], [-121.702049, 45.358669]],
    "white-pass": [[-121.412664, 46.604509], [-121.375662, 46.638527]],
    "willamette-pass": [[-122.038625, 43.598828], [-122.008244, 43.616024]],
}


def run(*args: str) -> str:
    done = subprocess.run([sys.executable, *args], capture_output=True, text=True, check=False)
    return (done.stdout + done.stderr)[-1500:] + f"exit {done.returncode}\n"


def main() -> None:
    print(run("-m", "pip", "install", "-q", "numpy", "pillow", "rasterio")[-200:])
    from PIL import Image, ImageDraw

    data, work = Path("mountains"), Path(tempfile.mkdtemp())
    for resort, ends in CORNERS.items():
        run_ = {"points": ends, "id": "0", "level": "easy", "area": False}
        corners = {"runs": [run_], "lifts": [], "taken_at": "2026-12-31"}
        (data / f"{resort}.osm.json").write_text(json.dumps(corners))
    todo = [f.name.removesuffix(".osm.json") for f in sorted(data.glob("*.osm.json"))]
    todo = [r for r in todo if not (data / f"{r}.trees.bin").exists()]
    with ThreadPoolExecutor(3) as pool:
        logs = list(
            pool.map(
                lambda r: run("tools/tree_cover.py", r, "--preview", str(work / f"{r}.jpg")), todo
            )
        )
    log = "".join(f"== {r}\n{text}" for r, text in zip(todo, logs, strict=True))
    log += (
        "== terrain\n"
        + run(
            "-c",
            "import sys; sys.stdout.reconfigure(line_buffering=True); from ski_planner.web import mountains; mountains.main([sys.argv[1]])",
            str(work / "m"),
        )[-6000:]
    )
    for resort in CORNERS:
        (data / f"{resort}.osm.json").unlink()
    pack = io.BytesIO()
    with tarfile.open(fileobj=pack, mode="w:xz") as tar:
        for f in sorted(data.glob("*.trees.*")):
            if not f.name.startswith("crystal"):
                tar.add(f, f.name)
    raw = pack.getvalue()
    sheet = Image.new("RGB", (1800, 1500), "white")
    draw = ImageDraw.Draw(sheet)
    for i, r in enumerate(todo):
        x, y = i % 6 * 300, i // 6 * 500
        file = work / f"{r}.jpg"
        if file.exists():
            one = Image.open(file)
            one.thumbnail((290, 470))
            sheet.paste(one, (x, y + 16))
        draw.text((x + 4, y + 2), r, fill="black")
    shown = io.BytesIO()
    sheet.save(shown, "JPEG", quality=85)
    text = base64.b64encode(raw).decode()
    blocks = [text[i : i + SIDE] for i in range(0, len(text), SIDE)]
    head = json.dumps(
        {"blocks": len(blocks), "chars": len(text), "sha256": hashlib.sha256(raw).hexdigest()}
    )
    page = f'<!doctype html><meta charset="utf-8"><body style="margin:0"><img id="sheet" src="data:image/jpeg;base64,{base64.b64encode(shown.getvalue()).decode()}">'
    page += f'<pre id="head">{head}</pre><pre id="log">{log.replace("<", "(")}</pre>'
    page += "".join(f'<pre id="p{i}">{b}</pre>' for i, b in enumerate(blocks))
    Path(sys.argv[1]).write_text(page)
    print(head, log)


if __name__ == "__main__":
    main()
