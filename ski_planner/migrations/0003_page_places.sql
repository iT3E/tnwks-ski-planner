-- places.json as the page reads it. The list is private, so there is one row at
-- most: a run replaces it, and a list that is off removes it.
-- docs/stored-results.md describes it.

CREATE TABLE page_places (
    only_row        boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    run_at          timestamptz NOT NULL,
    schema_version  integer NOT NULL,
    data            jsonb NOT NULL,
    stored_at       timestamptz NOT NULL DEFAULT now()
);
