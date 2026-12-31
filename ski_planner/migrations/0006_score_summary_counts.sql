-- score_summary also counts the days that a method has no ratio for because the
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
           count(*) FILTER (WHERE s.status = 'no_new_water')            AS days_no_new_water
    FROM scores s JOIN calls c ON c.id = s.call_id
    GROUP BY c.rules_version, s.reference, s.picker;
