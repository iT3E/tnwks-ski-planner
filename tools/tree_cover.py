"""Find the trees of a resort on the aerial photos of the USGS.

  python3 tools/tree_cover.py crystal-mountain [--preview FILE.jpg]

A person runs this after tools/osm_snapshot.py, and commits the two files that it
writes to mountains/. It needs numpy and Pillow. The image build and the page
never ask the photo server.

The photos (NAIP, 4 bands, summer) are in the public domain. The credit is
"USGS, USDA, The National Map: Orthoimagery".

A cell of 5 m gets the share of its area under trees, in 4 steps. A conifer is
dark in red light and brighter in near infrared. Grass is bright in both, and
rock and a road have about the same value in both.
"""

import argparse
import io
import json
import sys
import urllib.parse
import zlib
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ski_planner.web import mountains
from ski_planner.web.assets import download

SERVICE = "https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPImagery/ImageServer"
PIXELS = 5  # for one side of a cell of tree cover, so 1 m
STEPS = (0.15, 0.45, 0.75)


def get(path: str, **query) -> bytes:
    return download(f"{SERVICE}/{path}?{urllib.parse.urlencode(query)}")


def photo(land: mountains.Frame, bands: str) -> np.ndarray:
    """Three bands over the land, one pixel for each meter, north at the top."""
    half = mountains.TREE_CELL / 2
    west, south = land.degrees(-land.half_x - half, -land.half_y - half)
    east, north = land.degrees(land.half_x + half, land.half_y + half)
    nx, ny = land.size(mountains.TREE_CELL)
    width, height, step = nx * PIXELS, ny * PIXELS, 2000
    whole = np.zeros((height, width, 3), np.uint8)
    for top in range(0, height, step):
        for left in range(0, width, step):
            w, h = min(step, width - left), min(step, height - top)
            box = (
                west + (east - west) * left / width,
                north - (north - south) * (top + h) / height,
                west + (east - west) * (left + w) / width,
                north - (north - south) * top / height,
            )
            body = get(
                "exportImage",
                bbox=",".join(f"{v:.7f}" for v in box),
                bboxSR=4326,
                imageSR=4326,
                size=f"{w},{h}",
                bandIds=bands,
                format="png",
                interpolation="RSP_BilinearInterpolation",
                adjustAspectRatio="false",
                f="image",
            )
            piece = Image.open(io.BytesIO(body)).convert("RGB")
            whole[top : top + h, left : left + w] = np.asarray(piece)
    return whole


def year(land: mountains.Frame) -> str | None:
    """The year of the photo in the middle of the land."""
    try:
        body = get(
            "query",
            geometry=f"{land.lon},{land.lat}",
            geometryType="esriGeometryPoint",
            inSR=4326,
            outFields="*",
            returnGeometry="false",
            f="json",
        )
        rows = [one["attributes"] for one in json.loads(body).get("features", ())]
    except (OSError, ValueError) as e:
        print(f"no year: {e}", file=sys.stderr)
        return None
    print("photo:", json.dumps(rows)[:1500])
    return max((str(v) for r in rows for k, v in r.items() if k.lower() == "year"), default=None)


def smooth(a: np.ndarray, radius: float) -> np.ndarray:
    picture = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    return np.asarray(picture.filter(ImageFilter.GaussianBlur(radius))).astype(np.float32)


def canopy(color: np.ndarray, infrared: np.ndarray) -> np.ndarray:
    red, green, blue = (color[..., i].astype(np.float32) for i in range(3))
    near = infrared[..., 0].astype(np.float32)
    green_share = (near - red) / np.maximum(near + red, 1)
    light = (red + green + blue) / 3
    # A crown, and the shadow that it throws on the next one.
    crown = (green_share > 0.12) & (red < 92) & (light < 100)
    shadow = (light < 52) & (near < 70)
    raw = (crown | shadow).astype(np.float32) * 255
    # One dark pixel is a bush or a stone. A crown is some meters wide.
    return smooth(raw, 1.6) > 120


def preview(color: np.ndarray, trees: np.ndarray, file: Path) -> None:
    """The photo next to the photo with the trees in green: all of it, and one
    part in full size."""
    marked = color.copy()
    marked[trees] = (marked[trees] * 0.35 + np.array([0, 150, 60]) * 0.65).astype(np.uint8)
    both = Image.fromarray(np.concatenate([color, marked], axis=1))
    both.resize((both.width // 3, both.height // 3)).save(file, quality=80)
    y, x = color.shape[0] * 2 // 5, color.shape[1] * 2 // 5
    near = [a[y : y + 900, x : x + 900] for a in (color, marked)]
    Image.fromarray(np.concatenate(near, axis=1)).save(
        file.with_stem(file.stem + "-near"), quality=80
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("resort")
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    file = mountains.DATA / f"{args.resort}.osm.json"
    land = mountains.frame(json.loads(file.read_text()))
    nx, ny = land.size(mountains.TREE_CELL)
    color, infrared = photo(land, "0,1,2"), photo(land, "3,3,3")
    trees = canopy(color, infrared)
    share = trees.reshape(ny, PIXELS, nx, PIXELS).mean(axis=(1, 3))[::-1]  # south first
    steps = np.digitize(share, STEPS).astype(np.uint8).ravel()
    padded = np.zeros((len(steps) + 3) // 4 * 4, np.uint8)
    padded[: len(steps)] = steps
    four = padded.reshape(-1, 4)
    body = (four[:, 0] | four[:, 1] << 2 | four[:, 2] << 4 | four[:, 3] << 6).tobytes()
    (mountains.DATA / f"{args.resort}.trees.bin").write_bytes(zlib.compress(body, 9))
    about = {
        "nx": nx,
        "ny": ny,
        "cell_m": mountains.TREE_CELL,
        "photo_year": year(land),
        "source": "NAIP aerial photos, USGS The National Map",
        "service": SERVICE,
        "license": "Public domain",
        "credit": "USGS, USDA, The National Map: Orthoimagery",
        "read_on": datetime.now(UTC).date().isoformat(),
        "share_under_trees": round(float(share.mean()), 3),
    }
    text = json.dumps(about, indent=1) + "\n"
    (mountains.DATA / f"{args.resort}.trees.json").write_text(text)
    print(text, "steps:", np.bincount(steps, minlength=4).tolist())
    if args.preview:
        preview(color, trees, args.preview)


if __name__ == "__main__":
    main()
