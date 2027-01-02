# The avalanche part of the page

`ski_planner/ratings_page.py` brings three parts together: the stored copy of the forecast
([backcountry-copy.md](backcountry-copy.md)), the rules ([backcountry.md](backcountry.md))
and the summary ([summary.md](summary.md)).

**It is off.** It needs `AVALANCHE_DATA=on` and `TERRAIN_CLASS=on`. With one of them off the
server makes none of these parts. It opens no connection for them, makes no request, and its
answers are the same as before. Only the collector ever asks a center, and never the page.

## One answer

| Step | What happens |
| --- | --- |
| 1 | The server makes an answer when somebody asks and the last one is older than one minute, or when the first rating in it is over |
| 2 | It reads the row of the copy one time. All ski days of the answer use that one read |
| 3 | For each ski day, `view.view` gets the places and the copy, and gives the finished answer of the rules |
| 4 | The summary takes its ratings from that answer: a rating with its credit, or the reasons why a place has none |

The answer is in the memory of the server only. Nothing of it goes into the database, and no
model gets a part of it.

So a new High is on the page at most one minute after the collector has stored it. The
collector asks the center each 3 hours.

## The list of a ski day

With the part on, each day of /api/results has a `backcountry` field. `backcountry_page.py` makes
it from the same finished answer of the rules as the summary, so the two cannot differ: the rules
are asked one time for each day of an answer. With the part off there is no such field. No screen
shows it yet. `examples/backcountry-sample-page.json` is a sample with invented values.

| Field | Meaning |
| --- | --- |
| `call` | `text`: the sentence above the lists. `credits` and `ours` stand beside it. `sources`: only with "No call for this day", the center, zone, band, times and link of each High that may apply at a place with incomplete data. It has no level. Show the center with its link beside the sentence |
| `ranked` | The places with a rank, in order. Two places can share a number: 1, 1, 3 |
| `high_or_extreme` | Places with a published High or Extreme and a class. They come after the ranked ones and have no number |
| `not_ranked` | All other places. **This list has no order.** It goes by the name, and each place has its `reasons` |
| `list_missing` | Null, or the text that the list of places could not be read. Then the three lists are empty |
| `late` | The text on the age of a level. It stands beside the link to the official forecast |
| `failed_checks` | The names of failed checks, and never a value. After a failed check of the page no place has a rank, and `call` is always "No call for this day". Each place has the reason `check_failed`, and a place with incomplete data keeps `place_incomplete` beside it |
| `good_until` | The first end of a rating, a rank, a `new_snow` or the source of a High in the lists. Null: nothing in them ends |

Each place is in exactly one list. It has:

| Field | Meaning |
| --- | --- |
| `place`, `name` | The ID and the name. A place with no name shows its ID |
| `rank` | The number, or null |
| `published` | The published danger with its word, its valid time and each `credits` entry, or null. The credit stands beside it |
| `terrain` | Null with no danger. Else our class with `ours`, `notes` and `slope_above`, or `not_known` when the class is missing |
| `cautions` | Each with `name`, `reason`, `value`, `unit`, `limit`, `source`, the number of `votes` and `ours`. Units are in, mph and degrees |
| `no_caution` | The text for a place where our rules found none, or null |
| `new_snow` | The new snow on the line: `value` in inches or null, `unit`, `text`, `counted` and `remove_after`. See "New snow on the line" |
| `reasons` | Why there is no rank, each with `code` and `text`. A place with a High can have none |
| `high` | The warning of a High that the app cannot place, with where it stands, or null |
| `conflicts`, `ours`, `notes`, `official_forecast` | As in [backcountry.md](backcountry.md) |
| `remove_after`, `remove_rank_after` | The end of the rating, and the end of the rank |

This module can take a rank or a rating away, and never add one:

- A rating without its whole credit, or from a center that is not in the fixed list, does not show.
  Its class goes too. A High keeps its warning and stops the call.
- When one place loses its rank here, no place keeps one.
- A place of the list that the rules did not look at is in `not_ranked`, with a reason. It can have a
  High, so there is no rank and no call.
- `backcountry_check.py` reads the finished lists by its own way. It compares each value, end,
  link, conflict, credit and warning with the answer of the rules. After one fault, each place of
  the day is in `not_ranked` with no value, and a High still stops the call.

### New snow on the line

`new_snow` is an **upper number** for the same three days as the caution for snow: from 7 AM three
days before to 5 PM on the ski day. It is made in the same way as the number of the caution, so
when a caution for snow stands beside it, the number is the same one. It is high on purpose, and no
promise of snow. `text` says so.

`counted` is null when the number is the highest snow of the five forecasts. Else it has a `code`
and a `text`, and the page shows the text beside the number:

| `code` | What is counted |
| --- | --- |
| `cold_water` | One forecast has an hour that is cold, so all water of all five counts as snow, also the rain. The number can be higher than each forecast |
| `known_hours` | The snow in the known hours of one forecast, or their water as snow when it is cold. It is higher than all the rest |

- It needs all five forecasts. With one missing, too old or not usable, `value` is null and the
  text says "not known". It is never 0 for that reason.
- A caution for snow can then still be there, from the forecasts and hours that are known. Its
  reason says so, or "Weather not known" stands beside it. Show both, and take no number from the
  caution for the line.
- After `remove_after` the number is old: show "not known".
- It is **never part of the order**. More new snow can also mean more danger, so the page never
  shows it as a plus.

### The order inside one rank number

`POST /api/place-drives` has a field `ties` when the part is on and the results are there. It has
one entry for each rank number that two or more places share on that day:

| Field | Meaning |
| --- | --- |
| `places` | The IDs in the order of the longest drive, the shortest first |
| `not_known` | The places of the same number with no known longest drive. They have no position |

- The longest drive is the longest of all starts and of **all routes** of the place. One route or
  one start with no known drive, and the place is in `not_known`.
- It has no minutes, and `minutes` stays null for each start but the first.
- `null` means that no order passed its check. With no field or null, keep the order of `ranked`.
- The order never goes from one rank number to another. The page uses an entry only when its
  places are just the ones that share a number in the lists that it shows. Else it keeps the order
  of `ranked`.
- Equal drives keep the order of `ranked`.

Each route of a place has its own drive on the page. The order goes by the longest one, so the
drive of one route alone does not explain it.

## Try the screen

The screen for these lists is on `/next/`. So far it gets invented places only. `BACKCOUNTRY_SAMPLE=on`
fills the side "Backcountry" of the page with it. The setting is meant for the dev site, it is off by
default, and the avalanche part stays off with it. The two sides are in
[web.md](web.md#the-two-sides-of-the-new-page).

It has three steps, and the back button of a phone goes one step back:

1. **The areas.** One sentence holds the filters: "Show me gentler terrain within 3 hours of ...". With
   the day it picks the areas, on a map and in a list. Each row has the shortest drive to a route that fits
   and the most new snow of three days at any spot there that we know. Under a row stands why a person
   must read the avalanche part first. A published High or Extreme has its center, link and valid time
   there. The words for a High that may apply, and for a place with no data, do not say that there is one.
2. **One area.** Its spots, with the drive, the climb and the avalanche part in short.
3. **One spot.** The mountain with its routes on top (see [web.md](web.md#the-3d-view-of-a-spot)) and the
   source of the ground under it. Then four numbers: drive, climb, new snow and the strongest gust. Then one
   section for each question: Avalanche, the routes, Forecast, Past three weeks, Getting there, All the
   notes. Each has an answer in one line, and a tap opens the details.

An area has a number and a spot has a letter, the same in the list and on its pin. A spot has no number,
because that reads as a rank. The areas that do not fit are behind "Show 2 more that don't fit". The
spots of one area have no such button: those that do not fit stand below the others with their whole
avalanche part. When a spot of an area behind the button needs a look at its avalanche part, a line with
its name and the reason stands below that button without a tap.

The published danger with its credit, and the rank, are in sight while the section Avalanche is closed. Its
one-line answer never says a level. An address that ends in /avalanche or /weather opens that section.

| Kind | A route fits when |
| --- | --- |
| Gentler terrain | the notes call it simple terrain |
| Chill day | the climb is 1,500 ft or less, and the notes call it simple or challenging |
| Big workout | the climb is 3,000 ft or more |
| Fresh snow | the middle forecast has 4 in or more in three days, and no gust reaches 40 mph |
| Anything | always |

The drive to each route must be in the limit as well. A spot shows the shortest drive of its routes that
fit, or both ends when they are over 10 minutes apart. A value that is not known never fits. These rules
read no avalanche danger, so the call of the day stands on the first two steps. A High, or a place that
may have one, has a frame above the four numbers, a dark pin with a warning sign, and a line at its area.

| Question | Answer |
| --- | --- |
| Can it run next to real data? | No. The start fails with `on` in `AVALANCHE_DATA`, `TERRAIN_CLASS` or `PLACE_VOTES`, and with any value in `AVALANCHE_ZONES`, `DATABASE_URI` or `PLACES_FILE` |
| Where do the days come from? | `tests/backcountry_days.py` gives invented input to our rules and writes `ski_planner/web/backcountry_sample.json`. A test fails when the two differ |
| How does the browser get them? | From `/api/backcountry-sample`, and from no other answer. Day one is the coming ski day |
| How does a visitor know? | "Sample data, not real conditions" is on a bar at the lower edge of each screen, one time. No scroll moves it, and nothing covers it |
| And without the setting? | That address gives 404, the HTML has no tag, and the browser asks for nothing |

The five days have a rank beside gaps, a High beside ranked places, two kinds of "No call for this day",
and a calm day with equal ranks.

**Fields that the lists do not have yet.** The rules have `incomplete`, `high_may_apply`,
`sources_not_read` and `bands_text`, and the sample copies them into the lists.

**Fields of a place and its routes.** The sample has them in `places`, next to `days`. Null is "not
known", never 0 and never "none".

| Field | Content |
| --- | --- |
| `area` | Equal words are the same area. With null the place is under "Other places" |
| `five_days[]` | `date`, `fresh_snow_in` (`median`, `low`, `high`, `centers`) for that date and the two before, and `forecasts`: for each of the five null, or `snow_in`, `high_f`, `low_f`, `gust_mph`, `model` |
| `past` | `read_at`, `model` and 21 `days` with `date`, `snow_in`, `high_f`, `gust_mph`. One weather model, no measurement |
| `routes[].climb` | `ft`, and `from`: `measured` or `published` |
| `routes[].miles_up` | One way, in miles |
| `routes[].terrain_class` | `class`, `from` and `text`, from the notes. It is not the class of our terrain model, and the page never compares the two |
| `routes[].good_for` | Text |
| `routes[].sources_not_opened` | A number |

The picture on the first step is invented too. `tools/made_up_mountain.py` draws it with no input file,
and the same call gives the same bytes.

`winter_access.closures` of a route shows as "Closed roads", with the dates and the source. An answer
with no `miles_up` shows the words of `distance`. The climb is never rounded, because a rounded one can
stand on the wrong side of a limit in the table above. With no known drive a spot says "Drive not known".

Only the sample has `starts` (invented towns), `drives` (minutes by town, place and route) and
`forecast_names`. The other fields of a route are in [places.md](places.md).

`web/src/lib/backcountry.ts` checks each day again before it is drawn, and it can only hide things:

- No full credit: no rating, and no class of ours.
- One gap in what the order needs: no rank on that day.
- A High that fails a check: still a caution, and no call. This is so at a place with gaps too, and when
  only its published level says it.
- "No call for this day" in the answer: no rank on that day, whatever the lists say.
- After `good_until`, or with a device clock that is off: no rating, class, caution or rank. The drives,
  the notes and the weather stay.

## When a clock is wrong

A rating is over by the clock. So three clocks count:

| Clock | Who looks | What happens |
| --- | --- | --- |
| The one of the collector | The collector, each hour, against the weather service ([backcountry-copy.md](backcountry-copy.md)) | No level, no rank and no call. At most one hour after the machine wakes, and the page reads again after at most 11 minutes more |
| The one of the page on the server | The page, against the check in the row, which is new each hour | The check is still to come for a late page. A page that is late by more than the time to the next check never shows a level: that is 62 minutes, and some more when a turn of the collector takes long. When it is less late, see below |
| The one of the device | The screen, against `server_time` of each answer | More than 5 minutes apart, or no time that it can read: no rating, no class and no rank, and a box that says why. The warnings that name no rating and the weather stay. A day with a rating that is or may be High keeps a caution with no level, and "No call for this day" |

**While the collector runs, no level counts more than 6 hours after its read, also on a late
page.** When it stands still, see "What is left". The page can not know
how late it is. But the next check is in the row at most 65 minutes after the last one: an
hour, and 5 minutes for the turn. So the age of a read counts to that time, or to the clock of
the page when that is later. Measured with a center that goes silent: the oldest read behind a
level was 5 hours and 4 minutes old, for each lateness. Before this rule it was 7 hours and 4
minutes. A level or a zone of the map without that latest time does not count: the clock of the
page never stands in for it, and a High still stops the call.

What it costs: with each read there, nothing. The collector asks a center each 3 hours. When one
read is missed, a place has no level from 5 hours after the last good read until the next read at
6 hours. Before this rule that gap was a minute. A High still stops the call in that hour.

The screen also covers a page on the server that is only a bit late: the device of a visitor is
right, so the two do not fit, and no rating shows.

`server_time` is the time when the answer goes out, and not when it was made. It is there only
with the avalanche part on.

A page that stays open hides each rating at its own end, also with no network. When the clock
of the device goes back by more than 5 minutes, the ratings go too, until the next answer. The
page looks each second and keeps the latest time it has seen since the last answer, so a rating
that is over does not come back.

**What is left.**

- A server and a device that are wrong by the same time. Nobody sees that.
- When the requests for the time fail, the check in the row gets old, up to 7 hours. In that
  time it does not show that the page on the server is late, and it is the same when the
  collector stands still. A late page can then show a read that is over 6 hours old: by as much
  as the page is late. At 30 minutes late that is 6.5 hours. The screen still sees it from 5
  minutes on, when the device is right.
- The old page shows no ratings, so it has no such check.

## What the read costs

One more connection and one more query for each answer that the server makes. That is at most
about one in a minute, for all visitors together, and not one for each visitor or each ski
day. The PostgreSQL test of `test_ratings_page.py` prints the time of a read.

## When the database fails

The page still answers, with the weather as always. `avalanche_state` is `missing`, each place
is named with its reason, and there is no level and no rank. This is so with no table, no
row, an error, and a database that hangs.

An answer waits 2 seconds for the read, and then goes on without it. The visitors who ask in
that time wait too. While a read hangs, no other one starts. The next answer, a minute later,
tries again. The log has one line when it begins and one when it ends, with no level, no place
and no address.

A known High is not on the page in that time. So the page says "No call for this day" and
that the forecast may hold a High, for each place, and there is no rank. `failed_checks` of the
rules has `inputs_not_loaded`. It is the same when there is no row, or all of it is over.

## The switch-on

All of it is needed. Nothing here is set today.

**Settings**

| Setting | Where | Value |
| --- | --- | --- |
| `AVALANCHE_DATA` | Collector and page | `on`, this exact word |
| `TERRAIN_CLASS` | Collector and page | `on`, this exact word |
| `AVALANCHE_ZONES` | Collector | The published names of the zones to read, with `;` between them, exactly as on the map of the center. Empty: nothing is read. One wrong name can stop each call for up to 72 hours |
| `AVALANCHE_KEEP_HOURS` | Collector and page, the same | 6 to 168. Empty is 48 |
| `DATABASE_URI` | Collector and page | The same database. The user of the page needs to read `forecast_copy`, and no more |
| `PLACE_VOTES` | Collector and page | `on`, this exact word. The collector makes the five votes of the weather, and the page gives them to the rules. Without it each place has "Weather not known" and no rank |
| `PLACES_FILE` | Collector | The list of places. With no list there is no place to rate |
| `INTERVAL_MINUTES` | Collector | 360 or less. With more there are hours with no level, because the check of the clock is too old |

**Around the app**

- The collector must reach `api.avalanche.org` over HTTPS. The page needs no new way out.
- The collector must have run one time, so that the table of migration 0005 is there.
- How long the backups keep a deleted row must be known.

**Not built yet.** Without these, "on" shows no rating, no class and no rank for a real place.
`avalanche_state` stays `missing`, and each High of the center stops the call for all places.

- The zones and bands of each place, from its area and the published zone map. The code is there and
  off: it needs its settings and files ([zone-join.md](zone-join.md#who-fills-it)). Nothing shows
  without them.
- The terrain of each place, from the terrain tool. With the zones and without the terrain, a
  place shows its published rating alone, with "Terrain class not known". It has no rank. A High
  there puts only this place behind the others.
- The check of the rule for the slope above a place ([backcountry.md](backcountry.md)), and the
  elevation around each place for it. Until it has passed, no place has a rank.
- On the page: `new_snow` and the order of `ties`. The server has both.
- The proof for a place where no center publishes a forecast.

`rule_places` and `no_ground` in `ratings_page.py` are the two functions that they replace.

**To check with the first real answer of the center**

- The name and the empty form of the warning field. If it is always filled, each call stops.
- What the danger text looks like, and if a normal one passes. Then close or accept the known
  gaps in [backcountry-feed.md](backcountry-feed.md#known-gaps-in-the-word-lists).
- That each name in `AVALANCHE_ZONES` is on the map.

**To do before.** The review of the rules, the check of the terrain, and the days of trial
that the design asks for.
