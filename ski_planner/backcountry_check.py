"""The second check on the backcountry list of the page (backcountry_page.py).

It reads the finished part and the answer of the rules, and uses no function of the module that
made it. Each fault has a name. One fault, and no place of the day has a value or a rank.
"""

from collections.abc import Iterable, Mapping
from datetime import date, datetime

from ski_planner.backcountry.view import HIGH_NOT_PLACED, HIGH_POSSIBLE
from ski_planner.places import Center

WORDS = {1: "Low", 2: "Moderate", 3: "Considerable", 4: "High", 5: "Extreme"}
LISTS = ("ranked", "high_or_extreme", "not_ranked")
# The unit of each caution with a value. None of them is metric.
UNITS = {
    "new_snow": "in",
    "much_new_snow": "in",
    "strong_wind": "mph",
    "wind_moves_snow": "mph",
    "rain_on_snow": "in",
    "steep_ground": "degrees",
    "slope_from_18": "degrees",
}
OF_TERRAIN = {"steep_ground", "slope_from_18", "slope_above", "harder_terrain_near"}
OF_SNOW = {"new_snow", "much_new_snow"}
OF_A_CREDIT = (
    *("center", "zone", "band", "rating", "danger"),
    *("issued_at", "valid_from", "valid_to", "read_at", "url"),
)


# The names of the rules that the page has under another name.
RENAMED = {"issued": "issued_at", "link": "url"}


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _class(land: Mapping | None) -> str | None:
    return (land or {}).get("class")


def _of_credit(published: Mapping, now: datetime, centers: Mapping[str, Center]) -> Iterable[str]:
    credits = published["credits"]
    fixed = [c.name for c in centers.values()]
    if (
        not credits
        or any(not c.get(k) for c in credits for k in OF_A_CREDIT)
        or any(c["center"] not in fixed or _at(c["valid_to"]) <= now for c in credits)
    ):
        yield "credit_has_a_gap"
    elif max(c["danger"] for c in credits) != published["danger"]:
        yield "danger_is_not_the_published_one"


def _as_shown(source: Mapping) -> dict:
    return {RENAMED.get(key, key): value for key, value in source.items()}


def _of_ends(item: Mapping, row: Mapping | None) -> Iterable[str]:
    """Each time, link, conflict and credit is the one of the rules. The page takes a rating
    away by these times. A place with no rating or no rank has no end of one."""
    row = row or {}
    published = item["published"]
    line = (published and row.get("line")) or {}
    if item["remove_after"] != line.get("remove_after"):
        yield "end_is_not_of_the_rules"
    if item["remove_rank_after"] != (line.get("remove_rank_after") if item["rank"] else None):
        yield "end_is_not_of_the_rules"
    if item["conflicts"] != line.get("conflicts", []):
        yield "conflict_is_not_of_the_rules"
    if item["official_forecast"] != row.get("official_forecast"):
        yield "link_is_not_of_the_rules"
    if published:
        of_rules = line.get("published") or {"credits": []}
        if any(published[key] != of_rules.get(key) for key in ("valid_from", "valid_to")):
            yield "end_is_not_of_the_rules"
        if published["credits"] != [_as_shown(c) for c in of_rules["credits"]]:
            yield "credit_is_not_of_the_rules"


def _of_high(item: Mapping, row: Mapping | None, centers: Mapping[str, Center]) -> Iterable[str]:
    """The warning of a High: the one of the rules, or the one for a place that they did not
    look at, or for a High whose rating can not show. "high_is_missing" is its own fault."""
    high = item["high"]
    if not high:
        return
    text, link, sources = None, None, []
    if row is None:
        text = HIGH_POSSIBLE
    elif row["not_placed"]:
        was = row["not_placed"]
        text, link = was["text"], was["official_forecast"]
        fixed = [c.name for c in centers.values()]
        sources = [_as_shown(s) for s in was["sources"] if s["center"] in fixed]
    elif row["line"] and row["line"]["published"]["danger"] >= 4 and not item["published"]:
        text = HIGH_NOT_PLACED
    if high != {"text": text, "official_forecast": link, "sources": sources}:
        yield "high_is_not_of_the_rules"


def _of_cautions(item: Mapping, row: Mapping) -> Iterable[str]:
    has_class = bool(_class(item["terrain"]))
    needed = [c for c in row["cautions"] if has_class or c["code"] not in OF_TERRAIN]
    there = {c["code"]: c for c in item["cautions"]}
    if any(c["code"] not in there for c in needed):
        yield "caution_is_missing"
    if len(there) != len(item["cautions"]) or len(there) > len(needed):
        yield "caution_is_not_of_the_rules"
    for c in needed:
        mine = there.get(c["code"], c)
        if any(mine[k] != c[k] for k in ("name", "reason", "value", "limit", "votes")):
            yield "caution_is_not_of_the_rules"
        if not mine["source"] or mine["source"] != c["source"] or not mine["ours"]:
            yield "caution_has_no_source"
        unit = UNITS.get(c["code"])
        if (mine["value"] is not None) != (unit is not None) or (unit and mine["unit"] != unit):
            yield "caution_unit"
    if item["no_caution"] and (item["cautions"] or not has_class):
        yield "calm_beside_a_caution"


def _of_new_snow(item: Mapping, row: Mapping, now: datetime) -> Iterable[str]:
    snow = item["new_snow"]
    value, end = snow["value"], snow["remove_after"]
    if value is not None and value != row["new_snow"]["value"]:
        yield "new_snow_is_not_of_the_rules"
    if snow["unit"] != "in":
        yield "new_snow_unit"
    # It is an upper number, and the words must say so and name what is counted in it.
    of_rules = row["new_snow"]
    counted = snow["counted"]
    if value is None:
        words_fit = "not known" in snow["text"] and counted is None
    else:
        words_fit = (
            "upper number" in snow["text"]
            and snow["text"] == of_rules["text"]
            and counted == of_rules["counted"]
            and (counted is None or bool(counted["text"]))
        )
    if not words_fit:
        yield "new_snow_words"
    if (value is None) != (end is None) or (end and _at(end) <= now):
        yield "new_snow_has_no_end"
    # 3.9 in is the limit of the caution.
    of_cautions = {c["value"] for c in item["cautions"] if c["code"] in OF_SNOW}
    if value is not None and of_cautions != ({value} if value >= 3.9 else set()):
        yield "new_snow_is_not_of_the_caution"


def _of_terrain(item: Mapping, line: Mapping) -> Iterable[str]:
    land = item["terrain"]
    if not item["published"]:
        if land:
            yield "class_without_a_danger"
        return
    if not _class(land):
        if not (land or {}).get("not_known"):
            yield "class_is_not_of_the_rules"
        return
    if land["class"] != _class(line["terrain"]):
        yield "class_is_not_of_the_rules"
    if not (land.get("ours") and land.get("notes") and item["ours"]):
        yield "class_is_not_marked_as_ours"
    slope = land["slope_above"]
    is_known = slope["state"] == "known"
    if not is_known and not slope["notice"]:
        yield "slope_notice_is_missing"
    # "Known" stands with no reason of the slope, and with the notice of its caution only.
    has_caution = any(c["code"] == "slope_above" for c in item["cautions"])
    has_reason = any(r["code"].startswith("slope_above") for r in item["reasons"])
    notice = "Slope above" if has_caution else None
    if is_known == has_reason or (is_known and slope["notice"] != notice):
        yield "slope_contradicts_itself"


def _of_rank(item: Mapping, row: Mapping, now: datetime) -> Iterable[str]:
    """Only for a place in the ranked list."""
    danger = (item["published"] or {}).get("danger")
    land = item["terrain"]
    if item["rank"] is None or item["rank"] != row["rank"]:
        yield "rank_is_not_of_the_rules"
    if danger not in (1, 2, 3):
        yield "rank_without_a_level_below_high"
    if not _class(land) or land["slope_above"]["state"] != "known":
        yield "rank_without_a_class"
    if item["reasons"] or any(c["code"] == "weather_not_known" for c in item["cautions"]):
        yield "rank_with_a_reason"
    if not item["remove_rank_after"] or _at(item["remove_rank_after"]) <= now:
        yield "rank_with_no_end"


def _of_item(item: Mapping, where: str, row: Mapping | None, now: datetime, centers) -> list[str]:
    found = []
    if len(item["notes"]) != 2 or not all(item["notes"]):
        found.append("note_is_missing")
    if where != "ranked":
        if item["rank"] is not None:
            found.append("rank_outside_the_list")
        if where == "not_ranked" and not any(r["text"] for r in item["reasons"]):
            found.append("no_reason")
    found += [*_of_ends(item, row), *_of_high(item, row, centers)]
    if row is None:
        shown = item["published"] or item["terrain"] or item["cautions"]
        if shown or item["new_snow"]["value"] is not None or not item["high"]:
            found.append("value_without_an_answer")
        return found
    line = row["line"] or {}
    published = item["published"]
    danger = published["danger"] if published else 0
    was = line["published"]["danger"] if line else 0
    if (was >= 4 and danger < 4 or row["not_placed"]) and not item["high"]:
        found.append("high_is_missing")
    if (where == "high_or_extreme") != (danger >= 4 and bool(_class(item["terrain"]))):
        found.append("high_in_the_wrong_list")
    if published:
        if danger != was:
            found.append("danger_is_not_the_published_one")
        if published["word"] != WORDS.get(danger):
            found.append("word_is_not_of_the_danger")
        found += _of_credit(published, now, centers)
    found += _of_terrain(item, line)
    found += _of_cautions(item, row)
    found += _of_new_snow(item, row, now)
    if where == "ranked":
        found += _of_rank(item, row, now)
    return found


def _of_order(ranked: list[Mapping]) -> Iterable[str]:
    keys = [((x["published"] or {}).get("danger", 9), len(x["cautions"])) for x in ranked]
    right = [1 + sum(other < key for other in keys) for key in keys]
    if keys != sorted(keys) or [x["rank"] for x in ranked] != right:
        yield "rank_order"


def _of_call(part: Mapping, items: list[Mapping]) -> Iterable[str]:
    call = part["call"]
    warned = any(x["high"] for x in items)
    is_high = warned or any(x["published"] and x["published"]["danger"] >= 4 for x in items)
    if part["ranked"] and warned:
        yield "rank_beside_a_possible_high"
    if bool(part["ranked"]) != call["text"].startswith("Lowest published danger first"):
        yield "call_is_wrong"
    if is_high and not part["ranked"] and call["text"] != "No call for this day":
        yield "call_is_wrong"
    if part["ranked"] or part["high_or_extreme"]:
        shown = [c for x in items if x["published"] for c in x["published"]["credits"]]
        if not call["ours"] or any(c not in call["credits"] for c in shown):
            yield "call_has_no_credit"


def _placed(sources: Iterable[Mapping], link: str) -> list[tuple]:
    return sorted((s["center"], s["zone"], s["band"], s["valid_to"], s[link]) for s in sources)


def _expected(
    answer: Mapping | None, part: Mapping, now: datetime, centers: Mapping[str, Center]
) -> list[tuple]:
    """With no call, each High of the rules that may apply at a place with gaps, until its end."""
    if not answer or part["call"]["text"] != "No call for this day":
        return []
    known = [c.name for c in centers.values()]
    left = [s for s in answer["call"].get("may_apply", ()) if s["center"] in known]
    return _placed((s for s in left if now < _at(s["valid_to"])), "link")


def faults(
    part: Mapping,
    answer: Mapping | None,
    day: date,
    now: datetime,
    names: Mapping[str, str],
    centers: Mapping[str, Center],
) -> list[str]:
    """The names of the faults, and never a value or a place."""
    is_for_day = bool(answer) and answer["state"] == "on" and answer["ski_day"] == str(day)
    rows = {p["id"]: p for p in answer["places"]} if is_for_day else {}
    placed = [(x, where) for where in LISTS for x in part[where]]
    items = [x for x, _ in placed]
    ids = [x["place"] for x in items]
    found: set[str] = set()
    if set(ids) != {*rows, *names}:
        found.add("place_is_missing")
    if len(ids) != len(set(ids)):
        found.add("place_is_there_twice")
    for item, where in placed:
        if item["name"] != (names.get(item["place"]) or item["place"]):
            found.add("name_is_wrong")
        found.update(_of_item(item, where, rows.get(item["place"]), now, centers))
    found.update(_of_order(part["ranked"]))
    found.update(_of_call(part, items))
    possible = any(r.get("high_is_possible", r["incomplete"]) for r in rows.values())
    if possible and not part["ranked"] and part["call"]["text"] != "No call for this day":
        found.add("call_is_wrong")
    beside = part["call"]["sources"]
    if _placed(beside, "url") != _expected(answer if rows else None, part, now, centers):
        found.add("call_source_is_wrong")
    if any("danger" in s or "rating" in s for s in beside):
        found.add("call_source_has_a_level")
    if any(s["center"] not in (part["call"]["ours"] or "") for s in beside):
        found.add("call_has_no_credit")
    ends = [x[k] for x in items for k in ("remove_after", "remove_rank_after") if x[k]]
    ends += [c["valid_to"] for x in items if x["published"] for c in x["published"]["credits"]]
    ends += [x["new_snow"]["remove_after"] for x in items if x["new_snow"]["remove_after"]]
    ends += [s["valid_to"] for x in items if x["high"] for s in x["high"]["sources"]]
    ends += [s["valid_to"] for s in beside]
    if ends and not (part["good_until"] and _at(part["good_until"]) <= min(map(_at, ends))):
        found.add("end_is_too_late")
    return sorted(found)


def tie_faults(
    ties: Iterable[Mapping], part: Mapping, longest: Mapping[str, int | None]
) -> list[str]:
    """The same for the order inside one rank number (backcountry_ties.py)."""
    ties = list(ties)
    numbers = {x["place"]: x["rank"] for x in part["ranked"]}
    of_all = list(numbers.values())
    there = [p for tie in ties for p in (*tie["places"], *tie["not_known"])]
    found = set()
    if sorted(there) != sorted(p for p, n in numbers.items() if of_all.count(n) > 1):
        found.add("tie_is_not_whole")
    of_ties = [{numbers.get(p) for p in (*t["places"], *t["not_known"])} for t in ties]
    if any(len(n) != 1 for n in of_ties) or len(set().union(*of_ties)) != len(ties):
        found.add("order_crosses_a_rank")
    for tie in ties:
        minutes = [longest.get(p) for p in tie["places"]]
        if None in minutes:
            found.add("drive_is_guessed")
        elif minutes != sorted(minutes):
            found.add("not_by_the_longest_drive")
        if any(longest.get(p) is not None for p in tie["not_known"]):
            found.add("known_drive_is_left_out")
    return sorted(found)
