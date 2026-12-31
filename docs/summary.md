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
| `places_not_shown` | Places with a published rating that found no room. The page must name them, with a link to their forecast |

The page shows `label` over the list, and at least one source beside each
sentence. When `items` is empty, it shows no summary.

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

`summary.build(facts, names, day, run_at, now, avalanche=False)` takes any list of
`summary_facts.Fact`. `names` maps the ID of a place to its name.

**Weather of a backcountry place.** Use the kinds `forecast`, `wind` and `snow_line`
with `place_kind="backcountry"`, snow in inches as a `Decimal`, wind in mph and height
in feet. A `forecast` needs the details `low`, `high`, `low_center`, `high_center` and
`centers`, and a `snow_line` needs `base_ft`. Put the votes in the list too, with their IDs in `of`, or a conflict
can show only the middle as its source. Backcountry places never get an order, so
`most_snow`, `little_snow` and `measured_snow` ignore them.

**Data of an avalanche center.** Use the kind `published_danger`, a source that starts
with `avalanche:`, and a `Credit`: center, published rating, issue time, valid from,
valid to, and link. The details `zone` and `band` are optional.

- A fact with no credit, with a part missing, or with a rating that is not the published
  one is dropped. So is one whose valid time does not cover the day from 7 AM to 5 PM.
- Such data is off by default: `avalanche=True` turns it on.
- A fact that is computed from it is dropped, over any number of steps. Say it in our words
  only when the rules for that exist.
- `of` of a fact names the facts that it is computed from. All of them must be in the list,
  or the fact is dropped, because nobody can tell where it comes from. This holds for weather
  too.
- The item has a `credit` with `center`, `rating`, `issued_at`, `valid_from`, `valid_to`,
  `url`, `line` and `ours`. The page must show `line` with the link, and `ours`, which
  says that the sentence is ours.
- The caller checks that the read itself is fresh. This module does not know when it was.

## The model step

Off when `SUMMARY_MODEL` is empty. To take the model away, remove that setting.

| Setting | Meaning |
| --- | --- |
| `SUMMARY_MODEL` | A name from `LOCAL_MODELS` or `HOSTED_MODELS` in the code. Any other name stops with an error before a request |
| `SUMMARY_MODEL_URL` | The address of the model gateway, without `/v1` |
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
| `max_items` | How many items the answer may have |
| `kinds` | The kinds that fit, each with a fixed sentence of the code |
| `facts[].id`, `place` | `f1`, `p1`: numbers in the order of the list |
| `facts[].fact`, `unit`, `kinds`, `must` | The kind of the fact, its unit, the kinds that it fits, and if it must be used |
| `facts[].value` | Inches, mph or feet, or a word: `lifts`, `trails`, `vote`, `report`, `station` |
| `facts[].low`, `high`, `centers` | The lowest and the highest forecast, and how many there are |
| `facts[].base_ft` | The height of the base, beside a snow line |

The fixed instructions, the form of the answer and the limits of the call go with it. The
key goes to the gateway only, in a header. When there is a published rating, code puts it before the items of the
model.

One fault refuses all of the answer, and the fixed rules stand:

| Code in the log | Reason |
| --- | --- |
| `not_json`, `wrong_shape`, `too_long`, `cut` | Not the JSON that we asked for, or a field too many. One `json` code fence around all of the answer is fine |
| `unknown_kind`, `unknown_id` | A kind or an ID that was not in the input |
| `does_not_fit` | The values do not fit the kind, or the place is not one of the best |
| `missed_conflict` | One of the two largest conflicts is not there |
| `repeated`, `too_many`, `too_few` | A fact two times in one kind, more than five items, or fewer than three when the fixed rules have three |
| `word_check` | A sentence has a forbidden word |
| `late`, `no_answer`, `http_...`, `other_model` | The gateway, or an answer of a model that we did not ask |

## Measure a model

```sh
python3 -m ski_planner.summary_eval --blind /tmp/readings
```

It needs the settings above. It asks about ten frozen cases, after one warm-up call, and
passes with nine accepted answers, no missed conflict and 30 seconds or less for each.
`readings.md` then has both summaries of each case with no label, for three readers, and
`key.json` says which is which. A model goes on when two of the three prefer it.

| `result` | Exit code | Meaning |
| --- | --- | --- |
| `passed` | 0 | Measured, and good enough |
| `not_passed` | 1 | Measured, and not good enough |
| `limit_reached` | 3 | The gateway said 429. The test stops at once, writes no readings, and says nothing about the model |

Exit code 2 is a wrong setting.

The cases are made up. Their good and bad answers are written by hand, and the unit tests
check each one. No answer of a real model is in the set yet.
