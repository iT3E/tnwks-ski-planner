"""The answers of the page's server: results.json, and the call for some starts.

The rules live in rules.py and snow.py. This module asks them and never has a
limit of its own. A start point stays in memory for one request: no function
here logs, stores or caches one, and no error text holds one.
"""

import json
import logging
import math
import threading
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from .. import backcountry_page, reports, rules, snow, summary, units
from ..poc import AMOUNTS, COUNTS, FILE, SCHEMA
from ..register import LINK_ONLY, READ, Closure
from ..router import Router, RouterError

log = logging.getLogger("ski_planner.web")

# Washington and Oregon, with a small edge.
LAT, LON = (41.5, 49.5), (-125.0, -116.0)
MAX_STARTS = 6
LIMIT_MIN = (15, 600)
ROUTER_THREADS = 8

# The slider "What flips it": steps of half an inch, and of 5 minutes.
FLIP_SNOW_STEP_IN = Decimal("0.5")
FLIP_LIMIT_SPAN_MIN = 120
FLIP_LIMIT_STEP_MIN = rules.DRIVE_ROUNDING_MIN

# The layer "new snow by elevation". Below this share of snow at the middle
# height the forecast says too little about the water, so there is no layer.
LEAST_SHARE = 0.2
LAYER_STEP_M = 100
LAYER_EDGE_M = 600
SNOW_LINE_STEP_FT = 100  # an estimate, so no exact number


# An old file is never shown as a new one. After the first limit the page says
# how old it is, and after the second there is no pick.
OLD_AFTER = timedelta(hours=12)
TOO_OLD_AFTER = timedelta(hours=24)
TOO_OLD = "forecasts_too_old"
SUMMARY_FOR = timedelta(minutes=1)

# No number of a report is higher. For snow in cm it is about 430 inches.
REPORT_MAX = 1100.0
NONE_OPEN = tuple(reports.COUNTS.values())


class BadRequest(Exception):
    """The text is a short code. It never repeats what the browser sent."""


class NoResults(Exception):
    pass


@dataclass(frozen=True)
class Start:
    lat: float
    lon: float
    limit_min: int

    def __repr__(self) -> str:  # a trace or a log line shows no place
        return "Start(...)"


class Results:
    """The newest results.json. It reads the file again when it changed."""

    def __init__(self, folder: Path, ratings: summary.Ratings = summary.NO_RATINGS):
        self.path = folder / FILE
        self.ratings = ratings
        self._lock = threading.Lock()
        self._seen: tuple | None = None
        self._data: Answer | None = None

    @property
    def backcountry_on(self) -> bool:
        return self.ratings.setting.on

    def get(self) -> dict:
        with self._lock:
            try:
                about = self.path.stat()
                seen = (about.st_mtime_ns, about.st_size, about.st_ino)
                if seen != self._seen:
                    data = json.loads(self.path.read_text(encoding="utf-8"))
                    if data.get("schema") != SCHEMA:
                        raise NoResults("other_schema")
                    self._data, self._seen = Answer(data, self.ratings), seen
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                raise NoResults("no_results") from None
            return self._data.get(datetime.now(UTC))


class Answer:
    """The results for the page. They stay in the memory for hours. The summary
    depends on the time of the call (how old is a report, a station value), so it
    is made again when it is older than SUMMARY_FOR, and with the avalanche part on also
    when the first rating in it is over."""

    def __init__(self, data: Mapping, ratings: summary.Ratings = summary.NO_RATINGS):
        self._data, self._page, self._ratings = data, page_data(data), ratings
        self._lock = threading.Lock()
        self._full: dict | None = None
        self._made: datetime | None = None
        self._until: datetime | None = None

    def get(self, now: datetime) -> dict:
        with self._lock:
            if self._is_old(now):
                texts = [day["date"] for day in self._page["days"]]
                ratings = summary.asked_once(self._ratings)
                made, state = summary.for_page(self._data, texts, now, ratings)
                lists = backcountry_page.for_page(texts, now, ratings)
                days = [{**day, "summary": made[day["date"]]} for day in self._page["days"]]
                if lists:  # with the part off there is no key
                    days = [{**day, "backcountry": lists[day["date"]]} for day in days]
                self._full = {**self._page, "days": days, "avalanche_state": state}
                self._made = now
                self._until = (
                    None
                    if state == summary.OFF
                    else _next_end([*made.values(), *lists.values()], now)
                )
            if self._full["avalanche_state"] == summary.OFF:
                return self._full
            # The time of now, and not the one when this was made: the screen compares it
            # with its own clock, and shows no rating when they do not fit.
            return {**self._full, "server_time": now.isoformat()}

    def _is_old(self, now: datetime) -> bool:
        if self._made is None or not timedelta(0) <= now - self._made < SUMMARY_FOR:
            return True
        return self._until is not None and now >= self._until


def _next_end(made: Iterable[Mapping | None], now: datetime) -> datetime | None:
    ends = [datetime.fromisoformat(m["good_until"]) for m in made if m and m["good_until"]]
    return min((end for end in ends if end > now), default=None)


def page_data(data: Mapping) -> dict:
    """The file as the page gets it: in US units, with the snow by elevation
    for the 3D view, and with clean reports. No metric field is left."""
    age(data, datetime.now(UTC))  # a file with no good time is no result
    places = {r["id"]: r for r in data["resorts"]}
    return {
        "schema": data["schema"],
        "run_at": data["run_at"],
        "old_after_hours": OLD_AFTER / timedelta(hours=1),
        "too_old_after_hours": TOO_OLD_AFTER / timedelta(hours=1),
        "report_old_after_hours": rules.REPORT_MAX_AGE / timedelta(hours=1),
        "floor_in": float(rules.FLOOR_IN),
        "resorts": [
            {
                **{k: r[k] for k in ("id", "name", "state", "lat", "lon", "url")},
                **{k + "_ft": units.feet(r[k + "_m"]) for k in ("base", "mid", "top")},
            }
            for r in data["resorts"]
        ],
        "days": [
            {
                "date": day["date"],
                "resorts": [_page_row(places[row["id"]], row) for row in day["resorts"]],
            }
            for day in data["days"]
        ],
    }


def _page_row(resort: Mapping, row: Mapping) -> dict:
    votes = {c: _in_inches(v) for c, v in row["votes"].items()}
    middle = rules.median_in(_vote(v) for v in votes.values() if v is not None)
    return {
        "id": row["id"],
        "votes": votes,
        "votes_arrived": sum(v is not None for v in votes.values()),
        "median_in": None if middle is None else float(middle),
        "temp_f": units.fahrenheit(row["temp_c"]),
        "wind_mph": units.mph(row["wind_kmh"]),
        # A file from before this field has none.
        "gusts_mph": {c: units.mph((row.get("gusts_kmh") or {}).get(c)) for c in rules.CENTERS},
        "snow_line_ft": units.feet(row["snow_line_m"], SNOW_LINE_STEP_FT),
        "snow_by_elevation": snow_by_elevation(resort, middle, row["temp_c"]),
        "station": _in_inches(row["station"]),
        "report": clean_report(row["report"]),
    }


def _in_inches(value: Mapping | None) -> dict | None:
    """A vote or a station value. The other fields say where it comes from."""
    if value is None:
        return None
    rest = {k: v for k, v in value.items() if k != "cm"}
    return {"snow_in": float(units.snow_in(value["cm"])), **rest}


def _vote(value: Mapping | None) -> Decimal | None:
    return None if value is None else Decimal(str(value["snow_in"]))


def clean_report(report: Mapping) -> dict:
    """The fields that we expect, and nothing else: numbers in a range, known
    words, and times. A report comes from outside, so no text of it can get to
    the page."""

    def amount(value) -> float | None:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        return value if 0 <= value <= REPORT_MAX else None

    def inches(value) -> float | None:
        found = units.snow_in(amount(value))
        return None if found is None else float(found)

    def time(value) -> str | None:
        try:
            at = datetime.fromisoformat(value)
            return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if at.tzinfo else None
        except (TypeError, ValueError, OverflowError):
            return None

    if not report["url"].startswith("https://"):
        raise ValueError("wrong_link")
    given, fields = report.get("fields"), {}
    state = READ if report["state"] == READ else LINK_ONLY
    if state == READ and isinstance(given, Mapping) and given:
        status = given.get("open_status")
        fields = {
            "open_status": status if status in (rules.OPEN, rules.CLOSED) else rules.NOT_KNOWN,
            **{k: time(given.get(k)) for k in ("time", "read_at", "none_open_time")},
            **{k.replace("_cm", "_in"): inches(given.get(k)) for k in AMOUNTS},
            **{k: amount(given.get(k)) for k in COUNTS},
            "none_open": given.get("none_open") if given.get("none_open") in NONE_OPEN else None,
        }
    return {"state": state, "url": report["url"], "fields": fields}


def snow_by_elevation(
    resort: Mapping, middle: Decimal | None, temperature: float | None
) -> list[list[float]] | None:
    """[height in feet, inches of new snow], from the median and the temperature
    in C at the middle height. Our estimate: the same water at each height, and the
    share of snow and the change with height of snow.py."""
    if middle is None or temperature is None:
        return None
    share = snow.snow_share(temperature)
    if share < LEAST_SHARE:
        return None
    full = float(middle) / share
    low = (resort["base_m"] - LAYER_EDGE_M) // LAYER_STEP_M * LAYER_STEP_M
    high = resort["top_m"] + LAYER_EDGE_M
    out = []
    for height in range(int(low), int(high) + LAYER_STEP_M, LAYER_STEP_M):
        there = temperature + (resort["mid_m"] - height) * snow.LAPSE_C_PER_M
        out.append([units.feet(height), round(full * snow.snow_share(there), 1)])
    return out


# --- the request --------------------------------------------------------------


def _number(value, low: float, high: float, code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise BadRequest(code)
    # No infinity and no NaN passes this, and a huge whole number is never made a float.
    if not low <= value <= high:
        raise BadRequest(code)
    return value


def parse_call(body: bytes) -> tuple[date, list[Start]]:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise BadRequest("not_json") from None
    if not isinstance(data, dict) or set(data) != {"date", "starts"}:
        raise BadRequest("wrong_fields")
    if not isinstance(data["date"], str) or len(data["date"]) != 10:
        raise BadRequest("wrong_date")
    try:
        day = date.fromisoformat(data["date"])
    except ValueError:
        raise BadRequest("wrong_date") from None
    given = data["starts"]
    if not isinstance(given, list) or not 1 <= len(given) <= MAX_STARTS:
        raise BadRequest("wrong_number_of_starts")
    starts = []
    for one in given:
        if not isinstance(one, dict) or set(one) != {"lat", "lon", "limit_min"}:
            raise BadRequest("wrong_start")
        limit = _number(one["limit_min"], *LIMIT_MIN, "wrong_limit")
        if limit != int(limit):
            raise BadRequest("wrong_limit")
        starts.append(
            Start(
                float(_number(one["lat"], *LAT, "start_outside_the_area")),
                float(_number(one["lon"], *LON, "start_outside_the_area")),
                int(limit),
            )
        )
    return day, starts


# --- the call -----------------------------------------------------------------


def drives(
    router: Router,
    starts: Sequence[Start],
    resorts: Sequence[Mapping],
    day: date,
    closures: Sequence[Closure],
) -> list[dict[str, int | None]]:
    """Minutes from each start to each resort. None is a drive that nobody
    knows. When the router is not there, the rest is not asked."""
    gone = threading.Event()

    def one(job) -> int | None:
        start, resort = job
        if gone.is_set():
            return None
        end = (resort["lat"], resort["lon"])
        try:
            return router.drive((start.lat, start.lon), end, day, closures)[0]
        except RouterError as e:
            if str(e) == "no_connection":
                gone.set()
            return None

    jobs = [(s, r) for s in starts for r in resorts]
    with ThreadPoolExecutor(ROUTER_THREADS) as pool:
        minutes = list(pool.map(one, jobs))
    n = len(resorts)
    return [
        {r["id"]: minutes[i * n + k] for k, r in enumerate(resorts)} for i in range(len(starts))
    ]


def rule_input(row: Mapping, minutes: Sequence[Mapping[str, int | None]], now: datetime):
    """One resort of page_data, as the rule wants it."""
    report = row["report"]
    fields = (report.get("fields") or {}) if report["state"] == "read" else {}
    status = fields.get("open_status")
    doubtful = False
    if fields:
        try:
            at = datetime.fromisoformat(fields["time"])
            old = rules.report_is_old(at, now)
        except (KeyError, TypeError, ValueError):
            old = True
        if old:
            status = rules.NOT_KNOWN
        amounts = (fields.get(k) for k in ("new_24h_in", "new_48h_in", "new_72h_in"))
        doubtful = old or rules.report_contradicts_itself(*amounts)
    return rules.Resort(
        id=row["id"],
        votes={c: _vote(v) for c, v in row["votes"].items()},
        drives={str(i): m[row["id"]] for i, m in enumerate(minutes)},
        open_status=status if status in (rules.OPEN, rules.CLOSED) else rules.NOT_KNOWN,
        report_doubtful=doubtful,
    )


def _short(call: rules.Call) -> dict:
    return {"pick": call.pick, "reason": call.outcome, "nearest": call.nearest}


def _less_snow(resort: rules.Resort, inches: Decimal) -> rules.Resort:
    votes = {c: None if v is None else max(Decimal(0), v - inches) for c, v in resort.votes.items()}
    return replace(resort, votes=votes)


def flips(inputs: Sequence[rules.Resort], limits: Mapping[str, int], call: rules.Call) -> dict:
    """The slider "What flips it": the same rule again, with less snow at the
    pick, or with another limit for the first start."""
    less = []
    if call.pick is not None:
        most = max(
            v for r in inputs if r.id == call.pick for v in r.votes.values() if v is not None
        )
        for step in range(math.ceil(most / FLIP_SNOW_STEP_IN) + 1):
            inches = step * FLIP_SNOW_STEP_IN
            changed = [_less_snow(r, inches) if r.id == call.pick else r for r in inputs]
            less.append({"less_in": float(inches), **_short(rules.decide(changed, limits))})
    own = limits["0"]
    low = max(LIMIT_MIN[0], own - FLIP_LIMIT_SPAN_MIN)
    high = min(LIMIT_MIN[1], own + FLIP_LIMIT_SPAN_MIN)
    steps = range(-((own - low) // FLIP_LIMIT_STEP_MIN), (high - own) // FLIP_LIMIT_STEP_MIN + 1)
    other = []
    for step in steps:
        minutes = own + step * FLIP_LIMIT_STEP_MIN
        answer = _short(rules.decide(inputs, {**limits, "0": minutes}))
        other.append({"limit_min": minutes, **answer})
    return {"snow": less, "limit": other}


def _state(minutes: int | None, limit: int) -> str:
    return "not_known" if minutes is None else rules.drive_state(minutes, limit)


def _no_call(day: date) -> dict:
    """The forecasts are too old: no pick, no list, and no question to the router."""
    return {
        "date": day.isoformat(),
        "pick": None,
        "reason": TOO_OLD,
        "nearest": None,
        "rules_version": rules.RULES_VERSION,
        "confidence": None,
        "confidence_before_steps": None,
        "confidence_steps": [],
        "backers": [],
        "votes_arrived": 0,
        "centers": {},
        "runner_up": None,
        "drives": [],
        "ranking": [],
        "flips": {"snow": [], "limit": []},
        "floor_in": float(rules.FLOOR_IN),
    }


def make_call(
    data: Mapping,
    day: date,
    starts: Sequence[Start],
    router: Router,
    closures: Sequence[Closure],
    now: datetime,
) -> dict:
    found = [d for d in data["days"] if d["date"] == day.isoformat()]
    if not found:
        raise BadRequest("no_such_day")
    if age(data, now) > TOO_OLD_AFTER:
        return _no_call(day)
    minutes = drives(router, starts, data["resorts"], day, closures)
    limits = {str(i): s.limit_min for i, s in enumerate(starts)}
    inputs = [rule_input(row, minutes, now) for row in found[0]["resorts"]]
    call = rules.decide(inputs, limits)

    # The runner-up is the answer of the same rule when the pick is closed.
    runner_up = None
    if call.pick is not None:
        without = [replace(r, open_status=rules.CLOSED) if r.id == call.pick else r for r in inputs]
        runner_up = rules.decide(without, limits).pick
    rows = {row.id: row for row in call.rows}
    pick = rows.get(call.pick)

    def shown_minutes(value: int | None) -> int | None:
        return None if value is None or value >= rules.NO_ROUTE else value

    return {
        "date": day.isoformat(),
        **_short(call),
        "rules_version": rules.RULES_VERSION,
        "confidence": call.confidence,
        "confidence_before_steps": call.confidence_before_steps,
        "confidence_steps": call.steps,
        "backers": pick.backers if pick else [],
        "votes_arrived": pick.votes_arrived if pick else 0,
        # The number that each vote is compared with, at the resorts that remain.
        "centers": {
            c: {
                "best_in": None if best is None else float(best),
                "below_floor": None if best is None else best < rules.FLOOR_IN,
            }
            for c, best in call.best.items()
        },
        "runner_up": runner_up,
        # Section 4.1.4: minutes for the first start only, which is the person
        # with the phone. For the others the page gets a word.
        "drives": [
            {
                "minutes": {k: shown_minutes(v) for k, v in m.items()} if i == 0 else None,
                "state": {k: _state(v, starts[i].limit_min) for k, v in m.items()},
            }
            for i, m in enumerate(minutes)
        ],
        "ranking": [
            {
                "id": row.id,
                "rank": row.rank,
                "removed": row.removed,
                "kept": row.kept,
                "backers": row.backers,
                "votes_arrived": row.votes_arrived,
                "median_in": None if row.median_in is None else float(row.median_in),
            }
            for row in sorted(call.rows, key=lambda r: r.rank)
        ],
        "flips": flips(inputs, limits, call),
        "floor_in": float(rules.FLOOR_IN),
    }


def age(data: Mapping, now: datetime) -> timedelta:
    return now - datetime.fromisoformat(data["run_at"])
