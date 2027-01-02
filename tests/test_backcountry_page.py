"""The backcountry part of a ski day on the page. Each place and value here is made up."""

import copy
import json
import logging
import re
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest import mock

import backcountry_sample as make
from backcountry_sample import CENTERS, DAY, NAMES, NOW, ON
from test_ratings_page import results

from ski_planner import backcountry_check, backcountry_page, summary
from ski_planner.backcountry import cautions, check, slope_above, words
from ski_planner.backcountry import place as rules
from ski_planner.backcountry.view import Settings, view
from ski_planner.places import Center
from ski_planner.web import api

ABOVE = (
    "Slope above. Short steeper parts are not seen. "
    "The real slope close by can be several degrees steeper."
)

LISTS = ("ranked", "high_or_extreme", "not_ranked")


class Asked:
    """Stands for the rules: it counts the questions, and can change an answer."""

    def __init__(self, change=None, places=None, inputs=None):
        found = make.sample()
        self.places = places or found[0]
        self.inputs = inputs or found[1]
        self.change, self.days = change, []

    def __call__(self, day, now):
        self.days.append(day)
        made = copy.deepcopy(view(ON, self.places, lambda: self.inputs, day, now))
        if self.change:
            self.change(made)
        return made


def page_of(asked, now=NOW, names=NAMES, setting=ON, centers=CENTERS):
    return api.Answer(results(), summary.Ratings(setting, asked, names, centers)).get(now)


def part_of(page, day=DAY):
    return next(d["backcountry"] for d in page["days"] if d["date"] == day.isoformat())


def made(change=None, **how):
    return part_of(page_of(Asked(change), **how))


def items(part):
    return {x["place"]: x for name in LISTS for x in part[name]}


def row(answer, place_id):
    return next(p for p in answer["places"] if p["id"] == place_id)


def codes(item):
    return {r["code"] for r in item["reasons"]}


class Quiet(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def assertNobodyHasARank(self, part):
        self.assertEqual(part["ranked"], [])
        self.assertTrue(all(x["rank"] is None for x in items(part).values()))
        self.assertNotEqual(part["call"]["text"], words.RANKED)


class TheLists(Quiet):
    def test_each_place_is_in_one_list_on_each_day(self):
        page = page_of(Asked())
        self.assertGreater(len(page["days"]), 1)
        for day in page["days"]:
            found = [x["place"] for name in LISTS for x in day["backcountry"][name]]
            self.assertEqual(sorted(found), sorted(NAMES), day["date"])

    def test_the_rank_is_only_where_the_rules_give_one(self):
        part = made()
        self.assertEqual(
            [(x["place"], x["rank"]) for x in part["ranked"]], [("sample-a", 1), ("sample-b", 2)]
        )
        self.assertEqual(part["call"]["text"], words.RANKED)
        self.assertEqual(
            {c["center"] for c in part["call"]["credits"]}, {"Sample Avalanche Center"}
        )
        self.assertIn("not a statement of Sample Avalanche Center", part["call"]["ours"])

    def test_places_that_share_an_order_share_a_number(self):
        places = [make.place(n) for n in "pqr"]
        inputs = rules.Inputs(
            [make.level("zone-p", 2), make.level("zone-q", 1), make.level("zone-r", 1)],
            {n: make.ground() for n in "pqr"},
            {n: make.votes() for n in "pqr"},
        )
        part = part_of(page_of(Asked(None, places, inputs), names={n: n for n in "pqr"}))
        self.assertEqual(
            [(x["place"], x["rank"]) for x in part["ranked"]], [("q", 1), ("r", 1), ("p", 3)]
        )

    def test_a_high_has_a_list_of_its_own_and_no_number(self):
        part = made()
        self.assertEqual([x["place"] for x in part["high_or_extreme"]], ["sample-c"])
        item = part["high_or_extreme"][0]
        self.assertIsNone(item["rank"])
        self.assertEqual((item["published"]["danger"], item["published"]["word"]), (4, "High"))
        self.assertTrue(item["published"]["credits"])

    def test_the_list_with_no_order_is_by_name_and_has_each_reason(self):
        part = made()
        found = part["not_ranked"]
        self.assertEqual(
            [x["name"] for x in found],
            ["Sample Creek", "Sample Lake", "Sample Ridge", "Sample Woods"],
        )
        want = {
            "sample-g": "slope_above_not_known",
            "sample-e": "terrain_no_data",
            "sample-f": "weather_not_known",
            "sample-d": "level_read_too_old",
        }
        for item in found:
            self.assertIn(want[item["place"]], codes(item))
            self.assertIsNone(item["rank"])
            for reason in item["reasons"]:
                self.assertEqual(reason["text"], words.REASONS[reason["code"]])

    def test_the_slope_above_not_known_shows_the_class_and_no_rank(self):
        item = items(made())["sample-g"]
        self.assertEqual(item["terrain"]["class"], "simple")
        self.assertEqual(item["terrain"]["slope_above"]["notice"], words.SLOPE_NOT_KNOWN)
        self.assertIn("Our own class", item["terrain"]["ours"])
        self.assertEqual(item["terrain"]["notes"], list(words.CLASS_NOTES))
        self.assertIsNone(item["no_caution"])

    def test_a_missing_class_shows_the_danger_alone(self):
        item = items(made())["sample-e"]
        self.assertEqual(item["published"]["danger"], 2)
        self.assertIsNone(item["terrain"]["class"])
        self.assertEqual(item["terrain"]["not_known"], words.TERRAIN_NOT_KNOWN)
        self.assertFalse({c["code"] for c in item["cautions"]} & check.TERRAIN_CAUTIONS)

    def test_no_rating_shows_no_class_either(self):
        item = items(made())["sample-d"]
        self.assertIsNone(item["published"])
        self.assertIsNone(item["terrain"])


class TheCautions(Quiet):
    def test_each_one_has_its_value_in_us_units_and_its_source(self):
        found = {c["code"]: c for c in items(made())["sample-b"]["cautions"]}
        self.assertEqual((found["new_snow"]["value"], found["new_snow"]["unit"]), (8.7, "in"))
        self.assertEqual((found["new_snow"]["limit"], found["new_snow"]["votes"]), (3.9, 5))
        self.assertEqual(
            (found["strong_wind"]["value"], found["strong_wind"]["unit"]), (28.0, "mph")
        )
        self.assertEqual(
            (found["steep_ground"]["value"], found["steep_ground"]["unit"]), (38.0, "degrees")
        )
        self.assertIn("slope_above", found)
        for caution in found.values():
            self.assertTrue(caution["source"] and caution["reason"] and caution["ours"])

    def test_no_metric_unit_is_in_a_text_of_the_page(self):
        cold = make.votes(snow_cm=22.0, water_mm=22.0, wind_kmh=45.0, coldest_c=-9.0, rain_mm=1.0)
        asked = Asked()
        asked.inputs = replace(asked.inputs, votes={n: cold for n in NAMES})
        text = json.dumps(part_of(page_of(asked)))
        self.assertIn("rain_on_snow", text)
        self.assertIsNone(re.search(r"\d ?(cm|mm|m/s|km/h|km|m|C)\b", text))

    def test_no_shown_text_has_a_reference_number_of_ours(self):
        """Such as WEB-000: it is for our own notes, and a reader can do nothing with it."""
        ours = re.compile(r"\b[A-Z]{2,5}-\d{2,}\b")
        self.assertTrue(ours.search("A source (WEB-000)"))
        wet = make.votes(
            snow_cm=40.0, corrected_snow_cm=40.0, water_mm=40.0, rain_mm=3.0, wind_kmh=50.0
        )
        asked = Asked()
        asked.inputs = replace(asked.inputs, votes={n: wet for n in NAMES})
        answer = asked(DAY, NOW)
        part = backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS)
        self.assertIn("rain_on_snow", json.dumps(part))
        shown = [json.dumps(part), json.dumps(answer), json.dumps(words.REASONS)]
        # Also the cautions that no place of this test has.
        shown += [n.source for n in cautions.NUMBERS.values()]
        shown += [text for text in vars(words).values() if isinstance(text, str)]
        for text in shown:
            self.assertIsNone(ours.search(text), text[:60])

    def test_a_source_that_nobody_read_is_not_named(self):
        """The edition of 2022 was not read, and of Perla only the abstract."""
        sources = {code: n.source for code, n in cautions.NUMBERS.items()}
        self.assertNotIn("2022", " ".join(sources.values()))
        self.assertTrue(sources["rain_on_snow"].startswith("Our own rule"))
        self.assertIn("abstract", sources["steep_ground"])

    def test_all_cautions_of_the_rules_are_there(self):
        asked = Asked()
        part = part_of(page_of(asked))
        for place in view(ON, asked.places, lambda: asked.inputs, DAY, NOW)["places"]:
            want = [(c["code"], c["value"]) for c in place["cautions"]]
            got = [(c["code"], c["value"]) for c in items(part)[place["id"]]["cautions"]]
            self.assertEqual(got, want)

    def test_none_found_is_never_a_calm_word(self):
        place = make.place("p")
        inputs = rules.Inputs([make.level("zone-p", 1)], {"p": make.ground()}, {"p": make.votes()})
        part = part_of(page_of(Asked(None, [place], inputs), names={"p": "P"}))
        self.assertEqual(part["ranked"][0]["no_caution"], words.NO_CAUTION)
        self.assertEqual(part["ranked"][0]["notes"], list(words.PLACE_NOTES))


class NoPlaceIsMissingWithoutAWord(Quiet):
    def test_a_place_that_the_rules_did_not_look_at(self):
        part = made(names={**NAMES, "sample-h": "Sample Hut"})
        item = items(part)["sample-h"]
        self.assertEqual(codes(item), {"level_not_read"})
        self.assertEqual(item["high"]["text"], words.HIGH_POSSIBLE)
        self.assertNobodyHasARank(part)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)

    def test_a_place_with_no_name_is_still_there(self):
        part = made(names={k: v for k, v in NAMES.items() if k != "sample-a"})
        self.assertEqual(items(part)["sample-a"]["name"], "sample-a")

    def test_rules_that_fail(self):
        def broken(day, now):
            raise RuntimeError("High")

        page = page_of(broken)
        for day in page["days"]:
            part = day["backcountry"]
            self.assertEqual(sorted(items(part)), sorted(NAMES))
            self.assertTrue(all(codes(x) == {"level_not_read"} for x in items(part).values()))
            self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)
            self.assertNobodyHasARank(part)

    def test_an_answer_for_another_day(self):
        part = made(lambda a: a.update(ski_day="2027-01-01"))
        self.assertTrue(all(x["published"] is None for x in items(part).values()))
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)

    def test_a_list_that_cannot_be_read(self):
        class Gone(dict):
            def items(self):
                raise OSError("address")

        part = made(names=Gone())
        self.assertEqual(items(part), {})
        self.assertEqual(part["list_missing"], backcountry_page.LIST_MISSING)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)


class TheCredit(Quiet):
    """A rating shows with its whole credit, or not at all."""

    def test_a_credit_with_a_gap(self):
        for key in ("center", "zone", "issued", "valid_to", "read_at", "link"):

            def change(answer, key=key):
                row(answer, "sample-a")["line"]["published"]["credits"][0][key] = ""

            part = made(change)
            item = items(part)["sample-a"]
            self.assertEqual((item["published"], item["terrain"]), (None, None), key)
            self.assertIn("level_without_credit", codes(item))
            self.assertFalse({c["code"] for c in item["cautions"]} & check.TERRAIN_CAUTIONS)
            self.assertNobodyHasARank(part)

    def test_a_center_that_is_not_in_the_fixed_list(self):
        part = made(centers={"other": Center("other", "Other Center", make.LINK)})
        self.assertTrue(all(x["published"] is None for x in items(part).values()))
        self.assertIn("level_without_credit", codes(items(part)["sample-a"]))
        self.assertNobodyHasARank(part)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)
        self.assertNotIn("Sample Avalanche Center", json.dumps(part["call"]))

    def test_the_source_of_a_high_from_an_unknown_center(self):
        def change(answer):
            credit = row(answer, "sample-c")["line"]["published"]["credits"][0]
            source = {k: v for k, v in credit.items() if k not in ("rating", "danger")}
            sources = [source, {**source, "center": "Somebody"}]
            row(answer, "sample-d")["not_placed"] = {
                "text": words.HIGH_NOT_PLACED,
                "official_forecast": make.LINK,
                "sources": sources,
                "not_out": False,
            }

        part = made(change)
        high = items(part)["sample-d"]["high"]
        self.assertEqual(high["text"], words.HIGH_NOT_PLACED)
        self.assertEqual([s["center"] for s in high["sources"]], ["Sample Avalanche Center"])
        self.assertEqual(high["sources"][0]["url"], make.LINK)
        self.assertNotIn("Somebody", json.dumps(part))
        self.assertNobodyHasARank(part)

    def test_a_high_with_no_credit_keeps_its_warning(self):
        def change(answer):
            row(answer, "sample-c")["line"]["published"]["credits"][0]["center"] = ""

        part = made(change)
        self.assertEqual(items(part)["sample-c"]["high"]["text"], words.HIGH_NOT_PLACED)
        self.assertNobodyHasARank(part)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)
        self.assertIn("rank_held_back", codes(items(part)["sample-a"]))

    def test_a_class_without_the_words_that_it_is_ours(self):
        for key in ("ours", "notes"):

            def change(answer, key=key):
                row(answer, "sample-a")["line"]["terrain"][key] = None

            part = made(change)
            item = items(part)["sample-a"]
            self.assertIsNone(item["terrain"]["class"])
            self.assertIn("terrain_no_data", codes(item))
            self.assertNobodyHasARank(part)

    def test_a_state_of_the_slope_that_nobody_knows(self):
        def change(answer):
            row(answer, "sample-a")["line"]["terrain"]["slope_above"] = {"state": "fine"}

        part = made(change)
        item = items(part)["sample-a"]
        self.assertEqual(item["terrain"]["slope_above"]["state"], slope_above.STATE_NOT_CHECKED)
        self.assertIn("slope_above_not_checked", codes(item))
        self.assertNobodyHasARank(part)


class TheRankOfAnAnswerThatDoesNotFit(Quiet):
    """Without the second check, so that each protection stands alone."""

    def make(self, change):
        answer = Asked(change)(DAY, NOW)
        part = backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS)
        self.assertNobodyHasARank(part)
        return items(part)

    def test_a_rank_with_a_reason(self):
        why = {"code": "weather_not_known", "text": "Weather not known"}
        found = self.make(lambda a: row(a, "sample-a")["reasons"].append(why))
        self.assertEqual(found["sample-a"]["reasons"], [why])
        self.assertEqual(codes(found["sample-b"]), {"rank_check_failed"})

    def test_a_rank_that_is_over(self):
        for end in (NOW.isoformat(), None):
            self.make(lambda a, end=end: row(a, "sample-a")["line"].update(remove_rank_after=end))

    def test_no_calm_text_where_the_slope_above_is_not_known(self):
        answer = Asked(lambda a: row(a, "sample-g").update(no_caution=words.NO_CAUTION))(DAY, NOW)
        part = backcountry_page.make(answer, DAY, NOW, NAMES, CENTERS)
        self.assertIsNone(items(part)["sample-g"]["no_caution"])


class AnAnswerThatContradictsItself(Quiet):
    """The slope above is "known" in one field and not in another one."""

    def slope(self, answer, place_id):
        return row(answer, place_id)["line"]["terrain"]["slope_above"]

    def test_known_with_a_reason_of_the_slope(self):
        for code in ("slope_above_not_known", "slope_above_not_checked"):
            why = {"code": code, "text": words.REASONS[code]}
            part = made(lambda a, why=why: row(a, "sample-a")["reasons"].append(why))
            item = items(part)["sample-a"]
            self.assertEqual(item["terrain"]["slope_above"]["notice"], words.SLOPE_NOT_KNOWN)
            self.assertIn(code, codes(item))
            self.assertNobodyHasARank(part)

    def test_known_with_the_notice_that_it_is_not_known(self):
        part = made(lambda a: self.slope(a, "sample-a").update(notice=words.SLOPE_NOT_KNOWN))
        item = items(part)["sample-a"]
        self.assertEqual(item["terrain"]["slope_above"]["state"], "not_checked")
        self.assertIn("slope_above_not_checked", codes(item))
        self.assertNobodyHasARank(part)

    def test_the_caution_without_its_notice(self):
        part = made(lambda a: self.slope(a, "sample-b").update(notice=None))
        item = items(part)["sample-b"]
        self.assertEqual(item["rank"], 2)
        self.assertEqual(item["terrain"]["slope_above"]["notice"], ABOVE)

    def test_the_notice_without_its_caution_shows_no_value(self):
        part = made(lambda a: self.slope(a, "sample-a").update(notice=ABOVE))
        self.assertEqual(part["failed_checks"], ["slope_contradicts_itself"])
        self.assertNobodyHasARank(part)


class TheEnd(Quiet):
    def test_the_rank_is_gone_when_its_time_is_over(self):
        asked = Asked()
        old = make.votes(read_at=NOW - timedelta(hours=12) + timedelta(seconds=30))
        asked.inputs = replace(asked.inputs, votes={**asked.inputs.votes, "sample-a": old})
        answer = api.Answer(results(), summary.Ratings(ON, asked, NAMES, CENTERS))
        first = part_of(answer.get(NOW))
        self.assertEqual(items(first)["sample-a"]["rank"], 1)
        self.assertEqual(first["good_until"], "2027-01-16T04:00:30Z")
        later = part_of(answer.get(NOW + timedelta(seconds=31)))
        self.assertIsNone(items(later)["sample-a"]["rank"])
        self.assertIn("weather_not_known", codes(items(later)["sample-a"]))

    def test_each_end_is_after_now_and_not_after_good_until(self):
        part = made()
        ends = [x[k] for x in items(part).values() for k in ("remove_after", "remove_rank_after")]
        ends = [api.datetime.fromisoformat(e) for e in ends if e]
        self.assertTrue(ends)
        self.assertEqual(api.datetime.fromisoformat(part["good_until"]), min(ends))


class OneAnswer(Quiet):
    def test_the_rules_are_asked_one_time_for_each_day(self):
        asked = Asked()
        page = page_of(asked)
        self.assertEqual(len(asked.days), len(page["days"]))

    def test_the_summary_and_the_list_say_the_same(self):
        page = page_of(Asked())
        day = next(d for d in page["days"] if d["date"] == DAY.isoformat())
        rated = {p for i in day["summary"]["items"] if i["credit"] for p in i["places"]}
        rated |= {p for r in day["summary"]["ratings_not_shown"] for p in r["places"]}
        listed = {i for i, x in items(day["backcountry"]).items() if x["published"]}
        self.assertEqual(listed, rated)


class Off(Quiet):
    def test_nobody_asks_and_no_key_is_there(self):
        plain = api.Answer(results()).get(NOW)
        for setting in (Settings(), Settings(True, False), Settings(False, True)):
            asked = Asked()
            page = page_of(asked, setting=setting)
            self.assertEqual(asked.days, [])
            self.assertEqual(page, plain)
            self.assertNotIn("backcountry", json.dumps(page))
            ratings = summary.Ratings(setting, asked, NAMES, CENTERS)
            self.assertEqual(backcountry_page.for_page([DAY.isoformat()], NOW, ratings), {})


class TheSecondCheck(Quiet):
    """backcountry_check.py reads the finished part by its own way."""

    def faults(self, change=None, names=NAMES):
        asked = Asked()
        answer = asked(DAY, NOW)
        part = backcountry_page.make(answer, DAY, NOW, names, CENTERS)
        if change:
            change(part)
        return backcountry_check.faults(part, answer, DAY, NOW, names, CENTERS)

    def test_a_right_part_has_no_fault(self):
        self.assertEqual(self.faults(), [])

    def test_each_fault_has_its_name(self):
        def put(key, value, place="sample-a"):
            return lambda part: items(part)[place].__setitem__(key, value)

        def caution(key, value):
            return lambda part: items(part)["sample-b"]["cautions"][0].__setitem__(key, value)

        def published(key, value, place="sample-a"):
            return lambda part: items(part)[place]["published"].__setitem__(key, value)

        def terrain(key, value, place="sample-a"):
            return lambda part: items(part)[place]["terrain"].__setitem__(key, value)

        cases = {
            "place_is_missing": lambda p: p["not_ranked"].pop(),
            "place_is_there_twice": lambda p: p["not_ranked"].append(p["ranked"][0]),
            "name_is_wrong": put("name", "Sample Peak"),
            "rank_is_not_of_the_rules": put("rank", 2),
            "rank_order": lambda p: p["ranked"].reverse(),
            "rank_with_a_reason": put("reasons", [{"code": "x", "text": "x"}]),
            "rank_outside_the_list": put("rank", 3, "sample-d"),
            "rank_without_a_class": put("terrain", None),
            "rank_beside_a_possible_high": put("high", {"text": "x", "sources": []}, "sample-d"),
            "no_reason": put("reasons", [], "sample-d"),
            "high_in_the_wrong_list": lambda p: p["not_ranked"].append(p["high_or_extreme"].pop()),
            "high_is_missing": put("published", None, "sample-c"),
            "danger_is_not_the_published_one": published("danger", 1),
            "word_is_not_of_the_danger": published("word", "Low"),
            "credit_has_a_gap": published("credits", []),
            "class_without_a_danger": put("published", None, "sample-g"),
            "class_is_not_of_the_rules": terrain("class", "simple", "sample-b"),
            "class_is_not_marked_as_ours": terrain("ours", ""),
            "slope_notice_is_missing": terrain(
                "slope_above", {"state": "not_known", "notice": None}, "sample-g"
            ),
            "caution_is_missing": lambda p: items(p)["sample-b"]["cautions"].pop(),
            "caution_is_not_of_the_rules": caution("value", 1.0),
            "caution_has_no_source": caution("source", ""),
            "caution_unit": caution("unit", "cm"),
            "calm_beside_a_caution": put("no_caution", words.NO_CAUTION),
            "note_is_missing": put("notes", []),
            "call_is_wrong": lambda p: p["call"].update(text=words.NO_RANK),
            "call_has_no_credit": lambda p: p["call"].update(credits=[]),
            "end_is_too_late": lambda p: p.update(good_until="2027-01-20T00:00:00Z"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.assertIn(name, self.faults(change))

    def test_the_same_faults_in_other_places(self):
        def both(part):
            published = items(part)["sample-a"]["published"]
            published["danger"] = published["credits"][0]["danger"] = 3

        def high(part):
            published = items(part)["sample-a"]["published"]
            published["danger"] = published["credits"][0]["danger"] = 4

        def credit(key, value):
            return lambda p: items(p)["sample-a"]["published"]["credits"][0].update({key: value})

        def bare(part):
            items(part)["sample-h"]["cautions"].append({"code": "new_snow"})

        def nobody(part):
            part["not_ranked"] += part["ranked"]
            part["ranked"] = []

        def no_call(part):
            nobody(part)
            part["call"]["text"] = words.NO_RANK

        extra = {"code": "rain_on_snow"}
        cases = (
            ("danger_is_not_the_published_one", both, NAMES),
            ("danger_is_not_the_published_one", credit("danger", 3), NAMES),
            ("rank_without_a_level_below_high", high, NAMES),
            ("credit_has_a_gap", credit("center", "Somebody"), NAMES),
            ("credit_has_a_gap", credit("valid_to", NOW.isoformat()), NAMES),
            (
                "caution_is_not_of_the_rules",
                lambda p: items(p)["sample-a"]["cautions"].append(extra),
                NAMES,
            ),
            (
                "class_is_not_of_the_rules",
                lambda p: items(p)["sample-e"]["terrain"].update(not_known=""),
                NAMES,
            ),
            (
                "slope_contradicts_itself",
                lambda p: items(p)["sample-g"]["terrain"]["slope_above"].update(state="known"),
                NAMES,
            ),
            (
                "slope_contradicts_itself",
                lambda p: items(p)["sample-b"]["terrain"]["slope_above"].update(notice=None),
                NAMES,
            ),
            (
                "slope_contradicts_itself",
                lambda p: items(p)["sample-g"].update(
                    reasons=[{"code": "weather_not_known", "text": "Weather not known"}]
                ),
                NAMES,
            ),
            ("rank_with_no_end", lambda p: p["ranked"][0].update(remove_rank_after=None), NAMES),
            ("value_without_an_answer", bare, {**NAMES, "sample-h": "Sample Hut"}),
            ("call_is_wrong", lambda p: p["call"].update(text=words.NO_CALL_TODAY), NAMES),
            ("call_is_wrong", nobody, NAMES),
            ("call_is_wrong", no_call, NAMES),
        )
        for name, change, names in cases:
            with self.subTest(name, change=change):
                self.assertEqual(self.faults(None, names), [])
                self.assertIn(name, self.faults(change, names))

    def test_after_a_fault_nobody_has_a_rank_and_a_high_still_stops_the_call(self):
        with mock.patch.object(backcountry_check, "faults", return_value=["rank_order"]):
            part = made()
        self.assertEqual(sorted(items(part)), sorted(NAMES))
        self.assertNobodyHasARank(part)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)
        self.assertEqual(items(part)["sample-c"]["high"]["text"], words.HIGH_NOT_PLACED)
        self.assertEqual(part["failed_checks"], ["rank_order"])
        for item in items(part).values():
            self.assertEqual(
                (item["published"], item["terrain"], item["cautions"]), (None, None, [])
            )
            self.assertEqual(codes(item), {"check_failed"})

    def test_a_check_that_breaks_is_a_fault(self):
        with mock.patch.object(backcountry_check, "faults", side_effect=RuntimeError("High")):
            part = made()
        self.assertNobodyHasARank(part)
        self.assertEqual(part["call"]["text"], words.NO_CALL_TODAY)

    def test_the_log_has_no_value_and_no_place(self):
        logging.disable(logging.NOTSET)
        with (
            self.assertLogs("ski_planner", "WARNING") as seen,
            mock.patch.object(backcountry_check, "faults", side_effect=RuntimeError("High Sample")),
        ):
            made()
        for bad in ("High", "Sample", "sample-"):
            self.assertNotIn(bad, " ".join(seen.output))


class TheCautionsInTheCheckOfTheRules(Quiet):
    """check.py holds the value, the unit and the source of each caution."""

    def rows(self):
        asked = Asked()
        inputs = replace(asked.inputs, levels=rules.levels_of(asked.inputs))
        wet = make.votes(
            snow_cm=40.0, corrected_snow_cm=40.0, water_mm=40.0, rain_mm=3.0, wind_kmh=50.0
        )
        inputs = replace(inputs, votes={**inputs.votes, "sample-b": wet})
        inputs = replace(inputs, known_zones=rules.zones_of(asked.places))
        found = [rules.look_at(p, inputs, DAY, NOW) for p in asked.places]
        return rules.rank(found, {}), inputs

    def test_right_rows_have_no_fault(self):
        rows, inputs = self.rows()
        self.assertEqual(check.faults(rows, inputs, DAY, NOW), check.Faults())

    def test_a_wrong_field_of_each_caution(self):
        rows, inputs = self.rows()
        mine = next(r for r in rows if r.place.id == "sample-b")
        self.assertGreaterEqual(len(mine.cautions), 6)
        for i, caution in enumerate(mine.cautions):
            changes = [{"unit": "cm"}, {"source": "Somebody"}, {"limit": 99}]
            if caution.value is not None:
                changes.append({"value": caution.value + 2})
                changes.append({"value": None})
            for change in changes:
                wrong = list(mine.cautions)
                wrong[i] = replace(caution, **change)
                others = [replace(mine, cautions=tuple(wrong)) if r is mine else r for r in rows]
                with self.subTest(caution.code, **change):
                    found = check.faults(others, inputs, DAY, NOW)
                    self.assertIn("caution_is_wrong", found.places.get("sample-b", ()))


if __name__ == "__main__":
    unittest.main()
