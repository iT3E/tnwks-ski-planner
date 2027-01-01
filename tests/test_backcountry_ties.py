"""The order of places that share one rank number. Each place and value here is made up."""

import copy
import http.client
import json
import logging
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import places_sample as sample
from places_sample import DAY

from ski_planner import backcountry_check, backcountry_ties, place_page, register, rules
from ski_planner.backcountry.view import Settings
from ski_planner.summary import Ratings
from ski_planner.web import api, server, stored

ON = Settings(avalanche_data=True, terrain_class=True)
# The IDs of the sample file. The last place has no known road.
A, B, C, NO_ROAD = (p["id"] for p in json.loads(sample.EXAMPLE.read_text())["places"])
STARTS = [api.Start(47.0, -122.0, 180), api.Start(46.0, -122.0, 120)]


def ranked(*numbers):
    """The part of a day with these rank numbers, in the order of the rules."""
    rows = [{"place": place, "rank": number} for place, number in numbers]
    return {"ranked": rows, "high_or_extreme": [], "not_ranked": []}


ALL_ONE = ranked((A, 1), (B, 1), (C, 1))


class TwoPeople(sample.FakeRouter):
    """The second start has other minutes."""

    def __init__(self, first, second):
        super().__init__(first)
        self.second = dict(second)

    def drive(self, start, end, day, closures):
        value = (self.minutes if start == (47.0, -122.0) else self.second)[end]
        return value, None


class Drives(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.heads, self.data = sample.ends(), sample.data()

    def ask(self, first, second=None, part=ALL_ONE, starts=STARTS, heads=None):
        heads = heads or self.heads
        router = TwoPeople(zip(heads, first, strict=True), zip(heads, second or first, strict=True))
        closures = register.load().closures
        return place_page.drives(self.data, DAY, starts, router, closures, part)

    def other_stop(self):
        """The second route of B ends at a stop of its own."""
        route = next(p for p in self.data["places"] if p["id"] == B)["routes"][1]
        stop = {"name": "Other Stop", "lat": 40.0, "lon": -120.0, "stand_in": None}
        route["trailhead"] = route["winter_access"]["parking"] = stop
        return [*self.heads, (40.0, -120.0)]

    def test_the_longest_drive_of_each_place(self):
        """B has two routes. Only the person who asks gets minutes."""
        heads = self.other_stop()
        mine, other = self.ask((160, 20, 90, 170), (30, 20, 130, 40), heads=heads)["longest"]
        none = {"over_limit": None, "text": None}
        self.assertEqual(mine[A], {"minutes": 160, "state": "close_to_the_limit", **none})
        long = {"over_limit": None, "text": "longest route"}
        self.assertEqual(mine[B], {"minutes": 170, "state": "close_to_the_limit", **long})
        self.assertEqual(mine[C], {"minutes": 90, "state": "in_the_limit", **none})
        self.assertEqual(mine[NO_ROAD]["minutes"], None)
        self.assertIn(mine[NO_ROAD]["state"], {"not_known", "road_closed"})
        over = {"state": "over_the_limit", "over_limit": "over your limit", "text": None}
        self.assertEqual(other[C], {"minutes": None, **over})
        self.assertEqual({x["minutes"] for x in other.values()}, {None})

    def test_a_route_that_nobody_knows(self):
        """The longest drive is not known, and one route over the limit is enough for the mark."""
        heads = self.other_stop()
        for known, state, over in (
            (20, "not_known", None),
            (200, "over_the_limit", "over your limit"),
        ):
            (mine,) = self.ask((160, known, 90, None), heads=heads, starts=STARTS[:1])["longest"]
            self.assertEqual(
                mine[B],
                {"minutes": None, "state": state, "over_limit": over, "text": "longest route"},
            )

    def test_a_place_over_the_limit_keeps_its_rank(self):
        part = ranked((A, 1), (B, 2))
        answer = self.ask((300, 20, 90), part=part)
        self.assertEqual(answer["longest"][0][A]["over_limit"], "over your limit")
        self.assertEqual(part, ranked((A, 1), (B, 2)))

    def test_with_the_part_off_there_is_no_word_of_it(self):
        answer = self.ask((300, 20, 90), part=None)
        self.assertEqual({"longest", "ties"} & set(answer), set())

    def test_the_shortest_longest_drive_is_first(self):
        self.assertEqual(self.ask((160, 115, 90))["ties"], [{"places": [C, B, A], "not_known": []}])

    def test_the_drive_of_each_person_counts(self):
        ties = self.ask((60, 115, 90), (200, 30, 100))["ties"]
        self.assertEqual(ties, [{"places": [C, B, A], "not_known": []}])

    def test_no_minutes_of_another_person(self):
        answer = self.ask((61, 62, 63), (171, 172, 173))
        text = json.dumps(answer)
        for minutes in (171, 172, 173):
            self.assertNotIn(str(minutes), text)
        self.assertIsNone(answer["drives"][1]["minutes"])
        self.assertEqual({k for t in answer["ties"] for k in t}, {"places", "not_known"})

    def test_it_never_crosses_a_rank_number(self):
        part = ranked((A, 1), (B, 1), (C, 3), (NO_ROAD, 3))
        ties = self.ask((300, 200, 10), part=part)["ties"]
        self.assertEqual(
            ties,
            [{"places": [B, A], "not_known": []}, {"places": [C], "not_known": [NO_ROAD]}],
        )

    def test_a_number_of_one_place_is_no_tie(self):
        part = ranked((A, 1), (B, 2), (C, 3))
        self.assertEqual(self.ask((300, 200, 10), part=part)["ties"], [])
        self.assertEqual(self.ask((300, 200, 10), part=ranked())["ties"], [])

    def test_places_with_no_rank_are_not_there(self):
        part = ranked((A, 1), (B, 1))
        part["not_ranked"] = [{"place": C, "rank": None}]
        part["high_or_extreme"] = [{"place": NO_ROAD, "rank": None}]
        ties = self.ask((300, 200, 10), part=part)["ties"]
        self.assertEqual(ties, [{"places": [B, A], "not_known": []}])

    def test_the_longest_route_counts(self):
        heads = self.other_stop()
        ties = self.ask((160, 20, 90, 170), heads=heads)["ties"]
        self.assertEqual(ties, [{"places": [C, A, B], "not_known": []}])

    def test_one_route_with_no_drive_is_not_known(self):
        heads = self.other_stop()
        for missing in (None, rules.NO_ROUTE):
            with self.subTest(missing=missing):
                ties = self.ask((160, 20, 90, missing), heads=heads)["ties"]
                self.assertEqual(ties, [{"places": [C, A], "not_known": [B]}])

    def test_a_drive_that_one_person_does_not_have(self):
        for missing in (None, rules.NO_ROUTE):
            ties = self.ask((160, 20, 90), (160, missing, 90))["ties"]
            self.assertEqual(ties, [{"places": [C, A], "not_known": [B]}])

    def test_no_known_road_no_route_and_no_place(self):
        part = ranked((A, 1), (NO_ROAD, 1), ("other-place", 1))
        ties = self.ask((160, 20, 90), part=part)["ties"]
        self.assertEqual(ties, [{"places": [A], "not_known": [NO_ROAD, "other-place"]}])
        next(p for p in self.data["places"] if p["id"] == A)["routes"] = []
        ties = self.ask((160, 20, 90), part=part)["ties"]
        self.assertEqual(ties, [{"places": [], "not_known": [A, NO_ROAD, "other-place"]}])

    def test_the_same_drive_keeps_the_order_of_the_rules(self):
        ties = self.ask((90, 90, 90))["ties"]
        self.assertEqual(ties, [{"places": [A, B, C], "not_known": []}])

    def test_with_no_part_the_answer_is_the_same_as_before(self):
        before = self.ask((160, 115, 90), part=None)
        self.assertNotIn("ties", before)
        with_it = self.ask((160, 115, 90))
        del with_it["ties"], with_it["longest"]
        self.assertEqual(before, with_it)

    def test_a_part_that_nobody_can_read_gives_no_order(self):
        for part in ({}, {"ranked": None}, {"ranked": [{"place": A}]}):
            with self.subTest(part=part):
                answer = self.ask((160, 115, 90), part=part)
                self.assertIsNone(answer["ties"])
                self.assertEqual(list(answer["drives"][0]["minutes"][A].values()), [160])

    def test_an_order_with_a_fault_is_not_given(self):
        wrong = [{"places": [A, B, C], "not_known": []}]
        with mock.patch.object(backcountry_ties, "make", lambda *_: wrong):
            self.assertIsNone(self.ask((160, 115, 90))["ties"])


class TheCheck(unittest.TestCase):
    PART = ranked(("a", 1), ("b", 1), ("c", 3), ("d", 3), ("e", 5))
    LONGEST = {"a": 200, "b": 100, "c": 50, "d": None, "e": 10}
    RIGHT = [{"places": ["b", "a"], "not_known": []}, {"places": ["c"], "not_known": ["d"]}]

    def found(self, change):
        ties = copy.deepcopy(self.RIGHT)
        change(ties)
        return backcountry_check.tie_faults(ties, self.PART, self.LONGEST)

    def test_right(self):
        self.assertEqual(self.found(lambda t: None), [])

    def test_each_fault(self):
        def swap(t):
            t[0]["places"], t[1]["places"] = ["b", "c"], ["a"]

        for name, change, fault in (
            ("crosses", swap, "order_crosses_a_rank"),
            (
                "one list",
                lambda t: t[0]["places"].extend(t.pop()["places"]),
                "order_crosses_a_rank",
            ),
            ("left out", lambda t: t[0]["places"].pop(), "tie_is_not_whole"),
            ("twice", lambda t: t[0]["places"].append("a"), "tie_is_not_whole"),
            ("alone", lambda t: t.append({"places": ["e"], "not_known": []}), "tie_is_not_whole"),
            (
                "split",
                lambda t: t.append({"places": [t[0]["places"].pop()], "not_known": []}),
                "order_crosses_a_rank",
            ),
            ("order", lambda t: t[0]["places"].reverse(), "not_by_the_longest_drive"),
            ("guess", lambda t: t[1]["places"].append(t[1]["not_known"].pop()), "drive_is_guessed"),
            (
                "hidden",
                lambda t: t[0]["not_known"].append(t[0]["places"].pop()),
                "known_drive_is_left_out",
            ),
        ):
            with self.subTest(name):
                self.assertIn(fault, self.found(change))


class TheResults:
    """Stands for the stored results, and counts how often somebody asks."""

    def __init__(self, on, part=ALL_ONE, fault=None):
        self.ratings = Ratings(ON if on else Settings())
        self.part, self.fault, self.asked = part, fault, 0

    @property
    def backcountry_on(self):
        return self.ratings.setting.on

    def get(self):
        self.asked += 1
        if self.fault:
            raise self.fault
        return {"days": [{"date": DAY.isoformat(), "backcountry": self.part}]}


class TheServer(unittest.TestCase):
    def ask(self, results):
        data = sample.data()
        router = sample.FakeRouter(zip(sample.ends(), (160, 115, 90), strict=True))
        now = api.datetime.fromisoformat(data["run_at"]) + timedelta(hours=1)
        places = mock.Mock(get=lambda: data)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        closures, empty = register.load().closures, Path(folder.name)
        address = ("127.0.0.1", 0)
        run = server.Server(address, results, router, closures, empty, lambda: now, places=places)
        thread = threading.Thread(target=run.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(run.server_close)
        self.addCleanup(run.shutdown)
        connection = http.client.HTTPConnection(*run.server_address, timeout=10)
        self.addCleanup(connection.close)
        starts = [{"lat": 47.0, "lon": -122.0, "limit_min": 180}]
        body = json.dumps({"date": DAY.isoformat(), "starts": starts})
        connection.request("POST", "/api/place-drives", body, {"Content-Type": "application/json"})
        answer = connection.getresponse()
        self.assertEqual(answer.status, 200)
        return answer.read()

    def test_on(self):
        answer = json.loads(self.ask(TheResults(True)))
        self.assertEqual(answer["ties"], [{"places": [C, B, A], "not_known": []}])

    def test_off_asks_nobody_and_changes_nothing(self):
        off = TheResults(False)
        body = self.ask(off)
        self.assertEqual(off.asked, 0)
        self.assertNotIn(b"ties", body)

    def test_with_no_results_the_drives_are_still_there(self):
        for results in (
            TheResults(True, fault=api.NoResults("no_results")),
            TheResults(True, None),
        ):
            answer = json.loads(self.ask(results))
            self.assertNotIn("ties", answer)
            self.assertTrue(answer["drives"])

    def test_the_two_kinds_of_results_know_the_setting(self):
        for setting in (ON, Settings()):
            ratings = Ratings(setting)
            self.assertIs(api.Results(sample.EXAMPLE.parent, ratings).backcountry_on, setting.on)
            self.assertIs(stored.StoredResults(lambda _: None, ratings).backcountry_on, setting.on)


if __name__ == "__main__":
    unittest.main()
