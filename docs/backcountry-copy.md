# The store of the forecast copy

The reader ([backcountry-feed.md](backcountry-feed.md)) gives back a copy of the
published forecast. `ski_planner/forecast_store.py` keeps this copy, and deletes it.

**It is off.** It needs `AVALANCHE_DATA=on` and `TERRAIN_CLASS=on`. With one of them off
there is no request, no row, no lock and no line in the log: the collector only deletes
what is left, and the page asks nobody. [backcountry-page.md](backcountry-page.md) says how
the page uses the copy, and what the switch-on needs.

`AVALANCHE_ZONES` has the published names of the forecast zones to read, with `;` between
them. Empty is the default: then nothing is read, and the log says so once.

## Who calls what

| Who | Call | What it does |
| --- | --- | --- |
| The collector (`forecast_loop.py`), at its start and then each hour | `tick` | Deletes what is over, asks the center when 3 hours are over, stores the result |
| The page (`ratings_page.py`), for each answer that it makes | `forecast_page.read`, which calls `for_page` | Reads the row and leaves out what is over. It never writes |

`forecast_page.parts` makes `levels`, `zones_on_map` and `ended` of `Inputs` from it.
The page calls both inside the `load` of `view.view`, so that a fault of the storage leaves
each place with no level.

A copy in the memory of the page gets old. So the page reads the row again for each
answer that it makes. It keeps an answer for one minute, and never past the end of a rating.

## Beside the weather

The weather has its own interval, up to some hours. The forecast does not wait for it:

- The loop has a thread, a reader and a database session of its own. A center that is
  slow or fails does not hold up the weather, the stored page or the score. Slow weather
  does not hold up the forecast.
- A turn asks for 10 minutes at most. The zones that are left then have no answer. This is
  less than the 15 minutes after which an update counts as broken.
- After a turn that fails, the next one comes after 10 minutes. The 3 hours between two
  requests to the center stay.
- When the collector stops, a turn gets 10 seconds to end. With no `INTERVAL_MINUTES`, the
  command waits up to 15 minutes for its one turn.
- With no `DATABASE_URI` nothing is read.

## What is stored

One row for each center, and no history. Only the fields that the rules read: the
table in [backcountry-feed.md](backcountry-feed.md) has them all. Each field is
copied by its name, so a new field of the feed, or the name of an observer, does not
get into the storage, also when a later reader copies it by mistake.

## When it goes

The design doc sets no time for this copy. It only says that a level counts for 6 hours
after its read. **So these times are our proposal:**

| Part | It goes |
| --- | --- |
| A reading | At its end time, or after `AVALANCHE_KEEP_HOURS` (6 to 168, default 48), when that is earlier |
| A reading with a High | Its High stays in `held` after the keep time, until its end time, or 72 hours after its issue time when that is earlier |
| A High with no reading (`possible_high`) | With an answer that clears it, or after 72 hours |
| The levels of the map below High, the time of the last request, the fault codes | After 6 hours |
| The mark of a reading that ended (`ended[]`) | With the next reading of its zone, or 72 hours after that end. It has the center, the zone, the band and the end time, and no rating. It only gives the reason "past its end time" in place of "no data" |
| The last check of the clock (`clock`) | With the next check. It has no word of a center, and is no reason to keep the row |
| The row | With its last part. `delete_after` has this time |

- The old parts go **before** the request. So they also go after a restart, when the
  center does not answer, and when the update breaks off.
- When no collector runs, nobody deletes the row. The page still shows nothing of it
  that is over. The row goes at the next start, or with
  `DELETE FROM forecast_copy WHERE delete_after < now()`.
- After 6 hours with no good read there is no level and no rank, and most often after 5
  hours: the page can be late ([backcountry-page.md](backcountry-page.md)). The rules see to
  that, and the time of the deletion does not change it.

## No copy takes a High along

- **An answer that was not stored.** Before the first request, the row gets
  `open_since`. When the collector stops in the update, or the storage does not take
  the answer, the old row can say "Low" where the center says High. So after
  15 minutes (our own number) the page gives no rank and says that the newest forecast
  may hold a High rating. This stays until the map can be read, and for each zone that
  we want until that zone gives an answer. After a broken update, the next request
  still waits for 3 hours, so a collector that starts again and again does not ask the
  center each time.
- **When the row can not be marked**, there is no request.
- **A row or a part that nobody can read** counts as one that may hold a High.
- **A row that is gone** counts the same: somebody emptied the table, or the setting was
  off and on again. So the first start gives no rank until the map can be read and each
  zone that we want has answered. For the page, a row from a time that is more than a
  minute ahead counts the same too, because a clock was wrong when it was written. Up to
  a minute (our own number) counts as now: two clocks are never quite the same.
- **A turn that finds a time ahead of its own clock** waits. The row does not say which
  clock was wrong. If it is the one of this turn, each time that it stores would be too old
  as soon as the clock is right, and a High would end with it. So it makes no request,
  deletes nothing, and only writes down since when it waits (`ahead_since`). With the right
  clock the next turn goes on, and all is still there. If the time is still ahead after 3
  hours (our own number), the clock of before was the wrong one: the turn goes on with the
  time of now, and the row counts as one that may hold a High. So a wrong clock can hold up
  the store for 3 hours, and not for good. In these hours a part that is over can stay in the
  row, but the page leaves it out. After that, no read of the row counts as later than
  `ahead_since`, because each one was before it. So a clock that was early for a turn
  makes an old rating at most one hour younger, the time between two turns.
- **The time of a turn** is the one after it has the lock. A turn that waits for the lock
  would else see what the other one has just stored as a thing to come.
- **A High that ends by its age**, with no new answer, gives one warning in the log with
  the number of entries. It names no level and no zone. At that time no level is left either, so there is no rank.

## When the clock is wrong

The collector and the page can run on one machine. When that machine sleeps, both clocks
stand still, and the row alone can not tell. So the collector compares its clock with the
`Date` header of `api.open-meteo.com`. No other host counts: one resort with a wrong clock
would stop the call. No answer of a center is used. With the avalanche part off nothing is
asked and nothing is compared.

- **Each turn asks for the time**, with one small request of its own, and tries it one time.
  The answers of the weather, which are there anyway, count too. The result goes into the
  row (`clock`: when, and how many seconds off).
- **An answer of a cache is no check**: an `Age` above 0, or a header of a cache that tells
  of a hit. Not each cache says so, and then its time is old. So the newest header counts.
- **More than 5 minutes off** (our own number): no level, no rank, and no call. A
  header has whole seconds and an answer can take half a minute, so less would give false
  stops. Against the 6 hours that a read counts, 5 minutes are little.
- **No check is no proof.** The page also gives no level when the row has no check, one that it
  can not read, or one that is older than 7 hours. A request that fails gives no new check,
  and the old one gets older.
- With two collectors, the newer check stays in the row.
- A High that the copy knows stays in it.
- After the clock is right again, the stop stays until the next turn.

**How long an old rating can still be shown.** When a machine wakes up with a clock that
stood still, the page shows the old rating until the next turn: **one hour at most**, and
the seconds of the request. When that request fails, and each one after it, it is about 3
hours when the center answers, and about 6 hours when it does not. After that it does not
come back while the clock is wrong. The screen has a check of its own
([backcountry-page.md](backcountry-page.md)).

## What the database needs

The table is `forecast_copy`, from the migration `0005_forecast_copy.sql`. It is a new
table only: no older table changes, so the page of the version before keeps working. It can
run after `0006`, which a database can have already: each number runs that is not there. A
page that is new, on a database that does not have the table yet, gets an error of the
storage, and then no place has a level.

- The collector reads, writes and deletes. The page only reads.
- One collector at a time. `tick` takes a lock and holds it from the first read to the
  last write. When another session has the lock, `tick` raises `Busy` and makes no
  request. It is not the lock of `PostgresStore`: with that one, a slow center would hold
  up the storage of the weather.
- The lock belongs to a session. So a turn has one connection and no pool, and each write
  needs the session that took the lock.
- Each write needs the row as this turn knows it. After a change by anybody else, or from
  another session, it raises `Changed` and leaves the row alone.
- The table is an ordinary one and not `UNLOGGED`: PostgreSQL empties such a table
  after a crash, and a High would be gone without a word.
- **Backups.** A deleted row is gone for each query. The backups and the write-ahead log
  still hold it until their own retention ends.
- **The results of the page.** `page_results` keeps each result, and no row is deleted.
  So **a rating of a center, and anything that comes from one, never goes into a stored
  result**: no level, no "No call for this day" and no avalanche rank. The page adds this part
  at view time, with `ratings_page.py`. A test runs the collector with a High in the
  copy, and looks for each word of it in the stored results.
