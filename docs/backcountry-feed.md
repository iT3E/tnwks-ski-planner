# The reader of the published avalanche forecast

`ski_planner/center_feed.py` reads the forecast of the Northwest Avalanche Center
from the feed of avalanche.org, and `ski_planner/backcountry/feed.py` turns an
answer into levels for the rules ([backcountry.md](backcountry.md)).

**It is off, and nothing calls it yet.** It needs `AVALANCHE_DATA=on`. With
the setting off it makes no request and gives back no copy, so the caller deletes
the old one. No test makes a request.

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
| No answer | The old reading stays with its old read time. After 6 hours the rules drop it |
| An answer that gives no level, or one we cannot read | The old reading goes away at once. An old High that is not over moves to `held`: it gives no level, it still gives "No call today", and the page says that the newest forecast could not be read. It ends at its end time, or 72 hours after its issue time when that is earlier, because an end time can be wrong |
| A band with no rating | No level for a place that touches it |
| The map of the center is higher than each band | No level, because one of the two is not up to date. A High on the map still gives "No call today" |
| A High that is not over, for an earlier ski day | No level. It still gives "No call today" |

A rating has no date in the feed, only "current" or "tomorrow". Only "current" is
read. It counts for one ski day: the first that starts at 07:00 or later after
the issue time. So a forecast with a late end time never covers a second day.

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
| `held[]` | Old readings with a High that is not over, while the newest forecast cannot be read. A readable answer, the end time, or 72 hours after the issue time removes them, and not `AVALANCHE_KEEP_HOURS` |
| `faults` | A short code for each zone with no new reading |
