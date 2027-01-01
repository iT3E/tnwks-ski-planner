-- Two new statuses in scores, for an evening whose call nobody can judge.
-- results_too_old: the page showed no call, because its newest results were older than
-- 24 hours. calls_missing: the page showed newer results, and the calls of that run are
-- not in the storage. An older release writes the other ones only, so it can still run.
ALTER TABLE scores DROP CONSTRAINT scores_status_check;
ALTER TABLE scores ADD CONSTRAINT scores_status_check CHECK (status IN (
    'scored', 'no_pick', 'no_station', 'no_station_data', 'no_new_water',
    'results_too_old', 'calls_missing'));

-- A run stores its page first and its calls last, and then it sets this mark. A run that
-- fails between the two has no mark, also a run whose migration fails.
ALTER TABLE page_results ADD COLUMN calls_stored boolean NOT NULL DEFAULT false;

-- The runs of before: a run that read its sources to the end had its migration, and its
-- calls came next. An error of the calls themselves left no trace, so this does not see it.
UPDATE page_results p SET calls_stored = true WHERE EXISTS (
    SELECT FROM collect_runs r
    WHERE date_trunc('second', r.started_at) = p.run_at AND r.finished_at IS NOT NULL);

-- score_summary counts these days, and it also counts the days that a method has no ratio for because the
-- stations gave nothing: no data at the station of its pick, and no new water at any
-- station. With them, the counts of days add up to each day in scores.
--
-- The new columns are the last ones, and the others are as in migration 4. So the
-- view stays in its place, with its grants, and an older release can read it.
--
-- Number 5 is kept for the copy of the published forecast. The runner applies each
-- number that is not in schema_migrations, so 5 can come after this one. Migration 5
-- must not touch this view.

CREATE OR REPLACE VIEW score_summary AS
    SELECT c.rules_version,
           s.reference,
           s.picker,
           count(*) FILTER (WHERE s.status = 'scored')                  AS days_scored,
           round(avg(s.ratio), 4)                                       AS average_ratio,
           round(avg(s.ratio) FILTER (WHERE s.ski_day IN (
               SELECT ski_day FROM scores WHERE picker = 'rule' AND status = 'scored')), 4)
                                                                        AS average_on_pick_days,
           count(*) FILTER (WHERE s.status = 'no_pick')                 AS days_no_pick,
           count(*) FILTER (WHERE s.status = 'no_pick' AND s.much_water) AS days_no_pick_much_water,
           count(*) FILTER (WHERE s.status = 'no_station')              AS days_no_station,
           count(*) FILTER (WHERE s.status = 'no_station_data')         AS days_no_station_data,
           count(*) FILTER (WHERE s.status = 'no_new_water')            AS days_no_new_water,
           count(*) FILTER (WHERE s.status = 'results_too_old')         AS days_results_too_old,
           count(*) FILTER (WHERE s.status = 'calls_missing')           AS days_calls_missing
    FROM scores s JOIN calls c ON c.id = s.call_id
    GROUP BY c.rules_version, s.reference, s.picker;
