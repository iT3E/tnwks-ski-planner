"""The answer of /api/day-call: resort or backcountry (docs/day-call.md).

It gathers the facts of both sides and asks day_call. Nothing of the question is stored or
logged. The sample has an address of its own, with invented resorts beside its invented places,
so an invented tour never meets a real resort.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .. import day_call, place_page, rules
from ..register import Closure
from ..router import Router
from . import api, backcountry_sample, day_call_sample

PATH = "/api/day-call"
SAMPLE_PATH = "/api/day-call-sample"
SCHEMA = 1
NO_TOUR_LIST = "no_tour_list"
FIELDS = {"date", "starts", "kind", "weights", "group"}
GROUP = {"gear_and_training", "passes"}
MAX_PASSES = 60
MAX_ID = 64

HEADLINES = {
    day_call.RESORT: "Resort day",
    day_call.BACKCOUNTRY: "Backcountry day",
    day_call.CLOSE: "Too close to call",
    day_call.NO_CALL: "No comparison for this day",
}
# A High that the app cannot place, or that may apply: then no text names a level.
HIGH_IS_POSSIBLE = (
    "A High may apply at the closest tour that fits. We cannot tell, "
    "so the app offers no tour for this day"
)
NO_TOUR = "No tour for this day"  # and no resort in the drives either
IF_DANGER = "the avalanche danger allows it"
IF_GROUP = "everyone has avalanche gear and training"
ONLY_IF = {"danger_not_known": IF_DANGER, "group_not_answered": IF_GROUP}
CONDITIONS = {
    "danger_not_known": "The app has no usable avalanche rating for this tour, so this is not a go",
    "group_not_answered": "Nobody has said yet if everyone has avalanche gear and training, "
    "so this is not a go",
}
WARNINGS = {
    "snow_raises_danger": "More new snow also raises avalanche danger",
    "considerable": "The published avalanche danger for this tour is Considerable",
    "facts_missing": "Some facts are not known, and they count for nobody",
    "drives_missing": "Some tours have no known drive, so a closer one is possible",
    # It stands at each place with incomplete data, with a High in force or not. So it never tells
    # that there is one.
    "high_may_apply": "A High may apply here too. We cannot tell",
}
PLACE_INCOMPLETE = "place_incomplete"  # the code of that reason in the lists
TOURS_OLDER, TIME_NOT_RIGHT = "tours_older", "time_not_right"
REASONS = {
    day_call.HIGH_DANGER: "Avalanche danger is High or Extreme at the closest tour that fits, "
    "so the app offers no tour for this day",
    day_call.GROUP_NOT_READY: "Someone in the group has no avalanche gear or no training, "
    "so the app offers no tour",
    day_call.NO_TOUR_FITS: "No tour fits the kind of day and the drives",
    day_call.NO_RESORT: "No resort is in your drives, so there is nothing to compare a tour with",
    day_call.NOTHING: "No resort and no tour is in your drives",
    day_call.DRIVES_NOT_KNOWN: "The drives are not known now",
    NO_TOUR_LIST: "This site has no list of tours",
    api.TOO_OLD: "The forecasts are too old",
}
READ_FORECAST = "Read the official avalanche forecast before you go"


@dataclass(frozen=True)
class Question:
    day: date
    starts: list  # api.Start, or Town for the sample
    kind: str
    weights: Mapping[str, str]
    is_ready: bool | None
    passes: list[str] | None


@dataclass(frozen=True)
class Town:
    id: str
    limit_min: int

    def __repr__(self) -> str:  # a trace or a log line shows no place
        return "Town(...)"


@dataclass(frozen=True)
class Sides:
    """Both sides before the rule. "names" has the words for each ID."""

    resort: day_call.Resort | None
    tours: Sequence[tuple[day_call.Tour, day_call.Danger]]
    own: Mapping[tuple, int]  # the minutes of the first start
    names: Mapping[tuple, str]
    items: Mapping[str, Mapping]  # the place in the avalanche lists
    is_pick: bool = False
    drives_missing: int = 0
    resort_drives_known: bool = True
    # When the collector read the forecasts of each side. The sample has no such times.
    resorts_at: str | None = None
    tours_at: str | None = None
    now: datetime | None = None

    @property
    def in_the_future(self) -> list[str]:
        """The sides with a time of the read that has not come yet."""
        times = {"resorts": self.resorts_at, "tours": self.tours_at}
        return [k for k, at in times.items() if at and datetime.fromisoformat(at) > self.now]

    @property
    def minutes_older(self) -> int:
        """How much older the forecasts of the tours are. A wrong time gives no age."""
        if not self.resorts_at or not self.tours_at or self.in_the_future:
            return 0
        resorts, tours = map(datetime.fromisoformat, (self.resorts_at, self.tours_at))
        return max(0, int((resorts - tours).total_seconds() // 60))


# --- the question ----------------------------------------------------------------


def parse(body: bytes, is_sample: bool = False) -> Question:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise api.BadRequest("not_json") from None
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise api.BadRequest("wrong_fields")
    plain = {"date": data["date"], "starts": data["starts"]}
    if is_sample:
        towns = _towns(data["starts"])
        plain["starts"] = [{"lat": api.LAT[0], "lon": api.LON[0], "limit_min": 60}]
    day, starts = api.parse_call(json.dumps(plain).encode())
    kind, weights, group = data["kind"], data["weights"], data["group"]
    if not isinstance(kind, str) or kind not in day_call.KINDS:
        raise api.BadRequest("wrong_kind")
    if not isinstance(weights, dict) or set(weights) != set(day_call.DEFAULT_WEIGHTS):
        raise api.BadRequest("wrong_weights")
    for factor, weight in weights.items():
        if not isinstance(weight, str) or weight not in day_call.TIMES:
            raise api.BadRequest("wrong_weight")
        if factor == day_call.DANGER and weight == day_call.NO:
            raise api.BadRequest("wrong_weight")
    if not isinstance(group, dict) or set(group) != GROUP:
        raise api.BadRequest("wrong_group")
    is_ready, passes = group["gear_and_training"], group["passes"]
    if is_ready is not None and not isinstance(is_ready, bool):
        raise api.BadRequest("wrong_group")
    if passes is not None and not (
        isinstance(passes, list)
        and len(passes) <= MAX_PASSES
        and all(isinstance(p, str) and 0 < len(p) <= MAX_ID for p in passes)
    ):
        raise api.BadRequest("wrong_group")
    return Question(day, towns if is_sample else starts, kind, weights, is_ready, passes)


def _towns(given) -> list[Town]:
    if not isinstance(given, list) or not 1 <= len(given) <= api.MAX_STARTS:
        raise api.BadRequest("wrong_number_of_starts")
    out = []
    for one in given:
        if not isinstance(one, dict) or set(one) != {"town", "limit_min"}:
            raise api.BadRequest("wrong_start")
        limit = api._number(one["limit_min"], *api.LIMIT_MIN, "wrong_limit")
        if limit != int(limit):
            raise api.BadRequest("wrong_limit")
        if not isinstance(one["town"], str) or one["town"] not in day_call_sample.TOWNS:
            raise api.BadRequest("wrong_town")
        out.append(Town(one["town"], int(limit)))
    return out


# --- the two sides ---------------------------------------------------------------


def _resort_side(
    inputs: Sequence[rules.Resort], limits: Mapping[str, int], gusts: Mapping
) -> tuple[day_call.Resort | None, bool, bool]:
    """The pick of the resort rule, or else the closest resort that is open and in all limits."""
    call = rules.decide(inputs, limits)
    remain = [r for r in call.rows if r.removed is None]  # so each has a known drive
    known = call.outcome != rules.DRIVES_NOT_KNOWN
    if not remain:
        return None, False, known
    row = next(
        (r for r in remain if r.id == call.pick),
        min(remain, key=lambda r: (r.longest_drive_min, -(r.median_in or Decimal(0)), r.id)),
    )
    votes = next(r.votes for r in inputs if r.id == row.id)
    side = day_call.Resort(row.id, row.longest_drive_min, votes, gusts.get(row.id) or {})
    return side, row.id == call.pick, known


def _tour_side(
    question: Question,
    places: Sequence[Mapping],
    minutes_of: Callable[[Mapping, Mapping], list[int | None] | None],
    votes_of: Callable[[Mapping], Mapping[str, Decimal | None]],
    part: Mapping | None,
    now: datetime,
) -> tuple[list, dict, dict, int]:
    """Each route that fits the kind and every limit. "minutes_of" gives the drive of each
    start, or None for a route that no car reaches on this day."""
    tours, own, names, missing = [], {}, {}, 0
    for place in places:
        text = question.day.isoformat()
        weather = next((d for d in place["five_days"] if d["date"] == text), None)
        fitting = [r for r in place["routes"] if day_call.fits(question.kind, r, weather)]
        danger = day_call.danger_of(part, place["id"], now) if fitting else None
        for route in fitting:
            minutes = minutes_of(place, route)
            if minutes is None:
                continue
            if any(
                m is not None and m > s.limit_min
                for m, s in zip(minutes, question.starts, strict=True)
            ):
                continue
            if None in minutes:
                missing += 1
                continue
            tour = day_call.Tour(
                place["id"],
                route["id"],
                max(minutes),
                votes_of(place),
                day_call.gusts_of(weather),
            )
            tours.append((tour, danger))
            own[place["id"], route["id"]] = minutes[0]
            names[place["id"], route["id"]] = route["name"]
            names[place["id"],] = place["name"]
    return tours, own, names, missing


def _votes_before(place: Mapping, day: date) -> dict[str, Decimal | None]:
    """The 24 hours to 7 AM, as for the resorts."""
    found = next((d for d in place["days"] if d["date"] == day.isoformat()), None)
    votes = ((found or {}).get("before") or {}).get("votes") or {}
    return {c: api._vote(votes.get(c)) for c in rules.CENTERS}


def _items(part: Mapping | None) -> dict[str, Mapping]:
    lists = [(part or {}).get(k) or () for k in ("ranked", "high_or_extreme", "not_ranked")]
    return {item["place"]: item for one in lists for item in one}


def _with_no_call(question: Question, reason: str) -> dict:
    return _answer(question, day_call.Call(day_call.NO_CALL, reason), None, None, None)


def make(
    question: Question,
    results: Mapping,
    places: Mapping | None,
    part: Mapping | None,
    router: Router,
    closures: Sequence[Closure],
    now: datetime,
) -> dict:
    day, starts = question.day, question.starts
    found = next((d for d in results["days"] if d["date"] == day.isoformat()), None)
    if found is None:
        raise api.BadRequest("no_such_day")
    # An example file says that it is one. It is never compared with a real resort.
    if not places or not places.get("places") or places.get("sample"):
        return _with_no_call(question, NO_TOUR_LIST)
    if places["too_old"] or api.age(results, now) > api.TOO_OLD_AFTER:
        return _with_no_call(question, api.TOO_OLD)
    minutes = api.drives(router, starts, results["resorts"], day, closures)
    limits = {str(i): s.limit_min for i, s in enumerate(starts)}
    inputs = [api.rule_input(row, minutes, now) for row in found["resorts"]]
    gusts = {row["id"]: row.get("gusts_mph") for row in found["resorts"]}
    resort, is_pick, known = _resort_side(inputs, limits, gusts)

    to = _drives_to(places["places"], question, router, closures)
    tours, own, names, missing = _tour_side(
        question, places["places"], to, lambda p: _votes_before(p, day), part, now
    )
    if resort:
        own[resort.id,] = minutes[0][resort.id]
    names |= {(r["id"], "resort"): r["name"] for r in results["resorts"]}
    times = results["run_at"], places["run_at"], now
    sides = Sides(resort, tours, own, names, _items(part), is_pick, missing, known, *times)
    return _compare(question, sides)


def _drives_to(
    places: Sequence[Mapping], question: Question, router: Router, closures: Sequence[Closure]
) -> Callable:
    """One question to the router for each parking lot, as on the page of the places."""
    ends = {
        (p["id"], r["id"]): place_page._stop(r, question.day) for p in places for r in p["routes"]
    }
    points = {(s["lat"], s["lon"]): s for s, _ in ends.values() if s is not None}
    listed = [{"id": key, "lat": key[0], "lon": key[1]} for key in points]
    rows = api.drives(router, question.starts, listed, question.day, closures)

    def minutes_of(place: Mapping, route: Mapping) -> list[int | None] | None:
        stop, is_closed = ends[place["id"], route["id"]]
        if stop is None:
            return None if is_closed else [None] * len(rows)
        return [row[stop["lat"], stop["lon"]] for row in rows]

    return minutes_of


def make_sample(question: Question, sample: Mapping, now: datetime) -> dict:
    """Invented resorts and invented places. No router and no real forecast."""
    text = question.day.isoformat()
    dates = [d["ski_day"] for d in sample["days"]]
    if text not in dates:
        raise api.BadRequest("no_such_day")
    n = dates.index(text)
    towns = [s.id for s in question.starts]
    drives = [day_call_sample.DRIVES[town] for town in towns]
    inputs = [
        rules.Resort(
            id=r,
            votes=day_call_sample.votes(r, n),
            drives={str(i): d[r] for i, d in enumerate(drives)},
        )
        for r in day_call_sample.RESORTS
    ]
    limits = {str(i): s.limit_min for i, s in enumerate(question.starts)}
    gusts = {r: day_call_sample.gusts(r, n) for r in day_call_sample.RESORTS}
    resort, is_pick, known = _resort_side(inputs, limits, gusts)

    def minutes_of(place: Mapping, route: Mapping) -> list[int | None]:
        found = [(sample["drives"][t].get(place["id"]) or {}).get(route["id"]) for t in towns]
        return found

    def votes_of(place: Mapping) -> dict[str, Decimal | None]:
        """Invented as well: the snow of the date stands for the 24 hours to 7 AM."""
        day = next((d for d in place["five_days"] if d["date"] == text), None) or {}
        return {c: api._vote((day.get("forecasts") or {}).get(c)) for c in rules.CENTERS}

    part = sample["days"][n]
    tours, own, names, missing = _tour_side(
        question, sample["places"], minutes_of, votes_of, part, now
    )
    if resort:
        own[resort.id,] = drives[0][resort.id]
    names |= {(r, "resort"): name for r, name in day_call_sample.RESORTS.items()}
    sides = Sides(resort, tours, own, names, _items(part), is_pick, missing, known)
    return _compare(question, sides, backcountry_sample.TEXT)


# --- the answer ------------------------------------------------------------------


def _compare(question: Question, sides: Sides, sample_text: str | None = None) -> dict:
    chosen = day_call.closest(sides.tours)
    tour, danger = chosen or (None, day_call.Danger())
    rest = (danger, question.weights, question.day, question.is_ready, question.passes)
    call = day_call.decide(sides.resort, tour, *rest)
    call = day_call.with_each_forecast(call, sides.resort, tour, *rest)
    # A side that is empty only because nobody knows its drives is no answer.
    is_blind = (tour is None and sides.drives_missing > 0) or (
        sides.resort is None and not sides.resort_drives_known
    )
    if is_blind and call.reason in (day_call.NO_TOUR_FITS, day_call.NO_RESORT, day_call.NOTHING):
        call = day_call.Call(day_call.NO_CALL, day_call.DRIVES_NOT_KNOWN)
    return _answer(question, call, sides, tour, danger, sample_text)


def _sentence(text: str) -> str:
    return text + "."


def _only_if(call: day_call.Call) -> str:
    return " and ".join(ONLY_IF[c] for c in call.conditions)


def _reason(call: day_call.Call, danger: day_call.Danger | None) -> str:
    if call.reason == day_call.HIGH_DANGER and (danger is None or danger.level is None):
        return HIGH_IS_POSSIBLE
    return REASONS[call.reason]


def _words(
    call: day_call.Call, is_group: bool, has_resort: bool, danger: day_call.Danger | None = None
) -> tuple[str, str]:
    """The headline and the text. Each text that leaves a tour open says what it needs."""
    headline = HEADLINES.get(call.call) or f"Backcountry only if {_only_if(call)}"
    if call.reason != day_call.COMPARED:
        if call.call == day_call.RESORT and not has_resort:
            headline = NO_TOUR
        return headline, _sentence(_reason(call, danger))
    if call.call == day_call.CLOSE:
        has_side = any(f.side for f in call.facts)
        parts = [
            "Each side has something for it, and it evens out"
            if has_side
            else "The facts that are known are about the same"
        ]
        parts.append(
            f"The tour counts only if {_only_if(call)}" if call.conditions else READ_FORECAST
        )
    else:
        side = "The resort" if call.call == day_call.RESORT else "The tour"
        parts = [f"{side} has a {call.edge} edge"]
        if call.call == day_call.BACKCOUNTRY:
            parts.append(READ_FORECAST)
        elif call.conditions and call.call != day_call.RESORT:
            parts.append("This is not a go")
    if is_group:
        parts.append("The drive counts by the longest one of your group")
    return headline, " ".join(_sentence(p) for p in parts)


def _answer(
    question: Question,
    call: day_call.Call,
    sides: Sides | None,
    tour: day_call.Tour | None,
    danger: day_call.Danger | None,
    sample_text: str | None = None,
) -> dict:
    is_offered = tour is not None and call.reason in (day_call.COMPARED, day_call.NO_RESORT)
    resort = sides.resort if sides else None
    warnings = list(call.warnings)
    if sides and sides.drives_missing and call.reason != day_call.HIGH_DANGER:
        warnings.append("drives_missing")
    if is_offered and _is_incomplete(sides.items.get(tour.place)):
        warnings.append("high_may_apply")
    said = [{"code": c, "text": _sentence(WARNINGS[c])} for c in warnings]
    if sides and sides.minutes_older:
        age = _hours(sides.minutes_older)
        older = f"The forecasts for the tours are {age} older than the ones for the resorts"
        said.append({"code": TOURS_OLDER, "text": _sentence(older)})
    if sides and (ahead := sides.in_the_future):
        wrong = (
            f"The time of the forecasts for the {' and the '.join(ahead)} is in the future. "
            "That can not be right, so nobody knows how old they are"
        )
        said.append({"code": TIME_NOT_RIGHT, "text": _sentence(wrong)})
    is_group = len(question.starts) > 1
    headline, text = _words(call, is_group, resort is not None, danger)
    compared = len(call.each)
    return {
        "schema": SCHEMA,
        "date": question.day.isoformat(),
        "sample": sample_text is not None,
        "sample_text": sample_text and _sentence(sample_text),
        "call": call.call,
        "reason": call.reason,
        "edge": call.edge,
        "score": call.score,
        "headline": headline,
        "text": text,
        "conditions": [{"code": c, "text": _sentence(CONDITIONS[c])} for c in call.conditions],
        "warnings": said,
        "read_at": {"resorts": sides.resorts_at, "tours": sides.tours_at}
        if sides and sides.resorts_at
        else None,
        "resort": resort and _resort(question, sides),
        "tour": _tour(question, sides, tour) if is_offered else None,
        "danger": _danger(sides, tour, danger),
        "facts": [_fact(f, question, sides, tour) for f in call.facts],
        "forecasts": {
            "compared": compared,
            "other": call.others,
            "text": _sentence(f"{call.others} of {compared} forecasts alone give another answer")
            if call.others
            else None,
            "each": dict(call.each),
        }
        if compared
        else None,
        "good_until": danger.until.isoformat() if danger and danger.until else None,
    }


def _is_incomplete(item: Mapping | None) -> bool:
    reasons = (item or {}).get("reasons") or ()
    return any(r["code"] == PLACE_INCOMPLETE for r in reasons)


def _resort(question: Question, sides: Sides) -> dict:
    own = sides.own[sides.resort.id,]
    return {
        "id": sides.resort.id,
        "name": sides.names[sides.resort.id, "resort"],
        "is_pick": sides.is_pick,
        "drive_min": own,
        "drive_state": rules.drive_state(own, question.starts[0].limit_min),
    }


def _tour(question: Question, sides: Sides, tour: day_call.Tour) -> dict:
    own = sides.own[tour.place, tour.route]
    return {
        "place": tour.place,
        "name": sides.names[tour.place,],
        "route": tour.route,
        "route_name": sides.names[tour.place, tour.route],
        "drive_min": own,
        "drive_state": rules.drive_state(own, question.starts[0].limit_min),
        "fitting": len(sides.tours),
        "drive_not_known": sides.drives_missing,
    }


def _danger(
    sides: Sides | None, tour: day_call.Tour | None, danger: day_call.Danger | None
) -> dict | None:
    """The published level, always with its credit beside it."""
    if tour is None or danger is None:
        return None
    item = sides.items.get(tour.place) or {}
    published = (item.get("published") or {}) if danger.level is not None else {}
    return {
        "state": danger.state,
        "level": danger.level,
        "word": published.get("word"),
        "credits": published.get("credits") or [],
        "official_forecast": item.get("official_forecast"),
    }


def _hours(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return " ".join(x for x in (f"{h} h" if h else "", f"{m} min" if m or not h else "") if x)


def _value(value, unit: str | None, text: str | None) -> dict:
    return {"value": value, "unit": unit, "text": "not known" if value is None else text}


def _longest(own: int, longest: int) -> dict:
    """The drive that counts. A person sees only the own minutes (design, section 4.1.4), so the
    longest drive of another start stays without a number."""
    if own == longest:
        return _value(own, "min", _hours(own))
    return {"value": None, "unit": "min", "text": "The longest drive is from another start"}


def _inches(value: Decimal | None) -> dict:
    return _value(None if value is None else float(value), "in", f"{value} in")


def _fact(fact: day_call.Fact, question: Question, sides: Sides, tour: day_call.Tour) -> dict:
    here, there = _both(fact, sides, tour)
    return {
        "factor": fact.factor,
        "label": day_call.LABELS[fact.factor],
        "weight": fact.weight,
        "side": fact.side,
        "size": fact.size,
        "missing": fact.missing,
        "resort": here,
        "tour": there,
        "text": _sentence(_why(fact, len(question.starts) > 1)),
    }


def _both(fact: day_call.Fact, sides: Sides, tour: day_call.Tour) -> tuple[dict, dict]:
    here, there = fact.resort, fact.tour
    if fact.factor == day_call.SNOW:
        return _inches(here), _inches(there)
    if fact.factor == day_call.DRIVE:
        own = sides.own[sides.resort.id,], sides.own[tour.place, tour.route]
        return tuple(_longest(*pair) for pair in zip(own, (here, there), strict=True))
    if fact.factor == day_call.WIND:
        return tuple(_value(g, "mph", f"{g} mph gusts") for g in (here, there))
    if fact.factor == day_call.DANGER:
        item = (sides.items.get(tour.place) or {}).get("published") or {}
        return (
            _value("in_bounds", None, "Ski patrol, in bounds"),
            _value(there, None, item.get("word")),
        )
    if fact.factor == day_call.WEEKEND:
        return _value(here, None, "Yes" if here else "No"), _value(
            here, None, "Yes" if here else "No"
        )
    return (
        _value(here, None, "Pass" if here else "No pass"),
        _value("no_ticket", None, "No lift ticket"),
    )


def _why(fact: day_call.Fact, is_group: bool = False) -> str:
    """What the fact does, in one sentence."""
    if fact.missing:
        return "Not known, so it counts for nobody"
    if fact.weight == day_call.NO:
        return "Your group said that this does not matter"
    resort = fact.side == day_call.RESORT
    if fact.factor == day_call.SNOW:
        if not fact.side:
            return "Less than 2 in apart, so it counts for nobody"
        return f"{'The resort' if resort else 'The tour'} gets more new snow by 7 AM"
    if fact.factor == day_call.DRIVE:
        if is_group:
            if not fact.side:
                return (
                    "The longest drives of your group are less than 30 minutes apart, "
                    "so it counts for nobody"
                )
            return f"The longest drive of your group is shorter to {'the resort' if resort else 'the tour'}"
        if not fact.side:
            return "Less than 30 minutes apart, so it counts for nobody"
        return f"{'The resort' if resort else 'The tour'} is the shorter drive"
    if fact.factor == day_call.WIND:
        if not fact.side:
            return "Gusts at the tour stay under 40 mph"
        return "Gusts of 40 mph or more count against the tour"
    if fact.factor == day_call.DANGER:
        return (
            "Considerable counts against the tour"
            if fact.side
            else "Low and Moderate count for nobody"
        )
    if fact.factor == day_call.WEEKEND:
        return (
            "A weekend or a holiday counts for the tour. This is the calendar, not a number of people"
            if fact.side
            else "No weekend and no holiday"
        )
    return (
        "No pass for this resort, so the ticket counts for the tour. The app knows no price"
        if fact.side
        else "The group has a pass for this resort"
    )
