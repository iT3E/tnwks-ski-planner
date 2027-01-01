"""One set of tests for the storage in memory and for PostgreSQL.

PostgreSQL runs in CI only: TEST_POSTGRES_URL names a throwaway server, and
each test drops its public schema.
"""

import os
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from unittest import mock

from fakes import MemoryStore, forecast_fact, station_fact

from ski_planner import facts, rules, skiday, units
from ski_planner.store import Drive, NewCall, PageRun, Person, ResortFacts, Vote

UTC = UTC
NOW = datetime(2026, 12, 30, 21, 37, tzinfo=UTC)
LATER = NOW + timedelta(hours=6)
OLD = NOW - timedelta(days=1)
DAY = date(2026, 12, 31)
KEY = "open_meteo:ecmwf_ifs"
FIRST = "00000000-0000-4000-8000-000000000001"
SECOND = "00000000-0000-4000-8000-000000000002"
URL = os.environ.get("TEST_POSTGRES_URL", "")


def fact(value, read_at=NOW, resort="white-pass", center="ecmwf"):
    return forecast_fact(resort, center, "ecmwf_ifs", DAY, value, NOW - timedelta(hours=9), read_at)


class Contract:
    """The tests. A subclass gives self.store with two people."""

    def people_of_the_test(self):
        return [Person(FIRST, 47.04, -122.90, 240), Person(SECOND, 46.60, -120.51, 180)]

    def read(self, slot, at, found=(), error=None, key=KEY):
        self.store.begin_run(slot, at)
        self.store.save_read(slot, key, at, found, error)
        self.store.finish_run(slot, at, {"api.open-meteo.com": 16})

    def test_facts_come_back_as_they_were(self):
        self.read("s1", NOW, [fact(5.9)])
        self.assertEqual(self.store.newest_facts("open_meteo:", OLD), [fact(5.9)])
        self.assertEqual(self.store.newest_facts("report:", OLD), [])
        self.assertEqual(self.store.last_read_at(KEY), NOW)
        self.assertIsNone(self.store.last_read_at("report:x"))

    def test_a_second_read_of_the_same_value_adds_no_row(self):
        self.read("s1", NOW, [fact(5.9)])
        self.read("s1", NOW + timedelta(minutes=5), [fact(5.9)])
        self.read("s2", LATER, [fact(5.9)])
        found = self.store.newest_facts("open_meteo:", OLD)
        self.assertEqual([f.read_at for f in found], [LATER])
        self.assertEqual(self.rows("facts"), 1)
        self.assertEqual(self.rows("source_reads"), 2)

    def test_a_new_value_takes_the_place_of_the_old_one(self):
        self.read("s1", NOW, [fact(5.9)])
        self.read("s2", LATER, [fact(7.0)])
        self.assertEqual([f.value for f in self.store.newest_facts(KEY, OLD)], [7.0])
        self.assertEqual(self.rows("facts"), 2)

    def test_a_failed_read_hides_the_old_values(self):
        self.read("s1", NOW, [fact(5.9)])
        self.read("s2", LATER, error="http_503")
        self.assertEqual(self.store.newest_facts(KEY, OLD), [])

    def test_a_read_that_is_too_old_does_not_count(self):
        self.read("s1", NOW, [fact(5.9)])
        self.assertEqual(len(self.store.newest_facts(KEY, NOW)), 1)
        self.assertEqual(self.store.newest_facts(KEY, NOW + timedelta(seconds=1)), [])

    def test_a_fact_with_no_source_time(self):
        f = facts.Fact(
            kind=facts.REPORT_NEW_24H,
            source_key="report:x",
            value=7.62,
            unit="cm",
            source="X",
            link="https://x.example/",
            source_time=None,
            source_time_basis=facts.NOT_GIVEN,
            read_at=NOW,
            resort_id="x",
            detail={"stated_value": 3, "stated_unit": "in"},
        )
        self.read("s1", NOW, [f], key="report:x")
        self.assertEqual(self.store.newest_facts("report:", OLD), [f])

    def test_a_value_is_not_rounded_on_the_way(self):
        """4.9532 cm is 2.0 in for the rule. As 4.95 cm it would be 1.9 in."""
        self.read("s1", NOW, [fact(4.9532)])
        (found,) = self.store.newest_facts(KEY, OLD)
        self.assertEqual((found.value, str(units.snow_in(found.value))), (4.9532, "2.0"))

    def test_each_basis_of_a_time(self):
        for n, basis in enumerate((facts.STATED, facts.ESTIMATED, facts.RUN_BEFORE)):
            f = replace(fact(5.0 + n), source_time_basis=basis)
            self.read(f"s{n}", NOW + timedelta(hours=n), [f])
            (found,) = self.store.newest_facts(KEY, OLD)
            self.assertEqual(found.source_time_basis, basis)

    def test_station_readings(self):
        found = [
            station_fact("692:WA:SNTL", NOW - timedelta(hours=n), 500 + n, NOW) for n in (1, 9)
        ]
        self.read("s1", NOW, found, key="snotel:692:WA:SNTL")
        got = self.store.station_readings(NOW - timedelta(hours=2))
        self.assertEqual(got, found[:1])

    def test_a_call_and_its_score_say_that_they_are_of_the_reference(self):
        for id, day_of_reference in (("a", False), ("b", True)):
            at = NOW + timedelta(hours=day_of_reference)
            new = replace(self.call(id, at), reference=day_of_reference)
            self.assertTrue(self.store.publish(new))
            old = self.store.call_before(DAY, at + timedelta(minutes=1))
            self.assertEqual((old.id, old.reference), (id, day_of_reference))

    def test_the_newest_complete_call_of_the_reference(self):
        """An incomplete run has no choices, and it does not hide the one before."""
        end = LATER + timedelta(hours=2)
        self.store.publish(replace(self.call("a", NOW), reference=True))
        self.store.publish(replace(self.call("b", LATER, 8.0), reference=True, choices={}))
        self.assertEqual(self.store.call_before(DAY, end).id, "b")
        self.assertEqual(self.store.call_before(DAY, end, NOW).id, "a")
        self.assertIsNone(self.store.call_before(DAY, end, NOW + timedelta(seconds=1)))
        self.assertIsNone(self.store.call_before(DAY, NOW, NOW - timedelta(hours=1)))
        self.store.publish(self.call("c", LATER + timedelta(hours=1), 7.0))  # of a person
        self.assertEqual(self.store.call_before(DAY, end, NOW).id, "a")

    def test_people_and_drives(self):
        self.assertEqual(self.store.people(), self.people_of_the_test())
        closed = ("chinook-pass",)

        def drive(resort, minutes, at=NOW):
            return Drive(
                FIRST, resort, DAY, 47.04, -122.9, "06:00", minutes, 9.5, closed, "Valhalla", at
            )

        self.store.save_drives([drive("a", 130), drive("b", rules.NO_ROUTE)])
        self.store.save_drives([drive("a", 135, LATER)])
        got = {d.resort_id: d for d in self.store.drives(DAY)}
        self.assertEqual(got["a"], drive("a", 135, LATER))
        self.assertEqual(got["b"].minutes, rules.NO_ROUTE)
        self.assertEqual(self.store.drives(date(2027, 1, 1)), [])
        self.assertEqual(self.rows("drives"), 2)

    def call(self, id, at, cm=9.0):
        f = fact(cm)
        self.read("s-" + id, at, [f])
        limits = {FIRST: 240, SECOND: 180}
        resorts = [
            rules.Resort("white-pass", {"ecmwf": units.snow_in(cm)}, {FIRST: 130, SECOND: 65}),
            rules.Resort("island", {}, {FIRST: rules.NO_ROUTE, SECOND: None}),
        ]
        call = rules.decide(resorts, limits)
        return NewCall(
            id=id,
            ski_day=DAY,
            window=skiday.window(DAY),
            decided_at=at,
            call=call,
            votes=(Vote("white-pass", "ecmwf", cm, 1.0, units.snow_in(cm), f.id),),
            resorts={
                r.id: ResortFacts("not_known", "not_known", "link_only", ("x",)) for r in resorts
            },
            drives={(p, r.id): m for r in resorts for p, m in r.drives.items()},
            limits=limits,
            choices={"rule": call.pick, "nbm": None},
        )

    def test_a_call_is_stored_one_time(self):
        new = self.call("c1", NOW)
        self.assertEqual(new.call.pick, "white-pass")
        self.assertTrue(self.store.publish(new))
        self.assertFalse(self.store.publish(new))
        self.assertEqual(self.rows("calls"), 1)
        old = self.store.call_before(DAY, LATER)
        self.assertEqual((old.id, old.choices), ("c1", {"rule": "white-pass", "nbm": None}))
        self.assertEqual(old.medians, {"white-pass": 3.5})
        self.assertEqual(old.raw_votes, {("ecmwf", "white-pass"): 9.0})

    def test_the_call_before_a_time_is_the_one_that_was_on_the_page(self):
        """First A, then B, then A again: the storage knows each change."""
        hours = [NOW + timedelta(hours=h) for h in range(4)]
        a, b = self.call("a", hours[0]), self.call("b", hours[1], 8.0)
        self.assertTrue(self.store.publish(a))
        self.assertTrue(self.store.publish(b))
        again = self.call("a", hours[2])
        self.assertTrue(self.store.publish(again))
        self.assertIsNone(self.store.call_before(DAY, hours[0]))
        self.assertEqual(self.store.call_before(DAY, hours[1]).id, "a")
        self.assertEqual(self.store.call_before(DAY, hours[2]).id, "b")
        self.assertEqual(self.store.call_before(DAY, hours[3]).id, "a")

    def test_scores_replace_the_scores_of_the_day(self):
        self.store.publish(self.call("c1", NOW))
        old = self.store.call_before(DAY, LATER)
        for water in (None, 10.0):
            found = rules.score(old.choices, {"white-pass": "s"}, {"s": water, "t": 20.0})
            self.store.save_scores(old, found, 2, LATER)
        self.assertEqual(self.rows("scores"), 2)

    def test_vote_errors_keep_the_last_30_days(self):
        for n in range(33):
            for _ in range(2):
                self.store.save_vote_errors(
                    DAY + timedelta(days=n), {("ecmwf", "white-pass"): (float(n), 10.0)}
                )
        pairs = self.store.vote_errors()["ecmwf", "white-pass"]
        self.assertEqual(len(pairs), 30)
        self.assertEqual((pairs[0], pairs[-1]), ((3.0, 10.0), (32.0, 10.0)))


class InMemory(Contract, unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore(self.people_of_the_test())

    def rows(self, table):
        names = {"source_reads": "reads", "drives": "the_drives"}
        return len(getattr(self.store, names.get(table, table)))


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class InPostgres(Contract, unittest.TestCase):
    def setUp(self):
        import psycopg

        from ski_planner.postgres import PostgresStore

        if "127.0.0.1" not in URL:
            self.fail("the tests drop a schema, so they run on 127.0.0.1 only")
        with psycopg.connect(URL, autocommit=True) as db:
            db.execute("DROP SCHEMA public CASCADE")
            db.execute("CREATE SCHEMA public")
        self.store = PostgresStore(URL)
        self.addCleanup(self.store.close)
        self.assertEqual(self.store.migrate(), [1, 2, 3, 4, 5, 6])
        for p in self.people_of_the_test():
            self.store.db.execute(
                "INSERT INTO people (id, area_lat, area_lon, limit_minutes) "
                "VALUES (%s, %s, %s, %s)",
                (p.id, p.lat, p.lon, p.limit_minutes),
            )

    def one(self, sql):
        return self.store.db.execute(sql).fetchone()

    def rows(self, table):
        return self.one(f"SELECT count(*) AS n FROM {table}")["n"]  # noqa: S608

    def test_migrate_two_times(self):
        self.assertEqual(self.store.migrate(), [])

    def test_the_page_reads_the_newest_whole_run(self):
        """The store of the test holds the lock of the collector the whole time."""
        from ski_planner import postgres

        runs = [f"2026-12-{d:02}T06:00:00Z" for d in range(1, 31)]
        self.assertIsNone(postgres.newest_page(URL, 1))
        for at in runs:
            for _ in range(2):
                self.store.save_page({"schema": 1, "run_at": at, "days": [0.1, None]})
        self.store.save_page({"schema": 2, "run_at": "2026-12-31T06:00:00Z"})
        found = postgres.newest_page(URL, 1)
        self.assertEqual(found, {"schema": 1, "run_at": runs[-1], "days": [0.1, None]})
        self.assertEqual(postgres.newest_page(URL, 1, runs[-2]), found)
        self.assertIsNone(postgres.newest_page(URL, 1, runs[-1]))
        # Every run stays, and one that is stored two times is one row.
        self.assertEqual(self.rows("page_results"), len(runs) + 1)

    def test_the_places_are_one_row_that_can_go(self):
        """The store of the test holds the lock of the collector the whole time."""
        from ski_planner import postgres

        def at(hour, *names):
            run = f"2026-12-31T{hour:02}:00:00Z"
            return {"schema": 1, "run_at": run, "places": [{"name": n} for n in names]}

        def text():
            return str(self.store.db.execute("SELECT * FROM page_places").fetchall())

        self.assertEqual(postgres.stored_places(URL, 1), {})
        self.store.save_places(at(6, "Old Place", "Other"))
        self.assertEqual(postgres.stored_places(URL, 1), at(6, "Old Place", "Other"))
        self.assertIsNone(postgres.stored_places(URL, 1, at(6)["run_at"]))
        self.store.save_places(at(9, "Other"))
        self.assertEqual(postgres.stored_places(URL, 1, at(6)["run_at"]), at(9, "Other"))
        self.assertEqual(self.rows("page_places"), 1)
        self.assertNotIn("Old Place", text())
        self.store.save_places(at(6, "Old Place"))  # an older file changes nothing
        self.assertEqual(postgres.stored_places(URL, 1), at(9, "Other"))
        self.assertEqual(postgres.stored_places(URL, 2), {})  # never half of a new form
        self.store.save_page({"schema": 1, "run_at": at(9)["run_at"]})
        for _ in range(2):
            self.store.remove_places()
            self.assertEqual(postgres.stored_places(URL, 1, at(9)["run_at"]), {})
        self.assertEqual((self.rows("page_places"), self.rows("page_results")), (0, 1))

    def test_the_reference_starts_are_off_while_a_person_exists(self):
        """In both directions. setUp has added two people after the migration."""
        reference = [
            Person("5e0b7c1a-93d4-4f6e-8a21-0c4d5f3b0001", 47.04, -122.90, 240, True),
            Person("5e0b7c1a-93d4-4f6e-8a21-0c4d5f3b0002", 46.60, -120.51, 240, True),
        ]
        run = self.store.db.execute
        self.assertEqual(self.store.people(), self.people_of_the_test())
        run("UPDATE people SET active = false WHERE id = %s", (FIRST,))
        self.assertEqual(self.store.people(), self.people_of_the_test()[1:])
        run("UPDATE people SET active = false WHERE NOT reference")
        self.assertEqual(self.store.people(), reference)
        run("DELETE FROM people WHERE NOT reference")
        self.assertEqual(self.store.people(), reference)
        run("INSERT INTO people (area_lat, area_lon, limit_minutes) VALUES (47.04, -122.90, 60)")
        self.assertEqual(
            [(p.limit_minutes, p.reference) for p in self.store.people()], [(60, False)]
        )
        run("DELETE FROM people")
        self.assertEqual(self.store.people(), [])

    def test_the_release_of_before_sees_no_reference_start(self):
        """The query of 0.21.0 as it is, for a way back with no step by hand."""
        before = "SELECT id, area_lat, area_lon, limit_minutes FROM people WHERE active ORDER BY id"
        ids = [str(r["id"]) for r in self.store.db.execute(before)]
        self.assertEqual(ids, [FIRST, SECOND])
        self.store.db.execute("DELETE FROM people WHERE NOT reference")
        self.assertEqual(self.store.db.execute(before).fetchall(), [])
        self.assertEqual(len(self.store.people()), 2)

    def test_a_publication_has_the_time_of_the_write(self):
        self.store.publish(self.call("a", NOW))
        row = self.one(
            "SELECT published_at, stored_at BETWEEN now() - interval '1 minute' AND "
            "clock_timestamp() AS fresh FROM call_publications"
        )
        self.assertEqual((row["published_at"], row["fresh"]), (NOW, True))

    def test_the_view_of_the_page_never_has_a_reference_call(self):
        self.store.publish(self.call("a", NOW))
        self.assertEqual(self.one("SELECT id FROM current_calls")["id"], "a")
        self.store.publish(replace(self.call("b", LATER, 8.0), reference=True))
        # Not the reference call, and not the old one in its place.
        self.assertEqual(self.rows("current_calls"), 0)
        self.assertEqual(self.one("SELECT count(*) AS n FROM calls WHERE reference")["n"], 1)

    def test_the_summary_keeps_the_reference_apart(self):
        for id, day, reference, ratio in (("a", 30, False, 0.2), ("b", 31, True, 0.8)):
            new = replace(self.call(id, NOW), ski_day=date(2026, 12, day), reference=reference)
            self.store.publish(new)
            old = self.store.call_before(new.ski_day, LATER)
            score = rules.Score(
                "rule", rules.SCORED, "white-pass", "692:WA:SNTL", 10 * ratio, 10.0, ratio, True
            )
            self.store.save_scores(old, [score], 13, LATER)
        rows = self.store.db.execute(
            "SELECT reference, days_scored, average_ratio, average_on_pick_days "
            "FROM score_summary WHERE picker = 'rule' ORDER BY reference"
        ).fetchall()
        self.assertEqual(
            [tuple(r.values()) for r in rows],
            [(False, 1, D("0.2000"), D("0.2000")), (True, 1, D("0.8000"), D("0.8000"))],
        )
        # A score of the group on the same day takes the place of the reference one.
        self.store.publish(replace(self.call("c", LATER, 8.0), ski_day=date(2026, 12, 31)))
        old = self.store.call_before(date(2026, 12, 31), LATER + timedelta(hours=1))
        self.store.save_scores(old, [replace(score, ratio=0.4)], 13, LATER)
        self.assertEqual(self.one("SELECT count(*) AS n FROM scores WHERE reference")["n"], 0)

    def test_a_database_with_data_of_before_gets_the_reference_starts(self):
        from ski_planner import postgres

        run = self.store.db.execute
        run("DROP SCHEMA public CASCADE")
        run("CREATE SCHEMA public")
        before = [m for m in postgres.migrations() if m[0] < 4]
        with mock.patch.object(postgres, "migrations", lambda: before):
            self.assertEqual(self.store.migrate(), [1, 2, 3])
        run("INSERT INTO people (area_lat, area_lon, limit_minutes) VALUES (47.04, -122.90, 60)")
        run(
            "INSERT INTO calls (id, ski_day, window_start, window_end, rules_version, outcome, "
            "decided_at) VALUES ('old', '2026-12-31', now(), now(), '2', 'no_people', now())"
        )
        run(
            "INSERT INTO call_publications (ski_day, call_id, published_at) "
            "VALUES ('2026-12-31', 'old', now())"
        )
        self.assertEqual(self.store.migrate(), [4, 5, 6])
        self.assertEqual([p.reference for p in self.store.people()], [False])
        row = self.one("SELECT id, reference FROM current_calls")
        self.assertEqual((row["id"], row["reference"]), ("old", False))
        self.assertIsNone(self.one("SELECT stored_at FROM call_publications")["stored_at"])

    def the_schema(self):
        """Each column, each rule of a table, and the text of each view."""
        ask = self.store.db.execute
        columns = ask(
            "SELECT table_name, column_name, ordinal_position, data_type, is_nullable, "
            "column_default FROM information_schema.columns WHERE table_schema = 'public' "
            "ORDER BY table_name, ordinal_position"
        ).fetchall()
        rules = ask(
            "SELECT conrelid::regclass::text AS at, conname, pg_get_constraintdef(oid) AS rule "
            "FROM pg_constraint WHERE connamespace = 'public'::regnamespace "
            "ORDER BY at, conname"
        ).fetchall()
        views = ask(
            "SELECT viewname, definition FROM pg_views WHERE schemaname = 'public' "
            "ORDER BY viewname"
        ).fetchall()
        return columns, rules, views

    def test_migration_5_after_migration_6(self):
        """The live database has number 6 already. Number 5 comes later, and changes no
        table, view or row of the others."""
        from ski_planner import postgres

        in_order = self.the_schema()
        run = self.store.db.execute
        run("DROP SCHEMA public CASCADE")
        run("CREATE SCHEMA public")
        live = [m for m in postgres.migrations() if m[0] != 5]
        with mock.patch.object(postgres, "migrations", lambda: live):
            self.assertEqual(self.store.migrate(), [1, 2, 3, 4, 6])
        run("INSERT INTO people (area_lat, area_lon, limit_minutes) VALUES (47.04, -122.90, 60)")
        run(
            "INSERT INTO calls (id, ski_day, window_start, window_end, rules_version, outcome, "
            "decided_at) VALUES ('old', '2026-12-31', now(), now(), '2', 'no_people', now())"
        )
        self.store.save_page({"run_at": NOW.isoformat(), "schema": 1})
        before = self.the_schema()
        pages = run("SELECT * FROM page_results").fetchall()
        self.assertTrue(pages)

        self.assertEqual(self.store.migrate(), [5])

        self.assertEqual(self.store.migrate(), [])
        after = self.the_schema()
        self.assertEqual(after, in_order)
        others = [[x for x in part if x.get("table_name") != "forecast_copy"] for part in after]
        others[1] = [x for x in others[1] if x["at"] != "forecast_copy"]
        self.assertEqual(others, list(before))
        self.assertEqual(run("SELECT * FROM page_results").fetchall(), pages)
        self.assertEqual((self.rows("people"), self.rows("calls")), (1, 1))
        self.assertEqual(self.rows("forecast_copy"), 0)

    def test_the_runs_of_before_get_their_mark_from_the_read_of_the_sources(self):
        """The run whose migration failed stored its page and read nothing."""
        from ski_planner import postgres

        run = self.store.db.execute
        run("DROP SCHEMA public CASCADE")
        run("CREATE SCHEMA public")
        before = [m for m in postgres.migrations() if m[0] < 6]
        with mock.patch.object(postgres, "migrations", lambda: before):
            self.store.migrate()
        good, stopped, failed = (NOW + timedelta(hours=6 * n) for n in range(3))
        for at in (good, stopped, failed):
            self.store.save_page({"run_at": at.isoformat(), "schema": 1})
        for at in (good, stopped):
            self.store.begin_run(at.isoformat(), at.replace(microsecond=250000))
        self.store.finish_run(good.isoformat(), good, {})
        self.assertEqual(self.store.migrate(), [6])
        marks = {
            at: self.store.page_run_before(at + timedelta(seconds=1)).calls_stored
            for at in (good, stopped, failed)
        }
        self.assertEqual(marks, {good: True, stopped: False, failed: False})

    def test_the_view_shows_the_newest_call(self):
        self.store.publish(self.call("a", NOW))
        self.store.publish(self.call("b", LATER, 8.0))
        row = self.one("SELECT * FROM current_calls")
        self.assertEqual((row["id"], row["pick"], row["ski_day"]), ("b", "white-pass", DAY))
        self.assertEqual(self.rows("current_calls"), 1)

    def test_what_a_call_keeps(self):
        self.store.publish(self.call("a", NOW))
        vote = self.one("SELECT * FROM call_votes")
        self.assertEqual((vote["counts"], vote["backs"], vote["snow_in"]), (True, True, D("3.5")))
        states = self.store.db.execute(
            "SELECT resort_id, state, minutes FROM call_drives ORDER BY resort_id, person_id"
        ).fetchall()
        self.assertEqual(
            [tuple(r.values()) for r in states],
            [
                ("island", "over_the_limit", None),
                ("island", "not_known", None),
                ("white-pass", "in_the_limit", 130),
                ("white-pass", "in_the_limit", 65),
            ],
        )

    def test_an_area_has_two_decimals(self):
        """A person has an area and never an address."""
        self.store.db.execute(
            "INSERT INTO people (area_lat, area_lon, limit_minutes) "
            "VALUES (47.0412345, -122.9012345, 60)"
        )
        row = self.one("SELECT area_lat, area_lon FROM people WHERE limit_minutes = 60")
        self.assertEqual((row["area_lat"], row["area_lon"]), (D("47.04"), D("-122.90")))

    def test_a_person_who_leaves_takes_the_drives_along(self):
        self.store.publish(self.call("a", NOW))
        self.store.db.execute("DELETE FROM people WHERE id = %s", (FIRST,))
        self.assertEqual(self.one("SELECT count(*) AS n FROM call_drives")["n"], 2)

    def test_a_lower_number_can_come_later(self):
        """Number 5 is kept for a change that comes after 6."""
        from ski_planner import postgres

        later = sorted([*postgres.migrations(), (5, "CREATE TABLE of_number_5 (n integer)")])
        with mock.patch.object(postgres, "migrations", lambda: later):
            self.assertEqual(self.store.migrate(), [5])
            self.assertEqual(self.store.migrate(), [])
        self.assertEqual(self.one("SELECT count(*) AS n FROM of_number_5")["n"], 0)
        self.one("SELECT count(days_no_new_water) AS n FROM score_summary")

    def test_after_a_failed_migration_the_page_can_be_stored(self):
        import psycopg

        from ski_planner import postgres

        bad = [*postgres.migrations(), (99, "CREATE TABLE half (n integer); SELECT no_such_thing")]
        with (
            mock.patch.object(postgres, "migrations", lambda: bad),
            self.assertRaises(psycopg.Error),
        ):
            self.store.migrate()
        self.assertIsNone(self.one("SELECT to_regclass('half') AS t")["t"])
        self.store.save_page({"run_at": NOW.isoformat(), "schema": 1})
        self.assertEqual(self.one("SELECT count(*) AS n FROM page_results")["n"], 1)

    def test_the_summary_counts_each_day(self):
        """A day with no data at the station of the pick, and one with no new water."""
        water = {
            DAY: {"s": None, "t": 20.0},
            date(2027, 1, 1): {"s": 0.0, "t": 0.0},
            date(2027, 1, 2): {"s": 5.0, "t": 20.0},
        }
        for day, measured in water.items():
            self.store.publish(replace(self.call(f"d{day}", NOW), ski_day=day))
            old = self.store.call_before(day, LATER)
            found = rules.score(old.choices, {"white-pass": "s"}, measured)
            self.store.save_scores(old, found, 2, LATER)
        row = self.one("SELECT * FROM score_summary WHERE picker = 'rule'")
        self.assertEqual(
            (row["days_scored"], row["days_no_station_data"], row["days_no_new_water"]), (1, 1, 1)
        )
        rows = self.store.db.execute("SELECT * FROM score_summary").fetchall()
        for row in rows:
            days = [row[k] for k in row if k.startswith("days_") and k != "days_no_pick_much_water"]
            self.assertEqual(sum(days), 3, row["picker"])

    def test_a_day_with_results_that_were_too_old_is_counted(self):
        self.store.publish(self.call("a", NOW))
        old = self.store.call_before(DAY, LATER)
        both = {
            rules.SCORE_TOO_OLD: "days_results_too_old",
            rules.SCORE_CALLS_MISSING: "days_calls_missing",
        }
        for status, column in both.items():
            self.store.save_scores(old, [rules.Score(p, status) for p in old.choices], 0, LATER)
            row = self.one("SELECT * FROM score_summary WHERE picker = 'rule'")
            days = {k: n for k, n in row.items() if k.startswith("days_") and n}
            self.assertEqual(days, {column: 1})
            self.assertIsNone(row["average_ratio"])

    def test_the_time_of_the_page_before_a_time(self):
        self.assertIsNone(self.store.page_run_before(LATER))
        for at in (NOW, NOW + timedelta(hours=1)):
            self.store.save_page({"run_at": at.isoformat(), "schema": 1})
        self.store.calls_are_stored(NOW.replace(microsecond=5))
        self.assertEqual(self.store.page_run_before(NOW + timedelta(minutes=1)), PageRun(NOW, True))
        later = NOW + timedelta(hours=1)
        self.assertEqual(
            self.store.page_run_before(later + timedelta(minutes=1)), PageRun(later, False)
        )
        self.assertIsNone(self.store.page_run_before(NOW))

    def test_the_summary_of_the_score(self):
        self.store.publish(self.call("a", NOW))
        old = self.store.call_before(DAY, LATER)
        found = rules.score(old.choices, {"white-pass": "s"}, {"s": 5.0, "t": 20.0})
        self.store.save_scores(old, found, 2, LATER)
        row = self.one("SELECT * FROM score_summary WHERE picker = 'rule'")
        self.assertEqual((row["days_scored"], row["average_on_pick_days"]), (1, D("0.2500")))
        row = self.one("SELECT * FROM score_summary WHERE picker = 'nbm'")
        self.assertEqual((row["days_no_pick"], row["days_no_pick_much_water"]), (1, 1))

    def test_the_summary_keeps_the_versions_of_the_rules_apart(self):
        days = {"1": (DAY, 20.0), "2": (date(2027, 1, 1), 5.0)}
        for version, (day, water) in days.items():
            new = replace(self.call("v" + version, NOW), ski_day=day, rules_version=version)
            self.store.publish(new)
            old = self.store.call_before(day, LATER)
            found = rules.score(old.choices, {"white-pass": "s"}, {"s": water, "t": 20.0})
            self.store.save_scores(old, found, 2, LATER)
        rows = self.store.db.execute(
            "SELECT rules_version, days_scored, average_ratio, average_on_pick_days "
            "FROM score_summary WHERE picker = 'rule' ORDER BY rules_version"
        ).fetchall()
        one, quarter = D("1.0000"), D("0.2500")
        self.assertEqual(
            [tuple(r.values()) for r in rows], [("1", 1, one, one), ("2", 1, quarter, quarter)]
        )


if __name__ == "__main__":
    unittest.main()
