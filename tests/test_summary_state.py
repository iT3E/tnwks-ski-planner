"""The avalanche part of the results, and what the summary says beside the rules. Each
center, place and level here is made up. No request leaves the test."""

import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import backcountry_sample as make
import test_center_feed as reader
from backcountry_sample import BANDS, DAY, LINK, NOW, ON
from test_forecast_store import MemoryRows, page, turn
from test_summary_ratings import CENTERS, HOUR, NAMES, fact

from ski_planner import summary
from ski_planner.backcountry import feed, view
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.places import Center
from ski_planner.web import api, preview

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "results.json"
NEXT = DAY + timedelta(days=1)
LEVEL_WORDS = r"\b(?:Low|Moderate|Considerable|High|Extreme)\b"


def rules(levels, day=DAY, now=NOW, places="pq", ground="pq", bands=BANDS[:1]):
    """The finished answer of the rules for these places."""
    land = {n: make.ground() for n in ground}
    inputs = Inputs(levels, land, {n: make.votes(read_at=now - HOUR) for n in places})
    return view.view(ON, [make.place(n, bands) for n in places], lambda: inputs, day, now)


def build(facts, answer, now=NOW, run_at=NOW):
    return summary.build(facts, NAMES, DAY, run_at, now, ON, answer=answer, centers=CENTERS)


def shown(made):
    """Each rating that a reader can see, with its place."""
    items = [(i["places"], i["credit"]["rating"]) for i in made["items"] if i["credit"]]
    return items + [(r["places"], r["credit"]["rating"]) for r in made["ratings_not_shown"]]


def end(made):
    return datetime.fromisoformat(made["good_until"])


class NeverLessThanTheLine(unittest.TestCase):
    """F1. The rules and the summary speak about the same readings."""

    def test_a_high_line_with_no_fact_is_shown(self):
        made = build([], rules([make.level("zone-p", 4)], places="p"))
        self.assertEqual(shown(made), [(["p"], "High")])

    def test_an_older_lower_fact_does_not_stand_for_the_line(self):
        high = make.level("zone-p", 4)
        old = make.level("zone-p", 1, issued=NOW - 9 * HOUR)
        made = build([fact(old)], rules([high], places="p"))
        self.assertEqual(shown(made), [(["p"], "High")])

    def test_each_band_of_the_line_is_shown(self):
        high, low = make.level("zone-p", 4), make.level("zone-p", 1, band=BANDS[1])
        answer = rules([high, low], places="p", bands=BANDS[:2])
        self.assertTrue(answer["places"][0]["line"])
        for facts in ([], [fact(low)], [fact(low), fact(high)]):
            with self.subTest(len(facts)):
                self.assertEqual(shown(build(facts, answer)), [(["p"], "High"), (["p"], "Low")])

    def test_a_higher_fact_stays(self):
        low, high = make.level("zone-p", 1), make.level("zone-p", 4)
        made = build([fact(high)], rules([low], places="p"))
        self.assertIn((["p"], "High"), shown(made))

    def test_a_line_with_no_complete_credit_holds_the_place_back(self):
        """The center is not in the fixed list, so its rating has no credit."""
        for number, high in ((4, True), (2, False)):
            with self.subTest(number):
                answer = rules([make.level("zone-p", number)], places="p")
                made = summary.build([], NAMES, DAY, NOW, NOW, ON, answer=answer, centers={})
                self.assertEqual(shown(made), [])
                rows = [r for r in made["ratings_not_usable"] if r["may_be_high"] == high]
                self.assertEqual([r["places"] for r in rows], [["p"]])
                self.assertIn("level_without_credit", [r["code"] for r in rows[0]["reasons"]])

    def test_a_line_that_lost_one_credit_holds_back_the_lower_one(self):
        high, low = make.level("zone-p", 4), make.level("zone-p", 1, band=BANDS[1])
        answer = rules([high, low], places="p", bands=BANDS[:2])
        published = answer["places"][0]["line"]["published"]
        published["credits"] = [c for c in published["credits"] if c["rating"] == "Low"]
        made = build([], answer)
        self.assertEqual(shown(made), [])
        (row,) = made["ratings_not_usable"]
        self.assertEqual((row["places"], row["may_be_high"]), (["p"], True))


class APossibleHigh(unittest.TestCase):
    def test_the_rules_know_of_it_and_the_fact_does_not(self):
        """F2. p has only a reading for the next day, and the rules hold a High for p."""
        late = make.level(
            "zone-p", 1, valid_from=NOW + 40 * HOUR, valid_to=NOW + 60 * HOUR, issued=NOW - HOUR
        )
        old = make.level("zone-p", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        answer = rules([old], places="p")
        self.assertTrue(answer["places"][0]["not_placed"])
        made = build([fact(late)], answer)
        rows = [r for r in made["ratings_not_usable"] if r["places"] == ["p"]]
        self.assertTrue(any(r["may_be_high"] and r["text"] for r in rows))
        self.assertEqual(shown(made), [])

    def test_the_reasons_of_the_rules_are_there_too(self):
        """F4. An old reading and no terrain data are two reasons."""
        old = make.level("zone-p", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        made = build([fact(old)], rules([old], places="p", ground=""))
        (row,) = made["ratings_not_usable"]
        codes = [r["code"] for r in row["reasons"]]
        self.assertEqual(codes[0], "level_read_too_old")
        self.assertIn("terrain_no_data", codes)
        self.assertNotIn("level_not_read", codes)
        self.assertEqual(len(codes), len(set(codes)))

    def test_an_old_reading_is_not_called_not_read(self):
        """F4. The rules have no reading any more, and the summary still has the old one."""
        old = make.level("zone-p", 1, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        answer = rules([], places="p")
        self.assertIn("level_not_read", [r["code"] for r in answer["places"][0]["reasons"]])
        (row,) = build([fact(old)], answer)["ratings_not_usable"]
        codes = [r["code"] for r in row["reasons"]]
        self.assertEqual(codes[0], "level_read_too_old")
        self.assertNotIn("level_not_read", codes)

    def test_two_of_them_with_no_fact_end_the_summary_in_time(self):
        """F5. No fact and two sources, so no row can name the end."""
        old = {"read_at": NOW - 7 * HOUR, "issued": NOW - 8 * HOUR}
        levels = [
            make.level("zone-p", 4, valid_to=NOW + 2 * HOUR, **old),
            make.level("zone-p", 4, band=BANDS[1], valid_to=NOW + 5 * HOUR, **old),
        ]
        answer = rules(levels, places="p", bands=BANDS[:2])
        self.assertEqual(len(answer["places"][0]["not_placed"]["sources"]), 2)
        made = build([], answer)
        self.assertIsNone(made["ratings_not_usable"][0]["source"])
        self.assertEqual(end(made), NOW + 2 * HOUR)

    def test_one_of_another_day_says_nothing_today(self):
        """F7. The answer is for the next day."""
        old = make.level("zone-p", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        answer = {**rules([old], places="p"), "ski_day": NEXT.isoformat()}
        self.assertTrue(answer["places"][0]["not_placed"])
        (row,) = build([], answer)["ratings_not_usable"]
        self.assertFalse(row["may_be_high"])
        self.assertIsNone(row["text"])

    def test_a_high_that_counts_in_a_place_with_no_line_ends_the_summary(self):
        """F7. No terrain data, so no line; the warning goes with the High."""
        high = make.level("zone-p", 4, valid_to=NOW + 14 * HOUR)
        answer = rules([high], places="p", ground="")
        answer["places"][0]["not_placed"] = None  # only the fact knows the end
        made = build([fact(high)], answer)
        self.assertTrue(made["ratings_not_usable"][0]["may_be_high"])
        self.assertLessEqual(end(made), NOW + 14 * HOUR)

    def test_one_that_ended_does_not_hide_the_others(self):
        """F8. The summary is made later than the answer."""
        old = {"read_at": NOW - 7 * HOUR, "issued": NOW - 8 * HOUR}
        levels = [
            make.level("zone-p", 4, valid_to=NOW + 2 * HOUR, **old),
            make.level("zone-q", 4, valid_to=NOW + 5 * HOUR, **old),
        ]
        late = NOW + 2 * HOUR + timedelta(minutes=5)
        made = build([], rules(levels), now=late)
        self.assertGreater(end(made), late)
        self.assertIn(["q"], [r["places"] for r in made["ratings_not_usable"]])


class TheCall(unittest.TestCase):
    """F6. The call of the rules, and never one that is softer than a possible High."""

    def test_it_comes_from_the_rules(self):
        low = make.level("zone-p", 1)
        old = make.level("zone-q", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        for name, levels in {"ranked": [low], "nothing": [], "possible High": [low, old]}.items():
            with self.subTest(name):
                answer = rules(levels)
                row = next(r for r in build([], answer)["ratings_not_usable"] if "q" in r["places"])
                self.assertNotIn("Lowest published danger first", row["call"])
                if row["may_be_high"]:
                    self.assertEqual(row["call"], "No call for this day")
                elif name == "nothing":
                    self.assertEqual(row["call"], answer["call"]["text"])
                self.assertEqual(row["may_be_high"], name == "possible High")

    def test_a_possible_high_that_the_rules_do_not_know_of(self):
        """Their call is softer then, and the row does not take it."""
        old = make.level("zone-p", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        answer = rules([], places="p")
        self.assertNotEqual(answer["call"]["text"], "No call for this day")
        (row,) = build([fact(old)], answer)["ratings_not_usable"]
        self.assertEqual((row["may_be_high"], row["call"]), (True, "No call for this day"))

    def test_a_high_that_lost_its_credit(self):
        answer = rules([make.level("zone-p", 4)], places="p")
        answer["places"][0]["line"]["published"]["credits"] = []
        answer["call"]["text"] = "No rank"
        (row,) = build([], answer)["ratings_not_usable"]
        self.assertEqual((row["may_be_high"], row["call"]), (True, "No call for this day"))

    def test_with_no_answer_there_is_no_call(self):
        made = build([fact(make.level("zone-p", 1))], None)
        self.assertEqual(made["ratings_not_usable"][0]["call"], "No call for this day")


class State(unittest.TestCase):
    """avalanche_state of /api/results."""

    def setUp(self):
        self.data = preview.moved(EXAMPLE.read_text(), NOW)
        self.assertEqual(self.data["days"][0]["date"], DAY.isoformat())

    def ratings(self, levels=(), setting=ON, **changes):
        def answer(day, now):
            return rules(list(levels), day, now)

        base = summary.Ratings(setting, answer, NAMES, CENTERS)
        return replace(base, **changes)

    def get(self, ratings, now=NOW, data=None):
        return api.Answer(data or self.data, ratings).get(now)

    def without_state(self, found):
        return {k: v for k, v in found.items() if k != "avalanche_state"}

    def test_off_differs_only_by_the_field(self):
        """Also when an answer with a High is there, and nobody asks for it."""
        plain = api.page_data(self.data)
        days = [
            {**d, "summary": summary.for_day(self.data, day, NOW)}
            for d in plain["days"]
            for day in [datetime.fromisoformat(d["date"]).date()]
        ]
        asked = mock.Mock(side_effect=AssertionError("the rules were asked"))
        for setting in (view.Settings(), view.Settings(True, False), view.Settings(False, True)):
            with self.subTest(setting):
                found = self.get(self.ratings(setting=setting, answer=asked))
                self.assertEqual(found["avalanche_state"], "off")
                self.assertEqual(self.without_state(found), {**plain, "days": days})
        self.assertEqual(self.get(summary.NO_RATINGS)["avalanche_state"], "off")

    def test_ok_with_a_rating_also_when_another_place_has_none(self):
        found = self.get(self.ratings([make.level("zone-p", 4)]))
        self.assertEqual(found["avalanche_state"], "ok")
        made = found["days"][0]["summary"]
        self.assertEqual(shown(made), [(["p"], "High")])
        self.assertEqual([r["places"] for r in made["ratings_not_usable"]], [["q"]])

    def test_missing_with_no_usable_reading(self):
        old = make.level("zone-p", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        off = view.view(view.Settings(), [], lambda: None, DAY, NOW)
        cases = {
            "nothing read": self.ratings(),
            "an old reading": self.ratings([old]),
            "nobody answers": self.ratings(answer=None),
            "no answer": self.ratings(answer=lambda *_: None),
            "an answer that is off": self.ratings(answer=lambda *_: off),
        }
        for name, ratings in cases.items():
            with self.subTest(name):
                found = self.get(ratings)
                self.assertEqual(found["avalanche_state"], "missing")
                self.assertTrue(found["days"][0]["resorts"])
        made = self.get(cases["an old reading"])["days"][0]["summary"]
        self.assertTrue(made["ratings_not_usable"][0]["may_be_high"])

    def test_missing_when_one_day_has_an_answer_for_another(self):
        high = [make.level("zone-p", 4)]
        found = self.get(self.ratings(answer=lambda day, now: rules(high, DAY, now)))
        self.assertEqual(found["avalanche_state"], "missing")

    def faulty(self, ratings, **patch):
        with (
            mock.patch.multiple(summary, **patch) if patch else mock.MagicMock(),
            self.assertLogs("ski_planner", "WARNING") as said,
        ):
            found = self.get(ratings)
        text = "\n".join(said.output)
        self.assertIn("ValueError", text)
        self.assertNotRegex(text, LEVEL_WORDS + r"|zone-|Place|sample|Sample")
        self.assertEqual(found["avalanche_state"], "missing")
        self.assertEqual(
            [d["resorts"] for d in found["days"]],
            [d["resorts"] for d in api.page_data(self.data)["days"]],
        )
        return found

    def test_a_fault_of_the_weather_keeps_the_ratings(self):
        broken = mock.Mock(side_effect=ValueError("High in zone-p, Place P"))
        found = self.faulty(self.ratings([make.level("zone-p", 4)]), for_day=broken)
        self.assertEqual(shown(found["days"][0]["summary"]), [(["p"], "High")])

    def test_a_fault_of_the_rules_keeps_the_weather(self):
        broken = mock.Mock(side_effect=ValueError("High in zone-p, Place P"))
        found = self.faulty(self.ratings(answer=broken))
        made = found["days"][0]["summary"]
        self.assertEqual(made, summary.for_day(self.data, DAY, NOW))
        self.assertEqual(shown(made), [])

    def test_a_fault_of_all_of_it(self):
        broken = mock.Mock(side_effect=ValueError("High in zone-p, Place P"))
        ratings = self.ratings([make.level("zone-p", 4)])
        found = self.faulty(ratings, for_day=broken, only_ratings=broken)
        self.assertEqual({d["summary"] for d in found["days"]}, {None})

    def test_no_run_time_or_day_still_names_the_ratings(self):
        """F3. The empty summary of old weather was silent about the places."""
        ratings = self.ratings([make.level("zone-p", 4)])
        no_time = {**self.data, "run_at": None}
        for data, day, why in ((no_time, DAY, "forecasts_too_old"), (self.data, None, None)):
            with self.subTest(why):
                if day is None:
                    data = {**self.data, "days": self.data["days"][1:]}
                    why = "no_such_day"
                made = summary.for_day(data, DAY, NOW, ratings=ratings)
                self.assertEqual(shown(made), [(["p"], "High")])
                self.assertEqual([r["places"] for r in made["ratings_not_usable"]], [["q"]])
                off = summary.for_day(data, DAY, NOW)
                self.assertEqual((off["reason"], off["items"]), (why, []))

    def test_an_ended_rating_goes_before_the_minute_is_over(self):
        """The answer is kept for a minute, but no longer than the first rating in it."""
        ends = NOW + timedelta(seconds=20)
        answer = api.Answer(self.data, self.ratings([make.level("zone-p", 4, valid_to=ends)]))
        with mock.patch.object(summary, "for_page", wraps=summary.for_page) as made:
            answer.get(NOW)
            answer.get(ends - timedelta(seconds=1))
            self.assertEqual(made.call_count, 1)
            found = answer.get(ends)
            self.assertEqual(made.call_count, 2)
        self.assertEqual(shown(found["days"][0]["summary"]), [])
        self.assertEqual(found["avalanche_state"], "missing")

    def test_a_published_high_is_apart_from_a_possible_one(self):
        """The page puts both at the top, with other words."""
        old = make.level("zone-q", 4, read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR)
        for number, word in ((4, "High"), (5, "Extreme")):
            made = self.get(self.ratings([make.level("zone-p", number), old]))["days"][0]["summary"]
            first = made["items"][0]
            self.assertEqual((first["kind"], first["credit"]["rating"]), ("published_danger", word))
            (row,) = made["ratings_not_usable"]
            self.assertEqual((row["places"], row["may_be_high"]), (["q"], True))
            self.assertNotRegex(json.dumps({**row, "text": ""}), LEVEL_WORDS)


class FromTheStore(unittest.TestCase):
    """The whole way with made-up answers of a center: reader, store, rules, summary."""

    def ratings(self, rows, ground="pq"):
        def answer(day, now):
            touches = {n: (Touch("zone-" + n, BANDS[0], (reader.SAMPLE.id,)),) for n in "pq"}
            places = [
                Place(n, touches[n], LINK, bands_proven=True, sources_not_read=0) for n in "pq"
            ]

            def load():
                levels = feed.levels(page(rows, now), day)
                votes = {n: make.votes(read_at=now - HOUR) for n in "pq"}
                return Inputs(levels, {n: make.ground() for n in ground}, votes)

            return view.view(ON, places, load, day, now)

        center = Center(reader.SAMPLE.id, reader.SAMPLE.name, LINK)
        return summary.Ratings(ON, answer, NAMES, {center.id: center})

    def test_a_high_goes_all_the_way(self):
        rows = MemoryRows()
        fake = reader.Fake(reader.layer(p=4, q=1), reader.product(1, 4, 4, 4), reader.LOW_Q)
        turn(rows, fake)
        data = preview.moved(EXAMPLE.read_text(), NOW)
        answer = api.Answer(data, self.ratings(rows))
        found = answer.get(NOW)
        made = found["days"][0]["summary"]
        self.assertEqual(found["avalanche_state"], "ok")
        self.assertEqual(shown(made)[0], (["p"], "High"))
        self.assertIn((["q"], "Low"), shown(made))
        # The store drops what is over, and the summary then says so.
        late = NOW + 30 * HOUR
        found = answer.get(late)
        self.assertEqual(found["avalanche_state"], "missing")
        self.assertEqual([shown(d["summary"]) for d in found["days"]], [[] for _ in found["days"]])

    def test_a_store_that_does_not_answer(self):
        rows = MemoryRows()
        rows.breaks = {"read"}
        found = api.Answer(preview.moved(EXAMPLE.read_text(), NOW), self.ratings(rows)).get(NOW)
        self.assertEqual(found["avalanche_state"], "missing")
        self.assertEqual(len(found["days"][0]["summary"]["ratings_not_usable"]), 2)


if __name__ == "__main__":
    unittest.main()
