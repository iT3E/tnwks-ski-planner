-- What the join says about the zones and elevation bands of each place: one row for each place
-- of the list. The names come from the map of a center, so the rows go when the avalanche part
-- goes off, and a row goes when its place leaves the list. The outlines of the map are not here.
-- The part is off, and the table is empty then. docs/zone-join.md describes it.
--
-- A new table only: no older table changes, so a page of the version before keeps working.

CREATE TABLE place_zones (
    place_id          text PRIMARY KEY,
    state             text NOT NULL CHECK (state IN ('known', 'incomplete', 'not_known')),
    touches           jsonb NOT NULL,
    sources_not_read  integer CHECK (sources_not_read >= 0),
    faults            jsonb NOT NULL,
    listed            text NOT NULL,
    versions          jsonb NOT NULL,
    stored_at         timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((state = 'known') = (touches <> '[]'::jsonb)),
    CHECK (state <> 'known' OR sources_not_read IS NOT NULL)
);
