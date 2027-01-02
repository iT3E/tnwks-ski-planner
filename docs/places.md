# The backcountry places

Weather for a list of places, and the drive to each trailhead. This is the weather
part of section 4.1.3 of the design: **weather only**. The data says nothing
about avalanche danger, holds no rank, no class and no color, and links to the
public page of the avalanche center. The app sends no request to a center.

It is off until `PLACES_FILE` is set. The new page shows the places only
when the server has a `places.json`.

## The list

`PLACES_FILE` is the path of a JSON file outside the image. The app checks it
before each read and refuses the whole file when one field is wrong or not
known. The log gets the position and a code, as `place 2: route 1: wrong_source`,
and never a value.
[places.example.json](../ski_planner/places.example.json) shows the form with
well-known public places.

The file is `{"schema": 1, "places": [...]}`, and can have a text `about` that
nobody reads. It holds 60 places at most, with 8 routes each, in 500 kB.

A **place** is a mountain, with one point for the weather:

| Field | Needed | Meaning |
| --- | --- | --- |
| `id` | yes | Small letters, digits and hyphens. Each one is there one time |
| `name` | yes | 80 characters at most |
| `lat`, `lon`, `height_ft` | yes | The point whose weather we show, in Washington or Oregon |
| `center` | yes | `nwac`, `coaa` or `wac`, only when that center covers the place. `none`: no center publishes a forecast there. `not_known`: we could not find out. The names and links are in `ski_planner/places.py` |
| `station` | no | A SNOTEL station, as `909:WA:SNTL` |
| `area` | no | A name for a group of places, 80 characters at most. The app has no list of areas: places with the same text are one area |
| `routes` | yes | 1 to 8 routes |

A **route**. Each list in it holds 12 items at most:

| Field | Needed | Meaning |
| --- | --- | --- |
| `id`, `name` | yes | As for a place. The `id` is there one time in its place |
| `trailhead` | yes | `name`, `lat` and `lon` of the end of the drive, or `null` when nobody knows the point. A point that is only near the parking has the text `stand_in`, which says what it is |
| `source_confidence` | yes | `low`, `medium` or `high`: how well the sources support the route. It says nothing about danger |
| `sources` | yes | One or more: `title`, `url` (https) and `read_on`, as `2026-12-31`. Can have `published` (`2024`, `2024-08` or a full date), and `opened`: `false` when we saw only the text of a search result |
| `winter_access` | no | See below |
| `elevation_bands` | no | `band` (`below_treeline`, `near_treeline` or `above_treeline`, each one time). `low_ft` and `high_ft` can be left out |
| `aspects` | no | `N`, `NE`, `E`, `SE`, `S`, `SW`, `W`, `NW` |
| `hazards` | no | Texts of 400 characters at most, one line each |
| `distance`, `gain`, `high_point`, `season`, `steepest`, `turn_around`, `good_for` | no | One text each, with its unit. `turn_around` is an easier way or where to turn around |
| `climb_measured_ft`, `climb_published_ft` | no | The climb in whole feet: measured on our line of the route, and as a source gives it |
| `miles_up` | no | Miles one way, on our line |
| `terrain_class` | no | `class` (`simple`, `challenging` or `complex`) and `from`: `published` when a source gives the class, `our_reading` when we took it from the words of the sources. The slope map of the app never goes in here |
| `sources_disagree` | no | Texts: where the sources differ |
| `line` | no | The way of the route, for the 3D view only. [spot-ground.md](spot-ground.md) has the form. No answer of the page has it. The whole list can have 2 MB |

The **winter access** of a route. Each field can be left out:

| Field | Meaning |
| --- | --- |
| `plowed` | `true` or `false`. Left out: nobody knows |
| `text` | One line of 400 characters at most |
| `closures` | When the road to the trailhead is closed: `name`, `from` and `until` as `11-01`, both closed days and over New Year, and `url` (https) |
| `parking` | `name`, `lat` and `lon` of the place where a car stops on such a day |

On a closed day the drive ends at `parking`. With no `parking` there is no
drive on that day. A road with `"plowed": false` and no `closures` gives no
drive either, on any day: nobody knows when it opens, so the state is
`not_known`. `text` is for the reader only. Closed mountain passes on the way are in `closures.toml` and not here.

A text of a route that sounds safe is refused (`word_sounds_safe`), as
rule 6 of the design asks: "safe", "stable", "low risk", "no danger" and the
like. Write what the hazard is.

The real list is private. Keep it out of this repository, of the image and of
pull requests. An encrypted Secret that is mounted as a file is a good home. The
app reads the file again on each run, so a change needs no restart, and a new place
or route needs no release. A release refuses a file with a field that it does not
know: update the app first, and the list after it. When
`PLACES_FILE` is empty again, the next run deletes `places.json`, and the places in
the database too ([stored-results.md](stored-results.md)).

## The read

- **One request for each of seven models**, for all places together: eleven values
  for 15 days. Open-Meteo counts each place, and more than ten values or 14 days as
  more calls. It permits 600 calls a minute and
  10,000 a day for non-commercial use. Sixty places, the most that the list can
  hold, are about 500 calls. The resorts need 170 more, so the app waits 61
  seconds before it reads the places. With a read each 6 hours, both are about
  2,800 calls a day. With `INTERVAL_MINUTES` at its lowest, they are
  about 8,200: the places are read each 3 hours at most.
- **The past 21 days: one more request a day**, for all places together, from one
  model. It counts as about 100 calls for 60 places. It waits another 61 seconds, so it
  has a minute of its own. A place that is new in the list is asked for alone. After
  a failed read the older days stay, and a later read of the places tries again, one
  hour after the failed one at the earliest. Each try counts as about 100 calls too. The
  days are in memory: a start of the collector asks again.
- **A rounded point.** A request carries the point with two decimals, about 1 km,
  and the height to 50 m. It carries no name. The exact point stays in the file.
- **The votes** are those of the resorts: the same models, the same order in a
  center, the same limits on the age and the length of a run, the same snow from
  water and temperature, and the same rounding.
- **The wind at the height of the place** is on a line between the pressure
  levels of 850, 700 and 500 hPa. This is the wind in free air, and a ridge can
  have more. Below about 5,000 feet it is the wind of the lowest level.
- **Missing values.** On 2026-12-31 ECMWF gave no wind at a height, and only the
  models of NOAA and DWD gave a freezing level. So each value says how many
  centers it is from.
- **No forecast at all** leaves the old file, and its `run_at` tells the age.

## The votes for the cautions

The rules of the avalanche part need five votes for each place: the snow, the
water, the rain, the strongest wind and the coldest hour of each center, over the
hours of Appendix B of the design. `ski_planner/place_votes.py` makes them. It is
off until `PLACE_VOTES` has the exact word `on`.

- **No more calls.** The votes come from the hours that the collector has read for
  the weather of the places. For 60 places, the most that the list can hold, a read
  is 500 calls and 7 small files with the time of a run, with the votes and without
  them. The resorts need up to 170 more, in an earlier minute. With a read each 6
  hours, both are about 2,800 calls a day, of 10,000.
- **The resorts come first.** Their read ends before the places wait their 61
  seconds. A fault in one place costs only the votes of that place, and any other
  fault only the votes. The log has the number of places and the kind of the fault.
- **One model for one vote.** As for a resort, it is the first model of a center
  that has the whole window. When no model has it, the parts of the first one stay,
  and the missing parts are `null`. The rules do not count such a vote. A value in it
  that has all of its hours can still give a caution.
- **Snow with a gap.** One missing hour of water or temperature makes `snow_cm`
  `null`, because a sum with a gap looks like less snow. The snow of the known hours
  is then in `at_least`, with `missing_hours` and the water of the known hours. Water
  needs no temperature, so it can have more hours than the snow. Both are from one model
  of the center: the one that can give the most snow for a caution. When a vote of any
  center is at 23 F or colder, the water of each model counts there. They can only add a
  caution for snow. This is never a vote, lowers nothing and gives no rank: "Weather not
  known" stays. A run that ends before the window does counts with its hours in reach,
  and the hours after its end are missing. A run that is too old gives nothing.
- **Never fewer than five without a word.** Each center has a key, and `null`
  says that it gave nothing. Then the rules say "Weather not known". A day past
  the end of a run is such a case. The log has the number of places with all five
  votes for each day, and no name.
- **Rain** is the water that the rule of the resorts does not count as snow. So a
  little of it starts above 0 °C.
- **The wind** is that of a model at 10 m. A ridge can have more. So a vote also has
  `wind_at_height_kmh` when its model has it: the strongest hour at the height of the place. An hour
  with no value takes nothing from the others. The rules take the higher of the two. A vote is
  complete without it.

They are in `places.json` under `caution_votes`: `read_at`, and for each day
`from`, `to` and the `places` by ID. A vote has `model`, `run`, `run_basis`,
`snow_cm`, `water_mm`, `rain_mm`, `wind_kmh` and `coldest_c`, and it can have
`wind_at_height_kmh`. With no `snow_cm` it can have `at_least`, with `model`, `run`, `run_basis`,
`snow_cm`, `water_mm`, `coldest_c` and `missing_hours`. This `snow_cm` is `null` when no known hour
has a temperature. This `coldest_c` is of the hours whose water is known, and it is `null` when one of
them has water and no temperature. A file of an older version has no `water_mm` there, and its snow
still counts.
`place_votes.read` gives the votes back with the names of the fields in the rules, and
`place_votes.read_at_least` the snow of the known hours. The rules
of the avalanche part read both for each answer ([backcountry.md](backcountry.md)), and nothing else
does.

**Before the switch-on:** the collector and the web service both need a version that
knows `caution_votes`. The web service takes this part out of its answer, and an older
one would give it to the page. So update both first, and set `PLACE_VOTES` after that. Both
need the setting: the collector makes the votes, and the web service gives them to the rules.

## places.json

The command `poc` writes it beside `results.json`, in US units.
[places.sample.json](../examples/places.sample.json) is a sample with made-up
weather. It has the field `sample`, and a real file never has it.

A **spread** is `{"median", "low", "high", "centers"}`: the middle of the
centers, the lowest and the highest center, and how many gave a value. It is
`null` when no center did.

| Field | Meaning |
| --- | --- |
| `kind` | Always `weather_only` |
| `call`, `notice` | Texts that the page shows with the places, as they are |
| `run_at` | Time of the read, UTC |
| `source` | Credit for the forecasts. The page shows it |
| `places[]` | In the order of their names. The page keeps this order |

A place has the fields of the list. Its `routes[]` have all fields of a route: a
list that the file leaves out is empty, and another value is `null`. Four fields of a
route have another form than in the list:

| Field of a route | Meaning |
| --- | --- |
| `climb` | `ft` and `from`: `measured` when the list has it, else `published`. `null`: not known |
| `miles_up` | Miles one way with one decimal, or `null` |
| `terrain_class` | `class`, `from` and `text`. The page shows `text` as it is. `null`: not known |
| `sources_not_opened` | How many `sources` have `opened` false |

A place also has:

| Field | Meaning |
| --- | --- |
| `forecast_height_ft` | The height that the temperature is for |
| `avalanche_center` | `name` and `url`, or `null`. The page shows the link on each place that has one |
| `avalanche_forecast` | `published`, `none` or `not_known` |
| `avalanche_text` | The sentence for that. The page shows it on each place, as it is |
| `station` | `name` and `url`, or `null` |
| `model_urls` | For each model that answered, its public page for the rounded point |
| `days[]` | The next 7 ski days, the same as for the resorts |
| `five_days[]` | The first five dates of `days`, each from midnight to midnight. `forecasts` has `snow_in`, `high_f`, `low_f`, `gust_mph` and `model` of each center, or `null` |
| `five_days[].fresh_snow_in` | A spread: the new snow of the date and the two dates before it, added up in each forecast by itself |
| `past` | `read_at`, `model` and `days`: the 21 dates before the read, the oldest one first, each with `snow_in`, `high_f` and `gust_mph`. From one weather model, and no measurement. A date with a missing hour has `null`. `past` is `null` until the first read |
| `days[].before` | A window: the 24 hours to 07:00 of the date, the new snow of the morning. `votes` has `snow_in`, `model`, `source_time` and `source_time_basis` of each center, or `null` |
| `days[].outside` | A window: 07:00 to 17:00 of the date |
| `recent.days[]` | A window for each of the last 3 days, the oldest one first. `station_snow_in` is measured, from the water at the station. All else is from the models |
| `recent.all` | One window over these 72 hours |
| `recent.temp_change_f` | A spread: the mean temperature of the last of these days minus the first |
| `hourly` | The next 72 hours, or `null`. Each list has one value for each hour, at its end, the middle of the centers. `snow_sum_in` is the snow since `from` |

A window has `from`, `to` and these spreads:

| Field | Meaning |
| --- | --- |
| `snow_in` | New snow |
| `temp_low_f`, `temp_high_f` | The coldest and the warmest hour |
| `wind_mph` | The strongest hour, 10 m above the ground of the model |
| `wind_at_height_mph` | The strongest hour at the height of the place |
| `freezing_level_low_ft`, `freezing_level_high_ft` | The lowest and the highest hour, to 100 feet |

## For the server and the page

`ski_planner/place_page.py` has three functions:

- `load(folder, now)` gives `places.json` with `old_after_hours`,
  `too_old_after_hours` and `too_old`. When `too_old` is true, show no weather.
- `with_age(data, now)` gives the same for places from the database. A page that
  runs apart from the collector gets them from `stored_places(uri)` in
  `__main__.py`: its `keep_fresh` asks each minute, and its `get` raises
  `NoResults` when the list is off.
- `drives(data, day, starts, router, closures)` gives the drives to the
  trailheads, from our router, without the passes that close in winter.
  `ends`, `minutes` and `state` are by place and then by route. `ends` has the
  `name` where the car stops on that day, its `stand_in`, and
  `road_to_trailhead_closed`. With no known start or road, all three are `null`.
  [place-drives.sample.json](../examples/place-drives.sample.json) is a sample.
  The first start is the person who asks. Only that one gets `minutes`. A
  `state` is `in_the_limit`, `close_to_the_limit`, `over_the_limit`,
  `no_route`, `road_closed` or `not_known`. `pass_status` is `not_known` until a source gives it.
  With the avalanche part on there is also `ties`: see "The order inside one rank number" in
  [backcountry-page.md](backcountry-page.md).

Rules for the page:

- Show `call` and `notice` with the list, and the link of the center on each place.
- Show each `null` of a route as "not known", and never leave the line out. An
  empty list of hazards is "not known" too, and never "none".
- Show `stand_in` beside the drive: the minutes are to that point.
- A source with `"opened": false` gets the words "seen in a search result only".
- Show the hazards and the winter access of a route with its sources, their dates
  and `source_confidence`. Write "Sources: high confidence", and never only "High",
  which is also a word of the danger scale.
- Sort by nothing, and mark no place as a choice.
- Use no color that can read as a judgment: no green, yellow or red for snow,
  wind, temperature or a drive.
