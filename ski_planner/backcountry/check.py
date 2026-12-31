"""The second check on each result, before it goes out (ADR-106).

It reads the inputs again and does not use the functions of the rules. Each
fault has a name. One fault holds back every level, class and rank.
"""

from collections.abc import Sequence
from datetime import date, datetime, timedelta

from ski_planner.backcountry.place import Inputs, Row
from ski_planner.rules import CENTERS
from ski_planner.skiday import MOUNTAIN_TIME


def _danger_is_the_published_one(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> bool:
    seen = []
    for touch in row.place.touches:
        here = [x for x in inputs.levels if x.zone == touch.zone and x.band == touch.band]
        if not here or not {x.center for x in here} >= set(touch.centers):
            return False
        seen += here
    for x in seen:
        start = x.valid_from.astimezone(MOUNTAIN_TIME)
        end = x.valid_to.astimezone(MOUNTAIN_TIME)
        if (start.date(), start.hour * 60 + start.minute) > (ski_day, 7 * 60):
            return False
        if (end.date(), end.hour) < (ski_day, 17):
            return False
        if x.valid_to <= now or not timedelta(0) <= now - x.read_at <= timedelta(hours=6):
            return False
        if not (x.center_name and x.rating and x.link and x.issued):
            return False
    return bool(seen) and row.line.danger == max(x.danger for x in seen)


def _class_is_hard_enough(row: Row, inputs: Inputs) -> bool:
    ground = inputs.terrain[row.place.id]
    raw = [
        (ground.v2[r][c], ground.v3[r][c])
        for r, marks in enumerate(ground.inside)
        for c, mark in enumerate(marks)
        if mark
    ]
    if not raw or any(a is None or b is None for a, b in raw):
        return False
    hardest = max(max(pair) for pair in raw)
    return row.line.terrain_class in (1, 2, 3) and row.line.terrain_class >= min(hardest, 3)


def faults(rows: Sequence[Row], inputs: Inputs, ski_day: date, now: datetime) -> list[str]:
    found = []
    for row in rows:
        if row.line is not None:
            if not _danger_is_the_published_one(row, inputs, ski_day, now):
                found.append("danger_is_not_the_published_one")
            if not _class_is_hard_enough(row, inputs):
                found.append("class_is_too_easy")
        if row.rank is None:
            continue
        if row.line is None or not 1 <= row.line.danger <= 3:
            found.append("rank_without_a_level_below_high")
        votes = inputs.votes.get(row.place.id, ())
        fresh = {v.center for v in votes if timedelta(0) <= now - v.read_at <= timedelta(hours=12)}
        if row.reasons or fresh != set(CENTERS):
            found.append("rank_with_missing_data")
    ranked = [row for row in rows if row.rank is not None and row.line is not None]
    for a in ranked:
        for b in ranked:
            worse = (a.line.danger, len(a.cautions)) > (b.line.danger, len(b.cautions))
            if worse and a.rank <= b.rank:
                found.append("rank_order")
    return sorted(set(found))
