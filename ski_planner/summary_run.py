"""Measure each model of the summary in one run, and keep the result in reach.

    python3 -m ski_planner.summary_run

is for a Job whose log is gone soon after its end. It waits until the gateway knows the
key, checks that the key lists the models of summary_model.py and nothing else, and runs
the test of summary_eval.py for each model, the local ones first. Each line is short and
starts with "summary-test" and one word, so a reader can take one part at a time:

    case    one case of one model: accepted, or the reason. It comes at once
    text    one sentence of the blind reading, with a letter and no name of a model
    key     who made which letter, and which model has no accepted answer in that case, or
            whose text could not be made. Read it after the blind reading
    model=  the result of one model
    result= the last line: one word for each model

The case lines name the models, so a blind reader takes the text lines first.

After the last line the process stays up for 30 minutes, whatever the result is. A
SIGTERM ends it at once. The exit code is 0 when each model was measured or the limit
was reached, and 1 when a model did not run or could not answer.

With RUN_DAY set (UTC, as 2027-01-31), a run on any other day asks nothing.
"""

import http.client
import json
import os
import random
import signal
import sys
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

from . import summary_eval
from . import summary_model as model
from .config import ConfigError

MODELS = (*model.LOCAL_MODELS, *model.HOSTED_MODELS)
HOLD_S = 30 * 60
WAIT_S = 5 * 60
STEP_S = 30
# A name for the codes that a reader should not have to look up.
NAMES = {"http_401": "key-refused", "http_403": "key-refused", "http_404": "model-not-found"}


def say(text: str) -> None:
    print("summary-test " + text, flush=True)


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def reason(code: str) -> str:
    return f"{NAMES[code]}({code})" if code in NAMES else code


def names_of_the_key(s: model.Settings) -> set[str]:
    """One request. It follows no redirect, so the key goes to one host only."""
    model.only_the_gateway(s)
    parts = urlsplit(s.url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=20)
    try:
        connection.request(
            "GET", parts.path + "/v1/models", headers={"Authorization": "Bearer " + s.key}
        )
        with connection.getresponse() as answer:
            if answer.status != 200:
                raise model.Refused(f"http_{answer.status}")
            return {row["id"] for row in json.loads(answer.read(model.MAX_ANSWER_BYTES))["data"]}
    finally:
        connection.close()


def wait_for_the_key(s: model.Settings, clock=time.monotonic, sleep=time.sleep) -> set[str] | None:
    """The gateway makes the key after its own restart, so a refusal is normal at first."""
    end = clock() + WAIT_S
    while True:
        try:
            return names_of_the_key(s)
        except model.Refused as e:
            why = str(e)
        except (OSError, http.client.HTTPException, ValueError, LookupError, TypeError) as e:
            why = type(e).__name__  # its text can hold the address
        if clock() >= end:
            say(f"result=failed reason=no-key last={why}")
            return None
        say(f"waiting last={why}")
        sleep(STEP_S)


def one(s: model.Settings) -> tuple[dict, dict]:
    rows = []

    def seen(row: summary_eval.Row) -> None:
        rows.append(row)
        how = "accepted" if row.refused is None else f"refused={reason(row.refused)}"
        say(f"case model={s.model} case={row.case} {how} seconds={row.seconds:.1f}")

    try:
        return summary_eval.run(s, seen)
    except Exception as e:
        # A fault in one model must not take the result of the others with it.
        found = summary_eval.verdict(rows, fault=f"error-{type(e).__name__}")
        found["program_error"] = type(e).__name__  # the word can be about the cases before it
        warm = {"warm_up_seconds": 0.0, "warm_up_tries": 0, "warm_up_first_fault": None}
        return {"model": s.model, **warm, **found}, {}


def readings(done: list[tuple[dict, dict]]) -> list[str]:
    """Says the texts of each case, and gives back the key as one line for each case."""
    # An error in the program loses the answers of a model, so it has no part in the reading.
    measured = ("passed", "not_passed")
    by = {f["model"]: out for f, out in done if out and f["result"] in measured}
    order, key = random.SystemRandom(), []
    for case in summary_eval.load():
        name = case["id"]
        try:
            made = summary_eval.texts(case, by, order)
        except Exception as e:
            # The name of a model is for the key only.
            faults = summary_eval.whose(e)
            say(f"text case={name} failed={next(iter(faults.values()))}")
            by_whom = "+".join(f"{who}({kind})" for who, kind in faults.items())
            key.append(f"case={name} failed-by={by_whom}")
            continue
        for letter, _, sentences in made:
            for n, sentence in enumerate(sentences, 1):
                say(f"text case={name} {letter}{n}: {sentence}")
        parts = [f"{a}={'+'.join(who)}" for a, who, _ in made]
        # Only here: a text line must not say that a text is missing, or whose.
        none = [who for who, out in by.items() if name not in out or out[name].refused]
        if none:
            parts.append("no-accepted-answer=" + "+".join(none))
        if parts:
            key.append(" ".join([f"case={name}", *parts]))
    return key


def run() -> int:
    day = os.environ.get("RUN_DAY", "")
    if day and day != today():
        say("result=failed reason=other-day")
        return 1
    try:
        settings = [model.settings({**os.environ, "SUMMARY_MODEL": name}) for name in MODELS]
    except ConfigError:
        say("result=failed reason=settings")
        return 1
    names = wait_for_the_key(settings[0])
    if names is None:
        return 1
    if names != set(MODELS):
        # Never the names: any other list means a wrong key, so nothing is asked.
        say(f"result=failed reason=other-models count={len(names)}")
        return 1
    done = [one(s) for s in settings]
    for line in readings(done):
        say(f"key {line}")
    words = {found["model"]: found["result"].replace("_", "-") for found, _ in done}
    for found, _ in done:
        why = f" reason={reason(found['fault'])}" if found["fault"] else ""
        end = ""
        if found["warm_up_first_fault"]:
            end += f" first-warm-up={reason(found['warm_up_first_fault'])}"
        if found["stopped_by_limit"]:
            end += " stopped-by=limit"
        if "program_error" in found:
            end += f" program-error={found['program_error']}"
        say(
            f"model={found['model']} {words[found['model']]}{why} cases={found['cases']}"
            f" accepted={found['accepted']} missed-conflicts={found['missed_conflicts']}"
            f" no-answer={found['no_answer']} slowest={found['slowest_seconds']}"
            f" warm-up={found['warm_up_seconds']} warm-up-tries={found['warm_up_tries']}{end}"
        )
    say("result=" + " ".join(f"{name}={word}" for name, word in words.items()))
    return 1 if {"did-not-run", "could-not-answer"} & set(words.values()) else 0


def stop(*_) -> None:
    raise SystemExit(128 + signal.SIGTERM)


def hold(sleep=time.sleep) -> None:
    try:
        sleep(HOLD_S)
    except SystemExit:
        pass  # the run is over, so its own exit code stays


def main() -> int:
    # The first process of a container gets no SIGTERM without a handler of its own.
    signal.signal(signal.SIGTERM, stop)
    try:
        code = run()
    except Exception as e:
        say(f"result=failed reason=error-{type(e).__name__}")  # its text can hold the address
        code = 1
    hold()
    return code


if __name__ == "__main__":
    sys.exit(main())
