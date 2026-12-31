"""The summary shows no rating that the page of the backcountry rules holds back."""

import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta

import backcountry_sample as make
from backcountry_sample import BANDS, DAY, LINK, NOW, ON

from ski_planner import summary
from ski_planner import summary_facts as sf
from ski_planner.backcountry import view
from ski_planner.backcountry.place import Inputs
from ski_planner.places import Center

HOUR = timedelta(hours=1)
CENTERS = {"sample-center": Center("sample-center", "Sample Avalanche Center", LINK)}
NAMES = {"p": "Place P", "q": "Place Q"}


def fact(level, place="p"):
    """The reading that the rules have, as a fact of the summary."""
    return sf.Fact(
        kind=sf.DANGER,
        place_id=place,
        value=level.rating,
        unit="",
        source=f"avalanche:{level.center}",
        link=level.link,
        time=level.issued,
        place_kind=sf.BACKCOUNTRY,
        detail={"zone": level.zone, "band": level.band},
        credit=sf.Credit(
            center=level.center_name,
            rating=level.rating,
            issued=level.issued,
            valid_from=level.valid_from,
            valid_to=level.valid_to,
            link=level.link,
            read_at=level.read_at,
        ),
    )


def both(levels, bands=BANDS[:1], ground=True, now=NOW):
    """The finished answer of the rules, and the summary that is built on it."""
    land = {"p": make.ground()} if ground else {}
    inputs = Inputs(levels, land, {"p": make.votes(read_at=now - HOUR)})
    page = view.view(ON, [make.place("p", bands)], lambda: inputs, DAY, now)
    return page, build(levels, page, now)


def build(levels, page, now=NOW):
    facts = [fact(x) for x in levels]
    return summary.build(facts, NAMES, DAY, now, now, ON, answer=page, centers=CENTERS)


class OnlyWithALine(unittest.TestCase):
    def test_a_place_with_a_line_shows_its_rating(self):
        for number, word in ((1, "Low"), (4, "High")):
            page, made = both([make.level("zone-p", number)])
            self.assertTrue(page["places"][0]["line"])
            (item,) = made["items"]
            self.assertIn(f"published {word} for Place P", item["text"])
            self.assertEqual(made["ratings_not_usable"], [])

    def held_back(self, page, made, codes, high):
        """No line, so no rating in any field, and the reasons of the rules."""
        self.assertIsNone(page["places"][0]["line"])
        self.assertEqual((made["items"], made["ratings_not_shown"]), ([], []))
        (row,) = made["ratings_not_usable"]
        self.assertEqual([r["code"] for r in row["reasons"]], codes)
        self.assertTrue(all(r["text"] for r in row["reasons"]))
        self.assertEqual((row["call"], row["may_be_high"]), ("No call today", high))
        self.assertEqual(row["official_forecast"], LINK)
        self.assertNotRegex(json.dumps(made), r"\b(?:High|Low|Extreme|[Rr]ating: )\b")
        return row

    def test_with_no_terrain_data(self):
        for number, high in ((4, True), (1, False)):
            with self.subTest(number):
                page, made = both([make.level("zone-p", number)], ground=False)
                codes = [r["code"] for r in page["places"][0]["reasons"]]
                self.assertIn("terrain_no_data", codes)
                row = self.held_back(page, made, codes, high)
                self.assertEqual(row["text"], view.HIGH_NOT_PLACED if high else None)
                self.assertEqual(row["source"] is not None, high)

    def test_with_one_of_two_bands_read(self):
        page, made = both([make.level("zone-p", 1)], bands=BANDS[:2])
        codes = [r["code"] for r in page["places"][0]["reasons"]]
        self.assertIn("level_not_read", codes)
        self.held_back(page, made, codes, False)

    def test_a_high_that_was_read_seven_hours_ago(self):
        page, made = both([make.level("zone-p", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)])
        row = self.held_back(page, made, ["level_read_too_old"], True)
        # The same parts as on the page of the rules, which names no rating.
        (source,) = page["places"][0]["not_placed"]["sources"]
        self.assertNotIn("rating", source)
        self.assertEqual(
            set(row["source"]),
            {"center", "issued_at", "valid_from", "valid_to", "read_at", "url"},
        )

    def test_the_answer_must_be_there_and_fit(self):
        levels = [make.level("zone-p", 1)]
        page, _ = both(levels)
        wrong = {
            "none": None,
            "off": view.view(view.Settings(), [make.place("p")], lambda: None, DAY, NOW),
            "another day": {**page, "ski_day": (DAY + timedelta(days=1)).isoformat()},
            "another place": {**page, "places": [{**page["places"][0], "id": "q"}]},
        }
        for name, answer in wrong.items():
            with self.subTest(name):
                made = build(levels, answer)
                self.assertEqual((made["items"], made["ratings_not_shown"]), ([], []))
                (row,) = made["ratings_not_usable"]
                self.assertEqual([r["code"] for r in row["reasons"]], ["level_not_read"])

    def test_the_line_ends_and_the_rating_with_it(self):
        levels = [make.level("zone-p", 1)]
        page, _ = both(levels)
        line = page["places"][0]["line"]
        early = NOW + timedelta(minutes=30)
        line = {**line, "remove_after": early.isoformat()}
        page = {**page, "places": [{**page["places"][0], "line": line}]}
        made = build(levels, page)
        self.assertEqual(len(made["items"]), 1)
        self.assertEqual(datetime.fromisoformat(made["good_until"]), early)
        self.assertEqual(build(levels, page, now=early)["items"], [])

    def test_the_place_beside_it_keeps_its_rating(self):
        levels = [make.level("zone-p", 1), make.level("zone-q", 1)]
        land = {"p": make.ground()}  # none for q
        inputs = Inputs(levels, land, {n: make.votes(read_at=NOW - HOUR) for n in "pq"})
        page = view.view(ON, [make.place(n) for n in "pq"], lambda: inputs, DAY, NOW)
        facts = [fact(levels[0]), fact(levels[1], "q")]
        made = summary.build(facts, NAMES, DAY, NOW, NOW, ON, answer=page, centers=CENTERS)
        self.assertEqual([i["places"] for i in made["items"]], [["p"]])
        self.assertEqual([r["places"] for r in made["ratings_not_usable"]], [["q"]])


class TheLineEndsInTime(unittest.TestCase):
    def test_remove_after_is_the_time_when_the_rating_stops_to_count(self):
        """Also for the limit on the age of the issue."""
        for change, hours in (
            ({"issued": NOW - 70 * HOUR, "read_at": NOW}, 2),
            ({"issued": NOW - 5 * HOUR, "read_at": NOW - 4 * HOUR}, 2),
        ):
            level = replace(make.level("zone-p", 1), **change)
            page, _ = both([level])
            row = page["places"][0]
            end = datetime.fromisoformat(row["line"]["remove_after"])
            self.assertEqual(end, NOW + hours * HOUR, change)
            self.assertEqual(end, view.judge(ON, level, DAY, NOW).until)
            for name in ("remove_rank_after",):
                self.assertLessEqual(datetime.fromisoformat(row["line"][name]), end)
            self.assertLessEqual(datetime.fromisoformat(page["call"]["remove_after"]), end)


if __name__ == "__main__":
    unittest.main()
