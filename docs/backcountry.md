# The backcountry view

The rules for backcountry places: published danger, terrain class, cautions
and rank (Design Doc 0024, sections 4.1.3 and 5.3, Appendix B, ADR-106). The
code is in `ski_planner/backcountry/`.

**It is off.** Two settings turn it on, and each needs the exact word
`on`: `AVALANCHE_DATA` and `TERRAIN_CLASS`. Then the page uses it
([backcountry-page.md](backcountry-page.md)).
When one of them is off, the code does not load the inputs. The result has
only the link to the official forecast and the fixed texts.

## Where each rule is

| Rule | Code | Tests in `tests/test_backcountry.py` |
| --- | --- | --- |
| 1. Both parts, or the published danger alone | `place.line_of` | `BothPartsOrTheDangerAlone`, and `tests/test_rule_1_exception.py` |
| 2. Never lower than published | `danger.published` | `NeverLowerThanPublished` |
| 3. Only add caution | `cautions.of_weather`, `place.look_at` | `OnlyAddCaution` |
| 4. Easier class only with agreement | `terrain.cell_class`, `terrain.with_margin` | `HarderClassOfTwo` |
| 5. More careful value counts | `danger.published`, `cautions.of_weather` | `MoreCarefulValueCounts` |
| 6. Say what we cannot know | `words` | `SayWhatWeCannotKnow` |
| 7. No rank without a level | `danger.fault`, `place.rank`, `place.call` | `NoRankWithoutALevel` |
| 8. Code computes | all of it, and `check.faults` | `CodeComputes` |
| The credit is required | `danger.credit_is_complete` | `Credit` |
| Off by default | `view.settings`, `view.view` | `Off` |
| A High with no place stops the call | `danger.may_be_high`, `place.highs`, `place.rank` | `HighWithNoPlace` |
| No name, list or kind of number hides a High | `danger.concerns`, `danger.may_be_high`, `shared.BANDS` | `EachHighIsFound` |
| Places that no center covers | `place.has_no_center` | `PlacesWithoutACenter` |
| Yesterday and tomorrow say nothing | `danger.is_apart` | `OtherDays` |
| Ages are true hours | `shared.age` | `AgesAreTrueHours` |
| The zones and bands are proven | `Place.bands_proven`, `danger.published` | `ZonesAreProven` |
| Values that contradict each other | `cautions.fits`, `cautions.counts`, `cautions.terrain_fits` | `Contradictions` |
| Harder terrain within 120 m | `terrain.place_class`, `cautions.of_terrain` | `HarderTerrainNear` |
| The slope above a place | `slope_above.slope_above`, `terrain.slope_above` | `tests/test_slope_above.py` |
| The second check | `check.faults` | `SecondCheckLooksAgain`, `SecondCheckOnItsOwn` |
| The rules and the check round and count alike | `shared.steepness`, `shared.all_centers_voted`, `place.hold_back` | `OneRoundingAndOneVoteRule` |
| The call ends with its ranks | `view._rank_until` | `TheCallEndsWithItsRanks` |
| Past days and equal ids | `place.look_at`, `view.view` | `DaysAndIds` |
| Two lists of refused words | `ski_planner/forbidden_words.py` | `SayWhatWeCannotKnow` |

## The exceptions to rules 1 and 3

Design Doc 0024, version 1.2, gives two of the rules one exception each. Both are
accepted since 2027-01-01.

- **Rule 1.** When our terrain class is missing, the page may show the published
  danger alone, with its valid time, center and link, and the words "Terrain class
  not known". That place gets no rank. Our class never shows without the published
  danger. This is built, and it is off with the rest. How it works is below.
- **Rule 3.** Harder terrain in a place, or less than 120 m (about 390 ft) away, adds
  one caution, and the caution counts in the rank. It can only move a place down among
  places with the same published danger. This is built, and it is off with the rest.

The exception to rule 1 is for a missing class, and for nothing else:

- `places[].line.terrain` then has `class: null` and the words in `not_known`. No other field
  says anything of our terrain: no caution, no conflict, no count of cells. `no_caution`
  is null, because nobody looked at the terrain.
- Each other reason for silence is as strict as before: a level that is over, not out yet,
  too old or not for the whole day, a clock that is not right, a possible High, zones that are
  not proven, a place with no center. Then there is no line.
- A High or Extreme of such a place shows, and only this place goes behind the ranked ones, as a
  place with a class does. Up to version 1.3 of the design it stopped the call and each rank. With
  no rank at any place, the call is "No call for this day".
- When the rules know of a High that is not in the line, there is no line.
- The second check (`check.py`) refuses a rank without a class, a word about the terrain
  without a class, and a rank beside a High that no line shows.
- The summary has the same rating with the same words in its credit ([summary.md](summary.md)).
- Both settings are still needed. `TERRAIN_CLASS` off turns all of it off.

## The slope above a place

Design Doc 0024, version 1.3, section 4.1.3. An avalanche can run far out onto flat ground that
the map calls simple. Then the caution "Slope above" is the only thing that says so.

**It is not checked yet, so it gives no answer.** `slope_above.CHECK` is `not checked yet`. Until
the rule has passed a check against our own run of the terrain model, each place with a class
says "Slope above not known" and gets no rank. Each cell in a runout of that run must get "yes".
With one missed cell the rule stays off. The check is not built. Only a change of that one line
turns the rule on, and a test holds that no other code writes the state.

The first line that applies counts (`terrain.slope_above`):

| Case | The place |
| --- | --- |
| It is in a runout of the terrain model, when we have one. One yes is enough | The caution "Slope above". Before the check has passed, no rank |
| The check has not passed | "Slope above not known", no rank |
| Ground of 16 degrees or steeper stands above a cell of the place, and the straight line down to that cell is 16 degrees or steeper | The caution "Slope above" |
| An elevation is missing where such a line can reach | "Slope above not known", no rank |
| All other cases | No caution |

"Slope above not known" shows the class, and the place is on the list with no order. A missing
runout is no fault any more.

The answer says which case it is, in `line.terrain.slope_above.state`:

| State | Meaning | Words beside the class | Reason for no rank |
| --- | --- | --- | --- |
| `not_checked` | The rule has not passed its check. Each value of `CHECK` that is not `passed` counts as this, and so does an answer with no state or an unknown one | "Slope above not known" | `slope_above_not_checked` |
| `not_known` | The rule has passed, and it has no answer for this place | "Slope above not known" | `slope_above_not_known` |
| `known` | The rule has passed, and the answer is yes or no | "Slope above" for a yes, with the words on short steeper parts, and nothing for a no | None from the slope |

With a runout of the terrain model, a place has the caution "Slope above" before the check has
passed. Then the words are "Slope above", the state is `not_checked`, and there is no rank. The
second check (`check.py`) works the state out by itself. When the two differ, the place loses its
line, and so its class.

If the check has passed stands in one line only, `CHECK` in `slope_above.py`. It is not part of
the terrain of a place. So a stored record can not turn the rule on: one that brings such a field
is refused.

**An answer says its limit,** in `slope_above_from_deg` of the terrain of a place. With another limit
than `LIMIT_DEG`, or with none, the answer is old and counts as "not known". So an answer made with
the 18 degrees of before gives no rank and no "no slope above".

**Short steep parts.** Our elevation smooths them away. So wherever the caution "Slope above" or
"Steep ground" shows, the page says: "Short steeper parts are not seen. The real slope close by can be several degrees
steeper." It is part of the reason of the caution, and for "Slope above" also of the words beside the class.

**Steep ground** starts at 25 degrees of the steepest slope in the area of a place. It is one caution
and counts once in the rank. It says two things: slab avalanches can start there, and "Ground of 30
degrees or more can be close by." `slope_above.steepest(elevation, inside, cell_m)` gives this slope:

- **The careful way:** the larger of the plane through the 8 cells around and the steepest line to one
  of them. It is never lower than the plane alone. So a place of harder terrain can now fit its slope
  where the plane alone would give "No data". It then always has a caution.
- **Cells of 10 m only.** The 25 degrees were measured on them, for single spots. An area has many
  cells, so it gets the caution more often than a spot.
- **Not known** is `None`: a height is missing in the place or beside it, or the cells have another size.
- **A stored slope says how it was read,** in `max_slope_way`. With another way than `CAREFUL`, or with
  none, it counts as not known, and the place has no class and no rank.

Nothing calls `steepest` yet. The code that will read the ground of the real places must.

`slope_above(elevation, inside, cell_m)` in `ski_planner/backcountry/slope_above.py` is the whole
rule. It gets the heights in metres in rows, the cells of the place in the same shape, and the
size of a cell in metres. It gives `yes`, `no` or `not known`. It needs the standard library only,
so `tools/terrain_model` can call it too. For the answer of each single cell, as the check needs
it: `Ground(elevation, cell_m).above(row, column)`.

**`cell_m` is metres on the ground, with square cells, and never the size of a cell in a web map
projection** (Web Mercator, EPSG:3857). There a cell of "30 m" is 20.5 m on the ground at 47 degrees
north, and the rule would say "no" below a slope of 25 degrees. The terrain tool uses UTM
(EPSG:32610), which fits. Nothing checks the projection yet: the code that reads the grid must.

- **How far up it looks.** To (4,400 m minus the height of the cell) / tan(16 degrees). No ground
  of Washington and Oregon is higher: Mount Rainier has 4,392 m. So a longer line meets no
  ground, and the rule cuts off nothing. That is 15.4 km from sea level, 11.9 km from 1,000 m and
  8.4 km from 2,000 m. **The grid must reach that far past the place on each side.** When it ends
  earlier, the answer is "not known" and not "no".
- **Steep ground** is steep by one of two ways: the plane through the 8 cells around, or the line
  to one of them. Each of them alone makes some slopes too flat.
- **The line** goes from the middle of a cell to the middle of a cell. 15.95 degrees counts as 16,
  with the one rounding of all slopes here.
- **Missing elevation** is a cell with no number, or one under -100 m or over 4,400 m, such as
  -9999. It can be as high as the highest ground. A cell with a height and a missing cell beside
  it can be steep.
- **It warns too often**, and that is accepted: it sees no ridge between and no forest. It does not
  see an avalanche that runs out flatter than 16 degrees.
- **Open: a cell at the top of a slope** has no steep ground above it, so the rule says "no". Before
  the check is built, read whether the terrain model counts such a start cell as runout. If it
  does, what counts as a miss is a new decision of the design, not of the code.
- **Open, for the step that builds the check: tie "passed" to what passed.** Today somebody can
  change the limit, the way a slope is measured or the size of the cells, and `CHECK` stays as it
  is. So that step has to keep the result of the check with the hash of `slope_above.py` and the
  size of the cells, and a test has to compare them.
- **A smooth elevation grid hides a short steep part.** With cells of 30 m more of it is hidden than
  with 10 m. The check has to use the grid that the app will use.

**What it costs.** Measured in the sandbox on made-up mountains, for one place. It is needed one
time for each place and map, and never for a page.

| Grid | Cells of the place | Time | More memory |
| --- | --- | --- | --- |
| 10 m, 24 x 24 km, 5.8 million cells | 8,700 | 7 seconds | 160 MB, and 250 MB for the grid as lists |
| 30 m, 24 x 24 km, 640,000 cells | 900 | 1 second | 22 MB |

## The numbers of the cautions

A limit in US units is the metric limit, rounded down to one decimal. A value
is rounded to one decimal before the code compares it. So a value at the metric
limit always gives the caution, and a value just below it can give it too.

| Code | Design | Limit in the code | Source | How sure |
| --- | --- | --- | --- | --- |
| `new_snow` | 10 cm in three days | 3.9 in | Swiss avalanche leaflet, 2005 and 2026 | medium: read in the original. A rule of thumb from Switzerland, not tested in the Cascades |
| `much_new_snow` | 30 cm in three days | 11.8 in | Swiss avalanche leaflet, 2005 and 2026 | medium: read in the original. A rule of thumb from Switzerland, not tested in the Cascades |
| `cold` | colder than -5 C | 23.0 F | Swiss avalanche leaflet, 2012 | medium: read in the original, a rule of thumb |
| `strong_wind` | 40 km/h or more | 24.8 mph | Swiss avalanche leaflet, 2012 | medium: read in the original, a rule of thumb |
| `wind_moves_snow` | 4 m/s or more | 8.9 mph | Li and Pomeroy 1997 | medium: the passage in the original is read. The start of the range, the average is 7.7 m/s |
| `steep_ground` | 25 degrees or more, read the careful way | 25.0 degrees | Perla 1977, Slab avalanche measurements, abstract | medium: the abstract is read. 205 slab avalanches |
| `slope_from_18` | not in the design | 18.0 degrees | Our own rule | none: our own choice |
| `slope_above` | 16 degrees, the ground above and the line down |  | Our own rule from the shape of the ground, or a runout of the terrain model | none: our own choice |
| `harder_terrain_near` | less than 120 m away |  | Our own rule | none: our own choice |
| `rain_on_snow` | any rain | 0.0 in | Our own rule. The sign is in the Swiss avalanche leaflet, 2012 | none: our own choice |
| `weather_not_known` | older than 12 hours | 12 hours | Our own rule | none: our own choice |

"Medium" means that somebody read the passage, or the abstract, and not that the number is
proven for the Cascades:

- **Snow.** The leaflet calls 10 to 20 cm in 1 to 3 days critical in unfavorable conditions, 20 to
  30 cm in medium ones and 30 to 50 cm in favorable ones. We use 10 cm in all conditions, because
  the app cannot see the old snow surface, and 30 cm for the second caution.
- **Strong wind.** The edition of 2012 has "over 40 km/h", as one of the unfavorable conditions for
  new snow. The edition of 2005 has over 50 km/h, and the parts of 2026 that were read have no
  number. It gives no height and no averaging time.
- **Cold.** The editions of 2005 and 2012 have -5 to -10 °C. We use the warm end.
- **Wind moves snow.** 4 m/s is the low end of most cases, not the lowest one. It was measured in
  the Canadian prairies, not in mountains. Nothing in it is about falling snow.
- **Steep ground.** Of Perla 1977 only the abstract was read.
- **Rain.** "Any rain" is our own choice. The edition of 2012 names rain as a sign and gives no
  amount. The edition of 2022 was not read, so no text names it.

The page shows the source. So a source names only what was read, and has no number of our own notes.

These numbers are our own, and need a check with real data before the view goes
on: a level is valid for 72 hours at most, its issue time is 72 hours old at
most, a model run is 24 hours old at most,
and 1 mm of frozen water is 0.2 to 5 cm of snow, with 1 mm of slack for rounding.

## The JSON

`view.view` returns it. Two sample files show each case:
`examples/backcountry-sample-on.json` and `examples/backcountry-sample-off.json`.
All values in them are invented. `python3 tests/backcountry_sample.py` writes
them again, and a test compares them with the code.

| Field | Meaning |
| --- | --- |
| `state` | `off` or `on`. With `off`, only `call.text` and the `id`, `official_forecast` and `notes` of each place exist |
| `call.text` | The sentence above the list |
| `call.not_placed` | Where a High stands that the app cannot place: center, zone, band, times and link. It has no rating, because no line shows it |
| `call.remove_after` | The first end of a line, of a rank or of a High behind the sentence. At this time, an open page shows "No call. Read the official forecast" instead of the sentence. Null: no such time |
| `call.credits`, `call.ours` | The ratings behind the sentence, and the text that it is our own result |
| `late` | The text on the age of a level. It stands beside the link to the official forecast |
| `failed_checks` | Names of failed checks. A fault of one place takes the line of that place, and the rank of all. A fault of the whole list takes each line. A High still gives "No call for this day" |
| `places[].where` | `ranked`, then `high_or_extreme` (no number), then `not_ranked` (its own list, with no order) |
| `places[].rank` | The rank number, or null. Places can share a number |
| `places[].not_placed` | Null, or a fixed text that the center has a newer or higher rating, the link to the official forecast, and where the rating stands |
| `places[].not_placed.not_out` | `true` only when it is proven that the known High is over, each band and center of the place has a reading, and all of them end before the day. Or else `false`. It changes neither the text nor the call |
| `places[].line` | Danger and class, or the published danger alone, or null. Null means "No data": show the `reasons` |
| `places[].line.published` | The highest danger, and in `credits` each rating as published, for each zone and band |
| `places[].line.terrain` | Our class, the text that it is ours, and the notes that go with each class. With no class, `class` is null and `not_known` has the words that must stand beside the danger. Else `not_known` is null. `slope_above` has the `state` and the `notice` that must stand beside the class ([the slope above](#the-slope-above-a-place)), and it is null with no class |
| `places[].line.conflicts` | Two sources that differ. The more careful one counts |
| `places[].line.remove_after` | At this time, an open page removes the line, the class and the rank |
| `places[].line.remove_rank_after` | At this time, an open page removes the rank |
| `places[].cautions` | Name, reason, value, limit, unit, source, and how many of the five votes meet the limit. That is 0 when only the known hours of a vote with a gap meet it |
| `places[].no_caution` | The text for a place with a class and no caution. Null: do not write that there is none |
| `places[].new_snow` | An upper number for the new snow of three days in inches, the same as in the caution, or null when it is not known. `counted` says if water in the cold or the known hours make it higher. Never part of the order |
| `places[].high_is_possible` | True when a High is in force that may apply at a place with incomplete data. It is for the call alone: with no rank left, the page says "No call for this day". Do not show it at the place |
| `places[].notes` | Two fixed texts for each place, on each screen |

The name of a band (`band`) is one of `below_treeline`, `near_treeline` and
`above_treeline`. A page shows it in words.

What a page must do:

- Show each credit (center, rating, issue time, valid time, link) next to the
  data that uses it, on each screen. A footer is not enough.
- Show `ours` next to our class, cautions and rank.
- Show `line.terrain.not_known` next to the danger when it is there.
- Show `where: not_ranked` places with their reasons. Never leave them out.
- Never use the colors of the danger scale for a class.

## Choices where the design leaves room

Each one takes the careful side.

- A near cell with no value, or past the edge of the grid, counts as harder
  terrain for the margin.
- The margin is measured between the edges of the cells, which gives the four
  cells of 30 m that the design names.
- A second reading that does not count makes its band missing. A reading that is
  over, or that starts at 17:00 on the ski day or later, is left out.
- A reading of a touched zone with a band name that is not known gives no level.
  When it is High or Extreme, it stops the call.
- Names of zones and centers that differ only in spaces or capitals are not the
  same name, and not another place. They count as not known.
- All five votes must be there with each value. Else the weather is not known.
- **Snow with a gap.** When hours are missing in a vote, the page still knows the snow of the other
  hours (`at_least` in [places.md](places.md)). It counts for "New snow" and "Much new snow" when it
  meets their limit, and the highest number shows. It is no vote, so "Weather not known" and no rank
  stay, and no other caution looks at it. The design does not name this case.
- **The water of these hours.** It counts as well, at 1.5 cm of snow for each mm, when it is cold:
  one of these hours, or any of the votes, is at -5 C or colder. That is the limit for a whole vote
  too. Water in an hour with no temperature may be cold, so it counts. Warm water does not. One cold
  hour is enough for all of the water, so rain can be in the number. Then the reason in the caution
  says that the real number can be lower or higher, and not "at least this much".
- **Water beside a missing forecast.** When one of the five votes does not count, nobody knows that it
  is warm. So the water of the others counts as snow for a caution at any temperature, also when it is
  rain.
- **Words for water.** When the number in a snow caution comes from water that counts as snow, the
  reason says so, and that the number can include rain. This is so beside a missing forecast, and also
  when all five are there and one has a cold hour. Plain snow gets no such words.
- A vote that is missing, too old or broken costs its own place the rank, and no other place.
- The second check (`check.py`) reads the same numbers by itself: a missing caution for known snow,
  a caution with less snow than a vote or the known hours have, and a rank without five whole votes
  are faults.
- "Three days" runs from 07:00 three days before the ski day to 17:00 on it.
- "Colder than -5 C" includes -5 C.
- A shared rank number counts its places: 1, 1, 3.
- A High or Extreme that the app cannot place gives "No call for this day" and removes
  each rank. That is a High with no terrain data, with an old read, from noon on,
  or in a zone or band that the list of the place may miss. When the list is not
  proven, each High of the centers of the place counts. When no center of the
  place is known, each High of all centers counts. Only a High past its end
  time, or for after the ski day, does not count.
- When a touched zone has no reading for the ski day, the zone can have a new name. Two centers
  can have a zone of the same name, so a zone counts as read only with a reading of each of its
  centers. So each High of the centers of the place counts then, also one that belongs to
  another place. When a center leaves out one zone and has a High in another one,
  no place has a rank.
- That stop is smaller when the last answer of the map of the center, not older than
  6 hours, has the touched zone with a level from Low to Considerable. Then only the
  place itself has no level, and a High in a zone that another place of ours touches, of
  the same center, does not stop the call. A High in a zone that no place knows still does: it can be
  the new name, also when the old name is still on the map.
- A High in a touched zone counts for the place by the name of the zone, whatever its center is.
  This is the careful side, and less proof never leaves out a High that more proof would count.
- The second check looks by its own way for a High that the row of a place does not show, in a
  zone and band of the place or under a new name (`high_is_not_seen`). Then the place has the
  warning, no place has a rank, and the call is "No call for this day".
- After a failed check a place loses its line. A High that the row of the place showed, in its line
  or as a warning, stays as a warning and still stops the call.
- A touch or a reading with no name of its center or zone gives no level.
- `Place.forecast` says if a center publishes a forecast there. Only `none` changes a
  rule: a High far away is not about this place. The place has no level, no class
  and no rank, and the page says that this does not mean less danger. `none` needs
  a source, a date, and the word that all of the place is outside each published
  zone. The source must be an https address with a host. The date must not be in the
  future, and not before the last 1 October: that day is our own choice. With no such
  proof, with a listed zone or with any other value, the place is `not_known`, and each
  High stops the call.
- A danger that is not a whole number, for example `"4"` or `4.0`, never counts as
  a level, and it does count as High.
- A High in a line stands after the ranked places, with a class or without one, and the
  others keep their rank, as in the table of the design.
- **An incomplete place** is one where only the drawing of its area is not complete
  ([zone-join.md](zone-join.md)). It has no level, no class and no rank. It shows "A High may
  apply here too. We cannot tell.", and it stops no rank of another place. This loosens a safety
  stop, and the design says so. In doubt a place is not incomplete: it needs a center in the list,
  no zone, and the exact word of the join. Each other reason why a High can not be placed stops the
  call for all. With no rank at any place, a High that may apply there gives "No call for this day",
  and the call names its source in `not_placed`.
- The second check finds these Highs by its own way. It looks at each place whose zones are not
  proven, and it has its own reading of "incomplete".
- The zones and bands of a place count only when they come from its area and the
  published zone map, and only with the number of its sources that nobody read. The table for them
  is empty ([zone-join.md](zone-join.md)), so no real place has a line or a rank yet.
- **For the wind, the higher value of each vote counts:** the one at 10 m, or the one at the height
  of the place. A vote is complete without the second one, and then the wind at 10 m counts alone.
- The grid must have the 30 m cells of the coarser map. Another size is no data.
- The class before the margin, the steepest slope and the slope above must fit. The
  first match counts: (1) the class or the slope is missing: no data. (2) Simple
  terrain: accepted. (3) "Slope above": accepted. (4) 25 degrees or more: accepted.
  (5) Challenging, and 18 degrees or more: accepted. (6) The slope above is not
  known: the class shows, because it is the harder one, with no rank. (7) All else:
  no data. So harder terrain with a rank always has a caution that says why.
- The terrain tool does not give the class and the slope of a place yet. So each
  real place is no data.
- A vote more than the five is no fault. It must be complete, it can add a
  caution, and it never stands in for one of the five.
- Each vote names its ski day, its hours and its model run.
- With no line, a place shows its weather cautions and none on its terrain.
- From 17:00 on the ski day, no place has a rank.

## The caution for harder terrain within 120 m

The caution `harder_terrain_near` comes from the distance to the nearest cell that
is challenging, complex or without a value. The distance is 0 when that cell is in
the place.

Three wishes do not fit together: this caution, "the terrain class is never part of
the order", and "harder terrain never makes a rank better". If ground in the place
did not count, a place with harder ground beside it would stand after a place with
the same harder ground in it. So it counts here, as the exception to rule 3. The
price: each place that is not simple has one caution more, and the number of cautions
is part of the order.

`shared.HARDER_NEAR_ADDS_A_CAUTION = False` takes it out of the rules and the check.
Then the class has no part in the order again, and flat ground close to complex
terrain can have no caution. The design keeps the caution, so this change needs a new
decision on rule 3 first.
