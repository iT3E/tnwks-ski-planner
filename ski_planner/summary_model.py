"""The model step of the summary: OFF unless the settings name a model.

The model gets facts with short IDs and returns kinds and IDs. It writes no word
that a person reads. This module checks each answer, and the first fault refuses
all of it. The fixed rules then stand. Design Doc, sections 4.1.6 and 5.4.

What the model gets: numbers of forecasts, stations and reports. What it never
gets: a name or the ID of a place, a link, a day, a person, an area, a drive, and
anything from an avalanche center. The request is the same with and without ratings, so
it does not tell that there are any.
"""

import http.client
import json
import os
import queue
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import urlsplit

from .config import ConfigError
from .summary_facts import MISSING, VOTE, Fact, is_avalanche
from .summary_rules import (
    KINDS,
    MAX_ITEMS,
    Item,
    World,
    conflicts,
    danger,
    fits,
    offers,
    required,
    select,
)

# The names of the gateway. A name that is in neither list is refused at the start,
# before any request. The local ones run on our own machine.
LOCAL_MODELS = ("gemma3:12b", "llama3.1:8b", "qwen3:8b")
# The one hosted name. It is here only while the app has one user: take it out
# before a second person uses the app.
HOSTED_MODELS = ("claude-sonnet-bridge-infra",)

# The one address that gets the key and the facts: scheme, host and port. It is fixed
# here on purpose, and no setting widens it. A new address needs a change of this line.
GATEWAY = ("http", "10.10.91.142", 4000)

TIME_LIMIT_S = 30.0  # the exit check of phase 7
MAX_ANSWER_BYTES = 64 * 1024
MAX_TEXT = 4000
MAX_TOKENS = 700
MAX_FACTS = 30
LEAST_ITEMS = 3
# The code of an answer 429: no measure of the model, so nobody asks again.
LIMIT_REACHED = "http_429"

MODEL_KINDS = tuple(name for name, kind in KINDS.items() if kind.model)


class Refused(Exception):
    """The text is a short code. It never repeats what the model sent."""


@dataclass(frozen=True)
class Settings:
    model: str
    url: str
    key: str = field(repr=False)
    seconds: float = TIME_LIMIT_S


def gateway_url() -> str:
    scheme, host, port = GATEWAY
    return f"{scheme}://{host}:{port}"


def only_the_gateway(s: Settings) -> None:
    """Right before each request with the key. So Settings made by hand, and not by
    settings(), can not send it to another address. The error does not repeat it."""
    if s.url != gateway_url():
        raise Refused("other_address")


def _gateway(url: str) -> str:
    """The address of the gateway, built from GATEWAY and never from the setting. Any
    other address is refused by its parsed parts. The error does not repeat it."""
    try:
        parts = urlsplit(url)
        found = (parts.scheme, parts.hostname, parts.port)
    except ValueError:  # its text can hold the address
        found = None
    if (
        found != GATEWAY
        or "@" in parts.netloc
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ConfigError("SUMMARY_MODEL_URL is not the address of the gateway")
    return gateway_url()


def settings(env: Mapping[str, str] = os.environ) -> Settings | None:
    """None: the step is off. To take the model away, remove SUMMARY_MODEL."""
    model = (env.get("SUMMARY_MODEL") or "").strip()
    if not model:
        return None
    if model not in LOCAL_MODELS + HOSTED_MODELS:
        raise ConfigError("SUMMARY_MODEL is not a model that the app may ask")
    url = _gateway((env.get("SUMMARY_MODEL_URL") or "").strip())
    key = (env.get("SUMMARY_MODEL_KEY") or "").strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ConfigError("SUMMARY_MODEL_KEY is not set")
    try:
        seconds = float(env.get("SUMMARY_MODEL_SECONDS") or TIME_LIMIT_S)
    except ValueError:
        raise ConfigError("SUMMARY_MODEL_SECONDS is not a number") from None
    if not 1 <= seconds <= 120:
        raise ConfigError("SUMMARY_MODEL_SECONDS is not from 1 to 120")
    return Settings(model, url, key, seconds)


# --- the input ------------------------------------------------------------------


@dataclass(frozen=True)
class Question:
    body: dict  # what the model reads
    ids: Mapping[str, str]  # short ID to the ID of the fact


def _without_ratings(world: World) -> World:
    """What the question and the check see, so that neither can depend on a rating."""
    return World([f for f in world.facts if not is_avalanche(f)], world.day)


def _shown(world: World) -> list[tuple[Fact, set[str]]]:
    """The facts that fit at least one kind, with these kinds. Conflicts first. The
    world has no avalanche fact here, and an ID that it does not know is left out."""
    kinds: dict[str, set[str]] = {}
    items = [*conflicts(world)[:MAX_ITEMS], *required(world)]
    items += [item for found in offers(world).values() for item in found[:MAX_ITEMS]]
    for item in items:
        for i in item.ids:
            kinds.setdefault(i, set()).add(item.kind)
    found = [(world.by_id[i], k) for i, k in kinds.items() if i in world.by_id]
    return [(f, k) for f, k in found if f.kind != VOTE][:MAX_FACTS]


def question(world: World) -> Question:
    """Only fields that this function names go to the model."""
    world = _without_ratings(world)
    must = {i for item in required(world) for i in item.ids}
    ids, places, out = {}, {}, []
    for n, (f, kinds) in enumerate(_shown(world), 1):
        ids[f"f{n}"] = f.id
        row = {"id": f"f{n}", "fact": f.kind}
        if f.place_id is not None:
            row["place"] = places.setdefault(f.place_id, f"p{len(places) + 1}")
        row["value"] = float(f.value) if isinstance(f.value, Decimal) else f.value
        if f.unit:
            row["unit"] = f.unit
        if f.kind != MISSING:
            for name in ("low", "high", "centers", "base_ft"):
                if name in f.detail:
                    value = f.detail[name]
                    row[name] = float(value) if isinstance(value, Decimal) else value
        row["kinds"] = sorted(kinds)
        if f.id in must:
            row["must"] = True
        out.append(row)
    about = {k: KINDS[k].about for k in MODEL_KINDS if any(k in row["kinds"] for row in out)}
    return Question({"max_items": MAX_ITEMS, "kinds": about, "facts": out}, ids)


SYSTEM = """You select facts for a short summary. A group of skiers uses it to decide where to ski.
You get facts as JSON. Each fact has an ID, a place, a value, and the kinds that it fits.
Return JSON only: {"items": [{"kind": "...", "ids": ["..."]}]}
Rules:
- Return 3 to max_items items, the most useful first. No item two times.
- Use only the kinds and the IDs of the input. A fact goes only into a kind of its list "kinds".
- Each fact with "must": true must be in an item, with a conflict kind.
- Take first what changes the decision: the most snow, the conflicts, what is missing.
- Write no other text."""


def schema(q: Question) -> dict:
    item = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": list(q.body["kinds"])},
            "ids": {
                "type": "array",
                "items": {"type": "string", "enum": list(q.ids)},
                "minItems": 1,
                "maxItems": MAX_ITEMS,
            },
        },
        "required": ["kind", "ids"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"items": {"type": "array", "items": item, "maxItems": MAX_ITEMS}},
        "required": ["items"],
        "additionalProperties": False,
    }


# --- the check ------------------------------------------------------------------


def _pairs(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Refused("wrong_shape")
    return out


# A hosted model can put its JSON into one code fence. Only the fence comes off, and
# only when it is all of the answer, but for the white space that JSON allows too.
# What is in it gets each check below.
FENCE = re.compile(r"[ \t\r\n]*```json\n(.*)\n```[ \t\r\n]*", re.DOTALL)


def check(text: str, q: Question, world: World) -> list[Item]:
    """The items of the answer, or Refused. Nothing is repaired."""
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise Refused("too_long")
    world = _without_ratings(world)
    if fenced := FENCE.fullmatch(text):
        text = fenced[1]
    try:
        data = json.loads(text, object_pairs_hook=_pairs)
    except (ValueError, RecursionError):
        raise Refused("not_json") from None
    if not isinstance(data, dict) or set(data) != {"items"} or not isinstance(data["items"], list):
        raise Refused("wrong_shape")
    out: list[Item] = []
    for one in data["items"]:
        if not isinstance(one, dict) or set(one) != {"kind", "ids"}:
            raise Refused("wrong_shape")
        kind, ids = one["kind"], one["ids"]
        if not isinstance(kind, str) or not isinstance(ids, list) or not ids:
            raise Refused("wrong_shape")
        if not all(isinstance(i, str) for i in ids):
            raise Refused("wrong_shape")
        if kind not in MODEL_KINDS:
            raise Refused("unknown_kind")
        if any(i not in q.ids for i in ids):
            raise Refused("unknown_id")
        item = Item(kind, tuple(q.ids[i] for i in ids))
        if any(item.kind == o.kind and set(item.ids) & set(o.ids) for o in out):
            raise Refused("repeated")
        if not fits(item, world):
            raise Refused("does_not_fit")
        out.append(item)
    if len(out) > MAX_ITEMS:
        raise Refused("too_many")
    if any(must not in out for must in required(world)):
        raise Refused("missed_conflict")
    if len(out) < min(LEAST_ITEMS, len(select(world))):
        raise Refused("too_few")
    return out


def cut(items: Sequence[Item], world: World, room: int) -> list[Item]:
    """The items for the places that the ratings leave free: the conflicts that must be
    there, the largest first, then other conflicts, then the rest in the order of the
    model. What stays keeps the order of the model."""
    must = required(world)

    def order(item: Item) -> tuple[int, bool]:
        at = must.index(item) if item in must else len(must)
        return at, not KINDS[item.kind].conflict

    stay = sorted(items, key=order)[:room]
    return [item for item in items if item in stay]


# --- the call ---------------------------------------------------------------------


def request_body(model: str, q: Question) -> dict:
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(q.body, separators=(",", ":"))},
        ],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "stream": False,
        # The gateway has no fallback today. This refuses one that comes later.
        "disable_fallbacks": True,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "summary", "strict": True, "schema": schema(q)},
        },
    }


def _post(s: Settings, body: bytes) -> bytes:
    """One request. It follows no redirect, so the key goes to one host only."""
    only_the_gateway(s)
    parts = urlsplit(s.url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=s.seconds)
    try:
        headers = {"Authorization": "Bearer " + s.key, "Content-Type": "application/json"}
        connection.request("POST", parts.path + "/v1/chat/completions", body, headers)
        with connection.getresponse() as answer:
            if answer.status != 200:
                raise Refused(f"http_{answer.status}")
            data = answer.read(MAX_ANSWER_BYTES + 1)
    finally:
        connection.close()
    if len(data) > MAX_ANSWER_BYTES:
        raise Refused("too_long")
    return data


def ask(s: Settings, q: Question, post: Callable[[Settings, bytes], bytes] = _post) -> str:
    """The text of the answer. The limit counts for all of the call: a socket has
    a limit for each read only, and a slow answer could pass it for ever."""
    body = json.dumps(request_body(s.model, q)).encode()
    done: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            done.put(post(s, body))
        except Refused as e:
            done.put(e)
        except TimeoutError:
            done.put(Refused("late"))
        except (OSError, http.client.HTTPException, ValueError):
            done.put(Refused("no_answer"))  # the text can hold the address

    threading.Thread(target=work, name="summary-model", daemon=True).start()
    try:
        found = done.get(timeout=s.seconds)
    except queue.Empty:
        raise Refused("late") from None
    if isinstance(found, Refused):
        raise found
    try:
        data = json.loads(found)
        choice = data["choices"][0]
        text, model = choice["message"]["content"], data["model"]
        cut = choice.get("finish_reason") == "length"
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        raise Refused("no_answer") from None
    # The gateway can put the name of its backend before the name of the model.
    if not isinstance(model, str) or model.rsplit("/", 1)[-1] != s.model:
        raise Refused("other_model")
    if cut:
        raise Refused("cut")
    if not isinstance(text, str):
        raise Refused("no_answer")
    return text


@dataclass(frozen=True)
class Outcome:
    items: Sequence[Item] | None  # None: the fixed rules stand
    refused: str | None
    seconds: float


def choose(
    world: World,
    s: Settings,
    post: Callable[[Settings, bytes], bytes] = _post,
    monotonic: Callable[[], float] = time.monotonic,
) -> Outcome:
    """Ask one time, and check. It never raises, so it can stop nothing."""
    start = monotonic()
    try:
        q = question(world)
        # The model is not told how many places are free. With none, nobody asks it.
        room = MAX_ITEMS - len(danger(world)[:MAX_ITEMS])
        if room < 1 or not q.ids:
            raise Refused("nothing_to_select")
        items = cut(check(ask(s, q, post), q, world), world, room)
        return Outcome(items, None, monotonic() - start)
    except Refused as e:
        return Outcome(None, str(e), monotonic() - start)
    except (ArithmeticError, LookupError, TypeError, ValueError):
        return Outcome(None, "fault", monotonic() - start)
