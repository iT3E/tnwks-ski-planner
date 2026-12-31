"""The second check on each result, before it goes out (ADR-106).

It reads the inputs again and does not use the functions of the rules. Each
fault has a name. One fault holds back every level, class and rank. A High
rating still stops the call, see view.py.
"""

import math
from collections.abc import Sequence
from datetime import date, datetime, timedelta

from ski_planner.backcountry.place import Inputs, Row
from ski_planner.rules import CENTERS
from ski_planner.skiday import MOUNTAIN_TIME


def _at(day: date, hour: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=MOUNTAIN_TIME)


def _danger_is_the_published_one(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> bool:
    if row.place.bands_proven is not True:
        return False
    seen = []
    for touch in row.place.touches:
        here = [x for x in inputs.levels if x.zone == touch.zone and x.band == touch.band]
        if not here or not {x.center for x in here} >= set(touch.centers):
            return False
        seen += here
    for x in seen:
        if x.valid_from > _at(ski_day, 7) or x.valid_to < _at(ski_day, 17):
            return False
        if x.valid_to - x.valid_from > timedelta(days=3):
            return False
        if x.valid_to <= now or not timedelta(0) <= now - x.read_at <= timedelta(hours=6):
            return False
        if not (x.center_name and x.rating and x.link and x.issued):
            return False
    return bool(seen) and row.line.danger == max(x.danger for x in seen)


def _class_is_hard_enough(row: Row, inputs: Inputs) -> bool:
    ground = inputs.terrain[row.place.id]
    if ground.cell_m != 30:
        return False
    height, width = len(ground.inside), len(ground.inside[0])

    def hardest(r: int, c: int) -> int | None:
        if not (0 <= r < height and 0 <= c < width):
            return None
        pair = (ground.v2[r][c], ground.v3[r][c])
        return None if None in pair else max(pair)

    cells = [(r, c) for r in range(height) for c in range(width) if ground.inside[r][c]]
    own = [hardest(r, c) for r, c in cells]
    if not own or None in own:
        return False
    needed = min(max(own), 3)
    if needed > 1 and not ground.max_slope_deg >= 25:
        return False  # the class and the slope contradict each other
    if needed == 1:
        # From edge to edge, a cell n steps away is (n - 1) x 30 m away.
        steps = [(abs(n) - 1) * 30 if n else 0 for n in range(-4, 5)]
        for r, c in cells:
            for i, down in enumerate(steps):
                for j, right in enumerate(steps):
                    if down * down + right * right < 120 * 120:
                        near = hardest(r + i - 4, c + j - 4)
                        if near is None or near > 1:
                            needed = 2
    return row.line.terrain_class in (1, 2, 3) and row.line.terrain_class >= needed


def _numbers(votes: Sequence, name: str) -> list[float]:
    values = [getattr(vote, name) for vote in votes]
    return [x for x in values if type(x) in (int, float) and math.isfinite(x)]


def _weather_is_complete(votes: Sequence, ski_day: date, now: datetime) -> bool:
    hours = (_at(ski_day - timedelta(days=3), 7), _at(ski_day, 17))
    names = ("snow_cm", "corrected_snow_cm", "water_mm", "rain_mm", "wind_kmh", "coldest_c")
    if any(len(_numbers(votes, name)) != len(votes) for name in names):
        return False
    for v in votes:
        if v.ski_day != ski_day or v.window != hours or v.read_at is None or v.run is None:
            return False
        if not timedelta(0) <= now - v.read_at <= timedelta(hours=12):
            return False
        if not timedelta(0) <= now - v.run <= timedelta(hours=24):
            return False
        if v.rain_mm > v.water_mm + 1:
            return False
        if v.water_mm - v.rain_mm > 1 and v.snow_cm <= 0:
            return False
    return {v.center for v in votes} == set(CENTERS)


def _missing_cautions(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> set[str]:
    """The cautions that the metric limits of the document ask for."""
    votes = inputs.votes.get(row.place.id, ())
    complete = _weather_is_complete(votes, ski_day, now)
    snow = _numbers(votes, "snow_cm") + _numbers(votes, "corrected_snow_cm")
    if not complete or min(_numbers(votes, "coldest_c")) < -5:
        snow += [1.5 * x for x in _numbers(votes, "water_mm")]
    most_snow = max(snow, default=0)
    most_wind = max(_numbers(votes, "wind_kmh"), default=0)
    needed = {
        "new_snow": most_snow >= 10,
        "much_new_snow": most_snow >= 30,
        "strong_wind": most_wind >= 40,
        "wind_moves_snow": most_wind >= 4 * 3.6 and (most_snow > 0 or not complete),
        "rain_on_snow": max(_numbers(votes, "rain_mm"), default=0) > 0,
        "weather_not_known": not complete,
    }
    if row.line is not None:
        ground = inputs.terrain[row.place.id]
        needed["steep_ground"] = ground.max_slope_deg >= 25
        needed["slope_above"] = ground.long_runout
    return {code for code, is_needed in needed.items() if is_needed} - {
        c.code for c in row.cautions
    }


def faults(rows: Sequence[Row], inputs: Inputs, ski_day: date, now: datetime) -> list[str]:
    found = []
    for row in rows:
        if "place_unreadable" in row.reasons and row.line is None and row.rank is None:
            continue
        if _missing_cautions(row, inputs, ski_day, now):
            found.append("caution_is_missing")
        if row.line is not None:
            if not _danger_is_the_published_one(row, inputs, ski_day, now):
                found.append("danger_is_not_the_published_one")
            if not _class_is_hard_enough(row, inputs):
                found.append("class_is_too_easy")
        if row.rank is None:
            continue
        if now >= _at(ski_day, 17):
            found.append("rank_for_a_past_day")
        if row.line is None or not 1 <= row.line.danger <= 3:
            found.append("rank_without_a_level_below_high")
        votes = inputs.votes.get(row.place.id, ())
        if row.reasons or not _weather_is_complete(votes, ski_day, now):
            found.append("rank_with_missing_data")
    ranked = [row for row in rows if row.rank is not None and row.line is not None]
    if ranked and any(row.high_not_placed for row in rows):
        found.append("rank_beside_a_high_that_has_no_place")
    for a in ranked:
        for b in ranked:
            worse = (a.line.danger, len(a.cautions)) > (b.line.danger, len(b.cautions))
            if worse and a.rank <= b.rank:
                found.append("rank_order")
    return sorted(set(found))
