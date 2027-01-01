"""The run of all models: what counts as measured, the lines of the log, and the end."""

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

from ski_planner import summary_eval, summary_run
from ski_planner import summary_model as model

LIMIT = model.LIMIT_REACHED
GEMMA, LLAMA, QWEN = model.LOCAL_MODELS
(SONNET,) = model.HOSTED_MODELS
KEY = "test-value-of-the-key"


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
        """One model whose calls end with these codes, the warm-up first."""
        left, rows = iter(codes), []

        def choose(world, s):
            return model.Outcome([], next(left), 1.0)

        with mock.patch.object(model, "choose", choose):
            found, _ = summary_eval.run(LOCAL, rows.append)
        self.assertEqual(list(left), [], "a request was not made")
        self.assertEqual(len(rows), len(codes) - 1)
        return found

    def test_a_failed_warm_up_asks_nothing_more(self):
        for code in ("http_404", "http_500", "http_503", "late", "no_answer", "other_model"):
            with self.subTest(code):
                found = self.ends(code)
                self.assertEqual((found["result"], found["fault"]), ("did_not_run", code))
                self.assertEqual((found["cases"], found["passed"]), (0, False))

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
            mock.patch.object(model, "choose", refused),
            mock.patch("builtins.print"),
            mock.patch.object(summary_eval, "blind") as blind,
        ):
            self.assertEqual(summary_eval.main(["--blind", "unused"]), 4)
        blind.assert_not_called()


class WholeRun(unittest.TestCase):
    """The real command against a server on this machine. No model is asked."""

    def setUp(self):
        self.asked = []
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
    def process(self, **env):
        given = {
            **os.environ,
            "PYTHONPATH": str(Path(summary_run.__file__).resolve().parents[1]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "SUMMARY_MODEL_URL": self.url,
            "SUMMARY_MODEL_KEY": KEY,
            "RUN_DAY": "",
            **env,
        }
        command = [sys.executable, "-m", "ski_planner.summary_run"]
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

    def test_the_texts_do_not_tell_which_is_the_model(self):
        with self.process() as proc:
            out = self.lines(proc)
        texts = [o for o in out if o.startswith("summary-test text ")]
        keys = [o for o in out if o.startswith("summary-test key ")]
        for case in CASES:
            for letter in "AB":
                start = f"summary-test text model={LLAMA} case={case} {letter}1: "
                self.assertEqual(sum(o.startswith(start) for o in texts), 1)
        said = "\n".join(texts)
        self.assertNotIn("by-the-model", said)
        self.assertNotRegex(said, r"\brules?\b")
        # Only a model with a measure has texts, and a key of its own.
        self.assertEqual({o.split()[2] for o in texts}, {f"model={LLAMA}"})
        self.assertEqual(len(keys), 1)
        pairs = dict(p.split(":") for p in keys[0].split("by-the-model=")[1].split(","))
        self.assertEqual(set(pairs), set(CASES))
        self.assertEqual(set(pairs.values()), {"A", "B"})
        for letter in "AB":
            case = next(c for c, by in pairs.items() if by == letter)
            outcome = {
                case: model.choose(
                    summary_eval.world(CASES[case]),
                    LOCAL,
                    lambda s, b, case=case: envelope(good_answer(case)[1]),
                )
            }
            made = {who: (x, s) for _, x, who, s in summary_eval.pairs([CASES[case]], outcome)}
            self.assertEqual(made["model"][0], letter)
            got = [o.split(": ", 1)[1] for o in texts if f"case={case} {letter}" in o]
            self.assertEqual(got, made["model"][1])

    def test_it_says_no_key_and_no_address(self):
        with self.process() as proc:
            out = "\n".join(self.lines(proc))
        for word in (KEY, "Bearer", "127.0.0.1", "http://"):
            self.assertNotIn(word, out)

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


class Ends(unittest.TestCase):
    def setUp(self):
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        self.said = []
        for patch in (
            mock.patch.object(summary_run, "say", self.said.append),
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
