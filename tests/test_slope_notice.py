"""Design Doc 0024, version 1.3, section 4.1.3: a place whose class is known shows the class. Until
the rule for the slope above has passed its check, it also says "Slope above not known", and it has
no rank. The answer says which of three states it is. Each place, level and class is made up."""

import json
import unittest
from dataclasses import replace
from unittest import mock

import backcountry_sample as make
from backcountry_sample import BANDS, DAY, NOW, ON
from test_summary_state import CENTERS, NAMES

from ski_planner import summary
from ski_planner.backcountry import check, place, slope_above, view, words
from ski_planner.backcountry.place import Inputs
from ski_planner.backcountry.view import Settings

ABOVE = (
    "Slope above. Short steeper parts are not seen. "
    "The real slope close by can be several degrees steeper."
)

NOTICE = "Slope above not known"
NOT_PASSED = "No rank: the rule for the slope above a place has not passed its check yet"
NOTES = ["Model output, no field check", "Simple terrain can still avalanche"]
CHECKED, NOT_CHECKED = slope_above.PASSED, slope_above.NOT_CHECKED
# The last ones are values that nobody writes. None of them says that the check has passed.
NO_PASS = (NOT_CHECKED, None, "", "PASSED", "passed ", True, 1)


def rules(state, places="p", levels=None, setting=ON, votes=True, **ground):
    """The finished answer of the rules, with this state of the check."""
    levels = levels or [make.level("zone-p", 1)]
    inputs = Inputs(
        levels,
        {n: replace(make.ground(), **ground) for n in places},
        {n: make.votes() for n in places} if votes else {},
    )
    with mock.patch.object(slope_above, "CHECK", state):
        found = [make.place(n, BANDS[:1]) for n in places]
        return view.view(setting, found, lambda: inputs, DAY, NOW)


def build(answer, setting=ON):
    return summary.build((), NAMES, DAY, NOW, NOW, setting, answer=answer, centers=CENTERS)


def credits_of(made):
    rows = [*made["items"], *made["ratings_not_shown"]]
    return [r["credit"] for r in rows if r.get("credit")]


def classes(answer):
    """The classes beside the one rating of the summary."""
    (credit,) = credits_of(build(answer))
    return credit.get("classes")


class TheRules(unittest.TestCase):
    def one(self, state, **more):
        answer = rules(state, **more)
        self.assertEqual(answer["failed_checks"], [])
        (item,) = answer["places"]
        return item, item["line"]["terrain"], [r["code"] for r in item["reasons"]]

    def test_not_checked(self):
        for state in NO_PASS:
            for above in (slope_above.NO, slope_above.YES, slope_above.NOT_KNOWN):
                item, land, codes = self.one(state, slope_above=above)
                self.assertEqual(
                    land["slope_above"], {"state": "not_checked", "notice": NOTICE}, state
                )
                self.assertEqual((land["class"], item["rank"]), ("simple", None))
                self.assertEqual(codes, ["slope_above_not_checked"])
                self.assertIsNone(item["no_caution"])

    def test_checked_and_not_known_for_this_place(self):
        for above in (slope_above.NOT_KNOWN, None, "", "passed"):
            item, land, codes = self.one(CHECKED, slope_above=above)
            self.assertEqual(land["slope_above"], {"state": "not_known", "notice": NOTICE})
            self.assertEqual((land["class"], item["rank"]), ("simple", None))
            self.assertEqual(codes, ["slope_above_not_known"])
            self.assertIsNone(item["no_caution"])

    def test_known(self):
        for above, notice in ((slope_above.NO, None), (slope_above.YES, ABOVE)):
            item, land, codes = self.one(CHECKED, slope_above=above)
            self.assertEqual(land["slope_above"], {"state": "known", "notice": notice})
            self.assertEqual((land["class"], item["rank"], codes), ("simple", 1, []))

    def test_a_runout_before_the_check(self):
        """The first line of the table: the caution, and still no rank."""
        item, land, codes = self.one(NOT_CHECKED, runout_v2=True)
        self.assertEqual(land["slope_above"], {"state": "not_checked", "notice": ABOVE})
        self.assertEqual((item["rank"], codes), (None, ["slope_above_not_checked"]))

    def test_a_row_that_says_nothing_is_not_checked(self):
        row = place.unreadable(make.place("p", BANDS[:1]))
        self.assertEqual(row.slope_state, "not_checked")

    def test_with_no_class_nothing_of_the_ground_shows(self):
        for state in (NOT_CHECKED, CHECKED):
            _, land, codes = self.one(state, max_slope_deg=None)
            self.assertEqual((land["class"], land["slope_above"]), (None, None))
            self.assertEqual(codes, ["terrain_no_data"])


class TheSecondCheck(unittest.TestCase):
    """It works the state out by itself. With a fault the place has no line, so no class."""

    def setUp(self):
        self.inputs = Inputs([make.level("zone-p", 1)], {"p": make.ground()}, {"p": make.votes()})

    def names(self, state, **changes):
        with mock.patch.object(slope_above, "CHECK", state):
            row = place.look_at(make.place("p", BANDS[:1]), self.inputs, DAY, NOW)
            return check.faults([replace(row, **changes)], self.inputs, DAY, NOW).names()

    def test_a_wrong_state(self):
        fault = ["slope_above_state_is_wrong"]
        for state in NO_PASS:
            self.assertEqual(self.names(state), [], state)
            for said in ("known", "not_known", "", None):
                self.assertEqual(self.names(state, slope_state=said), fault, (state, said))
        self.assertEqual(self.names(CHECKED), [])
        for said in ("not_checked", "not_known", None):
            self.assertEqual(self.names(CHECKED, slope_state=said), fault, said)

    def test_a_state_without_its_reason(self):
        self.assertEqual(self.names(NOT_CHECKED, reasons=()), ["slope_above_state_is_wrong"])

    def test_the_place_then_shows_no_class(self):
        right = place.look_at
        wrong = lambda *args: replace(right(*args), slope_state="known")
        with mock.patch.object(place, "look_at", wrong):
            answer = rules(NOT_CHECKED)
        self.assertEqual(answer["failed_checks"], ["slope_above_state_is_wrong"])
        self.assertIsNone(answer["places"][0]["line"])
        self.assertEqual(credits_of(build(answer)), [])


class TheAnswerForThePage(unittest.TestCase):
    def test_not_checked(self):
        for state in NO_PASS:
            (row,) = classes(rules(state))
            ours = row.pop("ours")
            self.assertIn("Our own class", ours)
            self.assertIn("It is not a statement of Sample Avalanche Center", ours)
            self.assertEqual(
                row,
                {
                    "place": "p",
                    "name": NAMES["p"],
                    "class": "simple",
                    "text": "Terrain class: Simple",
                    "slope_above": {"state": "not_checked", "notice": NOTICE},
                    "no_rank": [NOT_PASSED],
                    "notes": NOTES,
                },
            )

    def test_the_other_states(self):
        for above, state, notice, no_rank in (
            (slope_above.NOT_KNOWN, "not_known", NOTICE, ["No rank"]),
            (slope_above.YES, "known", ABOVE, []),
            (slope_above.NO, "known", None, []),
        ):
            (row,) = classes(rules(CHECKED, slope_above=above))
            self.assertEqual(row["slope_above"], {"state": state, "notice": notice})
            self.assertEqual(row["no_rank"], no_rank)
            self.assertEqual(row["notes"], NOTES)

    def test_each_other_reason_stands_too(self):
        (row,) = classes(rules(NOT_CHECKED, votes=False))
        self.assertEqual(row["no_rank"], [NOT_PASSED, "Weather not known"])

    def test_known_beside_a_reason_that_says_something_else(self):
        """An answer that contradicts itself: the reading with no rank counts."""
        for code, state in (
            ("slope_above_not_checked", "not_checked"),
            ("slope_above_not_known", "not_known"),
        ):
            answer = rules(CHECKED)
            why = {"code": code, "text": words.REASONS[code]}
            answer["places"][0]["reasons"].append(why)
            (row,) = classes(answer)
            self.assertEqual(row["slope_above"], {"state": state, "notice": NOTICE})
            self.assertTrue(row["no_rank"][0].startswith("No rank"), row["no_rank"])

    def test_known_with_the_notice_that_it_is_not_known(self):
        answer = rules(CHECKED)
        answer["places"][0]["line"]["terrain"]["slope_above"]["notice"] = NOTICE
        (row,) = classes(answer)
        self.assertEqual(row["slope_above"], {"state": "not_checked", "notice": NOTICE})
        self.assertEqual(row["no_rank"], [NOT_PASSED])

    def test_the_caution_is_there_and_the_notice_is_gone(self):
        answer = rules(CHECKED, slope_above=slope_above.YES)
        land = answer["places"][0]["line"]["terrain"]
        self.assertEqual(land["slope_above"], {"state": "known", "notice": ABOVE})
        land["slope_above"]["notice"] = None
        (row,) = classes(answer)
        self.assertEqual(row["slope_above"], {"state": "known", "notice": ABOVE})

    def test_no_rank_stands_before_another_reason_too(self):
        (row,) = classes(rules(CHECKED, votes=False))
        self.assertEqual(row["slope_above"], {"state": "known", "notice": None})
        self.assertEqual(row["no_rank"], ["No rank", "Weather not known"])

    def test_a_state_that_is_missing_or_odd_is_not_checked(self):
        """The answer of the rules can be of another version."""
        for odd in (
            None,
            {},
            {"state": None},
            {"state": "passed"},
            {"state": True},
            {"notice": ABOVE},
            "known",
            1,
        ):
            for is_gone in (False, True):
                answer = json.loads(json.dumps(rules(CHECKED)))
                land = answer["places"][0]["line"]["terrain"]
                land["slope_above"] = odd
                if is_gone:
                    del land["slope_above"]
                (row,) = classes(answer)
                self.assertEqual(
                    row["slope_above"], {"state": "not_checked", "notice": NOTICE}, odd
                )
                self.assertEqual(row["no_rank"], [NOT_PASSED], odd)

    def test_a_state_without_its_words_gets_them(self):
        answer = json.loads(json.dumps(rules(NOT_CHECKED)))
        del answer["places"][0]["line"]["terrain"]["slope_above"]["notice"]
        (row,) = classes(answer)
        self.assertEqual(row["slope_above"], {"state": "not_checked", "notice": NOTICE})

    def test_the_class_never_goes_without_its_notes(self):
        for name in ("notes", "ours"):
            answer = json.loads(json.dumps(rules(CHECKED)))
            answer["places"][0]["line"]["terrain"][name] = None
            self.assertIsNone(classes(answer), name)

    def test_two_places_beside_one_rating(self):
        answer = rules(NOT_CHECKED, "pq", [make.level("zone-p", 2), make.level("zone-q", 2)])
        rows = [row for c in credits_of(build(answer)) for row in c["classes"]]
        self.assertEqual(sorted(r["place"] for r in rows), ["p", "q"])
        self.assertEqual({r["slope_above"]["state"] for r in rows}, {"not_checked"})

    def test_no_class_gives_no_row(self):
        (credit,) = credits_of(build(rules(NOT_CHECKED, max_slope_deg=None)))
        self.assertEqual(credit["terrain"], "Terrain class not known")
        self.assertNotIn("classes", credit)

    def test_a_rating_that_is_over_takes_the_class_with_it(self):
        answer = rules(NOT_CHECKED)
        later = NOW + view.danger.LEVEL_MAX_AGE
        made = summary.build((), NAMES, DAY, later, later, ON, answer=answer, centers=CENTERS)
        self.assertNotIn("Terrain class", json.dumps(made))
        self.assertIsNotNone(view.result_of(answer, "p", DAY, NOW).terrain)
        self.assertIsNone(view.result_of(answer, "p", DAY, later).terrain)

    def test_off_nothing_of_it_is_in_the_answer(self):
        plain = build(None, Settings())
        for setting in (Settings(), Settings(True, False), Settings(False, True)):
            made = build(rules(NOT_CHECKED, setting=setting), setting)
            self.assertEqual(made, plain)
            # Also when an answer comes in that was made with the settings on.
            made = build(rules(NOT_CHECKED), setting)
            self.assertEqual(made, plain)

    def test_a_log_can_not_show_the_class(self):
        result = view.result_of(rules(NOT_CHECKED), "p", DAY, NOW)
        self.assertEqual(result.terrain["class"], "simple")
        self.assertNotIn("simple", repr(result))


if __name__ == "__main__":
    unittest.main()
