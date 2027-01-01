# The store of the forecast copy

The reader ([backcountry-feed.md](backcountry-feed.md)) gives back a copy of the
published forecast. `ski_planner/forecast_store.py` keeps this copy, and deletes it.

**It is off, and nothing calls it yet.** It needs `AVALANCHE_DATA=on` and
`TERRAIN_CLASS=on`. With one of them off, the collector deletes the row, and the page
does not read it.

## Who calls what

| Who | Call | What it does |
| --- | --- | --- |
| The collector, at its start and then at least each hour | `tick` | Deletes what is over, asks the center when 3 hours are over, stores the result |
| The page, for each view | `for_page` | Reads the row and leaves out what is over. It never writes |

The page gives `feed.levels`, `feed.zones_on_map` and `feed.ended` of this copy to the
rules, as `levels`, `zones_on_map` and `ended` of `Inputs`.

A copy in the memory of the page gets old. So the page calls `for_page` each time, and
does not keep the result.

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
| The row | With its last part. `delete_after` has this time |

- The old parts go **before** the request. So they also go after a restart, when the
  center does not answer, and when the update breaks off.
- When no collector runs, nobody deletes the row. The page still shows nothing of it
  that is over. The row goes at the next start, or with
  `DELETE FROM forecast_copy WHERE delete_after < now()`.
- After 6 hours with no good read there is no level and no rank. The rules see to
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
  zone that we want has answered. A row from a time that is more than a minute ahead
  counts the same too, because a clock was wrong when it was written. Up to a minute
  (our own number) counts as now: two clocks are never quite the same.
- **A High that ends by its age**, with no new answer, gives one warning in the log with
  the number of entries. It names no level and no zone. At that time no level is left either, so there is no rank.

## What the database needs

The table is `TABLE` in `forecast_store.py`. It is not a migration yet.

```sql
CREATE TABLE forecast_copy (
    center        text PRIMARY KEY,
    data          jsonb NOT NULL,
    delete_after  timestamptz NOT NULL,
    open_since    timestamptz
);
```

- The collector reads, writes and deletes. The page only reads.
- One collector at a time. `tick` takes the lock of `PostgresStore` itself, and holds it
  from the first read to the last write. When another session has the lock, `tick`
  raises `Busy` and makes no request. The lock belongs to a session, so the connection
  must not go through a pool that changes it between two statements.
- Each write needs the row as this turn knows it. After a change by anybody else it
  raises `Changed` and leaves the row alone.
- The table is an ordinary one and not `UNLOGGED`: PostgreSQL empties such a table
  after a crash, and a High would be gone without a word.
- **Backups.** A deleted row is gone for each query. The backups and the write-ahead log
  still hold it until their own retention ends.
- **The results of the page.** `page_results` keeps each result, and no row is deleted.
  So **a rating of a center, and anything that comes from one, never goes into a stored
  result**: no level, no "No call for this day" and no avalanche rank. The page adds this part
  at view time, with `for_page`. The test for this comes with the wiring.
