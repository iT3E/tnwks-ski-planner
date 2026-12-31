-- The newest results as the page reads them: one row for each run, whole or not
-- there. docs/stored-results.md describes it.

CREATE TABLE page_results (
    run_at          timestamptz PRIMARY KEY,
    schema_version  integer NOT NULL,
    data            jsonb NOT NULL,
    stored_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX page_results_newest ON page_results (schema_version, run_at DESC);
