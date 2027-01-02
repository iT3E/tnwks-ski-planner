"""The backcountry list of each ski day on the page: the rank, the cautions, and the places
with no rank in a list of their own (docs/backcountry-page.md).

It is made from the finished answer of view.py and has no rule of its own. It can take a rank
or a line away, and never add one. backcountry_check.py then reads the result by its own way.
"""

import logging
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime

from ski_planner import backcountry_check
from ski_planner.backcountry.view import (
    CHECK_FAILED,
    HIGH_NOT_PLACED,
    HIGH_POSSIBLE,
    LATE,
    NEW_SNOW_NOT_KNOWN,
    NO_CALL_TODAY,
    NO_RANK,
    NOT_READ,
    PLACE_INCOMPLETE,
    PLACE_NOTES,
    RANK_CHECK_FAILED,
    RANK_HELD_BACK,
    RANKED,
    SLOPE_KNOWN,
    SLOPE_NOT_CHECKED,
    TERRAIN_CAUTIONS,
    TERRAIN_NO_DATA,
    TERRAIN_NOT_KNOWN,
    Result,
    fits,
    ours,
    reason,
    result_of,
    without_credit,
)
from ski_planner.places import Center
from ski_planner.summary import Ratings

log = logging.getLogger(__name__)

SCHEMA = 1
LIST_MISSING = "The list of places could not be read"

# The name in the answer of the rules, and the one on the page. All must be there.
CREDIT = {
    "center": "center",
    "zone": "zone",
    "band": "band",
    "rating": "rating",
    "danger": "danger",
    "issued": "issued_at",
    "valid_from": "valid_from",
    "valid_to": "valid_to",
    "read_at": "read_at",
    "link": "url",
}
CAUTION = ("code", "name", "reason", "value", "unit", "limit", "source", "votes", "ours")


def _is_known(name: str, centers: Mapping[str, Center]) -> bool:
    """A center has its credit only with a name from the fixed list."""
    return name in {c.name for c in centers.values()}


def _has_credit(seen: Result, centers: Mapping[str, Center]) -> bool:
    return bool(seen.credits) and all(
        all(c.get(key) for key in CREDIT) and _is_known(c["center"], centers) for c in seen.credits
    )


def _high(high: Mapping | None, centers: Mapping[str, Center]) -> dict | None:
    """The warning of a High with no line. A source without its credit is left out, and the
    warning stays."""
    if not high:
        return None
    return {
        "text": high["text"],
        "official_forecast": high.get("official_forecast"),
        "sources": _sources(high["sources"], centers),
    }


def _sources(found: Iterable[Mapping], centers: Mapping[str, Center]) -> list[dict]:
    """Where a rating stands, without the rating."""
    return [
        {new: s[old] for old, new in CREDIT.items() if old in s}
        for s in found
        if _is_known(s["center"], centers)
    ]


def _bare(place_id: str, name: str, why: str, high: str | None, link: str | None = None) -> dict:
    """A place with nothing but its reason, and the warning of a High."""
    return {
        "place": place_id,
        "name": name,
        "rank": None,
        "published": None,
        "terrain": None,
        "ours": None,
        "cautions": [],
        "no_caution": None,
        "new_snow": dict(NEW_SNOW_NOT_KNOWN),
        "reasons": [reason(why)],
        "high": high and {"text": high, "official_forecast": link, "sources": []},
        "conflicts": [],
        "official_forecast": link,
        "notes": list(PLACE_NOTES),
        "remove_after": None,
        "remove_rank_after": None,
    }


def _new_snow(snow: Mapping, now: datetime) -> dict:
    """An old number is not known. It changes no rank and no list."""
    end = snow["remove_after"]
    is_over = not end or datetime.fromisoformat(end) <= now
    return dict(NEW_SNOW_NOT_KNOWN if is_over else snow)


def _with_gap(reasons: list[dict], row: Mapping) -> list[dict]:
    """A fault takes the other reasons away. That a place has incomplete data stays beside it,
    because a High may then apply there, with a High in force and without one."""
    has_it = any(r["code"] == PLACE_INCOMPLETE for r in reasons)
    return reasons if has_it or not row["incomplete"] else [*reasons, reason(PLACE_INCOMPLETE)]


def _item(row: Mapping, name: str, seen: Result, now: datetime, centers: Mapping) -> dict:
    """One place. Its rank is the one of the rules, or None when something is missing here."""
    if seen.until and not _has_credit(seen, centers):
        seen = without_credit(seen)
    line = row["line"] if seen.until else {}
    land = seen.terrain
    reasons = _with_gap(list(row["reasons"] if line else seen.reasons), row)
    codes = {r["code"] for r in reasons}
    slope_known = bool(land) and land["slope_above"]["state"] == SLOPE_KNOWN
    if line and not land and TERRAIN_NO_DATA not in codes:
        reasons.append(reason(TERRAIN_NO_DATA))
    if land and not slope_known and not any(c.startswith("slope_above") for c in codes):
        reasons.append(reason(SLOPE_NOT_CHECKED))
    rank_end = line.get("remove_rank_after")
    is_over = not rank_end or datetime.fromisoformat(rank_end) <= now
    rank = None if reasons or seen.not_placed or not slope_known or is_over else row["rank"]
    published = line and {
        "danger": line["published"]["danger"],
        "word": line["published"]["word"],
        "valid_from": line["published"]["valid_from"],
        "valid_to": line["published"]["valid_to"],
        "credits": [{new: c[old] for old, new in CREDIT.items()} for c in seen.credits],
    }
    return {
        **_bare(row["id"], name, NOT_READ, None, row["official_forecast"]),
        "rank": rank,
        "published": published or None,
        "terrain": (land or {"class": None, "not_known": TERRAIN_NOT_KNOWN}) if line else None,
        "ours": line.get("ours"),
        # Without our class nothing of ours on the terrain shows.
        "cautions": [
            {key: c[key] for key in CAUTION}
            for c in row["cautions"]
            if land or c["code"] not in TERRAIN_CAUTIONS
        ],
        "no_caution": row["no_caution"] if slope_known else None,
        "new_snow": _new_snow(row["new_snow"], now),
        "reasons": reasons,
        "high": _high(seen.not_placed, centers),
        "conflicts": line.get("conflicts", []),
        "remove_after": line.get("remove_after"),
        "remove_rank_after": rank_end if rank else None,
    }


def _is_high(item: Mapping) -> bool:
    return bool(item["published"]) and item["published"]["danger"] >= 4


def _without_ranks(items: Iterable[dict], why: str) -> list[dict]:
    return [
        {**x, "rank": None, "remove_rank_after": None, "reasons": [*x["reasons"], reason(why)]}
        if x["rank"]
        else x
        for x in items
    ]


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _part(
    items: Iterable[dict],
    day: date,
    said: str | None,
    failed: Iterable[str] = (),
    may_apply: Iterable[dict] = (),
) -> dict:
    """The three lists and the sentence above them. The ranked places come in the order of the
    rules. The other two lists have no order, so they go by the name. may_apply: the sources of
    each High that may apply at a place with gaps. They stand beside the sentence with no call."""
    items = list(items)
    by_name = sorted(items, key=lambda x: (x["name"].casefold(), x["place"]))
    ranked = [x for x in items if x["rank"]]
    high = [x for x in by_name if _is_high(x) and x["terrain"]["class"]]
    rest = [x for x in by_name if x not in ranked and x not in high]
    if ranked:
        text = RANKED
    elif any(x["high"] or _is_high(x) for x in items):
        text = NO_CALL_TODAY
    else:
        text = NO_RANK if said in (None, RANKED) else said
    behind: list[dict] = []
    if text in (RANKED, NO_CALL_TODAY):
        for credit in (c for x in items if x["published"] for c in x["published"]["credits"]):
            if credit not in behind:
                behind.append(credit)
    beside = list(may_apply) if text == NO_CALL_TODAY else []
    sources = [s for x in items if x["high"] for s in x["high"]["sources"]] + beside
    ends = [x[key] for x in items for key in ("remove_after", "remove_rank_after") if x[key]]
    ends += [s["valid_to"] for s in sources]
    ends += [x["new_snow"]["remove_after"] for x in items if x["new_snow"]["remove_after"]]
    return {
        "schema": SCHEMA,
        "ski_day": day.isoformat(),
        "call": {
            "text": text,
            "credits": behind,
            "sources": beside,
            "ours": ours(c["center"] for c in [*behind, *sources]),
        },
        "ranked": ranked,
        "high_or_extreme": high,
        "not_ranked": rest,
        "list_missing": None,
        "late": LATE,
        "failed_checks": sorted(failed),
        "good_until": _iso(min(map(datetime.fromisoformat, ends))) if ends else None,
    }


def _names(rows: Mapping[str, Mapping], names: Mapping[str, str]) -> dict[str, str]:
    """Each place of the answer and each place of the list. One with no name has its ID."""
    return {i: names.get(i) or i for i in dict.fromkeys([*rows, *names])}


def _rows(answer: Mapping | None, day: date) -> dict[str, Mapping]:
    return {p["id"]: p for p in answer["places"]} if fits(answer, day) else {}


def make(
    answer: Mapping | None,
    day: date,
    now: datetime,
    names: Mapping[str, str],
    centers: Mapping[str, Center],
) -> dict:
    """The part before its check. A place that the rules did not look at can have a High, so it
    stops each rank."""
    rows = _rows(answer, day)
    items = [
        _item(rows[i], name, result_of(answer, i, day, now), now, centers)
        if i in rows
        else _bare(i, name, NOT_READ, HIGH_POSSIBLE)
        for i, name in _names(rows, names).items()
    ]
    if any(x["high"] for x in items):
        items = _without_ranks(items, RANK_HELD_BACK)
    elif any(x["rank"] != rows[x["place"]]["rank"] for x in items):
        items = _without_ranks(items, RANK_CHECK_FAILED)
    said = answer["call"]["text"] if rows else None
    # When the last rank ends in a kept answer, the sentence of that answer does not fit any more.
    if any(high_is_possible(row) for row in rows.values()):
        said = NO_CALL_TODAY
    of_gaps = answer["call"].get("may_apply", ()) if rows else ()
    still = [s for s in of_gaps if datetime.fromisoformat(s["valid_to"]) > now]
    return _part(items, day, said, _failed(answer), _sources(still, centers))


def high_is_possible(row: Mapping) -> bool:
    """A High that may apply at a place with gaps. An answer that does not say it may have one."""
    return bool(row.get("high_is_possible", row["incomplete"]))


def _failed(answer: Mapping | None) -> list[str]:
    return list((answer or {}).get("failed_checks") or ())


def _held_back(
    answer: Mapping | None, day: date, names: Mapping[str, str], why: str, failed: list[str]
) -> dict:
    """After a fault: each place with its reason, and no value. A High keeps its warning. Nobody
    knows what the fault hides, so there is never a call."""
    rows = _rows(answer, day)

    def high(i: str) -> str | None:
        if i not in rows:
            return HIGH_POSSIBLE
        if rows[i]["not_placed"]:
            return rows[i]["not_placed"]["text"]
        line = rows[i]["line"]
        return HIGH_NOT_PLACED if line and line["published"]["danger"] >= 4 else None

    items = [
        _bare(i, name, why, high(i), rows[i]["official_forecast"] if i in rows else None)
        for i, name in _names(rows, names).items()
    ]
    for item in items:
        if item["place"] in rows:
            item["reasons"] = _with_gap(item["reasons"], rows[item["place"]])
    return _part(items, day, NO_CALL_TODAY, failed)


def _no_list(day: date) -> dict:
    part = _part([], day, NO_CALL_TODAY)
    return {**part, "list_missing": LIST_MISSING}


def _of_day(day: date, now: datetime, ratings: Ratings) -> dict:
    try:
        names = dict(ratings.names.items())
    except Exception as e:  # noqa: BLE001  its text can hold the address
        log.warning("no list of places: %s", type(e).__name__)
        return _no_list(day)
    answer, why, failed = None, NOT_READ, []
    try:
        answer = ratings.of(day, now)
        why = CHECK_FAILED
        part = make(answer, day, now, names, ratings.centers)
        failed = backcountry_check.faults(part, answer, day, now, names, ratings.centers)
        if not failed:
            return part
        log.warning("a check of the list failed: %s", ", ".join(failed))
    except Exception as e:  # noqa: BLE001  its text can hold a level or a place
        log.warning("no list for a day: %s", type(e).__name__)
        failed = ["check_not_finished"] if why == CHECK_FAILED else ["inputs_not_loaded"]
    try:
        return _held_back(answer, day, names, why, failed)
    except Exception:  # noqa: BLE001  an answer that nobody can read holds nothing to show
        return _held_back(None, day, names, why, failed)


def for_page(days: Iterable[str], now: datetime, ratings: Ratings) -> dict[str, dict]:
    """The part of each ski day. Empty while the settings are off: then nobody asks."""
    if not ratings.setting.on:
        return {}
    return {text: _of_day(date.fromisoformat(text), now, ratings) for text in days}
