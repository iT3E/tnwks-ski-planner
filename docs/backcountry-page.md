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

A known High is not on the page in that time. So the page has no call then, and no rank.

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
| `PLACES_FILE` | Collector | The list of places. With no list there is no place to rate |
| `INTERVAL_MINUTES` | Collector | 360 or less. With more there are hours with no level, because the check of the clock is too old |

**Around the app**

- The collector must reach `api.avalanche.org` over HTTPS. The page needs no new way out.
- The collector must have run one time, so that the table of migration 0005 is there.
- How long the backups keep a deleted row must be known.

**Not built yet.** Without these, "on" shows no rating, no class and no rank for a real place.
`avalanche_state` stays `missing`, and each High of the center stops the call for all places.

- The zones and bands of each place, from its area and the published zone map.
- The terrain of each place, from the terrain tool.
- The five votes of the weather of each place, in the form of the rules.
- The longest drive, which only sorts places that share a rank.
- The proof for a place where no center publishes a forecast.

`rule_places` and `no_ground` in `ratings_page.py` are the two functions that they replace.

**To check with the first real answer of the center**

- The name and the empty form of the warning field. If it is always filled, each call stops.
- What the danger text looks like, and if a normal one passes.
- That each name in `AVALANCHE_ZONES` is on the map.

**To do before.** The review of the rules, the check of the terrain, and the days of trial
that the design asks for.
