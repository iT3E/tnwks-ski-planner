"""The second check on each result, before it goes out (ADR-106).

It reads the inputs again and does not use the functions of the rules, only what
is in shared.py. Each fault has a name. A fault of one place holds back the level
and the class of that place, and each rank. A fault of the whole list holds back
every level, class and rank. A High rating still stops the call, see view.py.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from ski_planner.backcountry import shared, slope_above
from ski_planner.backcountry.place import Inputs, Place, Row
from ski_planner.backcountry.shared import age, steepness, utc
from ski_planner.backcountry.terrain import Terrain
from ski_planner.skiday import MOUNTAIN_TIME

# The cautions that say something of our terrain. None shows without the class.
TERRAIN_CAUTIONS = {"steep_ground", "slope_from_18", "slope_above", "harder_terrain_near"}


@dataclass(frozen=True)
class Faults:
    places: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # by id
    whole: tuple[str, ...] = ()  # of the list, not of one place
    # The Highs of "high_is_not_seen", by id. They still have to stop the call.
    highs: Mapping[str, tuple] = field(default_factory=dict, repr=False)

    def names(self) -> list[str]:
        return sorted({*self.whole, *(x for found in self.places.values() for x in found)})


def _at(day: date, hour: int) -> datetime:
    return utc(datetime(day.year, day.month, day.day, hour, tzinfo=MOUNTAIN_TIME))


def _have_names(*names: object) -> bool:
    return all(isinstance(name, str) and bool(name.strip()) for name in names)


def _is_proven(place: Place) -> bool:
    """The zones and bands are proven, and the number of sources that nobody read is there."""
    number = place.sources_not_read
    has_number = isinstance(number, int) and not isinstance(number, bool) and number >= 0
    return place.bands_proven is True and has_number


def _is_incomplete(place: Place) -> bool:
    """It names its center and no zone, and the join says that only a drawing is missing."""
    is_bare = not place.touches and place.bands_proven is False
    return is_bare and place.forecast == "published" and place.incomplete is True


def _has_no_center(place: Place, now: datetime) -> bool:
    """No center has a forecast here, with a source that was read since the last 1 October."""
    proof = place.no_center_proof
    if place.forecast != "none" or place.touches or proof is None:
        return False
    today = now.astimezone(MOUNTAIN_TIME).date()
    start = date(today.year - (today.month < 10), 10, 1)
    is_new = type(proof.read_on) is date and start <= proof.read_on <= today
    has_source = isinstance(proof.source, str) and proof.source.lower().startswith("https://")
    return is_new and has_source and proof.outside_all_zones is True


def _danger_is_the_published_one(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> bool:
    if not _is_proven(row.place):
        return False
    seen = []
    # Without the readings that are over, or that start when the day is over.
    zones = {touch.zone for touch in row.place.touches}
    bands = {(touch.zone, touch.band) for touch in row.place.touches}
    # A reading of a band that is known and not touched says nothing here.
    mine = [
        x
        for x in inputs.levels
        if x.zone in zones and (x.band not in shared.BANDS or (x.zone, x.band) in bands)
    ]
    live = [x for x in mine if utc(x.valid_to) > now and utc(x.valid_from) < _at(ski_day, 17)]
    if any(x.band not in shared.BANDS for x in live):
        return False
    for touch in row.place.touches:
        here = [x for x in live if x.zone == touch.zone and x.band == touch.band]
        if not here or not {x.center for x in here} >= set(touch.centers):
            return False
        seen += here
    for x in seen:
        if utc(x.valid_from) > _at(ski_day, 7) or utc(x.valid_to) < _at(ski_day, 17):
            return False
        if age(x.valid_from, x.valid_to) > timedelta(days=3):
            return False
        if not timedelta(0) <= age(x.read_at, now) <= timedelta(hours=6):
            return False
        if not x.latest_now or age(x.read_at, x.latest_now) > timedelta(hours=6):
            return False
        if not timedelta(0) <= age(x.issued, now) <= timedelta(days=3):
            return False
        if not (
            _have_names(x.center, x.zone) and x.center_name and x.rating and x.link and x.issued
        ):
            return False
    return bool(seen) and row.line.danger == max(x.danger for x in seen)


def _hardest(ground: Terrain) -> tuple[int, bool] | None:
    """The hardest cell of the place, and if a cell that is not simple, or has no
    value, is less than 120 m away. None when a cell of the place has no value."""
    height, width = len(ground.inside), len(ground.inside[0])

    def hardest(r: int, c: int) -> int | None:
        if not (0 <= r < height and 0 <= c < width):
            return None
        pair = (ground.v2[r][c], ground.v3[r][c])
        return None if None in pair else max(pair)

    cells = [(r, c) for r in range(height) for c in range(width) if ground.inside[r][c]]
    own = [hardest(r, c) for r, c in cells]
    if not own or None in own:
        return None
    # From edge to edge, a cell n steps away is (n - 1) x 30 m away.
    steps = [(abs(n) - 1) * 30 if n else 0 for n in range(-4, 5)]
    near = [
        hardest(r + i - 4, c + j - 4)
        for r, c in cells
        for i, down in enumerate(steps)
        for j, right in enumerate(steps)
        if down * down + right * right < 120 * 120
    ]
    return min(max(own), 3), None in near or max(near) > 1


def _slope_above(ground: Terrain) -> str:
    """A runout is a yes. Else the answer of the rule counts after its check only."""
    runouts = (ground.runout_v2, ground.runout_v3)
    if any(x is True for x in runouts):
        return "yes"
    # 0 is no answer of ours, and Python takes it for False.
    can_read = all(x is None or x is False for x in runouts)
    is_used = slope_above.CHECK == "passed" and can_read
    is_used = is_used and ground.slope_above_from_deg == 16  # an answer with the old limit is old
    return ground.slope_above if is_used and ground.slope_above in ("yes", "no") else "not known"


def _slope_state_is_wrong(row: Row, ground: Terrain) -> bool:
    """What the page says about the slope above, and why the place has no rank."""
    if slope_above.CHECK != "passed":
        right = "not_checked"
    else:
        right = "not_known" if _slope_above(ground) == "not known" else "known"
    return row.slope_state != right or (
        right != "known" and f"slope_above_{right}" not in row.reasons
    )


def _class_is_hard_enough(row: Row, inputs: Inputs) -> bool:
    ground = inputs.terrain[row.place.id]
    found = _hardest(ground)
    if ground.cell_m != 30 or found is None:
        return False
    model, is_near = found
    if ground.max_slope_way != "plane or steepest line, cells of 10 m":
        return False  # a slope of the plane alone can hide a step
    if not 0 <= ground.max_slope_deg <= 90:
        return False
    # The class and the slope contradict each other, and no slope above explains it.
    if (
        model > 1
        and _slope_above(ground) == "no"
        and steepness(ground.max_slope_deg) < {2: 18, 3: 25}[model]
    ):
        return False
    needed = 2 if model == 1 and is_near else model
    return row.line.terrain_class in (1, 2, 3) and row.line.terrain_class >= needed


def _numbers(votes: Sequence, name: str) -> list[float]:
    values = [getattr(vote, name) for vote in votes]
    return [x for x in values if type(x) in (int, float) and math.isfinite(x)]


def _winds(votes: Sequence) -> list[float]:
    """At 10 m, and at the height of the place where a vote has it."""
    return _numbers(votes, "wind_kmh") + _numbers(votes, "wind_at_height_kmh")


def _weather_is_complete(votes: Sequence, ski_day: date, now: datetime) -> bool:
    hours = (_at(ski_day - timedelta(days=3), 7), _at(ski_day, 17))
    names = ("snow_cm", "corrected_snow_cm", "water_mm", "rain_mm", "wind_kmh", "coldest_c")
    if any(len(_numbers(votes, name)) != len(votes) for name in names):
        return False
    for v in votes:
        if v.ski_day != ski_day or v.window != hours or v.read_at is None or v.run is None:
            return False
        if not timedelta(0) <= age(v.read_at, now) <= timedelta(hours=12):
            return False
        if not timedelta(0) <= age(v.run, now) <= timedelta(hours=24):
            return False
        if v.rain_mm > v.water_mm + 1:
            return False
        if v.water_mm - v.rain_mm > 1 and v.snow_cm <= 0:
            return False
    return shared.all_centers_voted(votes)


def _is_cold(votes: Sequence) -> bool:
    """The coldest hour of all votes is 23.0 F or less with one decimal, so below 23.05 F.
    That is about -4.973 C. Our own numbers, and no call of the rule."""
    return min(_numbers(votes, "coldest_c")) * 9 / 5 + 32 < 23.05


def _water_is_snow(votes: Sequence, ski_day: date, now: datetime) -> bool:
    return not _weather_is_complete(votes, ski_day, now) or _is_cold(votes)


def _snow_of_votes(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> list[float]:
    votes = inputs.votes.get(row.place.id, ())
    snow = _numbers(votes, "snow_cm") + _numbers(votes, "corrected_snow_cm")
    if _water_is_snow(votes, ski_day, now):
        snow += [1.5 * x for x in _numbers(votes, "water_mm")]
    return snow


def _known_snow(row: Row, inputs: Inputs) -> list[float]:
    """Of the hours that a vote with a gap still has. Their water is snow when one of them, or
    any vote, is at 23 F or less, and when a temperature is missing or can not be true."""
    votes = inputs.votes.get(row.place.id, ())
    of_votes = _numbers(votes, "coldest_c")
    parts = inputs.at_least.get(row.place.id, ())
    snow = _numbers(parts, "snow_cm")
    for part in parts:
        own = [x for x in _numbers((part,), "coldest_c") if -90 <= x <= 60]
        if not own or min(own + of_votes) * 9 / 5 + 32 < 23.05:
            snow += [1.5 * x for x in _numbers((part,), "water_mm")]
    return snow


def _snow_is_too_low(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> bool:
    """A caution for snow with a lower number than a vote or the known hours give. Half of
    the last decimal is the rounding."""
    snow = _snow_of_votes(row, inputs, ski_day, now) + _known_snow(row, inputs)
    most = max(snow, default=0)
    shown = [c.value for c in row.cautions if c.code in ("new_snow", "much_new_snow")]
    return any(x is None or float(x) < most / 2.54 - 0.051 for x in shown)


def _missing_cautions(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> set[str]:
    """The cautions that the metric limits of the document ask for."""
    votes = inputs.votes.get(row.place.id, ())
    complete = _weather_is_complete(votes, ski_day, now)
    most_snow = max(_snow_of_votes(row, inputs, ski_day, now), default=0)
    # The snow of the known hours is no vote, so it is not in "complete" or in the wind.
    with_parts = max(most_snow, *_known_snow(row, inputs), 0)
    most_wind = max(_winds(votes), default=0)
    needed = {
        "new_snow": with_parts >= 10,
        "much_new_snow": with_parts >= 30,
        "strong_wind": most_wind >= 40,
        "wind_moves_snow": most_wind >= 4 * 3.6 and (most_snow > 0 or not complete),
        "rain_on_snow": max(_numbers(votes, "rain_mm"), default=0) > 0,
        "weather_not_known": not complete,
    }
    if row.line is not None and row.line.terrain_class is not None:
        ground = inputs.terrain[row.place.id]
        slope = steepness(ground.max_slope_deg)
        needed["steep_ground"] = slope >= 25
        needed["slope_from_18"] = 18 <= slope < 25
        needed["slope_above"] = _slope_above(ground) == "yes"
        found = _hardest(ground)
        needed["harder_terrain_near"] = shared.HARDER_NEAR_ADDS_A_CAUTION and (
            found is None or found[1]
        )
    return {code for code, is_needed in needed.items() if is_needed} - {
        c.code for c in row.cautions
    }


# The unit, the limit and the first words of the source of each caution (Appendix B).
CAUTIONS = {
    "new_snow": ("in", 3.9, "Swiss avalanche leaflet"),
    "much_new_snow": ("in", 11.8, "Swiss avalanche leaflet"),
    "strong_wind": ("mph", 24.8, "Swiss avalanche leaflet"),
    "wind_moves_snow": ("mph", 8.9, "Li and Pomeroy"),
    "rain_on_snow": ("in", 0, "Our own rule"),
    "steep_ground": ("degrees", 25, "Perla"),
    "slope_from_18": ("degrees", 18, "Our own rule"),
    "slope_above": ("", None, "Our own rule"),
    "harder_terrain_near": ("", None, "Our own rule"),
    "weather_not_known": ("hours", 12, "Our own rule"),
}


def _cautions_are_wrong(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> bool:
    """A value that is not the highest one of the votes in US units, or a wrong unit, limit
    or source. Half of the last decimal is the rounding."""
    votes = inputs.votes.get(row.place.id, ())
    wind = max(_winds(votes), default=0) / 1.609344
    rain = max(_numbers(votes, "rain_mm"), default=0) / 25.4
    snow = _snow_of_votes(row, inputs, ski_day, now) + _known_snow(row, inputs)
    for caution in row.cautions:
        unit, limit, source = CAUTIONS[caution.code]
        shown = None if caution.limit is None else float(caution.limit)
        if caution.unit != unit or shown != limit or not caution.source.startswith(source):
            return True
        if caution.votes is not None and not 0 <= caution.votes <= len(votes):
            return True
        value = None if caution.value is None else float(caution.value)
        if unit in ("", "hours"):
            if value is not None:
                return True
        elif value is None:
            return True
        elif unit == "mph":
            if abs(value - wind) > 0.051:
                return True
        elif unit == "degrees":
            if caution.value != steepness(inputs.terrain[row.place.id].max_slope_deg):
                return True
        elif caution.code == "rain_on_snow":
            if abs(value - rain) > 0.0101:
                return True
        elif value > max(snow, default=0) / 2.54 + 0.051:  # too low: _snow_is_too_low
            return True
    return False


def _new_snow_is_wrong(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> bool:
    """The number on the line. It needs all five votes, it is the highest one, and a caution
    for snow has the same number. What is named as counted in it must give this number, and
    more than the snow of the votes. Half of the last decimal is the rounding."""
    votes = inputs.votes.get(row.place.id, ())
    codes = {c.code for c in row.cautions}
    counts = row.new_snow_counts
    if row.new_snow is None:
        return "weather_not_known" not in codes or counts is not None
    if "weather_not_known" in codes or not _weather_is_complete(votes, ski_day, now):
        return True
    of_snow = max([*_numbers(votes, "snow_cm"), *_numbers(votes, "corrected_snow_cm")])
    of_known = _known_snow(row, inputs)
    most = {None: of_snow, "known_hours": max(of_known, default=0)}
    if _is_cold(votes):
        most["cold_water"] = 1.5 * max(_numbers(votes, "water_mm"))
    if counts not in most or (counts is not None and most[counts] <= of_snow):
        return True
    if any(abs(float(row.new_snow) - x / 2.54) > 0.051 for x in (most[counts], max(most.values()))):
        return True
    return any(
        c.value != row.new_snow for c in row.cautions if c.code in ("new_snow", "much_new_snow")
    )


def _of_place(row: Row, inputs: Inputs, ski_day: date, now: datetime) -> list[str]:
    is_bare = row.line is None and row.rank is None and row.new_snow is None
    if "place_unreadable" in row.reasons and is_bare:
        return []
    found = []
    if row.place.incomplete is True and (row.line is not None or row.rank is not None):
        found.append("level_at_an_incomplete_place")
    if ("place_incomplete" in row.reasons) != _is_incomplete(row.place):
        found.append("incomplete_is_wrong")
    if _new_snow_is_wrong(row, inputs, ski_day, now):
        found.append("new_snow_is_wrong")
    if _missing_cautions(row, inputs, ski_day, now):
        found.append("caution_is_missing")
    if _snow_is_too_low(row, inputs, ski_day, now):
        found.append("snow_is_too_low")
    if _cautions_are_wrong(row, inputs, ski_day, now):
        found.append("caution_is_wrong")
    if row.line is not None:
        if not _danger_is_the_published_one(row, inputs, ski_day, now):
            found.append("danger_is_not_the_published_one")
        if row.line.terrain_class is None:
            if TERRAIN_CAUTIONS & {c.code for c in row.cautions} or row.line.found.cells:
                found.append("terrain_without_a_class")
        else:
            if not _class_is_hard_enough(row, inputs):
                found.append("class_is_too_easy")
            if _slope_state_is_wrong(row, inputs.terrain[row.place.id]):
                found.append("slope_above_state_is_wrong")
    if row.rank is None:
        return found
    if now >= _at(ski_day, 17):
        found.append("rank_for_a_past_day")
    if row.line is None or not 1 <= row.line.danger <= 3:
        found.append("rank_without_a_level_below_high")
    if row.line is None or row.line.terrain_class is None:
        found.append("rank_without_a_class")
    else:
        ground = inputs.terrain[row.place.id]
        if slope_above.CHECK != "passed" or _slope_above(ground) == "not known":
            found.append("rank_with_slope_above_not_known")
    votes = inputs.votes.get(row.place.id, ())
    if row.reasons or not _weather_is_complete(votes, ski_day, now):
        found.append("rank_with_missing_data")
    return found


def _touched(row: Row) -> tuple[set[tuple], list[tuple]]:
    """Each touched zone with each of its centers, and each with its band. Both are empty when
    nobody can read the list."""
    try:
        touches = row.place.touches
        pairs = {(center, touch.zone) for touch in touches for center in touch.centers}
        return pairs, [(touch.zone, touch.band) for touch in touches]
    except (TypeError, AttributeError):
        return set(), []


def _shows_a_high(row: Row) -> bool:
    """In any way: by its line, or by the warning of a High that has no place. Only here. The
    words that a High may apply count for an incomplete place alone: they stop no rank."""
    if row.high_may_apply and _is_incomplete(row.place):
        return True
    return bool(row.high_not_placed) or (row.line is not None and row.line.danger >= 4)


def _unseen_highs(
    rows: Sequence[Row], inputs: Inputs, ski_day: date, now: datetime
) -> dict[str, tuple]:
    """The places whose row shows no High, each with the Highs that can be theirs: one in a zone
    and band of the place, or one under a new name. A new name can be there when a center has no
    reading of a zone that the place touches, and a High in a zone that no place of ours has from
    it. A place whose zones are not proven can have each High of its centers, and with no center
    that we know, each one. Only a High with clear times counts here."""
    read, highs = set(), []
    for x in inputs.levels:
        try:
            is_clear = utc(x.valid_from) < utc(x.valid_to)
            is_apart = utc(x.valid_to) <= now or utc(x.valid_from) >= _at(ski_day, 17)
        except (TypeError, AttributeError, OverflowError):
            is_clear = is_apart = False
        try:
            if x.newest_not_read is False and not (is_clear and is_apart):
                read.add((x.center, x.zone))
                if is_clear and x.danger in (4, 5):
                    highs.append(x)
        except TypeError:  # a name that is a list
            continue
    touched = set().union(*(_touched(row)[0] for row in rows))
    new_names = [x for x in highs if (x.center, x.zone) not in touched]
    found = {}
    for row in rows:
        if _shows_a_high(row):
            continue
        pairs, bands = _touched(row)
        unread = {center for center, _ in pairs - read}
        mine = [x for x in highs if (x.zone, x.band) in bands]
        mine += [x for x in new_names if x.center in unread and x not in mine]
        if not (bands and _is_proven(row.place)) and not _has_no_center(row.place, now):
            centers = {center for center, _ in pairs}
            mine = [x for x in highs if not centers or x.center in centers or x in mine]
        if mine:
            found[row.place.id] = tuple(mine)
    return found


def faults(rows: Sequence[Row], inputs: Inputs, ski_day: date, now: datetime) -> Faults:
    now = utc(now)
    places = {}
    for row in rows:
        try:
            found = _of_place(row, inputs, ski_day, now)
        except Exception:  # noqa: BLE001  the text of the error can hold a value
            found = ["check_not_finished"]
        if found:
            places[row.place.id] = tuple(found)
    unseen = _unseen_highs(rows, inputs, ski_day, now)
    for place_id in unseen:
        places[place_id] = (*places.get(place_id, ()), "high_is_not_seen")
    whole = set()
    ranked = [row for row in rows if row.rank is not None and row.line is not None]
    if ranked and any(row.high_not_placed for row in rows):
        whole.add("rank_beside_a_high_that_has_no_place")
    for a in ranked:
        for b in ranked:
            worse = (a.line.danger, len(a.cautions)) > (b.line.danger, len(b.cautions))
            if worse and a.rank <= b.rank:
                whole.add("rank_order")
    return Faults(places, tuple(sorted(whole)), unseen)
