# The backcountry view

The rules for backcountry places: published danger, terrain class, cautions
and rank (Design Doc 0024, sections 4.1.3 and 5.3, Appendix B, ADR-106). The
code is in `ski_planner/backcountry/`.

**It is off.** No page and no command calls it yet. Two settings turn it on,
and each needs the exact word `on`: `AVALANCHE_CONSENT` and `TERRAIN_CLASS`.
When one of them is off, the code does not load the inputs. The result has
only the link to the official forecast and the fixed texts.

## Where each rule is

| Rule | Code | Tests in `tests/test_backcountry.py` |
| --- | --- | --- |
| 1. Both parts or neither | `place.line_of` | `BothPartsOrNeither` |
| 2. Never lower than published | `danger.published` | `NeverLowerThanPublished` |
| 3. Only add caution | `cautions.of_weather`, `place.look_at` | `OnlyAddCaution` |
| 4. Easier class only with agreement | `terrain.cell_class`, `terrain.with_margin` | `HarderClassOfTwo` |
| 5. More careful value counts | `danger.published`, `cautions.of_weather` | `MoreCarefulValueCounts` |
| 6. Say what we cannot know | `words` | `SayWhatWeCannotKnow` |
| 7. No rank without a level | `danger.fault`, `place.rank`, `place.call` | `NoRankWithoutALevel` |
| 8. Code computes | all of it, and `check.faults` | `CodeComputes` |
| The credit is required | `danger.credit_is_complete` | `Credit` |
| Off by default | `view.settings`, `view.view` | `Off` |

## The numbers of the cautions

A limit in US units is the metric limit, rounded down to one decimal. A value
is rounded to one decimal before the code compares it. So a value at the metric
limit always gives the caution, and a value just below it can give it too.

| Code | Design | Limit in the code | Source | How sure |
| --- | --- | --- | --- | --- |
| `new_snow_careful` | 10 cm in three days | 3.9 in | SLF avalanche leaflet, 2022 (WEB-030) | low: from a search extract, the original is not read |
| `new_snow` | 20 cm in three days | 7.8 in | SLF avalanche leaflet, 2022 (WEB-030) | low: from a search extract, the original is not read |
| `much_new_snow` | 30 cm in three days | 11.8 in | SLF avalanche leaflet, 2022 (WEB-030) | low: from a search extract, the original is not read |
| `cold` | colder than -5 C | 23.0 F | SLF avalanche leaflet, 2022 (WEB-030) | low: from a search extract, the original is not read |
| `strong_wind` | 40 km/h or more | 24.8 mph | SLF avalanche leaflet, 2022 (WEB-030) | low: from a search extract, the original is not read |
| `wind_moves_snow` | 7.7 m/s or more | 17.2 mph | Li and Pomeroy 1997 (WEB-031) | medium: the passage in the original is read. An average, and the range starts at 4 m/s |
| `steep_ground` | 25 degrees or more | 25.0 degrees | SLF avalanche leaflet, 2022 (WEB-030) | low: from a search extract, the original is not read |
| `slope_above` | a cell in the long runout |  | Terrain model, long runout | none: our own choice |
| `rain_on_snow` | any rain | 0.0 in | SLF avalanche leaflet, 2022 (WEB-030) | none: our own choice |
| `weather_not_known` | older than 12 hours | 12 hours | Our own rule | none: our own choice |

"Low" means that the number comes from a search extract, and nobody on this
project read the original. These numbers need a read of the original before the
view goes on. The wind that moves snow is an average: the paper saw dry snow
move from 4 m/s on.

## The JSON

`view.view` returns it. Two sample files show each case:
`examples/backcountry-sample-on.json` and `examples/backcountry-sample-off.json`.
All values in them are invented. `python3 tests/backcountry_sample.py` writes
them again, and a test compares them with the code.

| Field | Meaning |
| --- | --- |
| `state` | `off` or `on`. With `off`, only `call.text` and the `id`, `official_forecast` and `notes` of each place exist |
| `call.text` | The sentence above the list |
| `call.credits`, `call.ours` | The ratings behind the sentence, and the text that it is our own result |
| `late` | The text on the age of a level. It stands beside the link to the official forecast |
| `failed_checks` | Names of failed checks. Not empty: the page shows no level, class or rank |
| `places[].where` | `ranked`, then `high_or_extreme` (no number), then `not_ranked` (its own list, with no order) |
| `places[].rank` | The rank number, or null. Places can share a number |
| `places[].line` | Danger and class, or null. Null means "No data": show the `reasons` |
| `places[].line.published` | The highest danger, and in `credits` each rating as published, for each zone and band |
| `places[].line.terrain` | Our class, the text that it is ours, and the notes that go with each class |
| `places[].line.conflicts` | Two sources that differ. The more careful one counts |
| `places[].line.remove_after` | At this time, an open page removes the line, the class and the rank |
| `places[].line.remove_rank_after` | At this time, an open page removes the rank |
| `places[].cautions` | Name, reason, value, limit, unit, source, and how many of the five votes meet the limit |
| `places[].no_caution` | The text for a place with a line and no caution. Null: do not write that there is none |
| `places[].notes` | Two fixed texts for each place, on each screen |

What a page must do:

- Show each credit (center, rating, issue time, valid time, link) next to the
  data that uses it, on each screen. A footer is not enough.
- Show `ours` next to our class, cautions and rank.
- Show `where: not_ranked` places with their reasons. Never leave them out.
- Never use the colors of the danger scale for a class.

## Choices where the design leaves room

Each one takes the careful side.

- A near cell with no value, or past the edge of the grid, counts as harder
  terrain for the margin.
- The margin is measured between the edges of the cells, which gives the four
  cells of 30 m that the design names.
- A second reading that does not count makes its band missing.
- All five votes must be there with each value. Else the weather is not known.
- "Three days" runs from 07:00 three days before the ski day to 17:00 on it.
- "Colder than -5 C" includes -5 C.
- A shared rank number counts its places: 1, 1, 3.
- When no place has a rank and one level is High or Extreme, the call is "No
  call today", also when other places have no data.
- With no line, the cautions of a place still show.
