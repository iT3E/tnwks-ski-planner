"""The table of the zones and bands of each place (place_zones.py). All places, areas and zones are
made up. The same tests run on a stand-in and on the real database."""

import ast
import contextlib
import json
import os
import unittest
from pathlib import Path
from unittest import mock

import backcountry_sample as make
import test_place_join as join
import test_zone_join as sample
from backcountry_sample import DAY, NOW, ON

from ski_planner import elevation_file, place_join, place_weather, place_zones, zone_join
from ski_planner.backcountry import place as rules
from ski_planner.backcountry import view, words
from ski_planner.backcountry.view import Inputs, Settings
from ski_planner.places import NOT_KNOWN

URL = os.environ.get("TEST_POSTGRES_URL", "")
OFF = (Settings(), Settings(avalanche_data=True), Settings(terrain_class=True))
CENTER = "sample-center"


class Table:
    """What place_zones asks of one connection, and no more."""

    def __init__(self):
        self.rows, self.exists = {}, True
        self.outlines = None  # the hash in the copy of the forecast

    def execute(self, sql, values=()):
        found = []
        if "to_regclass" in sql:
            found = [{"found": self.exists}]
        elif not self.exists:
            raise LookupError("no table")
        elif sql.startswith("INSERT"):
            row = dict(zip(place_zones.COLUMNS, values, strict=True))
            if not row["place_id"]:
                raise ValueError("null value")
            if row["place_id"] in self.rows:
                raise ValueError("duplicate key")
            row |= {k: json.loads(row[k]) for k in ("touches", "faults", "versions")}
            self.rows[row["place_id"]] = row
        elif "FROM forecast_copy" in sql:
            found = [{"outlines": self.outlines}]
        elif sql.startswith("DELETE"):
            keep = set(self.rows) - set(values[0]) if "= ANY" in sql else ()
            self.rows = {k: v for k, v in self.rows.items() if k in keep}
        else:
            found = list(self.rows.values())
        return mock.Mock(fetchall=lambda: found, fetchone=lambda: found[0])

    @contextlib.contextmanager
    def transaction(self):
        before = dict(self.rows)
        try:
            yield
        except BaseException:
            self.rows = before
            raise


def one(place):
    """The place in the file of the collector, as the page reads it."""
    return json.loads(json.dumps(place_weather.as_listed(place)))


PLACES = [
    join.place("p1", "r1"),
    join.place("p2", "r2"),
    join.place("p3", "r3", center=None, forecast=NOT_KNOWN),
]
AREAS = {
    "r1": join.drawn(sources_read={join.PAGE: True}),
    "r3": join.drawn(of="p3"),
}


class Case(unittest.TestCase):
    def setUp(self):
        self.db = self.open()
        centers = dict.fromkeys([CENTER])
        for thing in (
            mock.patch.object(zone_join, "NEAR", sample.CLOSE),
            mock.patch.object(place_join, "AVALANCHE_CENTERS", centers),
            mock.patch.object(place_zones, "AVALANCHE_CENTERS", centers),
        ):
            thing.start()
            self.addCleanup(thing.stop)

    def open(self):
        return Table()

    def rows(self):
        found = self.db.execute(place_zones._SELECT).fetchall()
        return {r["place_id"]: r for r in found}

    def store(self, places=PLACES, areas=AREAS, setting=ON, **more):
        rows = place_zones.rows_of(join.inputs(places, areas, **more))
        place_zones.store(setting, self.db, rows)


class Contract:
    def test_each_place_has_a_row(self):
        self.store()
        rows = self.rows()
        states = {k: (r["state"], r["sources_not_read"]) for k, r in rows.items()}
        self.assertEqual(
            states, {"p1": ("known", 0), "p2": ("incomplete", None), "p3": ("not_known", 0)}
        )
        touch = {"zone": "a", "band": "below_treeline", "centers": [CENTER]}
        self.assertEqual([rows[k]["touches"] for k in ("p1", "p2", "p3")], [[touch], [], []])
        self.assertEqual(rows["p2"]["faults"], {"place": [], "routes": {"r2": "area_missing"}})
        wrong = ["center_touched_and_the_list_says_not_known"]
        self.assertEqual(rows["p3"]["faults"], {"place": wrong, "routes": {}})

    def test_the_page_gets_what_the_join_said(self):
        self.store()
        rows = self.rows()
        p1, p2, p3 = (place_zones.place_of(one(p), rows[p.id]) for p in PLACES)
        self.assertTrue(rules.is_proven(p1))
        self.assertEqual(
            [(t.zone, t.band, t.centers) for t in p1.touches], [("a", "below_treeline", (CENTER,))]
        )
        self.assertTrue(rules.is_incomplete(p2))
        self.assertEqual((rules.is_proven(p3), rules.is_incomplete(p3)), (False, False))
        self.assertEqual([p.link for p in (p1, p2, p3)], ["https://example.invalid/"] * 2 + [None])

    def test_a_new_answer_changes_no_other_row(self):
        self.store()
        before = self.rows()
        self.store(PLACES[1:2], {"r2": join.drawn(of="p2")})
        after = self.rows()
        self.assertEqual((before["p2"]["state"], after["p2"]["state"]), ("incomplete", "known"))
        self.assertEqual({**after, "p2": None}, {**before, "p2": None})

    def test_a_run_that_breaks_off_changes_nothing(self):
        self.store()
        before = self.rows()
        made = place_zones.rows_of(join.inputs(PLACES, AREAS))
        for bad in (None, ""):
            broken = [
                {**made[0], "state": "not_known", "touches": []},
                {**made[1], "place_id": bad},
            ]
            broken[1]["state"] = "odd" if bad == "" else "incomplete"
            with (
                mock.patch.object(place_zones, "rows_of", return_value=broken),
                self.assertRaises(Exception),  # noqa: B017  each database has its own error
            ):
                self.store()
            self.assertEqual(self.rows(), before)

    def test_a_row_from_before_a_new_number(self):
        """A later release puts one number more into the versions. The row is old then, also when
        the new number has no value yet, and the join gets to run."""
        self.store()
        rows = self.rows()
        want = {
            k: {"listed": r["listed"]} | {x: r["versions"][x] for x in ("areas", "outlines")}
            for k, r in rows.items()
        }
        self.assertEqual(place_zones.old_ones(self.db, want), [])
        now = place_zones._numbers_now()
        for value in (1, None):
            with mock.patch.object(place_zones, "_numbers_now", return_value=now | {"new": value}):
                self.assertEqual(place_zones.old_ones(self.db, want), list(want))
                p1 = one(PLACES[0])
                old, none = (place_zones.place_of(p1, row) for row in (rows["p1"], None))
                self.assertEqual(old, none)

    def test_a_place_that_is_two_times_in_the_list(self):
        self.store([PLACES[0], PLACES[0]])
        self.assertEqual({k: r["state"] for k, r in self.rows().items()}, {"p1": "not_known"})

    def test_switched_off_each_name_goes(self):
        for setting in OFF:
            self.store()
            nobody = mock.Mock(side_effect=AssertionError)
            place_zones.tidy(setting, self.db, nobody)
            self.assertEqual(self.rows(), {})
            self.store()
            self.store(setting=setting)  # also when somebody still calls the join
            self.assertEqual(self.rows(), {})

    def wanted(self, rows):
        """What the rows rest on, as if the files of now said the same."""
        names = ("areas", "elevation", "outlines")
        return {
            k: {"listed": r["listed"], **{name: r["versions"][name] for name in names}}
            for k, r in rows.items()
        }

    def test_a_place_that_left_the_list(self):
        self.store()
        now = self.wanted(self.rows())
        for ids, left in (
            (["p2", "p9"], {"p2"}),
            (None, {"p1", "p2", "p3"}),  # nobody can read the list
            (["p1", "p2", "p3"], {"p1", "p2", "p3"}),
            ([], set()),
        ):
            self.store()
            want = None if ids is None else {k: now.get(k, now["p1"]) for k in ids}
            place_zones.tidy(ON, self.db, lambda want=want: want)
            self.assertEqual(set(self.rows()), left, ids)

    def test_the_answer_of_an_other_ground_goes_at_once(self):
        """Before there is a new one. The answers of the other places stay."""
        self.store()
        now = self.wanted(self.rows())
        self.assertEqual(place_zones.old_ones(self.db, now), [])
        for name in ("listed", "areas", "elevation", "outlines"):
            want = {**now, "p1": {**now["p1"], name: ["9" * 64]}}
            self.store()
            self.assertEqual(place_zones.old_ones(self.db, want), ["p1"], name)
            place_zones.tidy(ON, self.db, lambda want=want: want)
            self.assertEqual(set(self.rows()), {"p2", "p3"}, name)
        self.assertEqual(place_zones.old_ones(self.db, now), ["p1"])
        with mock.patch.object(place_join, "RULE", 99):
            self.assertEqual(place_zones.old_ones(self.db, now), ["p1", "p2", "p3"])

    def test_what_the_page_may_use(self):
        self.store()
        rows, files = self.rows(), self.wanted(self.rows())
        for want in files.values():
            del want["listed"], want["outlines"]  # the page looks at these two in an other way
        good = join.THREE
        self.assertEqual(place_zones.of_these_inputs(rows, good, files), rows)
        for outlines in ("9" * 64, None, ""):
            self.assertEqual(place_zones.of_these_inputs(rows, outlines, files), {})
        for name in ("areas", "elevation"):
            for odd in ("9" * 64, None, ["9" * 64]):
                new = {**files, "p1": {**files["p1"], name: odd}}
                found = place_zones.of_these_inputs(rows, good, new)
                self.assertEqual(set(found), {"p2", "p3"}, (name, odd))
        for odd in (None, [], "x", {}):
            new = {**rows, "p1": {**rows["p1"], "versions": odd}}
            self.assertEqual(set(place_zones.of_these_inputs(new, good, files)), {"p2", "p3"})
        del files["p1"]  # the files know nothing of it
        self.assertEqual(set(place_zones.of_these_inputs(rows, good, files)), {"p2", "p3"})

    def test_a_hash_that_nobody_knows_fits_to_nothing(self):
        row = {"versions": {"outlines": None, "areas": None, "elevation": []}}
        self.assertFalse(place_zones.fits(row, {"areas": None}))
        wanted = {"p1": {"elevation": []}}
        self.assertEqual(place_zones.of_these_inputs({"p1": row}, None, wanted), {})

    def test_a_map_that_has_changed_stores_nothing(self):
        self.store()
        before = self.rows()
        rows = [{**row, "place_id": "new-" + row["place_id"]} for row in before.values()]
        with self.assertRaises(place_zones.OldError):
            place_zones.store(ON, self.db, rows, lambda: False)
        self.assertEqual(self.rows(), before)

    def test_the_log_has_numbers_only(self):
        with self.assertLogs("ski_planner.place_zones", "INFO") as log:
            self.store()
        (line,) = log.output
        self.assertIn("new answers: {'incomplete': 1, 'known': 1, 'not_known': 1}", line)
        for word in ("p1", "r2", CENTER, "below", "area_missing"):
            self.assertNotIn(word, line)


class OnAStandIn(Contract, Case):
    def test_with_no_table_there_is_nothing_to_delete(self):
        self.db.exists = False
        for setting in (ON, *OFF):
            place_zones.tidy(setting, self.db, dict)

    def test_off_reads_nothing(self):
        with mock.patch("ski_planner.forecast_loop.connect", side_effect=AssertionError):
            for setting in OFF:
                self.assertEqual(place_zones.read(setting, "postgresql://x"), {})

    def test_it_reads_the_rows_by_their_place(self):
        self.store()
        opened = contextlib.nullcontext(self.db)
        with mock.patch("ski_planner.forecast_loop.connect", return_value=opened) as connect:
            self.assertEqual(place_zones.read(ON, "postgresql://x"), self.rows())
            connect.assert_called_once_with("postgresql://x", read_only=True)
            self.db.exists = False
            self.assertEqual(place_zones.read(ON, "postgresql://x"), {})


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class InPostgres(Contract, Case):
    def open(self):
        from ski_planner import forecast_loop, postgres

        if "127.0.0.1" not in URL:
            self.fail("the tests drop a schema, so they run on 127.0.0.1 only")
        db = forecast_loop.connect(URL)
        self.addCleanup(db.close)
        db.execute("DROP SCHEMA public CASCADE")
        db.execute("CREATE SCHEMA public")
        self.assertFalse(place_zones.has_table(db))
        self.assertEqual(place_zones.read(ON, URL), {})
        place_zones.tidy(ON, db, dict)
        with postgres.PostgresStore(URL) as store:
            store.migrate()
        return db

    def test_it_reads_the_rows_by_their_place(self):
        self.store()
        rows = place_zones.read(ON, URL)
        self.assertEqual(rows, self.rows())
        self.assertTrue(place_zones.place_of(one(PLACES[0]), rows["p1"]).bands_proven)

    def test_the_table_refuses_a_row_that_says_two_things(self):
        import psycopg

        made = {r["place_id"]: r for r in place_zones.rows_of(join.inputs(PLACES, AREAS))}
        for name, change in (
            ("p1", {"touches": []}),
            ("p1", {"sources_not_read": None}),
            ("p2", {"touches": made["p1"]["touches"]}),
            ("p2", {"sources_not_read": -1}),
            ("p2", {"state": "odd"}),
        ):
            rows = [{**made[name], **change}]
            with (
                mock.patch.object(place_zones, "rows_of", return_value=rows),
                self.assertRaises(psycopg.errors.CheckViolation),
            ):
                self.store()


class AnOldOrOddAnswer(Case):
    """Then the place is not proven, and it is not incomplete: a High stops the call for all."""

    def setUp(self):
        super().setUp()
        self.store()
        self.row = self.rows()

    def assert_nothing(self, place, row, msg=None):
        found = place_zones.place_of(place, row)
        plain = place_zones.place_of(place, None)
        self.assertEqual(found, plain, msg)
        self.assertEqual((plain.touches, plain.bands_proven, plain.incomplete), ((), False, False))
        self.assertIsNone(plain.sources_not_read)

    def test_no_row(self):
        for place in PLACES:
            self.assert_nothing(one(place), None)

    def test_an_other_form_of_the_place(self):
        for place in PLACES[:2]:
            good, row = one(place), self.row[place.id]
            self.assertNotEqual(place_zones.place_of(good, row), place_zones.place_of(good, None))
            for name in place_weather.LISTED[1:]:
                new = {
                    "routes": [{**good["routes"][0], "sources": []}],
                    "avalanche_center": {"name": "Made up", "url": "https://example.invalid/2"},
                }.get(name, "other")
                self.assert_nothing({**good, name: new}, row, name)

    def test_a_field_that_says_nothing_of_the_ground(self):
        """A new climb or an other word must not stop the call for all places."""
        names = {"climb", "climb_measured_ft", "climb_published_ft"}
        names |= {"miles_up", "terrain_class", "good_for"}
        self.assertEqual(place_zones.NOT_THE_GROUND, names)
        good, row = one(PLACES[0]), self.row["p1"]
        self.assertTrue(place_zones.place_of(good, row).bands_proven)
        for name in names:
            for value in (None, 1, "other", {"ft": 2950, "from": "measured"}):
                new = {**good, "routes": [{**good["routes"][0], name: value}]}
                self.assertTrue(place_zones.place_of(new, row).bands_proven, name)
                self.assertEqual(place_zones.form_of(new), row["listed"], name)
        for value in (None, "other"):  # the area of a place is only its group on the page
            self.assertEqual(place_zones.form_of({**good, "area": value}), row["listed"])

    def test_each_other_field_of_a_route(self):
        """Also one that is new, and one that is gone."""
        good, row = one(PLACES[0]), self.row["p1"]
        (way,) = good["routes"]
        for name in {*way, "new_field"} - place_zones.NOT_THE_GROUND:
            new = {**good, "routes": [{**way, name: "other"}]}
            self.assertNotEqual(place_zones.form_of(new), row["listed"], name)
        for name in set(way) - place_zones.NOT_THE_GROUND:
            new = {**good, "routes": [{k: x for k, x in way.items() if k != name}]}
            self.assertNotEqual(place_zones.form_of(new), row["listed"], name)
        self.assert_nothing({**good, "routes": [{**way, "new_field": "other"}]}, row)

    def test_an_other_rule_or_number(self):
        for module, name, value in (
            (zone_join, "NEAR", zone_join.Near(3000.0)),
            (zone_join, "NEAR", None),
            (elevation_file, "LIMIT_M", 2.0),
            (elevation_file, "SHIFT_CELLS", 9),
            (elevation_file, "LEAST_POINTS", 9),
            (place_join, "RULE", place_join.RULE + 1),
            (place_zones, "AVALANCHE_CENTERS", dict.fromkeys([CENTER, "other-center"])),
        ):
            with mock.patch.object(module, name, value):
                for place in PLACES[:2]:
                    self.assert_nothing(one(place), self.row[place.id], name)

    def test_an_odd_row(self):
        p1, row = one(PLACES[0]), self.row["p1"]
        touch = row["touches"][0]
        for change in (
            {"state": "not_known"},
            {"state": "incomplete"},
            {"state": "KNOWN"},
            {"touches": []},
            {"touches": None},
            {"touches": [{**touch, "band": "all"}]},
            {"touches": [{**touch, "centers": []}]},
            {"touches": [{**touch, "zone": ""}]},
            {"touches": [{**touch, "zone": 7}]},
            {"touches": [touch, {"zone": "a"}]},
            {"sources_not_read": None},
            {"sources_not_read": -1},
            {"sources_not_read": True},
            {"versions": {}},
            {"versions": None},
            {"listed": None},
        ):
            self.assert_nothing(p1, {**row, **change}, change)
        for name in row:
            if name not in ("place_id", "faults"):
                self.assert_nothing(p1, {k: v for k, v in row.items() if k != name}, name)

    def test_the_file_of_the_collector_has_the_same_fields(self):
        for place in PLACES:
            made = place_weather._place(place, (), {}, NOW)
            self.assertEqual(
                {k: made[k] for k in place_weather.LISTED}, place_weather.as_listed(place)
            )


class TheRules(Case):
    """From the row to the answer: one place is known, one is incomplete."""

    def ranks(self, rows, places=PLACES[:2]):
        made = [place_zones.place_of(one(p), rows.get(p.id)) for p in places]
        band = "below_treeline"
        levels = [make.level("a", 1, band), make.level("zone-far", 4, band)]
        land, votes = ({p.id: f() for p in places} for f in (make.ground, make.votes))
        found = view.view(ON, made, lambda: Inputs(levels, land, votes), DAY, NOW)
        self.assertEqual(found["failed_checks"], [])
        return {p["id"]: p["rank"] for p in found["places"]}, found["call"]["text"]

    def test_the_incomplete_one_takes_no_rank(self):
        self.store()
        self.assertEqual(self.ranks(self.rows()), ({"p1": 1, "p2": None}, words.RANKED))

    def test_one_that_is_not_known_takes_each(self):
        self.store()
        nobody = {"p1": None, "p2": None}
        self.assertEqual(self.ranks({}), (nobody, words.NO_CALL_TODAY))
        rows = self.rows()
        self.assertEqual(self.ranks({"p1": rows["p1"]}), (nobody, words.NO_CALL_TODAY))
        self.assertEqual(self.ranks({"p2": rows["p2"]}), (nobody, words.NO_CALL_TODAY))
        self.assertEqual(self.ranks(rows, PLACES)[1], words.NO_CALL_TODAY)


class ItIsOff(unittest.TestCase):
    def test_who_fills_the_table(self):
        """The process makes the rows, its caller stores them, and nobody else does."""
        may = {"zone_run.py": "place_zones.rows_of", "zone_caller.py": "place_zones.store"}
        folder = Path(place_zones.__file__).parent
        for path in sorted(folder.rglob("*.py")):
            text = path.read_text()
            if path.name == "place_zones.py":
                continue
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                    used = f"{node.value.id}.{node.attr}"
                    if used in {"place_zones.store", "place_zones.rows_of"}:
                        self.assertEqual(used, may.get(path.name), path.name)
                elif isinstance(node, ast.ImportFrom) and "place_zones" in (node.module or ""):
                    self.fail(path.name)
            self.assertNotIn("join_places" if path.name != "place_join.py" else "\0", text)

    def test_the_numbers_of_today_know_no_place(self):
        """With no limit for the known points, no elevation is good, so each answer is "not
        known" or "incomplete"."""
        self.assertIsNone(elevation_file.LIMIT_M)


if __name__ == "__main__":
    unittest.main()
