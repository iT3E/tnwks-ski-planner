"""The run of all models: what counts as measured, the lines of the log, and the end."""

import itertools
import json
import os
import re
import signal
import subprocess
import sys
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import fakes  # noqa: F401  (puts the package on the path)
from test_summary import CASES, LOCAL, envelope, good_answer

from ski_planner import summary, summary_eval, summary_run
from ski_planner import summary_model as model

LIMIT = model.LIMIT_REACHED
GEMMA, LLAMA, QWEN = model.LOCAL_MODELS
(SONNET,) = model.HOSTED_MODELS
KEY = "test-value-of-the-key"
HERE = ("http", "127.0.0.1", 1)  # the address of LOCAL


def answers() -> dict[str, str]:
    """What the model reads in each case, and the good answer to it."""
    out = {}
    for case in CASES:
        world, text = good_answer(case)
        body = model.request_body(LLAMA, model.question(world))
        out[body["messages"][1]["content"]] = text
    return out


class Measured(unittest.TestCase):
    def ends(self, *codes):
        """One model whose calls end with these codes, the warm-up first. A code can come
        with its seconds."""
        left, rows, self.waits = iter(codes), [], []

        def choose(world, s):
            got = next(left)
            code, seconds = got if isinstance(got, tuple) else (got, 1.0)
            return model.Outcome([], code, seconds)

        with mock.patch.object(model, "choose", choose):
            found, _ = summary_eval.run(LOCAL, rows.append, self.waits.append)
        self.assertEqual(list(left), [], "a request was not made")
        self.assertEqual(len(rows) + found.get("warm_up_tries", 1), len(codes))
        return found

    def is_(self, found, result, fault=None):
        self.assertEqual((found["result"], found["fault"]), (result, fault))

    def test_a_clear_no_to_the_warm_up_asks_nothing_more(self):
        for code in ("http_404", "http_401", "http_403", "http_400", "other_model"):
            with self.subTest(code):
                found = self.ends(code)
                self.is_(found, "did_not_run", code)
                self.assertEqual((found["cases"], found["passed"]), (0, False))
                self.assertEqual(self.waits, [])

    def test_the_warm_up_has_one_second_try(self):
        for code in ("late", "no_answer", "http_500", "http_503", "http_408"):
            for second in (None, "not_json"):
                with self.subTest(code, second=second):
                    self.is_(self.ends(code, second, *[None] * 10), "passed")
                    # Not at once: the gateway rests after a failed call.
                    self.assertEqual(self.waits, [30])

    def test_a_model_that_could_not_answer_is_not_missing(self):
        for codes, result, fault in (
            (["late", "late"], "could_not_answer", "late"),
            (["late", "no_answer"], "could_not_answer", "no_answer"),
            (["http_500", "no_answer"], "could_not_answer", "no_answer"),
            (["late", "http_404"], "did_not_run", "http_404"),
            (["http_500", "http_500"], "did_not_run", "http_500"),
            # The gateway still rests after our own failed call: no limit.
            (["late", LIMIT], "could_not_answer", "late"),
            (["http_500", LIMIT], "did_not_run", "http_500"),
            # And the same for a case.
            ([None, None, "late", LIMIT], "could_not_answer", "late"),
        ):
            with self.subTest(codes):
                self.is_(self.ends(*codes), result, fault)

    def test_a_pass_that_is_ruled_out_stays_not_passed(self):
        for codes in (
            [*[None] * 4, "missed_conflict", *["not_json"] * 3, "no_answer", LIMIT],
            ["missed_conflict", LIMIT],
            ["missed_conflict", "http_500", LIMIT],
            ["not_json", "cut", LIMIT],
            [None, "not_json", "http_500", LIMIT],
            [(None, 30.5), LIMIT],
            [None, ("late", 120.0), LIMIT],
            [*["http_500"] * 9, "not_json"],
        ):
            with self.subTest(codes):
                found = self.ends(None, *codes)
                self.is_(found, "not_passed")
                self.assertEqual((found["cases"], found["passed"]), (len(codes), False))

    def test_a_model_that_never_answered_is_no_bad_answer(self):
        for codes, result, fault in (
            (["http_500", "http_500", LIMIT], "did_not_run", "http_500"),
            (["http_500"] * 10, "did_not_run", "http_500"),
            (["other_model"] * 10, "did_not_run", "other_model"),
            ([("late", 120.0), LIMIT], "could_not_answer", "late"),
            (["no_answer", "no_answer", LIMIT], "could_not_answer", "no_answer"),
            # These never reached the model that we asked for.
            (["other_address"] * 10, "did_not_run", "other_address"),
            (["fault"] * 10, "did_not_run", "fault"),
            (["nothing_to_select"] * 10, "did_not_run", "nothing_to_select"),
            # The model can be the reason of one of them, so it is never "missing".
            (["late", *["http_500"] * 9], "could_not_answer", "late"),
        ):
            with self.subTest(codes):
                found = self.ends(None, *codes)
                self.is_(found, result, fault)
                self.assertEqual((found["accepted"], found["passed"]), (0, False))
                self.assertEqual(found["no_answer"], len([c for c in codes if c != LIMIT]))

    def test_an_error_after_the_last_case_is_no_pass(self):
        rows = [summary_eval.Row(f"c{n}", None, 1.0) for n in range(10)]
        self.assertIs(summary_eval.verdict(rows)["passed"], True)
        found = summary_eval.verdict(rows, fault="error-KeyError")
        self.is_(found, "did_not_run", "error-KeyError")
        self.assertIs(found["passed"], False)

    def test_an_empty_answer_does_not_hide_the_limit(self):
        for codes in (
            [None, None, "no_answer", LIMIT],
            [None, "no_answer", LIMIT],
            [None, None, "other_model", LIMIT],
            ["no_answer", LIMIT],  # the second try of the warm-up
        ):
            with self.subTest(codes):
                found = self.ends(*codes)
                self.is_(found, "limit_reached")
                self.assertIs(found["stopped_by_limit"], True)
        # Two of them rule a pass out. The limit is still in the result.
        found = self.ends(None, None, "no_answer", "no_answer", LIMIT)
        self.is_(found, "not_passed")
        self.assertEqual((found["stopped_by_limit"], found["no_answer"]), (True, 2))
        # A rest after our own failed call is no limit.
        self.assertIs(self.ends(None, "http_500", LIMIT)["stopped_by_limit"], False)

    def test_the_pass_rule(self):
        """Written out here once more, so that no word of a stop can turn into a pass."""
        kinds = (None, "not_json", "missed_conflict", "no_answer", "http_500", "late", LIMIT)
        for base in itertools.product(kinds, repeat=3):
            for seconds in (1.0, 30.0, 30.5):
                codes = [*base, *[None] * 7]
                rows = [
                    summary_eval.Row(f"c{n}", c, seconds if n == 4 else 1.0)
                    for n, c in enumerate(codes)
                ]
                if LIMIT in codes:
                    rows = rows[: codes.index(LIMIT) + 1]
                good = (
                    len(rows) == 10
                    and sum(r.refused is None for r in rows) >= 9
                    and "missed_conflict" not in base
                    and seconds <= 30
                )
                found = summary_eval.verdict(rows)
                self.assertEqual((found["passed"], found["result"] == "passed"), (good, good), rows)

    def test_a_pass_that_is_still_possible_has_the_word_of_the_stop(self):
        for codes, result, fault in (
            ([None, (None, 30.0), LIMIT], "limit_reached", None),
            (["not_json", None, LIMIT], "limit_reached", None),
            ([*[None] * 8, "too_few", (LIMIT, 40.0)], "limit_reached", None),
            ([None, "http_500", LIMIT], "did_not_run", "http_500"),
        ):
            with self.subTest(codes):
                self.is_(self.ends(None, *codes), result, fault)

    def test_a_wrong_answer_to_the_warm_up_does_not_count(self):
        for code in ("not_json", "cut", "missed_conflict", "too_many"):
            with self.subTest(code):
                found = self.ends(code, *[None] * 10)
                self.assertEqual((found["result"], found["fault"]), ("passed", None))

    def test_a_429_after_our_failed_call_is_no_limit(self):
        found = self.ends(None, None, "http_500", LIMIT)
        self.assertEqual((found["result"], found["fault"]), ("did_not_run", "http_500"))

    def test_any_other_429_is_the_limit(self):
        for codes in (
            [LIMIT],
            [None, LIMIT],
            [None, None, LIMIT],
            [None, "not_json", LIMIT],
            [None, "http_500", None, LIMIT],
        ):
            with self.subTest(codes):
                found = self.ends(*codes)
                self.assertEqual((found["result"], found["fault"]), ("limit_reached", None))

    def test_one_failed_call_counts_as_before(self):
        self.assertEqual(self.ends(None, "http_500", *[None] * 9)["result"], "passed")
        found = self.ends(None, "http_500", "late", *[None] * 8)
        self.assertEqual((found["result"], found["fault"]), ("not_passed", None))

    def test_the_command_has_its_own_exit_code(self):
        env = {
            "SUMMARY_MODEL": GEMMA,
            "SUMMARY_MODEL_URL": LOCAL.url,
            "SUMMARY_MODEL_KEY": KEY,
        }
        refused = mock.Mock(return_value=model.Outcome(None, "http_404", 0.0))
        with (
            mock.patch.dict("os.environ", env),
            mock.patch.object(model, "GATEWAY", HERE),
            mock.patch.object(model, "choose", refused),
            mock.patch.object(summary_eval, "REST_S", 0),
            mock.patch("builtins.print"),
            mock.patch.object(summary_eval, "blind") as blind,
        ):
            self.assertEqual(summary_eval.main(["--blind", "unused"]), 4)
        blind.assert_not_called()
        self.assertEqual(refused.call_count, 1)


class WholeRun(unittest.TestCase):
    """The whole run in a process of its own, against a server on this machine. No model
    is asked. The address of the gateway is fixed in the code, so the process gets the one
    of the server before it starts. One test starts the real command, with no change."""

    def setUp(self):
        self.asked, self.listed = [], 0
        self.came, self.block = threading.Event(), None
        good, test = answers(), self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, status, data):
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                test.listed += 1
                rows = [{"id": name} for name in summary_run.MODELS]
                self.reply(200, json.dumps({"data": rows}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                name = body["model"]
                test.asked.append(name)
                n = test.asked.count(name)
                test.came.set()
                if test.block:
                    test.block.wait(20)
                text = good[body["messages"][1]["content"]]
                if name == GEMMA:
                    # A model that is not there. Then the gateway rests, with a 429.
                    self.reply(404 if n == 1 else 429, b"{}")
                elif name == SONNET and n > 3:
                    self.reply(429, b"{}")
                else:
                    self.reply(200, envelope("no" if name == QWEN else text, name))

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.handle_error = lambda *_: None  # a caller that a SIGTERM ended
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    @contextmanager
    def process(self, command=None, **env):
        given = {
            **os.environ,
            "PYTHONPATH": str(Path(summary_run.__file__).resolve().parents[1]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "SUMMARY_MODEL_URL": self.url,
            "SUMMARY_MODEL_KEY": KEY,
            "RUN_DAY": "",
            **env,
        }
        here = ("http", "127.0.0.1", int(self.url.rsplit(":", 1)[1]))
        code = (
            "import sys; from ski_planner import summary_model, summary_run; "
            f"summary_model.GATEWAY = {here!r}; sys.exit(summary_run.main())"
        )
        command = command or [sys.executable, "-c", code]
        with subprocess.Popen(
            command, env=given, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        ) as proc:
            try:
                yield proc
            finally:
                proc.kill()

    def lines(self, proc):
        out = []
        for line in proc.stdout:
            out.append(line.rstrip("\n"))
            if line.startswith("summary-test result="):
                break
        return out

    def ends_at_once(self, proc, code):
        with self.assertRaises(subprocess.TimeoutExpired, msg="it did not stay up"):
            proc.wait(timeout=1)
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=5), code)

    def test_the_log_and_the_end(self):
        with self.process() as proc:
            out = self.lines(proc)
            self.ends_at_once(proc, 1)
            self.assertEqual(proc.stdout.read(), "")  # the last line is the last
        self.assertEqual(
            {name: self.asked.count(name) for name in summary_run.MODELS},
            {GEMMA: 1, LLAMA: 11, QWEN: 11, SONNET: 4},
        )
        self.assertEqual(
            out[-1],
            f"summary-test result={GEMMA}=did-not-run {LLAMA}=passed {QWEN}=not-passed"
            f" {SONNET}=limit-reached",
        )
        # Each line alone is short and says what it is.
        kinds = [re.match(r"summary-test (case |text |key |model=|result=)", o) for o in out]
        self.assertTrue(all(kinds), out)
        self.assertLess(max(map(len, out)), 300)
        order = ["case ", "text ", "key ", "model=", "result="]
        at = [order.index(k[1]) for k in kinds]
        self.assertEqual(at, sorted(at))

        def part(word):
            return [o for o in out if o.startswith("summary-test " + word)]

        self.assertEqual(len(part("case ")), 10 + 10 + 3)
        first = next(iter(CASES))
        self.assertRegex(
            part("case ")[0], rf"^summary-test case model={LLAMA} case={first} accepted seconds="
        )
        self.assertIn(f"model={QWEN} case={first} refused=not_json ", "\n".join(part("case ")))
        self.assertIn(f"model={SONNET} case=", part("case ")[-1])
        self.assertIn(f" refused={LIMIT} ", part("case ")[-1])
        results = part("model=")
        self.assertIn(f"{GEMMA} did-not-run reason=model-not-found(http_404) cases=0", results[0])
        self.assertIn(f"{LLAMA} passed cases=10 accepted=10 missed-conflicts=0", results[1])
        self.assertIn(f"{SONNET} limit-reached cases=3 accepted=2", results[3])

    def test_the_texts_are_neutral_and_the_key_comes_later(self):
        with self.process() as proc:
            out = self.lines(proc)
        texts = "\n".join(o for o in out if o.startswith("summary-test text "))
        keys = [o for o in out if o.startswith("summary-test key ")]
        for name in (*summary_run.MODELS, "model="):
            self.assertNotIn(name, texts)
        self.assertNotRegex(texts, r"\brules?\b")
        # Only a model with a measure is in the key.
        self.assertEqual([k.split()[2] for k in keys], [f"case={c}" for c in CASES])
        for line in keys:
            made, none = line.split(" ", 3)[3].split(" no-accepted-answer=")
            self.assertEqual(sorted(re.findall(r"[=+]([^ =+]+)", made)), sorted(["rules", LLAMA]))
            self.assertEqual(none, QWEN)

    def test_it_says_no_key_and_no_address(self):
        with self.process() as proc:
            out = "\n".join(self.lines(proc))
        for word in (KEY, "Bearer", "127.0.0.1", "http://"):
            self.assertNotIn(word, out)

    def test_the_real_command_asks_no_other_address(self):
        command = [sys.executable, "-m", "ski_planner.summary_run"]
        with self.process(command) as proc:
            # All of its output, so an address in an error would be seen.
            self.assertEqual(self.lines(proc), ["summary-test result=failed reason=settings"])
            self.ends_at_once(proc, 1)
            self.assertEqual(proc.stdout.read(), "")
        self.assertEqual((self.listed, self.asked), (0, []))

    def test_an_error_stays_up_too(self):
        for env, why in (
            ({"RUN_DAY": "2001-01-01"}, "other-day"),
            ({"SUMMARY_MODEL_KEY": ""}, "settings"),
        ):
            with self.subTest(why), self.process(**env) as proc:
                self.assertEqual(self.lines(proc), [f"summary-test result=failed reason={why}"])
                self.ends_at_once(proc, 1)
        self.assertEqual(self.asked, [])

    def test_a_sigterm_in_the_run_ends_it_at_once(self):
        self.block = threading.Event()
        self.addCleanup(self.block.set)
        with self.process() as proc:
            self.assertTrue(self.came.wait(20))
            proc.send_signal(signal.SIGTERM)
            self.assertEqual(proc.wait(timeout=5), 128 + signal.SIGTERM)


class Blind(unittest.TestCase):
    """All four models have good answers, and all of them differ when the case allows it."""

    def setUp(self):
        self.made, self.same = {}, {}
        for name in CASES:
            world, text = good_answer(name)
            items = itertools.permutations(json.loads(text)["items"])
            for who, order in zip(summary_run.MODELS, itertools.cycle(items), strict=False):
                body = envelope(json.dumps({"items": order}))
                got = model.choose(world, LOCAL, lambda s, b, body=body: body)
                self.assertIsNone(got.refused)
                self.made[name, who] = got
            self.same[name] = world.facts

    def text_of(self, case, who):
        choose = None if who == "rules" else lambda _: self.made[case, who]
        found = summary_eval.results(CASES[case]), summary_eval.DAY, summary_eval.NOW
        return [i["text"] for i in summary.for_day(*found, choose=choose)["items"]]

    def log(self):
        def choose(world, s):
            got = self.made[next(c for c, f in self.same.items() if f == world.facts), s.model]
            if isinstance(got, Exception):
                raise got
            return got

        said = []
        env = {"SUMMARY_MODEL_URL": LOCAL.url, "SUMMARY_MODEL_KEY": KEY, "RUN_DAY": ""}
        names = set(summary_run.MODELS)
        with (
            mock.patch.dict("os.environ", env),
            mock.patch.object(model, "GATEWAY", HERE),
            mock.patch.object(summary_run, "names_of_the_key", return_value=names),
            mock.patch.object(model, "choose", choose),
            mock.patch.object(summary_run, "say", said.append),
        ):
            self.assertEqual(summary_run.run(), 0)
        return said

    def blocks(self, said):
        """The text of each letter, in the order of the log."""
        out = {}
        for line in said:
            if found := re.match(r"text (model=\S+ )?case=(\S+) ([A-Z])\d+: (.*)", line):
                who, case, letter, sentence = found.groups()
                out.setdefault(case, {}).setdefault((who, letter), []).append(sentence)
        return out

    def test_no_text_comes_again_and_each_maker_is_in_the_key_once(self):
        said = self.log()
        blocks = self.blocks(said)
        self.assertEqual(list(blocks), list(CASES))
        for case, found in blocks.items():
            with self.subTest(case):
                texts = list(found.values())
                again = [x for x in texts if texts.count(x) > 1]
                self.assertEqual(again, [], "a text that repeats tells who made it")
                self.assertEqual([a for _, a in found], list("ABCDE"[: len(found)]))
                line = next(s for s in said if s.startswith(f"key case={case} "))
                key = dict(part.split("=") for part in line.split()[2:])
                makers = [w for who in key.values() for w in who.split("+")]
                self.assertEqual(sorted(makers), sorted(["rules", *summary_run.MODELS]))
                for letter, who in key.items():
                    for w in who.split("+"):
                        self.assertEqual(found[None, letter], self.text_of(case, w))
        # Most cases have a text for each maker, so this test sees four models.
        self.assertGreaterEqual(sum(len(f) == 5 for f in blocks.values()), 6)

    def test_the_order_is_new_in_each_run_and_in_each_case(self):
        one, two = (self.blocks(self.log()) for _ in range(2))
        self.assertNotEqual(
            [list(f.values()) for f in one.values()], [list(f.values()) for f in two.values()]
        )
        for who in ("rules", *summary_run.MODELS):
            at = {list(f.values()).index(self.text_of(c, who)) for c, f in one.items()}
            self.assertGreater(len(at), 1, f"{who} has the same letter in each case")

    def test_the_key_alone_says_who_has_no_accepted_answer(self):
        bad = model.Outcome(None, "not_json", 1.0)
        one, two, nobody, *rest = CASES
        self.made[one, GEMMA] = bad
        self.made[two, GEMMA] = self.made[two, SONNET] = bad
        for who in summary_run.MODELS:
            self.made[nobody, who] = bad
        said = self.log()
        keys = {s.split()[1][5:]: s.split()[2:] for s in said if s.startswith("key ")}
        self.assertEqual(list(keys), list(CASES))
        none = {c: [p for p in parts if p.startswith("no-acc")] for c, parts in keys.items()}
        self.assertEqual(none[one], [f"no-accepted-answer={GEMMA}"])
        self.assertEqual(none[two], [f"no-accepted-answer={GEMMA}+{SONNET}"])
        # No text at all, so there is no letter, and the key still has the case.
        self.assertEqual(keys[nobody], ["no-accepted-answer=" + "+".join(summary_run.MODELS)])
        self.assertEqual([none[c] for c in rest], [[]] * len(rest))
        # In each case each model is there once: with a letter, or with no accepted answer.
        for case, parts in keys.items():
            who = [w for p in parts for w in p.split("=")[1].split("+") if w != "rules"]
            self.assertEqual(sorted(who), sorted(summary_run.MODELS), case)
        texts = "\n".join(s for s in said if s.startswith("text "))
        for word in (*summary_run.MODELS, nobody, "accepted"):
            self.assertNotIn(word, texts)

    def test_the_key_has_the_cases_that_a_limit_left_out(self):
        one, two, three, *never = CASES
        for case, code in ((one, "not_json"), (two, "not_json"), (three, LIMIT)):
            self.made[case, GEMMA] = model.Outcome(None, code, 1.0)
        said = self.log()
        line = next(s for s in said if s.startswith(f"model={GEMMA} "))
        self.assertIn(" not-passed cases=3 ", line)
        self.assertTrue(line.endswith(" stopped-by=limit"), line)
        keys = {s.split()[1][5:]: s.split()[2:] for s in said if s.startswith("key ")}
        self.assertEqual(len(never), 7)
        for case in CASES:  # asked or not, it has no accepted answer there
            self.assertIn(f"no-accepted-answer={GEMMA}", keys[case], case)

    def test_a_model_whose_answers_are_lost_is_not_in_the_key(self):
        one, two, three, *_ = CASES
        self.made[one, LLAMA] = self.made[two, LLAMA] = model.Outcome(None, "not_json", 1.0)
        self.made[three, LLAMA] = RuntimeError(KEY)
        said = self.log()
        self.assertIn(f"{LLAMA}=not-passed", said[-1])
        keys = [s for s in said if s.startswith("key ")]
        self.assertEqual(len(keys), len(CASES))
        self.assertNotIn(LLAMA, "\n".join(keys))

    def test_a_fault_in_the_texts_of_one_case_keeps_the_rest(self):
        real, bad = summary_eval.texts, list(CASES)[3]

        def texts(case, by, order):
            if case["id"] == bad:
                raise RuntimeError(KEY)
            return real(case, by, order)

        with mock.patch.object(summary_eval, "texts", texts):
            said = self.log()
        left = [c for c in CASES if c != bad]
        self.assertIn(f"text case={bad} failed=RuntimeError", said)
        self.assertEqual(list(self.blocks(said)), left)
        keys = [s.split()[1] for s in said if s.startswith("key ")]
        self.assertEqual(keys, [f"case={c}" for c in CASES])
        # The fault came in no text of its own, so nobody is named.
        self.assertIn(f"key case={bad} failed-by=unknown(RuntimeError)", said)
        self.assertEqual(sum(s.startswith("model=") for s in said), len(summary_run.MODELS))
        self.assertTrue(said[-1].startswith("result="))
        self.assertNotIn(KEY, "\n".join(said))

    def test_the_key_says_whose_text_could_not_be_made(self):
        broken = model.Outcome([object()], None, 1.0)  # an answer that the code can not write
        one, two, rules, *rest = CASES
        self.made[one, LLAMA] = self.made[two, LLAMA] = self.made[two, SONNET] = broken
        real = summary.for_day

        def for_day(data, *args, **kwargs):
            if not kwargs.get("choose") and data == summary_eval.results(CASES[rules]):
                raise ValueError(KEY)
            return real(data, *args, **kwargs)

        with mock.patch.object(summary, "for_day", for_day):
            said = self.log()
        kind = "AttributeError"
        for case, found in (
            (one, f"{LLAMA}({kind})"),
            (two, f"{LLAMA}({kind})+{SONNET}({kind})"),
            (rules, "rules(ValueError)"),
        ):
            self.assertIn(f"key case={case} failed-by={found}", said)
        # No other model has a text in such a case, and the line there names nobody.
        self.assertEqual(list(self.blocks(said)), rest)
        failed = [s for s in said if s.startswith("text ") and "failed=" in s]
        kinds = ((one, kind), (two, kind), (rules, "ValueError"))
        self.assertEqual(failed, [f"text case={c} failed={k}" for c, k in kinds])
        self.assertNotIn(KEY, "\n".join(said))

    def test_the_key_comes_after_all_texts(self):
        kinds = [line.split()[0] for line in self.log()]
        self.assertLess(
            max(n for n, k in enumerate(kinds) if k == "text"), kinds.index("key"), kinds
        )


class Ends(unittest.TestCase):
    def setUp(self):
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        self.said = []
        for patch in (
            mock.patch.object(summary_run, "say", self.said.append),
            mock.patch.object(model, "GATEWAY", HERE),
            mock.patch.dict(
                "os.environ",
                {"SUMMARY_MODEL_URL": LOCAL.url, "SUMMARY_MODEL_KEY": KEY, "RUN_DAY": ""},
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_stays_up_for_each_end(self):
        for how in ({"return_value": 0}, {"return_value": 1}, {"side_effect": ValueError(KEY)}):
            with (
                self.subTest(how),
                mock.patch.object(summary_run, "run", **how),
                mock.patch.object(summary_run, "hold") as hold,
            ):
                self.assertEqual(summary_run.main(), how.get("return_value", 1))
                hold.assert_called_once_with()
        self.assertEqual(self.said, ["result=failed reason=error-ValueError"])
        waits = []
        summary_run.hold(waits.append)
        self.assertEqual(waits, [1800])

    def test_another_list_of_names_asks_nothing(self):
        names = {*summary_run.MODELS, "another-model"}
        with (
            mock.patch.object(summary_run, "names_of_the_key", return_value=names),
            mock.patch.object(model, "choose", side_effect=AssertionError),
        ):
            self.assertEqual(summary_run.run(), 1)
        self.assertEqual(self.said, ["result=failed reason=other-models count=5"])

    def test_no_key_ends_after_five_minutes(self):
        now = iter(range(0, 10_000, 100))
        with mock.patch.object(summary_run, "names_of_the_key", side_effect=OSError(LOCAL.url)):
            found = summary_run.wait_for_the_key(LOCAL, lambda: next(now), lambda _: None)
        self.assertIsNone(found)
        self.assertEqual(self.said[-1], "result=failed reason=no-key last=OSError")
        self.assertEqual(len(self.said), 3)

    def all_models(self, *codes):
        """The exit code and the last line, when the calls of each model end like this."""
        calls = {name: iter(codes) for name in summary_run.MODELS}

        def choose(world, s):
            got = next(calls[s.model])
            if isinstance(got, Exception):
                raise got
            return model.Outcome(None, got, 1.0)

        names = set(summary_run.MODELS)
        with (
            mock.patch.object(summary_run, "names_of_the_key", return_value=names),
            mock.patch.object(model, "choose", choose),
            mock.patch.object(summary_eval, "REST_S", 0),
        ):
            code = summary_run.run()
        return code, {part.rsplit("=", 1)[1] for part in self.said[-1].split()}

    def test_the_exit_code(self):
        for codes, expect in (
            ([LIMIT], (0, {"limit-reached"})),
            (["not_json", "not_json", LIMIT], (0, {"limit-reached"})),
            (["not_json"] * 11, (0, {"not-passed"})),
            (["http_404"], (1, {"did-not-run"})),
            (["late", "late"], (1, {"could-not-answer"})),
            # An empty answer and then the limit: the limit.
            (["not_json", "no_answer", LIMIT], (0, {"limit-reached"})),
            # It never answered a case, so nobody saw a wrong answer.
            (["not_json", "http_500", "http_500", LIMIT], (1, {"did-not-run"})),
            (["not_json", *["http_500"] * 10], (1, {"did-not-run"})),
            (["not_json", *["no_answer"] * 10], (1, {"could-not-answer"})),
        ):
            with self.subTest(codes):
                self.assertEqual(self.all_models(*codes), expect)

    def test_the_last_line_says_not_passed_when_a_pass_was_ruled_out(self):
        for stop in ([LIMIT], ["no_answer", LIMIT], [RuntimeError(KEY)]):
            with self.subTest(stop):
                found = self.all_models("not_json", "missed_conflict", *stop)
                self.assertEqual(found, (0, {"not-passed"}))
                self.assertIn(" not-passed cases=", self.said[-2])
                self.assertIn(" missed-conflicts=1 ", self.said[-2])

    def test_the_line_of_a_model_says_what_the_word_can_not(self):
        self.all_models("late", "not_json", *["not_json"] * 2, "no_answer", LIMIT)
        for line in self.said[-5:-1]:
            self.assertIn(" not-passed cases=4 accepted=0 missed-conflicts=0 no-answer=1 ", line)
            self.assertTrue(
                line.endswith(" warm-up-tries=2 first-warm-up=late stopped-by=limit"), line
            )
        self.all_models(*["not_json"] * 11)
        self.assertIn(" no-answer=0 ", self.said[-2])
        self.assertTrue(self.said[-2].endswith(" warm-up-tries=1"), self.said[-2])

    def test_an_error_of_our_own_is_in_the_line_of_the_model(self):
        for codes, word in (
            (["http_500", "http_500"], "did-not-run reason=http_500"),
            (["not_json", "missed_conflict"], "not-passed"),
            ([], "did-not-run reason=error-RuntimeError"),
        ):
            with self.subTest(codes):
                self.all_models("not_json", *codes, RuntimeError(KEY))
                for line in self.said[-5:-1]:
                    self.assertIn(f" {word} cases={len(codes)} ", line)
                    self.assertTrue(line.endswith(" program-error=RuntimeError"), line)
        self.all_models(*["not_json"] * 11)
        self.assertNotIn("program-error", self.said[-2])
        self.assertNotIn(KEY, "\n".join(self.said))

    def test_the_list_of_names_goes_to_no_other_address(self):
        other = model.Settings(GEMMA, "http://127.0.0.1:2", KEY)
        with mock.patch("http.client.HTTPConnection") as connection:
            with self.assertRaises(model.Refused) as caught:
                summary_run.names_of_the_key(other)
        self.assertEqual(str(caught.exception), "other_address")
        connection.assert_not_called()

    def test_an_error_in_one_model_keeps_the_others(self):
        real = summary_eval.run

        def run(s, seen):
            if s.model == LLAMA:
                raise RuntimeError(KEY)
            return real(s, seen)

        good = mock.Mock(return_value=model.Outcome(None, "not_json", 1.0))
        names = mock.patch.object(
            summary_run, "names_of_the_key", return_value=set(summary_run.MODELS)
        )
        with (
            names,
            mock.patch.object(summary_eval, "run", run),
            mock.patch.object(model, "choose", good),
        ):
            self.assertEqual(summary_run.run(), 1)
        self.assertEqual(
            self.said[-1],
            f"result={GEMMA}=not-passed {LLAMA}=did-not-run {QWEN}=not-passed {SONNET}=not-passed",
        )
        self.assertNotIn(KEY, "\n".join(self.said))
        self.assertIn("reason=error-RuntimeError", "\n".join(self.said))


if __name__ == "__main__":
    unittest.main()
