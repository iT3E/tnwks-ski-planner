"""not_out of a row in ratings_not_usable: is it proven that each High behind the row ends
before the ski day? And the words of the elevation bands. Each center, place and level here
is made up. No request leaves the test."""

import json
import unittest
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from unittest import mock

import backcountry_sample as make
import test_center_feed as reader
from backcountry_sample import BANDS, DAY, LINK, NOW, ON
from test_forecast_store import MemoryRows, page, turn
from test_summary_ratings import CENTERS, HOUR, NAMES, fact

from ski_planner import summary
from ski_planner.backcountry import check, feed, place, view
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.backcountry.view import BAND_WORDS, Result
from ski_planner.places import Center
from ski_planner.skiday import MOUNTAIN_TIME
from ski_planner.web import api

NEXT = DAY + timedelta(days=1)
SEVEN = datetime.combine(NEXT, time(7), MOUNTAIN_TIME)
SECOND = timedelta(seconds=1)
CALL = "No call for this day"


def high(zone="zone-p", **changes):
    """A High of DAY. It ends at 18:00 on DAY, so it says nothing about NEXT."""
    return replace(make.level(zone, 4), **changes)


def rules(levels, places="p", day=NEXT, now=NOW, bands=BANDS[:1], touches=None):
    found = [make.place(n, bands) for n in places]
    if touches:
        found = [Place(n, touches, LINK, bands_proven=True, sources_not_read=0) for n in places]
    inputs = Inputs(levels, {n: make.ground() for n in places}, {})
    return view.view(ON, found, lambda: inputs, day, now)


def rows_of(answer, facts=(), day=NEXT, now=NOW, centers=CENTERS):
    made = summary.build(facts, NAMES, day, now, now, ON, answer=answer, centers=centers)
    return made["ratings_not_usable"]


class Case(unittest.TestCase):
    NAME = "Sample Avalanche Center"

    def check(self, levels, not_out, center=None, **more):
        """One row, and the warning and the call are there in each case."""
        answer = rules(levels, **more)
        self.assertEqual(answer["call"]["text"], CALL)
        (row,) = rows_of(answer)
        self.assertEqual((row["may_be_high"], row["call"]), (True, CALL))
        self.assertTrue(row["text"])
        self.assertIs(row["not_out"], not_out)
        self.assertEqual(row["center"], center)
        return row


class Proven(Case):
    def test_a_high_that_ends_the_evening_before(self):
        self.check([high()], True, self.NAME)

    def test_two_highs_of_one_center_still_have_its_name(self):
        """source is null then, because two sources do not fit in one row."""
        row = self.check([high(), high(band=BANDS[1])], True, self.NAME, bands=BANDS[:2])
        self.assertIsNone(row["source"])

    def test_two_centers_have_no_one_name(self):
        other = high(center="other-center", center_name="Other Sample Center")
        touches = (Touch("zone-p", BANDS[0], ("sample-center", "other-center")),)
        centers = {**CENTERS, "other-center": Center("other-center", "Other Sample Center", LINK)}
        (row,) = rows_of(rules([high(), other], touches=touches), centers=centers)
        self.assertEqual((row["not_out"], row["center"]), (True, None))

    def test_the_end_is_before_seven(self):
        for end, not_out in ((SEVEN - SECOND, True), (SEVEN, False), (SEVEN + SECOND, False)):
            with self.subTest(end):
                level = high(valid_from=NOW - HOUR, issued=NOW - HOUR, valid_to=end)
                answer = rules([level])
                rows = rows_of(answer)
                self.assertEqual([r["not_out"] for r in rows if r["may_be_high"]], [not_out])

    def test_a_rating_in_the_facts_needs_its_own_proof(self):
        (row,) = rows_of(rules([high()]), [fact(high())])
        self.assertEqual((row["not_out"], row["center"]), (True, self.NAME))
        self.assertEqual(row["zone"], "zone-p")
        late = high(valid_to=SEVEN + 2 * HOUR)
        (row,) = rows_of(rules([high()]), [fact(late)])
        self.assertEqual((row["not_out"], row["center"]), (False, None))
        self.assertTrue(row["may_be_high"])

    def test_a_rating_in_the_facts_that_is_in_doubt(self):
        """The rules have a proven High. The fact is another reading, and it has a fault."""
        old = {"read_at": NOW - 7 * HOUR, "issued": NOW - 9 * HOUR, "valid_from": NOW - 9 * HOUR}
        for changes in (
            old,
            {"valid_from": NOW - 300 * HOUR},
            {"issued": NOW + HOUR},
            {"link": "http://example.org/"},
        ):
            with self.subTest(changes):
                (row,) = rows_of(rules([high()]), [fact(high(**changes))])
                self.assertEqual((row["may_be_high"], row["call"]), (True, CALL))
                self.assertEqual((row["not_out"], row["center"]), (False, None))

    def test_a_lower_rating_in_the_facts_is_not_a_high(self):
        """The rules know of a High that is over, and this row is about a Low."""
        low = make.level("zone-p", 1)
        self.assertTrue(view.judge(ON, low, NEXT, NOW).not_out)
        rows = rows_of(rules([high()]), [fact(low)])
        self.assertEqual(
            [(r["may_be_high"], r["not_out"], r["center"]) for r in rows],
            [(True, True, self.NAME), (False, False, None)],
        )

    def test_the_center_of_the_rating_in_the_facts_counts_too(self):
        """Two centers, one in the rules and one in the fact: no name, and not one of them."""
        other = high(center="other-center", center_name="Other Sample Center")
        centers = {**CENTERS, "other-center": Center("other-center", "Other Sample Center", LINK)}
        (row,) = rows_of(rules([high()]), [fact(other)], centers=centers)
        self.assertEqual((row["not_out"], row["center"]), (True, None))


class InDoubt(Case):
    def test_a_high_that_nobody_can_be_sure_of(self):
        old = {"issued": NOW - 9 * HOUR, "valid_from": NOW - 9 * HOUR}
        cases = {
            "no end": {"valid_to": None},
            "no start": {"valid_from": None},
            "no issue time": {"issued": None},
            "no read time": {"read_at": None},
            "an end with no time zone": {"valid_to": high().valid_to.replace(tzinfo=None)},
            "an end that is a text": {"valid_to": "2027-01-16"},
            "an end before the start": {"valid_from": NOW + 23 * HOUR},
            "issued in the future": {"issued": NOW + HOUR},
            "valid for too long": {"valid_from": NOW - 300 * HOUR},
            "no name of the center": {"center_name": ""},
            "no safe link": {"link": "http://example.org/"},
            "another word": {"rating": "High to Extreme"},
            "no number": {"danger": None},
            "a number as a text": {"danger": "4"},
            "an old read": {"read_at": NOW - 7 * HOUR, **old},
            "the newest forecast not read": {"newest_not_read": True},
            "a guess": {"is_guess": True},
            "it reaches into the day": {"valid_to": SEVEN + 2 * HOUR},
        }
        for name, changes in cases.items():
            with self.subTest(name):
                self.check([high(**changes)], False)
                # One in doubt beside one that is proven.
                other = high(band=BANDS[1], **changes)
                self.check([high(), other], False, bands=BANDS[:2])
                self.check([other, high()], False, bands=BANDS[:2])

    def test_another_reading_that_nobody_can_read(self):
        """It is no High, and it can hide one."""
        for changes in ({"danger": None}, {"link": ""}, {"newest_not_read": True}):
            with self.subTest(changes):
                low = replace(make.level("zone-p", 1, band=BANDS[1]), **changes)
                self.check([high(), low], False, bands=BANDS[:2])
        low = make.level("zone-p", 1, band=BANDS[1])
        self.check([high(), low], True, "Sample Avalanche Center", bands=BANDS[:2])

    def test_a_place_beside_it_that_has_no_reading(self):
        """The High of p is possible for q too, and nobody knows the forecast of q."""
        rows = rows_of(rules([high()], places="pq"))
        self.assertEqual([r["places"] for r in rows], [["p"], ["q"]])
        self.assertEqual([r["may_be_high"] for r in rows], [True, True])
        self.assertEqual([r["call"] for r in rows], [CALL, CALL])
        self.assertEqual([r["not_out"] for r in rows], [True, False])
        self.assertEqual([r["center"] for r in rows], [self.NAME, None])

    def test_the_forecast_of_the_place_is_not_known(self):
        """The High is over, and another band or center of the place can have a new one."""
        other = {"center": "other-center", "center_name": "Other Sample Center"}
        touches = (Touch("zone-p", BANDS[0], ("sample-center", "other-center")),)
        old = {"read_at": NOW - 7 * HOUR, "issued": NOW - 9 * HOUR, "valid_from": NOW - 9 * HOUR}
        cases = {
            "no reading": None,
            "too old": old,
            "not read": {"danger": None, "rating": ""},
            "the newest one not read": {"newest_not_read": True},
            "No rating": {"danger": 0, "rating": "No rating"},
        }
        low = make.level("zone-p", 1)
        for name, changes in cases.items():
            for where, more in (
                ({"band": BANDS[1]}, {"bands": BANDS[:2]}),
                (other, {"touches": touches}),
            ):
                with self.subTest(name, where=where):
                    # With a reading that is over like the High, it is proven.
                    beside = replace(low, **where)
                    self.check([high(), beside], True, self.NAME, **more)
                    found = [] if changes is None else [replace(beside, **changes)]
                    self.check([high(), *found], False, **more)

    def test_the_forecast_for_the_day_is_out(self):
        """A Low that counts for this day: the High is over, and the forecast is there."""
        times = {"valid_from": SEVEN - 10 * HOUR, "valid_to": SEVEN + 20 * HOUR}
        for band, bands in ((BANDS[0], BANDS[:1]), (BANDS[1], BANDS[:2])):
            with self.subTest(band):
                low = make.level("zone-p", 1, band=band, issued=NOW - HOUR, **times)
                self.check([high(), low], False, bands=bands)
                self.check([low, high()], False, bands=bands)

    def test_a_reading_that_breaks_the_rules(self):
        one = make.place("p")
        for levels, not_out in (([high()], True), ([high(), None], False), ([], False)):
            inputs = Inputs(levels, {}, {})
            found, said = place._highs(one, inputs, NEXT, NOW)
            self.assertEqual((len(found), said), (min(len(levels), 1), not_out))
            self.assertEqual(found, place.highs(one, inputs, NEXT, NOW))

    def test_a_check_that_failed(self):
        faults = check.Faults(whole=("check_not_finished",))
        with mock.patch.object(check, "faults", return_value=faults):
            self.check([high()], False)

    def test_a_center_that_is_not_in_the_list(self):
        (row,) = rows_of(rules([high()]), centers={})
        self.assertTrue(row["may_be_high"])
        self.assertEqual((row["not_out"], row["center"]), (False, None))

    def test_one_of_two_centers_is_not_in_the_list(self):
        other = high(center="other-center", center_name="Other Sample Center")
        touches = (Touch("zone-p", BANDS[0], ("sample-center", "other-center")),)
        (row,) = rows_of(rules([high(), other], touches=touches))
        self.assertEqual((row["may_be_high"], row["not_out"], row["center"]), (True, False, None))

    def test_the_answer_does_not_say_it(self):
        for value in (None, "true", 1):
            answer = rules([high()])
            answer["places"][0]["not_placed"]["not_out"] = value
            self.assertIs(rows_of(answer)[0]["not_out"], False)
        del answer["places"][0]["not_placed"]["not_out"]
        self.assertIs(rows_of(answer)[0]["not_out"], False)

    def test_only_the_facts_know_of_the_high(self):
        (row,) = rows_of(rules([]), [fact(high())])
        self.assertEqual((row["may_be_high"], row["not_out"]), (True, False))

    def test_no_high_is_never_proven(self):
        for levels in ([], [make.level("zone-p", 1)]):
            for facts in ([], [fact(x) for x in levels]):
                (row,) = rows_of(rules(levels), facts)
                self.assertIs(row["may_be_high"], False)
                self.assertIs(row["not_out"], False)
                self.assertIsNone(row["center"])


class FromTheReader(unittest.TestCase):
    def test_a_high_of_the_first_day_is_in_doubt_on_the_next(self):
        """The reader gives a High of an earlier day with no number, and the High of the map
        with no end: the map can already show the next forecast."""
        rows = MemoryRows()
        fake = reader.Fake(reader.layer(p=4, q=1), reader.product(1, 4, 4, 4), reader.LOW_Q)
        turn(rows, fake)
        answer = rules(
            feed.levels(page(rows, NOW), NEXT),
            touches=(Touch("zone-p", BANDS[0], (reader.SAMPLE.id,)),),
        )
        center = Center(reader.SAMPLE.id, reader.SAMPLE.name, LINK)
        (row,) = rows_of(answer, centers={center.id: center})
        self.assertEqual((row["may_be_high"], row["call"]), (True, CALL))
        self.assertIs(row["not_out"], False)


class BandsInWords(unittest.TestCase):
    def test_a_sentence_has_words_and_the_fields_have_codes(self):
        self.assertEqual(set(BAND_WORDS), set(BANDS))
        for band in BANDS:
            with self.subTest(band):
                levels = [make.level("zone-p", 4, band=band)]
                answer = rules(levels, day=DAY, bands=(band,))
                made = summary.build([], NAMES, DAY, NOW, NOW, ON, answer=answer, centers=CENTERS)
                (item,) = made["items"]
                self.assertIn(f"(zone-p, {band.replace('_', ' ')})", item["text"])
                self.assertNotIn("_", item["text"])
        (row,) = rows_of(rules([high()]))
        self.assertEqual(row["band"], "below_treeline")

    def test_no_other_text_has_a_code(self):
        levels = [make.level("zone-p", 4, band=band) for band in BANDS]
        answer = rules(levels, day=DAY, bands=BANDS)
        made = summary.build([], NAMES, DAY, NOW, NOW, ON, answer=answer, centers=CENTERS)
        self.assertEqual(len(made["items"]), 3)
        for item in made["items"]:
            self.assertNotIn("_treeline", json.dumps([item["text"], item["credit"]]))


class HeldBefore(unittest.TestCase):
    """Three protections that no test held."""

    def test_a_rating_that_does_not_count_is_named_beside_a_line(self):
        old = high(read_at=NOW - 7 * HOUR, issued=NOW - 8 * HOUR, valid_from=NOW - 8 * HOUR)
        answer = view.view(
            ON,
            [make.place("p")],
            lambda: Inputs(
                [make.level("zone-p", 1)],
                {"p": make.ground()},
                {"p": make.votes(read_at=NOW - HOUR)},
            ),
            DAY,
            NOW,
        )
        self.assertTrue(answer["places"][0]["line"])
        (row,) = rows_of(answer, [fact(old)], day=DAY)
        self.assertEqual((row["places"], row["may_be_high"]), (["p"], True))
        self.assertEqual(row["reasons"][0]["code"], "level_read_too_old")

    def test_the_danger_is_not_in_the_text_of_a_result(self):
        credit = {"rating": "High", "danger": 4, "zone": "zone-p"}
        text = repr(Result(NOW, (), LINK, None, 4, (credit,)))
        self.assertNotRegex(text, "High|danger|credits|zone-p")
        self.assertEqual(text, repr(Result(NOW, (), LINK, None, 1, ())))

    def test_the_next_end_lies_in_the_future(self):
        def made(*ends):
            return [{"good_until": e and e.astimezone(UTC).isoformat()} for e in ends]

        late = NOW + HOUR
        self.assertEqual(api._next_end([None, *made(NOW - HOUR, None, NOW, late)], NOW), late)
        self.assertIsNone(api._next_end(made(NOW - HOUR, NOW), NOW))


if __name__ == "__main__":
    unittest.main()
