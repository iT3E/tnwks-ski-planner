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
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import chain
from pathlib import Path

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON, ROOT

from ski_planner import forbidden_words, open_meteo
from ski_planner.backcountry import cautions, check, danger, place, terrain, view, words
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
        # Harder terrain with no steep ground is a contradiction.
        slope = rng.uniform(0 if top == 1 else 25, 60)
        base = make.ground(slope=slope, runout=rng.random() < 0.3)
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


class BothPartsOrNeither(unittest.TestCase):
    """Rule 1."""

    def test_a_line_has_both_parts(self):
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
                if item["id"] == "p" and kind < 2:
                    self.assertIsNone(line)
                else:
                    self.assertIn(line["terrain"]["class"], terrain.NAMES.values())
                    self.assertIn(line["published"]["danger"], danger.WORDS)
                    self.assertTrue(line["published"]["valid_to"])

    def test_without_a_line_no_class_and_no_level_is_in_the_text(self):
        for inputs in (
            simple_inputs(levels=[]),
            simple_inputs(terrain={}),
            simple_inputs(terrain={"p": make.ground(None, 1)}),
        ):
            item = json.dumps(page([make.place("p")], inputs)["places"])
            for word in (*terrain.NAMES.values(), *danger.WORDS.values()):
                self.assertNotIn(f'"{word}"', item)

    def test_line_of_is_the_only_maker_of_a_line(self):
        calls = [
            (path.name, node.lineno)
            for path in SOURCES
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Line"
        ]
        self.assertEqual([name for name, _ in calls], ["place.py"])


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
            return with_ground(inputs, name, long_runout=True)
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
            self.assertLessEqual(
                {c.code for c in before.cautions}, {c.code for c in after.cautions}
            )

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
                self.assertIsNone(after.line)

    def test_missing_slope_or_runout_is_no_data(self):
        for change in (
            {"max_slope_deg": None},
            {"max_slope_deg": float("nan")},
            {"long_runout": None},
            {"long_runout": 0},
        ):
            row = one(simple_inputs(terrain={"p": replace(make.ground(), **change)}))
            self.assertEqual((row.line, row.reasons), (None, ("terrain_no_data",)))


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
            steep = {c.code for c in cautions.of_terrain(25 + more, False)}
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
            self.assertIn(f"| `{number.code}` | {number.design} | {limit} |", text)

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
        ):
            self.assertTrue(forbidden_words.refused(bad), bad)
        for good in (
            *words.REASONS.values(),
            "Low",
            "Avalanches are still possible here",
            "danger: High",
        ):
            self.assertFalse(forbidden_words.refused(good), good)

    def test_no_text_of_a_result_has_a_refused_word(self):
        fixed = [v for v in vars(words).values() if isinstance(v, str)]
        fixed += [*words.REASONS.values(), *words.PLACE_NOTES, *words.CLASS_NOTES]
        for text in fixed:
            self.assertEqual(forbidden_words.refused(text), [], text)
        rng = random.Random(9)
        for _ in range(50):
            places, inputs = random_inputs(rng)
            for text in texts_of(page(places, inputs)):
                self.assertEqual(forbidden_words.refused(text), [], text)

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
        self.assertEqual(high["call"]["text"], "No call today")
        self.assertEqual({x["rank"] for x in high["places"]}, {None})
        self.assertEqual(self.call_of(p=4, q=None)["call"]["text"], "No call today")
        mixed = self.call_of(p=4, q=3, r=None)
        self.assertEqual(
            [(x["id"], x["rank"], x["where"]) for x in mixed["places"]],
            [("q", 1, "ranked"), ("p", None, "high_or_extreme"), ("r", None, "not_ranked")],
        )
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
        found = page(places, Inputs(levels, ground, votes, drives))["places"]
        self.assertEqual([(x["id"], x["rank"]) for x in found], [("p", 1), ("q", 1), ("r", 1)])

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
        self.assertEqual(check.faults([good], inputs, DAY, NOW), [])
        for wrong, name in (
            (
                replace(good, line=replace(good.line, danger=2)),
                "danger_is_not_the_published_one",
            ),
            (replace(good, line=replace(good.line, terrain_class=2)), "class_is_too_easy"),
            (replace(good, line=None), "rank_without_a_level_below_high"),
            (replace(good, reasons=("weather_not_known",)), "rank_with_missing_data"),
        ):
            self.assertIn(name, check.faults([wrong], inputs, DAY, NOW))
        worse = replace(good, line=replace(good.line, danger=2), rank=2)
        self.assertIn("rank_order", check.faults([good, worse], inputs, DAY, NOW))

    def test_a_failed_check_holds_back_everything(self):
        places, inputs = make.sample()
        with unittest.mock.patch.object(check, "faults", return_value=["rank_order"]):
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
        self.assertEqual(len(SOURCES), 9)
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


class HighWithNoPlace(unittest.TestCase):
    """A High that the app cannot place stops the call and each rank, and its
    rating does not show, because the class is missing beside it."""

    SEVEN = datetime(2027, 1, 16, 7, 0, tzinfo=place.danger.MOUNTAIN_TIME)

    def assert_no_call(self, found):
        self.assertEqual(found["call"]["text"], "No call today")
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
        items = self.assert_no_call(page(P_AND_Q, inputs))
        self.assertEqual(items["p"]["reasons"][0]["code"], "terrain_no_data")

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
        self.assertEqual(placed["call"]["text"], "No call today")
        self.assertEqual(placed["call"]["credits"][0]["valid_to"], (NOW + 22 * HOUR).isoformat())
        # The read is one hour old, so in five hours it is too old.
        self.assertEqual(placed["call"]["remove_after"], (NOW + 5 * HOUR).isoformat())
        early = page(P_AND_Q, two_places([make.level("zone-p", 4, valid_to=NOW + HOUR)]))
        self.assertEqual(early["call"]["remove_after"], (NOW + HOUR).isoformat())

    def test_a_failed_check_or_a_broken_place_keeps_the_high(self):
        inputs = two_places([make.level("zone-p", 4)])
        for faults in ({"return_value": ["rank_order"]}, {"side_effect": RuntimeError("x")}):
            with unittest.mock.patch.object(check, "faults", **faults):
                found = page(P_AND_Q, inputs)
            self.assert_no_call(found)
            self.assertEqual({x["line"] for x in found["places"]}, {None})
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
        self.assertEqual(found["call"]["text"], "No call today")
        self.assertEqual({x["rank"] for x in found["places"]}, {None})

    def test_no_code_says_that_a_list_is_proven(self):
        """Only the calculation from the zone map may do it, and it is not here."""
        for path in sorted(PACKAGE.parent.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.keyword):
                    self.assertNotEqual(node.arg, "bands_proven", path.name)


class Contradictions(unittest.TestCase):
    """Values that cannot be true together are not known."""

    def test_harder_terrain_with_no_steep_ground(self):
        for v2, v3, slope, known in (
            (2, 1, 24.9, False),
            (1, 3, 5.0, False),
            (4, 0, 0.0, False),
            (2, 1, 25.0, True),
            (1, 1, 5.0, True),
        ):
            row = one(simple_inputs(terrain={"p": make.ground(v2, v3, slope)}))
            self.assertEqual(row.line is not None, known, (v2, v3, slope))
            self.assertEqual("terrain_no_data" in row.reasons, not known)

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
            found = check.faults([easier], inputs, DAY, NOW)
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
                found = check.faults([replace(row, cautions=less)], inputs, DAY, NOW)
                self.assertIn("caution_is_missing", found, lost)
        votes = make.votes()[:4]
        inputs = simple_inputs(votes={"p": votes})
        found = check.faults([replace(one(inputs), cautions=())], inputs, DAY, NOW)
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
        self.assertEqual(len(codes), 7)
        self.assertEqual(len(CENTERS), 5)


if __name__ == "__main__":
    unittest.main()
