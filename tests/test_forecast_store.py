"""The store of the forecast copy (ski_planner/forecast_store.py). No request leaves
the test, and each center, zone, name and level is invented. PostgreSQL runs in CI
only, as in test_store.py."""

import json
import os
import random
import unittest
from copy import deepcopy
from datetime import timedelta
from unittest import mock

import test_center_feed as base
from backcountry_sample import DAY, NOW, ON
from test_center_feed import HOUR, LOW_Q, PQ, SAMPLE, Fake, layer, product

from ski_planner import center_feed, forecast_store
from ski_planner.backcountry import feed
from ski_planner.backcountry.view import Settings
from ski_planner.fetch import SourceError
from ski_planner.forecast_store import KEEP, OPEN_MAX, PostgresRows, Row, for_page, needed, tick

URL = os.environ.get("TEST_POSTGRES_URL", "")
OBSERVER = "Sample Observer"
TIMEOUT = SourceError("timeout")


class Broken(Exception):
    """The storage does not answer."""


class MemoryRows:
    """The row as text, so nothing of the program before a restart is left."""

    def __init__(self):
        self.row, self.done = None, []
        self.breaks = set()  # the names of the calls that fail

    def _do(self, name):
        self.done.append(name)
        if name in self.breaks:
            raise Broken

    def read(self):
        self._do("read")
        return self.row and Row(json.loads(self.row[0]), *self.row[1:])

    def write(self, data, delete_after):
        self._do("write")
        self.row = (json.dumps(data), delete_after, None)

    def open(self, at, delete_after):
        self._do("open")
        data, end, _ = self.row or (json.dumps({"schema": 1}), delete_after, None)
        self.row = (data, max(end, delete_after), at)

    def remove(self):
        self._do("remove")
        self.row = None


def turn(rows, fake, now=NOW, setting=ON, wanted=PQ, **more):
    return tick(setting, rows, fake, wanted, now, center=SAMPLE, **more)


def page(rows, now=NOW, setting=ON):
    return for_page(setting, rows.read, now, center=SAMPLE)


def names(value):
    """Each name and each text in a JSON value."""
    if isinstance(value, dict):
        return {x for k, v in value.items() for x in ({k} | names(v))}
    if isinstance(value, list):
        return {x for v in value for x in names(v)}
    return {value} if isinstance(value, str) else set()


class Contract:
    """What the code needs from a storage. A subclass gives self.rows."""

    END = NOW + 48 * HOUR

    def test_a_row_comes_back_as_it_was(self):
        self.assertIsNone(self.rows.read())
        copy = base.update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), None, PQ)
        self.rows.write(copy, self.END)
        self.assertEqual(self.rows.read(), Row(copy, self.END, None))
        self.rows.write({"schema": 1}, NOW)  # one row, and no history
        self.assertEqual(self.rows.read(), Row({"schema": 1}, NOW, None))

    def test_an_open_update_keeps_the_old_data(self):
        self.rows.write({"schema": 1, "x": 1}, self.END)
        self.rows.open(NOW, NOW + HOUR)
        self.assertEqual(self.rows.read(), Row({"schema": 1, "x": 1}, self.END, NOW))
        self.rows.open(NOW + HOUR, NOW + 72 * HOUR)
        found = self.rows.read()
        self.assertEqual((found.delete_after, found.open_since), (NOW + 72 * HOUR, NOW + HOUR))
        self.rows.write({"schema": 1}, self.END)
        self.assertIsNone(self.rows.read().open_since)

    def test_the_first_update_has_no_old_data(self):
        self.rows.open(NOW, self.END)
        self.assertEqual(self.rows.read(), Row({"schema": 1}, self.END, NOW))

    def test_a_removed_row_is_gone(self):
        self.rows.remove()
        self.rows.write({"schema": 1}, self.END)
        self.rows.remove()
        self.assertIsNone(self.rows.read())

    def test_a_turn_from_the_request_to_the_page(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(), LOW_Q))
        self.assertIsNone(self.rows.read().open_since)
        self.assertEqual(len(feed.levels(page(self.rows), DAY)), 6)
        turn(self.rows, None, setting=Settings())
        self.assertIsNone(self.rows.read())


class InMemory(Contract, unittest.TestCase):
    def setUp(self):
        self.rows = MemoryRows()


@unittest.skipUnless(URL, "no TEST_POSTGRES_URL")
class InPostgres(Contract, unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg.rows import dict_row

        if "127.0.0.1" not in URL:
            self.fail("the tests drop a table, so they run on 127.0.0.1 only")
        self.db = psycopg.connect(URL, autocommit=True, row_factory=dict_row)
        self.addCleanup(self.db.close)
        self.db.execute("DROP TABLE IF EXISTS forecast_copy")
        self.db.execute(forecast_store.TABLE)
        self.addCleanup(self.db.execute, "DROP TABLE IF EXISTS forecast_copy")
        self.rows = PostgresRows(self.db, SAMPLE)

    def test_the_row_of_another_center_stays(self):
        other = PostgresRows(self.db)
        other.write({"schema": 1}, self.END)
        self.rows.write({"schema": 1}, self.END)
        self.rows.remove()
        self.assertIsNotNone(other.read())


class Fields(unittest.TestCase):
    def test_only_the_fields_of_the_rules_are_stored(self):
        """A later reader could copy more. It still does not get into the storage."""
        copy = base.update(Fake(layer(p=4, q=2), product(1, 1, 1, 4), LOW_Q), None, PQ)
        copy["held"] = deepcopy(copy["readings"][:1])
        clean = needed(copy, NOW, center=SAMPLE).copy
        self.assertEqual(clean, copy)  # the reader itself copies no field too many
        more = deepcopy(copy)
        more["observer"] = OBSERVER
        for part in ("readings", "held", "possible_high", "zones_on_map"):
            self.assertTrue(more[part], part)
            for item in more[part]:
                item |= {"observer": OBSERVER, "author": {"name": OBSERVER}, "text": OBSERVER}
        for item in more["readings"]:
            item["ratings"]["lower"]["by"] = OBSERVER
            item["ratings"]["alpine"] = OBSERVER
        more["faults"] = {"zone-q": f"seen by {OBSERVER}"}
        clean = needed(more, NOW, center=SAMPLE).copy
        self.assertNotIn(OBSERVER, json.dumps(clean))
        self.assertEqual(names(clean) - names(copy), {"other"})
        self.assertEqual(feed.levels(clean, DAY), feed.levels(copy, DAY))

    def test_a_row_does_not_show_its_data(self):
        self.assertNotIn("High", repr(Row({"word": "High"}, NOW)))
        self.assertNotIn("High", repr(needed({"schema": 0}, NOW)))


class Ends(unittest.TestCase):
    """Each part goes at its own end, with or without an answer of the center."""

    def setUp(self):
        self.rows = MemoryRows()
        self.logs = self.enterContext(self.assertLogs("ski_planner", "INFO"))

    def stored(self):
        return json.loads(self.rows.row[0]) if self.rows.row else None

    def test_a_low_level_goes_with_its_end_time_while_no_update_works(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(), LOW_Q))
        self.assertEqual(self.rows.row[1], NOW + 22 * HOUR)
        for hours in range(1, 30):
            turn(self.rows, Fake(TIMEOUT), NOW + hours * HOUR)
            is_there = hours < 22
            self.assertEqual("Considerable" in names(self.stored()), is_there, hours)
        # No place needs a zone any more: the last request also goes.
        turn(self.rows, None, NOW + 40 * HOUR, wanted=())
        self.assertIsNone(self.rows.row)

    def test_a_late_end_time_does_not_keep_a_level_past_the_keep_time(self):
        late = {"expires_time": (NOW + 400 * HOUR).isoformat()}
        fake = Fake(layer(p=3, q=1), product(**late), product(2, 1, 1, 1, **late))
        turn(self.rows, fake)
        self.assertEqual(self.rows.row[1], NOW + KEEP)
        self.assertTrue(needed(self.stored(), NOW + KEEP, center=SAMPLE).copy["readings"])
        after = needed(self.stored(), NOW + KEEP + HOUR, center=SAMPLE)
        self.assertEqual((after.copy, after.too_old), (None, 0))
        turn(self.rows, Fake(None), NOW + 7 * HOUR, wanted=(), keep=6 * HOUR)
        self.assertIsNone(self.rows.row)

    def test_the_row_says_when_all_of_it_is_over(self):
        """So one line of SQL can delete it, also when it does not know the parts."""
        high = product(1, 1, 1, 4, expires_time=(NOW + 60 * HOUR).isoformat())
        for fake in (
            Fake(layer(p=3, q=1), product(), LOW_Q),
            Fake(layer(p=4, q=1), high, LOW_Q),
            Fake(layer(p=4, q=1), TIMEOUT, LOW_Q),
            Fake(TIMEOUT),
        ):
            rows = MemoryRows()
            turn(rows, fake)
            data, end = json.loads(rows.row[0]), rows.row[1]
            self.assertIsNotNone(needed(data, end - HOUR / 60, center=SAMPLE).copy)
            self.assertIsNone(needed(data, end + HOUR / 60, center=SAMPLE).copy)

    def test_a_restart_deletes_before_the_first_request(self):
        turn(self.rows, Fake(layer(p=3, q=1), product(), LOW_Q))
        later = NOW + 90 * HOUR
        self.rows.done.clear()
        self.rows.breaks = {"open"}
        with self.assertRaises(Broken):
            turn(self.rows, None, later)
        self.assertEqual(self.rows.done, ["read", "remove", "open"])
        self.assertIsNone(self.rows.row)

    def test_an_old_row_gives_no_level_when_nobody_deletes_it(self):
        """The collector does not run. The page only reads."""
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q))
        before = self.rows.row
        look = base.NoAnswerLosesAHigh()
        self.assertEqual(look.item(page(self.rows, NOW), now=NOW)["rank"], 1)
        for hours in (7, 21.9, 22, 23, 47, 49, 500):
            now = NOW + hours * HOUR
            copy = page(self.rows, now)
            found = look.page(copy, now)
            self.assertEqual({x["rank"] for x in found["places"]}, {None}, hours)
            self.assertEqual({x["line"] and 1 for x in found["places"]}, {None}, hours)
            if hours >= 22:
                self.assertEqual(feed.levels(copy, DAY), [], hours)
        self.assertEqual(self.rows.row, before)
        self.assertNotIn("remove", self.rows.done)

    def test_off_deletes_the_row_and_the_page_does_not_read_it(self):
        for off in (Settings(), Settings(avalanche_data=True), Settings(terrain_class=True)):
            rows = MemoryRows()
            turn(rows, Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q))
            rows.done.clear()
            self.assertIsNone(page(rows, setting=off))
            self.assertEqual(rows.done, [])
            self.assertIsNone(turn(rows, None, setting=off))
            self.assertEqual((rows.done, rows.row), (["remove"], None))


class NoCopyTakesAHigh(unittest.TestCase):
    def setUp(self):
        self.rows = MemoryRows()
        self.look = base.NoAnswerLosesAHigh()
        self.logs = self.enterContext(self.assertLogs("ski_planner", "INFO"))

    def low(self, now=NOW):
        """A good read: with it alone, both places have a rank."""
        turn(self.rows, Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q), now)
        self.assertEqual(self.look.item(page(self.rows, now), now=now)["rank"], 1)

    def assert_stops(self, now, msg=None):
        self.look.assert_stops(page(self.rows, now), msg, now)

    def test_a_high_stays_when_the_keep_time_is_over(self):
        at = NOW - 10 * HOUR
        times = {
            "published_time": (at - HOUR).isoformat(),
            "expires_time": (at + 40 * HOUR).isoformat(),
        }
        fake = Fake(layer(p=4, q=1), product(1, 1, 1, 4, **times), LOW_Q)
        turn(self.rows, fake, at, keep=6 * HOUR)
        for hours in range(1, 27):
            now = at + hours * HOUR
            copy = turn(self.rows, Fake(TIMEOUT), now, keep=6 * HOUR)
            self.look.assert_stops(copy, hours, now)
        self.assertEqual((copy["readings"], len(copy["held"])), ([], 1))

    def test_an_answer_that_was_not_stored(self):
        """The trap: 3 hours ago all was Low. Now the center says High, and the
        storage breaks off before the answer is in it. Then a restart."""
        self.low()
        now = NOW + 3 * HOUR
        high = Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q)
        self.rows.breaks = {"write"}
        with self.assertRaises(Broken):
            turn(self.rows, high, now)
        self.rows.breaks = set()
        self.assert_stops(now + OPEN_MAX + HOUR / 60, "the page, with no collector")
        restart = now + HOUR
        fake = Fake(layer(p=1, q=1), TIMEOUT, LOW_Q)
        turn(self.rows, fake, restart)
        self.assertEqual(fake.asked, [])  # not more often than each 3 hours
        self.assert_stops(restart, "after the restart")
        item = self.look.item(page(self.rows, restart), now=restart)
        self.assertIn("It may hold a High rating", item["not_placed"]["text"])
        # The next map can be read, but the zone gives no answer.
        now += 3 * HOUR
        turn(self.rows, fake, now)
        self.assertTrue(fake.asked)
        self.assert_stops(now, "the zone gives no answer")
        now += 3 * HOUR
        self.low(now)

    def test_a_stop_in_the_update_is_like_an_answer_that_was_not_stored(self):
        self.low()
        now = NOW + 3 * HOUR
        with (
            mock.patch.object(center_feed, "update", side_effect=self.stops_in_it),
            self.assertRaises(KeyboardInterrupt),
        ):
            turn(self.rows, Fake(layer(p=4, q=1)), now)
        self.assert_stops(now + HOUR)

    @staticmethod
    def stops_in_it(setting, fetcher, *more):
        fetcher.get_json("https://example.org/SAMPLE")
        raise KeyboardInterrupt

    def test_the_page_does_not_stop_for_each_normal_update(self):
        self.low()
        now = NOW + 3 * HOUR
        self.rows.open(now, now + HOUR)
        self.assertEqual(self.look.item(page(self.rows, now + HOUR / 60), now=now)["rank"], 1)
        self.assert_stops(now + OPEN_MAX + HOUR / 60)
        self.assert_stops(now - HOUR / 60, "the clock of the page is late")

    def test_no_request_when_the_row_can_not_be_marked(self):
        self.low()
        self.rows.breaks = {"open"}
        fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        with self.assertRaises(Broken):
            turn(self.rows, fake, NOW + 3 * HOUR)
        self.assertEqual(fake.asked, [])

    def test_a_row_that_nobody_can_read(self):
        self.low()
        good = json.loads(self.rows.row[0])
        reading = good["readings"][0]
        bad = [None, [], "x", {}, {**good, "schema": 2}, {**good, "readings": {}}]
        bad += [{**good, "readings": [good["readings"][1], x]} for x in (None, {}, "High")]
        bad += [{**good, "held": x} for x in ("x", [{}], [{**reading, "ratings": None}])]
        bad += [{**good, "possible_high": x} for x in (1, [None], [{"zone": "zone-p"}])]
        for change in (
            {"issued": "x"},
            {"expires": None},
            {"link": 5},
            {"map_danger": "4"},
            {"map_danger": True},
            {"ratings": {**reading["ratings"], "upper": {"danger": 1, "rating": "High"}}},
            {"ratings": {**reading["ratings"], "upper": {"danger": True, "rating": "Low"}}},
            {"zone": "x" * 1000},
        ):
            bad.append({**good, "readings": [{**reading, **change}, good["readings"][1]]})
        for number, data in enumerate(bad):
            self.rows.row = (json.dumps(data), NOW + 48 * HOUR, None)
            self.assert_stops(NOW, number)
            turn(self.rows, Fake(TIMEOUT), NOW + HOUR)
            self.assert_stops(NOW + HOUR, number)

    def test_a_row_that_nobody_can_read_also_ends(self):
        """Else each view would find a new possible High in it, with no end."""
        self.low()
        good = json.loads(self.rows.row[0])
        end = NOW + 48 * HOUR
        for number, data in enumerate((None, {**good, "schema": 2}, {**good, "readings": [{}]})):
            self.rows.row = (json.dumps(data), end, None)
            self.assert_stops(end, number)
            after = end + HOUR / 60
            copy = page(self.rows, after)
            self.assertIsNone(copy, number)
            found = self.look.page(copy, after)
            self.assertEqual({x["rank"] for x in found["places"]}, {None}, number)
            turn(self.rows, None, after, wanted=())
            self.assertIsNone(self.rows.row, number)

    def test_a_possible_high_with_a_time_that_is_not_here_yet(self):
        turn(self.rows, Fake(layer(p=4, q=1), TIMEOUT, LOW_Q))
        data = json.loads(self.rows.row[0])
        data["possible_high"][0]["read_at"] = "9999-12-31T23:59:59+00:00"
        self.rows.row = (json.dumps(data), NOW + 72 * HOUR, None)
        self.assert_stops(NOW)
        turn(self.rows, Fake(None), NOW + HOUR)
        self.assertLessEqual(self.rows.row[1], NOW + 73 * HOUR)

    def test_a_high_that_ends_by_its_age_gets_a_line_in_the_log(self):
        turn(self.rows, Fake(layer(p=4, q=1), TIMEOUT, LOW_Q))
        for hours in (24, 48, 72):
            turn(self.rows, Fake(TIMEOUT), NOW + hours * HOUR)
            self.assertNotIn("ended by age", " ".join(self.logs.output), hours)
        turn(self.rows, Fake(TIMEOUT), NOW + 73 * HOUR)
        (line,) = [x for x in self.logs.output if "ended by age" in x]
        self.assertIn("1 possible High", line)
        for word in ("zone-p", "zone-q", SAMPLE.name):
            self.assertNotIn(word, " ".join(self.logs.output))
        # No level is left, so there is no rank without the High.
        found = self.look.page(page(self.rows, NOW + 73 * HOUR), NOW + 73 * HOUR)
        self.assertEqual({x["rank"] for x in found["places"]}, {None})


class RandomWithTheStore(base.RandomAnswers):
    """The random answers of the reader, but each update goes through the storage
    with a restart after it. One in ten is not stored."""

    SEEDS = (5, 6)

    def test_no_high_is_lost_and_no_level_is_lower(self):
        self.pages = self.stops = self.ranks = self.broken = 0
        with (
            self.assertLogs("ski_planner"),
            mock.patch.object(base, "update", self.through_the_store),
        ):
            for seed in self.SEEDS:
                rng, self.chance = random.Random(seed), random.Random(seed)
                for number in range(self.RUNS):
                    self.run_one(rng, (seed, number))
        self.assertGreater(self.pages, 3000)
        self.assertGreater(self.ranks, 100)
        self.assertGreater(self.broken, 30)

    def through_the_store(self, fake, copy=None, wanted=PQ, now=NOW):
        if copy is None:
            self.rows = MemoryRows()
        self.rows.breaks = {"write"} if self.chance.random() < 0.1 else set()
        self.rows.done.clear()
        try:
            turn(self.rows, fake, now, wanted=wanted)
        except Broken:
            self.broken += 1
        self.rows.breaks = set()
        # What a collector finds that starts now.
        with mock.patch.object(forecast_store, "OPEN_MAX", timedelta(microseconds=-1)):
            return page(self.rows, now)


if __name__ == "__main__":
    unittest.main()
