"""The fixed texts (rules 2, 4 and 6). The words that no text may have are in
ski_planner/forbidden_words.py."""

OFF_CALL = "No call. Read the official forecast"
NO_CALL_TODAY = "No call today"
NOT_OUT = "The forecast for this day is not out yet"
DAY_IS_OVER = "This ski day is over"
NO_RANK = "No rank. The data for a rank is missing. Read the official forecast"
RANKED = "Lowest published danger first, then the fewest cautions. This is not a permission to go"

CLASS_NOTES = ("Model output, no field check", "Simple terrain can still avalanche")
WEAK_LAYER = "This app cannot see a hidden weak layer in the snow."
ONLY_TERRAIN = (
    "This app looks at avalanche terrain only. It does not look at cornices, tree wells, "
    "creeks, cold or daylight."
)
PLACE_NOTES = (WEAK_LAYER, ONLY_TERRAIN)
NO_CAUTION = "No caution found by our rules. Avalanches are still possible here"
HIGH_NOT_PLACED = (
    "The center has a newer or higher rating that this app can not place. "
    "Read the official forecast"
)
LATE = "A center can change a level during the day. This page can be up to 3 hours late"

REASONS = {
    "no_band": "No official danger level: the place names no zone and elevation band",
    "level_not_read": "No official danger level: no data",
    "level_unreadable": "No official danger level: the data could not be read",
    "level_no_rating": "No official danger level: the center gave no rating",
    "level_read_too_old": "No official danger level: the last read is more than 6 hours old",
    "forecast_not_out": NOT_OUT,
    "level_ends_too_early": "No official danger level: it ends before the end of the ski day",
    "level_valid_too_long": "No official danger level: its valid time is longer than 72 hours",
    "zones_not_proven": (
        "No data: it is not proven that the zones and elevation bands cover all of this place"
    ),
    "level_starts_too_late": "No official danger level: it does not cover all of the ski day",
    "level_expired": "No official danger level: the last one is past its end time",
    "level_without_credit": "No official danger level: the credit of the center is missing",
    "terrain_no_data": "No data for the terrain of this place",
    "weather_not_known": "Weather not known",
    "day_is_over": "No rank: this ski day is over",
    "rank_held_back": "No rank: this app can not place the rating of another place",
    "place_unreadable": "No data: the values of this place could not be read",
    "check_failed": "No data: a check of the result failed",
}
