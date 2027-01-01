"""Measure each model of the summary in one run, and keep the result in reach.

    python3 -m ski_planner.summary_run

is for a Job whose log is gone soon after its end. It waits until the gateway knows the
key, checks that the key lists the models of summary_model.py and nothing else, and runs
the test of summary_eval.py for each model, the local ones first. Each line is short and
starts with "summary-test" and one word, so a reader can take one part at a time:

    case    one case of one model: accepted, or the reason. It comes at once
    text    one sentence of the blind reading, with A or B
    key     which letter is the model. Read it after the blind reading
    model=  the result of one model
    result= the last line: one word for each model

After the last line the process stays up for 30 minutes, whatever the result is. A
SIGTERM ends it at once. The exit code is 0 when each model was measured or the limit
was reached, and 1 when a model did not run.

With RUN_DAY set (UTC, as 2027-01-31), a run on any other day asks nothing.
"""

import http.client
import json
import os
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
    def seen(row: summary_eval.Row) -> None:
        how = "accepted" if row.refused is None else f"refused={reason(row.refused)}"
        say(f"case model={s.model} case={row.case} {how} seconds={row.seconds:.1f}")

    try:
        return summary_eval.run(s, seen)
    except Exception as e:
        # A fault in one model must not take the result of the others with it.
        found = summary_eval.verdict([], fault=f"error-{type(e).__name__}")
        return {"model": s.model, "warm_up_seconds": 0.0, **found}, {}


def readings(found: dict, outcomes: dict) -> list[str]:
    """Says the texts of one model, and gives back its key as case:letter."""
    if found["result"] not in ("passed", "not_passed"):
        return []
    key = []
    for case, letter, who, sentences in summary_eval.pairs(summary_eval.load(), outcomes):
        if who == "model":
            key.append(f"{case}:{letter}")
        for n, sentence in enumerate(sentences, 1):
            say(f"text model={found['model']} case={case} {letter}{n}: {sentence}")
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
    keys = {}
    for found, outcomes in done:
        try:
            keys[found["model"]] = readings(found, outcomes)
        except Exception as e:
            say(f"text model={found['model']} failed={type(e).__name__}")
    for name, key in keys.items():
        if key:
            say(f"key model={name} by-the-model={','.join(key)}")
    words = {found["model"]: found["result"].replace("_", "-") for found, _ in done}
    for found, _ in done:
        why = f" reason={reason(found['fault'])}" if found["fault"] else ""
        say(
            f"model={found['model']} {words[found['model']]}{why} cases={found['cases']}"
            f" accepted={found['accepted']} missed-conflicts={found['missed_conflicts']}"
            f" slowest={found['slowest_seconds']} warm-up={found['warm_up_seconds']}"
        )
    say("result=" + " ".join(f"{name}={word}" for name, word in words.items()))
    return 1 if "did-not-run" in words.values() else 0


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
