"""What backcountry.view offers to the summary. It passes on, and has no own rule."""

import unittest
from dataclasses import fields, replace
from datetime import timedelta
from unittest import mock

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON

from ski_planner import forbidden_words
from ski_planner.backcountry import danger, view, words
from ski_planner.backcountry.view import Settings

HOUR = timedelta(hours=1)
GOOD = make.level("zone-p", 4)
CASES = {
    "counts": GOOD,
    "old read": replace(GOOD, read_at=NOW - 7 * HOUR),
    "no read time": replace(GOOD, read_at=None),
    "old issue": replace(GOOD, issued=NOW - 73 * HOUR),
    "over": replace(GOOD, valid_from=NOW - 9 * HOUR, valid_to=NOW - HOUR),
    "a season": replace(GOOD, valid_to=NOW + 2000 * HOUR),
    "no credit": replace(GOOD, link=""),
    "a text": replace(GOOD, danger="High"),
    "no rating": replace(GOOD, danger=danger.NO_RATING, rating="No Rating"),
}


class Door(unittest.TestCase):
    def test_nothing_comes_out_while_a_setting_is_off(self):
        """And the rules are not even asked."""
        names = ("fault", "may_be_high", "is_apart", "may_be_shown")
        for setting in (Settings(), Settings(True, False), Settings(False, True)):
            with mock.patch.multiple(danger, **{n: mock.Mock() for n in names}):
                for level in CASES.values():
                    self.assertIsNone(view.judge(setting, level, DAY, NOW))
                for name in names:
                    getattr(danger, name).assert_not_called()

    def test_each_answer_is_the_one_of_the_rules(self):
        reasons = set()
        for name, level in CASES.items():
            with self.subTest(name):
                found = view.judge(ON, level, DAY, NOW)
                reason = danger.fault(level, DAY, NOW)
                self.assertEqual(found.reason, reason)
                self.assertEqual(found.text, words.REASONS[reason] if reason else None)
                self.assertEqual(found.apart, danger.is_apart(level, DAY, NOW))
                self.assertEqual(found.may_be_high, danger.may_be_high(level, DAY, NOW))
                self.assertEqual(found.may_be_shown, danger.may_be_shown(level, NOW))
                reasons.add(reason)
        self.assertGreater(len(reasons), 6)
        self.assertIn(None, reasons)

    def test_each_reason_of_a_reading_has_a_fixed_text(self):
        codes = {v for k, v in vars(danger).items() if k.isupper() and isinstance(v, str)}
        self.assertLessEqual({c for c in codes if c.startswith("level_")}, set(words.REASONS))

    def test_a_reading_counts_until_the_time_that_it_gives(self):
        for change in ({}, {"issued": NOW - 70 * HOUR}, {"read_at": NOW - 5 * HOUR}):
            level = replace(GOOD, **change)
            until = view.judge(ON, level, DAY, NOW).until
            self.assertGreater(until, NOW)
            last, after = until - timedelta(seconds=1), until + timedelta(seconds=1)
            self.assertIsNone(danger.fault(level, DAY, last), change)
            self.assertIsNotNone(danger.fault(level, DAY, after), change)

    def test_a_log_cannot_show_the_danger(self):
        found = view.judge(ON, GOOD, DAY, NOW)
        self.assertTrue(found.may_be_high)
        self.assertNotIn("high", repr(found).lower())
        self.assertIn("may_be_high", {f.name for f in fields(found)})

    def test_the_number_of_a_published_word(self):
        for number, word in danger.WORDS.items():
            self.assertEqual(view.number_of(f" {word.upper()} "), number)
        self.assertEqual(view.number_of("No Rating"), danger.NO_RATING)
        for bad in ("", "0", "4", "Safe", "4 - High", "Low danger", None, 4):
            self.assertIsNone(view.number_of(bad), bad)

    def test_the_word_check_is_the_one_for_backcountry_texts(self):
        for text in ("Conditions are good", "no risk", "Zone A, above the trees", "s\u200bafe"):
            expected = forbidden_words.refused_in_backcountry(text)
            self.assertEqual(view.refused_words(text), expected)


if __name__ == "__main__":
    unittest.main()
