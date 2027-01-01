# The stored results

PostgreSQL holds what the app read, each call and the score. It is optional:
with no `DATABASE_URI` the app writes `results.json` and stores nothing. The page
reads `results.json` today, and not the database.

## How it runs

With `DATABASE_URI`, the command `poc` writes its file first. Then it stores the
same answers, so no source gets a second request for them. Only NBM is extra: two
requests, because it is the silent rival of the score. Each time it runs the
migrations, stores the read, decides each day and scores the last days. A
database that fails stops nothing: the log line has `"database": "failed"` and
the class of the error, and never its text.

`migrate`, `collect`, `decide` and `score` do one part, one time. Each can run again
with no double rows. Do not schedule them beside `poc` with a database: the
sources would get each request twice.

The user of the database must be able to create tables in its schema. A
migration in `ski_planner/migrations/` that has run is never edited. A change is a
new file with the next number.

## The tables

| Table | One row for | Main columns |
| --- | --- | --- |
| `collect_runs` | A read, by the hour (`slot`) | `started_at`, `finished_at`, `requests` for each host |
| `source_reads` | A source in a read | `ok`, `error` as a short code |
| `facts` | A value of a source | See below |
| `people` | A person of the group | An area with two decimals and never an address, `limit_minutes` |
| `drives` | A person, resort and day | `minutes` in steps of 5, `km`, the `closed` passes |
| `calls` | A call that is new | `outcome`, `pick`, `confidence`, `steps`, `rules_version` |
| `call_resorts`, `call_votes`, `call_drives` | The inputs and the ranking of a call | `snow_in` and `median_in` are the inches that the rule compared, `raw_cm` is the value of the source, and `fact_id` leads to it |
| `call_choices` | What each method would pick | `picker` is `rule` or a rival |
| `call_publications` | A change of the current call | `published_at` is the start of the run, `stored_at` the clock at the write |
| `scores` | A day and a method | `ratio`: water at the station of the pick, divided by the most at any station |
| `vote_errors` | A day, center and resort | Forecast against the station, for the correction after 30 days. The correction is off (`CORRECTION_ON` in `snow.py`) until the page has it too, so `factor` is 1 in each vote |
| `forecast_copy` | A center | The copy of the published avalanche forecast. Off and empty. No other table gets a part of it: [backcountry-copy.md](backcountry-copy.md) |
| `place_zones` | A place | The zones and elevation bands that it touches, or why nobody knows. Off and empty: [zone-join.md](zone-join.md#the-table) |

The view `current_calls` has the newest call of each day, and no row for a day whose
newest call is of the reference (see below). `score_summary` has the averages of each
method, apart for each `rules_version` and for the reference. To compare two methods,
use `average_on_pick_days`. It also counts the days with no ratio, each under its
reason: no pick, no station near the pick, no data at that station
(`days_no_station_data`), no new water at any station (`days_no_new_water`),
results that were too old for a call on that evening (`days_results_too_old`), and
results whose calls are not in the storage (`days_calls_missing`).

## A fact

| Column | Meaning |
| --- | --- |
| `id` | The same value of the same source and time has the same ID, so a second read adds no row |
| `kind` | Forecast, station or report, for example `forecast_snow` or `report_new_snow_24h` |
| `value`, `unit` | 6 decimals, in `cm`, `mm` or `count`. A fact is never rounded to the inches of the page |
| `source`, `link` | Name and page of the source |
| `source_time` | Start of the model run, or the time of the reading or of the report |
| `source_time_basis` | `stated`, `estimated`, `run_before` or `not_given`. See [results-json.md](results-json.md) |
| `first_read_at`, `last_read_at` | Our first and last read of this value |
| `detail` | More numbers of the same fact, for example the inches that a resort states |

A value is current when `last_read_at` is the newest good read of its source. A
source that failed on its last read has no current value.

## Personal data

`people`, `drives` and `call_drives` are private. Only the person sees the own
minutes. When a person is deleted, the drives go too. Nothing writes a person
yet. A call with nobody in `people` has the outcome `no_people`, and no score of a
method. `vote_errors` grows from the first day.

## Whose starts the score uses

The rule needs start points, so a score needs them too. While the app has no active
person, it uses two public towns: Olympia and Yakima, with a limit of 240 minutes for
each. Migration 4 puts them in `people`, with fixed IDs and `reference` set. They are
nobody.

- **They are off while an active person exists.** Then the call and the score use the
  people only. When the last person leaves, the two towns are back.
- **What they can judge.** Only resorts within 4 hours of both towns. On 30 December
  2026 these were 8 of the 18: Snoqualmie, White Pass, Stevens Pass, Mt. Hood Meadows,
  Mt. Hood Skibowl, Timberline, Crystal Mountain and Mission Ridge. Each has a station.
  A closed pass can change the list. The score says nothing about the other ten.
- **When it starts.** A day has a score only when a call with starts was stored before
  20:00 Pacific on the evening before. Days before that have no score.
- **Each drive must be known.** With one drive missing the rule would choose from fewer
  resorts, so the call has the outcome `drives_not_known` and no choices, and a
  warning in the log names the resort. When the newest call before that evening is such a
  call, the newest complete call of the 24 hours before the evening stands in. With none,
  the day has no row in `scores`. A day on which the rule chose nothing has a row with the
  status `no_pick`.
- **From when the 24 hours count.** From the first publication of the complete call. A
  run with the same answer stores nothing new, so a call that did not change can be too
  old to stand in, and that day has no score.
- **Only what the page still showed.** The page gives no call from results that are
  older than 24 hours. So the score judges none either: when the newest `run_at` in
  `page_results` before the evening is more than 24 hours older than it, each method
  gets the status `results_too_old` and no ratio, and the log has a warning. This does
  not use `published_at`, because a call that did not change while the collector ran was
  still on the page. The forecasts of such a day do not go into `vote_errors`.
- **Only the calls of the results that the page showed.** A run stores its page first
  and its calls last. When all calls are stored, or did not change, it sets
  `calls_stored` in its row of `page_results`. A run that fails between the two, for
  example at a migration, has no mark. When the newest run before the evening has no
  mark, each method gets the status `calls_missing` and no ratio, and the log has a
  warning. A later try of the same run sets the mark. Migration 6 marks the runs of
  before that read their sources to the end. For those runs, an error of the calls
  themselves is not known.
- **No forecast.** When the newest call has the outcome `no_forecast`, no older pick
  stands in, and the day has no score.
- **What the ratio says.** It is against the best of all measured stations, also those
  outside the 4 hours. So only the comparison between methods counts, not the level.
- **How to know them.** `reference` is true in the rows of `people`, `calls` and
  `scores`, and the log line of the call says "reference starts". `score_summary` has
  them in rows of their own.
- **No page shows them.** `current_calls` leaves them out. A page that reads `calls` or
  `scores` itself must do the same: this pick is not the pick of the reader.
- **A way back is safe.** The two rows are not `active`. Release 0.21.0 and older read
  active rows only, so they see nobody. Delete nothing. But a release before migration 6
  knows neither `results_too_old` nor `calls_missing`. It scores the last 3 days again, so
  it can put a normal score in the place of such a row. It also sets no mark, so after the
  return to the new release the days of its runs in the last 3 days get `calls_missing`.

## The results of the page

`page_results` has one row for each run of `poc`: `run_at`, `schema_version` and
`data`, which is `results.json` as it is. `serve` reads the newest row of its own
schema version, so a release with a new schema shows nothing half. A database that
fails is asked again each 10 minutes until the next run, and no source is read
again for that.

When a migration fails, the run still tries to store the page: a migration is all or
nothing, so the old tables are there. The run then ends as failed and stores no call
and no score. The backcountry places get no new results until the migration works: the
page calls them too old after 24 hours, and a list that was switched off stays stored.
The first start on an empty database has no table, so nothing is stored.

No row is deleted, because the rows are the record of what the page showed. One
run is about 220 KB, so 180 days of runs each 6 hours are about 160 MB before
PostgreSQL packs them. The volume has 5 GiB.

## The backcountry places

`page_places` holds `places.json` for a page that runs apart from the collector. The
list is private, so the table has one row at most and no history:

- Each run with newer places replaces the row. A place that left the list is gone
  with the next good read.
- When `PLACES_FILE` is empty, the next run of the collector **deletes** the row. The
  page drops the places from its memory at its next read, one minute later at most.
  While the page cannot reach the database, it keeps the last ones.
- The results of the resorts are stored first. The places wait 61 seconds before
  their read, and a stop in that time ends the collector with no read.
- With no forecast, or with a list that the app refuses, the row stays, and its
  `run_at` tells the age.

A deleted row is gone for each query. The backups and the write-ahead log of
PostgreSQL still hold it until their own retention ends.
