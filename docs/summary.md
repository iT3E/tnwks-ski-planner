# The summary

Up to five sentences for a group that decides where to ski. Code writes each
sentence from stored numbers, and each one has the link to its source. The fixed
rules select the sentences. A model can select them in their place, and that
step is off by default. No model ever writes a word that a person reads.

| Module | What it does |
| --- | --- |
| `summary_facts.py` | The facts, and the rule for the credit of avalanche data |
| `summary_rules.py` | Which facts fit together, the fixed selection, the sentences and the word check |
| `summary.py` | The JSON for the page |
| `summary_model.py` | The model step: its input, the check of its answer and the time limit |
| `summary_eval.py`, `summary_cases.json` | The test set that measures the model step |
| `summary_run.py` | That test for each model in one run, for a Job |

Try it with no network:

```sh
python3 -m ski_planner.summary examples/results.json --date 2026-12-31
```

## The JSON

`summary.for_day(data, day, now)` takes the content of [results.json](results-json.md)
as the file has it, in metric units. `summary.for_all_days(data, now)` gives one
summary for each day. Two samples:
[summary.json](../examples/summary.json) from recorded answers, and
[summary-backcountry.json](../examples/summary-backcountry.json), which is made up.
The wrapper with `sample` and `note` is in the samples only.

| Field | Meaning |
| --- | --- |
| `schema` | 1. A new number means that a field changed its meaning or went away |
| `date`, `run_at` | The ski day, and the start of the read of the forecasts |
| `label` | The heading. "Automatic summary" when the fixed rules selected |
| `made_by` | `rules` or `model` |
| `version` | The version of the fixed rules |
| `good_until` | Do not show the summary after this time. A fact in it is then too old |
| `reason` | `null`, or why there is no item: `forecasts_too_old`, `no_such_day`, `no_facts` |
| `items` | Up to five sentences, in the order to show |
| `items[].kind` | One of the kinds below |
| `items[].text` | The sentence, as plain text. Never put it in the page as HTML |
| `items[].conflict` | `true` when two sources differ. The page marks it |
| `items[].places` | The IDs of the places in the sentence, for a link to them |
| `items[].fact_ids` | The facts behind it |
| `items[].sources` | One or more links, each with `name`, `place`, `url`, `time` and `time_basis`. The words of `time_basis` are in results-json.md. The first one is always one that the sentence names: for two centers the lowest and then the highest, and for our middle of the forecasts that middle, with the forecasts behind it |
| `items[].credit` | `null`, or the credit of an avalanche center. See below |
| `more_conflicts` | How many conflicts are not in the list. The page can say "and 3 more" |
| `places_not_shown` | Places in one of the next two lists |
| `ratings_not_shown` | Each published rating that counts and that no sentence shows, the highest danger first: `places`, `zone`, `band`, `conflict` and `credit`. The page must show each one with the line and the link of its credit, also when `items` is empty |
| `ratings_not_usable` | Each rating that may not show, and each backcountry place with no call and no reading, those with `may_be_high` first. See below |
| `after_good_until` | `null`, or what to show in place of the ratings after `good_until`: `text`, and `official_forecasts` with one link or more |

The fields of a row in `ratings_not_usable`. The page never shows a rating for such a row,
and no field names it.

| Field | Meaning |
| --- | --- |
| `places`, `zone`, `band` | Where. `places` is empty, and the others are `null`, when nobody can tell. A place with no reading has one row, with `zone` and `band` `null` when the rules do not know of a High there |
| `may_be_high` | `true` when the center may have published High or Extreme |
| `not_out` | `true` only when two things are proven: each known High behind the row is over before 07:00 local time of the ski day of this summary, and the forecast for this day is not out. For the second one, each band and center of the place has a reading, and all of them end before the day. Always there, and `false` in any doubt: a band, a center or a place with no reading, "No rating", a time or a credit that is missing or wrong, an old read, a reading that nobody can read, a reading for this day, or no High. `may_be_high` and `call` do not depend on it |
| `center` | The center of the High behind the row, when `not_out` is `true` and there is only one, or else `null`. It can be another center than the one of the place, so write "a rating from" it, and not "the forecast for this place" |
| `text` | The warning to show first when `may_be_high` is `true`, or else `null` |
| `call` | The call for the place. "No call for this day" when `may_be_high` is `true`, or when there is no answer of the backcountry rules. Else the call of those rules for the day; in place of the text over their ranked list it says that there is no rank |
| `reasons` | One reason or more, each with `code` and `text`. The reason of the reading itself is the first, then those in the [answer of the backcountry rules](backcountry.md) |
| `official_forecast` | The link to the official forecast, or `null` when no center is known |
| `source` | `null`, or for a rating that may be High and is not over: `center`, `issued_at`, `valid_from`, `valid_to`, `read_at` and `url` |

The page shows `label` over the list, and at least one source beside each
sentence. When `items` is empty, it shows no sentences, but it still shows the lists of the
ratings. After `good_until` it shows `after_good_until` in the place of both.

## Published High, possible High, and no data

| What | Field |
| --- | --- |
| A published High or Extreme that counts for the day | `credit.rating` is `High` or `Extreme`, in `items[]` with the kind `published_danger` or in `ratings_not_shown[]` |
| A High that is possible and may not show | `may_be_high` is `true` in `ratings_not_usable[]`. No field has its level |

`avalanche_state` is a field of the results, beside `days`. The server always sends it.

| Value | Meaning |
| --- | --- |
| `off` | One of the two settings of the [backcountry rules](backcountry.md) is not `on` |
| `ok` | The summary of each day is whole, and one published rating or more shows on one of the days. The places and days with no rating are named in `ratings_not_usable` |
| `missing` | The part is on, and there is no answer of the rules, no rating that may show, or a fault |

`server_time` is there when `avalanche_state` is not `off`: the clock of the server when it sent
the answer. A page with another clock shows no rating ([web.md](web.md)).

A fault in the summary does not stop the results. The log has the class of the fault and
nothing else. With the part on, the server then gives the ratings with no weather, or else
the weather with no ratings, or else `null`.

With the reader of today `not_out` stays `false` for a High of an earlier day. The reader gives
such a High to the rules with no number, and the High of the map with no end, because the map
can already show the next forecast. So its end is not proven.

## The kinds

| Kind | When it fits |
| --- | --- |
| `most_snow` | The one to three resorts with the highest middle forecast, each with 2 in or more |
| `little_snow` | The best resort has less than 2 in |
| `centers_agree` | Four or five centers, 2 in or more, and the lowest is as close to the highest as a backer must be to its best |
| `centers_conflict` | The highest forecast is 4 in or more over the lowest, and more than two times it |
| `report_conflicts_with_station` | The resort and the station near it differ by more than a factor of two, in the same morning |
| `report_contradicts_itself` | More new snow in 24 hours than in 48 or 72 |
| `nothing_open` | The newest report counts no open lifts or trails |
| `strong_wind` | 40 mph or more in the forecast |
| `rain_at_base` | Our snow line is above the base |
| `measured_snow` | The one to three stations with the most new snow, each with 2 in or more |
| `missing` | No forecast of a center, no fresh report, or no station value |
| `published_danger` | A published avalanche rating. Only code selects it |

The fixed order: published ratings, the headline (`most_snow` or `little_snow`), the
two largest conflicts, then `nothing_open`, `strong_wind`, `rain_at_base`,
`centers_agree` and `measured_snow` while there is room, and `missing` last. The size
of a conflict is the difference in inches. The limits are constants in
`summary_rules.py`. The ones for a forecast that is close, for 2 in and for a factor of
two come from `rules.py`.

A station and a report speak about today, so they count for the next ski day only.

No sentence calls a place safe. A word check refuses that word and others like it,
and a sentence that fails it goes away.

To limit the summary to the resorts that a group can reach, call
`for_day(..., places=[...])`. That list says something about the group, so it works
with the fixed rules only.

## Facts from other modules

`summary.build(facts, names, day, run_at, now, setting=OFF)` takes any list of
`summary_facts.Fact`. `names` maps the ID of a place to its name.

**Weather of a backcountry place.** Use the kinds `forecast`, `wind` and `snow_line`
with `place_kind="backcountry"`, snow in inches as a `Decimal`, wind in mph and height
in feet. A `forecast` needs the details `low`, `high`, `low_center`, `high_center` and
`centers`, and a `snow_line` needs `base_ft`. Put the votes in the list too, with their IDs in `of`, or a conflict
can show only the middle as its source. Backcountry places never get an order, so
`most_snow`, `little_snow` and `measured_snow` ignore them.

**Data of an avalanche center.** Use the kind `published_danger`, a source that starts
with `avalanche:`, and a `Credit`: center, published rating, issue time, valid from,
valid to, link, and the time of the last good read. The details `zone` and `band` are optional.

- `backcountry/danger.py` decides if a rating counts, as for the backcountry places. One with
  no credit, an old read or issue, a wrong time, or a word that is not on the published scale
  is in no sentence.
- A rating of a backcountry place shows only when the answer of the backcountry rules has a
  line for that place and day. When that line has no terrain class, the credit has one more
  field, `terrain`: "Terrain class not known". It names the places when only some of them
  have no class, and for a High it also says "No call for this day". The page shows it beside
  the credit line. Else the field is not there. Give that answer to `summary.build` as `answer`. With no line,
  or no answer, the rating is in `ratings_not_usable` with the reasons of the place.
  `result_of` in `backcountry/view.py` is the only code that decides this.
- When the line has our terrain class, the credit has the field `classes`, with one entry for each
  place: `place`, `name`, `class`, `text` ("Terrain class: Simple"), `slope_above` with its `state`
  (`not_checked`, `not_known` or `known`) and the `notice` that stands beside the class, `no_rank`
  with the reasons why the place has no rank, `ours` and `notes`. A state that is missing or
  unknown counts as `not_checked`, in the server and in the page. So does a `known` that the same
  answer contradicts: a reason about the slope above, or its notice. The caution "Slope above" is
  always the notice. `no_rank` has "No rank" before the reasons in each state. So our class is only ever beside a
  published rating, and it goes when that rating goes. No fact for the model has it.
- The ratings of a place with a line come from the credits of that line, so the summary and
  the rules speak about the same readings. Another rating of the place that counts stays only
  when it is higher. When no complete credit has the danger of the line, the place has no
  rating at all, with the reason `level_without_credit`.
- Each place of that answer that has no line is in `ratings_not_usable`, also when the summary
  has no fact about it. So a place stays named when its reading is over and gone. A place that
  a fact names there gets no second row, but for a possible High that only the rules know.
- The summary asks the rules through `backcountry/view.py` only. It is the only door, and it
  says nothing while the settings are off.
- Make the answer of the rules at the same time as the summary. `summary.Ratings` holds the
  settings, the names, the centers and the function that makes that answer, and
  `for_day` takes it as `ratings`. `ratings_page.py` makes it for the server:
  [backcountry-page.md](backcountry-page.md).
- The name and the link of a center come from the fixed list in `places.py`. A rating of a
  center that is not in it has no credit, so it does not count.
- A rating of another day never counts: one that is past its end, or that starts when the ski
  day is over. It is in `ratings_not_usable` when its place, zone and band have no other
  rating for the day.
- The highest danger comes first. Each rating that counts and has no sentence is in
  `ratings_not_shown`.
- Two different ratings for one place, zone and band are a conflict. Both sentences say so.
  A sentence also says when another rating for the same place may be High and could not be
  used.
- Such data is off by default. It needs both settings of the [backcountry
  rules](backcountry.md), `AVALANCHE_DATA` and `TERRAIN_CLASS`. There is no setting of its own.
- A fact that is computed from it is dropped, over any number of steps. Say it in our words
  only when the rules for that exist.
- `of` of a fact names the facts that it is computed from. All of them must be in the list,
  or the fact is dropped, because nobody can tell where it comes from. This holds for weather
  too.
- The item has a `credit` with `center`, `rating`, `issued_at`, `valid_from`, `valid_to`,
  `read_at`, `url`, `line` and `ours`. The page must show `line` with the link, and `ours`, which
  says that the sentence is ours.
- A sentence names an elevation band in words, such as "below treeline". The fields keep the
  codes, such as `below_treeline`.
- The words of each sentence pass the shared lists in `forbidden_words.py`. A sentence about a
  backcountry place must pass the stricter one too.

## The model step

Off when `SUMMARY_MODEL` is empty. To take the model away, remove that setting.

| Setting | Meaning |
| --- | --- |
| `SUMMARY_MODEL` | A name from `LOCAL_MODELS` or `HOSTED_MODELS` in the code. Any other name stops with an error before a request |
| `SUMMARY_MODEL_URL` | The address of the model gateway, without `/v1`. Only the one address in `GATEWAY` in the code is taken: the same scheme, host and port, and nothing behind it. Any other address stops with an error before a request, and the error does not print it. A new address needs a change of the code |
| `SUMMARY_MODEL_KEY` | The key of this app for the gateway |
| `SUMMARY_MODEL_SECONDS` | The time limit of the whole call, 30 by default |

```python
settings = summary_model.settings()
choose = settings and functools.partial(summary_model.choose, s=settings)
summary.for_day(data, day, now, choose=choose)
```

Call it from the collector and never from a request of a page: it can take all of the
time limit. The page reads the stored result.

**The hosted model.** `HOSTED_MODELS` has one name, `claude-sonnet-bridge-infra`. It is
there only while the app has one user: take it out before a second person uses the app.
With this name the input below leaves our machines.

The model gets numbers with short IDs, such as `f1` at place `p1`. It gets no name, no
real ID of a place, no link, no date, nothing about a person or a drive, and nothing from
an avalanche center. This is all of it, and a test holds the list:

| Field | What it is |
| --- | --- |
| `max_items` | How many items the answer may have: always 5 |
| `kinds` | The kinds that fit, each with a fixed sentence of the code |
| `facts[].id`, `place` | `f1`, `p1`: numbers in the order of the list |
| `facts[].fact`, `unit`, `kinds`, `must` | The kind of the fact, its unit, the kinds that it fits, and if it must be used |
| `facts[].value` | Inches, mph or feet, or a word: `lifts`, `trails`, `vote`, `report`, `station` |
| `facts[].low`, `high`, `centers` | The lowest and the highest forecast, and how many there are |
| `facts[].base_ft` | The height of the base, beside a snow line |

The fixed instructions, the form of the answer and the limits of the call go with it. The
key goes to the gateway only, in a header.

**Published ratings.** The whole request is the same with and without them, so the model can
not learn that there are any. Code puts the sentences of the ratings first and cuts the
answer of the model to the places that are left of the five. The largest conflicts stay
first, then other conflicts, then the rest in the order of the model. When the ratings take
all five places, there is no request. The model learns nothing from that, but somebody who
sees the requests at the gateway, or at the host of a hosted model, sees that one is missing.
There is also none when the step is off, the forecasts are too old, or no fact fits a kind.

One fault refuses all of the answer, and the fixed rules stand:

| Code in the log | Reason |
| --- | --- |
| `not_json`, `wrong_shape`, `too_long`, `cut` | Not the JSON that we asked for, or a field too many. One `json` code fence around all of the answer is fine |
| `unknown_kind`, `unknown_id` | A kind or an ID that was not in the input |
| `does_not_fit` | The values do not fit the kind, or the place is not one of the best |
| `missed_conflict` | One of the two largest conflicts is not there |
| `repeated`, `too_many`, `too_few` | A fact two times in one kind, more than five items, or fewer than three when the fixed rules have three without the ratings |
| `word_check` | A sentence has a forbidden word |
| `late`, `no_answer`, `http_...`, `other_model` | The gateway, or an answer of a model that we did not ask |
| `other_address` | The settings in the code have another address than the gateway. Nothing was sent |

## Measure a model

```sh
python3 -m ski_planner.summary_eval --blind /tmp/readings
```

It needs the settings above. It asks about ten frozen cases, after one warm-up call, and
passes with nine accepted answers, no missed conflict and 30 seconds or less for each.
A warm-up that is late, has no answer in it, or ends with `http_408` or `http_5..` has one
second try after 30 seconds. Any other error of the warm-up is a clear no and has none.
`readings.md` then has both summaries of each case with no label, for three readers, and
`key.json` says which is which. The order is new in each run. When both have the same text,
it is there once. A case that is not in `key.json` has no accepted answer. A case with
`failed-by` there has no texts, because one could not be made: see point 7 below. A model goes on
only when it has passed and two of the three prefer it, counted as below.

| `result` | Exit code | Meaning |
| --- | --- | --- |
| `passed` | 0 | Measured, and good enough |
| `not_passed` | 1 | Measured, and not good enough. At least one case got an answer of the model |
| `limit_reached` | 3 | The gateway said 429. The test stops at once, writes no readings, and says nothing about the model |
| `did_not_run` | 4 | The model is not there, or the gateway refused the call or had an error. `fault` has the code, for example `http_404` for a model that is not there |
| `could_not_answer` | 5 | The call was `late` or had `no_answer` in it. The model can be the reason, so do not read it as a missing model |

Exit code 2 is a wrong setting.

**A pass that is ruled out comes first.** A missed conflict, two cases with no accepted
answer, or a call over 30 seconds can not become a pass any more. Then the result is
`not_passed`, whatever stops the test after that.

**A model that never answered is no bad answer.** When no case got an answer of the model, the
result is never `not_passed`. It is `could_not_answer` when a call was late or had no answer in
it, else `did_not_run`. It is no pass either. `no_answer` in the result counts these calls.

After a call that was late or ended with an error the gateway rests for some seconds and
answers 429. So a 429 right after such a call of the test has the word and the code of that
call, and not `limit_reached`. After an answer with nothing in it we take it that the gateway
does not rest, so a 429 there is the limit. Nobody measured that. If it is wrong, a model that
gives empty answers looks like one with a limit. It can not pass by that, and the log shows
`no_answer` right before the 429. `stopped_by_limit` says if a limit ended the test, also when a pass
was ruled out before. The test can not see a failed call of another app: a rest after one
still looks like a limit.

### All models in one run

```sh
python3 -m ski_planner.summary_run
```

is for a Job whose log is gone soon after its end. It needs the same settings but
`SUMMARY_MODEL`. It asks each model of the lists in `summary_model.py`, and it asks nothing
when the key lists any other set of names, or on a day that is not `RUN_DAY` (UTC,
optional). Each line of its log is short and starts with `summary-test` and one of these:

| Word | What the line has |
| --- | --- |
| `case` | One case of one model: accepted, or the reason. It comes at once |
| `text` | One sentence of the blind reading, with a letter and no name of a model |
| `key` | One line for each case: who made each letter, and after `no-accepted-answer=` each model that has none in that case. When the texts of a case could not be made, `failed-by=` has whose text it was and the kind of the error. Read it after the blind reading |
| `model=` | The result of one model, with the reason when it did not run. `no-answer` counts the cases with no answer, `first-warm-up` is the fault before the second try, `stopped-by=limit` says that a limit ended it, and `program-error=` has the kind of an error of our own program that ended it |
| `result=` | The last line: one word for each model, or `failed` with the reason |

**The blind reading.** For each case the log has the text of the fixed rules once, and the
text of each model with an accepted answer once. Equal texts are one text with more than one
maker in the key. The order of the letters is new in each case and in each run. A reader
takes only the `text` lines first, for example with `grep '^summary-test text '`: the
`case` lines name the models and say whose answers were accepted, and the key is in the same
log. He reads all other lines only after he has chosen. **One reader reads the `text` lines of
one run only.** The fixed rules write the same text in each run, so who reads two runs can
find them from what repeats.

**How the readings count.** This rule was fixed before the second run. Nobody changes it after
a text of that run was read.

1. Each reader ranks the letters of each case before the key is opened. Two letters can have
   the same rank.
2. Then the key is opened, and each model is compared only with the fixed rules, case by case:
   ranked above them, below them, or at the same rank.
3. Equal texts, one letter for the model and the rules, are a tie. A tie counts for nobody. The
   report gives their number apart.
4. A case where the model has no accepted answer is a tie too, because the page then shows the
   text of the rules. The report gives their number apart from the equal texts.
5. A reader prefers a model when it ranks above the rules in more cases than below. At least 5
   cases must have a text of the model that differs from the one of the rules. With fewer,
   this reader has no preference and the rules stay. Cases of points 3, 4 and 7 are not among
   the 5. A case with different texts and the same rank is **even**. That is not a tie of point
   3 or 4: an even case is one of the 5, and it is no win and no loss. The report gives the
   number of even cases apart. The number 5 is our own choice, and it has no source.
6. A model goes on only when it has passed the test above **and** two of the three readers
   prefer it. The Design Doc asks for both (section 9, phase 7). A model that has not passed can
   have texts in the reading, and it does not go on, whatever the readers prefer. What counts
   as a pass does not change.
7. A case whose texts could not be made is left out for every model. It is no win, no loss, no
   tie and not one of the 5. The report gives the number of such cases apart. Before any model
   goes on, somebody must find the cause of each such failure. If the answer of one model
   caused it, that is a fault to fix before this model goes on, because leaving the case out
   would hide it. Point 10 says which models wait for a new run.
8. Only a full reading counts. A reading is not full when it is not finished, when a letter has
   no rank, or when the reader saw a name or the key before all cases were ranked. Then
   another reader takes the place. Without three full readings no model goes on. Two of two is
   not enough. The first three full readings count, in the order in which they were finished. A
   later one is named in the report and not counted. The report gives the number of readings that did not count and the reason for
   each, with no name of a person, so that no reading disappears. Only the reasons of points 8
   and 9 rule a reading out, and never what the reader preferred.
9. A reader is somebody who has not used the app. The fixed rules write the "Automatic summary"
   on its page, so who has read it can know their style. Who read texts of an earlier run can
   not be a reader, and who knows the texts of the fixed rules from work on this code or from
   its review can not be one either. Such a reading is not blind.
10. After a fault of point 7 is fixed, each model that `failed-by=` names needs a new run with
    new readers. When it names `rules` or `unknown`, all models need one. A model that
    `failed-by=` does not name can go on with the run that is there, when the cause is known.
    With `rules` or `unknown` none can. The report names the earlier run and its result too, so
    that no run disappears.
11. When more than one model can go on, the count does not choose between them. The Design Doc
    says who gives the go (section 9, phase 7). The ranks that the readers gave two models
    against each other are not used for it.

The `key` lines have all that the count needs. A model that is in no `key` line has no text that
counts, for one of two reasons:

- It has no part in the reading, because its result is not `passed` or `not_passed`, or because
  an error of our own program lost its answers. Its line `model=` has the result.
- The texts of all ten cases could not be made, and none of these failures was in a text of
  this model. Each `key` line then has only `failed-by=` with others, `rules` or `unknown`. When
  a text of the model itself failed, `failed-by=` names it, so it is in a `key` line.

A `text` line with `failed=` means that the texts of that case could not be made. It has the
kind of the error and no name, so a reader may see it. The `key` line of the case has
`failed-by=` with each model whose text failed, or `rules` for the fixed rules. It says
`unknown` when the error came outside of the writing of one text: then the program can not
know the model.

After the last line the process stays up for 30 minutes, whatever the result is, so that
there is time to read. A SIGTERM ends it at once. The exit code is 1 when a model did not
run or could not answer, or when the run itself failed. Else it is 0, also when a limit was
reached.

**What the Job must have:**

| Setting | Value | Why |
| --- | --- | --- |
| `backoffLimit` | `0` | Exit code 1 must not start the run again. A second run asks all models once more and uses up the limit of the hosted one |
| `restartPolicy` | `Never` | The same |
| `SUMMARY_MODEL_SECONDS` | `120` | The default of 30 seconds is also the limit of the warm-up, and a local model that must load first may need more. An answer over 30 seconds still does not pass |
| `activeDeadlineSeconds` | `8700` | More than the longest run, and the time to get a node and the image |

The longest run with four models is 8,030 seconds:

| Part | Seconds |
| --- | --- |
| The wait for the key: 5 minutes, and one last pause and request | 350 |
| Each model: 2 warm-up calls and 10 cases of 120 seconds, and the 30 seconds before the second try. 1,470 for each, 4 models | 5,880 |
| The time to read | 1,800 |

The cases are made up. Their good and bad answers are written by hand, and the unit tests
check each one. No answer of a real model is in the set yet.
