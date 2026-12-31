"""The storage in PostgreSQL. docs/stored-results.md is the contract."""

import logging
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from importlib.resources import files

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .facts import Fact
from .rules import CENTERS, NO_ROUTE, Score, drive_state
from .snow import CORRECTION_AFTER_DAYS
from .store import Drive, NewCall, OldCall, PageRun, Person

log = logging.getLogger(__name__)

# One command at a time: a second one waits for the first, and not for ever.
STATEMENT_TIMEOUT = "SET statement_timeout = '120s'"
LOCK = "SELECT pg_advisory_lock(hashtext('tnwks-ski-planner'))"


def migrations() -> list[tuple[int, str]]:
    found = []
    for f in (files("ski_planner") / "migrations").iterdir():
        if f.name.endswith(".sql"):
            found.append((int(f.name.split("_")[0]), f.read_text("utf-8")))
    return sorted(found)


def _read_one(uri: str, sql: str, values: tuple) -> dict | None:
    """One row for the page. It takes no lock, so it never waits for the
    collector, and it cannot write."""
    with psycopg.connect(
        uri,
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=5,
        options="-c default_transaction_read_only=on -c statement_timeout=10s",
    ) as db:
        return db.execute(sql, values).fetchone()


def newest_page(uri: str, schema: int, after: str | None = None) -> dict | None:
    """The newest results of a schema, when they are newer than `after`."""
    row = _read_one(
        uri,
        "SELECT data FROM page_results WHERE schema_version = %s "
        "AND run_at > coalesce(%s::timestamptz, '-infinity') "
        "ORDER BY run_at DESC LIMIT 1",
        (schema, after),
    )
    return row and row["data"]


def stored_places(uri: str, schema: int, have: str | None = None) -> dict | None:
    """The places, None when they are the ones of the run `have`, and an empty
    dict when no places are stored: the list is off."""
    row = _read_one(
        uri,
        "SELECT CASE WHEN run_at IS DISTINCT FROM %s::timestamptz THEN data END AS data "
        "FROM page_places WHERE schema_version = %s",
        (have, schema),
    )
    return row["data"] if row else {}


class PostgresStore:
    def __init__(self, uri: str):
        # The error of psycopg can hold the host and the user, and never the
        # password. The commands log its class only.
        self.db = psycopg.connect(
            uri,
            autocommit=True,
            row_factory=dict_row,
            connect_timeout=15,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=3,
        )
        try:
            self.db.execute(STATEMENT_TIMEOUT)
            self.db.execute(LOCK)
        except BaseException:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def migrate(self) -> list[int]:
        done = []
        with self.db.transaction():
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            have = {r["version"] for r in self.db.execute("SELECT version FROM schema_migrations")}
            for version, sql in migrations():
                if version not in have:
                    self.db.execute(sql)
                    self.db.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s)", (version,)
                    )
                    done.append(version)
        return done

    # --- the page ---

    def save_page(self, data: Mapping) -> None:
        """results.json as one row, so a reader sees all of a run or nothing.
        No row is deleted: it is the record of what the page showed."""
        self.db.execute(
            "INSERT INTO page_results (run_at, schema_version, data) VALUES (%s, %s, %s) "
            "ON CONFLICT (run_at) DO NOTHING",
            (data["run_at"], data["schema"], Jsonb(data)),
        )

    def page_run_before(self, at: datetime) -> PageRun | None:
        row = self.db.execute(
            "SELECT run_at, calls_stored FROM page_results WHERE run_at < %s "
            "ORDER BY run_at DESC LIMIT 1",
            (at,),
        ).fetchone()
        return PageRun(**row) if row else None

    def calls_are_stored(self, run_at: datetime) -> None:
        self.db.execute(
            "UPDATE page_results SET calls_stored = true WHERE run_at = %s",
            (run_at.replace(microsecond=0),),  # results.json has whole seconds
        )

    def save_places(self, data: Mapping) -> None:
        """places.json as the only row, so a place that left the list is gone. An
        older file never takes the place of a newer row."""
        self.db.execute(
            "INSERT INTO page_places (run_at, schema_version, data) VALUES (%s, %s, %s) "
            "ON CONFLICT (only_row) DO UPDATE SET run_at = EXCLUDED.run_at, "
            "schema_version = EXCLUDED.schema_version, data = EXCLUDED.data, "
            "stored_at = now() WHERE page_places.run_at < EXCLUDED.run_at",
            (data["run_at"], data["schema"], Jsonb(data)),
        )

    def remove_places(self) -> None:
        """The list is off, and nothing of it stays for the page."""
        self.db.execute("DELETE FROM page_places")

    # --- collect ---

    def begin_run(self, slot: str, started_at: datetime) -> None:
        self.db.execute(
            "INSERT INTO collect_runs (slot, started_at) VALUES (%s, %s) "
            "ON CONFLICT (slot) DO UPDATE SET started_at = EXCLUDED.started_at, "
            "finished_at = NULL",
            (slot, started_at),
        )

    def save_read(
        self,
        slot: str,
        source_key: str,
        read_at: datetime,
        facts: Iterable[Fact] = (),
        error: str | None = None,
    ) -> None:
        rows = [
            (
                f.id,
                f.kind,
                f.source_key,
                f.resort_id,
                f.station_id,
                f.center,
                f.model,
                f.ski_day,
                f.value,
                f.unit,
                f.source,
                f.link,
                f.source_time,
                f.source_time_basis,
                read_at,
                read_at,
                Jsonb(dict(f.detail)),
            )
            for f in facts
        ]
        with self.db.transaction(), self.db.cursor() as cur:
            cur.execute(
                "INSERT INTO source_reads (slot, source_key, read_at, ok, error) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (slot, source_key) DO UPDATE SET "
                "read_at = EXCLUDED.read_at, ok = EXCLUDED.ok, error = EXCLUDED.error",
                (slot, source_key, read_at, error is None, error),
            )
            if rows:
                cur.executemany(
                    "INSERT INTO facts (id, kind, source_key, resort_id, station_id, center, "
                    "model, ski_day, value, unit, source, link, source_time, "
                    "source_time_basis, first_read_at, last_read_at, detail) VALUES "
                    "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (id) DO UPDATE SET last_read_at = EXCLUDED.last_read_at",
                    rows,
                )

    def finish_run(self, slot: str, at: datetime, requests: Mapping[str, int]) -> None:
        self.db.execute(
            "UPDATE collect_runs SET finished_at = %s, requests = %s WHERE slot = %s",
            (at, Jsonb(dict(requests)), slot),
        )

    def last_read_at(self, source_key: str) -> datetime | None:
        row = self.db.execute(
            "SELECT max(read_at) AS at FROM source_reads WHERE source_key = %s", (source_key,)
        ).fetchone()
        return row["at"]

    # --- facts ---

    def newest_facts(self, prefix: str, since: datetime) -> list[Fact]:
        rows = self.db.execute(
            "WITH newest AS (SELECT DISTINCT ON (source_key) source_key, read_at, ok "
            "FROM source_reads WHERE starts_with(source_key, %s) "
            "ORDER BY source_key, read_at DESC) "
            "SELECT f.* FROM newest n JOIN facts f "
            "ON f.source_key = n.source_key AND f.last_read_at = n.read_at "
            "WHERE n.ok AND n.read_at >= %s ORDER BY f.id",
            (prefix, since),
        )
        return [_fact(r) for r in rows]

    def station_readings(self, since: datetime) -> list[Fact]:
        rows = self.db.execute(
            "SELECT * FROM facts WHERE station_id IS NOT NULL AND source_time >= %s ORDER BY id",
            (since,),
        )
        return [_fact(r) for r in rows]

    # --- people and drives ---

    def people(self) -> list[Person]:
        rows = self.db.execute(
            "SELECT id, area_lat, area_lon, limit_minutes, reference FROM people "
            "WHERE CASE WHEN reference THEN NOT EXISTS "
            "(SELECT FROM people WHERE active AND NOT reference) ELSE active END ORDER BY id"
        )
        return [
            Person(
                str(r["id"]),
                float(r["area_lat"]),
                float(r["area_lon"]),
                r["limit_minutes"],
                r["reference"],
            )
            for r in rows
        ]

    def drives(self, ski_day: date) -> list[Drive]:
        rows = self.db.execute("SELECT * FROM drives WHERE ski_day = %s", (ski_day,))
        return [
            Drive(
                person_id=str(r["person_id"]),
                resort_id=r["resort_id"],
                ski_day=r["ski_day"],
                lat=float(r["area_lat"]),
                lon=float(r["area_lon"]),
                depart_at=r["depart_at"],
                minutes=r["minutes"] if r["route_found"] else NO_ROUTE,
                km=None if r["km"] is None else float(r["km"]),
                closed=tuple(r["closed"]),
                source=r["source"],
                read_at=r["read_at"],
            )
            for r in rows
        ]

    def save_drives(self, drives: Iterable[Drive]) -> None:
        with self.db.transaction():
            for d in drives:
                found = d.minutes < NO_ROUTE
                self.db.execute(
                    "INSERT INTO drives (id, person_id, resort_id, ski_day, area_lat, area_lon, "
                    "depart_at, route_found, minutes, km, closed, source, read_at) VALUES "
                    "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (person_id, resort_id, ski_day) DO UPDATE SET "
                    "area_lat = EXCLUDED.area_lat, area_lon = EXCLUDED.area_lon, "
                    "depart_at = EXCLUDED.depart_at, route_found = EXCLUDED.route_found, "
                    "minutes = EXCLUDED.minutes, km = EXCLUDED.km, closed = EXCLUDED.closed, "
                    "source = EXCLUDED.source, read_at = EXCLUDED.read_at",
                    (
                        f"d_{d.person_id}_{d.resort_id}_{d.ski_day}",
                        d.person_id,
                        d.resort_id,
                        d.ski_day,
                        d.lat,
                        d.lon,
                        d.depart_at,
                        found,
                        d.minutes if found else None,
                        d.km,
                        list(d.closed),
                        d.source,
                        d.read_at,
                    ),
                )

    # --- calls ---

    def publish(self, new: NewCall) -> bool:
        with self.db.transaction():
            added = self.db.execute(
                "INSERT INTO calls (id, ski_day, window_start, window_end, rules_version, "
                "outcome, pick, nearest, confidence, confidence_before_steps, steps, decided_at, "
                "reference) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO NOTHING RETURNING id",
                (
                    new.id,
                    new.ski_day,
                    *new.window,
                    new.rules_version,
                    new.call.outcome,
                    new.call.pick,
                    new.call.nearest,
                    new.call.confidence,
                    new.call.confidence_before_steps,
                    new.call.steps,
                    new.decided_at,
                    new.reference,
                ),
            ).fetchone()
            if added:
                self._save_parts(new)
            newest = self.db.execute(
                "SELECT call_id FROM call_publications WHERE ski_day = %s "
                "ORDER BY published_at DESC, n DESC LIMIT 1",
                (new.ski_day,),
            ).fetchone()
            if newest and newest["call_id"] == new.id:
                return False
            self.db.execute(
                "INSERT INTO call_publications (ski_day, call_id, published_at) "
                "VALUES (%s, %s, %s)",
                (new.ski_day, new.id, new.decided_at),
            )
            return True

    def _save_parts(self, new: NewCall) -> None:
        rows = {r.id: r for r in new.call.rows}
        with self.db.cursor() as cur:
            cur.executemany(
                "INSERT INTO call_resorts (call_id, resort_id, rank, removed, median_in, "
                "votes_arrived, backers, kept, longest_drive_min, open_status, pass_status, "
                "report_mode, conflicts, report_fact_ids) VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        new.id,
                        r.id,
                        r.rank,
                        r.removed,
                        r.median_in,
                        r.votes_arrived,
                        len(r.backers),
                        r.kept,
                        r.longest_drive_min,
                        about.open_status,
                        about.pass_status,
                        about.report_mode,
                        list(about.conflicts),
                        list(about.report_fact_ids),
                    )
                    for r in new.call.rows
                    for about in (new.resorts[r.id],)
                ],
            )
            if new.votes:
                cur.executemany(
                    "INSERT INTO call_votes (call_id, resort_id, center, counts, raw_cm, factor, "
                    "snow_in, backs, fact_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            new.id,
                            v.resort_id,
                            v.center,
                            v.center in CENTERS,
                            v.raw_cm,
                            v.factor,
                            v.snow_in,
                            v.center in rows[v.resort_id].backers,
                            v.fact_id,
                        )
                        for v in new.votes
                    ],
                )
            if new.drives:
                cur.executemany(
                    "INSERT INTO call_drives (call_id, person_id, resort_id, minutes, "
                    "limit_minutes, state) VALUES (%s, %s, %s, %s, %s, %s)",
                    [
                        (
                            new.id,
                            person,
                            resort,
                            None if minutes is None or minutes >= NO_ROUTE else minutes,
                            new.limits[person],
                            "not_known"
                            if minutes is None
                            else drive_state(minutes, new.limits[person]),
                        )
                        for (person, resort), minutes in new.drives.items()
                    ],
                )
            cur.executemany(
                "INSERT INTO call_choices (call_id, picker, resort_id) VALUES (%s, %s, %s)",
                [(new.id, picker, resort) for picker, resort in new.choices.items()],
            )

    def call_before(
        self, ski_day: date, cutoff: datetime, complete_since: datetime | None = None
    ) -> OldCall | None:
        row = self.db.execute(
            "SELECT p.call_id, c.outcome, c.reference FROM call_publications p "
            "JOIN calls c ON c.id = p.call_id WHERE p.ski_day = %s AND p.published_at < %s "
            "AND (%s::timestamptz IS NULL OR p.published_at >= %s AND c.reference "
            "AND EXISTS (SELECT FROM call_choices x WHERE x.call_id = c.id)) "
            "ORDER BY p.published_at DESC, p.n DESC LIMIT 1",
            (ski_day, cutoff, complete_since, complete_since),
        ).fetchone()
        if row is None:
            return None
        call = row["call_id"]
        choices = self.db.execute(
            "SELECT picker, resort_id FROM call_choices WHERE call_id = %s", (call,)
        ).fetchall()
        medians = self.db.execute(
            "SELECT resort_id, median_in FROM call_resorts "
            "WHERE call_id = %s AND median_in IS NOT NULL",
            (call,),
        ).fetchall()
        votes = self.db.execute(
            "SELECT center, resort_id, raw_cm FROM call_votes WHERE call_id = %s AND counts",
            (call,),
        ).fetchall()
        return OldCall(
            id=call,
            ski_day=ski_day,
            outcome=row["outcome"],
            choices={r["picker"]: r["resort_id"] for r in choices},
            medians={r["resort_id"]: float(r["median_in"]) for r in medians},
            raw_votes={(r["center"], r["resort_id"]): float(r["raw_cm"]) for r in votes},
            reference=row["reference"],
        )

    # --- score ---

    def save_scores(
        self, call: OldCall, scores: Iterable[Score], stations: int, at: datetime
    ) -> None:
        with self.db.transaction(), self.db.cursor() as cur:
            cur.executemany(
                "INSERT INTO scores (ski_day, picker, call_id, status, resort_id, station_id, "
                "water_mm, best_water_mm, ratio, much_water, stations, computed_at, reference) VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (ski_day, picker) DO UPDATE SET call_id = EXCLUDED.call_id, "
                "status = EXCLUDED.status, resort_id = EXCLUDED.resort_id, "
                "station_id = EXCLUDED.station_id, water_mm = EXCLUDED.water_mm, "
                "best_water_mm = EXCLUDED.best_water_mm, ratio = EXCLUDED.ratio, "
                "much_water = EXCLUDED.much_water, stations = EXCLUDED.stations, "
                "computed_at = EXCLUDED.computed_at, reference = EXCLUDED.reference",
                [
                    (
                        call.ski_day,
                        s.picker,
                        call.id,
                        s.status,
                        s.resort_id,
                        s.station_id,
                        s.water_mm,
                        s.best_water_mm,
                        s.ratio,
                        s.much_water,
                        stations,
                        at,
                        call.reference,
                    )
                    for s in scores
                ],
            )

    def save_vote_errors(
        self, ski_day: date, errors: Mapping[tuple[str, str], tuple[float, float]]
    ) -> None:
        if not errors:
            return
        with self.db.transaction(), self.db.cursor() as cur:
            cur.executemany(
                "INSERT INTO vote_errors (ski_day, center, resort_id, forecast_cm, water_mm) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (ski_day, center, resort_id) "
                "DO UPDATE SET forecast_cm = EXCLUDED.forecast_cm, water_mm = EXCLUDED.water_mm",
                [(ski_day, c, r, f, w) for (c, r), (f, w) in errors.items()],
            )

    def vote_errors(self) -> dict[tuple[str, str], list[tuple[float, float]]]:
        rows = self.db.execute(
            "SELECT center, resort_id, forecast_cm, water_mm FROM (SELECT *, row_number() OVER "
            "(PARTITION BY center, resort_id ORDER BY ski_day DESC) AS n FROM vote_errors) e "
            "WHERE n <= %s ORDER BY ski_day",
            (CORRECTION_AFTER_DAYS,),
        )
        out: dict[tuple[str, str], list[tuple[float, float]]] = {}
        for r in rows:
            pair = (float(r["forecast_cm"]), float(r["water_mm"]))
            out.setdefault((r["center"], r["resort_id"]), []).append(pair)
        return out


def _fact(r: dict) -> Fact:
    return Fact(
        kind=r["kind"],
        source_key=r["source_key"],
        value=float(r["value"]),
        unit=r["unit"],
        source=r["source"],
        link=r["link"],
        source_time=r["source_time"],
        source_time_basis=r["source_time_basis"],
        read_at=r["last_read_at"],
        resort_id=r["resort_id"],
        station_id=r["station_id"],
        center=r["center"],
        model=r["model"],
        ski_day=r["ski_day"],
        detail=r["detail"],
    )
