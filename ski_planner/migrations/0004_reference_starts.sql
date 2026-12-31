-- Two public towns as the start points of the daily score, while the app has no
-- person: Olympia and Yakima, with a limit of four hours. They are the towns of
-- Appendix C of the design. docs/stored-results.md describes it.
--
-- reference is true for these two rows, and for each call and score that comes from
-- them. PostgresStore.people() leaves them out as soon as an active person exists.
--
-- The two rows are not active, so release 0.21.0 and older, which read each active
-- row as a person, do not see them. A way back needs no step in the database.

ALTER TABLE people ADD COLUMN reference boolean NOT NULL DEFAULT false;
ALTER TABLE calls  ADD COLUMN reference boolean NOT NULL DEFAULT false;
ALTER TABLE scores ADD COLUMN reference boolean NOT NULL DEFAULT false;

INSERT INTO people (id, short_name, area_lat, area_lon, limit_minutes, active, reference)
VALUES
    ('5e0b7c1a-93d4-4f6e-8a21-0c4d5f3b0001', 'reference Olympia', 47.04, -122.90, 240, false, true),
    ('5e0b7c1a-93d4-4f6e-8a21-0c4d5f3b0002', 'reference Yakima', 46.60, -120.51, 240, false, true);

-- The clock at the write. published_at is the start of the run, which can be minutes
-- before. Not known for a row of before this migration.
ALTER TABLE call_publications ADD COLUMN stored_at timestamptz;
ALTER TABLE call_publications ALTER COLUMN stored_at SET DEFAULT clock_timestamp();

-- The newest call of each day, for a page. A reference call is the pick of nobody, so
-- a day whose newest call is one has no row here.
DROP VIEW current_calls;
CREATE VIEW current_calls AS
    SELECT * FROM (
        SELECT DISTINCT ON (p.ski_day) p.published_at, c.*
        FROM call_publications p JOIN calls c ON c.id = p.call_id
        ORDER BY p.ski_day, p.published_at DESC, p.n DESC
    ) newest
    WHERE NOT reference;

-- As before, and apart for the reference: its days and the days of the group have
-- other resorts to choose from.
DROP VIEW score_summary;
CREATE VIEW score_summary AS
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
           count(*) FILTER (WHERE s.status = 'no_station')              AS days_no_station
    FROM scores s JOIN calls c ON c.id = s.call_id
    GROUP BY c.rules_version, s.reference, s.picker;
