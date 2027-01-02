# Resort or backcountry

`ski_planner/day_call.py` compares one resort with one tour for a day and says which side the facts
help. It is a sum with fixed rules, and no model takes part. `ski_planner/web/day_call_page.py`
gathers the facts and makes the texts.

## What is compared

- **The resort** is the pick of [the resort call](web.md). With no pick it is the closest resort that
  is open and in all limits.
- **The tour** is the closest one that fits the kind of day and all limits. It is never the best
  one: nothing here orders the tours. Two with the same drive: the one that says more against a
  tour comes first, so an equal drive never hides a High.

A route fits by the limits of the page (`fitsKind` in `web/src/lib/flow.ts`). What is not known never
fits.

## Fixed, with every weight

1. High or Extreme at the closest tour, or a High there that the app cannot place: resort day, and
   the answer has no tour. The rule does not look for another tour farther away.
2. Someone has no avalanche gear or no training: resort day, and no tour.
3. A go needs a valid rank, a level from 1 to 3 and a group that said yes. With no rating, no rank,
   "No call for this day" or a failed check the answer is at most "only if the avalanche danger
   allows it". With no answer of the group it is at most "only if everyone has avalanche gear and
   training".
4. Considerable counts against the tour, one time at least. Low and Moderate help nobody.
5. More new snow at the tour always comes with "More new snow also raises avalanche danger".
6. A tour with no resort to compare it with is no go. There is no comparison then.

Rules 1, 2 and 6 come before the sum.

In rule 1 the text says "High or Extreme" only when there is a published level. Else it is "A High may
apply at the closest tour that fits. We cannot tell", and no field and no text names a level.

A tour at a place with incomplete data also carries "A High may apply here too. We cannot tell." It
stands there with a High in force and without one, so it gives nothing away. After a failed check it
stays.

## The facts

| Fact | Counts | For |
| --- | --- | --- |
| New snow | 2 in more: 1. 6 in more: 2 | The side with more |
| Drive | 30 minutes shorter: 1 | The side with the shorter one |
| Wind | Gusts of 40 mph or more at the tour: 1 | The resort |
| Avalanche danger | Considerable: 1 | The resort |
| Weekend or holiday | A Saturday, a Sunday or a US federal holiday: 1 | The tour |
| Ticket cost | No pass for this resort: 1 | The tour |

- **New snow** is the 24 hours to 7 AM on both sides. Only forecasts that both sides have count, at
  least three, and the middle one is taken on each side.
- **The drive** is the longest one of the group on both sides, and the sentence says so. A person sees
  only the own minutes. So the fact has a number only where the first start has the longest drive,
  and else the text "The longest drive is from another start". `drive_min` of `resort` and `tour` is
  always the drive of the first start.
- **Wind** is the strongest gust of the whole date of any forecast. The gusts at the resort are in
  the answer and count for nobody.
- **Weekend or holiday** is the calendar. It says nothing about how many people come: the app has no
  source for that.
- **Ticket cost** has no price. It knows only if the group has a pass for the resort.
- A fact with a missing number counts for nobody, and the answer marks it.
- **The age.** `read_at` has the time of both reads. When the forecasts of the tours are older than the
  ones of the resorts, a warning says by how much. A time in the future gives no age, and a warning
  says that it can not be right. After 24 hours there is no comparison, as on the
  other pages.

The group gives each fact a weight: `no` is 0, `matters` is 1 and `a_lot` is 2 times the number of the
table. The danger cannot have `no`. The first four start with `matters`, the last two with `no`.

Over 0 helps the tour, under 0 the resort, and 0 is "Too close to call". 1 is a small edge, and 2 or
more a clear one.

**The forecasts.** The same two places are compared again with the snow and the gusts of each
forecast alone. The answer says how many of them give another call.

## One file of cases for both sides

The server and the page both look for the closest tour that fits. `web/src/lib/closest.cases.json` has
invented places with the answer for each case. `tests/test_day_call.py` and
`web/src/lib/closest.test.ts` read it. Put a change of the rule there first, and then in both.

## The address

`POST /api/day-call` takes the question of `/api/call` and three more fields:

```json
{
  "date": "2027-01-05",
  "starts": [{"lat": 47.04, "lon": -122.9, "limit_min": 240}],
  "kind": "any",
  "weights": {"new_snow": "matters", "drive": "matters", "wind": "matters",
              "avalanche_danger": "matters", "weekend_or_holiday": "no", "ticket_cost": "no"},
  "group": {"gear_and_training": null, "passes": null}
}
```

`kind` is `gentler`, `chill`, `workout`, `fresh` or `any`. In `group`, null is "not answered" and
`passes` is a list of resort IDs. The server stores and logs nothing of it: the settings stay in the
browser.

| `call` | Meaning |
| --- | --- |
| `resort` | Resort day |
| `backcountry` | Backcountry day. The only answer that is a go |
| `backcountry_if` | The facts lean to the tour, and a condition is open. No go |
| `close` | Too close to call. It can have open conditions too |
| `no_call` | Nothing to compare. `reason` says why |

`headline` and `text` are ready for the page. `conditions` and `warnings` have a `code` and a `text`, and
the page shows all of them. `danger` has the level with its `credits`. After `good_until` the rating has
ended, and the page asks again.

A site with no list of places answers `no_call` with `no_tour_list`. A list that is marked as a
sample counts as no list, so an invented tour never meets a real resort.

## The sample

With `BACKCOUNTRY_SAMPLE=on` there is also `POST /api/day-call-sample`. It compares the invented places
with invented resorts (`day_call_sample.py`), and each answer has `"sample": true` and a `sample_text`. A
start is `{"town": "city", "limit_min": 240}`. Without the setting the address does not exist. The snow
of the date stands for the 24 hours to 7 AM there.

## The screen

"Can't decide?" stands in the band of both sides, when the site has a list of tours or the sample. It opens
the address `#day` of `/next/` (`web/src/components/decide.tsx`). It is no third side: the switch on top has the two
sides, and none of them is lit here. The browser asks the server and shows what comes back. It works out no
call, no score and no winner.

The button is not there with no list, an empty list, an example file, while the list loads, or when it never
came. Somebody who comes by a link still gets the answer that there is nothing to compare.

- The call, its text and each open condition come first, in the words of the server. A condition is in sight
  with no tap.
- The published danger has its word, its center, its valid time and its link. With no level there is the link
  to the official forecast, and no level of our own.
- Each warning stands beside its fact. With no such fact, or with a code that the page does not know, it
  stands under the facts. So none gets lost.
- A drive has the form of the other screens ("2 h 05"). Every other text stands there as it came. A value
  that is null reads "not known" only when `missing` is true.
- "Any drive" means up to 10 hours for this comparison. A route with no known drive is not compared. The
  screen says how many there are, and the list of the backcountry side says "with no known drive".

The page checks the whole answer before it shows a word of it (`usable` in `web/src/lib/decide.ts`). The rest is
"No answer", for example: a rating with no credit, a tour beside High, a maybe with no condition, or a go
without a rated tour, an end time and a yes on gear and training.

| State | What the screen shows |
| --- | --- |
| The next question is on its way | No part of the answer before it |
| The read failed, or the answer is not whole | "No answer" and a button |
| The `Date` of the server and the clock of the device are over 5 minutes apart, or there is no `Date` | "Check the clock of this device" |
| `good_until` has passed | "This answer has ended", and the page asks again |

A High never goes away without a word. When the next read fails, also after a change of the weights, the passes
or the answer on gear, the last High for the same day, start and kind of tour stays as a warning, with its
center, link and valid time. It never goes to another day, start or kind. Two things end it: the end of its time,
or an answer with a rating that may show. An answer that knows no rating, for example because no tour is in reach
or the forecasts are too old, shows as it comes and does not end it.

With one start its drive limit does not matter for this. With more starts another limit can make another tour the
closest. So a High that is known only with other limits names no level. The page says that with other drive limits
the rating was High, or may have been, and gives the link to the official forecast. This holds as long as a High for
any limits of the same day, starts and kind has time left, also when the last answer for these limits had a lower
rating. That lower rating keeps the words away while the next answer loads, and they come when the read fails.

When the time of an answer is over, when the clock is wrong, or when the answer is not whole, the page says that the
rating before was High, or may have been. It gives the link of the forecast for that answer, never the one of an
answer for other limits. A High with no level has no end of its own: `good_until` can be the end of another rating.
So these words stay until an answer with a rating comes for the same limits.

What matters to the group, the passes and the answer on gear and training stay in the browser
(`ski.daycall` in the local storage). The answer on gear holds for one day. A link to share has the weights and
the passes after the `#`, so no server gets them from the address. It never has the answer on gear, the start or the
day. Only the valid values of a link count, and the others stay as the person has them. With no valid value
the link changes nothing. The settings of a link are kept only after "Keep these".

`tests/test_decide_page.py` compares the names, the start weights and the invented resorts of the page with the
ones of the server.
