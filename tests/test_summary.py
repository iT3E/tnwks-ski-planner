"""The summary: its facts, the fixed rules, the model step and its test set."""

import json
import random
import re
import sys
import tempfile
import threading
import time
import traceback
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import combinations
from pathlib import Path
from unittest import mock

import fakes  # noqa: F401  (puts the package on the path)

from ski_planner import forbidden_words, places, summary, summary_eval
from ski_planner import summary_facts as sf
from ski_planner import summary_model as model
from ski_planner import summary_rules as sr
from ski_planner.backcountry import danger, view
from ski_planner.config import ConfigError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import summary_samples as samples

EXAMPLE = json.loads((ROOT / "examples" / "results.json").read_text(encoding="utf-8"))
RUN_AT = sf.run_time(EXAMPLE)
DAY = date(2026, 12, 31)
CASES = {c["id"]: c for c in summary_eval.load()}
CENTERS = {
    **samples.CENTERS,
    "other": places.Center("other", "Other Avalanche Center", "https://example.net/"),
}
LINES = samples.answer(samples.DAY, samples.RUN_AT + timedelta(days=9), "p-1", "p-2")
LOCAL = model.Settings("gemma3:12b", "http://127.0.0.1:1", "test-key", 5)
HOSTED = replace(LOCAL, model="claude-sonnet-bridge-infra")
FACT_KINDS = {sf.FORECAST, sf.VOTE, sf.WIND, sf.SNOW_LINE, sf.MEASURED, *sf.REPORTED.values()}
FACT_KINDS |= {sf.NONE_OPEN, sf.MISSING}


def codes(row: dict) -> list[str]:
    return [reason["code"] for reason in row["reasons"]]


def ids_of(q, world) -> dict[str, str]:
    """The IDs of the frozen answers, for example forecast:ra or missing.vote:dwd."""
    out = {}
    for short, long in q.ids.items():
        f = world.by_id[long]
        kind = f"missing.{f.value}" if f.kind == sf.MISSING else f.kind
        out[f"{kind}:{f.place_id or f.source}"] = short
    return out


def answer_text(answer, q, world) -> str:
    if "raw" in answer:
        return answer["raw"]
    ids = ids_of(q, world)
    items = [{**i, "ids": [ids.get(n, n) for n in i["ids"]]} for i in answer["items"]]
    return json.dumps({"items": items})


def good_answer(case_id: str = "two-conflicts-1") -> tuple[sr.World, str]:
    world = summary_eval.world(CASES[case_id])
    good = next(a for a in CASES[case_id]["answers"] if a["expect"] == "accepted")
    return world, answer_text(good, model.question(world), world)


def envelope(text, name="ollama_chat/gemma3:12b", reason="stop") -> bytes:
    choice = {"message": {"content": text}, "finish_reason": reason}
    return json.dumps({"model": name, "choices": [choice]}).encode()


class Facts(unittest.TestCase):
    def test_the_same_file_gives_the_same_ids(self):
        one, two = (sf.from_results(EXAMPLE, DAY, RUN_AT) for _ in range(2))
        self.assertEqual([f.id for f in one], [f.id for f in two])
        self.assertEqual(len({f.id for f in one}), len(one))

    def test_each_fact_has_a_source_and_a_link(self):
        for f in sf.from_results(EXAMPLE, DAY, RUN_AT):
            self.assertTrue(f.link.startswith("https://"), f)
            self.assertTrue(f.source, f)
            if f.kind not in (sf.MISSING,):
                self.assertIsNotNone(f.time, f)

    def test_a_station_and_a_report_count_for_the_first_day_only(self):
        kinds = {f.kind for f in sf.from_results(EXAMPLE, date(2027, 1, 1), RUN_AT)}
        self.assertNotIn(sf.MEASURED, kinds)
        self.assertFalse(kinds & set(sf.REPORTED.values()))
        self.assertIn(sf.FORECAST, kinds)

    def test_an_old_report_is_missing(self):
        later = RUN_AT + timedelta(hours=20)
        found = [f for f in sf.from_results(EXAMPLE, DAY, later) if f.place_id == "mt-bachelor"]
        self.assertIn((sf.MISSING, sf.NO_REPORT), [(f.kind, f.value) for f in found])
        self.assertFalse([f for f in found if f.kind in sf.REPORTED.values()])

    def test_a_wrong_number_is_no_fact(self):
        for wrong in (True, "9", -1, 600, float("nan"), float("inf"), [], None):
            self.assertIsNone(sf._inches(wrong), wrong)


class FixedRules(unittest.TestCase):
    def texts(self, data=EXAMPLE, day=DAY, now=RUN_AT, **more):
        return [i["text"] for i in summary.for_day(data, day, now, **more)["items"]]

    def test_the_recorded_day(self):
        self.assertEqual(
            self.texts(),
            [
                (
                    "Most new snow in the 24 hours to 7 AM Thursday: Mt. Ashland 7.4 in, "
                    "49 Degrees North 6 in and Mt. Spokane 4.5 in, by the middle of the forecasts."
                ),
                (
                    "The weather centers disagree on Mt. Ashland: the UK gives 2.2 in of new snow, "
                    "and the US gives 15.9 in."
                ),
                (
                    "The weather centers disagree on Hoodoo: Germany gives 1.9 in of new snow, "
                    "and the US gives 11.4 in."
                ),
                "The weather centers agree on Loup Loup: all 5 give 3.8 to 5.6 in of new snow.",
                (
                    "We have no fresh snow report from Mt. Ashland and 49 Degrees North. "
                    "Look at their pages before you drive."
                ),
            ],
        )

    def test_each_day_and_case_keeps_the_rules_of_the_page(self):
        made = list(summary.for_all_days(EXAMPLE, RUN_AT).values())
        made += [
            summary.for_day(summary_eval.results(c), summary_eval.DAY, summary_eval.NOW)
            for c in CASES.values()
        ]
        for one in made:
            self.assertEqual(one["label"], "Automatic summary")
            self.assertTrue(1 <= len(one["items"]) <= sr.MAX_ITEMS)
            for item in one["items"]:
                text = item["text"]
                self.assertTrue(item["sources"], text)
                self.assertTrue(all(s["url"].startswith("https://") for s in item["sources"]))
                self.assertNotRegex(text, r"\bcm\b|None|km|°C|\bf\d|s_[0-9a-f]{6}")
                self.assertEqual(forbidden_words.refused(text), [], text)

    def test_the_first_source_is_one_that_the_sentence_names(self):
        middle, report = sr.SOURCE["median"], sr.SOURCE["resort"]
        first = {
            "most_snow": middle,
            "little_snow": middle,
            "strong_wind": middle,
            "rain_at_base": middle,
            "measured_snow": sr.SOURCE["station"],
            "report_conflicts_with_station": report,
            "report_contradicts_itself": report,
            "nothing_open": report,
        }
        days = [date.fromisoformat(d["date"]) for d in EXAMPLE["days"]]
        worlds = [sr.World(sf.from_results(EXAMPLE, d, RUN_AT), d) for d in days]
        worlds += [summary_eval.world(c) for c in CASES.values()]
        seen, gaps = set(), set()
        for world in worlds:
            offered = [i for found in sr.offers(world).values() for i in found]
            for item in [*sr.conflicts(world), *offered]:
                fact = world.get(item)[0]
                rows = summary._sources(item, world)
                names = [r["name"] for r in rows]
                seen.add(item.kind)
                with self.subTest(kind=item.kind, place=fact.place_id, day=world.day):
                    if item.kind in summary.NAMES_CENTERS:
                        ends = [fact.detail["low_center"], fact.detail["high_center"]]
                        self.assertEqual(names[:2], [sr.SOURCE[c] for c in ends])
                        self.assertEqual(len(set(names)), fact.detail["centers"])
                    elif item.kind == "missing":
                        gaps.add(fact.value)
                        vote = fact.value == sf.NO_VOTE
                        self.assertEqual(names[0], sr.SOURCE[fact.source if vote else "report"])
                    else:
                        self.assertEqual(names[0], first[item.kind])
                    if names[0] == middle:  # one for each place, for the list of the page
                        shown = [r["place"] for r in rows if r["name"] == middle]
                        self.assertEqual(shown, [f.place_id for f in world.get(item)])
        self.assertEqual(seen, set(model.MODEL_KINDS))
        self.assertEqual(gaps, {sf.NO_VOTE, sf.NO_REPORT, sf.NO_STATION})

    def test_the_conflicts_of_each_case(self):
        for case in CASES.values():
            with self.subTest(case["id"]):
                world = summary_eval.world(case)
                must = sr.required(world)
                self.assertEqual(
                    [[i.kind, world.get(i)[0].place_id] for i in must], case["conflicts"]
                )
                selected = sr.select(world)
                self.assertTrue(set(must) <= set(selected))
                self.assertTrue(all(sr.fits(i, world) for i in selected))

    def test_more_conflicts_are_counted(self):
        case = CASES["three-conflicts-1"]
        made = summary.for_day(summary_eval.results(case), summary_eval.DAY, summary_eval.NOW)
        self.assertEqual(made["more_conflicts"], 1)

    def test_a_list_of_places_limits_the_summary(self):
        texts = " ".join(self.texts(places=["mt-baker", "white-pass"]))
        self.assertIn("Mt. Baker", texts)
        self.assertNotIn("Mt. Ashland", texts)

    def test_old_forecasts_give_no_summary(self):
        made = summary.for_day(EXAMPLE, DAY, RUN_AT + timedelta(hours=25))
        self.assertEqual((made["items"], made["reason"]), ([], "forecasts_too_old"))
        made = summary.for_day(EXAMPLE, date(2027, 3, 1), RUN_AT)
        self.assertEqual((made["items"], made["reason"]), ([], "no_such_day"))

    def test_the_summary_ends_with_its_report(self):
        case = CASES["closed-1"]
        made = summary.for_day(summary_eval.results(case), summary_eval.DAY, summary_eval.NOW)
        self.assertEqual(made["good_until"], "2027-01-14T15:00:00Z")

    def test_the_word_check(self):
        for bad in (
            "It is safe here",
            "A safer day",
            "unsafe",
            "no real danger",
            "low risk",
            "risk-free",
            "Stable snow",
            "good to go",
        ):
            self.assertTrue(forbidden_words.refused(bad), bad)
        world = summary_eval.world(CASES["centers-1"])
        item = sr.required(world)[0]
        self.assertIsNone(sr.write(item, world, {"ra": "Safe Hill"}))


class Avalanche(unittest.TestCase):
    """The center and its rating here are made up."""

    day = samples.DAY

    def fact(self, **credit):
        fact = samples.danger("p-1")
        return replace(fact, credit=replace(fact.credit, **credit)) if credit else fact

    def build(self, *found, now=samples.RUN_AT, names=None, **more):
        """With a line for each place, but for the tests that say something else."""
        names = names or {"p-1": "Place One", "p-2": "Place Two"}
        ids = sorted({f.place_id for f in found if f.place_id})
        lines = samples.answer(self.day, now + timedelta(days=9), *ids)
        more = {"setting": samples.ON, "answer": lines, "centers": CENTERS, **more}
        return summary.build(found, names, self.day, samples.RUN_AT, now, **more)

    def test_a_sentence_shows_the_credit_and_is_marked_as_ours(self):
        item = self.build(self.fact())["items"][0]
        self.assertIn("Example Avalanche Center published Considerable for Place One", item["text"])
        credit = item["credit"]
        self.assertEqual(
            (credit["center"], credit["rating"]), ("Example Avalanche Center", "Considerable")
        )
        for part in ("Considerable", "Issued", "Valid", "Example Avalanche Center"):
            self.assertIn(part, credit["line"])
        self.assertIn("This sentence is ours", credit["ours"])
        self.assertTrue(credit["url"].startswith("https://"))

    def test_without_the_full_credit_the_fact_is_dropped(self):
        noon = datetime.combine(self.day, datetime.min.time(), UTC) + timedelta(hours=20)
        wrong = [
            replace(self.fact(), credit=None),
            self.fact(rating="Moderate"),  # not the published value
            self.fact(link="http://example.org/"),
            self.fact(issued=None),
            self.fact(valid_to=noon),  # it ends before the day ends
            replace(self.fact(), kind="wind", value=50, credit=None),  # the source tells
            replace(
                self.fact(),
                kind="wind",
                value=50,
                credit=None,
                source="x",
                link="https://nwac.us/x",
            ),
        ]
        for fact in wrong:
            with self.subTest(fact):
                self.assertEqual(sf.usable([fact], self.day, samples.RUN_AT, samples.ON, LINES), [])
                self.assertEqual(self.build(fact)["items"], [])

    def test_it_is_off_by_default(self):
        self.assertEqual(sf.usable([self.fact()], self.day, samples.RUN_AT), [])

    def test_a_fact_computed_from_it_goes_away(self):
        base = self.fact()
        made = replace(
            samples.weather("p-1")[0], of=(base.id,), source="ours", link="https://example.org/"
        )
        self.assertEqual(
            sf.usable([base, made], self.day, samples.RUN_AT, samples.ON, LINES), [base]
        )

    def chain(self, first, steps):
        """Facts that are each computed from the one before. They hide the origin."""
        out = [first]
        for n in range(steps):
            fact = replace(samples.weather("p-1")[0], value=41 + n, of=(out[-1].id,))
            self.assertFalse(sf.is_avalanche(fact))
            out.append(fact)
        return out

    def test_it_is_followed_over_each_step(self):
        for steps in (2, 3, 6):
            for turn in (list, lambda x: x[::-1]):  # the order of the list is no help
                with self.subTest(steps=steps, turn=turn):
                    found = turn(self.chain(self.fact(), steps))
                    self.assertEqual(sf.usable(found, self.day, samples.RUN_AT), [])
                    self.assertEqual(
                        sf.usable(found, self.day, samples.RUN_AT, samples.ON, LINES), [self.fact()]
                    )

    def test_one_bad_origin_of_two_is_enough(self):
        good = samples.weather("p-1")[1]
        middle = self.chain(self.fact(), 1)[1]
        both = replace(samples.weather("p-1")[0], value=60, of=(good.id, middle.id))
        self.assertEqual(
            sf.usable([good, self.fact(), middle, both], self.day, samples.RUN_AT), [good]
        )

    def test_an_origin_that_is_not_in_the_list(self):
        chain = self.chain(self.fact(), 3)
        self.assertEqual(sf.usable(chain[1:], self.day, samples.RUN_AT, samples.ON, LINES), [])
        self.assertEqual(sf.usable(chain[2:], self.day, samples.RUN_AT, samples.ON, LINES), [])
        # Not even a full credit helps a rating that is computed from something.
        computed = replace(self.fact(), of=("s_unknown",))
        self.assertEqual(sf.usable([computed], self.day, samples.RUN_AT, samples.ON, LINES), [])

    def test_a_chain_of_weather_stays(self):
        chain = self.chain(samples.weather("p-1")[1], 4)
        self.assertEqual(sf.usable(chain, self.day, samples.RUN_AT), chain)
        found = sf.from_results(EXAMPLE, DAY, RUN_AT)
        self.assertEqual(sf.usable(found, DAY, samples.RUN_AT), found)

    def test_other_kinds_take_no_avalanche_fact(self):
        fact = replace(self.fact(), kind=sf.WIND, value=60, unit="mph")
        fact = replace(fact, credit=replace(fact.credit, rating="60"))
        world = sr.World([fact], self.day)
        self.assertFalse(sr.fits(sr.Item("strong_wind", (fact.id,)), world))

    def test_the_words_of_the_center_stay(self):
        """The check reads our words. "Low for Hazard" is the rating and a name."""
        made = self.build(self.rated("Low", "Zone A", "all"), names={"p-1": "Hazard Peak"})
        self.assertIn("published Low for Hazard Peak", made["items"][0]["text"])

    def test_two_places_with_one_rating_share_a_sentence(self):
        found = [samples.danger("p-1"), samples.danger("p-2")]
        items = self.build(*found)["items"]
        self.assertEqual(len(items), 1)
        self.assertIn("Place One and Place Two", items[0]["text"])

    def test_a_rating_with_no_room_is_named(self):
        found = [
            replace(samples.danger(f"p-{n}"), detail={"zone": f"Zone {n}"}) for n in range(1, 8)
        ]
        names = {f"p-{n}": f"Place {n}" for n in range(1, 8)}
        made = self.build(*found, names=names)
        self.assertEqual(len(made["items"]), sr.MAX_ITEMS)
        self.assertEqual(made["places_not_shown"], ["p-6", "p-7"])

    def rated(self, rating, zone, band, place="p-1"):
        fact = samples.danger(place)
        return replace(
            fact,
            value=rating,
            detail={"zone": zone, "band": band},
            credit=replace(fact.credit, rating=rating),
        )

    def test_the_highest_danger_comes_first(self):
        """One place, two zones, three bands: the High is the last one by name."""
        bands = ("above the trees", "at the trees", "below the trees")
        spots = [(zone, band) for zone in ("Zone A", "Zone B") for band in bands]
        found = [self.rated("Low", *spot) for spot in spots[:-1]]
        found.append(self.rated("High", *spots[-1]))
        for turn in (found, found[::-1]):
            made = self.build(*turn)
            self.assertEqual(len(made["items"]), sr.MAX_ITEMS)
            self.assertIn("published High for Place One (Zone B, below", made["items"][0]["text"])
            self.assertEqual([i["credit"]["rating"] for i in made["items"][1:]], ["Low"] * 4)
            (left,) = made["ratings_not_shown"]
            self.assertEqual(
                (left["places"], left["zone"], left["band"], left["credit"]["rating"]),
                (["p-1"], "Zone B", "at the trees", "Low"),
            )
            self.assertIn("Example Avalanche Center", left["credit"]["line"])
            # The place has a sentence, and still not all of its ratings.
            self.assertEqual(made["places_not_shown"], ["p-1"])

    def test_the_order_of_all_levels(self):
        words = ["Low", "Moderate", "Considerable", "High", "EXTREME"]
        made = self.build(*(self.rated(w, f"Zone {n}", "all") for n, w in enumerate(words)))
        self.assertEqual([i["credit"]["rating"] for i in made["items"]], words[::-1])

    def test_more_high_ratings_than_room_are_all_named(self):
        found = [self.rated("High", f"Zone {n}", "all") for n in range(8)]
        made = self.build(*found)
        self.assertEqual(
            [r["zone"] for r in made["ratings_not_shown"]], ["Zone 5", "Zone 6", "Zone 7"]
        )

    def test_a_rating_that_the_word_check_refuses_is_named(self):
        """Also when no sentence is left at all."""
        high = self.rated("High", "Safe Harbor", "all")
        for found, count in (([high], 0), ([high, self.rated("Low", "Zone A", "all")], 1)):
            with self.subTest(count):
                made = self.build(*found)
                self.assertEqual(len(made["items"]), count)
                (left,) = made["ratings_not_shown"]
                self.assertEqual((left["zone"], left["credit"]["rating"]), ("Safe Harbor", "High"))

    def test_the_summary_ends_with_a_rating_that_has_no_sentence(self):
        soon = datetime.combine(self.day, datetime.min.time(), UTC) + timedelta(hours=25)
        now = soon - timedelta(hours=2)
        low = self.credited(self.rated("Low", "Zone Z", "all"), read_at=now, valid_to=soon)
        highs = [
            self.credited(self.rated("High", f"Zone {n}", "all"), read_at=now) for n in range(5)
        ]
        refused = replace(low, detail={"zone": "Safe Harbor", "band": "all"})
        for found in ([*highs, low], [refused]):
            made = self.build(*found, now=now)
            self.assertEqual(len(made["ratings_not_shown"]), 1)
            self.assertEqual(datetime.fromisoformat(made["good_until"]), soon)

    def test_the_summary_ends_when_the_read_is_too_old(self):
        shown = self.build(self.fact())
        listed = self.build(replace(self.fact(), detail={"zone": "Safe Harbor", "band": "all"}))
        self.assertEqual((len(shown["items"]), len(listed["ratings_not_shown"])), (1, 1))
        for made in (shown, listed):
            until = datetime.fromisoformat(made["good_until"])
            self.assertEqual(until, samples.RUN_AT + timedelta(hours=6))
            self.assertEqual(len(self.build(self.fact(), now=until)["items"]), 1)
            late = self.build(self.fact(), now=until + timedelta(seconds=1))
            self.assertEqual(codes(late["ratings_not_usable"][0]), ["level_read_too_old"])

    def credited(self, fact, **credit):
        return replace(fact, credit=replace(fact.credit, **credit))

    def test_a_rating_that_does_not_count_is_not_shown_as_published(self):
        """Each one is named with the reason of the backcountry rules."""
        now, hour = samples.RUN_AT, timedelta(hours=1)
        low = self.fact(rating="Low")
        low = replace(low, value="Low")
        wrong = {
            "read 30 hours ago": (self.credited(low, read_at=now - 30 * hour), "read_too_old"),
            "no read time": (self.credited(low, read_at=None), "unreadable"),
            "read in the future": (self.credited(low, read_at=now + hour), "unreadable"),
            "issued in the future": (self.credited(low, issued=now + hour), "unreadable"),
            "for a season": (
                self.credited(low, valid_from=now - 1440 * hour, valid_to=now + 2160 * hour),
                "valid_too_long",
            ),
            "ends at noon": (self.credited(low, valid_to=now + 17 * hour), "ends_too_early"),
            "starts at noon": (self.credited(low, valid_from=now + 17 * hour), "starts_too_late"),
            "no credit": (replace(low, credit=None), "unreadable"),
            "rating changed": (replace(low, value="Moderate"), "unreadable"),
            "issued 73 hours ago": (
                self.credited(low, issued=now - 73 * hour),
                "issued_too_long_ago",
            ),
            "computed": (replace(low, of=(self.fact().id,)), "unreadable"),
            "no rating": (self.rated("No Rating", "Zone A", "all"), "no_rating"),
        }
        for word in ("0", "1", "Safe", "Low danger", "4 - High", "", "None"):
            wrong[f"the word {word!r}"] = (self.rated(word, "Zone A", "all"), "unreadable")
        for name, (fact, reason) in wrong.items():
            with self.subTest(name):
                made = self.build(fact)
                self.assertEqual((made["items"], made["ratings_not_shown"]), ([], []))
                (row,) = made["ratings_not_usable"]
                self.assertEqual((row["places"], codes(row)), (["p-1"], [f"level_{reason}"]))
                self.assertEqual((row["zone"], row["band"]), tuple(fact.detail.values()))
                self.assertTrue(row["reasons"][0]["text"])
                self.assertEqual(row["call"], "No call for this day")
                self.assertIsNone(row["source"])
                self.assertEqual(row["official_forecast"], samples.PAGE)
                self.assertEqual(made["places_not_shown"], ["p-1"])

    def test_a_high_that_does_not_count_is_marked(self):
        now, hour = samples.RUN_AT, timedelta(hours=1)
        high = self.rated("High", "Zone B", "all")
        old = self.credited(high, read_at=now - 30 * hour)
        low = self.credited(self.rated("Low", "Zone A", "all"), read_at=now - 30 * hour)
        rows = self.build(low, old, self.rated("4 - High", "Zone C", "all"))
        rows = rows["ratings_not_usable"]
        self.assertEqual([r["may_be_high"] for r in rows], [True, True, False])
        self.assertEqual([r["zone"] for r in rows[:2]], ["Zone B", "Zone C"])
        # With a whole credit that still holds, the reader sees where it stands. The
        # rating itself is in no field.
        self.assertEqual(rows[0]["source"]["center"], "Example Avalanche Center")
        self.assertEqual([r["source"] for r in rows[1:]], [None] * 2)
        self.assertNotRegex(json.dumps(rows), r"\bHigh\b|\bLow\b")
        self.assertEqual([r["text"] for r in rows], [view.HIGH_NOT_PLACED] * 2 + [None])

    def test_a_high_with_no_credit_or_a_changed_one_is_marked(self):
        """The credit does not say High, and the fact does."""
        high = self.rated("High", "Zone A", "all")
        for fact in (replace(high, credit=None), self.credited(high, rating="Low")):
            (row,) = self.build(fact)["ratings_not_usable"]
            self.assertEqual((row["may_be_high"], row["source"]), (True, None))
            low = self.rated("Low", "Zone A", "all")
            (item,) = self.build(low, fact)["items"]
            self.assertIn("could not use another rating", item["text"])

    def test_a_high_that_starts_at_noon_is_marked(self):
        """It is of this ski day, so it is not left out as one of another day."""
        noon = samples.RUN_AT + timedelta(hours=17)
        late = self.credited(self.rated("High", "Zone A", "all"), valid_from=noon)
        (row,) = self.build(late)["ratings_not_usable"]
        self.assertEqual((codes(row), row["may_be_high"]), (["level_starts_too_late"], True))

    def test_a_rating_of_another_day_is_left_out(self):
        now, hour = samples.RUN_AT, timedelta(hours=1)
        high = self.rated("High", "Zone A", "all")
        over = self.credited(high, valid_from=now - 20 * hour, valid_to=now - hour)
        end = danger.ski_hours(self.day)[1]
        tomorrow = self.credited(high, valid_from=end, valid_to=end + 24 * hour)
        for other, code in ((over, "level_expired"), (tomorrow, "level_starts_too_late")):
            # It never counts, and it is no silence: the place has no other reading.
            made = self.build(other)
            self.assertEqual((made["items"], made["ratings_not_shown"]), ([], []))
            (row,) = made["ratings_not_usable"]
            self.assertEqual((codes(row), row["may_be_high"]), ([code], False))
            # With a reading for this day it says nothing.
            made = self.build(self.rated("Low", "Zone A", "all"), other)
            self.assertEqual(made["ratings_not_usable"], [])
            (item,) = made["items"]
            self.assertFalse(item["conflict"])
            self.assertNotIn("another rating", item["text"].lower())
            # Another zone or band of the place is no other reading for it.
            made = self.build(self.rated("Low", "Zone B", "all"), other)
            self.assertEqual([codes(r) for r in made["ratings_not_usable"]], [[code]])

    def test_a_high_that_ends_does_not_go_without_a_word(self):
        """One minute before its end, and one minute after it."""
        end = datetime.combine(self.day, datetime.min.time(), UTC) + timedelta(hours=24)
        high = self.credited(self.rated("High", "Zone A", "all"), valid_to=end)
        for minutes, code, may_be in (
            (-1, "level_ends_too_early", True),
            (1, "level_expired", False),
        ):
            now = end + timedelta(minutes=minutes)
            (row,) = self.build(self.credited(high, read_at=now), now=now)["ratings_not_usable"]
            self.assertEqual((codes(row), row["may_be_high"]), ([code], may_be))

    def test_a_place_with_no_name_does_not_stop_the_summary(self):
        high = self.rated("High", "Zone A", "all", place="p-9")
        made = self.build(high, self.rated("Low", "Zone A", "all"))
        self.assertEqual([i["credit"]["rating"] for i in made["items"]], ["Low"])
        self.assertEqual([r["places"] for r in made["ratings_not_shown"]], [["p-9"]])
        made = self.build(replace(high, place_id=None))
        self.assertEqual(made["items"], [])
        (row,) = made["ratings_not_usable"]
        self.assertEqual((row["places"], row["may_be_high"]), ([], True))
        weather = [replace(f, place_id="p-9") for f in samples.weather("p-1")]
        self.assertEqual(self.build(*weather)["items"], [])

    def test_a_rating_given_as_a_number_may_be_high(self):
        for number, high in (
            (4, True),
            ("4", True),
            (5, True),
            (4.0, True),
            (2, False),
            (45, False),
        ):
            fact = self.credited(replace(self.fact(), value=number), rating=number)
            made = self.build(fact)
            (row,) = made["ratings_not_usable"]
            self.assertEqual((made["items"], row["may_be_high"]), ([], high), number)

    def test_the_name_of_the_center_comes_from_the_fixed_list(self):
        made = self.build(self.credited(self.fact(), center="Safe Slopes Center"))
        (item,) = made["items"]
        self.assertEqual(item["credit"]["center"], "Example Avalanche Center")
        self.assertNotIn("Safe Slopes", json.dumps(made))
        # A center that is not in the list has no name, so its rating does not count.
        made = self.build(replace(self.fact(), source="avalanche:unknown"))
        (row,) = made["ratings_not_usable"]
        self.assertEqual((made["items"], codes(row)), ([], ["level_without_credit"]))
        # Without a test list it is the one of the app.
        fact = replace(self.fact(), source="avalanche:nwac")
        (item,) = self.build(fact, centers=places.AVALANCHE_CENTERS)["items"]
        self.assertEqual(item["credit"]["center"], places.AVALANCHE_CENTERS["nwac"].name)

    def test_the_link_is_there_with_no_credit(self):
        fact = replace(self.rated("High", "Zone A", "all"), credit=None, link="")
        for source, url in (("avalanche:other", CENTERS["other"].url), ("x", samples.PAGE)):
            (row,) = self.build(replace(fact, source=source))["ratings_not_usable"]
            self.assertEqual(row["official_forecast"], url)  # else the link of the place

    def test_the_page_can_say_that_the_ratings_are_out_of_date(self):
        text = "The ratings here are out of date. Read the official forecast"
        self.assertEqual(view.refused_words(text), [])
        bad = self.credited(self.fact(), read_at=None)
        for fact in (self.fact(), bad, replace(self.fact(), detail={"zone": "Safe Harbor"})):
            made = self.build(fact)
            over = {"text": text, "official_forecasts": [samples.PAGE]}
            self.assertEqual(made["after_good_until"], over)
            self.assertIsNotNone(made["good_until"])
        for made in (self.build(*samples.weather("p-1")), self.build(bad, setting=sf.OFF)):
            self.assertIsNone(made["after_good_until"])

    def test_a_refused_high_ends_the_summary_beside_other_sentences(self):
        end = samples.RUN_AT + timedelta(hours=3)
        high = self.credited(self.rated("High", "Zone A", "all"), valid_to=end)
        made = self.build(*samples.weather("p-1"), high)
        self.assertTrue(made["items"])
        self.assertEqual(datetime.fromisoformat(made["good_until"]), end)

    def test_a_rating_has_the_stricter_word_list_also_at_a_resort(self):
        fact = replace(self.rated("High", "Settled snowpack", "all"), place_kind=sf.RESORT)
        made = self.build(fact)
        self.assertEqual((made["items"], len(made["ratings_not_shown"])), ([], 1))

    def test_the_stricter_list_knows_these_names(self):
        for name in ("No problem", "Sheltered from avalanches", "Snow is well bonded"):
            self.assertTrue(view.refused_words(name), name)
            self.assertEqual(self.build(self.fact(), names={"p-1": name})["items"], [], name)
        for name in ("Problem Peak", "Shelter Creek", "Bond Ridge"):
            self.assertEqual(len(self.build(self.fact(), names={"p-1": name})["items"]), 1, name)

    def test_the_sentence_does_not_assume_that_people_go(self):
        (item,) = self.build(self.fact())["items"]
        self.assertTrue(item["text"].endswith(". Read the official forecast."))
        self.assertNotIn("before you go", item["text"])

    def test_the_summary_ends_when_the_issue_is_too_old(self):
        now = samples.RUN_AT
        fact = self.credited(self.fact(), issued=now - timedelta(hours=70))
        made = self.build(fact)
        self.assertEqual(len(made["items"]), 1)
        until = datetime.fromisoformat(made["good_until"])
        self.assertEqual(until, now + timedelta(hours=2))

    def test_backcountry_places_have_the_stricter_word_list(self):
        for word in ("Conditions are good", "Settled snowpack"):
            with self.subTest(word):
                self.assertEqual(forbidden_words.refused(word), [])
                self.assertTrue(view.refused_words(word))
                made = self.build(self.rated("High", word, "all"))
                self.assertEqual(made["items"], [])
                self.assertEqual([r["zone"] for r in made["ratings_not_shown"]], [word])
                names = {"p-1": word}
                self.assertEqual(self.build(*samples.weather("p-1"), names=names)["items"], [])
                resort = [replace(f, place_kind=sf.RESORT) for f in samples.weather("p-1")]
                self.assertTrue(self.build(*resort, names=names)["items"])

    def test_two_ratings_for_one_band_are_a_conflict(self):
        low, high = (self.rated(w, "Zone A", "all") for w in ("Low", "High"))
        other = replace(high, source="avalanche:other")
        other = self.credited(other, center="Other Avalanche Center")
        for pair in ([low, high], [high, low], [low, other]):
            made = self.build(*pair)
            self.assertEqual([i["credit"]["rating"] for i in made["items"]], ["High", "Low"])
            for item in made["items"]:
                self.assertTrue(item["conflict"])
                self.assertIn("is different. The higher one counts", item["text"])
        same = replace(low, source="avalanche:other")
        same = self.credited(same, center="Other Avalanche Center")
        for pair in ([low, same], [low, self.rated("High", "Zone A", "top")]):
            made = self.build(*pair)
            self.assertEqual([i["conflict"] for i in made["items"]], [False, False])
            self.assertNotIn("different", str([i["text"] for i in made["items"]]))
        elsewhere = self.build(low, self.rated("High", "Zone A", "all", place="p-2"))
        self.assertEqual([i["conflict"] for i in elsewhere["items"]], [False, False])

    def test_a_conflict_with_no_room_is_named(self):
        highs = [self.rated("High", f"Zone {n}", "all") for n in range(5)]
        made = self.build(*highs, self.rated("Low", "Zone 0", "all"), self.rated("Low", "Z", "all"))
        self.assertEqual([i["conflict"] for i in made["items"]], [True] + [False] * 4)
        found = {r["zone"]: r["conflict"] for r in made["ratings_not_shown"]}
        self.assertEqual(found, {"Zone 0": True, "Z": False})

    def test_an_old_high_beside_a_new_low_is_said(self):
        low = self.rated("Low", "Zone A", "all")
        old = samples.RUN_AT - timedelta(hours=30)
        high = self.credited(self.rated("High", "Zone A", "all"), read_at=old)
        (item,) = self.build(low, high)["items"]
        self.assertIn("could not use another rating for this place", item["text"])
        # The zone or the band can be what is missing, so only the place counts.
        for detail in ({}, {"zone": "Zone B", "band": "all"}):
            (item,) = self.build(low, replace(high, detail=detail))["items"]
            self.assertIn("could not use another rating for this place", item["text"])
        (item,) = self.build(low, replace(high, place_id=None))["items"]
        self.assertIn("could not use another rating for this place", item["text"])
        (item,) = self.build(low, replace(high, place_id="p-2"))["items"]
        self.assertNotIn("could not use", item["text"])

    def test_it_needs_both_settings_of_the_backcountry_rules(self):
        bad = replace(self.fact(), credit=None)
        for env in ({}, {"AVALANCHE_DATA": "on"}, {"TERRAIN_CLASS": "on"}):
            made = self.build(self.fact(), bad, setting=view.settings(env))
            for name in ("items", "ratings_not_shown", "ratings_not_usable", "places_not_shown"):
                self.assertEqual(made[name], [], (env, name))
        both = view.settings({"AVALANCHE_DATA": "on", "TERRAIN_CLASS": "on"})
        self.assertEqual(len(self.build(self.fact(), setting=both)["items"]), 1)

    def test_old_forecasts_do_not_hide_a_rating(self):
        """The weather is too old for a summary. The rating is not."""
        now = samples.RUN_AT + sf.FORECAST_LIFE + timedelta(minutes=1)
        day = self.day + timedelta(days=(now - samples.RUN_AT).days + 1)
        times = {"issued": now, "valid_from": now, "valid_to": now + timedelta(days=2)}
        high = self.credited(self.rated("High", "Zone A", "all"), read_at=now, **times)
        unread = replace(high, credit=None, value="Low")
        names = {"p-1": "Place One"}
        lines = samples.answer(day, now + timedelta(days=9), "p-1")
        found, run_at = [high, unread], samples.RUN_AT
        made = summary.build(found, names, day, run_at, now, samples.ON, lines, CENTERS)
        self.assertEqual((made["reason"], made["items"]), (summary.TOO_OLD, []))
        self.assertEqual([r["credit"]["rating"] for r in made["ratings_not_shown"]], ["High"])
        self.assertEqual(len(made["ratings_not_usable"]), 1)
        self.assertEqual(datetime.fromisoformat(made["good_until"]), now + timedelta(hours=6))

    def test_the_word_check_is_the_shared_list(self):
        """Each of these passed the list that the summary had of its own, but the last."""
        words = ("All clear", "Minimal risk", "OK to ski", "Avalanche-free", "s\u200bafe")
        for word in (*words, "No real risk"):
            with self.subTest(word):
                made = self.build(self.rated("High", word, "all"))
                self.assertEqual(made["items"], [])
                self.assertEqual([r["zone"] for r in made["ratings_not_shown"]], [word])

    def test_nothing_is_named_when_all_have_room_or_the_part_is_off(self):
        self.assertEqual(self.build(self.fact())["ratings_not_shown"], [])
        off = self.build(self.fact(), setting=sf.OFF)
        self.assertEqual((off["items"], off["ratings_not_shown"]), ([], []))

    def test_a_link_to_a_center_is_avalanche_data(self):
        links = [c.url for c in places.AVALANCHE_CENTERS.values()]
        links += [
            "https://www.coavalanche.org/x",
            "https://WALLOWAAVALANCHECENTER.org/x",
            "https://coavalanche.org./x",
            "https://avalanche.ca/en/map",
            "https://www.avalanche.ca/x",
            "https://api.avalanche.org/v2/x",
        ]
        for link in links:
            with self.subTest(link):
                fact = replace(samples.weather("p-1")[0], source="x", link=link)
                self.assertTrue(sf.is_avalanche(fact))
                self.assertEqual(sf.usable([fact], self.day, samples.RUN_AT), [])
        for link in ("https://notcoavalanche.org/", "https://avalanche.ca.example.org/"):
            with self.subTest(link):
                fact = replace(samples.weather("p-1")[0], source="x", link=link)
                self.assertFalse(sf.is_avalanche(fact))

    def test_the_model_gets_nothing_of_it_and_code_still_shows_it(self):
        case = CASES["two-conflicts-1"]
        found = sf.from_results(summary_eval.results(case), summary_eval.DAY, summary_eval.NOW)
        credit = replace(
            self.fact().credit,
            valid_from=summary_eval.NOW,
            valid_to=summary_eval.NOW + timedelta(days=2),
            issued=summary_eval.NOW,
            read_at=summary_eval.NOW,
        )
        found.append(replace(self.fact(), credit=credit))
        seen = []

        def choose(world):
            q = model.question(world)
            seen.append(json.dumps(model.request_body("m", q)))
            ids = ids_of(q, world)
            items = [
                {"kind": "centers_conflict", "ids": [ids["forecast:ra"]]},
                {
                    "kind": "report_conflicts_with_station",
                    "ids": [ids["report_new_24h:rc"], ids["station_new_24h:rc"]],
                },
                {"kind": "most_snow", "ids": [ids["forecast:ra"]]},
            ]
            return model.Outcome(model.check(json.dumps({"items": items}), q, world), None, 1.0)

        names = {"ra": "A", "rb": "B", "rc": "C", "p-1": "Place One"}
        args = (found, names, summary_eval.DAY, summary_eval.RUN_AT, summary_eval.NOW)
        lines = samples.answer(summary_eval.DAY, summary_eval.NOW + timedelta(days=9), "p-1")
        more = {"setting": samples.ON, "answer": lines, "centers": CENTERS, "choose": choose}
        made = summary.build(*args, **more)
        self.assertEqual(made["made_by"], "model")
        self.assertEqual(made["items"][0]["kind"], "published_danger")
        self.assertEqual(len(made["items"]), 4)
        self.assertNotRegex(seen[0].lower(), "considerable|avalanche|danger|example")

    def test_a_wrong_offer_does_not_give_it_to_the_model(self):
        fact = self.fact()
        world = sr.World([fact], self.day)
        offer = {"most_snow": [sr.Item("most_snow", (fact.id,))]}
        with mock.patch.object(model, "offers", return_value=offer):
            self.assertEqual(dict(model.question(world).ids), {})

    def test_backcountry_places_get_no_order(self):
        found = [f for p in ("p-1", "p-2") for f in samples.weather(p)]
        kinds = {i["kind"] for i in self.build(*found)["items"]}
        self.assertFalse(kinds & {"most_snow", "little_snow", "measured_snow"})
        self.assertIn("strong_wind", kinds)
        self.assertNotIn("lifts", str(self.build(*found)["items"]))


class ModelStep(unittest.TestCase):
    def test_off_by_default_and_only_the_names_of_the_lists(self):
        self.assertIsNone(model.settings({}))
        self.assertIsNone(
            model.settings({"SUMMARY_MODEL_KEY": "k", "SUMMARY_MODEL_URL": "http://a"})
        )
        good = {
            "SUMMARY_MODEL": "gemma3:12b",
            "SUMMARY_MODEL_URL": "http://10.10.91.142:4000/",
            "SUMMARY_MODEL_KEY": "hidden-value",
        }
        found = model.settings(good)
        self.assertEqual((found.url, found.seconds), ("http://10.10.91.142:4000", 30))
        self.assertNotIn("hidden-value", repr(found))
        self.assertEqual(model.HOSTED_MODELS, (HOSTED.model,))
        self.assertFalse(set(model.HOSTED_MODELS) & set(model.LOCAL_MODELS))
        for name in model.LOCAL_MODELS + model.HOSTED_MODELS:
            self.assertEqual(model.settings(good | {"SUMMARY_MODEL": name}).model, name)
        for wrong in (
            {"SUMMARY_MODEL": "claude-haiku-bridge-infra"},
            {"SUMMARY_MODEL": "claude-opus-bridge-infra"},
            {"SUMMARY_MODEL": "claude-sonnet-bridge"},
            {"SUMMARY_MODEL": "anthropic/claude-sonnet-bridge-infra"},
            {"SUMMARY_MODEL": "CLAUDE-SONNET-BRIDGE-INFRA"},
            {"SUMMARY_MODEL": "agents-infra-sonnet-bedrock"},
            {"SUMMARY_MODEL": "claude-sonnet"},
            {"SUMMARY_MODEL": "gpt-4o"},
            {"SUMMARY_MODEL_KEY": ""},
            {"SUMMARY_MODEL_KEY": "a\nb"},
            {"SUMMARY_MODEL_SECONDS": "nan"},
            {"SUMMARY_MODEL_SECONDS": "600"},
        ):
            with self.subTest(wrong), self.assertRaises(ConfigError):
                model.settings(good | wrong)

    def test_the_key_goes_to_the_gateway_only(self):
        env = {"SUMMARY_MODEL": "gemma3:12b", "SUMMARY_MODEL_KEY": "hidden-value"}
        self.assertEqual(model.GATEWAY, ("http", "10.10.91.142", 4000))
        # In two parts, as the secret scan takes a password in an address for a real one.
        with_a_user = [
            f"http://{user}@{host}"
            for user, host in (
                ("10.10.91.142", "example.org:4000"),
                ("10.10.91.142:4000", "example.org"),
                ("10.10.91.142:4000", "example.org:4000"),
                ("example.org", "10.10.91.142:4000"),
                ("a:b", "10.10.91.142:4000"),
                (":b", "10.10.91.142:4000"),
                ("", "10.10.91.142:4000"),
                ("example.org:4000#", "10.10.91.142:4000"),
            )
        ]
        for same in (
            "http://10.10.91.142:4000",
            "http://10.10.91.142:4000/",
            " http://10.10.91.142:4000 ",
            "HTTP://10.10.91.142:4000",
        ):
            with self.subTest(same):
                found = model.settings(env | {"SUMMARY_MODEL_URL": same})
                self.assertEqual(found.url, "http://10.10.91.142:4000")
        for wrong in (
            "",
            "10.10.91.142:4000",
            "//10.10.91.142:4000",
            "https://10.10.91.142:4000",
            "ftp://10.10.91.142:4000",
            "http://gateway.example.org:4000",
            "http://GATEWAY.EXAMPLE.ORG:4000",
            "http://10.10.91.142.example.org:4000",
            "http://example.org.10.10.91.142:4000",
            "http://110.10.91.142:4000",
            "http://10.10.91.14:4000",
            "http://10.10.91.143:4000",
            "http://127.0.0.1:4000",
            "http://[::ffff:10.10.91.142]:4000",
            "http://10.10.91.142.:4000",
            "http://10.10.91.142",
            "http://10.10.91.142:",
            "http://10.10.91.142:80",
            "http://10.10.91.142:40000",
            "http://10.10.91.142:port",
            "http://10.10.91.142:99999",
            "http://[10.10.91.142:4000",
            "http://10.10.91.142:4000/v1",
            "http://10.10.91.142:4000//example.org",
            "http://10.10.91.142:4000/?to=example.org",
            "http://10.10.91.142:4000?to=example.org",
            "http://10.10.91.142:4000#example.org",
            "http://example.org:4000/http://10.10.91.142:4000",
            "http://example.org:4000?http://10.10.91.142:4000",
            *with_a_user,
        ):
            with self.subTest(wrong):
                with self.assertRaises(ConfigError) as caught:
                    model.settings(env | {"SUMMARY_MODEL_URL": wrong})
                # The whole text, so no part of the address can be in it.
                text = "SUMMARY_MODEL_URL is not the address of the gateway"
                self.assertEqual(str(caught.exception), text)
                self.assertIsNone(caught.exception.__cause__)
                self.assertTrue(
                    caught.exception.__context__ is None or caught.exception.__suppress_context__
                )

    def test_a_host_with_a_name_is_compared_as_a_whole_too(self):
        env = {"SUMMARY_MODEL": "gemma3:12b", "SUMMARY_MODEL_KEY": "k"}
        with mock.patch.object(model, "GATEWAY", ("http", "gateway", 4000)):
            for same in ("http://gateway:4000", "http://GateWay:4000/"):
                with self.subTest(same):
                    found = model.settings(env | {"SUMMARY_MODEL_URL": same})
                    self.assertEqual(found.url, "http://gateway:4000")
            for wrong in (
                "http://gateway.:4000",
                "http://gateway.example.org:4000",
                "http://my-gateway:4000",
                "http://gateway@example.org:4000",
                "http://10.10.91.142:4000",
            ):
                with self.subTest(wrong), self.assertRaises(ConfigError):
                    model.settings(env | {"SUMMARY_MODEL_URL": wrong})

    def test_no_other_setting_widens_the_address(self):
        env = {
            "SUMMARY_MODEL": "gemma3:12b",
            "SUMMARY_MODEL_KEY": "k",
            "SUMMARY_MODEL_URL": "http://example.org:4000",
            "GATEWAY": "http://example.org:4000",
            "SUMMARY_MODEL_GATEWAY": "http://example.org:4000",
            "LITELLM_URL": "http://example.org:4000",
        }
        with mock.patch.dict("os.environ", env), self.assertRaises(ConfigError):
            model.settings()

    def test_the_test_command_asks_no_other_host(self):
        env = {
            "SUMMARY_MODEL": "gemma3:12b",
            "SUMMARY_MODEL_KEY": "hidden-value",
            "SUMMARY_MODEL_URL": "http://gateway.example.org:4000",
        }
        with (
            mock.patch.dict("os.environ", env),
            mock.patch.object(model, "ask", side_effect=model.Refused("no")) as ask,
            mock.patch("builtins.print") as out,
        ):
            self.assertEqual(summary_eval.main([]), 2)
        ask.assert_not_called()
        self.assertNotIn("example.org", str(out.call_args_list))
        self.assertNotIn("hidden-value", str(out.call_args_list))

    def test_each_frozen_answer(self):
        seen = set()
        for case in CASES.values():
            world = summary_eval.world(case)
            q = model.question(world)
            for n, answer in enumerate(case["answers"]):
                with self.subTest(case=case["id"], answer=n):
                    try:
                        model.check(answer_text(answer, q, world), q, world)
                        got = "accepted"
                    except model.Refused as e:
                        got = str(e)
                    self.assertEqual(got, answer["expect"])
                    seen.add(got)
        self.assertGreaterEqual(
            seen,
            {
                "accepted",
                "unknown_kind",
                "unknown_id",
                "does_not_fit",
                "missed_conflict",
                "repeated",
                "too_few",
                "too_many",
                "not_json",
                "wrong_shape",
            },
        )

    def test_other_bad_answers(self):
        world, text = good_answer()
        q = model.question(world)
        data = json.loads(text)
        first = data["items"][0]
        wrong = {
            "with a sentence": {"items": [{**first, "text": "Go!"}, *data["items"][1:]]},
            "with a value": {"items": [{**first, "value": 40}, *data["items"][1:]]},
            "IDs as text": {"items": [{**first, "ids": "f1"}]},
            "a number as ID": {"items": [{**first, "ids": [1]}]},
            "no IDs": {"items": [{**first, "ids": []}]},
            "a kind of code only": {"items": [{**first, "kind": "published_danger"}]},
            "the real ID": {"items": [{**first, "ids": [q.ids["f1"]]}]},
            "nothing": {"items": []},
            "null": None,
        }
        for name, answer in wrong.items():
            with self.subTest(name), self.assertRaises(model.Refused):
                model.check(json.dumps(answer), q, world)
        for given in (
            text + " ",
            "[" * 3000,
            "x" * 5000,
            None,
        ):
            if given == text + " ":
                self.assertTrue(model.check(given, q, world))
                continue
            with self.subTest(str(given)[:9]), self.assertRaises(model.Refused):
                model.check(given, q, world)

    def test_one_code_fence_and_nothing_else(self):
        world, text = good_answer()
        q = model.question(world)
        mark = "\x60" * 3
        fence = f"{mark}json\n{text}\n{mark}"
        plain = model.check(text, q, world)
        for before, after in (
            ("", ""),
            ("", "\n"),
            ("\n", ""),
            (" ", " "),
            ("\r\n\t ", " \n\n"),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(model.check(before + fence + after, q, world), plain)
                self.assertEqual(model.check(before + text + after, q, world), plain)
        for name, given in {
            "two fences": fence + "\n" + fence,
            "two fences in one": f"{mark}json\n{fence}\n{mark}",
            "text before": "Here it is:\n" + fence,
            "text after": fence + "\nGood luck!",
            "a dot after a line": fence + "\n.",
            "a letter before": "x" + fence,
            "a mark before": "\ufeff" + fence,
            "a space that JSON does not allow": fence + "\u00a0",
            "two fences with lines around": f"\n{fence}\n\n{fence}\n",
            "not closed, with lines around": f"\n{mark}json\n{text}\n\n",
            "no language, with lines around": f"\n{mark}\n{text}\n{mark}\n",
            "not closed": f"{mark}json\n{text}",
            "not opened": f"{text}\n{mark}",
            "closed in the last line": f"{mark}json\n{text}{mark}",
            "another language": f"{mark}python\n{text}\n{mark}",
            "no language": f"{mark}\n{text}\n{mark}",
            "nothing in it": f"{mark}json\n\n{mark}",
            "text in it": f"{mark}json\nHere: {text}\n{mark}",
        }.items():
            with self.subTest(name), self.assertRaisesRegex(model.Refused, "^not_json$"):
                model.check(given, q, world)
        # The checks after the fence are the same ones.
        data = json.loads(text)
        for expect, answer in {
            "wrong_shape": {**data, "note": "x"},
            "unknown_id": {"items": [{**data["items"][0], "ids": ["f99"]}]},
        }.items():
            with self.subTest(expect), self.assertRaisesRegex(model.Refused, f"^{expect}$"):
                model.check(f"{mark}json\n{json.dumps(answer)}\n{mark}", q, world)

    def sent(self, world) -> tuple[str, dict]:
        """What leaves the app for the hosted model: the text, and the same as data."""
        bodies = []

        def post(s, body):
            bodies.append(body.decode())
            return b"{}"

        model.choose(world, HOSTED, post)
        self.assertEqual(len(bodies), 1)
        return bodies[0], json.loads(bodies[0])

    def test_all_that_goes_to_the_hosted_model(self):
        """A closed list. A new field must come here and into docs/summary.md."""
        days = [date.fromisoformat(d["date"]) for d in EXAMPLE["days"]]
        worlds = [sr.World(sf.from_results(EXAMPLE, d, RUN_AT), d) for d in days]
        worlds += [summary_eval.world(c) for c in CASES.values()]
        words = {"lifts", "trails", sf.NO_VOTE, sf.NO_REPORT, sf.NO_STATION}
        fields = {"id", "fact", "value", "kinds", "place", "unit", "must"}
        fields |= {"low", "high", "centers", "base_ft"}
        seen = set()
        for world in worlds:
            _, body = self.sent(world)
            q = model.question(world)
            asked = json.loads(body["messages"][1].pop("content"))
            self.assertEqual(
                body,
                {
                    "model": HOSTED.model,
                    "messages": [{"role": "system", "content": model.SYSTEM}, {"role": "user"}],
                    "temperature": 0,
                    "max_tokens": model.MAX_TOKENS,
                    "stream": False,
                    "disable_fallbacks": True,
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {
                            "name": "summary",
                            "strict": True,
                            "schema": model.schema(q),
                        },
                    },
                },
            )
            self.assertEqual(set(asked), {"max_items", "kinds", "facts"})
            self.assertIs(type(asked["max_items"]), int)
            for kind, about in asked["kinds"].items():
                self.assertEqual(about, sr.KINDS[kind].about)
            for row in asked["facts"]:
                seen |= set(row)
                self.assertRegex(row["id"], r"^f\d+$")
                self.assertRegex(row.get("place", "p1"), r"^p\d+$")
                self.assertIn(row["fact"], FACT_KINDS)
                self.assertIn(row.get("unit", "in"), {"in", "mph", "ft"})
                self.assertLessEqual(set(row["kinds"]), set(asked["kinds"]))
                self.assertIs(row.get("must", True), True)
                if isinstance(row["value"], str):
                    self.assertIn(row["value"], words)
                for name in {"value", "low", "high", "centers", "base_ft"} & set(row):
                    if row[name] not in words:
                        self.assertIn(type(row[name]), (int, float))
        self.assertEqual(seen, fields)
        docs = (ROOT / "docs" / "summary.md").read_text(encoding="utf-8")
        for name in fields | {"max_items"}:
            self.assertRegex(docs, rf"\x60(facts\[\]\.)?{name}\x60")

    def test_nothing_private_goes_to_the_hosted_model(self):
        """Each part of a fact that is not on the list holds a private text here."""
        private = {
            "source": "PERSON-NAME",
            "link": "http://10.1.2.3/START-POINT",
            "place_id": "PLACE-OF-A-PERSON",
        }
        extra = {"drive_minutes": 9871, "start": "START-POINT", "person": "PERSON-NAME"}
        world, _ = good_answer()
        ids = {f.id: f for f in world.facts}
        found = [
            replace(
                f,
                **{k: v for k, v in private.items() if k != "place_id"},
                place_id=f.place_id and f"{private['place_id']}-{f.place_id}",
                detail={**f.detail, **extra},
                of=(),
            )
            for f in ids.values()
        ]
        text, body = self.sent(sr.World(found, world.day))
        self.assertGreater(len(json.loads(body["messages"][1]["content"])["facts"]), 3)
        for word in ("PERSON", "START", "drive", "9871", "10.1.2.3", "http", HOSTED.key):
            self.assertNotIn(word, text)
        self.assertNotIn("127.0.0.1", text)

    def test_the_input_holds_no_name_no_place_id_and_no_link(self):
        world = sr.World(sf.from_results(EXAMPLE, DAY, RUN_AT), DAY)
        q = model.question(world)
        sent = json.dumps(model.request_body("m", q))
        for r in EXAMPLE["resorts"]:
            for part in (r["id"], r["name"], str(r["lat"])):
                self.assertNotIn(part, sent)
        self.assertNotRegex(sent, r"http|2026|2027|\blat|s_[0-9a-f]{8}")
        self.assertLessEqual(len(q.ids), model.MAX_FACTS)
        allowed = {
            "id",
            "fact",
            "place",
            "value",
            "unit",
            "low",
            "high",
            "centers",
            "base_ft",
            "kinds",
            "must",
        }
        for row in q.body["facts"]:
            self.assertLessEqual(set(row), allowed)
            self.assertRegex(row.get("place", "p1"), r"^p\d+$")

    def test_each_conflict_that_must_be_there_is_in_the_input(self):
        for day in EXAMPLE["days"]:
            world = sr.World(
                sf.from_results(EXAMPLE, date.fromisoformat(day["date"]), RUN_AT),
                date.fromisoformat(day["date"]),
            )
            given = set(model.question(world).ids.values())
            for item in sr.required(world):
                self.assertLessEqual(set(item.ids), given)

    def test_a_list_of_places_never_goes_to_the_model(self):
        with self.assertRaises(ValueError):
            summary.for_day(EXAMPLE, DAY, RUN_AT, places=["mt-baker"], choose=lambda w: None)

    def test_a_refusal_keeps_the_fixed_rules(self):
        fixed = summary.for_day(EXAMPLE, DAY, RUN_AT)
        for post in (
            lambda s, b: envelope("no"),
            lambda s, b: b"{}",
            lambda s, b: (_ for _ in ()).throw(OSError("secret-host")),
        ):
            with self.assertLogs(summary.log, "WARNING") as logs:
                made = summary.for_day(
                    EXAMPLE, DAY, RUN_AT, choose=lambda w, post=post: model.choose(w, LOCAL, post)
                )
            self.assertEqual(made, fixed)
            self.assertNotIn("secret-host", str(logs.output))

    def test_an_accepted_answer(self):
        case = CASES["two-conflicts-1"]
        _, text = good_answer()
        made = summary.for_day(
            summary_eval.results(case),
            summary_eval.DAY,
            summary_eval.NOW,
            choose=lambda w: model.choose(w, LOCAL, lambda s, b: envelope(text)),
        )
        self.assertEqual(made["made_by"], "model")
        self.assertIn("a model selected", made["label"])
        self.assertEqual(made["items"][0]["kind"], "most_snow")

    def test_the_word_check_refuses_all_of_an_answer(self):
        case = CASES["two-conflicts-1"]
        found = sf.from_results(summary_eval.results(case), summary_eval.DAY, summary_eval.NOW)
        _, text = good_answer()
        names = {"ra": "Safe Hill", "rb": "B", "rc": "C"}
        with self.assertLogs(summary.log, "WARNING"):
            made = summary.build(
                found,
                names,
                summary_eval.DAY,
                summary_eval.RUN_AT,
                summary_eval.NOW,
                choose=lambda w: model.choose(w, LOCAL, lambda s, b: envelope(text)),
            )
        self.assertEqual(made["made_by"], "rules")
        self.assertNotIn("Safe", str(made["items"]))


class SameRequest(unittest.TestCase):
    """The model can not learn that there are avalanche ratings. All of them are made up."""

    WORDS = ("High", "Low", "Considerable", "Moderate", "Extreme")

    def ratings(self, words, day, now):
        """One rating for each word, each at a place of its own."""
        start, found = now - timedelta(hours=1), []
        end = datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=30)
        since = max(start, end - timedelta(hours=48))  # a longer time does not count
        for n, word in enumerate(words, 1):
            one = samples.danger(f"b-{n}")
            times = {"issued": start, "valid_from": since, "valid_to": end, "read_at": now}
            credit = replace(one.credit, rating=word, **times)
            found.append(replace(one, value=word, time=start, credit=credit))
        return found

    def built(self, weather, words, day, now, answer="{}"):
        """The way of the app, from the facts to the summary, and what goes to the model."""
        bodies, ratings = [], self.ratings(words, day, now)

        def post(_, body):
            bodies.append(body)
            return envelope(answer, HOSTED.model)

        places_of = [f.place_id for f in ratings]
        made = summary.build(
            [*ratings[::2], *weather, *ratings[1::2]],
            {i: i for i in [*places_of, *(f.place_id for f in weather if f.place_id)]},
            day,
            now,
            now,
            samples.ON,
            samples.answer(day, now + timedelta(days=9), *places_of),
            CENTERS,
            lambda world: model.choose(world, HOSTED, post),
        )
        shown = [i["credit"]["rating"] for i in made["items"] if i["credit"]]
        self.assertEqual(sorted(shown), sorted(words))
        return made, bodies

    def weather(self):
        for text in (d["date"] for d in EXAMPLE["days"]):
            day = date.fromisoformat(text)
            yield text, sf.from_results(EXAMPLE, day, RUN_AT), day, RUN_AT
        for case in CASES.values():
            found = sf.from_results(summary_eval.results(case), summary_eval.DAY, summary_eval.NOW)
            yield case["id"], found, summary_eval.DAY, summary_eval.NOW

    @mock.patch.object(summary, "log")  # each empty answer here is refused
    def test_the_whole_request_is_the_same_with_and_without_ratings(self, _):
        asked = 0
        for name, found, day, now in self.weather():
            _, plain = self.built(found, (), day, now)
            asked += len(plain)
            for words in (w for n in range(1, 5) for w in combinations(self.WORDS, n)):
                with self.subTest(name, words=words):
                    self.assertEqual(self.built(found, words, day, now)[1], plain)
            if plain:
                body = json.loads(plain[0])
                items = body["response_format"]["json_schema"]["schema"]["properties"]["items"]
                self.assertEqual(items["maxItems"], 5)
                self.assertEqual(json.loads(body["messages"][1]["content"])["max_items"], 5)
        self.assertGreater(asked, 10)

    def test_a_fact_from_avalanche_data_changes_nothing_either(self):
        """It looks like the largest forecast, and only its credit tells where it is from."""
        for case in CASES.values():
            plain = summary_eval.world(case)
            fact = replace(
                samples.danger("b-1"),
                kind=sf.FORECAST,
                value=Decimal(99),
                unit="in",
                place_kind=sf.RESORT,
                detail={"low": Decimal(9), "high": Decimal(99), "centers": 3},
            )
            world = sr.World([fact, *plain.facts], plain.day)
            self.assertEqual(world.top[0], "b-1")
            with self.subTest(case["id"]):
                want = model.request_body("m", model.question(plain))
                self.assertEqual(model.request_body("m", model.question(world)), want)

    def test_with_five_ratings_nobody_asks(self):
        _, found, day, now = next(self.weather())
        with self.assertLogs(summary.log, "WARNING") as logs:
            made, bodies = self.built(found, self.WORDS, day, now)
        self.assertEqual((bodies, made["made_by"], len(made["items"])), ([], "rules", 5))
        self.assertIn("nothing_to_select", str(logs.output))

    def test_code_cuts_the_answer_to_the_free_places(self):
        case = CASES["two-conflicts-1"]
        world = summary_eval.world(case)
        must = sr.required(world)
        offer = sr.offers(world)
        rest = [offer[k][0] for k in ("most_snow", "missing", "centers_agree") if offer[k]]
        self.assertEqual((len(must), len(rest) > 1), (2, True))
        ids = {long: short for short, long in model.question(world).ids.items()}
        # The model gives the conflicts last, and the smaller one before the larger one.
        given = [*rest, must[1], must[0]]
        items = [{"kind": i.kind, "ids": [ids[x] for x in i.ids]} for i in given]
        text = json.dumps({"items": items})
        facts = sf.from_results(summary_eval.results(case), summary_eval.DAY, summary_eval.NOW)
        want = {
            0: given,
            1: [*rest[:2], must[1], must[0]],
            2: [rest[0], must[1], must[0]],
            3: [must[1], must[0]],
            4: [must[0]],
        }
        for n, left in want.items():
            with self.subTest(ratings=n):
                made, _ = self.built(
                    facts, self.WORDS[:n], summary_eval.DAY, summary_eval.NOW, text
                )
                self.assertEqual(made["made_by"], "model")
                got = [i for i in made["items"] if not i["credit"]]
                self.assertEqual([i["fact_ids"] for i in got], [list(i.ids) for i in left])
                self.assertEqual(made["items"][n:], got)  # the ratings are first
                self.assertLessEqual(len(made["items"]), 5)

    def test_another_conflict_stays_before_the_rest(self):
        world = mock.Mock()
        one, two = (sr.Item("centers_conflict", (x,)) for x in "ab")
        snow = sr.Item("most_snow", ("c",))
        with mock.patch.object(model, "required", return_value=[one]):
            self.assertEqual(model.cut([snow, two, one], world, 2), [two, one])
            self.assertEqual(model.cut([snow, two, one], world, 1), [one])
            self.assertEqual(model.cut([snow, two, one], world, 5), [snow, two, one])

    def test_the_check_does_not_depend_on_the_ratings(self):
        """What is too few or too many comes from the weather alone."""
        for name, found, day, now in self.weather():
            usable = sf.usable(found, day, now)
            plain = sr.World(usable, day)
            offer = [i for items in sr.offers(plain).values() for i in items[:1]]
            full = [*sr.required(plain), *offer]
            q = model.question(plain)
            ids = {long: short for short, long in q.ids.items()}
            for n in range(len(full) + 1):
                rows = [{"kind": i.kind, "ids": [ids[x] for x in i.ids]} for i in full[:n]]
                said = []
                for words in ((), self.WORDS[:2], self.WORDS[:4]):
                    world = sr.World([*self.ratings(words, day, now), *usable], day)
                    self.assertEqual(len(sr.danger(world)), len(words))
                    try:
                        said.append(model.check(json.dumps({"items": rows}), q, world))
                    except model.Refused as e:
                        said.append(str(e))
                with self.subTest(name, items=n):
                    self.assertEqual(said, said[:1] * 3)


class Gateway(unittest.TestCase):
    """A real server on this machine, so the limit and the sockets are real."""

    def serve(self, act):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                seen.append((self.path, self.headers["Authorization"], json.loads(body)))
                act(self)

            def do_GET(self):
                seen.append((self.path, self.headers["Authorization"], None))

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}", seen

    @staticmethod
    def reply(handler, body: bytes, status=200, **headers):
        handler.send_response(status)
        for name, value in headers.items():
            handler.send_header(name, value)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def ask(self, act, seconds=5.0):
        url, seen = self.serve(act)
        world, _ = good_answer()
        here = ("http", "127.0.0.1", int(url.rsplit(":", 1)[1]))
        with mock.patch.object(model, "GATEWAY", here):
            return model.choose(world, replace(LOCAL, url=url, seconds=seconds)), seen

    def test_settings_made_by_hand_reach_no_other_address(self):
        _, text = good_answer()
        url, seen = self.serve(lambda h: self.reply(h, envelope(text)))
        port = int(url.rsplit(":", 1)[1])
        world, _ = good_answer()
        for gateway, given in (
            (("http", "127.0.0.1", port + 1), url),
            (("http", "localhost", port), url),
            (("https", "127.0.0.1", port), url),
            (("http", "127.0.0.1", port), url + "/other"),
            (("http", "127.0.0.1", port), url.replace("//", "//user@")),
        ):
            s = replace(LOCAL, url=given)
            with self.subTest(given, gateway=gateway), mock.patch.object(model, "GATEWAY", gateway):
                self.assertEqual(model.choose(world, s).refused, "other_address")
                with self.assertRaises(model.Refused) as caught:
                    model._post(s, b"{}")
                # The code alone: no address and no key.
                self.assertEqual(str(caught.exception), "other_address")
        self.assertEqual(seen, [])

    def test_a_good_answer(self):
        _, text = good_answer()
        got, seen = self.ask(lambda h: self.reply(h, envelope(text)))
        self.assertIsNone(got.refused)
        path, key, body = seen[0]
        self.assertEqual((path, key), ("/v1/chat/completions", "Bearer test-key"))
        self.assertEqual((body["model"], body["temperature"]), ("gemma3:12b", 0))
        self.assertIs(body["disable_fallbacks"], True)

    def test_what_is_refused(self):
        _, text = good_answer()
        for expect, act in {
            "http_500": lambda h: self.reply(h, b"{}", 500),
            model.LIMIT_REACHED: lambda h: self.reply(h, b"{}", 429, **{"Retry-After": "1"}),
            "http_302": lambda h: self.reply(h, b"", 302, Location="/other"),
            "no_answer": lambda h: self.reply(h, b"<html>"),
            "other_model": lambda h: self.reply(h, envelope(text, "claude-sonnet")),
            "cut": lambda h: self.reply(h, envelope(text, reason="length")),
            "too_long": lambda h: self.reply(h, b"x" * (model.MAX_ANSWER_BYTES + 5)),
        }.items():
            with self.subTest(expect):
                got, seen = self.ask(act)
                self.assertEqual(got.refused, expect)
                self.assertEqual(len(seen), 1)

    def test_a_slow_stream_of_bytes_is_late(self):
        def drip(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "1000")
            handler.end_headers()
            for _ in range(12):  # each part comes in time, and the whole does not
                try:
                    handler.wfile.write(b" ")
                    handler.wfile.flush()
                except OSError:
                    return
                threading.Event().wait(0.1)

        start = time.monotonic()
        got, _ = self.ask(drip, seconds=0.4)
        self.assertEqual(got.refused, "late")
        self.assertLess(time.monotonic() - start, 1.0)


class ExitCheck(unittest.TestCase):
    def rows(self, refused=(), seconds=2.0):
        out = [summary_eval.Row(f"c{n}", None, seconds) for n in range(10)]
        for n, code in enumerate(refused):
            out[n] = summary_eval.Row(f"c{n}", code, seconds)
        return out

    def test_the_limits(self):
        good = summary_eval.verdict
        self.assertTrue(good(self.rows())["passed"])
        self.assertTrue(good(self.rows(["too_few"]))["passed"])
        self.assertFalse(good(self.rows(["too_few", "not_json"]))["passed"])
        self.assertFalse(good(self.rows(["missed_conflict"]))["passed"])
        self.assertFalse(good(self.rows(seconds=30.5))["passed"])
        self.assertFalse(good(self.rows()[:9])["passed"])

    def test_a_limit_is_no_measure(self):
        limit = model.LIMIT_REACHED
        found = summary_eval.verdict(self.rows())
        self.assertEqual((found["result"], found["passed"]), ("passed", True))
        found = summary_eval.verdict(self.rows(["not_json", "not_json"]))
        self.assertEqual((found["result"], found["passed"]), ("not_passed", False))
        # Nine good answers and then the limit: not passed, and not a bad model.
        rows = [*self.rows()[:9], summary_eval.Row("c9", limit, 1.0)]
        for given in (summary_eval.verdict(rows), summary_eval.verdict([], limited=True)):
            self.assertEqual((given["result"], given["passed"]), ("limit_reached", False))

    def run_main(self, limit_at):
        """The command with an answer 429 at one request. All else is not JSON."""
        asked = []

        def ask(s, q, post=None):
            asked.append(s.model)
            if len(asked) == limit_at:
                raise model.Refused(model.LIMIT_REACHED)
            return "no"

        env = {
            "SUMMARY_MODEL": HOSTED.model,
            "SUMMARY_MODEL_URL": HOSTED.url,
            "SUMMARY_MODEL_KEY": HOSTED.key,
        }
        with (
            tempfile.TemporaryDirectory() as name,
            mock.patch.dict("os.environ", env),
            mock.patch.object(model, "GATEWAY", ("http", "127.0.0.1", 1)),
            mock.patch.object(model, "ask", ask),
            mock.patch("builtins.print") as out,
        ):
            folder = Path(name) / "readings"
            code = summary_eval.main(["--blind", str(folder)])
            return code, len(asked), json.loads(out.call_args.args[0]), folder.exists()

    def test_the_command_stops_at_the_limit(self):
        for limit_at, cases in ((1, 0), (2, 1), (3, 2)):
            with self.subTest(limit_at):
                code, asked, found, written = self.run_main(limit_at)
                self.assertEqual((code, asked, written), (3, limit_at, False))
                self.assertEqual((found["result"], found["cases"]), ("limit_reached", cases))
        # Two wrong answers already rule a pass out, so the limit does not hide that.
        for limit_at, cases in ((4, 3), (11, 10)):
            with self.subTest(limit_at):
                code, asked, found, written = self.run_main(limit_at)
                self.assertEqual((code, asked, written), (1, limit_at, True))
                self.assertEqual((found["result"], found["cases"]), ("not_passed", cases))
        code, asked, found, written = self.run_main(None)
        self.assertEqual((code, asked, written), (1, 11, True))
        self.assertEqual(found["result"], "not_passed")

    def test_the_test_set(self):
        self.assertEqual(len(CASES), 10)
        self.assertGreaterEqual(sum(bool(c["conflicts"]) for c in CASES.values()), 4)
        for case in CASES.values():
            expect = [a["expect"] for a in case["answers"]]
            self.assertIn("accepted", expect)
            self.assertGreaterEqual(len(expect), 3)

    def test_measure_and_the_blind_reading(self):
        cases = list(CASES.values())

        def choose(world):
            for case in cases:
                if summary_eval.world(case).facts == world.facts:
                    _, text = good_answer(case["id"])
                    return model.choose(world, LOCAL, lambda s, b, text=text: envelope(text))
            raise AssertionError

        rows, outcomes = summary_eval.measure(cases, choose)
        self.assertTrue(summary_eval.verdict(rows)["passed"])
        with tempfile.TemporaryDirectory() as folder:
            summary_eval.blind(cases, outcomes, Path(folder), random.Random(1))
            text = (Path(folder) / "readings.md").read_text(encoding="utf-8")
            key = json.loads((Path(folder) / "key.json").read_text(encoding="utf-8"))
        self.assertEqual(len(key), 10)
        makers = {tuple(sorted("+".join(v.values()).split("+"))) for v in key.values()}
        self.assertEqual(makers, {("model", "rules")})
        self.assertGreater(len({v["A"] for v in key.values()}), 1)
        self.assertNotRegex(text.lower(), r"model|automatic")

        def key_of_a_run():
            with tempfile.TemporaryDirectory() as folder:
                summary_eval.blind(cases, outcomes, Path(folder))
                return (Path(folder) / "key.json").read_text(encoding="utf-8")

        # A text that can not be made leaves out its case, and the others are there. The error
        # has a text of its own, which must be in no file and in no output.
        one, two, *rest = CASES
        real, secret = summary.for_day, "a private text"

        def for_day(data, *args, **kwargs):
            if data == summary_eval.results(CASES[two]) and not kwargs.get("choose"):
                raise ValueError(secret)
            return real(data, *args, **kwargs)

        broken = {**outcomes, one: model.Outcome([object()], None, 1.0)}
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(summary, "for_day", for_day),
        ):
            summary_eval.blind(cases, broken, Path(folder))
            text = (Path(folder) / "readings.md").read_text(encoding="utf-8")
            key = json.loads((Path(folder) / "key.json").read_text(encoding="utf-8"))
            with self.assertRaises(summary_eval.NotWritten) as caught:
                summary_eval.texts(CASES[two], {"model": outcomes}, random.Random(1))
        self.assertEqual(key[one], {"failed-by": {"model": "AttributeError"}})
        self.assertEqual(key[two], {"failed-by": {"rules": "ValueError"}})
        self.assertEqual(list(key), list(CASES))
        for case in rest:
            self.assertEqual(sorted("+".join(key[case].values()).split("+")), ["model", "rules"])
        for case in (one, two):
            self.assertIn(f"## {case}\n\nNo text of this case could be made.\n", text)
        self.assertNotRegex(text.lower(), r"model|automatic")
        trace = "".join(traceback.format_exception(caught.exception))
        for said in (text, json.dumps(key), trace):
            self.assertNotIn(secret, said)

        # Two runs can have the same order by chance. Twelve can not.
        self.assertGreater(len({key_of_a_run() for _ in range(12)}), 1)


class Samples(unittest.TestCase):
    def test_the_sample_files_are_what_the_code_makes(self):
        for name, made in samples.make(EXAMPLE).items():
            text = (ROOT / "examples" / name).read_text(encoding="utf-8")
            self.assertEqual(json.loads(text), made, f"run tools/summary_samples.py for {name}")
            self.assertIs(made["sample"], True)

    def test_the_docs_name_each_field_and_kind(self):
        text = (ROOT / "docs" / "summary.md").read_text(encoding="utf-8")
        made = summary.for_day(EXAMPLE, DAY, RUN_AT)
        fields = {*made, *made["items"][0], *made["items"][0]["sources"][0], *sr.KINDS}
        self.assertEqual(
            {f for f in fields if not re.search(rf"\x60(\w+(\[\])?\.)?{f}\x60", text)}, set()
        )


if __name__ == "__main__":
    unittest.main()
