"""Find the trees of a resort on the aerial photos of the USDA.

  python3 tools/tree_cover.py crystal-mountain [--preview FILE.jpg]
  python3 tools/tree_cover.py PLACE-ID --places LIST --out FOLDER

A person runs this after tools/osm_snapshot.py, and commits the two files that it
writes to mountains/. With --places it is for one place of that list (docs/spot-ground.md),
and the files go to the folder and never into this repository. It needs numpy, Pillow and rasterio. The image build and
the page never ask the photo server.

The photos (NAIP, 4 bands, summer) are a work of the USDA, in the public domain.
The credit is "USDA NAIP".

A cell of 5 m gets the share of its area under trees, in 4 steps. A conifer is
dark in red light and brighter in near infrared. Grass is bright in both, and
rock and a road have about the same value in both.

Water, a cliff in the shade and the shade under a tree are all just dark. So a dark
pixel is no tree by itself: canopy() has the rules and their reasons. Where the photo
can not tell, the cell gets no trees, and "share_not_told" counts it.
"""

import argparse
import json
import sys
import time
import urllib.parse
import zlib
from bisect import bisect
from datetime import UTC, datetime
from itertools import product
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image, ImageFilter
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ski_planner import places, spot_ground
from ski_planner.web import mountains
from ski_planner.web.assets import download

# Microsoft keeps a copy of the photos of the USDA, with the date of each flight.
SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
ABOUT = "https://planetarycomputer.microsoft.com/dataset/naip"
SIGN = "https://planetarycomputer.microsoft.com/api/sas/v1/sign"
PIXELS = 5  # for one side of a cell of tree cover, so about 1 m
STEPS = (0.15, 0.45, 0.75)
# The darkest hundredth of the photo of Crystal Mountain: red, green, blue and near
# infrared. The limits below fit that photo. Haze makes the shadows of another
# photo lighter, so each photo first moves to these values.
DARKEST = (13, 17, 24, 19)
DARK = 66  # of 255, the mean of the three colors. Under it a pixel is in the shade, or dark itself
# In full shade only the light of the sky is left. On a clear day that is a fifth of the light or
# less, and the least of it is near infrared. So a pixel with a third of the near infrared of the
# sunny land has the sun on it, and it can show a leaf. Under that the photo shows no difference
# between a tree, a rock and water. The value is ours.
SUNNY = 1 / 3
# The USDA takes the photos with a sun of 30 degrees or higher. So the shade of a tree is some times
# its crown, and in a forest other crowns stand in most of it. Where trees make the shade, at least
# a quarter of the dark and the green is then crowns that the sun reaches. The value is ours.
CROWNS = 1 / 4


def get(address: str, **query) -> dict:
    return json.loads(download(f"{address}?{urllib.parse.urlencode(query)}"))


def smaller_copy(file: rasterio.DatasetReader, pixel_m: float) -> int | None:
    """The number of the smallest copy inside the file that still has cells of pixel_m or finer. A
    photo of 2023 has cells of 0.3 m. To read all of them for pixels of 2 m is 16 times the data."""
    if not file.crs.is_projected:  # then its cells are not in meters
        return None
    fits = [i for i, n in enumerate(file.overviews(1)) if file.res[0] * n <= pixel_m * 1.001]
    return fits[-1] if fits else None


def read(signed: str, pixel_m: float, **grid) -> np.ndarray:
    """The four bands of one photo on our grid."""
    with rasterio.open(signed) as file:
        copy = smaller_copy(file, pixel_m)
    options = {} if copy is None else {"OVERVIEW_LEVEL": copy}
    with (
        rasterio.open(signed, **options) as file,
        WarpedVRT(file, crs="EPSG:4326", resampling=Resampling.average, **grid) as view,
    ):
        print(f"cells of {file.res[0]:.2g} m", end=", ")
        return view.read((1, 2, 3, 4))


def photo(land: mountains.Frame) -> tuple[np.ndarray, np.ndarray, str]:
    """Color, near infrared and the year, PIXELS for each side of a cell, north at the
    top. The newest flight comes first, and an older one fills its holes."""
    half = land.tree_cell / 2
    west, south = land.degrees(-land.half_x - half, -land.half_y - half)
    east, north = land.degrees(land.half_x + half, land.half_y + half)
    nx, ny = land.size(land.tree_cell)
    width, height = nx * PIXELS, ny * PIXELS
    grid = from_bounds(west, south, east, north, width, height)
    box = f"{west},{south},{east},{north}"
    found = get(SEARCH, collections="naip", bbox=box, limit=50)["features"]
    found.sort(key=lambda one: one["properties"]["datetime"], reverse=True)
    whole, years = np.zeros((4, height, width), np.uint8), set()
    for one in found:
        empty = ~whole.any(axis=0)
        if not empty.any():
            break
        start = time.perf_counter()
        signed = get(SIGN, href=one["assets"]["image"]["href"])["href"]
        size = {"transform": grid, "width": width, "height": height}
        piece = read(signed, land.tree_cell / PIXELS, **size)
        use = empty & piece.any(axis=0)
        print(f"{one['id']} {use.mean():.1%} of the land, {time.perf_counter() - start:.1f} s")
        if use.any():
            whole[:, use] = piece[:, use]
            years.add(str(one["properties"]["datetime"])[:4])
    return np.moveaxis(whole[:3], 0, 2), whole[3], " and ".join(sorted(years))


def smooth(a: np.ndarray, radius: float) -> np.ndarray:
    picture = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    return np.asarray(picture.filter(ImageFilter.GaussianBlur(radius))).astype(np.float32)


def per_cell(mask: np.ndarray) -> np.ndarray:
    """The share of each cell that is in the mask."""
    ny, nx = (n // PIXELS for n in mask.shape)
    return mask.reshape(ny, PIXELS, nx, PIXELS).mean(axis=(1, 3))


def around(mask: np.ndarray) -> np.ndarray:
    """The same for a cell and the 8 cells around it, as a sum."""
    cells = per_cell(mask)
    ny, nx = cells.shape
    wide = np.pad(cells, 1)
    return sum(wide[y : y + ny, x : x + nx] for y, x in product(range(3), repeat=2))


def canopy(color: np.ndarray, infrared: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where the trees are, and where there is only something dark that can be a tree or not."""
    bands = (color[..., 0], color[..., 1], color[..., 2], infrared)
    floor = [float(np.percentile(band[::4, ::4], 1)) for band in bands]
    red, green, blue, near = (
        band.astype(np.float32) - low + dark
        for band, low, dark in zip(bands, floor, DARKEST, strict=True)
    )
    green_share = (near - red) / np.maximum(near + red, 1)
    light = (red + green + blue) / 3
    # What has the colors of a crown, or of the shade of one. The move to DARKEST alone gives each
    # darkest pixel a green share of (19 - 13) / (19 + 13) = 0.19, also in a lake. So this finds
    # what can be a tree, and no more.
    maybe = (green_share > 0.12) & (red < 92) & (light < 100)
    maybe = maybe | ((light < DARK) & (green_share > 0.02))

    # A crown that the sun reaches. A leaf throws near infrared back, more than green. Water
    # takes it in, so there the near infrared is under the green. Both as the photo has them.
    sunny = infrared[light >= DARK][::16]
    if len(sunny) == 0:  # all is dark: the photo shows no crown at all
        return maybe & False, smooth(maybe.astype(np.float32) * 255, 1.6) > 120
    least = floor[3] + (float(np.median(sunny)) - floor[3]) * SUNNY
    crown = maybe & (green_share > 0.12) & (infrared >= least) & (infrared > color[..., 1])

    # The rest is only dark. It is the shade between trees where enough crowns stand around it,
    # within a cell. A cliff, a gully and a lake have none.
    dark = maybe & ~crown
    crowns, darks = around(crown), around(dark)
    between = np.repeat(np.repeat(crowns >= CROWNS * (crowns + darks), PIXELS, 0), PIXELS, 1)
    # One dark pixel is a bush or a stone. A crown is some meters wide.
    trees = smooth((crown | (dark & between)).astype(np.float32) * 255, 1.6) > 120
    return trees, (smooth(maybe.astype(np.float32) * 255, 1.6) > 120) & ~trees


def steps_of(mask: np.ndarray) -> tuple[list[int], float]:
    """The step of each cell, the south first, and the share of all the land."""
    share = [x for row in reversed(per_cell(mask).tolist()) for x in row]
    return [bisect(STEPS, x) for x in share], sum(share) / len(share)


def pack(steps: list[int]) -> bytes:
    """Four cells in a byte."""
    full = steps + [0] * (-len(steps) % 4)
    fours = zip(full[::4], full[1::4], full[2::4], full[3::4], strict=True)
    return zlib.compress(bytes(a | b << 2 | c << 4 | d << 6 for a, b, c, d in fours), 9)


def preview(color: np.ndarray, trees: np.ndarray, not_told: np.ndarray, file: Path) -> None:
    """The photo next to the photo with the trees in green, and in orange what the photo can not
    tell: all of it, and one part in full size."""
    marked = color.copy()
    for mask, paint in ((trees, [0, 150, 60]), (not_told, [230, 120, 0])):
        marked[mask] = (marked[mask] * 0.35 + np.array(paint) * 0.65).astype(np.uint8)
    both = Image.fromarray(np.concatenate([color, marked], axis=1))
    both.resize((both.width // 3, both.height // 3)).save(file, quality=80)
    y, x = color.shape[0] * 2 // 5, color.shape[1] * 2 // 5
    near = [a[y : y + 900, x : x + 900] for a in (color, marked)]
    Image.fromarray(np.concatenate(near, axis=1)).save(
        file.with_stem(file.stem + "-near"), quality=80
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("resort", help="a resort, or the ID of a place")
    parser.add_argument("--places", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    if bool(args.places) != bool(args.out):
        parser.error("--places and --out go together")
    if args.places:
        (entry,) = (x for x in places.entries(args.places) if x["id"] == args.resort)
        land, folder = spot_ground.land_of(places.one(entry)), args.out
        folder.mkdir(parents=True, exist_ok=True)
    else:
        file = mountains.DATA / f"{args.resort}.osm.json"
        land, folder = mountains.frame(json.loads(file.read_text())), mountains.DATA
    nx, ny = land.size(land.tree_cell)
    begin = time.perf_counter()
    color, infrared, years = photo(land)
    have_photo = time.perf_counter()
    trees, not_told = canopy(color, infrared)
    steps, share = steps_of(trees)
    most, _ = steps_of(trees | not_told)
    left_out = sum(a < b for a, b in zip(steps, most, strict=True)) / len(steps)
    print(
        f"times: photos {have_photo - begin:.1f} s, rules {time.perf_counter() - have_photo:.1f} s"
    )
    text_file = folder / f"{args.resort}.trees.json"
    text_file.unlink(missing_ok=True)  # a run that stops here leaves no old text with new trees
    (folder / f"{args.resort}.trees.bin").write_bytes(pack(steps))
    about = {
        "nx": nx,
        "ny": ny,
        "cell_m": land.tree_cell,
        "photo_year": years,
        "source": "NAIP aerial photos of the USDA Farm Production and Conservation Business Center",
        "service": SEARCH,
        "license": "Public domain",
        "credit": "USDA NAIP",
        "read_on": datetime.now(UTC).date().isoformat(),
        "share_under_trees": round(share, 3),
        "share_not_told": round(left_out, 3),
        "rules": spot_ground.TREE_RULES,
    }
    if args.places:
        source = {
            "title": f"USDA NAIP aerial photos, {years}",
            "url": ABOUT,
            "date": about["read_on"],
        }
        about |= {k: getattr(land, k) for k in ("lat", "lon", "half_x", "half_y")}
        about["source"] = source
    text = json.dumps(about, indent=1) + "\n"
    text_file.write_text(text)
    print(text, "steps:", [steps.count(n) for n in range(4)])
    if args.preview:
        preview(color, trees, not_told, args.preview)


if __name__ == "__main__":
    main()
