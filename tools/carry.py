"""Temporary: brings the trees and the terrain checksums out of the page job."""

import base64
import io
import json
import subprocess
import sys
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
    sys.path.insert(0, "tools")
    import numpy as np
    import tree_cover as t
    from PIL import Image, ImageDraw

    data = Path("mountains")
    for resort, ends in CORNERS.items():
        run_ = {"points": ends, "id": "0", "level": "easy", "area": False}
        corners = {"runs": [run_], "lifts": [], "taken_at": "2026-12-31"}
        (data / f"{resort}.osm.json").write_text(json.dumps(corners))

    def otsu(v):
        n, edges = np.histogram(v, 128)
        mid, n = (edges[:-1] + edges[1:]) / 2, n / n.sum()
        w = np.cumsum(n)
        m = np.cumsum(n * mid)
        with np.errstate(all="ignore"):
            between = (m[-1] * w - m) ** 2 / (w * (1 - w))
        return float(mid[np.nanargmax(between)])

    def rule(color, near, light_max, red_max, dark_max, share_min):
        red, light = color[..., 0], color.mean(axis=2)
        share = (near - red) / np.maximum(near + red, 1)
        raw = ((share > share_min) & (red < red_max) & (light < light_max)) | (
            (light < dark_max) & (share > 0.02)
        )
        return t.smooth(raw.astype(np.float32) * 255, 1.6) > 120

    log, rows, floor = "", [], None
    for r in (
        "crystal-mountain",
        "stevens-pass",
        "mt-ashland",
        "willamette-pass",
        "hoodoo",
        "anthony-lakes",
        "timberline",
        "mt-baker",
    ):
        land = t.mountains.frame(json.loads((data / f"{r}.osm.json").read_text()))
        color, infrared, year = t.photo(land)
        c, n = color.astype(np.float32), infrared.astype(np.float32)
        bands = [c[..., k] for k in range(3)] + [n]
        low = [float(np.percentile(b[::4, ::4], 1)) for b in bands]
        log += f"{r} {year} " + " ".join(
            str([int(v) for v in np.percentile(b[::4, ::4], (1, 10, 50, 90))]) for b in bands
        )
        floor = floor or low
        # A: take the haze away, so that the darkest point is that of Crystal.
        ca = np.stack([c[..., k] - low[k] + floor[k] for k in range(3)], axis=2)
        na = n - low[3] + floor[3]
        light = ca.mean(axis=2)[::4, ::4]
        green = ((na - ca[..., 0]) / np.maximum(na + ca[..., 0], 1))[::4, ::4]
        cut = min(130.0, max(80.0, otsu(light[light < 200])))
        cg = min(0.3, max(0.05, otsu(green[(green > -0.3) & (green < 0.8)])))
        ways = [
            t.canopy(color, infrared),
            rule(ca, na, 100, 92, 66, 0.12),
            rule(ca, na, cut, cut * 0.94, cut * 0.66, 0.12),
            rule(ca, na, cut, cut * 0.94, cut * 0.66, cg),
        ]
        log += (
            f" cut {cut:.0f} green {cg:.2f} share "
            + " ".join(f"{w.mean():.2f}" for w in ways)
            + "\n"
        )
        y, x = color.shape[0] * 2 // 5, color.shape[1] * 2 // 5
        for part in (np.s_[::6, ::6], np.s_[y : y + 640 : 2, x : x + 640 : 2]):
            shown = [color[part]]
            for w in ways:
                m = color[part].copy()
                m[w[part]] = (m[w[part]] * 0.35 + np.array([0, 170, 60]) * 0.65).astype(np.uint8)
                shown.append(m)
            one = Image.fromarray(np.concatenate(shown, axis=1))
            one.thumbnail((1500, 330))
            ImageDraw.Draw(one).text((4, 4), r, fill="yellow")
            rows.append(one)
    done = subprocess.run(
        [sys.executable, "-c", "from ski_planner.web import mountains; mountains.main(['/tmp/m'])"],
        capture_output=True,
        text=True,
        check=False,
    )
    log += done.stdout + done.stderr
    for resort in CORNERS:
        (data / f"{resort}.osm.json").unlink()
    page = '<!doctype html><meta charset="utf-8"><body style="margin:0">'
    for k in range(0, len(rows), 8):
        sheet = Image.new("RGB", (1500, sum(o.height + 4 for o in rows[k : k + 8])), "white")
        top = 0
        for o in rows[k : k + 8]:
            sheet.paste(o, (0, top))
            top += o.height + 4
        shown = io.BytesIO()
        sheet.save(shown, "JPEG", quality=85)
        page += f'<img id="s{k}" style="display:block" src="data:image/jpeg;base64,{base64.b64encode(shown.getvalue()).decode()}">'
    Path(sys.argv[1]).write_text(page + f'<pre id="log">{log.replace("<", "(")}</pre>')
    print(log)


if __name__ == "__main__":
    main()
