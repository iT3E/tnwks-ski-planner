# The reader of the published avalanche forecast

`ski_planner/center_feed.py` reads the forecast of the Northwest Avalanche Center
from the feed of avalanche.org, and `ski_planner/backcountry/feed.py` turns an
answer into levels for the rules ([backcountry.md](backcountry.md)).

**It is off** ([backcountry-page.md](backcountry-page.md) has the switch-on). It needs `AVALANCHE_DATA=on` and
`TERRAIN_CLASS=on`. With one of them off it makes no request and gives back no
copy, so the caller deletes the old one
([backcountry-copy.md](backcountry-copy.md)). No test makes a request.

## The feed

| Request | For |
| --- | --- |
| `/v2/public/products/map-layer/NWAC` | The zones, their numbers, and the highest level of each |
| `/v2/public/product?type=forecast&center_id=NWAC&zone_id=...` | The level of each elevation band, one request for each zone that our places touch |

The first is in the
[documentation of the API](https://github.com/NationalAvalancheCenter/Avalanche.org-Public-API-Docs).
The second is not. Its shape comes from the
[open-source app of the center](https://github.com/NWACus/avy) (MIT license),
commit `83b5c0e30181966358a2dea071388b1cf1ecdda3`. The documented request has no
elevation bands. **The code has not read a real answer yet.**

One update makes these requests at most every 3 hours, also after a failed one.
The page and its visitors never cause a request. The reader names itself
`tnwks-ski-planner`, waits after an error, and stops after three tries.

## What stays and what goes

- Copied: the level of each band, the zone, the name of the center, the issue
  and expiry times, the link, and the time of the read.
- Never copied: the name of the forecaster, the texts, the travel advice, the
  problems and the photos.
- `AVALANCHE_KEEP_HOURS` (6 to 168, default 48) limits how long a reading stays.
- The log has counts and short codes: no level and no zone.

## When there is no level

| Case | Result |
| --- | --- |
| No answer | The old reading stays with its old read time. After 6 hours the rules drop it. When the map is higher than this old reading, the old reading goes away at once, so it can not come back before the next update |
| An answer that gives no level, or one we cannot read. Cut JSON is one of these | The old reading goes away at once. An old High that is not over moves to `held`: it gives no level, it still gives "No call for this day", and the page says that the newest forecast could not be read. It ends at its end time, or 72 hours after its issue time when that is earlier, because an end time can be wrong |
| A link that is longer than 300 characters or has a control character | No level, because the storage would refuse the whole copy |
| A level of the map that is not a whole number | No level |
| A day or an elevation band with a name that we do not know | The answer counts as one that we cannot read, because the higher rating can stand there. A field with an unknown name may stay only when it is empty, true or false, or a full date. Any other text is refused, because a level has too many spellings. To check with the first real answer |
| A field with "danger", "rating", "alpine", "treeline" or the name of a band in its name, at a place that we do not know ("operating" is no rating) | The same: the answer counts as one that we cannot read, except when the field is empty, true or false, or a full date. Only `id`, `zone_id`, `center_id`, `name`, `url`, `link` and `author` are never looked at |
| `danger_level_text`, a normal field with words for people, beside bands that are all below High | Each "high" and each "extreme" in it counts as a possible High: no level, and "No call for this day". So do "avalanche warning", "avalanche watch", "very dangerous" and "the highest level of the scale". Only these do not count: a clear "not high", "never high", "no longer high" or "won't be high"; a High that is over, such as "dropped from High to Moderate", and "yesterday it was high" only with the lower level of today or now beside it; and words for the ground, the weather or the forecast itself, such as "high ridges", "high winds", "high consequences" or "our confidence is high". A word for another time or place in the text, such as "until", "above", "morning", "valley", "unchanged" or "climbs", takes the first two away. An avalanche warning or watch counts as over only when the whole text is one short sentence of a closed list, such as "The avalanche warning has expired". With one word, one sentence or a question mark more it stops the call, also when the text is calm. Tags with nothing in them but their name, such as `<b>`, go first. What is left of "<", ">" or "&", and each sign that is not ASCII, stops it too. What stands after "danger:" is the danger, also "danger: high temps". Where High and calm do not fit, the stop wins: "danger is high winds and snow" is a High. In doubt it counts: "extreme caution" and "high north slopes" stop the call too. These lists do not grow before the first real answer is read. Else it may stay when it is empty, a word of the scale, or a sentence (5 words or more) with only the letters a to z and no "level 4" or "danger is at four". Each other text is one that we do not know ("four", "IV", "2 - Moderate"): no level for this place, and a possible High when the map has no level from 1 to 3. **To check with the first real answer**: what this field looks like, and if a level can stand in a field with another name, such as "hazard", "level" or "bottom_line". Nobody looks at those while the answer can be read |
| `danger` or `danger_level_text` on the map, the words beside `danger_level` | The same check. A text that says High, or that we do not know, counts as a possible High of that zone, whatever the number says. "none" counts as empty |
| A map with no level that we can read for a zone (no field, a text, a number that is not on the scale) | No level for its places. And a possible High, until an answer of now has a level from 1 to 3 for each of the three bands. "No rating" on the map can be read, and is none of these |
| A field with "warning" in its name that is not empty, on the map or in the forecast, beside levels that are all below High | A possible High of that zone: no level, and "No call for this day". Empty is only: no field, null, "", [], {}, or an object with only such values. Each other form counts as a warning, also false. **To check with the first real answer**: the name of the field, its empty form, and whether a field that is always filled has "warning" in its name. If so, the call would stop on each day |
| Very many levels of brackets | The same as cut JSON when the JSON reader gives up. Else the answer is searched for a High like each other one |
| A forecast issued between 07:00 and 17:00 | No level: it does not cover all of the day itself, and it says nothing on the day after. A High in it still gives "No call for this day" |
| A band with no rating | No level for a place that touches it |
| The map of the center is higher than each band | No level, because one of the two is not up to date. A High on the map still gives "No call for this day" |
| A High that is not over, for an earlier ski day | No level. It still gives "No call for this day" |

A rating has no date in the feed, only "current" or "tomorrow". Only "current" is
read. A forecast from 17:00 or later is for the next ski day, and one from before
07:00 for the same day. So a forecast with a late end time never covers a second
day.

## No answer loses a High

- **An old High** goes away only at its end time, 72 hours after its issue time, or
  with an answer for its zone that is as new or newer, is not over, has each band
  and agrees with the map. It is in `held`, also when no place needs its zone.
- **A forecast that does not agree with the map** can also end an old High, when it
  came out after the High was last seen, is not over, and the map and all of its
  bands have a level below High. The place still has no level. A band that is empty,
  has no rating or can not be read keeps the High.
- **A High that has no reading** is in `possible_high`: each zone of the map that may
  be High and has no reading with that High, and each answer that nobody can read
  and that may hold a 4, a 5, "high" or "extreme". It has no number, no times and
  no band. A place in that zone has no level. For another place it counts by the
  rules of [backcountry.md](backcountry.md), so mostly when one of the zones of
  that place was not read.
- It goes away with a readable map that is lower, and for a zone that we want also
  with an answer. Or with a newer forecast that has no High,
  as above. After 72 hours it goes away in each case.
- **An answer with a text that we do not understand**, or cut JSON, counts as a
  possible High when the map has no level from 1 to 3 for the zone. Nobody has said
  then that the zone is below High. An empty band is not such a text.
- An answer that nobody can read can be read as too high. That is on purpose. When
  each High of a place is only possible in this way (`is_guess`), the page does not say
  that the center has a higher rating. It says that the newest forecast could not be
  read and may hold a High rating.
- A lower level on the map does not take its place while its zone gives no answer.
- Only an answer that counts now stands for the High of the map. An old forecast can
  end before the next update, and the High of the map must not end with it.
- **When the forecast has the High too**, the High of the map stays as well, with the
  end of the High of that forecast in `until`: its end time, or 72 hours after its
  issue time when that is earlier. It counts for each ski day that the forecast
  does not cover to 17:00: the next day, and the day itself when the forecast ends
  during it. So another place gets no rank when the old High ends and the new
  forecast is not here yet.
- When a zone could not be read in two updates in a row, the log has one warning with
  the number of zones and no name or level: "could not be read in two updates in a row".

## Known gaps in the word lists

These texts hold a High, or can hold one, and still pass beside levels that are all below High.
The place then keeps its low level and its rank. The lists stay as they are until the first real
answer is read, because a list of words has no end. **Each of these must be closed or accepted
before the switch-on.**

| Text | Why it passes |
| --- | --- |
| "The danger has not dropped from high to considerable." | "dropped from high to considerable" reads as a High that is over. The "not" before it does not count |
| "We have confidence the level is high today." | "confidence ... is high" reads as words about the forecast |
| "Despite uncertainty avalanche likelihood is high." | The same with "uncertainty" |
| "Yesterday the danger was high. Today it is moderate on sheltered slopes, the same as yesterday on open slopes." | The lower level of today stands beside the High of yesterday, and the rest is not understood |
| "The danger is low today on all slopes <High avalanche danger above the trees>" | Words between "<" and ">" are dropped as a tag. Only the closed list for a warning that is over looks at them. The same happens when the two signs are written as "&#60;" and "&#62;" or as "&#x3c;" and "&#x3e;", with a warning between them ("<An avalanche warning is in effect>"), and with words inside a tag, such as alt="High danger" or title="High danger". A High is seen between "&lt;" and "&gt;", after a "<" that is not closed, and between `<b>` and `</b>` |
| "No avalanche warning has expired" | "No avalanche warning" reads as "there is none" |

The list is not complete. In the review, 22 of 55 sentences that were written to break these
rules passed, before a warning that is over had its closed list.

## The copy

`center_feed.update` returns it as plain JSON, and `feed.levels(copy, ski_day)`
makes the levels for the rules. `examples/forecast-copy-sample.json` is a sample
with invented values, written by `python3 tests/test_center_feed.py --write`.

| Field | Meaning |
| --- | --- |
| `tried_at` | The time of the last update, good or not |
| `readings[]` | One for each zone: `center`, `center_name`, `zone`, `link`, `issued`, `expires`, `read_at` |
| `readings[].ratings` | `lower`, `middle` and `upper`: `danger` from 1 to 5 and its word. 0 is "No rating", and null is unreadable. For the rules, `lower` is `below_treeline`, `middle` is `near_treeline` and `upper` is `above_treeline`. To check with the first real answer |
| `readings[].map_danger` | Null, or the level on the map of the center when it is higher than each band |
| `held[]` | Old readings with a High that is not over, while the newest forecast cannot be read. A newer answer, the end time, or 72 hours after the issue time removes them, and not `AVALANCHE_KEEP_HOURS` |
| `possible_high[]` | `center`, `center_name`, `zone` (empty when it has no name), `word`, `is_guess`, `until` and `read_at`. `until` is null, or the end of the High of a forecast that has it too, at most 72 hours after its issue time. Also a level of the map that is higher than an old reading. The word never shows on a page |
| `zones_on_map[]` | The zones that we want and that the last map has from Low to Considerable: `center`, `zone`, `danger` and `read_at`. Empty when the last map could not be read. `feed.zones_on_map(copy)` makes the value for `Inputs.zones_on_map`. It gives no level: it only keeps the stop small when one zone gives no answer ([backcountry.md](backcountry.md)) |
| `faults` | A short code for each zone with no new reading, or with a band that could not be read |
