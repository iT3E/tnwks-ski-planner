"""The client of our router, against recorded and stub answers."""

import http.client
import io
import json
import unittest
import urllib.error
from datetime import date, time
from unittest import mock

import fakes  # noqa: F401

from ski_planner import register
from ski_planner.router import Router, RouterError
from ski_planner.rules import NO_ROUTE

OLYMPIA, CRYSTAL = (47.04, -122.90), (46.93, -121.48)
CLOSURES = register.load().closures
# The summary of a real answer of Valhalla, from the public server of FOSSGIS
# on 2026-12-30: Yakima to Crystal Mountain on 31 December at 06:00.
ANSWER = {
    "trip": {
        "status": 0,
        "status_message": "Found route between points",
        "units": "kilometers",
        "summary": {"has_highway": True, "time": 12950.86, "length": 297.853},
    }
}


class Cut(io.BytesIO):
    """An answer that ends before its length."""

    def read(self, *_):
        raise http.client.IncompleteRead(b"47.04")


class Drives(unittest.TestCase):
    def drive(self, answer, day=date(2026, 12, 31)):
        self.sent = []

        def open_(request, timeout):
            self.sent.append(request)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

        router = Router("http://router.example:8002/route", time(6, 0), open_)
        return router.drive(OLYMPIA, CRYSTAL, day, CLOSURES)

    def http_error(self, code, body):
        text = io.BytesIO(json.dumps(body).encode())
        return urllib.error.HTTPError("http://router.example", code, "", None, text)

    def test_the_minutes_round_up_to_five(self):
        self.assertEqual(self.drive(ANSWER), (220, 297.9))

    def test_the_request_has_the_date_and_the_closed_passes(self):
        self.drive(ANSWER)
        body = json.loads(self.sent[0].data)
        self.assertEqual(self.sent[0].get_method(), "POST")
        self.assertEqual(body["date_time"], {"type": 1, "value": "2026-12-31T06:00"})
        self.assertEqual(body["locations"][0], {"lat": 47.04, "lon": -122.90})
        self.assertEqual(len(body["exclude_locations"]), 4)
        self.drive(ANSWER, date(2027, 7, 10))
        self.assertNotIn("exclude_locations", json.loads(self.sent[0].data))

    def test_no_road_is_an_answer(self):
        error = self.http_error(400, {"error_code": 442, "error": "No path could be found"})
        self.assertEqual(self.drive(error), (NO_ROUTE, None))

    def test_a_cut_answer_is_an_error_of_the_router(self):
        for code, answer in (
            ("broken_answer", lambda *_, **__: Cut()),
            ("broken_answer", mock.Mock(side_effect=http.client.BadStatusLine("47.04"))),
            (
                "http_400",
                mock.Mock(side_effect=urllib.error.HTTPError("http://x", 400, "", None, Cut())),
            ),
        ):
            router = Router("http://router.example:8002/route", time(6, 0), answer)
            with self.subTest(code), self.assertRaises(RouterError) as e:
                router.drive(OLYMPIA, CRYSTAL, date(2026, 12, 31), CLOSURES)
            self.assertEqual(str(e.exception), code)

    def test_errors_hold_no_start_point(self):
        for answer in (
            self.http_error(400, {"error_code": 171, "error": "No suitable edges near 47.04"}),
            self.http_error(503, {}),
            urllib.error.URLError("refused for 47.04,-122.9"),
            TimeoutError(),
            b"<html>",
            {"trip": {"status": 1}},
            {"trip": {"status": 0, "summary": {"time": -1, "length": 0}}},
            [],
        ):
            with self.subTest(str(answer)[:40]), self.assertRaises(RouterError) as e:
                self.drive(answer)
            self.assertRegex(str(e.exception), r"^[a-z_0-9]+$")
            self.assertNotIn("47", str(e.exception))


if __name__ == "__main__":
    unittest.main()
