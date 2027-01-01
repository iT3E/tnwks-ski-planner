-- The copy of the published avalanche forecast: one row for each center, and no
-- history. The part is off, and the table is empty then. docs/backcountry-copy.md
-- describes it.
--
-- A new table only: no older table changes, so a page of the version before keeps
-- working. Not UNLOGGED, because a crash empties such a table without a word.

CREATE TABLE forecast_copy (
    center        text PRIMARY KEY,
    data          jsonb NOT NULL,
    delete_after  timestamptz NOT NULL,
    open_since    timestamptz
);
