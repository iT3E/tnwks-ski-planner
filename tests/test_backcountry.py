"""The rules of the backcountry view (Design Doc, section 4.1.3, ADR-106).

One class for each rule, in the order of the design. The properties run on many
random inputs from a fixed seed, so a failure repeats.
"""

import ast
import contextlib
import importlib.util
import io
import json
import random
import unittest
import unittest.mock
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from itertools import chain
from pathlib import Path

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON, ROOT

from ski_planner import forbidden_words, open_meteo
from ski_planner.backcountry import cautions, check, danger, place, shared, terrain, view, words
from ski_planner.backcountry.place import Inputs
from ski_planner.backcountry.view import Settings
from ski_planner.rules import CENTERS

ROUNDS = 150
# In the image, the package is not beside the tests.
PACKAGE = Path(view.__file__).resolve().parent
SOURCES = sorted(PACKAGE.glob("*.py"))
NAMES = ("p", "q", "r")


def random_inputs(rng: random.Random) -> tuple[list, Inputs]:
    """Three places with complete data, so each one has a line."""
    places = [make.place(n, make.BANDS[: rng.randint(1, 3)]) for n in NAMES]
    levels = [
        make.level(t.zone, rng.randint(1, 5), t.band, read_at=NOW - rng.random() * 6 * HOUR)
        for p in places
        for t in p.touches
    ]
    ground, votes = {}, {}
    for name in NAMES:
        # A hardest code for each place, or the hardest cell would always win.
        top = rng.choice((1, 2, 4))
        # Harder terrain needs a slope that fits it, or a runout.
        runout = rng.random() < 0.3
        least = 0 if runout else {1: 0, 2: 18, 4: 25}[top]
        base = make.ground(slope=rng.uniform(least, 60), runout=runout)
        v2 = [rng.choices(range(1, top + 1), k=make.SIZE) for _ in base.v2]
        v3 = [rng.choices(range(top + 1), k=make.SIZE) for _ in base.v3]
        ground[name] = replace(base, v2=v2, v3=v3)
        votes[name] = tuple(
            replace(
                vote,
                snow_cm=(snow := rng.choice((0.0, rng.uniform(0, 45)))),
                corrected_snow_cm=snow * rng.uniform(0.5, 2),
                rain_mm=(rain := rng.choice((0.0, 0.0, 0.0, rng.uniform(0, 9)))),
                water_mm=snow * rng.uniform(0.5, 1.2) + rain,
                wind_kmh=rng.uniform(0, 60),
                coldest_c=rng.uniform(-15, 5),
            )
            for vote in make.votes()
        )
    drives = {name: rng.uniform(30, 300) for name in NAMES}
    return places, Inputs(levels, ground, votes, drives)


HOUR = timedelta(hours=1)


def rows_of(places, inputs, day=DAY, now=NOW) -> dict[str, place.Row]:
    rows = [place.look_at(p, inputs, day, now) for p in places]
    return {row.place.id: row for row in place.rank(rows, inputs.longest_drive_min)}


def page(places, inputs, setting=ON, day=DAY, now=NOW) -> dict:
    return view.view(setting, places, lambda: inputs, day, now)


def one(inputs: Inputs, bands=make.BANDS[:1]) -> place.Row:
    return rows_of([make.place("p", bands)], inputs)["p"]


def fault_names(rows, inputs, day=DAY, now=NOW) -> list[str]:
    return check.faults(rows, inputs, day, now).names()


def codes(row: place.Row) -> set[str]:
    return {c.code for c in row.cautions}


def texts_of(value) -> list[str]:
    """Each text of a result. A rating of a center is not a text of ours."""
    if isinstance(value, dict):
        return [t for k, v in value.items() if k not in ("rating", "word") for t in texts_of(v)]
    if isinstance(value, list):
        return [t for v in value for t in texts_of(v)]
    return [value] if isinstance(value, str) else []


def simple_inputs(**changes) -> Inputs:
    base = Inputs([make.level("zone-p", 1)], {"p": make.ground()}, {"p": make.votes()})
    return replace(base, **changes)


def with_votes(inputs, name, votes):
    return replace(inputs, votes={**inputs.votes, name: tuple(votes)})


def with_ground(inputs, name, **changes):
    changed = replace(inputs.terrain[name], **changes)
    return replace(inputs, terrain={**inputs.terrain, name: changed})


def with_cell(rows, r, c, value):
    rows = [list(row) for row in rows]
    rows[r][c] = value
    return rows


PLACES_IN_ORDER = {place.RANKED: 0, place.AT_THE_END: 1, place.NOT_RANKED: 2}


class BothPartsOrTheDangerAlone(unittest.TestCase):
    """Rule 1, with its exception. More on it is in test_rule_1_exception.py."""

    def test_a_line_has_both_parts_or_says_that_the_class_is_missing(self):
        rng = random.Random(1)
        for _ in range(ROUNDS):
            places, inputs = random_inputs(rng)
            kind = rng.randrange(3)
            if kind == 0:
                inputs = replace(inputs, levels=inputs.levels[1:])
            elif kind == 1:
                cells = with_cell(inputs.terrain["p"].v2, 5, 5, None)
                inputs = with_ground(inputs, "p", v2=cells)
            for item in page(places, inputs)["places"]:
                line = item["line"]
                if item["id"] == "p" and kind == 0:
                    self.assertIsNone(line)
                elif item["id"] == "p" and kind == 1:
                    self.assertIsNone(line["terrain"]["class"])
                    self.assertEqual(line["terrain"]["not_known"], "Terrain class not known")
                    self.assertIsNone(item["rank"])
                else:
                    self.assertIn(line["terrain"]["class"], terrain.NAMES.values())
                    self.assertIn(line["published"]["danger"], danger.WORDS)
                    self.assertTrue(line["published"]["valid_to"])

    def test_a_part_that_is_missing_is_not_in_the_text(self):
        names, levels = terrain.NAMES.values(), danger.WORDS.values()
        for inputs, gone in (
            (simple_inputs(levels=[]), (*names, *levels)),
            (simple_inputs(levels=[], terrain={}), (*names, *levels)),
            (simple_inputs(terrain={}), names),
            (simple_inputs(terrain={"p": make.ground(None, 1)}), names),
        ):
            item = json.dumps(page([make.place("p")], inputs)["places"])
            for word in gone:
                self.assertNotIn(f'"{word}"', item)

    def test_line_of_is_the_only_maker_of_a_line(self):
        def calls(tree):
            return sum(
                isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Line"
                for node in ast.walk(tree)
            )

        found = {path.name: calls(ast.parse(path.read_text())) for path in SOURCES}
        self.assertEqual({name for name, n in found.items() if n}, {"place.py"})
        tree = ast.parse(Path(place.__file__).read_text())
        (maker,) = (n for n in tree.body if getattr(n, "name", "") == "line_of")
        self.assertEqual(calls(maker), found["place.py"])


class NeverLowerThanPublished(unittest.TestCase):
    """Rule 2, and the fixed rule that a rating shows unchanged."""

    def test_the_danger_is_the_highest_published_one(self):
        rng = random.Random(2)
        for _ in range(ROUNDS):
            places, inputs = random_inputs(rng)
            for item in page(places, inputs)["places"]:
                zone = "zone-" + item["id"]
                mine = [x for x in inputs.levels if x.zone == zone]
                shown = item["line"]["published"]
                self.assertEqual(shown["danger"], max(x.danger for x in mine))
                self.assertEqual(shown["word"], danger.WORDS[shown["danger"]])
                self.assertEqual(
                    [(c["zone"], c["band"], c["rating"], c["danger"]) for c in shown["credits"]],
                    [(x.zone, x.band, x.rating, x.danger) for x in mine],
                )

    def test_weather_and_terrain_never_change_the_danger(self):
        rng = random.Random(3)
        for _ in range(ROUNDS):
            places, inputs = random_inputs(rng)
            _, other = random_inputs(rng)
            swapped = replace(inputs, terrain=other.terrain, votes=other.votes)
            a, b = rows_of(places, inputs), rows_of(places, swapped)
            for name in NAMES:
                self.assertEqual(a[name].line.danger, b[name].line.danger)

    def test_no_field_for_a_danger_of_our_own(self):
        fields = set(place.Row.__dataclass_fields__) | set(place.Line.__dataclass_fields__)
        self.assertEqual({f for f in fields if "danger" in f or "level" in f}, {"danger"})
        item = page([make.place("p")], simple_inputs())["places"][0]
        keys = {k for part in (item, item["line"], item["line"]["terrain"]) for k in part}
        self.assertFalse({k for k in keys if "danger" in k or "risk" in k or "score" in k})

    def test_a_class_has_no_word_of_the_danger_scale(self):
        scale = {word.lower() for word in danger.WORDS.values()}
        self.assertFalse(scale & set(terrain.NAMES.values()))
        row = one(simple_inputs(terrain={"p": make.ground(4, 4, 40.0)}))
        self.assertEqual(terrain.NAMES[row.line.terrain_class], "complex")


class OnlyAddCaution(unittest.TestCase):
    """Rule 3: worse input never looks better."""

    def assert_not_better(self, before: place.Row, after: place.Row):
        stand = PLACES_IN_ORDER
        self.assertGreaterEqual(stand[after.where], stand[before.where])
        if before.line and after.line:
            self.assertGreaterEqual(after.line.danger, before.line.danger)
            # With no class the place has no rank, and that is never better.
            if after.line.terrain_class is None:
                behind = place.AT_THE_END if after.line.danger >= 4 else place.NOT_RANKED
                self.assertEqual((after.where, after.rank), (behind, None))
            else:
                self.assertIsNotNone(before.line.terrain_class)
                self.assertGreaterEqual(after.line.terrain_class, before.line.terrain_class)
        if before.rank and after.rank:
            self.assertGreaterEqual(after.rank, before.rank)
        if before.line is None:
            self.assertIsNone(after.line)

    def worse(self, rng, inputs, name):
        votes = list(inputs.votes[name])
        i = rng.randrange(len(votes))
        ground = inputs.terrain[name]
        r, c = rng.randrange(make.SIZE), rng.randrange(make.SIZE)
        kind = rng.randrange(9)
        if kind == 0:
            j = rng.choice([k for k, x in enumerate(inputs.levels) if x.zone == "zone-" + name])
            old = inputs.levels[j]
            higher = make.level(old.zone, min(5, old.danger + 1), old.band, read_at=old.read_at)
            levels = [*inputs.levels[:j], higher, *inputs.levels[j + 1 :]]
            return replace(inputs, levels=levels)
        if kind == 1:
            return with_ground(inputs, name, v2=with_cell(ground.v2, r, c, 4))
        if kind == 2:
            return with_ground(inputs, name, v3=with_cell(ground.v3, r, c, 4))
        if kind == 3:
            return with_ground(inputs, name, max_slope_deg=min(90, ground.max_slope_deg + 9))
        if kind == 4:
            return with_ground(inputs, name, runout_v2=True)
        water = votes[i].water_mm
        more = {
            5: {"snow_cm": votes[i].snow_cm + (n := rng.uniform(0, 30)), "water_mm": water + n},
            6: {"wind_kmh": votes[i].wind_kmh + rng.uniform(0, 30)},
            7: {"rain_mm": votes[i].rain_mm + (n := rng.uniform(0, 5)), "water_mm": water + n},
            8: {"coldest_c": votes[i].coldest_c - rng.uniform(0, 15)},
        }[kind]
        votes[i] = replace(votes[i], **more)
        return with_votes(inputs, name, votes)

    def test_more_danger_harder_terrain_or_worse_weather(self):
        rng = random.Random(4)
        for _ in range(ROUNDS * 3):
            places, inputs = random_inputs(rng)
            name = rng.choice(NAMES)
            before = rows_of(places, inputs)[name]
            after = rows_of(places, self.worse(rng, inputs, name))[name]
            self.assert_not_better(before, after)
            # A steeper slope changes one caution on the slope into the other one.
            self.assertLessEqual(codes(before) - {"slope_from_18"}, codes(after))
            self.assertLessEqual(len(before.cautions), len(after.cautions))

    def test_a_missing_value_never_looks_better(self):
        rng = random.Random(5)
        for _ in range(ROUNDS * 3):
            places, inputs = random_inputs(rng)
            name = rng.choice(NAMES)
            before = rows_of(places, inputs)[name]
            votes = list(inputs.votes[name])
            i = rng.randrange(len(votes))
            kind = rng.randrange(4)
            if kind == 0:
                votes.pop(i)
            elif kind == 1:
                votes[i] = replace(votes[i], read_at=NOW - 12 * HOUR - timedelta(seconds=1))
            else:
                field = rng.choice(
                    ("snow_cm", "corrected_snow_cm", "water_mm", "rain_mm", "wind_kmh", "coldest_c")
                )
                bad = rng.choice((None, float("nan"), float("inf"), "7", True))
                votes[i] = replace(votes[i], **{field: bad})
            after = rows_of(places, with_votes(inputs, name, votes))[name]
            self.assert_not_better(before, after)
            self.assertEqual(after.where, place.NOT_RANKED)
            self.assertIsNone(after.rank)
            self.assertIn("weather_not_known", {c.code for c in after.cautions})
            if kind == 1:  # an old value still adds its caution
                self.assertLessEqual(
                    {c.code for c in before.cautions}, {c.code for c in after.cautions}
                )

    def test_a_cell_with_no_value_never_gives_an_easier_class(self):
        rng = random.Random(6)
        for _ in range(ROUNDS):
            places, inputs = random_inputs(rng)
            before = rows_of(places, inputs)["p"]
            r, c = rng.randrange(make.SIZE), rng.randrange(make.SIZE)
            version = rng.choice(("v2", "v3"))
            cells = with_cell(getattr(inputs.terrain["p"], version), r, c, rng.choice((None, 9)))
            after = rows_of(places, with_ground(inputs, "p", **{version: cells}))["p"]
            # Outside the place, a cell counts by the margin only. A complex
            # cell there never made the place complex, so nothing gets easier.
            self.assert_not_better(before, after)
            if inputs.terrain["p"].inside[r][c]:
                self.assertIsNone(after.line.terrain_class)

    def test_a_missing_slope_is_no_data(self):
        for change in (
            {"max_slope_deg": None},
            {"max_slope_deg": float("nan")},
        ):
            row = one(simple_inputs(terrain={"p": replace(make.ground(), **change)}))
            self.assertEqual(
                (row.line.terrain_class, row.reasons, row.where),
                (None, ("terrain_no_data",), place.NOT_RANKED),
            )


class HarderClassOfTwo(unittest.TestCase):
    """Rule 4, the table of values, and the margin."""

    def test_the_table_of_the_design(self):
        for v2, v3, expected in (
            (1, 1, 1),
            (1, 2, 2),
            (2, 1, 2),
            (3, 1, 3),
            (1, 4, 3),
            (4, 0, 3),
            (1, 0, 1),
            (2, 0, 2),
            (None, 0, None),
            (None, 3, None),
            (1, None, None),
            (0, 0, None),
            (0, 1, None),
            (5, 1, None),
            (1, -1, None),
            (True, 1, None),
            (1.0, 1, None),
        ):
            self.assertEqual(terrain.cell_class(v2, v3), expected, (v2, v3))

    def test_the_margin_is_four_cells_of_30_m(self):
        for distance, expected in ((1, 2), (3, 2), (4, 2), (5, 1)):
            row = [1] * 15
            grid = [list(row) for _ in range(15)]
            grid[7][7 + distance] = 3
            self.assertEqual(terrain.with_margin(grid, [(7, 7)])[0], expected, distance)
            grid[7][7 + distance] = None
            self.assertEqual(terrain.with_margin(grid, [(7, 7)])[0], expected, distance)

    def test_the_margin_only_changes_simple_cells(self):
        rng = random.Random(7)
        for _ in range(60):
            grid = [[rng.choice((1, 1, 1, 1, 2, 3, None)) for _ in range(9)] for _ in range(9)]
            cells = [(r, c) for r in range(9) for c in range(9)]
            after = terrain.with_margin(grid, cells)
            for old, new in zip(chain(*grid), after, strict=True):
                self.assertTrue(new == old or (old, new) == (1, 2))

    def test_the_edge_of_the_grid_could_be_harder(self):
        everywhere = replace(make.ground(), inside=[[True] * make.SIZE] * make.SIZE)
        self.assertEqual(terrain.place_class(make.ground()).value, terrain.SIMPLE)
        self.assertEqual(terrain.place_class(everywhere).value, terrain.CHALLENGING)

    def test_the_hardest_cell_sets_the_class(self):
        base = make.ground()
        for r, c in ((4, 4), (5, 5), (6, 6)):
            hard = replace(base, v3=with_cell(base.v3, r, c, 3))
            self.assertEqual(terrain.place_class(hard).value, terrain.COMPLEX)

    def test_a_broken_grid_has_no_class(self):
        base = make.ground()
        for bad in (
            replace(base, cell_m=0.0),
            replace(base, cell_m=10.0),
            replace(base, cell_m=1000.0),
            replace(base, cell_m=None),
            replace(base, cell_m=float("nan")),
            replace(base, v2=base.v2[1:]),
            replace(base, v2=[], v3=[], inside=[]),
            replace(base, inside=[[False] * make.SIZE] * make.SIZE),
        ):
            self.assertIsNone(terrain.place_class(bad).value)

    def test_the_notes_stand_with_each_class(self):
        line = page([make.place("p")], simple_inputs())["places"][0]["line"]["terrain"]
        self.assertEqual(
            line["notes"], ["Model output, no field check", "Simple terrain can still avalanche"]
        )
        self.assertIn("not a statement of Sample Avalanche Center", line["ours"])


class MoreCarefulValueCounts(unittest.TestCase):
    """Rule 5, and Appendix B."""

    def test_two_levels_for_one_band(self):
        levels = [make.level("zone-p", 2), make.level("zone-p", 3)]
        line = page([make.place("p")], simple_inputs(levels=levels))["places"][0]["line"]
        self.assertEqual(line["published"]["danger"], 3)
        self.assertEqual(line["conflicts"][0]["danger"], [2, 3])

    def test_the_versions_of_the_terrain_model_differ(self):
        line = page([make.place("p")], simple_inputs(terrain={"p": make.ground(1, 2, 30.0)}))
        conflict = line["places"][0]["line"]["conflicts"]
        self.assertEqual(conflict, [{"kind": "terrain_versions", "cells_differ": 9, "cells": 9}])

    def codes(self, **changes):
        """Four calm votes and one that differs: the one must count."""
        votes = list(make.votes())
        water = (changes.get("snow_cm") or 0) + (changes.get("rain_mm") or 0)
        votes[2] = replace(votes[2], **{"water_mm": water, **changes})
        return {c.code for c in cautions.of_weather(votes, DAY, NOW)}

    def test_one_vote_is_enough(self):
        self.assertEqual(self.codes(), set())
        self.assertEqual(self.codes(rain_mm=0.01), {"rain_on_snow"})
        self.assertEqual(self.codes(wind_kmh=40.0), {"strong_wind"})
        self.assertEqual(self.codes(snow_cm=10.0), {"new_snow"})
        self.assertEqual(self.codes(corrected_snow_cm=10.0), {"new_snow"})
        self.assertEqual(self.codes(snow_cm=9.0), set())
        self.assertEqual(
            self.codes(snow_cm=10.0, wind_kmh=40.0),
            {"new_snow", "strong_wind", "wind_moves_snow"},
        )
        self.assertEqual(self.codes(snow_cm=30.0), {"new_snow", "much_new_snow"})
        self.assertEqual(self.codes(snow_cm=0.1, wind_kmh=14.4), {"wind_moves_snow"})
        self.assertEqual(self.codes(wind_kmh=14.4), set())
        # 1 mm of water is 1.5 cm of snow when it is cold, and only then.
        wet = {"snow_cm": 2.0, "water_mm": 7.0}
        self.assertEqual(self.codes(**wet, coldest_c=-6.0), {"new_snow"})
        self.assertEqual(self.codes(**wet), set())

    def test_each_value_at_the_metric_limit_gives_the_caution(self):
        """The limits in inches and mph are never looser than Appendix B."""
        rng = random.Random(8)
        for _ in range(ROUNDS):
            more = rng.choice((0.0, rng.uniform(0, 0.3), rng.uniform(0, 30)))
            self.assertIn("new_snow", self.codes(snow_cm=10 + more))
            self.assertIn("much_new_snow", self.codes(snow_cm=30 + more))
            self.assertIn("strong_wind", self.codes(wind_kmh=40 + more))
            moving = self.codes(snow_cm=0.01, wind_kmh=(4 + more) * 3.6)
            self.assertIn("wind_moves_snow", moving)
            steep = {c.code for c in cautions.of_terrain(25 + more, False, False)}
            self.assertEqual(steep, {"steep_ground"})

    def test_the_page_shows_the_highest_value(self):
        votes = list(make.votes(snow_cm=31.0, wind_kmh=41.0, rain_mm=1.0, water_mm=32.0))
        votes[3] = replace(votes[3], snow_cm=40.0, wind_kmh=60.0, rain_mm=12.7, water_mm=52.7)
        shown = {c.code: (str(c.value), c.votes) for c in cautions.of_weather(votes, DAY, NOW)}
        self.assertEqual(
            shown,
            {
                "new_snow": ("15.7", 5),
                "much_new_snow": ("15.7", 5),
                "strong_wind": ("37.3", 5),
                "wind_moves_snow": ("37.3", 5),
                "rain_on_snow": ("0.50", 5),
            },
        )

    def test_the_limits_are_near_the_metric_ones(self):
        """Rounded down by less than a tenth, so a wrong number shows up here."""
        metric = {
            "new_snow": 10 / 2.54,
            "much_new_snow": 30 / 2.54,
            "strong_wind": 40 / 1.609344,
            "wind_moves_snow": 4 * 3.6 / 1.609344,
            "cold": -5 * 9 / 5 + 32,
            "steep_ground": 25,
        }
        for code, exact in metric.items():
            gap = Decimal(str(exact)) - cautions.NUMBERS[code].limit
            self.assertTrue(0 <= gap < Decimal("0.1"), (code, gap))

    def test_the_document_has_each_number(self):
        text = (ROOT / "docs" / "backcountry.md").read_text()
        for number in cautions.NUMBERS.values():
            limit = "" if number.limit is None else f"{number.limit} {number.unit}"
            self.assertIn(
                f"| `{number.code}` | {number.design} | {limit} | {number.source} "
                f"| {number.sureness} |",
                text,
            )

    def test_what_each_source_says(self):
        """Only a number whose passage somebody read says so, and it names that edition."""
        swiss = "Swiss avalanche leaflet, "
        snow = (
            swiss + "2005 and 2026",
            (
                "medium: read in the original. A rule of thumb from Switzerland, not tested in "
                "the Cascades"
            ),
        )
        wind = (swiss + "2012", "medium: read in the original, a rule of thumb")
        said = {code: (n.source, n.sureness) for code, n in cautions.NUMBERS.items()}
        for code, expected in (
            ("new_snow", snow),
            ("much_new_snow", snow),
            ("strong_wind", wind),
            ("cold", wind),
        ):
            self.assertEqual(said[code], expected, code)
        read = {code for code, (_, sureness) in said.items() if "original is read" in sureness}
        self.assertEqual(read, {"wind_moves_snow"})
        self.assertIn("the abstract is read", said["steep_ground"][1])
        for code in set(said) - {
            "new_snow",
            "much_new_snow",
            "strong_wind",
            "cold",
            "wind_moves_snow",
            "steep_ground",
        }:
            self.assertEqual(said[code][1], "none: our own choice", code)

    def test_the_three_days(self):
        start, end = cautions.window(date(2027, 3, 14))  # the clock changes
        self.assertEqual((start.day, start.hour, end.day, end.hour), (11, 7, 14, 17))


class SayWhatWeCannotKnow(unittest.TestCase):
    """Rule 6."""

    def all_texts(self):
        return [
            node.value
            for path in SOURCES
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        ]

    def test_the_word_check(self):
        for bad in (
            "This place is SAFE",
            "safer than",
            "go safely",
            "risk-free",
            "low risk",
            "low-risk",
            "no  danger",
            "all clear",
            "a stable snowpack",
            "avalanche risk is low",
            "Avalanche danger is really very low",
            "not dangerous",
            "isn\u2019t that dangerous",
            "nothing to worry about",
            "no need to worry",
            "avalanches are unlikely",
            "a hazard free day",
            "unsafe",
            "\uff53\uff41\uff46\uff45",
            "sa\u200bfe",
            "The best place today",
            "conditions are fine",
            "This slope will not slide",
            "it won't slide",
            "unlikely to release",
            "a well protected bowl",
            "a solid snowpack",
            "the snowpack is well bonded",
            "low likelihood of avalanches",
            "no real chance of an avalanche",
            "The chance of a slide is small",
            "avalanche potential is low",
            "there is not an avalanche danger",
            "we do not know of any avalanche danger",
            "s\u0430fe",  # a Cyrillic letter
            "\u0455\u0430\u0444\u0435",
            "st\u03b1ble",  # a Greek letter
            "s\u00e1fe",
            "sa\u0301fe",
            "\ua731\u1d00\ua730\u1d07",  # small capitals
            "good choice today",
            "trust this slope",
            "avalanches are rare here",
            # Only the command at the start of a sentence tells people to stay away.
            "This route does not go near avalanche terrain",
            "You will not ski on avalanche slopes here",
            "We do not go near avalanche terrain",
            "The way up will not go into avalanche terrain",
            "Here you do not go near avalanche terrain",
            "Do not go near avalanche terrain. It is safe here",
            "Do not go near the lake, this is not avalanche terrain",
        ):
            self.assertTrue(forbidden_words.refused_in_backcountry(bad), bad)
        for good in (
            *words.REASONS.values(),
            "Low",
            "Avalanches are still possible here",
            "danger: High",
            "We cannot tell the avalanche danger",
            "This app can not tell how high the avalanche danger is",
            "We do not know the avalanche danger",
            "This app can not show the avalanche rating",
            "The chance of an avalanche is high",
            "An avalanche can release here",
            "Avalanches are possible. Do not go near avalanche terrain",
            "Do not go near avalanche terrain",
            "High danger! Do not go into avalanche terrain",
            "Do not trust this slope",
        ):
            self.assertFalse(forbidden_words.refused_in_backcountry(good), good)

    def test_the_list_for_all_texts_and_the_stricter_one(self):
        """A resort text may say that conditions are good. A text on a
        backcountry place may not. What sounds like no danger is in both."""
        for text in (
            "Conditions are good on Saturday",
            "The best place for new snow",
            "a good choice for Sunday",
            "a solid snowpack",
            "well protected from the wind",
        ):
            self.assertEqual(forbidden_words.refused(text), [], text)
            self.assertTrue(forbidden_words.refused_in_backcountry(text), text)
        for text in (
            "low risk",
            "This slope will not slide",
            "avalanches are rare here",
            "trust this slope",
            "low likelihood of avalanches",
            "s\u0430fe",
        ):
            self.assertTrue(forbidden_words.refused(text), text)
            self.assertTrue(forbidden_words.refused_in_backcountry(text), text)

    def test_no_text_of_a_result_has_a_refused_word(self):
        fixed = [v for v in vars(words).values() if isinstance(v, str)]
        fixed += [*words.REASONS.values(), *words.PLACE_NOTES, *words.CLASS_NOTES]
        for text in fixed:
            self.assertEqual(forbidden_words.refused_in_backcountry(text), [], text)
        rng = random.Random(9)
        for _ in range(50):
            places, inputs = random_inputs(rng)
            for text in texts_of(page(places, inputs)):
                self.assertEqual(forbidden_words.refused_in_backcountry(text), [], text)

    def test_all_that_the_summary_and_the_places_refuse(self):
        """The one list is never looser than the lists that it replaces."""
        for bad in (
            "unsafe",
            "no real risk",
            "low avalanche danger",
            "free of danger",
            "green light",
            "no/danger",
            "No. Danger",
        ):
            self.assertTrue(forbidden_words.refused(bad), bad)
        old = []
        for module, name in (("summary_rules", "FORBIDDEN"), ("places", "_SOUNDS_SAFE")):
            if importlib.util.find_spec(f"ski_planner.{module}"):
                found = importlib.import_module(f"ski_planner.{module}")
                old += [getattr(found, name)] if hasattr(found, name) else []
        parts = "no,low,little,zero,free of,without,risk,danger,hazard,hazards,free,real,official"
        parts += ",avalanche,safe,unsafely,stable,secure,harmless,green light,good to go"
        parts = (parts + ",go for it,go ahead").split(",")
        rng = random.Random(22)
        for _ in range(20000):
            text = rng.choice(parts)
            for _ in range(rng.randrange(3)):
                gap = rng.choice((" ", "-", ", ", ": ", ". ", "/", " (", "\u200b"))
                text += gap + rng.choice(parts)
            if any(pattern.search(text) for pattern in old):
                self.assertTrue(forbidden_words.refused(text), text)

    def test_each_place_has_the_fixed_texts(self):
        places, inputs = make.sample()
        for setting in (ON, Settings()):
            for item in page(places, inputs, setting)["places"]:
                self.assertEqual(item["notes"], list(words.PLACE_NOTES))

    def test_no_caution_still_warns(self):
        item = page([make.place("p")], simple_inputs())["places"][0]
        self.assertEqual(item["cautions"], [])
        self.assertIn("Avalanches are still possible here", item["no_caution"])
        missing = page([make.place("p")], simple_inputs(levels=[]))["places"][0]
        self.assertIsNone(missing["no_caution"])


class NoRankWithoutALevel(unittest.TestCase):
    """Rule 7, the table of cases, and the fixed rule on a missing forecast."""

    START = datetime(2027, 1, 16, 7, 0, tzinfo=place.danger.MOUNTAIN_TIME)

    def reasons(self, now=NOW, **changes):
        levels = [replace(make.level("zone-p", 1), **changes)]
        votes = {"p": make.votes(read_at=now)}
        inputs = simple_inputs(levels=levels, votes=votes)
        row = rows_of([make.place("p")], inputs, now=now)["p"]
        self.assertEqual(row.where == place.RANKED, not row.reasons)
        self.assertEqual(row.line is None, bool(set(row.reasons) - {"day_is_over"}))
        return row.reasons

    def test_what_makes_a_level_count(self):
        second, day_end = timedelta(seconds=1), self.START + 10 * HOUR
        for changes, expected in (
            ({}, ()),
            ({"valid_from": self.START}, ()),
            ({"valid_from": self.START + second}, ("level_starts_too_late",)),
            ({"valid_to": day_end}, ()),
            ({"valid_to": day_end - second}, ("level_ends_too_early",)),
            ({"valid_to": self.START + second}, ("level_ends_too_early",)),
            ({"valid_to": self.START}, ("forecast_not_out",)),
            ({"valid_from": NOW - 50 * HOUR}, ()),
            ({"valid_from": NOW - 50 * HOUR - second}, ("level_valid_too_long",)),
            (
                {"valid_from": NOW - 1800 * HOUR, "valid_to": NOW + 2500 * HOUR},
                ("level_valid_too_long",),
            ),
            ({"read_at": NOW - 6 * HOUR}, ()),
            ({"read_at": NOW - 6 * HOUR - second}, ("level_read_too_old",)),
            ({"read_at": NOW + second}, ("level_unreadable",)),
            ({"read_at": None}, ("level_unreadable",)),
            ({"issued": None}, ("level_unreadable",)),
            ({"issued": NOW + second}, ("level_unreadable",)),
            ({"valid_to": NOW.replace(tzinfo=None)}, ("level_unreadable",)),
            ({"valid_to": NOW - 3 * HOUR}, ("level_unreadable",)),
            ({"valid_to": NOW - second}, ("level_expired",)),
            ({"danger": 0}, ("level_no_rating",)),
            ({"danger": None}, ("level_unreadable",)),
            ({"danger": 6}, ("level_unreadable",)),
            ({"danger": -1}, ("level_unreadable",)),
            ({"danger": True}, ("level_unreadable",)),
            ({"danger": 1.0}, ("level_unreadable",)),
            ({"danger": "1"}, ("level_unreadable",)),
        ):
            self.assertEqual(self.reasons(**changes), expected, changes)

    def test_a_level_after_its_end_time_is_missing(self):
        """The ski day is over and the forecast has ended: no level, no rank."""
        later = self.START + 12 * HOUR
        changes = {"read_at": later - HOUR, "valid_to": later}
        self.assertEqual(self.reasons(now=later, **changes), ("level_expired", "day_is_over"))
        self.assertEqual(
            self.reasons(now=later - timedelta(seconds=1), **changes), ("day_is_over",)
        )

    def test_each_touched_band_needs_a_level(self):
        rng = random.Random(10)
        for _ in range(ROUNDS):
            places, inputs = random_inputs(rng)
            i = rng.randrange(len(inputs.levels))
            lost = inputs.levels[i]
            bad = rng.choice(
                (
                    None,
                    replace(lost, danger=0),
                    replace(lost, danger=None),
                    replace(lost, read_at=NOW - 7 * HOUR),
                    replace(lost, valid_to=NOW + HOUR),
                    replace(lost, link=""),
                )
            )
            levels = [*inputs.levels[:i], *([bad] if bad else []), *inputs.levels[i + 1 :]]
            row = rows_of(places, replace(inputs, levels=levels))[lost.zone[5:]]
            self.assertEqual((row.line, row.rank, row.where), (None, None, place.NOT_RANKED))
            self.assertTrue(row.reasons)

    def test_an_old_high_beside_a_new_low_does_not_become_low(self):
        old = make.level("zone-p", 4, read_at=NOW - 7 * HOUR)
        row = one(simple_inputs(levels=[old, make.level("zone-p", 1)]))
        self.assertIsNone(row.line)

    def test_each_named_center_needs_a_reading(self):
        touch = danger.Touch("zone-p", make.BANDS[0], ("sample-center", "second-center"))
        both = replace(make.place("p"), touches=(touch,))
        self.assertEqual(rows_of([both], simple_inputs())["p"].reasons, ("level_not_read",))
        no_touch = replace(make.place("p"), touches=())
        self.assertEqual(rows_of([no_touch], simple_inputs())["p"].reasons, ("no_band",))

    def call_of(self, **levels):
        """One place for each name, with a level, None for no level."""
        rows = [make.level("zone-" + n, d) for n, d in levels.items() if d is not None]
        ground = {n: make.ground() for n in levels}
        votes = {n: make.votes() for n in levels}
        return page([make.place(n) for n in levels], Inputs(rows, ground, votes))

    def test_the_table_of_cases(self):
        high = self.call_of(p=4, q=5)
        self.assertEqual(high["call"]["text"], "No call for this day")
        self.assertEqual({x["rank"] for x in high["places"]}, {None})
        self.assertEqual(self.call_of(p=4, q=None)["call"]["text"], "No call for this day")
        mixed = self.call_of(p=4, q=3)
        self.assertEqual(
            [(x["id"], x["rank"], x["where"]) for x in mixed["places"]],
            [("q", 1, "ranked"), ("p", None, "high_or_extreme")],
        )
        # The zone of r is not read. It can have a new name, so the High of the
        # same center can be about r, and no place has a rank.
        unread = self.call_of(p=4, q=3, r=None)
        self.assertEqual(unread["call"]["text"], "No call for this day")
        self.assertEqual({x["rank"] for x in unread["places"]}, {None})
        self.assertEqual(self.call_of(p=3, q=2, r=None)["places"][0]["rank"], 1)
        self.assertEqual(self.call_of(p=None)["call"]["text"], words.NO_RANK)
        early = page([make.place("p")], simple_inputs(), day=DAY + timedelta(days=1))
        self.assertEqual(early["call"]["text"], "The forecast for this day is not out yet")
        self.assertIsNone(early["places"][0]["rank"])

    def test_the_order_has_two_values(self):
        rng = random.Random(11)
        for _ in range(ROUNDS):
            places, inputs = random_inputs(rng)
            ranked = [r for r in rows_of(places, inputs).values() if r.rank]
            for a in ranked:
                better = [b for b in ranked if place.order(b) < place.order(a)]
                self.assertEqual(a.rank, 1 + len(better))
                self.assertEqual(place.order(a), (a.line.danger, len(a.cautions)))

    def test_the_drive_and_the_class_never_change_a_rank_number(self):
        ground = {n: make.ground(slope=30.0) for n in "qr"} | {"p": make.ground(3, 3, 30.0)}
        levels = [make.level("zone-" + n, 2) for n in NAMES]
        votes = {n: make.votes() for n in NAMES}
        places = [make.place(n) for n in NAMES]
        drives = {"p": 10, "q": 99}  # r: not known, so it is the last one
        inputs = Inputs(levels, ground, votes, drives)
        with unittest.mock.patch.object(shared, "HARDER_NEAR_ADDS_A_CAUTION", False):
            found = page(places, inputs)["places"]
        self.assertEqual([(x["id"], x["rank"]) for x in found], [("p", 1), ("q", 1), ("r", 1)])
        # The caution for harder terrain within 120 m is the one thing that does.
        found = page(places, inputs)["places"]
        self.assertEqual([(x["id"], x["rank"]) for x in found], [("q", 1), ("r", 1), ("p", 3)])

    def test_the_page_knows_when_to_remove_a_line(self):
        level = make.level("zone-p", 1, read_at=NOW - 2 * HOUR)
        votes = {"p": make.votes(read_at=NOW - 11 * HOUR)}
        item = page([make.place("p")], simple_inputs(levels=[level], votes=votes))["places"][0]
        self.assertEqual(item["line"]["remove_after"], (NOW + 4 * HOUR).isoformat())
        self.assertEqual(item["line"]["remove_rank_after"], (NOW + HOUR).isoformat())


class CodeComputes(unittest.TestCase):
    """Rule 8, the second check, and faults."""

    def test_the_same_input_gives_the_same_result(self):
        rng = random.Random(12)
        for _ in range(50):
            places, inputs = random_inputs(rng)
            shuffled = replace(inputs, levels=inputs.levels[::-1])
            a, b = page(places, inputs), page(places[::-1], shuffled)
            for x in (a, b):
                x["call"].pop("credits")
                for item in x["places"]:
                    item["line"]["published"].pop("credits")
            self.assertEqual(a, b)

    def test_the_second_check_agrees(self):
        rng = random.Random(13)
        for _ in range(ROUNDS):
            places, inputs = random_inputs(rng)
            self.assertEqual(page(places, inputs)["failed_checks"], [])

    def test_the_second_check_finds_a_wrong_result(self):
        inputs = simple_inputs(
            terrain={"p": make.ground(3, 3, 40.0)}, levels=[make.level("zone-p", 3)]
        )
        good = one(inputs)
        self.assertEqual(fault_names([good], inputs), [])
        for wrong, name in (
            (
                replace(good, line=replace(good.line, danger=2)),
                "danger_is_not_the_published_one",
            ),
            (replace(good, line=replace(good.line, terrain_class=2)), "class_is_too_easy"),
            (replace(good, line=None), "rank_without_a_level_below_high"),
            (replace(good, reasons=("weather_not_known",)), "rank_with_missing_data"),
        ):
            self.assertIn(name, fault_names([wrong], inputs))
        worse = replace(good, line=replace(good.line, danger=2), rank=2)
        self.assertIn("rank_order", fault_names([good, worse], inputs))

    def test_a_fault_of_the_whole_list_holds_back_everything(self):
        places, inputs = make.sample()
        whole = check.Faults(whole=("rank_order",))
        with unittest.mock.patch.object(check, "faults", return_value=whole):
            found = page(places, inputs)
        self.assertEqual(found["failed_checks"], ["rank_order"])
        self.assertEqual(found["call"]["credits"], [])
        for item in found["places"]:
            self.assertEqual((item["line"], item["rank"], item["cautions"]), (None, None, []))
            self.assertEqual(item["reasons"][0]["code"], "check_failed")

    def test_a_broken_place_is_no_data_and_the_others_stay(self):
        places, inputs = [make.place("p"), make.place("q")], simple_inputs()
        inputs = replace(
            inputs,
            levels=[make.level("zone-p", 1), make.level("zone-q", 1)],
            terrain={"p": make.ground(), "q": make.ground()},
            votes={"p": make.votes(), "q": [None]},
        )
        found = {x["id"]: x for x in page(places, inputs)["places"]}
        self.assertEqual(found["p"]["rank"], 1)
        self.assertEqual(found["q"]["reasons"][0]["code"], "place_unreadable")

        def fails():
            raise RuntimeError("Considerable")

        lost = view.view(ON, places, fails, DAY, NOW)
        self.assertEqual(lost["failed_checks"], ["inputs_not_loaded"])
        self.assertNotIn("Considerable", json.dumps(lost))
        self.assertEqual({x["where"] for x in lost["places"]}, {"not_ranked"})


class Credit(unittest.TestCase):
    """The credit is a required part of each level."""

    def test_a_word_that_is_not_on_the_published_scale(self):
        """An unknown word never counts as low, and each published word does."""
        unknown = ("Safe", "0", "1", "Fine", "Green", "None", "Very Low", "Not low", "Low-ish")
        for word in (*unknown, "Low or Moderate", "Lowest", "L", " ", "No rating"):
            level = make.level("zone-p", 1, rating=word)
            self.assertEqual(danger.fault(level, DAY, NOW), "level_without_credit", word)
            row = one(simple_inputs(levels=[level]))
            self.assertEqual((row.line, row.rank), (None, None), word)
        for number in ("Safe", "0", "1", "Low", "", 6, -1, 0.0):
            level = replace(make.level("zone-p", 1), danger=number)
            self.assertEqual(danger.fault(level, DAY, NOW), "level_unreadable", number)
        zero = replace(make.level("zone-p", 1), danger=0)
        self.assertEqual(danger.fault(zero, DAY, NOW), "level_no_rating")
        for number, word in danger.WORDS.items():
            self.assertIsNone(danger.fault(make.level("zone-p", number, rating=word), DAY, NOW))

    def test_a_level_without_its_credit_does_not_leave_the_code(self):
        for change in (
            {"center_name": ""},
            {"center_name": None},
            {"rating": ""},
            {"rating": None},
            {"rating": "Moderate"},  # not the level of the number
            {"rating": "Considerable or High"},
            {"rating": "Considerable, safe below"},
            {"link": ""},
            {"link": "http://example.org"},
            {"link": None},
            {"issued": None},
            {"valid_from": None},
            {"valid_to": None},
        ):
            levels = [make.level("zone-p", 3, **change)]
            found = page([make.place("p")], simple_inputs(levels=levels))
            item = found["places"][0]
            self.assertEqual((item["line"], item["rank"]), (None, None), change)
            self.assertEqual(found["call"]["credits"], [])
            self.assertNotIn("Considerable", json.dumps(found), change)

    def test_each_result_stands_beside_its_credit(self):
        rng = random.Random(14)
        fields = {"center", "zone", "band", "rating", "danger", "issued", "link"}
        fields |= {"valid_from", "valid_to", "read_at"}
        for _ in range(100):
            places, inputs = random_inputs(rng)
            found = page(places, inputs)
            for part in (found["call"], *(x["line"]["published"] for x in found["places"])):
                self.assertTrue(part["credits"])
                for credit in part["credits"]:
                    self.assertEqual(set(credit), fields)
                    self.assertTrue(all(credit.values()))
            for item in (found["call"], *(x["line"] for x in found["places"])):
                self.assertIn("not a statement of Sample Avalanche Center", item["ours"])
            for item in found["places"]:
                for caution in item["cautions"]:
                    self.assertEqual(caution["ours"], "Our own caution")


class Off(unittest.TestCase):
    """The setting is off by default, and nothing leaves the code."""

    def test_only_the_word_on(self):
        self.assertEqual(Settings(), view.settings({}))
        self.assertFalse(Settings().on)
        for word in ("", "ON", "On", "true", "1", "yes", " on", "off"):
            env = {"AVALANCHE_DATA": word, "TERRAIN_CLASS": word}
            self.assertFalse(view.settings(env).on, word)
            for name in env:  # one bad word is enough, with the other one on
                self.assertFalse(view.settings({**env, name: "on"}).on, (name, word))
        self.assertFalse(view.settings({"AVALANCHE_DATA": "on"}).on)
        self.assertFalse(view.settings({"TERRAIN_CLASS": "on"}).on)
        self.assertFalse(Settings("off", "off").on)
        self.assertTrue(view.settings({"AVALANCHE_DATA": "on", "TERRAIN_CLASS": "on"}).on)

    def test_the_inputs_are_not_even_loaded(self):
        def fails():
            raise AssertionError("loaded")

        places, _ = make.sample()
        for setting in (Settings(), Settings(True, False), Settings(False, True)):
            view.view(setting, places, fails, DAY, NOW)

    def test_the_result_does_not_depend_on_the_inputs(self):
        rng = random.Random(15)
        places, first = random_inputs(rng)
        places = [make.place(n) for n in NAMES]
        out, err = io.StringIO(), io.StringIO()
        with (
            self.assertNoLogs(level="DEBUG"),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            expected = page(places, first, Settings())
            for _ in range(100):
                _, inputs = random_inputs(rng)
                self.assertEqual(page(places, inputs, Settings()), expected)
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.assertEqual(expected["call"], {"text": "No call. Read the official forecast"})
        self.assertEqual(set(expected), {"schema", "state", "ski_day", "call", "places"})
        for item in expected["places"]:
            self.assertEqual(set(item), {"id", "official_forecast", "notes"})

    def test_no_object_shows_its_values_in_a_log(self):
        places, inputs = make.sample()
        rows = list(rows_of(places, inputs).values())
        text = repr([inputs, rows, *inputs.levels])
        for word in ("Moderate", "Considerable", "danger=", "terrain_class=", "rank=", "rating="):
            self.assertNotIn(word, text)
        self.assertNotIn("new_snow", repr(rows))
        self.assertNotIn("longest_drive", text)

    def test_the_rules_have_no_way_out(self):
        """No log, print, file, network or clock in the package, and no other
        module reaches past the door."""
        allowed = {"ski_planner", "collections", "dataclasses", "datetime", "decimal"}
        allowed |= {"functools", "math", "os", "re", "unicodedata"}
        allowed |= {"array", "heapq"}  # lists of numbers: without open() there is no file
        for path in SOURCES:
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    self.assertLessEqual({a.name.split(".")[0] for a in node.names}, allowed)
                elif isinstance(node, ast.ImportFrom):
                    self.assertIn(node.module.split(".")[0], allowed, path.name)
                elif isinstance(node, ast.Name):
                    self.assertNotIn(node.id, {"print", "open"}, path.name)
                elif isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, {"now", "today", "utcnow"}, path.name)
        door = {"ski_planner.backcountry.view", "ski_planner.backcountry.feed"}
        others = sorted(PACKAGE.parent.rglob("*.py"))
        # Not an empty list, or this test would check nothing.
        self.assertGreater(len(others), len(SOURCES) + 10)
        self.assertEqual(len(SOURCES), 11)
        for path in others:
            if PACKAGE in path.parents:
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom) and "backcountry" in (node.module or ""):
                    self.assertIn(node.module, door, path.name)
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotIn("backcountry", {a.name for a in node.names}, path.name)
                elif isinstance(node, ast.Import):
                    used = {a.name for a in node.names if "backcountry" in a.name}
                    self.assertLessEqual(used, door, path.name)


def two_places(p, q=None, now=NOW, **changes) -> Inputs:
    """Place p with these levels, and place q at Low with complete data."""
    base = Inputs(
        [*p, *(q or [make.level("zone-q", 1)])],
        {"p": make.ground(), "q": make.ground()},
        {n: make.votes(read_at=now - HOUR) for n in "pq"},
    )
    return replace(base, **changes)


P_AND_Q = [make.place("p"), make.place("q")]


class TheLatestTime(unittest.TestCase):
    """The page can be late. The age of a read counts to the latest time that it can be."""

    def test_the_age_of_a_read(self):
        read = NOW - 2 * HOUR
        for latest, counts in ((NOW, True), (NOW + 4 * HOUR, True), (NOW + 5 * HOUR, False)):
            level = make.level("zone-p", 1, read_at=read, latest_now=latest)
            self.assertEqual(danger.fault(level, DAY, NOW) is None, counts, latest)
            if not counts:
                self.assertEqual(danger.fault(level, DAY, NOW), danger.OLD_READ)
        # An earlier time never makes a read newer.
        old = make.level("zone-p", 1, read_at=NOW - 7 * HOUR, latest_now=NOW - 5 * HOUR)
        self.assertEqual(danger.fault(old, DAY, NOW), danger.OLD_READ)
        on_map = danger.MapZone("sample-center", "zone-p", 1, read, NOW + 5 * HOUR)
        touches = make.place("p").touches
        self.assertFalse(danger.zones_are_on_map(touches, [on_map], NOW))
        known = replace(on_map, latest_now=NOW + 3 * HOUR)
        self.assertTrue(danger.zones_are_on_map(touches, [known], NOW))

    def test_a_latest_time_that_is_missing(self):
        """Nobody can tell then how old the read is. The clock of the page does not stand in."""
        touches = make.place("p").touches
        for latest in (None, "", NOW.isoformat(), NOW.replace(tzinfo=None), 0):
            level = make.level("zone-p", 1, latest_now=latest)
            self.assertEqual(danger.fault(level, DAY, NOW), danger.UNREADABLE, latest)
            on_map = danger.MapZone("sample-center", "zone-p", 1, NOW - HOUR, latest)
            self.assertFalse(danger.zones_are_on_map(touches, [on_map], NOW), latest)
            found = view.view(ON, P_AND_Q, lambda x=level: two_places([x]), DAY, NOW)
            items = {x["id"]: x for x in found["places"]}
            self.assertEqual((items["p"]["line"], items["p"]["rank"]), (None, None), latest)
            self.assertEqual(items["q"]["rank"], 1, latest)
            # A High with the same fault is not lost.
            high = make.level("zone-p", 4, latest_now=latest)
            found = view.view(ON, P_AND_Q, lambda x=high: two_places([x]), DAY, NOW)
            self.assertEqual(found["call"]["text"], "No call for this day", latest)
            self.assertEqual({x["rank"] for x in found["places"]}, {None}, latest)

    def test_the_second_check_needs_the_latest_time(self):
        inputs = simple_inputs()
        row = one(inputs)
        bare = replace(inputs.levels[0], latest_now=None)
        names = fault_names([row], replace(inputs, levels=[bare]))
        self.assertIn("danger_is_not_the_published_one", names)

    def test_the_second_check_looks_too(self):
        inputs = simple_inputs()
        row = one(inputs)
        late = replace(inputs.levels[0], latest_now=inputs.levels[0].read_at + 7 * HOUR)
        names = fault_names([row], replace(inputs, levels=[late]))
        self.assertIn("danger_is_not_the_published_one", names)


class HighWithNoPlace(unittest.TestCase):
    """A High that the app cannot place stops the call and each rank, and its
    rating does not show, because no line has it."""

    SEVEN = datetime(2027, 1, 16, 7, 0, tzinfo=place.danger.MOUNTAIN_TIME)

    def assert_no_call(self, found):
        self.assertEqual(found["call"]["text"], "No call for this day")
        self.assertEqual({x["rank"] for x in found["places"]}, {None})
        items = {x["id"]: x for x in found["places"]}
        self.assertEqual(items["p"]["not_placed"]["text"], words.HIGH_NOT_PLACED)
        self.assertEqual(items["p"]["not_placed"]["official_forecast"], make.LINK)
        self.assertIsNone(items["q"]["not_placed"])
        self.assertIsNone(items["p"]["line"])
        for source in (*found["call"]["not_placed"], *items["p"]["not_placed"]["sources"]):
            self.assertFalse({"rating", "danger"} & set(source))
            self.assertTrue(all(source.values()))
        for word in ("High", "Extreme"):
            self.assertNotIn(f'"{word}"', json.dumps(found))
        return items

    def test_a_high_from_noon_on_beside_a_moderate_of_the_morning(self):
        now, morning = self.SEVEN + 6 * HOUR, self.SEVEN - HOUR
        times = {
            "read_at": now - HOUR,
            "issued": morning,
            "valid_from": morning,
            "valid_to": self.SEVEN + 12 * HOUR,
        }
        noon = {**times, "issued": morning + 4 * HOUR, "valid_from": self.SEVEN + 5 * HOUR}
        levels = [make.level("zone-p", 2, **times), make.level("zone-p", 4, **noon)]
        inputs = two_places(levels, [make.level("zone-q", 1, **times)], now)
        items = self.assert_no_call(page(P_AND_Q, inputs, now=now))
        self.assertEqual(items["q"]["reasons"][0]["code"], "rank_held_back")
        self.assertEqual(items["q"]["line"]["published"]["word"], "Low")

    def test_a_high_with_no_terrain_data(self):
        inputs = two_places([make.level("zone-p", 4)], terrain={"q": make.ground()})
        found = page(P_AND_Q, inputs)
        self.assertEqual(found["call"]["text"], words.RANKED)
        items = {x["id"]: x for x in found["places"]}
        self.assertEqual((items["p"]["where"], items["p"]["rank"]), (place.AT_THE_END, None))
        self.assertEqual(items["p"]["reasons"][0]["code"], "terrain_no_data")
        self.assertEqual((items["q"]["reasons"], items["q"]["rank"]), ([], 1))
        # The line shows it, so no text says that the app can not place it.
        self.assertEqual(items["p"]["line"]["published"]["word"], "High")
        self.assertIsNone(items["p"]["not_placed"])
        self.assertEqual(found["call"]["not_placed"], [])
        self.assertIn("High", [c["rating"] for c in found["call"]["credits"]])

    def test_each_high_that_is_not_over_counts(self):
        for danger_, changes in (
            (4, {"read_at": NOW - 7 * HOUR}),
            (5, {"valid_from": NOW - 90 * HOUR}),
            (4, {"valid_to": NOW + HOUR}),
            (4, {"link": ""}),
            (4, {"valid_to": None}),
            (None, {"rating": "High"}),
            (3, {"rating": "Considerable to High"}),
        ):
            with self.subTest(changes=changes):
                inputs = two_places([make.level("zone-p", danger_, **changes)])
                self.assert_no_call(page(P_AND_Q, inputs))
        for danger_, changes in (
            (4, {"valid_from": NOW - 9 * HOUR, "valid_to": NOW}),
            (3, {"read_at": NOW - 7 * HOUR}),
        ):
            with self.subTest(changes=changes):
                found = page(P_AND_Q, two_places([make.level("zone-p", danger_, **changes)]))
                self.assertEqual([x["rank"] for x in found["places"]], [1, None])
                self.assertEqual(found["call"]["not_placed"], [])

    def test_what_may_be_shown_and_what_counts_are_two_questions(self):
        old = make.level("zone-p", 4, read_at=NOW - 7 * HOUR)
        self.assertTrue(danger.may_be_shown(old, NOW))
        self.assertEqual(danger.fault(old, DAY, NOW), "level_read_too_old")
        for bad in ({"link": ""}, {"valid_to": NOW}, {"danger": None}):
            self.assertFalse(danger.may_be_shown(replace(old, **bad), NOW), bad)

    def test_the_call_has_the_end_time_of_the_high(self):
        end = NOW + 5 * HOUR
        found = page(P_AND_Q, two_places([make.level("zone-p", 4, valid_to=end)]))
        self.assertEqual(found["call"]["not_placed"][0]["valid_to"], end.isoformat())
        placed = page(P_AND_Q[:1], two_places([make.level("zone-p", 4)]))
        self.assertEqual(placed["call"]["text"], "No call for this day")
        self.assertEqual(placed["call"]["credits"][0]["valid_to"], (NOW + 22 * HOUR).isoformat())
        # The read is one hour old, so in five hours it is too old.
        self.assertEqual(placed["call"]["remove_after"], (NOW + 5 * HOUR).isoformat())
        early = page(P_AND_Q, two_places([make.level("zone-p", 4, valid_to=NOW + HOUR)]))
        self.assertEqual(early["call"]["remove_after"], (NOW + HOUR).isoformat())

    def test_a_failed_check_or_a_broken_place_keeps_the_high(self):
        inputs = two_places([make.level("zone-p", 4)])
        whole, one_place = check.Faults(whole=("x",)), check.Faults({"p": ("x",)})
        for faults in (
            {"return_value": whole},
            {"return_value": one_place},
            {"side_effect": RuntimeError("x")},
        ):
            with unittest.mock.patch.object(check, "faults", **faults):
                found = page(P_AND_Q, inputs)
            self.assert_no_call(found)
            self.assertEqual({x["rank"] for x in found["places"]}, {None})
            lines = {x["id"]: x["line"] for x in found["places"]}
            self.assertIsNone(lines["p"])
            self.assertEqual(lines["q"] is None, faults.get("return_value") is not one_place)
        broken = replace(inputs, votes={**inputs.votes, "p": [None]})
        self.assert_no_call(page(P_AND_Q, broken))
        unread = replace(inputs, levels=[None, *inputs.levels])
        self.assert_no_call(page(P_AND_Q, unread))


class ZonesAreProven(unittest.TestCase):
    """A list of zones and bands by hand can miss the higher one."""

    def test_a_list_that_is_not_proven_gives_no_class_and_no_rank(self):
        self.assertFalse(place.Place("p", (), make.LINK).bands_proven)
        for proven in (False, None, 1, "yes"):
            border = replace(make.place("p"), bands_proven=proven)
            row = rows_of([border], simple_inputs())["p"]
            self.assertEqual((row.line, row.rank), (None, None))
            self.assertEqual(row.reasons, ("zones_not_proven",))

    def test_a_high_in_a_band_that_the_list_misses(self):
        border = replace(make.place("p"), bands_proven=False)
        levels = [make.level("zone-p", 1), make.level("zone-p", 4, make.BANDS[1])]
        found = page([border, make.place("q")], two_places(levels))
        self.assertEqual(found["call"]["text"], "No call for this day")
        self.assertEqual({x["rank"] for x in found["places"]}, {None})

    def test_no_code_says_that_a_list_is_proven(self):
        """Only the calculation from the zone map may do it, and the table has its answers. The
        same for the other two that loosen something."""
        found = []
        for path in sorted(PACKAGE.parent.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.keyword):
                    found.append((path.name, node.arg))
        for name in ("bands_proven", "incomplete"):
            self.assertEqual([x for x in found if x[1] == name], [("place_zones.py", name)])
        both = [("place_zones.py", "sources_not_read")] * 2
        said = ("place_zones.py", "view.py")  # view.py gives the words of it to the summary
        self.assertEqual(
            [x for x in found if x[1] == "sources_not_read" and x[0] in said[:1]], both
        )


class Contradictions(unittest.TestCase):
    """Values that cannot be true together are not known."""

    def test_the_class_the_slope_and_the_runout_fit(self):
        """The first match counts: missing, simple, slope above, 25, challenging and
        18, slope above not known, and all that is left is "No data"."""
        for model, slope, runout, fits in (
            (None, 30.0, True, False),
            (1, None, False, False),
            (1, 20.0, None, True),
            (3, 40.0, None, True),
            (3, 3.0, None, True),
            (2, 0.0, None, True),
            (1, 0.0, False, True),
            (1, 24.0, False, True),
            (2, 3.0, True, True),
            (3, 3.0, True, True),
            (2, 25.0, False, True),
            (3, 25.0, False, True),
            (3, 24.95, False, True),
            (3, 24.94, False, False),
            (2, 18.0, False, True),
            (2, 17.95, False, True),
            (2, 17.94, False, False),
            (3, 18.0, False, False),
            (2, 0.0, False, False),
        ):
            case = (model, slope, runout)
            above = {True: "yes", False: "no", None: "not known"}[runout]
            self.assertIs(cautions.terrain_fits(model, slope, above), fits, case)
            if model is None or slope is None:
                continue
            ground = make.ground(model, 1, slope, runout)
            if runout is None:
                ground = replace(ground, slope_above="not known")
            inputs = simple_inputs(terrain={"p": ground})
            row = one(inputs)
            self.assertEqual(row.line.terrain_class is not None, fits, case)
            self.assertEqual("terrain_no_data" in row.reasons, not fits, case)
            self.assertEqual(page([make.place("p")], inputs)["failed_checks"], [])

    def test_harder_terrain_always_has_a_caution_that_says_why(self):
        rng = random.Random(31)
        why = {"steep_ground", "slope_from_18", "slope_above"}
        for _ in range(ROUNDS * 4):
            ground = make.ground(
                rng.randint(1, 4), rng.randint(0, 4), rng.uniform(0, 45), rng.random() < 0.3
            )
            row = one(simple_inputs(terrain={"p": ground}))
            if row.line.terrain_class and row.line.found.model > terrain.SIMPLE:
                self.assertTrue(why & codes(row), ground)

    def test_simple_terrain_near_harder_terrain_does_not_contradict(self):
        base = make.ground(slope=10.0)
        near = replace(base, v3=with_cell(base.v3, 5, 8, 3))
        row = one(simple_inputs(terrain={"p": near}))
        self.assertEqual(row.line.terrain_class, terrain.CHALLENGING)

    def known(self, **changes):
        votes = list(make.votes())
        votes[1] = replace(votes[1], **changes)
        row = one(simple_inputs(votes={"p": votes}))
        known = "weather_not_known" not in {c.code for c in row.cautions}
        self.assertEqual(known, row.rank == 1)
        return known

    def test_snow_rain_and_water_of_one_vote(self):
        for snow, rain, water, known in (
            (0.0, 0.0, 60.0, False),
            (0.1, 0.0, 60.0, False),
            (0.0, 40.0, 0.0, False),
            (30.0, 0.0, 0.0, False),
            (30.0, 25.0, 25.0, False),
            (0.0, 0.0, 0.9, True),
            (0.0, 40.0, 40.0, True),
            (12.0, 5.0, 17.0, True),
        ):
            got = self.known(snow_cm=snow, corrected_snow_cm=snow, rain_mm=rain, water_mm=water)
            self.assertEqual(got, known, (snow, rain, water))

    def test_a_vote_is_for_this_day_its_hours_and_a_new_run(self):
        start, end = cautions.window(DAY)
        second = timedelta(seconds=1)
        for changes, known in (
            ({}, True),
            ({"ski_day": DAY + timedelta(days=1)}, False),
            ({"ski_day": None}, False),
            ({"window": cautions.window(DAY - timedelta(days=1))}, False),
            ({"window": (start + HOUR, end)}, False),
            ({"window": None}, False),
            ({"run": NOW - 24 * HOUR}, True),
            ({"run": NOW - 24 * HOUR - second}, False),
            ({"run": None}, False),
            ({"run": NOW - HOUR / 2}, False),  # after the read
            ({"run": (NOW - 7 * HOUR).replace(tzinfo=None)}, False),
        ):
            self.assertEqual(self.known(**changes), known, changes)
        self.assertEqual(cautions.RUN_MAX_AGE, open_meteo.RUN_MAX_AGE)

    def test_a_missing_weather_value_uses_the_careful_way(self):
        """Snow that is not known can move, and cold that is not known is cold."""
        votes = make.votes(snow_cm=None, corrected_snow_cm=None, wind_kmh=20.0)
        self.assertIn("wind_moves_snow", {c.code for c in cautions.of_weather(votes, DAY, NOW)})
        little = {"snow_cm": 2.0, "corrected_snow_cm": 2.0, "water_mm": 7.0}
        calm = {c.code for c in cautions.of_weather(make.votes(**little), DAY, NOW)}
        self.assertEqual(calm, set())
        for name in ("coldest_c", "wind_kmh", "rain_mm"):
            votes = make.votes(**{**little, name: None})
            codes = {c.code for c in cautions.of_weather(votes, DAY, NOW)}
            self.assertLessEqual({"new_snow", "weather_not_known"}, codes, name)

    def test_no_terrain_caution_without_a_published_danger(self):
        ground = {"p": make.ground(3, 3, 40.0, True)}
        both = {"steep_ground", "slope_above"}
        with_level = one(simple_inputs(terrain=ground))
        self.assertLessEqual(both, {c.code for c in with_level.cautions})
        for levels in ([], [make.level("zone-p", 1, read_at=NOW - 7 * HOUR)]):
            row = one(simple_inputs(terrain=ground, levels=levels))
            self.assertFalse(both & {c.code for c in row.cautions})


class SecondCheckLooksAgain(unittest.TestCase):
    def test_the_margin(self):
        base = make.ground()
        for r, c, needed in ((5, 10, True), (5, 0, True), (1, 5, True), (0, 0, False)):
            near = replace(base, v2=with_cell(base.v2, r, c, 3))
            inputs = simple_inputs(terrain={"p": near})
            row = one(inputs)
            self.assertEqual(row.line.terrain_class, 2 if needed else 1, (r, c))
            easier = replace(row, line=replace(row.line, terrain_class=1))
            found = fault_names([easier], inputs)
            self.assertEqual("class_is_too_easy" in found, needed, (r, c))

    def test_a_caution_that_is_missing(self):
        rng = random.Random(21)
        seen = set()
        for _ in range(60):
            places, inputs = random_inputs(rng)
            row = rows_of(places, inputs)["p"]
            exact = check._missing_cautions(replace(row, cautions=()), inputs, DAY, NOW)
            self.assertLessEqual(exact, {c.code for c in row.cautions})
            for lost in exact:
                seen.add(lost)
                less = tuple(c for c in row.cautions if c.code != lost)
                found = fault_names([replace(row, cautions=less)], inputs)
                self.assertIn("caution_is_missing", found, lost)
        votes = make.votes()[:4]
        inputs = simple_inputs(votes={"p": votes})
        found = fault_names([replace(one(inputs), cautions=())], inputs)
        self.assertIn("caution_is_missing", found)
        self.assertEqual(seen, set(cautions.NUMBERS) - {"cold", "weather_not_known"})


class DaysAndIds(unittest.TestCase):
    def test_no_rank_for_a_day_that_is_over(self):
        end = datetime(2027, 1, 16, 17, 0, tzinfo=place.danger.MOUNTAIN_TIME)
        for now, rank, text in (
            (end - timedelta(seconds=1), 1, words.RANKED),
            (end, None, "This ski day is over"),
            (end + 30 * HOUR, None, "This ski day is over"),
        ):
            level = make.level("zone-p", 1, valid_to=NOW + 60 * HOUR, read_at=now - HOUR)
            inputs = simple_inputs(levels=[level], votes={"p": make.votes(read_at=now)})
            found = page([make.place("p")], inputs, now=now)
            self.assertEqual((found["places"][0]["rank"], found["call"]["text"]), (rank, text))

    def test_two_places_with_one_id_are_refused(self):
        for setting in (ON, Settings()):
            with self.assertRaises(ValueError):
                page([make.place("p"), make.place("p")], simple_inputs(), setting)

    def test_a_forecast_that_ends_at_noon_is_out(self):
        noon = datetime(2027, 1, 16, 12, 0, tzinfo=place.danger.MOUNTAIN_TIME)
        found = page(
            [make.place("p")], simple_inputs(levels=[make.level("zone-p", 1, valid_to=noon)])
        )
        self.assertNotIn("not out yet", json.dumps(found))
        self.assertEqual(found["places"][0]["reasons"][0]["code"], "level_ends_too_early")


class Sample(unittest.TestCase):
    def test_the_sample_files_are_the_output_of_the_code(self):
        for path, text in make.documents().items():
            self.assertEqual(path.read_text(), text, "run tests/backcountry_sample.py")
            self.assertIn("SAMPLE DATA", json.loads(text)["sample"])

    def test_the_random_places_reach_each_case(self):
        """The properties above say little if the inputs are all alike."""
        rng = random.Random(16)
        where, classes, codes, ranks = set(), [], set(), set()
        for _ in range(200):
            places, inputs = random_inputs(rng)
            for row in rows_of(places, inputs).values():
                where.add(row.where)
                classes.append(row.line.terrain_class)
                ranks.add(row.rank)
                codes |= {c.code for c in row.cautions}
        self.assertEqual(where, {place.RANKED, place.AT_THE_END})
        self.assertEqual(set(classes), {1, 2, 3})
        self.assertGreater(min(classes.count(k) for k in (1, 2, 3)), 50)
        self.assertLessEqual({1, 2, 3, None}, ranks)
        self.assertEqual(len(codes), 9)
        self.assertEqual(len(CENTERS), 5)


class EachHighIsFound(unittest.TestCase):
    """A High never hides behind a name, a list or a kind of number."""

    LOW = make.level("zone-p", 1)

    def assert_stops(self, inputs, places=P_AND_Q, msg=None):
        found = page(places, inputs)
        self.assertEqual(found["call"]["text"], "No call for this day", msg)
        self.assertEqual({x["rank"] for x in found["places"]}, {None}, msg)

    def test_a_band_or_a_zone_with_a_name_that_is_not_known(self):
        for changes in (
            {"band": "alpine"},
            {"band": "Below_Treeline "},
            {"band": ""},
            {"band": None},
            {"zone": "Zone-P "},
            {"zone": ""},
            {"zone": None},
        ):
            high = replace(make.level("zone-p", 4), **changes)
            self.assert_stops(two_places([self.LOW, high]), msg=changes)
            # Below High it does not stop the call, but it gives no level.
            low = replace(high, danger=3, rating="Considerable")
            items = {x["id"]: x for x in page(P_AND_Q, two_places([self.LOW, low]))["places"]}
            self.assertIsNone(items["p"]["line"], changes)
            self.assertIn("level_name_not_known", {x["code"] for x in items["p"]["reasons"]})

    def test_a_known_band_that_the_place_does_not_touch(self):
        other = make.level("zone-p", 4, make.BANDS[2])
        self.assertEqual(rows_of(P_AND_Q, two_places([self.LOW, other]))["p"].rank, 1)
        elsewhere = make.level("zone-x", 4, "alpine")
        self.assertEqual(rows_of(P_AND_Q, two_places([self.LOW, elsewhere]))["p"].rank, 1)

    def test_a_list_that_is_empty_or_not_proven_or_not_readable(self):
        """Each High of the centers of the place counts. No center: each High."""
        far = make.level("zone-x", 4)
        touch = make.place("p").touches[0]
        good = make.place("p")
        for bad, same_center, other_center in (
            (replace(good, touches=()), True, True),
            (replace(good, touches=None), True, True),
            (replace(good, touches=(None,)), True, True),
            (replace(good, touches=(replace(touch, centers=()),)), True, True),
            (replace(good, touches=(replace(touch, centers="sample-center"),)), True, True),
            (replace(good, touches=(replace(touch, centers=(None,)),)), True, True),
            (replace(good, bands_proven=False), True, False),
            (replace(good, touches=(replace(touch, band="alpine"),)), True, False),
            (replace(good, touches=(replace(touch, zone=" "),)), True, False),
            (good, False, False),
        ):
            for center, stops in (
                ("sample-center", same_center),
                (" Sample-Center", same_center),
                (None, same_center),
                ("other-center", other_center),
            ):
                inputs = two_places([self.LOW, replace(far, center=center)])
                found = page([bad, make.place("q")], inputs)
                text = found["call"]["text"]
                self.assertEqual(text == "No call for this day", stops, (bad.touches, center))

    def test_a_place_with_a_band_that_is_not_known_is_not_proven(self):
        touch = make.place("p").touches[0]
        bad = replace(make.place("p"), touches=(touch, replace(touch, band="alpine")))
        row = rows_of([bad], simple_inputs())["p"]
        self.assertIsNone(row.line)
        self.assertIn("zones_not_proven", row.reasons)

    def test_a_zone_with_a_new_name(self):
        """The center calls the zone "p north" now, so the place has no reading."""
        renamed = make.level("p north", 4)
        self.assert_stops(two_places([renamed]))
        self.assert_stops(two_places([replace(renamed, rating="Extreme", danger=5)]))
        # A reading that is over is no live reading.
        over = replace(self.LOW, valid_from=NOW - 30 * HOUR, valid_to=NOW - HOUR)
        self.assert_stops(two_places([over, renamed]))
        # With a live reading of its zone, a High somewhere else is not its own.
        self.assertEqual(rows_of(P_AND_Q, two_places([self.LOW, renamed]))["p"].rank, 1)
        # Of two touched zones, one is not read.
        touches = (
            *make.place("p").touches,
            danger.Touch("zone-r", make.BANDS[0], ("sample-center",)),
        )
        border = replace(make.place("p"), touches=touches)
        self.assert_stops(two_places([self.LOW, renamed]), [border, make.place("q")])

    def test_a_held_high_in_another_band_is_no_reading_of_the_zone(self):
        """The old High of a band that the place does not touch only shows that
        nobody could read the newest forecast. The zone can have a new name."""
        held = make.level("zone-p", 4, band=make.BANDS[2], newest_not_read=True)
        renamed = make.level("p north", 4)
        self.assert_stops(two_places([held, renamed]))
        for changes in ({"danger": None, "rating": "High", "band": ""}, {"rating": "Low"}):
            self.assert_stops(two_places([replace(held, **changes), renamed]), msg=changes)

    def test_a_guess_is_not_called_a_rating_of_the_center(self):
        guess = make.level(
            "zone-p", None, band="", rating="High", newest_not_read=True, is_guess=True
        )
        real = make.level("zone-p", 4, band="alpine")

        def text(*levels):
            found = page(P_AND_Q, two_places(list(levels)))
            self.assertEqual(found["call"]["text"], "No call for this day")
            return next(x for x in found["places"] if x["id"] == "p")["not_placed"]["text"]

        self.assertEqual(
            text(guess),
            "The newest forecast could not be read. It may hold a High rating. "
            "Read the official forecast",
        )
        self.assertIn("The center has a newer or higher rating", text(real))
        self.assertIn("The center has a newer or higher rating", text(guess, real))

    def test_a_number_as_the_rating(self):
        for rating in ("4", "5", "4 - High", "level 4"):
            level = replace(self.LOW, danger=None, rating=rating)
            self.assertTrue(danger.may_be_high(level, DAY, NOW), rating)
            self.assert_stops(two_places([level]), msg=rating)
        for rating in ("3", "Low", "40", "0.4"):
            level = replace(self.LOW, danger=None, rating=rating)
            self.assertFalse(danger.may_be_high(level, DAY, NOW), rating)

    def test_a_high_with_a_date_that_no_clock_can_hold(self):
        """The change to UTC fails for these dates. The High still counts."""
        west = timezone(timedelta(hours=-8))
        east = timezone(timedelta(hours=8))
        last, first = datetime(9999, 12, 31, 23, tzinfo=west), datetime(1, 1, 1, tzinfo=east)
        for changes in ({"valid_to": last}, {"valid_from": first}, {"issued": first}):
            high = make.level("zone-p", 4, **changes)
            self.assert_stops(two_places([high]), msg=changes)
            # The other zone keeps its line.
            items = {x["id"]: x for x in page(P_AND_Q, two_places([high]))["places"]}
            self.assertIsNotNone(items["q"]["line"], changes)

    def test_high_and_extreme_by_number_only(self):
        for value in (4, 5, 4.0, 5.0, "4", "5", " 4 ", "4.0", "5 - Extreme", Decimal(4)):
            level = replace(self.LOW, danger=value, rating="")
            self.assertTrue(danger.may_be_high(level, DAY, NOW), value)
            self.assertIsNotNone(danger.fault(level, DAY, NOW), value)
            self.assert_stops(two_places([level]), msg=value)
        for value in (1, 3, 0, -1, None, True, "3", "14", "0.4", "", 3.0, float("nan"), [4]):
            level = replace(self.LOW, danger=value, rating="")
            self.assertFalse(danger.may_be_high(level, DAY, NOW), value)


class AZoneOnTheMap(unittest.TestCase):
    """The map of the center has the zone with a level below High, and there is
    no reading of it. Then only the place itself has no level. The wide stop
    stays for each High that can be the one of the place."""

    ON_MAP = danger.MapZone("sample-center", "zone-p", 2, NOW - HOUR, NOW)
    HIGH_OF_Q = make.level("zone-q", 4)

    def look(self, levels, on_map=(ON_MAP,), places=None, q=()):
        inputs = replace(two_places(levels, q), zones_on_map=on_map)
        places = places or [*P_AND_Q, make.place("r")]
        ground = {**inputs.terrain, "r": make.ground()}
        votes = {**inputs.votes, "r": make.votes()}
        inputs = replace(inputs, terrain=ground, votes=votes)
        found = page(places, inputs)
        return found, {x["id"]: x for x in found["places"]}

    def test_only_the_place_loses_its_level(self):
        low = make.level("zone-r", 1)
        found, items = self.look([low], q=[self.HIGH_OF_Q])
        self.assertEqual(found["call"]["text"], words.RANKED)
        self.assertEqual((items["p"]["line"], items["p"]["rank"]), (None, None))
        self.assertEqual(items["p"]["reasons"][0]["code"], "level_not_read")
        self.assertEqual(items["r"]["rank"], 1)
        self.assertEqual(items["q"]["where"], "high_or_extreme")
        # Without the map, the High of the other zone stops the call, as before.
        found, _ = self.look([low], on_map=(), q=[self.HIGH_OF_Q])
        self.assertEqual(found["call"]["text"], "No call for this day")

    def assert_stops(self, levels, msg=None, **more):
        found, items = self.look([make.level("zone-r", 1), *levels], **more)
        self.assertEqual(found["call"]["text"], "No call for this day", msg)
        self.assertEqual({x["rank"] for x in items.values()}, {None}, msg)

    def test_a_high_under_a_new_name_still_stops_the_call(self):
        """Also when the old name is still on the map with its old level."""
        for name in ("p north", "Zone-P ", "", None, 7, ["zone-q"]):
            self.assert_stops([make.level(name, 4)], msg=name)
            self.assert_stops([make.level(name, 4)], msg=name, q=[self.HIGH_OF_Q])

    def test_a_high_of_the_zone_itself_still_stops_the_call(self):
        """The map can be lower than the bands, or the answer can be unreadable."""
        for level in (
            make.level("zone-p", 5, band="alpine"),
            make.level("zone-p", None, band="", rating="High"),
            make.level("zone-p", 4, read_at=NOW - 7 * HOUR),
        ):
            self.assert_stops([level], msg=level.band)

    def test_a_map_that_proves_nothing(self):
        """Old, of another center, High, or with a level that is no whole number
        of the scale."""
        for changes in (
            {"read_at": NOW - 7 * HOUR},
            {"read_at": NOW + HOUR},
            {"read_at": None},
            {"center": "other-center"},
            {"zone": "zone-P"},
            {"danger": 4},
            {"danger": 0},
            {"danger": -1},
            {"danger": 2.0},
            {"danger": "2"},
            {"danger": True},
            {"danger": None},
        ):
            on_map = (replace(self.ON_MAP, **changes),)
            self.assert_stops([], msg=changes, on_map=on_map, q=[self.HIGH_OF_Q])
        for on_map in (None, 3, (None,)):
            self.assert_stops([], msg=on_map, on_map=on_map, q=[self.HIGH_OF_Q])

    def test_each_zone_of_the_place_must_be_on_the_map(self):
        touch = danger.Touch("zone-s", make.BANDS[0], ("sample-center",))
        border = replace(make.place("p"), touches=(*make.place("p").touches, touch))
        places = [border, make.place("q"), make.place("r")]
        self.assert_stops([], places=places, q=[self.HIGH_OF_Q])


class PlacesWithoutACenter(unittest.TestCase):
    """No center publishes a forecast there. In doubt, a High can be its own."""

    PROOF = place.NoCenterProof("https://example.org/sample-zones", date(2027, 1, 2), True)
    FAR = place.Place("p", (), make.LINK, forecast="none", no_center_proof=PROOF)

    def look(self, item):
        high = make.level("zone-x", 4)
        inputs = two_places([high])
        found = page([item, make.place("q")], inputs)
        return found, {x["id"]: x for x in found["places"]}

    def test_with_the_proof_a_high_far_away_is_not_its_own(self):
        found, items = self.look(self.FAR)
        self.assertEqual(found["call"]["text"], words.RANKED)
        self.assertEqual(items["q"]["rank"], 1)
        p = items["p"]
        self.assertEqual((p["line"], p["rank"], p["not_placed"]), (None, None, None))
        self.assertEqual(p["where"], "not_ranked")
        self.assertEqual(p["reasons"][0]["code"], "no_center")
        self.assertIn("no center publishes a forecast", p["reasons"][0]["text"])
        self.assertIn("does not mean that the danger is less", p["reasons"][0]["text"])
        self.assertFalse({"steep_ground", "slope_above"} & {c["code"] for c in p["cautions"]})
        self.assertEqual(found["failed_checks"], [])

    def test_a_proof_counts_for_one_season(self):
        """From 1 October to the next one, by the clock of the mountains."""
        for read_on, now, counts in (
            (date(2026, 10, 1), NOW, True),
            (date(2026, 9, 30), NOW, False),
            (date(2027, 1, 15), NOW, True),  # today: it is 20:00 on 15 January there
            (date(2027, 1, 16), NOW, False),
            (date(2026, 10, 1), datetime(2027, 10, 1, 6, 59, tzinfo=UTC), True),
            (date(2026, 10, 1), datetime(2027, 10, 1, 7, 1, tzinfo=UTC), False),
        ):
            item = replace(self.FAR, no_center_proof=replace(self.PROOF, read_on=read_on))
            self.assertIs(place.has_no_center(item, now), counts, (read_on, now))

    def test_all_else_is_not_known(self):
        touch = make.place("p").touches
        for changes in (
            {"forecast": "not_known"},
            {"forecast": "published"},
            {"forecast": "None"},
            {"forecast": "none "},
            {"forecast": ""},
            {"forecast": None},
            {"no_center_proof": None},
            {"no_center_proof": replace(self.PROOF, outside_all_zones=False)},
            {"no_center_proof": replace(self.PROOF, outside_all_zones="yes")},
            {"no_center_proof": replace(self.PROOF, source="")},
            {"no_center_proof": replace(self.PROOF, source=None)},
            {"no_center_proof": replace(self.PROOF, read_on=None)},
            {"no_center_proof": replace(self.PROOF, read_on="2027-01-02")},
            {"no_center_proof": replace(self.PROOF, read_on=DAY + timedelta(days=1))},
            {"no_center_proof": replace(self.PROOF, read_on=date(2026, 9, 30))},
            {"no_center_proof": replace(self.PROOF, read_on=date(2026, 1, 2))},
            *(
                {"no_center_proof": replace(self.PROOF, source=source)}
                for source in (
                    "https://",
                    "https:///zones",
                    "https://?zones",
                    "https://zones",
                    "https://.org/zones",
                    "https://example..org/zones",
                    "https://exa mple.org/zones",
                    "https://[/zones",
                    "http://example.org/zones",
                    "https://example.org:port/zones",
                )
            ),
            {"touches": touch},
            {"touches": touch, "bands_proven": True},
            {"touches": None},
        ):
            item = replace(self.FAR, **changes)
            self.assertFalse(place.has_no_center(item, NOW), changes)
            found, items = self.look(item)
            self.assertEqual(found["call"]["text"], "No call for this day", changes)
            self.assertNotIn("no_center", {x["code"] for x in items["p"]["reasons"]})
        self.assertEqual(place.Place("p", (), make.LINK).forecast, "not_known")


class OtherDays(unittest.TestCase):
    """A reading that is apart from the ski day says nothing about it."""

    END = NOW + 21 * HOUR  # 17:00 on the ski day

    def test_yesterday_and_tomorrow_beside_a_good_level(self):
        good = make.level("zone-p", 2)
        for number in range(1, 6):
            for changes in (
                {"valid_from": self.END, "valid_to": self.END + 24 * HOUR},
                {"valid_from": NOW - 30 * HOUR, "valid_to": NOW},
            ):
                other = make.level("zone-p", number, **changes, issued=NOW - 30 * HOUR)
                found = page(P_AND_Q, two_places([good, other]))
                items = {x["id"]: x for x in found["places"]}
                self.assertEqual(items["p"]["line"]["published"]["danger"], 2)
                self.assertEqual(items["p"]["line"]["conflicts"], [])
                self.assertEqual((items["p"]["rank"], items["q"]["rank"]), (2, 1))
                self.assertEqual(found["failed_checks"], [])

    def test_a_reading_that_overlaps_stays(self):
        good = make.level("zone-p", 1)
        second = timedelta(seconds=1)
        for changes in (
            {"valid_from": self.END - second, "valid_to": self.END + 24 * HOUR},
            {"valid_from": NOW - 30 * HOUR, "valid_to": NOW + second},
        ):
            for number in (3, 4):
                other = make.level("zone-p", number, **changes)
                found = page(P_AND_Q, two_places([good, other]))
                self.assertIsNone({x["id"]: x for x in found["places"]}["p"]["line"])
                self.assertEqual(found["call"]["text"] == "No call for this day", number == 4)

    def test_times_that_nobody_can_read_are_never_apart(self):
        after = self.END + HOUR
        for start, end in ((after, None), (after, NOW - HOUR), (None, None), (after, after)):
            high = make.level("zone-p", 4, valid_from=start, valid_to=end)
            self.assertFalse(danger.is_apart(high, DAY, NOW))
            found = page(P_AND_Q, two_places([make.level("zone-p", 1), high]))
            self.assertEqual(found["call"]["text"], "No call for this day")

    def test_only_a_reading_that_is_apart_says_why(self):
        for changes, code in (
            ({"valid_from": self.END, "valid_to": self.END + HOUR}, "level_starts_too_late"),
            ({"valid_to": NOW - HOUR / 2}, "level_expired"),
        ):
            row = one(simple_inputs(levels=[make.level("zone-p", 1, **changes)]))
            self.assertEqual(row.reasons, (code,))


class AgesAreTrueHours(unittest.TestCase):
    def test_the_age_of_the_issue_time(self):
        second = timedelta(seconds=1)
        for issued, reasons in (
            (NOW - 72 * HOUR, ()),
            (NOW - 72 * HOUR - second, ("level_issued_too_long_ago",)),
        ):
            level = make.level("zone-p", 1, issued=issued)
            self.assertEqual(one(simple_inputs(levels=[level])).reasons, reasons)

    def test_a_clock_change_does_not_change_an_age(self):
        """In local time, 00:30 to 05:45 looks like 5:15 hours. When the clock
        goes back in between, it is 6:15 hours."""
        zone = danger.MOUNTAIN_TIME
        for day, read, now, code in (
            (date(2026, 11, 1), (2026, 11, 1, 0, 30), (2026, 11, 1, 5, 45), "level_read_too_old"),
            (date(2027, 3, 14), (2027, 3, 13, 23, 0), (2027, 3, 14, 5, 30), None),
        ):
            read, now = datetime(*read, tzinfo=zone), datetime(*now, tzinfo=zone)
            times = {
                "issued": read,
                "read_at": read,
                "valid_from": read,
                "valid_to": read + 24 * HOUR,
            }
            level = make.level("zone-p", 1, **times)
            self.assertEqual(danger.fault(level, day, now), code)
            for at in (now, now.astimezone(UTC)):
                votes = make.votes(ski_day=day, window=cautions.window(day), read_at=read)
                inputs = simple_inputs(levels=[level], votes={"p": votes})
                found = page([make.place("p")], inputs, day=day, now=at)
                self.assertEqual(found["failed_checks"], [])
                self.assertEqual(found["places"][0]["rank"], None if code else 1)
        vote = make.votes()[0]
        run, now = (
            datetime(2026, 10, 31, 6, 0, tzinfo=zone),
            datetime(2026, 11, 1, 5, 30, tzinfo=zone),
        )
        self.assertTrue(cautions.is_old(replace(vote, run=run, read_at=now), now))

    def test_no_list_of_levels_is_no_data(self):
        for levels in (None, 7):
            found = page([make.place("p")], simple_inputs(levels=levels))
            self.assertEqual(found["places"][0]["reasons"][0]["code"], "level_not_read")
            self.assertEqual(found["call"]["text"], words.NO_RANK)
            self.assertEqual(found["failed_checks"], [])
        lost = view.view(ON, [make.place("p")], lambda: None, DAY, NOW)
        self.assertEqual(lost["failed_checks"], ["inputs_not_loaded"])
        once = simple_inputs(levels=iter([make.level("zone-p", 1), make.level("zone-q", 4)]))
        last = page(P_AND_Q, once)["places"][-1]  # the High was not lost
        self.assertEqual((last["id"], last["line"]["published"]["danger"]), ("q", 4))


class OneRoundingAndOneVoteRule(unittest.TestCase):
    def test_the_slope_rounds_once(self):
        for slope, code in (
            (17.94, None),
            (17.95, "slope_from_18"),
            (18.0, "slope_from_18"),
            (24.94, "slope_from_18"),
            (24.95, "steep_ground"),
            (24.99, "steep_ground"),
        ):
            for model in (1, 2, 3):
                inputs = two_places(
                    [make.level("zone-p", 1)],
                    terrain={"p": make.ground(model, 1, slope), "q": make.ground()},
                )
                self.assertEqual(page(P_AND_Q, inputs)["failed_checks"], [], (slope, model))
            row = one(simple_inputs(terrain={"p": make.ground(slope=slope)}))
            self.assertEqual(codes(row), {code} - {None}, slope)

    def test_a_vote_more_than_the_five(self):
        more = replace(make.votes()[0], center="nbm")
        for extra, known in ((more, True), (replace(more, wind_kmh=None), False)):
            inputs = simple_inputs(votes={"p": (*make.votes(), extra)})
            found = page([make.place("p")], inputs)
            self.assertEqual(found["failed_checks"], [])
            self.assertEqual(found["places"][0]["rank"], 1 if known else None)
        inputs = simple_inputs(votes={"p": (*make.votes()[:4], more)})
        self.assertIn("weather_not_known", codes(one(inputs)))

    def test_a_fault_of_one_place_holds_back_its_line_and_each_rank(self):
        names = ("p", "q", "r")
        places = [make.place(n) for n in names]
        inputs = Inputs(
            [make.level("zone-" + n, d) for n, d in zip(names, (1, 2, 4), strict=True)],
            {n: make.ground() for n in names},
            {n: make.votes() for n in names},
        )
        real = check._missing_cautions

        def missing(row, *rest):
            return {"new_snow"} if row.place.id == "p" else real(row, *rest)

        def breaks(row, *rest):
            if row.place.id == "p":
                raise RuntimeError("Considerable")
            return real(row, *rest)

        for fake, name in ((missing, "caution_is_missing"), (breaks, "check_not_finished")):
            with unittest.mock.patch.object(check, "_missing_cautions", fake):
                found = page(places, inputs)
            self.assertEqual(found["failed_checks"], [name])
            self.assertEqual([x["id"] for x in found["places"]], ["r", "p", "q"])
            r, p, q = found["places"]
            self.assertEqual({x["rank"] for x in found["places"]}, {None})
            self.assertIsNone(p["line"])
            self.assertEqual(p["cautions"], [])
            self.assertEqual(p["reasons"][0]["code"], "check_failed")
            self.assertEqual(q["line"]["published"]["danger"], 2)
            self.assertEqual([x["code"] for x in q["reasons"]], ["rank_check_failed"])
            self.assertEqual(r["where"], "high_or_extreme")
            self.assertEqual(found["call"]["text"], "No call for this day")


class TheCallEndsWithItsRanks(unittest.TestCase):
    def test_the_end_of_each_rank_is_in_the_call(self):
        """The weather of one place is too old in one hour, all else is later."""
        old = make.votes(read_at=NOW - 11 * HOUR)
        inputs = two_places([make.level("zone-p", 1)], votes={"p": make.votes(), "q": old})
        found = page(P_AND_Q, inputs)
        self.assertEqual(found["call"]["text"], words.RANKED)
        self.assertEqual(found["call"]["remove_after"], (NOW + HOUR).isoformat())
        ends = {x["line"]["remove_rank_after"] for x in found["places"]}
        self.assertEqual(found["call"]["remove_after"], min(ends))

    def test_the_end_of_the_ski_day_is_in_the_call(self):
        end = NOW + 21 * HOUR
        now = end - HOUR
        level = make.level("zone-p", 1, read_at=now, valid_to=end + 9 * HOUR)
        inputs = simple_inputs(levels=[level], votes={"p": make.votes(read_at=now)})
        found = page([make.place("p")], inputs, now=now)
        self.assertEqual(found["call"]["remove_after"], end.isoformat())


class HarderTerrainNear(unittest.TestCase):
    """The caution for harder terrain within 120 m."""

    def near(self, r, c, value=3, **changes):
        base = make.ground(**changes)
        return replace(base, v3=with_cell(base.v3, r, c, value))

    def test_flat_ground_near_complex_terrain_is_not_first(self):
        ground = {"p": self.near(5, 8, slope=5.0), "q": make.ground(slope=26.0)}
        rows = rows_of(P_AND_Q, two_places([make.level("zone-p", 1)], terrain=ground))
        self.assertEqual(codes(rows["p"]), {"harder_terrain_near"})
        self.assertEqual((rows["p"].rank, rows["q"].rank), (1, 1))

    def test_the_distance_decides(self):
        # The place is rows and columns 4 to 6. A cell five steps away is 120 m off.
        for r, c, value, is_near in (
            (5, 10, 3, True),
            (5, 10, 2, True),
            (5, 10, None, True),
            (5, 10, 1, False),
            (0, 0, 3, False),
            (5, 5, 3, True),  # in the place itself: 0 m
        ):
            row = one(simple_inputs(terrain={"p": self.near(r, c, value, slope=26.0)}))
            self.assertEqual("harder_terrain_near" in codes(row), is_near, (r, c, value))

    def test_a_place_of_one_cell(self):
        for value, is_near in ((2, True), (1, False)):
            ground = self.near(5, 5, value, slope=26.0)
            inside = [[(r, c) == (5, 5) for c in range(make.SIZE)] for r in range(make.SIZE)]
            row = one(simple_inputs(terrain={"p": replace(ground, inside=inside)}))
            self.assertEqual("harder_terrain_near" in codes(row), is_near)

    def test_harder_ground_in_the_place_is_never_better_than_beside_it(self):
        beside = one(simple_inputs(terrain={"p": self.near(5, 8, 2, slope=26.0)}))
        inside = one(simple_inputs(terrain={"p": self.near(5, 5, 2, slope=26.0)}))
        self.assertLessEqual(place.order(beside), place.order(inside))

    def test_the_check_wants_it_and_one_switch_takes_it_out(self):
        inputs = simple_inputs(terrain={"p": self.near(5, 8)})
        row = one(inputs)
        self.assertIn("caution_is_missing", fault_names([replace(row, cautions=())], inputs))
        with unittest.mock.patch.object(shared, "HARDER_NEAR_ADDS_A_CAUTION", False):
            found = page([make.place("p")], inputs)
        self.assertEqual(found["failed_checks"], [])
        self.assertEqual(found["places"][0]["cautions"], [])

    def test_no_terrain_caution_beside_a_missing_cell(self):
        ground = make.ground(2, 2, 40.0, True)
        ground = replace(ground, v3=with_cell(ground.v3, 5, 5, None))
        row = one(simple_inputs(terrain={"p": ground}))
        self.assertEqual((row.line.terrain_class, row.cautions), (None, ()))
        self.assertEqual(row.reasons, ("terrain_no_data",))


class SecondCheckOnItsOwn(unittest.TestCase):
    """The check gets a good result and inputs that do not allow it."""

    def names(self, row=None, inputs=None, **changes):
        now = changes.pop("now", NOW)
        base = simple_inputs(**changes) if inputs is None else inputs
        return fault_names([row or one(simple_inputs())], base, now=now)

    def test_a_good_result_has_no_fault(self):
        self.assertEqual(self.names(), [])

    def test_the_zones_must_be_proven(self):
        row = one(simple_inputs())
        for proven in (False, None, 1):
            wrong = replace(row, place=replace(row.place, bands_proven=proven))
            self.assertIn("danger_is_not_the_published_one", self.names(wrong))

    def test_a_level_that_does_not_count(self):
        for changes in (
            {"valid_from": NOW - 51 * HOUR},  # 73 hours in all
            {"issued": NOW - 73 * HOUR},
            {"read_at": NOW - 7 * HOUR},
            {"valid_from": NOW + 12 * HOUR},
            {"valid_to": NOW + 20 * HOUR},
        ):
            levels = [make.level("zone-p", 1, **changes)]
            self.assertIn("danger_is_not_the_published_one", self.names(levels=levels), changes)
        beside = [make.level("zone-p", 1), make.level("zone-p", 3, "alpine")]
        self.assertIn("danger_is_not_the_published_one", self.names(levels=beside))

    def test_the_slope_and_the_runout_must_fit_the_class(self):
        for model, slope, runout, is_wrong in (
            (2, 17.9, False, True),
            (2, 17.95, False, False),
            (3, 24.9, False, True),
            (3, 24.95, False, False),
            (3, 5.0, True, False),
            (2, 40.0, None, False),
            (3, 5.0, None, False),  # nobody knows that it does not fit
        ):
            ground = make.ground(model, 1, slope, runout)
            if runout is None:
                ground = replace(ground, slope_above="not known")
            row = one(simple_inputs())
            row = replace(row, line=replace(row.line, terrain_class=3))
            found = self.names(row, terrain={"p": ground})
            self.assertEqual("class_is_too_easy" in found, is_wrong, (model, slope, runout))

    def test_a_reading_of_a_band_that_the_place_does_not_touch(self):
        """It has no end time. The rules do not use it, so the check does not."""
        place_ = make.place("p", make.BANDS[1:2])
        good = make.level("zone-p", 1, make.BANDS[1])
        for changes in ({"valid_to": None}, {"valid_from": None}, {"danger": None}):
            other = replace(make.level("zone-p", 2, make.BANDS[2]), **changes)
            found = page([place_, make.place("q")], two_places([good, other]))
            self.assertEqual(found["failed_checks"], [], changes)
            self.assertEqual([x["rank"] for x in found["places"]], [1, 1], changes)

    def test_the_cell_size(self):
        for size in (10.0, 1000.0):
            ground = replace(make.ground(), cell_m=size)
            self.assertIn("class_is_too_easy", self.names(terrain={"p": ground}))

    def test_a_past_day(self):
        self.assertIn("rank_for_a_past_day", self.names(now=NOW + 21 * HOUR))
        self.assertNotIn("rank_for_a_past_day", self.names(now=NOW + 21 * HOUR - HOUR / 60))

    def test_a_rank_beside_a_high_that_has_no_place(self):
        rows = [one(simple_inputs()), place.unreadable(make.place("q"), high=(make.level("z", 4),))]
        self.assertEqual(
            check.faults(rows, simple_inputs(), DAY, NOW).whole,
            ("rank_beside_a_high_that_has_no_place",),
        )


if __name__ == "__main__":
    unittest.main()
