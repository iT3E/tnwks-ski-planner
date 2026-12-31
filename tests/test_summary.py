"""The summary: its facts, the fixed rules, the model step and its test set."""

import json
import re
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import fakes  # noqa: F401  (puts the package on the path)

from ski_planner import summary, summary_eval
from ski_planner import summary_facts as sf
from ski_planner import summary_model as model
from ski_planner import summary_rules as sr
from ski_planner.config import ConfigError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import summary_samples as samples

EXAMPLE = json.loads((ROOT / "examples" / "results.json").read_text(encoding="utf-8"))
RUN_AT = sf.run_time(EXAMPLE)
DAY = date(2026, 12, 31)
CASES = {c["id"]: c for c in summary_eval.load()}
LOCAL = model.Settings("gemma3:12b", "http://127.0.0.1:1", "test-key", 5)
HOSTED = replace(LOCAL, model="claude-sonnet-bridge-infra")
FACT_KINDS = {sf.FORECAST, sf.VOTE, sf.WIND, sf.SNOW_LINE, sf.MEASURED, *sf.REPORTED.values()}
FACT_KINDS |= {sf.NONE_OPEN, sf.MISSING}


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
                self.assertIsNone(sr.FORBIDDEN.search(text), text)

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
            self.assertIsNotNone(sr.FORBIDDEN.search(bad), bad)
        world = summary_eval.world(CASES["centers-1"])
        item = sr.required(world)[0]
        self.assertIsNone(sr.write(item, world, {"ra": "Safe Hill"}))


class Avalanche(unittest.TestCase):
    """The center and its rating here are made up."""

    day = samples.DAY

    def fact(self, **credit):
        fact = samples.danger("p-1")
        return replace(fact, credit=replace(fact.credit, **credit)) if credit else fact

    def build(self, *found, avalanche=True, choose=None):
        names = {"p-1": "Place One", "p-2": "Place Two"}
        return summary.build(
            found, names, self.day, samples.RUN_AT, samples.RUN_AT, avalanche, choose
        )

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
            self.fact(center=" "),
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
                self.assertEqual(sf.usable([fact], self.day, avalanche=True), [])
                self.assertEqual(self.build(fact)["items"], [])

    def test_it_is_off_by_default(self):
        self.assertEqual(sf.usable([self.fact()], self.day), [])

    def test_a_fact_computed_from_it_goes_away(self):
        base = self.fact()
        made = replace(
            samples.weather("p-1")[0], of=(base.id,), source="ours", link="https://example.org/"
        )
        self.assertEqual(sf.usable([base, made], self.day, avalanche=True), [base])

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
                    self.assertEqual(sf.usable(found, self.day), [])
                    self.assertEqual(sf.usable(found, self.day, avalanche=True), [self.fact()])

    def test_one_bad_origin_of_two_is_enough(self):
        good = samples.weather("p-1")[1]
        middle = self.chain(self.fact(), 1)[1]
        both = replace(samples.weather("p-1")[0], value=60, of=(good.id, middle.id))
        self.assertEqual(sf.usable([good, self.fact(), middle, both], self.day), [good])

    def test_an_origin_that_is_not_in_the_list(self):
        chain = self.chain(self.fact(), 3)
        self.assertEqual(sf.usable(chain[1:], self.day, avalanche=True), [])
        self.assertEqual(sf.usable(chain[2:], self.day, avalanche=True), [])
        # Not even a full credit helps a rating that is computed from something.
        computed = replace(self.fact(), of=("s_unknown",))
        self.assertEqual(sf.usable([computed], self.day, avalanche=True), [])

    def test_a_chain_of_weather_stays(self):
        chain = self.chain(samples.weather("p-1")[1], 4)
        self.assertEqual(sf.usable(chain, self.day), chain)
        found = sf.from_results(EXAMPLE, DAY, RUN_AT)
        self.assertEqual(sf.usable(found, DAY), found)

    def test_other_kinds_take_no_avalanche_fact(self):
        fact = replace(self.fact(), kind=sf.WIND, value=60, unit="mph")
        fact = replace(fact, credit=replace(fact.credit, rating="60"))
        world = sr.World([fact], self.day)
        self.assertFalse(sr.fits(sr.Item("strong_wind", (fact.id,)), world))

    def test_the_words_of_the_center_stay(self):
        fact = replace(self.fact(rating="Low danger"), value="Low danger")
        self.assertIn("published Low danger for", self.build(fact)["items"][0]["text"])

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
        made = summary.build(found, names, self.day, samples.RUN_AT, samples.RUN_AT, True)
        self.assertEqual(len(made["items"]), sr.MAX_ITEMS)
        self.assertEqual(made["places_not_shown"], ["p-6", "p-7"])

    def test_the_model_gets_nothing_of_it_and_code_still_shows_it(self):
        case = CASES["two-conflicts-1"]
        found = sf.from_results(summary_eval.results(case), summary_eval.DAY, summary_eval.NOW)
        credit = replace(
            self.fact().credit,
            valid_from=summary_eval.NOW,
            valid_to=summary_eval.NOW + timedelta(days=2),
            issued=summary_eval.NOW,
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
        args = (found, names, summary_eval.DAY, summary_eval.RUN_AT, summary_eval.NOW, True, choose)
        made = summary.build(*args)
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
            "SUMMARY_MODEL_URL": "http://gateway:4000/",
            "SUMMARY_MODEL_KEY": "hidden-value",
        }
        found = model.settings(good)
        self.assertEqual((found.url, found.seconds), ("http://gateway:4000", 30))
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
            {"SUMMARY_MODEL_URL": "gateway"},
            {"SUMMARY_MODEL_URL": "http://a:b@gateway"},
            {"SUMMARY_MODEL_KEY": ""},
            {"SUMMARY_MODEL_KEY": "a\nb"},
            {"SUMMARY_MODEL_SECONDS": "nan"},
            {"SUMMARY_MODEL_SECONDS": "600"},
        ):
            with self.subTest(wrong), self.assertRaises(ConfigError):
                model.settings(good | wrong)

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
        return model.choose(world, replace(LOCAL, url=url, seconds=seconds)), seen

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
            mock.patch.object(model, "ask", ask),
            mock.patch("builtins.print") as out,
        ):
            folder = Path(name) / "readings"
            code = summary_eval.main(["--blind", str(folder)])
            return code, len(asked), json.loads(out.call_args.args[0]), folder.exists()

    def test_the_command_stops_at_the_limit(self):
        for limit_at, cases in ((1, 0), (2, 1), (5, 4), (11, 10)):
            with self.subTest(limit_at):
                code, asked, found, written = self.run_main(limit_at)
                self.assertEqual((code, asked, written), (3, limit_at, False))
                self.assertEqual((found["result"], found["cases"]), ("limit_reached", cases))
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
            summary_eval.blind(cases, outcomes, Path(folder))
            text = (Path(folder) / "readings.md").read_text(encoding="utf-8")
            key = json.loads((Path(folder) / "key.json").read_text(encoding="utf-8"))
        self.assertEqual(len(key), 10)
        self.assertEqual({tuple(sorted(v.values())) for v in key.values()}, {("model", "rules")})
        self.assertEqual(len({v["A"] for v in key.values()}), 2)
        self.assertNotRegex(text.lower(), r"model|automatic")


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
