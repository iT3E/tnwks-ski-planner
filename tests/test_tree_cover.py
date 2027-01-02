"""The rules of tools/tree_cover.py for the trees on a photo. Each photo here is made up.

The tool needs numpy, Pillow and rasterio, and the image has none of them. So where they are
missing, a few lines stand in for the part of numpy that the rules use, and the same tests run."""

import importlib.util
import io
import json
import math
import operator
import random
import sys
import tempfile
import types
import unittest
import zlib
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parent.parent / "tools" / "tree_cover.py"


class Grid:
    """Rows of numbers that count like an array of numpy."""

    def __init__(self, rows):
        self.rows = [list(row) for row in rows]
        self.shape = (len(self.rows), len(self.rows[0]) if self.rows else 0)

    def _with(self, other, do):
        if isinstance(other, Grid):
            pairs = zip(self.rows, other.rows, strict=True)
            return Grid([do(a, b) for a, b in zip(*pair, strict=True)] for pair in pairs)
        return Grid([do(a, other) for a in row] for row in self.rows)

    def __getitem__(self, key):
        if isinstance(key, Grid):
            pairs = zip(self.rows, key.rows, strict=True)
            return [a for pair in pairs for a, is_in in zip(*pair, strict=True) if is_in]
        down, across = key
        return Grid(row[across] for row in self.rows[down])

    def __invert__(self):
        return Grid([not a for a in row] for row in self.rows)

    def __rmul__(self, other):
        return self * other

    def __radd__(self, other):
        return self + other

    def astype(self, kind):
        return Grid([kind(a) for a in row] for row in self.rows)

    def tolist(self):
        return self.rows

    def reshape(self, ny, high, nx, wide):
        return Cells(self.rows, ny, high, nx, wide)


for name in ["add", "sub", "mul", "truediv", "lt", "le", "gt", "ge", "and_", "or_"]:
    do = getattr(operator, name)
    setattr(Grid, f"__{name.strip('_')}__", lambda a, b, do=do: a._with(b, do))


class Cells:
    def __init__(self, rows, ny, high, nx, wide):
        self.rows, self.ny, self.high, self.nx, self.wide = rows, ny, high, nx, wide

    def mean(self, axis):
        assert axis == (1, 3)
        h, w = self.high, self.wide
        return Grid(
            [
                sum(sum(r[i * w : i * w + w]) for r in self.rows[j * h : j * h + h]) / (h * w)
                for i in range(self.nx)
            ]
            for j in range(self.ny)
        )


class Color:
    """Three bands, as an array of height, width and band."""

    def __init__(self, *bands):
        self.bands = bands

    def __getitem__(self, key):
        return self.bands[key[1]]


def percentile(a, part):
    """As numpy does it, with a straight line between two values."""
    values = sorted(x for row in a.rows for x in row)
    at = (len(values) - 1) * part / 100
    low = math.floor(at)
    return values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (at - low)


def median(values):
    return percentile(Grid([values]), 50)


def pad(a, n):
    side, lines = [0.0] * n, [[0.0] * (a.shape[1] + 2 * n)] * n
    return Grid([*lines, *([*side, *row, *side] for row in a.rows), *lines])


def repeat(a, n, axis):
    if axis == 0:
        return Grid(row for row in a.rows for _ in range(n))
    return Grid([x for x in row for _ in range(n)] for row in a.rows)


def blurred(a, radius):
    """A Gaussian blur. Pillow has a fast way that is nearly the same."""
    reach = math.ceil(3 * radius)
    parts = [math.exp(-(d * d) / (2 * radius * radius)) for d in range(-reach, reach + 1)]
    parts = [p / sum(parts) for p in parts]

    def lines(rows):
        for row in rows:
            long = [row[0]] * reach + list(row) + [row[-1]] * reach
            yield [sum(map(operator.mul, parts, long[i : i + len(parts)])) for i in range(len(row))]

    across = list(lines(a.rows))
    return Grid(zip(*lines(zip(*across, strict=True)), strict=True))


def stand_in():
    numpy = types.ModuleType("numpy")
    numpy.percentile, numpy.median, numpy.pad, numpy.repeat = percentile, median, pad, repeat
    numpy.maximum = lambda a, least: a._with(least, max)
    numpy.float32 = float
    numpy.ndarray = Grid
    return numpy


def load():
    """The tool, and if it runs with the real libraries."""
    spec = importlib.util.spec_from_file_location("tree_cover", TOOL)
    tool = importlib.util.module_from_spec(spec)
    try:
        import numpy  # noqa: F401
        import PIL.Image  # noqa: F401
        import rasterio  # noqa: F401
    except ImportError:
        names = ("PIL", "rasterio", "rasterio.enums", "rasterio.transform", "rasterio.vrt")
        fakes = {name: mock.MagicMock() for name in names} | {"numpy": stand_in()}
        with mock.patch.dict(sys.modules, fakes), mock.patch.object(sys, "path", [*sys.path]):
            spec.loader.exec_module(tool)
        tool.smooth = blurred
        return tool, False
    with mock.patch.object(sys, "path", [*sys.path]):
        spec.loader.exec_module(tool)
    return tool, True


T, IS_REAL = load()
P = T.PIXELS

# Red, green, blue and near infrared, as they are in a summer photo of 0 to 255.
GROUND = (150, 138, 105, 160)  # rock and dry grass in the sun
CROWN = (45, 62, 52, 140)
SHADE = (20, 36, 48, 62)  # the ground beside a crown
NORTH_CROWN = (32, 46, 50, 105)  # on a slope that the sun only touches
NORTH_SHADE = (14, 30, 44, 54)
CLIFF = (19, 33, 46, 52)  # rock with no sun on it. Its near infrared is over its green, too
LAKE = (12, 48, 57, 30)
SILT = (40, 95, 90, 80)  # bright water. Its near infrared is no shade, but it is under its green
HAZE = (66, 65, 75, 50)  # the shade between crowns in a photo with haze
HAZE_CROWN = (62, 72, 66, 130)
HAZE_DARKEST = (43, 38, 42, 21)  # the darkest hundredth of that photo


def scene(cells, paint):
    """A photo of cells x cells cells. paint says what is at a pixel."""
    found = [[paint(x, y) for x in range(cells * P)] for y in range(cells * P)]
    bands = [[[p[k] for p in row] for row in found] for k in range(4)]
    if IS_REAL:
        import numpy as np

        whole = np.array(bands, np.uint8)
        return np.moveaxis(whole[:3], 0, 2), whole[3]
    return Color(*(Grid(b) for b in bands[:3])), Grid(bands[3])


def forest(x, y, crown=CROWN, shade=SHADE, every=5):
    """Crowns of 3 pixels, each with its shade beside it."""
    return crown if x % every < 3 and y % every < 3 else shade


def share(mask, x0, x1, y0=0, y1=None):
    rows = mask.tolist()[y0:y1]
    return sum(sum(row[x0:x1]) for row in rows) / sum(len(row[x0:x1]) for row in rows)


class TheRules(unittest.TestCase):
    """The left half of each photo is the ground in the sun, and the right half is the case."""

    def halves(self, paint):
        trees, not_told = T.canopy(*scene(16, lambda x, y: GROUND if x < 40 else paint(x, y)))
        self.assertEqual(share(trees, 0, 35), 0)
        self.assertEqual(share(not_told, 0, 35), 0)
        return share(trees, 45, 80), share(not_told, 45, 80)

    def test_a_dark_lake_has_no_trees(self):
        self.assertEqual(self.halves(lambda x, y: LAKE), (0, 1))

    def test_bright_water_has_no_trees(self):
        trees, not_told = self.halves(lambda x, y: LAKE if y < 20 else SILT)
        self.assertEqual((trees, not_told), (0, 1))

    def test_a_dark_slope_with_no_trees_has_none(self):
        """It has the colors of the shade in a forest. Only the missing crowns tell it."""
        self.assertEqual(self.halves(lambda x, y: CLIFF), (0, 1))

    def test_a_forest_stays(self):
        self.assertEqual(self.halves(forest), (1, 0))

    def test_a_forest_on_a_north_slope_stays(self):
        """Less light, and more shade than crowns: 9 of 25 pixels are a crown. In windows of 15 m on
        real north slopes it was mostly 3 to 5 of 10."""
        self.assertEqual(self.halves(lambda x, y: forest(x, y, NORTH_CROWN, NORTH_SHADE)), (1, 0))

    def test_a_forest_in_haze_stays(self):
        """The near infrared of this shade is under its green, as in water. So that alone must not
        make a lake of it."""

        def paint(x, y):
            if x < 40:
                return HAZE_DARKEST if y < 2 else GROUND
            return forest(x, y, HAZE_CROWN, HAZE)

        trees, not_told = T.canopy(*scene(16, paint))
        self.assertEqual((share(trees, 45, 80), share(not_told, 45, 80)), (1, 0))

    def test_a_forest_at_a_cliff_gives_it_no_trees(self):
        """Forest down to row 40, and the shade of a cliff under it."""
        trees, not_told = T.canopy(
            *scene(16, lambda x, y: GROUND if x < 40 else forest(x, y) if y < 40 else CLIFF)
        )
        self.assertEqual(share(trees, 45, 80, 0, 35), 1)
        self.assertEqual(share(trees, 45, 80, 50), 0)  # two cells on
        self.assertEqual(share(not_told, 45, 80, 50), 1)

    def test_one_tree_in_the_shade_of_a_cliff_does_not_make_a_forest(self):
        def paint(x, y):
            return CROWN if 58 <= x < 63 and 38 <= y < 43 else CLIFF

        trees, _ = self.halves(paint)
        self.assertGreater(trees, 0)  # the tree itself stays
        self.assertLess(trees, 0.02)

    def test_a_photo_with_no_sun_on_it_tells_nothing(self):
        trees, not_told = T.canopy(*scene(8, lambda x, y: LAKE if x < 20 else CLIFF))
        self.assertEqual((share(trees, 0, 40), share(not_told, 0, 40)), (0, 1))

    def test_only_what_has_the_color_of_a_tree_can_be_one(self):
        """The new rules take trees away from what the first rules found, and add none."""
        chance = random.Random(5)
        kinds = [GROUND, CROWN, SHADE, NORTH_CROWN, CLIFF, LAKE, HAZE]
        blocks = [[chance.choice(kinds) for _ in range(20)] for _ in range(20)]

        def paint(x, y):
            return tuple(max(0, v + chance.randrange(-9, 10)) for v in blocks[y // 4][x // 4])

        color, infrared = scene(16, paint)
        trees, not_told = T.canopy(color, infrared)
        maybe = first_rules(color, infrared)
        both = (trees | not_told).tolist()
        self.assertEqual([list(r) for r in both], [list(r) for r in maybe.tolist()])
        self.assertGreater(share(trees, 0, 80), 0.1)
        self.assertGreater(share(not_told, 0, 80), 0.02)
        self.assertEqual(share(trees & not_told, 0, 80), 0)


def first_rules(color, infrared):
    """canopy() as it was in run 2, where it drew three lakes as forest."""
    bands = (color[..., 0], color[..., 1], color[..., 2], infrared)
    red, green, blue, near = (
        band.astype(T.np.float32) - float(T.np.percentile(band[::4, ::4], 1)) + dark
        for band, dark in zip(bands, T.DARKEST, strict=True)
    )
    green_share = (near - red) / T.np.maximum(near + red, 1)
    light = (red + green + blue) / 3
    crown = (green_share > 0.12) & (red < 92) & (light < 100)
    shadow = (light < 66) & (green_share > 0.02)
    return T.smooth((crown | shadow).astype(T.np.float32) * 255, 1.6) > 120


class TheFirstRules(unittest.TestCase):
    def test_they_fail_here(self):
        """So these photos show the fault of run 2, and the tests above can fail."""
        for kind in (LAKE, CLIFF):
            mask = first_rules(*scene(16, lambda x, y, kind=kind: GROUND if x < 40 else kind))
            self.assertEqual(share(mask, 45, 80), 1)


class TheFile(unittest.TestCase):
    def test_the_south_comes_first_and_four_cells_are_one_byte(self):
        """Three rows of 2 cells. Full: step 3. 12 of 25 pixels: 2. 4 of 25: 1. 3 of 25: 0."""
        full = [[25, 3], [0, 12], [4, 25]]  # the north first

        def paint(x, y):
            i, j = x // P, y // P
            return i < 2 and y % P * P + x % P < full[j][i]

        rows = [[paint(x, y) for x in range(2 * P)] for y in range(3 * P)]
        if IS_REAL:
            import numpy as np

            mask = np.array(rows)
        else:
            mask = Grid(rows)
        steps, part = T.steps_of(mask)
        self.assertEqual(steps, [1, 3, 0, 2, 3, 0])
        self.assertAlmostEqual(part, 69 / 150)
        body = zlib.decompress(T.pack(steps))
        self.assertEqual(body, bytes([1 | 3 << 2 | 0 << 4 | 2 << 6, 3]))


class ThePhoto(unittest.TestCase):
    def file(self, cell, copies=(2, 4, 8, 16, 32, 64), is_projected=True):
        file = mock.MagicMock(res=(cell, cell))
        file.crs.is_projected = is_projected
        file.overviews.return_value = list(copies)
        return file

    def test_the_copy_is_the_smallest_that_is_fine_enough(self):
        for cell, pixel, copy in (
            (0.3, 1, 0),  # 0.6 m
            (0.3, 1.25, 1),
            (0.3, 2, 1),  # 1.2 m
            (0.3, 5, 3),
            (0.6, 1, None),
            (0.6, 2, 0),
            (1.0, 1, None),
            (1.0, 2, 0),
        ):
            self.assertEqual(T.smaller_copy(self.file(cell), pixel), copy, (cell, pixel))
        self.assertIsNone(T.smaller_copy(self.file(0.3, copies=()), 2))
        self.assertIsNone(T.smaller_copy(self.file(0.00001, is_projected=False), 2))

    def test_the_tool_opens_that_copy(self):
        for cell, options in ((0.3, {"OVERVIEW_LEVEL": 1}), (2.0, {})):
            file = self.file(cell)
            file.__enter__.return_value = file
            with (
                mock.patch.object(T.rasterio, "open", return_value=file) as opened,
                mock.patch.object(T, "WarpedVRT") as view,
                redirect_stdout(io.StringIO()),
            ):
                T.read("x", 2, width=7)
            self.assertEqual(opened.call_args, mock.call("x", **options))
            self.assertEqual(view.call_args.args, (file,))
            self.assertEqual(view.call_args.kwargs["width"], 7)


class TheWholeTool(unittest.TestCase):
    def test_a_place_gets_its_files(self):
        """From the photo to the two files that spot_ground reads, with the number of its rules."""
        color, infrared = scene(
            16, lambda x, y: GROUND if x < 40 else LAKE if y < 40 else forest(x, y)
        )
        land = mock.Mock(tree_cell=5.0, lat=45.0, lon=-120.0, half_x=40, half_y=40)
        land.size.return_value = (16, 16)
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name) / "trees"
            with (
                mock.patch.object(sys, "argv", ["x", "a", "--places", "l", "--out", str(folder)]),
                mock.patch.object(T, "photo", return_value=(color, infrared, "2023")),
                mock.patch.object(T.places, "entries", return_value=[{"id": "a"}]),
                mock.patch.object(T.places, "one"),
                mock.patch.object(T.spot_ground, "land_of", return_value=land),
                redirect_stdout(io.StringIO()),
            ):
                T.main()
            about = json.loads((folder / "a.trees.json").read_text())
            body = zlib.decompress((folder / "a.trees.bin").read_bytes())
        self.assertEqual(about["rules"], T.spot_ground.TREE_RULES)
        self.assertEqual(len(body), 64)
        steps = [body[k >> 2] >> (k & 3) * 2 & 3 for k in range(256)]
        self.assertEqual([steps[2 * 16 + i] for i in (0, 6, 9, 15)], [0, 0, 3, 3])  # the south
        self.assertEqual([steps[13 * 16 + i] for i in (0, 6, 9, 15)], [0, 0, 0, 0])
        self.assertAlmostEqual(about["share_under_trees"], 0.25, delta=0.04)
        self.assertAlmostEqual(about["share_not_told"], 0.25, delta=0.04)


if __name__ == "__main__":
    unittest.main()
