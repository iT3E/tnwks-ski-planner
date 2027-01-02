"""The approved exception to rule 1 (docs/backcountry.md): when our terrain class is missing,
the published danger may show alone, with the words "Terrain class not known". The place has
no rank, and our class never shows without the published danger. All values are made up."""

import json
import random
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest import mock

import backcountry_sample as make
from backcountry_sample import BANDS, DAY, NOW, ON
from test_summary_ratings import CENTERS, NAMES, fact

from ski_planner import summary
from ski_planner.backcountry import cautions, check, danger, place, terrain, view, words
from ski_planner.backcountry.feed import _of_possible
from ski_planner.backcountry.place import Inputs
from ski_planner.backcountry.view import Settings

HOUR = timedelta(hours=1)
NOT_KNOWN = "Terrain class not known"
NO_CALL = "No call for this day"
P, Q = make.place("p"), make.place("q")
TERRAIN_CODES = {"steep_ground", "slope_from_18", "slope_above", "harder_terrain_near"}


def missing_cell():
    """Steep, in a runout, the versions differ, and one cell of the place has no value."""
    ground = make.ground(2, 4, 40.0, True)
    cells = [list(row) for row in ground.v3]
    cells[5][5] = None
    return replace(ground, v3=cells)


# Each way in which the class can be missing.
NO_CLASS = {
    "no terrain": None,
    "a cell with no value": missing_cell(),
    "no slope": replace(make.ground(), max_slope_deg=None),
    "class and slope do not fit": make.ground(3, 3, 5.0),
    "another cell size": replace(make.ground(), cell_m=10),
}


def inputs_of(levels, ground=None, **more) -> Inputs:
    """q has all of its data. p has the ground that is given, or none."""
    land = {"q": make.ground(), **({"p": ground} if ground else {})}
    return Inputs(levels, land, {n: make.votes() for n in "pq"}, **more)


def page(inputs, places=(P, Q), setting=ON, now=NOW):
    return view.view(setting, places, lambda: inputs, DAY, now)


def item_of(found, place_id="p"):
    return next(x for x in found["places"] if x["id"] == place_id)


def summary_of(found, levels=(), setting=ON):
    facts = [fact(x, x.zone.removeprefix("zone-")) for x in levels]
    return summary.build(facts, NAMES, DAY, NOW, NOW, setting, answer=found, centers=CENTERS)


def credits_of(made):
    rows = (*made["items"], *made["ratings_not_shown"])
    return {tuple(r["places"]): r["credit"] for r in rows if r["credit"]}


class TheDangerAlone(unittest.TestCase):
    def test_it_shows_with_its_time_center_link_and_the_words(self):
        for why, ground in NO_CLASS.items():
            for number, word in danger.WORDS.items():
                with self.subTest(why, number=number):
                    level = make.level("zone-p", number)
                    found = page(inputs_of([level, make.level("zone-q", 1)], ground))
                    self.assertEqual(found["failed_checks"], [])
                    item = item_of(found)
                    said = item["line"]["published"]
                    self.assertEqual((said["danger"], said["word"]), (number, word))
                    self.assertEqual(said["valid_to"], level.valid_to.isoformat())
                    (credit,) = said["credits"]
                    self.assertEqual(
                        (credit["center"], credit["rating"], credit["link"]),
                        (level.center_name, level.rating, level.link),
                    )
                    self.assertEqual(
                        item["line"]["terrain"],
                        {
                            "class": None,
                            "not_known": NOT_KNOWN,
                            "slope_above": None,
                            "ours": None,
                            "notes": [],
                        },
                    )
                    where = "high_or_extreme" if number >= 4 else "not_ranked"
                    self.assertEqual((item["rank"], item["where"]), (None, where))
                    self.assertIn({"code": "terrain_no_data", "text": NOT_KNOWN}, item["reasons"])

    def test_nothing_else_of_our_terrain_is_there(self):
        for why, ground in NO_CLASS.items():
            with self.subTest(why):
                item = item_of(page(inputs_of([make.level("zone-p", 2)], ground)))
                text = json.dumps(item)
                for name in terrain.NAMES.values():
                    self.assertNotIn(name, text)
                self.assertEqual(item["line"]["conflicts"], [])
                self.assertFalse({c["code"] for c in item["cautions"]} & TERRAIN_CODES)
                # Nobody looked at the terrain, so "no caution found" would say too much.
                self.assertIsNone(item["no_caution"])

    def test_the_cautions_of_the_weather_stay(self):
        snowy = make.votes(snow_cm=40.0, corrected_snow_cm=40.0, water_mm=40.0)
        inputs = inputs_of([make.level("zone-p", 2)])
        found = page(replace(inputs, votes={"p": snowy}), places=(P,))
        self.assertIn("much_new_snow", {c["code"] for c in item_of(found)["cautions"]})
        self.assertEqual(found["failed_checks"], [])

    def test_a_place_with_a_class_says_nothing_of_it(self):
        line = item_of(page(inputs_of([make.level("zone-p", 2)], make.ground())))["line"]
        self.assertEqual((line["terrain"]["class"], line["terrain"]["not_known"]), ("simple", None))


class TheClassNeverAlone(unittest.TestCase):
    def test_with_no_published_danger_there_is_no_line(self):
        for levels in ([], [make.level("zone-p", 2, read_at=NOW - 7 * HOUR)]):
            item = item_of(page(inputs_of(levels, make.ground(2, 2, 33.0))))
            self.assertIsNone(item["line"])
            for name in terrain.NAMES.values():
                self.assertNotIn(name, json.dumps(item))
            self.assertFalse({c["code"] for c in item["cautions"]} & TERRAIN_CODES)

    def test_line_of(self):
        none = danger.Published(None, (danger.NOT_READ,))
        for value in (None, 1, 2, 3):
            self.assertIsNone(place.line_of(none, terrain.Found(value, 9, 0, 0)))

    def test_a_line_with_no_class_keeps_nothing_that_the_model_said(self):
        level = make.level("zone-p", 2)
        said = danger.Published(2, (), used=(level,))
        line = place.line_of(said, terrain.Found(None, 9, 1, 3, 2, True))
        self.assertEqual((line.terrain_class, line.found), (None, terrain.NOTHING))


class AHighGoesBehindTheOthers(unittest.TestCase):
    """Section 4.1.3, version 1.4. Up to version 1.3 it took the rank from each place."""

    def test_only_its_own_place_has_no_rank(self):
        for why, ground in NO_CLASS.items():
            for number in (4, 5):
                with self.subTest(why, number=number):
                    levels = [make.level("zone-p", number), make.level("zone-q", 1)]
                    found = page(inputs_of(levels, ground))
                    self.assertEqual(found["call"]["text"], words.RANKED)
                    self.assertEqual([x["id"] for x in found["places"]], ["q", "p"])
                    self.assertEqual([x["rank"] for x in found["places"]], [1, None])
                    self.assertEqual(item_of(found)["where"], "high_or_extreme")
                    # With no rank at any place there is no call.
                    alone = page(inputs_of(levels, ground), (P,))
                    self.assertEqual(alone["call"]["text"], NO_CALL)

    def test_a_lower_one_takes_no_rank_from_another_place(self):
        for number in (1, 2, 3):
            levels = [make.level("zone-p", number), make.level("zone-q", 3)]
            found = page(inputs_of(levels))
            self.assertEqual(item_of(found, "q")["rank"], 1)
            self.assertIsNone(item_of(found)["rank"])

    def test_another_high_of_the_place_keeps_it_silent(self):
        """The rules know of a High that is not in the published danger of the line."""
        high = make.level("zone-p", 4, is_guess=True)
        inputs = inputs_of([make.level("zone-p", 1)])
        with mock.patch.object(place, "_highs", return_value=((high,), False)):
            row = place.look_at(P, inputs, DAY, NOW)
        self.assertIsNone(row.line)
        self.assertEqual(row.high_not_placed, (high,))

    def test_one_high_in_the_line_does_not_hide_an_other_one(self):
        """The line shows the first High and not the second one. One that it does not show is
        enough, so both are there and the place has no line."""
        shown, other = make.level("zone-p", 4), make.level("zone-p", 5, is_guess=True)
        inputs = inputs_of([shown])
        for highs, has_line in (((shown,), True), ((shown, other), False), ((other, shown), False)):
            with mock.patch.object(place, "_highs", return_value=(highs, False)):
                row = place.look_at(P, inputs, DAY, NOW)
            self.assertEqual(row.line is not None, has_line)
            self.assertEqual(row.high_not_placed, () if has_line else highs)


def _faulty_levels():
    """Each other reason for silence, for a low level and for a High."""
    start, end = danger.ski_hours(DAY)
    for number in (1, 4):
        low = make.level("zone-p", number)
        possible = _of_possible(
            {
                "center": low.center,
                "center_name": low.center_name,
                "zone": low.zone,
                "word": "High",
                "is_guess": number == 1,
                "read_at": (NOW - HOUR).isoformat(),
            }
        )
        yield "nothing was read", []
        yield "read too long ago", [replace(low, read_at=NOW - 7 * HOUR)]
        yield "no time of the read", [replace(low, read_at=None)]
        yield "read in the future", [replace(low, read_at=NOW + HOUR)]
        yield "expired", [replace(low, valid_from=NOW - 20 * HOUR, valid_to=NOW - HOUR)]
        yield "not out", [replace(low, valid_from=NOW - HOUR, valid_to=NOW + HOUR)]
        yield "ends in the day", [replace(low, valid_to=end - HOUR)]
        yield "starts in the day", [replace(low, valid_from=start + HOUR)]
        yield "issued too long ago", [replace(low, issued=NOW - 73 * HOUR)]
        yield "no link", [replace(low, link="")]
        yield "no center name", [replace(low, center_name="")]
        yield "unreadable", [replace(low, danger="four")]
        yield "a possible High", [possible]
        yield "a possible High beside a level", [low, possible]
        yield "newest not read", [replace(low, newest_not_read=True)]
        yield "another band name", [low, replace(low, band="all")]


class EachOtherReasonStays(unittest.TestCase):
    def test_no_line_and_the_same_stop_as_with_a_class(self):
        seen = 0
        for why, levels in _faulty_levels():
            with self.subTest(why, levels=len(levels)):
                levels = [*levels, make.level("zone-q", 1)]
                alone = page(inputs_of(levels))
                whole = page(inputs_of(levels, make.ground()))
                self.assertIsNone(item_of(alone)["line"])
                self.assertIsNone(item_of(whole)["line"])
                self.assertEqual(alone["call"], whole["call"])
                self.assertEqual(item_of(alone)["not_placed"], item_of(whole)["not_placed"])
                self.assertEqual(item_of(alone, "q"), item_of(whole, "q"))
                seen += bool(item_of(whole)["not_placed"])
        self.assertGreater(seen, 5)  # some of them stop the call

    def test_zones_that_are_not_proven_and_no_center(self):
        levels = [make.level("zone-p", 1), make.level("zone-q", 1)]
        for other in (replace(P, bands_proven=False), replace(P, touches=())):
            self.assertIsNone(item_of(page(inputs_of(levels), (other, Q)))["line"])
        proof = place.NoCenterProof("https://example.org/map", DAY - timedelta(days=9), True)
        none = replace(P, touches=(), forecast=place.NONE, no_center_proof=proof)
        item = item_of(page(inputs_of(levels), (none, Q)))
        self.assertIsNone(item["line"])
        self.assertIn("no_center", [r["code"] for r in item["reasons"]])

    def test_a_missing_class_never_gives_a_line_that_a_class_would_not(self):
        rng = random.Random(51)
        lines = 0
        for _ in range(600):
            touched = make.place("p", BANDS[: rng.randint(1, 3)])
            levels = [
                make.level(
                    t.zone,
                    rng.randint(1, 5),
                    t.band,
                    read_at=NOW - rng.uniform(0, 7) * HOUR,
                    valid_to=NOW + rng.uniform(15, 60) * HOUR,
                )
                for t in touched.touches
                if rng.random() < 0.9
            ]
            alone = place.look_at(touched, inputs_of(levels), DAY, NOW)
            whole = place.look_at(touched, inputs_of(levels, make.ground()), DAY, NOW)
            self.assertEqual(alone.line is None, whole.line is None)
            if alone.line:
                lines += 1
                self.assertEqual(alone.line.danger, whole.line.danger)
                self.assertEqual(alone.line.published, whole.line.published)
                self.assertEqual(alone.high_not_placed, ())
                at_the_end = alone.line.danger >= danger.HIGH
                self.assertEqual(alone.where == place.AT_THE_END, at_the_end)
        self.assertTrue(50 < lines < 550, lines)


class TheSecondCheck(unittest.TestCase):
    """It finds a fault of the rules, also in a line with no class."""

    def rows(self, number=2):
        inputs = inputs_of([make.level("zone-p", number), make.level("zone-q", 1)], missing_cell())
        return [place.look_at(x, inputs, DAY, NOW) for x in (P, Q)], inputs

    def names(self, rows, inputs):
        return check.faults(rows, inputs, DAY, NOW).names()

    def test_a_right_one_passes(self):
        self.assertEqual(self.names(*self.rows()), [])

    def test_a_rank(self):
        (p, q), inputs = self.rows()
        p = replace(p, rank=1, where=place.RANKED, reasons=())
        self.assertEqual(self.names([p, q], inputs), ["rank_without_a_class"])

    def test_a_danger_that_is_lower(self):
        (p, q), inputs = self.rows()
        p = replace(p, line=replace(p.line, danger=1))
        self.assertEqual(self.names([p, q], inputs), ["danger_is_not_the_published_one"])

    def test_a_word_about_our_terrain(self):
        (p, q), inputs = self.rows()
        steep = replace(p, cautions=tuple(cautions.of_terrain(40.0, False, False)))
        counted = replace(p, line=replace(p.line, found=terrain.Found(None, 9, 1, 3)))
        for wrong in (steep, counted):
            self.assertEqual(self.names([wrong, q], inputs), ["terrain_without_a_class"])

    def test_a_high_that_stops_nothing(self):
        (p, q), inputs = self.rows(4)
        self.assertEqual(self.names([p, replace(q, rank=1)], inputs), [])  # its line shows it
        rows = [replace(p, line=None), replace(q, rank=1)]
        self.assertEqual(self.names(rows, inputs), ["high_is_not_seen"])
        rows = [replace(p, line=None, high_not_placed=(inputs.levels[0],)), replace(q, rank=1)]
        self.assertEqual(self.names(rows, inputs), ["rank_beside_a_high_that_has_no_place"])


class TheSummary(unittest.TestCase):
    """It says the same as the page of the rules."""

    def test_the_rating_has_the_credit_and_the_words(self):
        for number, word in danger.WORDS.items():
            for given in (True, False):  # with the reading as a fact, and from the line only
                with self.subTest(number, given=given):
                    levels = [make.level("zone-p", number), make.level("zone-q", 1)]
                    found = page(inputs_of(levels))
                    made = summary_of(found, levels if given else ())
                    credit = credits_of(made)[("p",)]
                    said = item_of(found)["line"]["published"]["credits"][0]
                    self.assertEqual((credit["rating"], said["rating"]), (word, word))
                    self.assertEqual(credit["url"], said["link"])
                    self.assertIn(said["center"], credit["line"])
                    self.assertEqual(credit["terrain"], NOT_KNOWN)
                    self.assertNotIn("terrain", credits_of(made)[("q",)])
                    self.assertEqual(found["call"]["text"], words.RANKED)
                    # Only when no place has a rank, the words say that there is no call.
                    alone = page(inputs_of(levels), (P,))
                    credit = credits_of(summary_of(alone, levels[:1] if given else ()))[("p",)]
                    stop = ". " + NO_CALL if number >= 4 else ""
                    self.assertEqual(credit["terrain"], NOT_KNOWN + stop)

    def test_one_rating_for_two_places_names_the_one_without_a_class(self):
        near = replace(Q, touches=P.touches)
        levels = [make.level("zone-p", 2)]
        found = page(inputs_of(levels), (P, near))
        self.assertIsNotNone(item_of(found, "q")["line"]["terrain"]["class"])
        made = summary_of(found)
        ((places, credit),) = credits_of(made).items()
        self.assertEqual(set(places), {"p", "q"})
        self.assertEqual(credit["terrain"], NOT_KNOWN + ": Place P")

    def test_a_rating_that_no_sentence_shows_has_the_words_too(self):
        """More ratings than sentences."""
        names = "abcdefgh"
        places = [make.place(n) for n in names]
        levels = [make.level("zone-" + n, 1 + i % 3) for i, n in enumerate(names)]
        inputs = Inputs(levels, {}, {n: make.votes() for n in names})
        made = summary_of(page(inputs, places))
        self.assertTrue(made["ratings_not_shown"])
        found = credits_of(made)
        self.assertEqual({p for group in found for p in group}, set(names))
        self.assertEqual({c.get("terrain") for c in found.values()}, {NOT_KNOWN})

    def test_silent_where_the_page_is_silent(self):
        for why, levels in _faulty_levels():
            with self.subTest(why):
                made = summary_of(page(inputs_of(levels), (P,)), levels)
                self.assertEqual(credits_of(made), {})
                self.assertIn("p", made["places_not_shown"])

    def test_a_high_with_no_credit_keeps_its_warning(self):
        level = make.level("zone-p", 4, center_name="Not in the list")
        found = page(inputs_of([level]), (P,))
        self.assertIsNotNone(item_of(found)["line"])
        made = summary_of(found)
        self.assertEqual(credits_of(made), {})
        (row,) = made["ratings_not_usable"]
        self.assertEqual((row["may_be_high"], row["call"]), (True, NO_CALL))

    def test_the_result_has_no_rating_in_its_text(self):
        found = page(inputs_of([make.level("zone-p", 4)]))
        result = view.result_of(found, "p", DAY, NOW)
        self.assertEqual((result.not_known, result.is_high), (NOT_KNOWN, True))
        low = view.result_of(page(inputs_of([make.level("zone-p", 1)])), "p", DAY, NOW)
        self.assertEqual(repr(result), repr(low))


class OffIsTheSame(unittest.TestCase):
    def test_off_says_nothing_of_it_and_loads_nothing(self):
        levels = [make.level("zone-p", 4)]
        answers = []
        for setting in (Settings(), Settings(avalanche_data=True), Settings(terrain_class=True)):
            load = mock.Mock(return_value=inputs_of(levels))
            found = view.view(setting, (P, Q), load, DAY, NOW)
            load.assert_not_called()
            made = summary_of(found, levels, setting)
            # Also with an answer that somebody made while the part was on.
            self.assertEqual(made, summary_of(page(inputs_of(levels)), levels, setting))
            answers.append(json.dumps([found, made]))
        self.assertEqual(len(set(answers)), 1)
        for word in (NOT_KNOWN, "High", words.NO_CALL_TODAY, "line"):
            self.assertNotIn(word, answers[0])


if __name__ == "__main__":
    unittest.main()
