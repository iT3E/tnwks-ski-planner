"""The second check compares each end, link, text and source of the finished list with the answer
of the rules. Each place and value here is made up."""

import copy
import unittest
from datetime import timedelta
from unittest import mock

import backcountry_sample as make
from backcountry_sample import NOW
from test_backcountry_page import Asked, Quiet, items, page_of, part_of, row

from ski_planner import backcountry_page
from ski_planner.backcountry import words

LATER = "2027-01-30T04:00:00Z"
SOON = (NOW + timedelta(minutes=30)).isoformat()


def with_a_source(answer):
    """sample-d has a High that the rules can not place. Its source ends first of all."""
    credit = row(answer, "sample-c")["line"]["published"]["credits"][0]
    source = {k: v for k, v in credit.items() if k not in ("rating", "danger")}
    row(answer, "sample-d")["line"] = None
    row(answer, "sample-d")["not_placed"] = {
        "text": words.HIGH_NOT_PLACED,
        "official_forecast": make.LINK,
        "sources": [{**source, "valid_to": SOON}],
        "not_out": False,
    }


class OneWrongField(Quiet):
    def day(self, change=None, rules=None, **how):
        """The day of the page when the list is made with this fault in it."""
        right = backcountry_page.make

        def wrong(*args):
            part = copy.deepcopy(right(*args))
            if change:
                change(part)
            return part

        with mock.patch.object(backcountry_page, "make", wrong):
            return part_of(page_of(Asked(rules), **how))

    def assertCaught(self, fault, change, rules=None, **how):
        self.assertEqual(self.day(None, rules, **how)["failed_checks"], [])
        part = self.day(change, rules, **how)
        self.assertIn(fault, part["failed_checks"])
        self.assertNobodyHasARank(part)
        for item in items(part).values():
            self.assertEqual(
                (item["published"], item["terrain"], item["cautions"], item["conflicts"]),
                (None, None, [], []),
            )
            self.assertIsNone(item["new_snow"]["value"])
            self.assertIsNone(item["remove_after"])
        self.assertEqual(items(part)["sample-c"]["high"]["text"], words.HIGH_NOT_PLACED)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)

    def field(self, place, *keys, value):
        def change(part):
            found = items(part)[place]
            for key in keys[:-1]:
                found = found[key]
            self.assertNotEqual(found[keys[-1]], value)
            found[keys[-1]] = value

        return change

    def each(self, fault, *keys, values, place="sample-a", rules=None):
        for value in values:
            with self.subTest(value=value):
                self.assertCaught(fault, self.field(place, *keys, value=value), rules)

    def test_valid_from(self):
        self.each("end_is_not_of_the_rules", "published", "valid_from", values=(None, LATER))

    def test_valid_to(self):
        self.each("end_is_not_of_the_rules", "published", "valid_to", values=(None, LATER))

    def test_remove_after(self):
        self.each("end_is_not_of_the_rules", "remove_after", values=(None, LATER))

    def test_remove_after_of_a_place_with_no_rating(self):
        self.each("end_is_not_of_the_rules", "remove_after", values=(LATER,), place="sample-d")

    def test_remove_rank_after(self):
        self.each("end_is_not_of_the_rules", "remove_rank_after", values=(None, LATER))

    def test_remove_rank_after_of_a_place_with_no_rank(self):
        self.each("end_is_not_of_the_rules", "remove_rank_after", values=(LATER,), place="sample-g")

    def test_good_until_with_no_end_of_the_source_of_a_high(self):
        def change(part):
            self.assertLess(part["good_until"], "2027-01-16T04:31")
            part["good_until"] = "2027-01-16T05:00:00Z"

        self.assertCaught("end_is_too_late", change, with_a_source)

    def test_good_until_is_nothing(self):
        self.assertCaught("end_is_too_late", lambda p: p.update(good_until=None))

    def test_conflicts(self):
        self.each("conflict_is_not_of_the_rules", "conflicts", values=([],))
        added = [{"kind": "published_danger", "zone": "x", "band": "x", "danger": [1, 2]}]
        self.each("conflict_is_not_of_the_rules", "conflicts", values=(added,), place="sample-d")

    def test_the_text_of_a_high(self):
        self.each(
            "high_is_not_of_the_rules",
            *("high", "text"),
            values=("ok", "", words.HIGH_POSSIBLE),
            place="sample-d",
            rules=with_a_source,
        )

    def test_the_link_of_a_high(self):
        self.each(
            "high_is_not_of_the_rules",
            *("high", "official_forecast"),
            values=(None, "https://example.org/other"),
            place="sample-d",
            rules=with_a_source,
        )

    def test_the_sources_of_a_high(self):
        def other(key, value):
            def change(part):
                items(part)["sample-d"]["high"]["sources"][0][key] = value

            return change

        for change in (
            self.field("sample-d", "high", "sources", value=[]),
            other("valid_to", LATER),
            other("zone", "zone-sample-a"),
            other("url", "https://example.org/other"),
        ):
            self.assertCaught("high_is_not_of_the_rules", change, with_a_source)

    def test_a_high_whose_credit_has_a_gap(self):
        """Its rating can not show, and the warning stands for it."""

        def gap(answer):
            row(answer, "sample-c")["line"]["published"]["credits"][0]["center"] = ""

        self.each(
            "high_is_not_of_the_rules",
            *("high", "text"),
            values=("ok",),
            place="sample-c",
            rules=gap,
        )

    def test_a_high_at_a_place_that_the_rules_did_not_look_at(self):
        names = {**make.NAMES, "sample-h": "Sample Hut"}
        change = self.field("sample-h", "high", "text", value="ok")
        self.assertCaught("high_is_not_of_the_rules", change, names=names)

    def test_a_high_that_the_rules_do_not_have(self):
        high = {"text": words.HIGH_NOT_PLACED, "official_forecast": make.LINK, "sources": []}
        self.each("high_is_not_of_the_rules", "high", values=(high,), place="sample-g")

    def test_the_official_forecast(self):
        for place in ("sample-a", "sample-d"):
            self.each(
                "link_is_not_of_the_rules",
                "official_forecast",
                values=(None, "https://example.org/other"),
                place=place,
            )

    def test_the_zone_in_a_credit(self):
        self.each(
            "credit_is_not_of_the_rules",
            *("published", "credits", 0, "zone"),
            values=("zone-sample-b",),
        )

    def test_each_other_field_of_a_credit(self):
        for key in ("band", "rating", "issued_at", "valid_from", "valid_to", "read_at", "url"):
            self.each("credit_is_not_of_the_rules", "published", "credits", 0, key, values=(LATER,))


if __name__ == "__main__":
    unittest.main()
