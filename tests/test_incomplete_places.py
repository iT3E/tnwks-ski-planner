"""The decisions of section 4.1.3, version 1.4 and 1.5: an incomplete place, a High at a place with no
class of ours, and the number of sources that nobody read. All values are made up."""

import json
import logging
import random
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON

from ski_planner import backcountry_check, backcountry_page, summary
from ski_planner.backcountry import check, place, view, words
from ski_planner.backcountry.place import Inputs, Place

NAMES = ("p", "q", "r")
P, Q, R = (make.place(n) for n in NAMES)
GAP = Place("p", (), make.LINK, forecast="published", incomplete=True, sources_not_read=2)
MAY = "A High may apply here too. We cannot tell."
CENTERS = make.CENTERS


def inputs(*levels, ground=NAMES, votes=NAMES):
    land, weather = {n: make.ground() for n in ground}, {n: make.votes() for n in votes}
    return Inputs(levels, land, weather, {n: 100 for n in NAMES})


def page(places, given, setting=ON, now=NOW):
    return view.view(setting, places, lambda: given, DAY, now)


def items(found):
    return {p["id"]: p for p in found["places"]}


def ranks(found):
    return {p["id"]: p["rank"] for p in found["places"]}


HIGH = make.level("zone-far", 4)  # a zone that no place here touches
LOWS = make.level("zone-q", 1), make.level("zone-r", 2)


class AnIncompletePlace(unittest.TestCase):
    def test_the_others_keep_their_rank_beside_a_high(self):
        for number in (4, 5):
            found = page([GAP, Q, R], inputs(*LOWS, make.level("zone-far", number)))
            self.assertEqual(ranks(found), {"p": None, "q": 1, "r": 2})
            self.assertEqual((found["call"]["text"], found["failed_checks"]), (words.RANKED, []))
            self.assertEqual(found["call"]["not_placed"], [])

    def test_what_it_shows(self):
        snowy = make.votes(snow_cm=30.0, corrected_snow_cm=30.0, water_mm=30.0)
        for levels in (LOWS, (*LOWS, HIGH)):
            given = inputs(*levels)
            given = replace(given, votes={**given.votes, "p": snowy})
            item = items(page([GAP, Q, R], given))["p"]
            self.assertEqual((item["incomplete"], item["high_may_apply"]), (True, MAY))
            self.assertEqual(
                (item["where"], item["line"], item["rank"]), ("not_ranked", None, None)
            )
            self.assertIsNone(item["not_placed"])
            self.assertEqual([r["code"] for r in item["reasons"]], ["place_incomplete"])
            # The weather and the link stay. The line on the sources is for a complete place.
            self.assertIn("new_snow", {c["code"] for c in item["cautions"]})
            self.assertEqual(item["new_snow"]["value"], 11.8)
            self.assertEqual(item["official_forecast"], make.LINK)
            self.assertEqual(item["sources_not_read"], {"count": 2, "text": None})
            # Nothing of the terrain, and no word of a level.
            self.assertNotIn("zone-far", json.dumps(item))
            self.assertFalse({c["code"] for c in item["cautions"]} & check.TERRAIN_CAUTIONS)

    def test_with_no_rank_at_all_there_is_no_call(self):
        given = inputs(*LOWS, HIGH, votes=())
        found = page([GAP, Q, R], given)
        self.assertEqual(set(ranks(found).values()), {None})
        self.assertEqual(found["call"]["text"], words.NO_CALL_TODAY)
        # The sentence comes from this rating, so its center is named.
        self.assertEqual([x["zone"] for x in found["call"]["not_placed"]], ["zone-far"])
        self.assertIn("Sample", found["call"]["ours"])
        self.assertEqual(page([GAP, Q, R], inputs(*LOWS, votes=()))["call"]["text"], words.NO_RANK)
        self.assertEqual(page([GAP], given)["call"]["text"], words.NO_CALL_TODAY)

    def test_in_doubt_the_high_stops_each_rank(self):
        """Only the join says "incomplete", and only with a center and no zone."""
        for doubt in (
            {"incomplete": False},
            {"incomplete": "yes"},
            {"incomplete": 1},
            {"forecast": "not_known"},
            {"forecast": "none"},
            {"bands_proven": True},
            {"touches": P.touches},
        ):
            found = page([replace(GAP, **doubt), Q, R], inputs(*LOWS, HIGH))
            self.assertEqual(set(ranks(found).values()), {None}, doubt)
            self.assertEqual(found["call"]["text"], words.NO_CALL_TODAY, doubt)
            self.assertIsNotNone(items(found)["p"]["not_placed"], doubt)
            self.assertEqual(items(found)["p"]["high_may_apply"], None, doubt)

    def test_an_other_place_that_is_not_proven_still_stops_all(self):
        other = Place("r", (), make.LINK, forecast="published")
        found = page([GAP, Q, other], inputs(*LOWS, HIGH))
        self.assertEqual(set(ranks(found).values()), {None})
        self.assertEqual(found["call"]["text"], words.NO_CALL_TODAY)

    def test_when_nothing_could_be_read(self):
        """Then each place can have a High."""
        found = view.view(ON, [GAP, Q], lambda: None, DAY, NOW)
        self.assertEqual(set(ranks(found).values()), {None})
        self.assertEqual(found["call"]["text"], words.NO_CALL_TODAY)

    def test_a_place_that_fails_in_an_other_way_stops_the_call(self):
        broken = replace(inputs(*LOWS, HIGH), votes={**inputs().votes, "p": 7})
        found = page([GAP, Q, R], broken)
        self.assertEqual(found["failed_checks"], ["place_unreadable"])
        self.assertEqual(set(ranks(found).values()), {None})

    def test_after_a_failed_check_its_high_stops_the_call(self):
        """Also a High that only its row has, and that the inputs do not show any more."""
        rows = [place.look_at(x, inputs(*LOWS, HIGH), DAY, NOW) for x in (GAP, Q)]
        self.assertEqual((rows[0].high_may_apply, rows[0].high_not_placed), ((HIGH,), ()))
        held = place.hold_back(rows, {"p"}, inputs(*LOWS), DAY, NOW)
        found = {row.place.id: row for row in held}
        self.assertEqual(found["p"].high_not_placed, (HIGH,))
        self.assertEqual({row.rank for row in held}, {None})
        self.assertEqual(place.call(held), words.NO_CALL_TODAY)

    def test_it_changes_no_rank_of_another_place(self):
        """On many days: the others have the rank that they have without it."""
        rng, seen, highs = random.Random(59), 0, 0
        for _ in range(300):
            levels = [make.level("zone-" + n, rng.randint(1, 5)) for n in "qr"]
            levels += [make.level("zone-far", rng.randint(1, 5))]
            given = inputs(*levels, ground=rng.choice((NAMES, "q", "qr")))
            with_it, without = page([GAP, Q, R], given), page([Q, R], given)
            self.assertEqual(ranks(with_it), {"p": None, **ranks(without)})
            seen += any(ranks(without).values())
            highs += any(x.danger >= 4 for x in levels) and any(ranks(with_it).values())
        self.assertTrue(seen > 50 and highs > 50, (seen, highs))


class TheCallOfThePage(unittest.TestCase):
    """No fault and no end may turn "No call for this day" into "No rank"."""

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def part(self, answer, now=NOW):
        asked = SimpleNamespace(
            setting=ON, names={n: n for n in NAMES}, centers=CENTERS, of=lambda day, at: answer
        )
        return backcountry_page.for_page([DAY.isoformat()], now, asked)[DAY.isoformat()]

    def call(self, *args):
        part = self.part(*args)
        return part["call"]["text"], len(part["ranked"]), bool(part["failed_checks"])

    def test_after_a_fault_there_is_never_a_call(self):
        for levels in (LOWS, (*LOWS, HIGH), (make.level("zone-q", 4), make.level("zone-r", 2))):
            for places in ([GAP, Q, R], [P, Q, R]):
                answer = page(places, inputs(*levels))
                for fault in ({"return_value": ["rank_order"]}, {"side_effect": RuntimeError}):
                    with (
                        self.subTest(levels=len(levels), places=places[0], fault=fault),
                        mock.patch.object(backcountry_check, "faults", **fault),
                    ):
                        self.assertEqual(self.call(answer), (words.NO_CALL_TODAY, 0, True))

    def test_after_a_fault_a_place_with_gaps_still_says_so(self):
        """With a High in force and without one. The fault can be in the check of the page, or in
        the check of the rules."""
        told = ["check_failed", "place_incomplete"]
        whole = check.Faults(whole=("rank_order",))
        for levels in (LOWS, (*LOWS, HIGH)):
            answer = page([GAP, Q, R], inputs(*levels))
            for fault in ({"return_value": ["rank_order"]}, {"side_effect": RuntimeError}):
                with mock.patch.object(backcountry_check, "faults", **fault):
                    found = items_of(self.part(answer))
                self.assertEqual([r["code"] for r in found["p"]["reasons"]], told)
                self.assertIsNone(found["p"]["high"])
                for other in "qr":
                    self.assertEqual([r["code"] for r in found[other]["reasons"]], told[:1])
            with mock.patch.object(check, "faults", return_value=whole):
                found = items_of(self.part(page([GAP, Q, R], inputs(*levels))))
            self.assertEqual([r["code"] for r in found["p"]["reasons"]], told)
            self.assertEqual([r["code"] for r in found["q"]["reasons"]][:1], told[:1])
            self.assertNotIn(told[1], [r["code"] for r in found["q"]["reasons"]])

    def test_after_a_fault_a_place_with_gaps_is_the_same_with_and_without_a_high(self):
        with mock.patch.object(backcountry_check, "faults", return_value=["rank_order"]):
            without, with_one = (
                items_of(self.part(page([GAP, Q, R], inputs(*levels))))["p"]
                for levels in (LOWS, (*LOWS, HIGH))
            )
        self.assertEqual(without, with_one)

    def last_end(self, answer):
        """Just after the last rank ends, and the answer is still the kept one."""
        found = [x["remove_rank_after"] for x in self.part(answer)["ranked"]]
        self.assertTrue(found)
        return max(map(datetime.fromisoformat, found)) + timedelta(seconds=1)

    def test_a_kept_answer_whose_ranks_are_over(self):
        for levels, text in (((*LOWS, HIGH), words.NO_CALL_TODAY), (LOWS, words.NO_RANK)):
            answer = page([GAP, Q, R], inputs(*levels))
            self.assertEqual(self.call(answer), (words.RANKED, 2, False))
            later = self.last_end(answer)
            self.assertEqual(self.call(answer, later), (text, 0, False))

    def test_an_answer_that_does_not_say_it_may_have_a_high(self):
        answer = page([GAP, Q, R], inputs(*LOWS))
        for row in answer["places"]:
            del row["high_is_possible"]
        self.assertEqual(self.call(answer), (words.RANKED, 2, False))
        later = self.last_end(answer)
        self.assertEqual(self.call(answer, later), (words.NO_CALL_TODAY, 0, False))
        names = {n: n for n in NAMES}
        part = backcountry_page.make(answer, DAY, later, names, CENTERS)
        part["call"]["text"] = words.NO_RANK
        faults = backcountry_check.faults(part, answer, DAY, later, names, CENTERS)
        self.assertEqual(faults, ["call_is_wrong"])

    def test_the_answer_says_it_only_where_a_high_may_apply(self):
        for levels, places, expected in (
            ((*LOWS, HIGH), [GAP, Q, R], ["p"]),
            (LOWS, [GAP, Q, R], []),
            ((*LOWS, HIGH), [P, Q, R], []),
        ):
            rows = page(places, inputs(*levels))["places"]
            self.assertEqual([x["id"] for x in rows if x["high_is_possible"]], expected)

    def test_the_check_of_the_page_finds_a_lost_high(self):
        answer = page([GAP, Q, R], inputs(*LOWS, HIGH))
        names, later = {n: n for n in NAMES}, self.last_end(answer)
        part = backcountry_page.make(answer, DAY, later, names, CENTERS)
        faults = backcountry_check.faults(part, answer, DAY, later, names, CENTERS)
        self.assertEqual((part["call"]["text"], faults), (words.NO_CALL_TODAY, []))
        part["call"].update(text=words.NO_RANK, sources=[])
        faults = backcountry_check.faults(part, answer, DAY, later, names, CENTERS)
        self.assertEqual(faults, ["call_is_wrong"])

    def sources(self, answer, now=NOW):
        part = self.part(answer, now)
        self.assertEqual(part["failed_checks"], [])
        return part["call"]["sources"], part

    def test_no_call_from_a_place_with_gaps_names_its_center(self):
        """The same credit as at another place, and never the level."""
        answer = page([GAP, Q, R], inputs(*LOWS, HIGH, votes=()))
        (source,), part = self.sources(answer)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)
        self.assertEqual([x["high"] for x in items_of(part).values()], [None] * 3)
        self.assertEqual(
            (source["center"], source["zone"], source["url"], source["valid_to"]),
            (HIGH.center_name, "zone-far", HIGH.link, HIGH.valid_to.isoformat()),
        )
        self.assertEqual(set(source) & {"rating", "danger"}, set())
        self.assertIn(HIGH.center_name, part["call"]["ours"])
        self.assertLessEqual(datetime.fromisoformat(part["good_until"]), HIGH.valid_to)

    def test_the_center_has_its_name_only_when_there_is_no_call(self):
        answer = page([GAP, Q, R], inputs(*LOWS, HIGH))
        self.assertEqual(self.sources(answer)[0], [])
        found, _ = self.sources(answer, self.last_end(answer))
        late = HIGH.valid_to > self.last_end(answer)
        self.assertEqual([s["zone"] for s in found], ["zone-far"] if late else [])
        for levels in (LOWS, (make.level("zone-q", 4), make.level("zone-r", 4))):
            answer = page([GAP, Q, R], inputs(*levels, votes=()))
            self.assertNotIn("zone-far", json.dumps(self.part(answer)))

    def test_a_center_that_is_not_in_the_list_or_a_rating_that_is_over(self):
        """The sentence stays, and nobody is named."""
        answer = page([GAP, Q, R], inputs(*LOWS, HIGH, votes=()))
        for change, now in (
            ({"center": "Another Center"}, NOW),
            ({"valid_to": NOW.isoformat()}, NOW),
        ):
            other = json.loads(json.dumps(answer))
            other["call"]["may_apply"][0].update(change)
            found, part = self.sources(other, now)
            self.assertEqual((found, part["call"]["text"]), ([], words.NO_CALL_TODAY))
        old = json.loads(json.dumps(answer))
        del old["call"]["may_apply"]
        self.assertEqual(self.sources(old)[0], [])

    def test_the_check_of_the_page_finds_a_wrong_source(self):
        answer = page([GAP, Q, R], inputs(*LOWS, HIGH, votes=()))
        names = {n: n for n in NAMES}
        part = backcountry_page.make(answer, DAY, NOW, names, CENTERS)

        def faults(change):
            wrong = json.loads(json.dumps(part))
            change(wrong)
            return backcountry_check.faults(wrong, answer, DAY, NOW, names, CENTERS)

        for change, fault in (
            (lambda p: None, None),
            (lambda p: p["call"].update(sources=[]), "call_source_is_wrong"),
            (lambda p: p["call"]["sources"][0].update(zone="x"), "call_source_is_wrong"),
            (lambda p: p["call"]["sources"][0].update(danger=4), "call_source_has_a_level"),
            (lambda p: p["call"].update(ours=None), "call_has_no_credit"),
            (lambda p: p.update(good_until=None), "end_is_too_late"),
        ):
            self.assertEqual(faults(change), [fault] if fault else [])

    def test_the_end_of_the_source_is_an_end_of_the_page(self):
        """With nothing else that ends, the page still has to look again at the end of the High."""
        answer, names = page([GAP], inputs(HIGH, votes=())), {"p": "p"}
        part = backcountry_page.make(answer, DAY, NOW, names, CENTERS)
        self.assertEqual(datetime.fromisoformat(part["good_until"]), HIGH.valid_to)
        for end in (None, (HIGH.valid_to + timedelta(seconds=1)).isoformat()):
            wrong = part | {"good_until": end}
            faults = backcountry_check.faults(wrong, answer, DAY, NOW, names, CENTERS)
            self.assertEqual(faults, ["end_is_too_late"])

    def test_a_place_with_gaps_looks_the_same_with_and_without_a_high(self):
        """high_is_possible is for the sentence alone. The place must not show it."""
        for votes in (NAMES, ()):
            with_high, without = (
                self.part(page([GAP, Q, R], inputs(*levels, votes=votes)))
                for levels in ((*LOWS, HIGH), LOWS)
            )
            self.assertEqual(items_of(with_high), items_of(without))
            self.assertNotIn("high_is_possible", json.dumps([with_high, without]))


def items_of(part):
    lists = "ranked", "high_or_extreme", "not_ranked"
    return {x["place"]: x for name in lists for x in part[name]}


class AHighWithNoClass(unittest.TestCase):
    def test_only_its_place_goes_behind_the_others(self):
        for number in (4, 5):
            given = inputs(make.level("zone-p", number), *LOWS, ground="qr")
            found = page([P, Q, R], given)
            self.assertEqual(ranks(found), {"q": 1, "r": 2, "p": None})
            self.assertEqual([p["id"] for p in found["places"]], ["q", "r", "p"])
            item = items(found)["p"]
            self.assertEqual((item["where"], item["not_placed"]), ("high_or_extreme", None))
            self.assertEqual(item["line"]["published"]["danger"], number)
            self.assertEqual(item["line"]["terrain"]["not_known"], "Terrain class not known")
            self.assertEqual((found["call"]["text"], found["failed_checks"]), (words.RANKED, []))

    def test_with_weather_missing_too_it_is_in_the_last_list(self):
        given = inputs(make.level("zone-p", 4), *LOWS, ground="qr", votes="qr")
        found = page([P, Q, R], given)
        self.assertEqual(items(found)["p"]["where"], "not_ranked")
        self.assertEqual(ranks(found), {"q": 1, "r": 2, "p": None})

    def test_alone_there_is_no_call(self):
        given = inputs(make.level("zone-p", 4), *LOWS, ground=())
        self.assertEqual(page([P, Q, R], given)["call"]["text"], words.NO_CALL_TODAY)

    def test_a_high_that_its_line_does_not_show_still_stops_all(self):
        """The newest forecast of the zone was not read, and it may hold a High."""
        guess = make.level("zone-p", 4, is_guess=True, newest_not_read=True)
        shown = make.level("zone-p", 4)
        more = replace(guess, danger=5)  # the line shows one High, and not this one
        for levels in ((guess,), (make.level("zone-p", 2), guess), (shown, more)):
            found = page([P, Q, R], inputs(*levels, *LOWS, ground="qr"))
            self.assertEqual(set(ranks(found).values()), {None})
            self.assertEqual(found["call"]["text"], words.NO_CALL_TODAY)


class TheSources(unittest.TestCase):
    def found(self, number, place_=P):
        given = inputs(make.level("zone-p", 2))
        return page([replace(place_, sources_not_read=number)], given)

    def test_the_words(self):
        for number, text in (
            (0, None),
            (1, "We could not read 1 of its sources"),
            (12, "We could not read 12 of its sources"),
        ):
            item = items(self.found(number))["p"]
            self.assertEqual(item["sources_not_read"], {"count": number, "text": text})
            self.assertEqual((item["rank"], item["incomplete"]), (1, False))

    def test_with_no_number_the_place_has_no_level(self):
        for number in (None, -1, 1.0, "1", True):
            found = self.found(number)
            item = items(found)["p"]
            self.assertEqual((item["line"], item["rank"]), (None, None), number)
            self.assertIsNone(item["sources_not_read"]["text"])
            self.assertEqual(found["failed_checks"], [], number)
        given = inputs(*LOWS, HIGH)
        found = page([replace(P, sources_not_read=None), Q, R], given)
        self.assertEqual(set(ranks(found).values()), {None})

    def test_when_the_rules_let_no_number_through(self):
        """The other places keep their answer, and this one gets no rank."""
        places = [replace(P, sources_not_read=None), Q, R]
        with mock.patch.object(place, "is_proven", lambda x: x.bands_proven is True):
            found = page(places, inputs(make.level("zone-p", 2), *LOWS))
        item = items(found)["p"]
        self.assertEqual(item["sources_not_read"], {"count": None, "text": None})
        self.assertIsNone(item["rank"])
        self.assertEqual(len(found["places"]), 3)
        self.assertTrue(found["failed_checks"])

    def test_the_words_on_the_bands(self):
        every = "Highest level of the zone, all elevations"
        for bands, text in ((make.BANDS, every), (make.BANDS[:2], None), (make.BANDS[:1], None)):
            one = make.place("p", bands)
            given = inputs(*(make.level("zone-p", 2, band) for band in bands))
            line = items(page([one], given))["p"]["line"]
            self.assertEqual(line["published"]["bands_text"], text)
            # A second zone with one band only.
            more = replace(one, touches=(*one.touches, *Q.touches))
            line = items(page([more], replace(given, levels=[*given.levels, LOWS[0]])))["p"]["line"]
            self.assertIsNone(line["published"]["bands_text"])


class TheSecondCheck(unittest.TestCase):
    """It reads the inputs and the place by its own way. A fault of the rules has a name there."""

    def rows(self, places, given):
        rows = [place.look_at(x, given, DAY, NOW) for x in places]
        return {r.place.id: r for r in place.rank(rows, given.longest_drive_min)}

    def names(self, rows, given):
        return check.faults(list(rows.values()), given, DAY, NOW).names()

    def test_right_ones_pass(self):
        for given in (inputs(*LOWS, HIGH), inputs(make.level("zone-p", 4), *LOWS, ground="qr")):
            for first in (GAP, P):
                rows = self.rows([first, Q, R], given)
                self.assertEqual(self.names(rows, given), [])

    def test_a_high_that_an_incomplete_place_does_not_say(self):
        given = inputs(*LOWS, HIGH)
        rows = self.rows([GAP, Q, R], given)
        rows["p"] = replace(rows["p"], high_may_apply=())
        self.assertEqual(self.names(rows, given), ["high_is_not_seen"])

    def test_a_place_that_is_taken_for_an_incomplete_one(self):
        """The rules lose the High of a place that the join can not place for another reason."""
        given = inputs(*LOWS, HIGH)
        for wrong in (
            replace(GAP, incomplete=False),
            replace(GAP, forecast="not_known"),
            replace(GAP, touches=P.touches),
        ):
            rows = self.rows([GAP, Q, R], given)
            rows["p"] = replace(rows["p"], place=wrong)
            found = self.names(rows, given)
            self.assertIn("high_is_not_seen", found)
            self.assertIn("incomplete_is_wrong", found)
            # Also with no word at all.
            rows["p"] = replace(rows["p"], high_may_apply=(), reasons=("no_band",))
            self.assertEqual(self.names(rows, given), ["high_is_not_seen"])

    def test_a_proof_of_no_center_that_is_old_or_has_no_source(self):
        """The rules take the place for one with no center, and lose the High."""
        given = inputs(*LOWS, HIGH)
        proof = place.NoCenterProof("https://example.org/map", DAY - timedelta(days=9), True)
        none = Place("p", (), make.LINK, forecast="none", no_center_proof=proof)
        rows = self.rows([none, Q, R], given)
        self.assertEqual(self.names(rows, given), [])
        for bad in (
            {"read_on": None},
            {"read_on": DAY - timedelta(days=400)},
            {"read_on": DAY + timedelta(days=9)},
            {"source": None},
            {"source": "http://example.org/map"},
            {"outside_all_zones": "yes"},
        ):
            wrong = replace(none, no_center_proof=replace(proof, **bad))
            wrong_rows = {**rows, "p": replace(rows["p"], place=wrong)}
            self.assertIn("high_is_not_seen", self.names(wrong_rows, given), bad)

    def test_a_level_at_an_incomplete_place(self):
        given = inputs(make.level("zone-p", 1), *LOWS)
        rows = self.rows([P, Q, R], given)
        rows["p"] = replace(rows["p"], place=replace(P, incomplete=True))
        self.assertEqual(self.names(rows, given), ["level_at_an_incomplete_place"])

    def test_a_level_with_no_number_of_sources(self):
        given = inputs(make.level("zone-p", 1), *LOWS)
        rows = self.rows([P, Q, R], given)
        for number in (None, -1, True, "0"):
            rows["p"] = replace(rows["p"], place=replace(P, sources_not_read=number))
            self.assertEqual(self.names(rows, given), ["danger_is_not_the_published_one"])

    def test_a_rank_beside_a_high_that_has_no_place(self):
        given = inputs(*LOWS)
        rows = self.rows([P, Q, R], given)
        rows["p"] = replace(rows["p"], high_not_placed=(HIGH,))
        self.assertEqual(self.names(rows, given), ["rank_beside_a_high_that_has_no_place"])

    def test_a_high_with_no_class_keeps_its_own_checks(self):
        given = inputs(make.level("zone-p", 4), *LOWS, ground="qr")
        rows = self.rows([P, Q, R], given)
        low = replace(rows["p"], line=replace(rows["p"].line, danger=2))
        self.assertIn("danger_is_not_the_published_one", self.names({**rows, "p": low}, given))
        first = replace(rows["p"], rank=1, reasons=())
        self.assertIn("rank_without_a_class", self.names({**rows, "p": first}, given))

    def test_the_rules_and_the_check_agree_on_many_days(self):
        """Places of each kind, and readings of each kind: the check finds no fault, so it raises
        no false alarm, and it sees each High that the rules see."""
        rng, seen = random.Random(61), 0
        proof = place.NoCenterProof("https://example.org/map", DAY - timedelta(days=9), True)
        none = Place("p", (), make.LINK, forecast="none", no_center_proof=proof)
        kinds = (P, GAP, none, replace(GAP, incomplete=False), replace(P, sources_not_read=None))
        for _ in range(600):
            places = [rng.choice(kinds), Q, replace(rng.choice((R, GAP)), id="r")]
            levels = [
                make.level(
                    zone,
                    rng.randint(1, 5),
                    valid_to=NOW + rng.uniform(-3, 60) * timedelta(hours=1),
                    read_at=NOW - rng.uniform(0, 7) * timedelta(hours=1),
                )
                for zone in ("zone-p", "zone-q", "zone-r", "zone-far")
                if rng.random() < 0.8
            ]
            given = inputs(*levels, ground=rng.choice((NAMES, "q", "qr")))
            rows = self.rows(places, given)
            self.assertEqual(self.names(rows, given), [], (places, levels))
            seen += any(r.high_may_apply for r in rows.values())
        self.assertGreater(seen, 50)


class TheWindAtTheHeight(unittest.TestCase):
    """The higher of the two winds counts (Appendix B). It can only add to the cautions."""

    def cautions(self, **change):
        given = inputs(make.level("zone-p", 1))
        given = replace(given, votes={"p": make.votes(**change)})
        found = page([P], given)
        self.assertEqual(found["failed_checks"], [], change)
        return {c["code"]: (c["value"], c["votes"]) for c in items(found)["p"]["cautions"]}

    def test_it_never_takes_one_away(self):
        rng = random.Random(6)
        more = 0
        for _ in range(300):
            snow = rng.choice((0.0, rng.uniform(0, 20)))
            low = {"wind_kmh": rng.uniform(0, 60), "snow_cm": snow, "corrected_snow_cm": snow}
            low["water_mm"] = snow
            before = self.cautions(**low)
            self.assertEqual(self.cautions(**low, wind_at_height_kmh=None), before)
            high = rng.uniform(0, 90)
            after = self.cautions(**low, wind_at_height_kmh=high)
            top = self.cautions(**{**low, "wind_kmh": max(high, low["wind_kmh"])})
            self.assertEqual(after, top)
            self.assertLessEqual(set(before), set(after))
            more += len(after) > len(before)
        self.assertGreater(more, 50)

    def test_a_value_that_is_none(self):
        for bad in (-1.0, float("nan"), float("inf"), "90", True):
            self.assertEqual(self.cautions(wind_at_height_kmh=bad), {}, bad)

    def test_the_second_check_reads_it_too(self):
        given = inputs(make.level("zone-p", 1))
        given = replace(given, votes={"p": make.votes(wind_at_height_kmh=60.0)})
        row = place.look_at(P, given, DAY, NOW)
        self.assertEqual(check.faults([row], given, DAY, NOW).names(), [])
        for code in ("strong_wind",):
            less = replace(row, cautions=tuple(c for c in row.cautions if c.code != code))
            self.assertIn("caution_is_missing", check.faults([less], given, DAY, NOW).names())
        calm = replace(given, votes={"p": make.votes()})
        self.assertIn("caution_is_wrong", check.faults([row], calm, DAY, NOW).names())


class TheSummary(unittest.TestCase):
    def made(self, places, given):
        names = {n: "Place " + n.upper() for n in NAMES}
        found = page(places, given)
        return summary.build((), names, DAY, NOW, NOW, ON, answer=found, centers=CENTERS)

    def test_an_incomplete_place(self):
        made = self.made([GAP, Q, R], inputs(*LOWS, HIGH))
        (row,) = (r for r in made["ratings_not_usable"] if r["places"] == ["p"])
        self.assertEqual((row["text"], row["may_be_high"]), (MAY, False))
        self.assertEqual(row["call"], words.NO_RANK)
        self.assertEqual(row["official_forecast"], make.LINK)
        self.assertEqual([r["code"] for r in row["reasons"]], ["place_incomplete"])

    def test_the_sources_stand_beside_the_danger(self):
        made = self.made(
            [replace(P, sources_not_read=3), Q], inputs(make.level("zone-p", 2), LOWS[0])
        )
        rows = [r for r in (*made["items"], *made["ratings_not_shown"]) if r["credit"]]
        found = {tuple(r["places"]): r["credit"].get("sources_not_read") for r in rows}
        text = "We could not read 3 of its sources"
        said = [{"place": "p", "name": "Place P", "text": text}]
        self.assertEqual(found, {("p",): said, ("q",): None})


class SwitchedOff(unittest.TestCase):
    def test_no_new_name_is_in_the_answer(self):
        given = inputs(*LOWS, HIGH)
        for setting in (view.Settings(), view.Settings(True), view.Settings(terrain_class=True)):
            plain = [Place(x.id, (), x.link) for x in (GAP, Q)]
            self.assertEqual(page([GAP, Q], given, setting), page(plain, given, setting))
            text = json.dumps(page([GAP, Q], given, setting))
            for word in ("incomplete", "may_apply", "sources", "bands", "High"):
                self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
