# The pages and their server

`serve` is a small server of plain Python. It reads `results.json`, asks our
router for the drives, and lets `rules.py` make the call. It writes no file.

| Route | Answer |
| --- | --- |
| `GET /healthz` | 200 when the server runs, also with no results |
| `GET /readyz` | 200 when there are results to show, else 503 |
| `GET /` | The page, one app with an address for each level |
| `GET /api/results` | The values of [results.json](results-json.md) in US units, for each resort and day |
| `POST /api/call` | The call for `{"date": "2027-01-05", "starts": [{"lat": 47.04, "lon": -122.9, "limit_min": 240}]}` |
| `GET /api/places` | The backcountry places of [places.md](places.md), or `{"places": null}` when no list is set |
| `POST /api/place-drives` | The drives to the trailheads, for the same question as `/api/call` |
| `POST /api/day-call` | Resort or backcountry for a day, with the facts of both sides. See [day-call.md](day-call.md) |
| `GET /next/` | The new page. See "The new page" |
| `GET /mountains/...` | `index.json` with the resorts that have a map, and two files for each. See "The map of a resort" |
| `GET /vendor/...`, `GET /tiles/z/x/y.png` | The map library, the fonts and the elevation tiles |

Each day of the results has a `summary`, or `null` when it could not be made. Its
shape is in [summary.md](summary.md). The server makes it again after a minute, because
it depends on the time of the call. The new page shows it under the pick, and hides it
after `good_until`. A sentence with no source stays out, and the page says how many
these are, with nothing of what they say.

The data of an avalanche center is off on the server. When it is there, the page shows
each published rating with the line and the link of its credit, without a tap: in a
sentence, or in the list of `ratings_not_shown` under the sentences, also when there is
no sentence. A rating whose credit is not complete is not shown, and the page says how
many these are.

Some things stand at the top of the column, above the pick, and at the top of the
backcountry screen for the day that is chosen there. They are not a second time in the
summary, and the two kinds have their own head:

- **Published**: a rating that counts and is not surely below High, with the line and the
  link of its credit, and our sentence when there is one. High and Extreme are read from
  `credit.rating` in the same way as `sounds_high` in `backcountry/danger.py`. A word that
  the page does not know is here too, but "No rating" stands in the lower list.
- **Not clear**: a row of `ratings_not_usable` that may be High, with the texts of the
  server: the warning, "No call for this day", the reasons, and the link to the official
  forecast. The page never says the rating there. Rows of the day with the same warning, call, reasons
  and link are one box that names every place, with each source beside its own places. When
  `not_out` is `true`, the box also says that the forecast for this day is not out yet, and
  that the warning is about a rating from `center` that ends before this ski day starts. It
  says so only for the places where it is so, and a reason of the server does not count for
  it. That center can be another one than that of the place, so its name never stands with
  the forecast.

The other rows of `ratings_not_usable` are below the sentences, without a tap. Rows that
are the same in everything are one row with all of their places. A rating with no place says
"Place not known". The source of a possible High stays when one of its times is missing, and
the page says which time is not known.

An open resort takes the place of the weather in the summary. The avalanche ratings stay.
A warning that comes in later does not move the focus or the text that a person reads. A
screen reader says it, and a person who has scrolled down gets a button to the top.

At `good_until` the sentences and the ratings go away, also in a page that stays open or
on a device that slept. The page then shows `after_good_until` at the top or in the
summary, where the ratings were, and nothing when it is `null`. An end that nobody can read
is over. Each rating also has its own times: the page hides it from `valid_to` on, and before
`valid_from`. The start counts for the shown day, so the rating for tomorrow is there today.
One that is or may be High shows when it starts before 5 PM of that day, because it then
holds for a part of the ski hours. One that is surely below High shows when it holds at 7 AM.
A rating with a word that the page does not know counts as one that may be High here. One
line says that a rating is not shown and why. When the weather is too old to show, the
ratings of each day are still there, because they have their own times.

The backcountry screen has the same ratings under its days: those below High with their
credit, and the places that have none, with the reasons and the link to the official forecast.

`avalanche_state` in the results says if the part is on:

| Value | On the new page |
|---|---|
| no field, `"off"` | Nothing |
| `"ok"` | The ratings. A day with no `summary` is as `"missing"` |
| `"missing"`, or a value that the page does not know | A box at the top of both screens: the information could not be loaded, with the links to the official forecasts that the page has |

With the part on, each answer has `server_time`. The page compares it with the clock of the
device when the answer comes. When they are more than 5 minutes apart, when there is no time
that it can read, or when the clock went back since then, the page takes each published
rating out. A box at the top of both screens says that the clock is the reason. The
warnings that name no rating stay. For each day whose answer had a rating that is or may be
High, a second box says so, with no level, and "No call for this day". The days come from the
answer and not from the clock of the device. The words of this check are in `web/src/lib/device-clock.ts`.

The old page has no ratings. With the part on it has one line that says so, with a link to
the new page.

The new page reads the results again when it is in sight and the last read is over 10
minutes old, or when `good_until` of a day comes. When one of two High ratings ends, the other
stays for up to 25 seconds, until the new answer is there. When the new answer is over too,
as with a server clock that is a bit behind, the page asks again after 10 seconds and then
seldom, for 2 minutes. After a read that failed it waits 1 minute, then 2, 4 and 8, and then 10. The
results of before stay with their own times, and the page says from when they are. With no
results at all, the backcountry screen says that something can be missing there.

## Where the results come from

With no `DATABASE_URI`, `serve` reads `results.json` in `RESULTS_DIR`. With one, it
reads the newest row of `page_results` ([stored-results.md](stored-results.md)) and no
file, so the page and the collector can run apart. It asks each minute, in a
thread of its own. A visitor gets the last good results from the memory: a new
read, a slow database or a lost one never stops the page. The page says how old
the results are. A new server is ready (`/readyz`) when it has its first results.

## The units

A person sees US units only: snow in inches, height in feet, temperature in F and
wind in mph. `ski_planner/units.py` is the only place that converts, and both
answers below are already in US units. The page only adds the name of the unit.
The end of a field name is its unit: `_in`, `_ft`, `_f`, `_mph`, `_min`.

Snow has one decimal. The rule compares that same number, so show it with one
decimal and do not round it again. `results.json` keeps the metric values of the
sources, and no answer passes them on.

The elevation tiles hold meters. A 3D view changes the heights of an answer
back with `tileHeight` of `model.js`, for the drawing only.

A missing value is `null`. It is never 0, and the page says that it is not known.

## GET /api/results

| Field | Meaning |
| --- | --- |
| `schema` | 1 |
| `run_at` | Start of our last read of the sources, in UTC |
| `old_after_hours`, `too_old_after_hours` | Limits for the age of `run_at`: 12 and 24. See "Old forecasts" |
| `report_old_after_hours` | Limit for the age of the report of a resort: 24 |
| `floor_in` | 2.0. Below this median a resort cannot be the pick |
| `resorts[]` | `id`, `name`, `state`, `lat`, `lon`, `url` of the resort, and `base_ft`, `mid_ft`, `top_ft` |
| `days[].date` | The ski day. Its snow falls in the 24 hours that end at 07:00 on this date |
| `days[].resorts[]` | One row for each resort, with the fields below |

Each row of a resort on a day:

| Field | Meaning |
| --- | --- |
| `id` | The resort |
| `votes` | One entry for each of `ecmwf`, `noaa`, `canada`, `dwd` and `ukmo`, or `null` |
| `votes.*.snow_in` | New snow at the middle height, by this center |
| `votes.*.model`, `source_time`, `source_time_basis`, `read_at`, `url` | Where the vote comes from, as in [results.json](results-json.md) |
| `votes_arrived` | How many of the five centers have a value |
| `median_in` | The median of these votes. The call has the same number |
| `temp_f` | Mean air temperature of the 24 hours at the middle height |
| `wind_mph` | Strongest wind of one hour |
| `gusts_mph` | For each forecast: the strongest gust of the date, midnight to midnight, or null |
| `snow_line_ft` | Our estimate of the snow line, to 100 ft |
| `snow_by_elevation` | A list of `[height in ft, new snow in inches]`, from low to high, or `null`. See "Snow by height" |
| `station` | `snow_in`: new snow at the station in the last 24 complete hours, from the measured water. `time` and `url` say when and where. It is of the past, and the same for each day |
| `report.state` | `read`, or `link_only` when we do not read the report of this resort |
| `report.url` | The page of the resort. Always there |
| `report.fields` | Empty for `link_only`, and when we could not read the report |
| `report.fields.open_status` | `open`, `closed` or `not_known`, for this ski day. No reader gives `closed` today, and a count of zero is `not_known` |
| `report.fields.time`, `read_at` | Time of the report, and of our read. A report with no time, or older than the limit, is old: do not show its numbers |
| `report.fields.new_24h_in`, `new_48h_in`, `new_72h_in` | New snow, as the resort says |
| `report.fields.base_in`, `top_in` | Depth of the snow at the base and at the top |
| `report.fields.lifts_open`, `trails_open` | Open lifts and trails |
| `report.fields.none_open`, `none_open_time` | `lifts` or `trails` when the report counts zero of them, else `null`, and the time of that count or `null`. The resort stays in the call, so show it: "Report: 0 lifts running, as of Thu 6:00 AM. Check before you go." With no time, say that the resort gives none, and never show `read_at` in its place. It is there for the next ski day only. Do not show it when `none_open_time` is older than `report_old_after_hours`, or `read_at` when there is no `none_open_time`. The age of `report.fields.time` does not count: the lifts of Mt. Bachelor can be new beside an old snow report |

## POST /api/call

One to six starts, each in Washington or Oregon, with a limit of 15 to 600
minutes. The answer has:

| Field | Meaning |
| --- | --- |
| `date` | The ski day of the question |
| `pick` | The ID of the resort, or `null` |
| `reason` | `pick`, or why there is none: `no_new_snow`, `no_resort_in_limits`, `no_open_resort`, `drives_not_known`, `no_forecast`, `forecasts_too_old` |
| `nearest` | With `no_resort_in_limits`: the resort with the shortest longest drive |
| `confidence`, `confidence_before_steps` | `high`, `medium` or `low`: the level, and the level from the votes alone |
| `confidence_steps[]` | Each step down: `open_status_not_known`, `pass_status_not_known`, `report_old_or_contradicts_itself`, `missed_yesterday` |
| `backers[]`, `votes_arrived` | The centers that back the pick, and how many centers have a value for it. Together they are "3 of 5" |
| `centers.*.best_in` | The best value of this center at a resort that is open and in the limits. A vote is compared with this number |
| `centers.*.below_floor` | `true` when the best value is below `floor_in`. Then this center backs nobody, and its votes still count in the median and in `votes_arrived` |
| `runner_up` | The answer of the same rule when the pick is closed |
| `drives[]` | One entry for each start: `state` of each resort (`in_the_limit`, `close_to_the_limit`, `over_the_limit`, `not_known`), and `minutes` for the first start only (design, section 4.1.4) |
| `ranking[]` | Each resort in the order of the rule: `id`, `rank`, `removed` (`closed`, `over_limit`, `drive_not_known` or `null`), `kept` when it has enough backers, `backers`, `votes_arrived`, `median_in` |
| `flips.snow[]` | The same rule with less snow at the pick, in steps of half an inch: `less_in`, `pick`, `reason`, `nearest` |
| `flips.limit[]` | The same rule with another limit for the first start: `limit_min`, `pick`, `reason`, `nearest` |
| `floor_in` | 2.0, as above |
| `rules_version` | The version of the rule that made this answer |

## Old forecasts

When `run_at` is older than 12 hours, the page says so at the top. When it is
older than 24 hours there is no pick and no list, only "The forecasts are too
old", and the server does not ask the router.

## Privacy

The starts are in the storage of the browser. The page sends them for one
answer, and the server keeps them in memory for that request only. The access
log has the method, the route, the status and the time. A test looks for the
starts in the logs, in each answer and in each file. A point on the map is
rounded to about half a mile before it leaves the phone.

## The map data

`python3 -m ski_planner.web.assets FOLDER` fetches it in the image build. The
browser calls no third party, and the content policy of the page forbids it.

| Part | Source | License |
| --- | --- | --- |
| MapLibre GL JS 6.23.1 | npm, with the checksum of the registry | BSD 3-Clause |
| Barlow Condensed, Atkinson Hyperlegible Next | npm (Fontsource), with checksums | SIL Open Font License 1.1 |
| Elevation tiles | [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) on AWS Open Data | Open data, with the [credits](https://github.com/tilezen/joerd/blob/master/docs/attribution.md) that the page shows |

There are 615 tiles, 70.4 MB in total: Washington and Oregon to zoom 8, and about
3 miles to each side of a resort at zoom 13. One checksum covers
all tiles. After a change of the register or of the zooms, the command prints
the new one.

## Snow by height

The 3D view colors the land by height. The server takes the median and the
temperature at the middle height, and uses `snow.py` for the share of snow and
for the change with height. It is an estimate. Below a snow share of 0.2 at the
middle height there is no layer.

## The new page

The folder `web/` has the page that replaces the old one: React, TypeScript,
Tailwind and the components of shadcn/ui, with our own look. A Node stage of the
Dockerfile builds it to static files, and this server gives them at `/next/`. The
image that runs has no Node. The old page stays at `/` until the new one has all
of it.

### The two sides of the new page

A switch on top of each screen has two sides, **Resorts** and **Backcountry**. They share nothing else: each
has its own color band, its own filters and its own lists. The filters are one sentence, and each choice in
it is a plain select.

| Side | What it has |
| --- | --- |
| Resorts | The map of a resort, each High or warning, one pick, the sentences of the day, then all resorts with the drive and the new snow |
| Backcountry | With the sample: [the areas and their spots](backcountry-page.md#try-the-screen). With a list of places: their weather. With none of them it says that it has nothing yet |

A window of 800 px or more shows the map on the left and the text on the right. The colors, the switch, the
columns and the sections are in web/src/components/sides.tsx.

The page keeps the starts in the browser, under the same name as the old page.
It computes no pick.

Under the numbers of a resort is "Each forecast", and there each tap gives more: a reason, then its numbers,
then "Source" with the model, its run, our read and the link. "What would change it"
shows `flips` as text: the answer of the same rule with less snow at the pick, or
with another drive limit. The page makes none of these answers. A report that is too
old, or has no time, shows no numbers.

With a list of backcountry places, the side "Backcountry" shows their weather, at
`#places`. It is weather only, in the order of the list, with the link of the
avalanche center on each place. With no list the side says so. The places come from
the same source as the results: the database, or `places.json` in `RESULTS_DIR`.

The list "All resorts" has one row for each resort, in the order of `ranking[]`. A
tap opens the resort: its map, its five forecasts and what the rule says about it.
The open resort is in the address as `#resort=<id>`, so that the back button
closes it. The map of a resort loads only when the resort is on the page.

With a start, "Compare" shows the same resorts as dots: up is more new snow, left is
a shorter drive from the first start. The dashed line is the limit of that start, and a
resort that the rule left out is grey. The chart gives no order. A resort with no
forecast or no drive time is named under the chart, and never drawn at 0.

To change a version, change `web/package.json` and let npm write the lock file, in
the image that the Dockerfile names. Nobody writes the lock file by hand.

A button in the band of both sides, "Can't decide?", opens a screen that compares a resort with a tour for a
day. See [day-call.md](day-call.md#the-screen).

## The map of a resort

`src/scene/` draws the mountain in WebGL 2, with no map library. The heights are on
a grid of 10 m, from the elevation tiles of zoom 14. A resort on more land than
Crystal Mountain gets a grid of 12.5 m and wider spaces between its trees, because
that one is the largest that a person tried on a phone. The trees stand where an
aerial photo shows trees, and the place of a tree inside its cell of 5 m is drawn.
The heights are drawn 1.4 times as tall, and the page says so. The chairs move
as a picture only, and the page says that too.

The page starts with less detail on a slow device, and goes down when the frames
take too long while a person turns the map. A device with no graphics chip, or
with frames over 100 ms at the lowest detail, gets the map from above, with a
button to open the 3D mountain anyway. `?detail=high`, `medium`, `low` or
`flat` sets it for a test. A browser with no WebGL 2 gets the same map from above.

[mountains/README.md](../mountains/README.md) has the sources and the licenses. A
resort with no files there has no map, and the page says so.

## The 3D view of a spot

`web/src/components/spot-mountain.tsx` shows the mountain of one backcountry spot with its routes. It
draws with `src/scene/`, like the map of a resort. The page loads it, and the ground, only when somebody
opens a spot.

It is one component for any box. The size comes from `className`, and the rest from five values: a
label, the map, the ID of the route that stands out, a function that gets the ID of a route that
somebody taps, and one that hears when the mountain is drawn. It knows nothing about the screen around it.

One finger to the side turns the mountain, two fingers zoom, and one finger up or down scrolls the page.
The wheel zooms after a click on the view, or with Ctrl. The keys are those of the resort map. A browser
with no WebGL 2 gets a text. A slow device gets a text and a button.

**The ground.** The answer names a folder in `land`, for example `/api/backcountry-sample/land/`. With no
`land` the page says that there is no view yet. The folder has three kinds of files, in the form of the
resort maps:

| File | Content |
| --- | --- |
| `index.json` | The IDs of the places that have a view |
| `ID.json` | As for a resort (`About` in `web/src/scene/pack.ts`), with empty `runs` and `lifts`, and with `routes` and `ground_sources` |
| `ID.bin` | The heights and the trees, packed as for a resort |

A route in `routes` has these fields. A line is x, y, x, y and so on, in meters east and north of the
center.

| Field | Content |
| --- | --- |
| `id`, `name` | As in the answer |
| `points` | The way up, from the start to the end. A solid line |
| `down` | The way down, from the end to the start. A dashed line. Null: not known, and the note under the view says so |
| `sketch` | `false` when the line comes from a source. Each other value, or none, makes it a sketch: a white line with a colored edge, and the words "our sketch" on the line and in the list |

`ground_sources` is a list of the sources of the ground, each with a `title` and a `url`. The `url` can be
null. The page shows each title under the view, with a link when the address starts with `https://`. An
address that is no text gives no link. With
no list, an empty one, or a source with no title, the view draws nothing and says why. The map of a
resort does not have this field and needs none. The view of the resorts does not show sources, so it
draws no spot at all: nothing from the folder of a spot, and no file with `routes` or `ground_sources`.

The server reads the files at run time, and none of them goes into the image. A real spot needs these
files and a `land` in its answer, and no change of the page.

`route-lines.tsx` is the list of the routes. A tap on a row lights up its line, and a tap on a line its
row. Each route has a color of its own, and none is a color of the danger scale.

Today there is only invented ground. `ski_planner/web/sample_land.py` computes it from formulas and a
fixed seed when somebody first asks for it, and reads no file. Length and climb fit the notes of each
route. The lines are invented as well. Some are marked as a sketch, so that the sample shows both kinds.

Heights are drawn 1.4 times as tall here too. "How to read this view" under the 3D view says so, and
what the lines mean. In sight without a tap are the source of the ground and a way down that is not
known. The source of the sample ground says that it is made up.

## Tests

`tests/test_web.py` runs with the unit tests. `tests/page/page_test.py` opens the
pages in Chromium on a phone size and a desk size, in the workflow `page.yaml`,
and keeps the pictures as an artifact. `tests/page/next_test.py` does the same for
the new page, and measures its size and its speed. The unit tests of the new page
run in the Node stage of the image build.

## The preview site

With `PREVIEW_DIR` set, `serve` shows samples and asks no other host. The live
site never sets it. The folder has two files, and `examples/` has both:

- `results.json`: a sample of the results. The server moves its days, so that the
  first one is the next ski day. The numbers are not a forecast.
- `drives.json`: fixed minutes from each town of the page to each resort, from the
  public OSRM demo server. They know no traffic and no closed pass. A start that
  is not a town of the list gets no drive time.

The dev site can also have `BACKCOUNTRY_SAMPLE=on`, for the screen in
[backcountry-page.md](backcountry-page.md#try-the-screen).

Each page has a strip on top that says so. Code of a branch can remove the strip,
so the name of the host is the real mark of a preview.
