"""The fixed texts (rules 2, 4 and 6). The words that no text may have are in
ski_planner/forbidden_words.py: both of its lists count here."""

OFF_CALL = "No call. Read the official forecast"
NO_CALL_TODAY = "No call for this day"
NOT_OUT = "The forecast for this day is not out yet"
DAY_IS_OVER = "This ski day is over"
NO_RANK = "No rank. The data for a rank is missing. Read the official forecast"
RANKED = "Lowest published danger first, then the fewest cautions. This is not a permission to go"

# The bands of shared.BANDS in a sentence. The data fields keep the codes.
BAND_WORDS = {
    "below_treeline": "below treeline",
    "near_treeline": "near treeline",
    "above_treeline": "above treeline",
}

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
HIGH_POSSIBLE = (
    "The newest forecast could not be read. It may hold a High rating. Read the official forecast"
)
NO_CENTER = (
    "No level and no rank: no center publishes a forecast for this place. "
    "This does not mean that the danger is less"
)
HIGH_MAY_APPLY = "A High may apply here too. We cannot tell."  # at an incomplete place
SOURCES_NOT_READ = "We could not read {} of its sources"
ALL_BANDS = "Highest level of the zone, all elevations"
TERRAIN_NOT_KNOWN = "Terrain class not known"
SLOPE_NOT_KNOWN = "Slope above not known"
# Design Doc 0024, version 1.6: it stands wherever the caution "Slope above" or "Steep ground" shows.
SHORT_PARTS = (
    "Short steeper parts are not seen. The real slope close by can be several degrees steeper."
)
CLASS = "Terrain class"
GROUND_OF_30 = "Ground of 30 degrees or more can be close by."  # with "Steep ground"
NO_RANK_WORD = "No rank"  # for a place whose notice says already what is missing
LATE = "A center can change a level during the day. This page can be up to 3 hours late"

REASONS = {
    "no_band": "The official danger level is missing: the place names no zone and elevation band",
    "no_center": NO_CENTER,
    "level_not_read": "The official danger level is missing: no data",
    "level_unreadable": "The official danger level is missing: the data could not be read",
    "level_no_rating": "The official danger level is missing: the center gave no rating",
    "newest_forecast_not_read": (
        "The official danger level is missing: the newest forecast could not be read"
    ),
    "level_read_too_old": "The official danger level is missing: the last read is more than 6 hours old",
    "forecast_not_out": (
        "The official danger level is missing: the last one ends before this ski day"
    ),
    "level_ends_too_early": "The official danger level is missing: it ends before the end of the ski day",
    "level_valid_too_long": "The official danger level is missing: its valid time is longer than 72 hours",
    "zones_not_proven": (
        "No data: it is not proven that the zones and elevation bands cover all of this place"
    ),
    "level_starts_too_late": "The official danger level is missing: it does not cover all of the ski day",
    "level_expired": "The official danger level is missing: the last one is past its end time",
    "level_issued_too_long_ago": (
        "The official danger level is missing: the forecast is more than 72 hours old"
    ),
    "level_name_not_known": (
        "The official danger level is missing: the name of a zone or elevation band is not known"
    ),
    "level_without_credit": "The official danger level is missing: the credit of the center is missing",
    "place_incomplete": "No level and no rank: the area of this place is not drawn in full",
    "terrain_no_data": TERRAIN_NOT_KNOWN,
    "slope_above_not_known": SLOPE_NOT_KNOWN,
    "slope_above_not_checked": (
        "No rank: the rule for the slope above a place has not passed its check yet"
    ),
    "weather_not_known": "Weather not known",
    "day_is_over": "No rank: this ski day is over",
    "rank_held_back": "No rank: this app can not place the rating of another place",
    "rank_check_failed": "No rank: a check of the result of another place failed",
    "place_unreadable": "No data: the values of this place could not be read",
    "check_failed": "No data: a check of the result failed",
}

# New snow on the line of a place. It is information, and no part of the order.
# It is made for a caution, so it is high on purpose, and the words must say so.
NEW_SNOW = (
    "New snow in three days, from 7 AM three days before to 5 PM on the ski day. This is an "
    "upper number for caution, and no promise of good snow. More new snow can also mean more "
    "danger"
)
NEW_SNOW_COUNTS = {
    "cold_water": (
        "Water in the forecasts is counted as snow here, because it may be cold. So the number "
        "can be higher than each forecast"
    ),
    "known_hours": "The snow in the known hours of one forecast is counted here",
}
NEW_SNOW_NOT_KNOWN = {
    "value": None,
    "unit": "in",
    "text": "New snow in three days: not known",
    "counted": None,
    "remove_after": None,
}
