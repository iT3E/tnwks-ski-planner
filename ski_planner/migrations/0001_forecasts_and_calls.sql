-- The stored results of WS2. docs/stored-results.md describes each table.
-- A migration that has run is never edited: a change is a new file.

CREATE TABLE collect_runs (
    slot         text PRIMARY KEY,
    started_at   timestamptz NOT NULL,
    finished_at  timestamptz,
    requests     jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE source_reads (
    slot        text NOT NULL REFERENCES collect_runs (slot) ON DELETE CASCADE,
    source_key  text NOT NULL,
    read_at     timestamptz NOT NULL,
    ok          boolean NOT NULL,
    error       text,
    PRIMARY KEY (slot, source_key),
    CHECK (ok = (error IS NULL))
);
CREATE INDEX source_reads_newest ON source_reads (source_key, read_at DESC);

CREATE TABLE facts (
    id                 text PRIMARY KEY,
    kind               text NOT NULL CHECK (kind IN (
                           'forecast_snow', 'station_water', 'station_depth',
                           'report_new_snow_24h', 'report_new_snow_48h',
                           'report_new_snow_72h', 'report_depth_base',
                           'report_depth_top', 'report_lifts_open',
                           'report_trails_open')),
    source_key         text NOT NULL,
    resort_id          text,
    station_id         text,
    center             text,
    model              text,
    ski_day            date,
    -- 6 decimals, as in the fact: the one real rounding is in the rule.
    value              numeric(12, 6) NOT NULL,
    unit               text NOT NULL CHECK (unit IN ('cm', 'mm', 'count')),
    source             text NOT NULL,
    link               text NOT NULL CHECK (link LIKE 'https://%'),
    source_time        timestamptz,
    source_time_basis  text NOT NULL
                       CHECK (source_time_basis IN (
                           'stated', 'estimated', 'run_before', 'not_given')),
    first_read_at      timestamptz NOT NULL,
    last_read_at       timestamptz NOT NULL,
    detail             jsonb NOT NULL DEFAULT '{}',
    CHECK (resort_id IS NOT NULL OR station_id IS NOT NULL),
    CHECK ((source_time IS NULL) = (source_time_basis = 'not_given')),
    CHECK ((kind = 'forecast_snow') = (ski_day IS NOT NULL AND model IS NOT NULL
                                       AND center IS NOT NULL))
);
CREATE INDEX facts_newest ON facts (source_key, last_read_at);
CREATE INDEX facts_station ON facts (station_id, source_time) WHERE station_id IS NOT NULL;

-- A person has an area and never an address (R1). Two decimals are about 1 km.
CREATE TABLE people (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    short_name     text NOT NULL DEFAULT '',
    area_lat       numeric(5, 2) NOT NULL CHECK (area_lat BETWEEN 40 AND 50),
    area_lon       numeric(6, 2) NOT NULL CHECK (area_lon BETWEEN -126 AND -115),
    limit_minutes  integer NOT NULL CHECK (limit_minutes BETWEEN 5 AND 900),
    share_minutes  boolean NOT NULL DEFAULT false,
    active         boolean NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE drives (
    id           text NOT NULL UNIQUE,
    person_id    uuid NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    resort_id    text NOT NULL,
    ski_day      date NOT NULL,
    area_lat     numeric(5, 2) NOT NULL,
    area_lon     numeric(6, 2) NOT NULL,
    depart_at    text NOT NULL,
    route_found  boolean NOT NULL,
    minutes      integer,
    unit         text NOT NULL DEFAULT 'minutes' CHECK (unit = 'minutes'),
    km           numeric(7, 1),
    closed       text[] NOT NULL DEFAULT '{}',
    pass_status  text NOT NULL DEFAULT 'not_known'
                 CHECK (pass_status IN ('open', 'closed', 'not_known')),
    source       text NOT NULL,
    read_at      timestamptz NOT NULL,
    PRIMARY KEY (person_id, resort_id, ski_day),
    CHECK (route_found = (minutes IS NOT NULL)),
    CHECK (minutes % 5 = 0)
);

CREATE TABLE calls (
    id                       text PRIMARY KEY,
    ski_day                  date NOT NULL,
    window_start             timestamptz NOT NULL,
    window_end               timestamptz NOT NULL,
    rules_version            text NOT NULL,
    outcome                  text NOT NULL CHECK (outcome IN (
                                 'pick', 'no_new_snow', 'no_resort_in_limits',
                                 'no_open_resort', 'no_people',
                                 'drives_not_known', 'no_forecast')),
    pick                     text,
    nearest                  text,
    confidence               text CHECK (confidence IN ('low', 'medium', 'high')),
    confidence_before_steps  text CHECK (confidence_before_steps IN ('low', 'medium', 'high')),
    steps                    text[] NOT NULL DEFAULT '{}',
    decided_at               timestamptz NOT NULL,
    CHECK ((outcome = 'pick') = (pick IS NOT NULL)),
    CHECK ((outcome = 'pick') = (confidence IS NOT NULL)),
    CHECK (nearest IS NULL OR outcome = 'no_resort_in_limits')
);
CREATE INDEX calls_day ON calls (ski_day);

CREATE TABLE call_resorts (
    call_id              text NOT NULL REFERENCES calls (id) ON DELETE CASCADE,
    resort_id            text NOT NULL,
    rank                 integer NOT NULL,
    removed              text CHECK (removed IN ('closed', 'over_limit', 'drive_not_known')),
    median_in            numeric(6, 1),
    votes_arrived        integer NOT NULL,
    backers              integer NOT NULL,
    kept                 boolean NOT NULL,
    longest_drive_min    integer,
    open_status          text NOT NULL CHECK (open_status IN ('open', 'closed', 'not_known')),
    pass_status          text NOT NULL CHECK (pass_status IN ('open', 'closed', 'not_known')),
    report_mode          text NOT NULL CHECK (report_mode IN ('read', 'link_only')),
    conflicts            text[] NOT NULL DEFAULT '{}',
    report_fact_ids      text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (call_id, resort_id)
);

CREATE TABLE call_votes (
    call_id    text NOT NULL REFERENCES calls (id) ON DELETE CASCADE,
    resort_id  text NOT NULL,
    center     text NOT NULL,
    counts     boolean NOT NULL,
    raw_cm     numeric(12, 6) NOT NULL,
    factor     numeric(5, 3) NOT NULL,
    snow_in    numeric(6, 1) NOT NULL,
    backs      boolean NOT NULL,
    fact_id    text NOT NULL REFERENCES facts (id),
    PRIMARY KEY (call_id, resort_id, center)
);

-- Household-private: the minutes of one person. Only that person sees them.
CREATE TABLE call_drives (
    call_id        text NOT NULL REFERENCES calls (id) ON DELETE CASCADE,
    person_id      uuid NOT NULL REFERENCES people (id) ON DELETE CASCADE,
    resort_id      text NOT NULL,
    minutes        integer,
    limit_minutes  integer NOT NULL,
    state          text NOT NULL CHECK (state IN (
                       'in_the_limit', 'close_to_the_limit', 'over_the_limit', 'not_known')),
    PRIMARY KEY (call_id, person_id, resort_id)
);

-- What each method would choose, for the score.
CREATE TABLE call_choices (
    call_id    text NOT NULL REFERENCES calls (id) ON DELETE CASCADE,
    picker     text NOT NULL,
    resort_id  text,
    PRIMARY KEY (call_id, picker)
);

-- Which call was on the page from when. The same call can come back later.
CREATE TABLE call_publications (
    n             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ski_day       date NOT NULL,
    call_id       text NOT NULL REFERENCES calls (id) ON DELETE CASCADE,
    published_at  timestamptz NOT NULL
);
CREATE INDEX call_publications_day ON call_publications (ski_day, published_at DESC, n DESC);

CREATE VIEW current_calls AS
    SELECT DISTINCT ON (p.ski_day) p.published_at, c.*
    FROM call_publications p JOIN calls c ON c.id = p.call_id
    ORDER BY p.ski_day, p.published_at DESC, p.n DESC;

CREATE TABLE scores (
    ski_day        date NOT NULL,
    picker         text NOT NULL,
    call_id        text NOT NULL REFERENCES calls (id) ON DELETE CASCADE,
    status         text NOT NULL CHECK (status IN (
                       'scored', 'no_pick', 'no_station', 'no_station_data', 'no_new_water')),
    resort_id      text,
    station_id     text,
    water_mm       numeric(7, 2),
    best_water_mm  numeric(7, 2),
    ratio          numeric(6, 4) CHECK (ratio BETWEEN 0 AND 1),
    much_water     boolean,
    stations       integer NOT NULL,
    computed_at    timestamptz NOT NULL,
    PRIMARY KEY (ski_day, picker),
    CHECK ((status = 'scored') = (ratio IS NOT NULL))
);

-- Compare two methods with average_on_pick_days: it takes only the days that
-- the rule has a score for, so each method has the same days.
CREATE VIEW score_summary AS
    SELECT c.rules_version,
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
    GROUP BY c.rules_version, s.picker;

-- The error of each vote at each station, for the correction after 30 days.
CREATE TABLE vote_errors (
    ski_day      date NOT NULL,
    center       text NOT NULL,
    resort_id    text NOT NULL,
    forecast_cm  numeric(12, 6) NOT NULL,
    water_mm     numeric(7, 2) NOT NULL,
    PRIMARY KEY (ski_day, center, resort_id)
);
