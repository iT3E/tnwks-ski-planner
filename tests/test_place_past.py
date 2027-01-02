"""The fields of the list and of the answer that a user picks a day and a route with:
the past 21 days, the five days of each forecast, climb, class and area."""

import json
import logging
import tempfile
import unittest
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import places_sample as sample
from fakes import FakeFetcher
from test_places import ONE, listing, route

from ski_planner import open_meteo, place_page, place_past, place_weather, places, rules, skiday
from ski_planner.fetch import SourceError

NOW = sample.NOW
TWO = {**ONE, "id": "b-place", "name": "B Place", "lat": 46.5}
CALM = {"precipitation": 0, "temperature_2m": -10, "wind_gusts_10m": 10}


def parsed(*rows):
    return places.parse(listing(*rows))


def past_urls(fetcher) -> list[str]:
    return [u for u in fetcher.urls if sample.is_past(u)]


def count(url: str) -> int:
    return len(parse_qs(urlsplit(url).query)["latitude"][0].split(","))


def noon(day: date) -> int:
    """The number of an hour in the sample: 20:00 UTC of the date."""
    first = datetime.combine(NOW.date(), time(), UTC) - timedelta(days=place_past.PAST_DAYS)
    return int((datetime.combine(day, time(20), UTC) - first) / timedelta(hours=1))


class Dates(unittest.TestCase):
    def test_a_date_is_from_midnight_to_midnight_in_the_mountains(self):
        for day, hours in (
            (date(2027, 1, 2), 24),
            (date(2027, 3, 14), 23),
            (date(2026, 11, 1), 25),
        ):
            with self.subTest(day):
                begin, end = skiday.whole_date(day)
                self.assertEqual(end - begin, timedelta(hours=hours))
                self.assertEqual(skiday.local_date(begin), day)
                self.assertEqual(skiday.local_date(end), day + timedelta(days=1))

    def test_the_past_is_21_dates_and_ends_yesterday(self):
        late = datetime(2027, 1, 3, 5, tzinfo=UTC)  # the evening of January 2 in the mountains
        for now, last in (
            (NOW, skiday.local_date(NOW) - timedelta(days=1)),
            (late, date(2027, 1, 1)),
        ):
            with self.subTest(now):
                found = place_past.dates(now)
                self.assertEqual((len(found), found[-1]), (21, last))
                self.assertEqual(found, sorted(set(found)))
                # The read has each hour of the oldest date.
                first = datetime.combine(now.date(), time(), UTC)
                first -= timedelta(days=place_past.PAST_DAYS)
                self.assertGreaterEqual(skiday.whole_date(found[0])[0], first)


class Read(unittest.TestCase):
    def days(self, change):
        listed = parsed()
        fetcher = FakeFetcher(lambda url: sample.past(1, change))
        found = place_past.read(fetcher, [listed[0].asked], NOW)
        return found[listed[0].asked]

    def test_each_number_is_on_its_date(self):
        day = place_past.dates(NOW)[5]
        strong = {"precipitation": 5, "temperature_2m": 0, "wind_gusts_10m": 50}

        def change(place, hour, row):
            return strong if hour == noon(day) else CALM

        found = self.days(change)
        self.assertEqual(found["model"], "ecmwf_ifs")
        by_date = {d["date"]: d for d in found["days"]}
        self.assertEqual(list(by_date), [d.isoformat() for d in place_past.dates(NOW)])
        one = by_date.pop(day.isoformat())
        self.assertGreater(one["snow_in"], 0)
        self.assertEqual((one["high_f"], one["gust_mph"]), (32, 31))
        for other in by_date.values():
            self.assertEqual((other["snow_in"], other["high_f"], other["gust_mph"]), (0, 14, 6))

    def test_a_missing_hour_gives_null_and_never_a_smaller_number(self):
        day = place_past.dates(NOW)[5]
        for name, fields in (
            ("precipitation", ["snow_in"]),
            ("temperature_2m", ["snow_in", "high_f"]),  # the snow needs the temperature too
            ("wind_gusts_10m", ["gust_mph"]),
        ):

            def change(place, hour, row, name=name):
                return {**CALM, name: None} if hour == noon(day) else CALM

            with self.subTest(name):
                days = self.days(change)["days"]
                holes = [(d["date"], k) for d in days for k, v in d.items() if v is None]
                self.assertEqual(holes, [(day.isoformat(), field) for field in fields])

    def test_gusts_in_another_unit_are_not_known(self):
        def answers(url):
            rows = sample.past(1)
            rows[0]["hourly_units"]["wind_gusts_10m"] = "mp/h"
            return rows

        listed = parsed()
        found = place_past.read(FakeFetcher(answers), [listed[0].asked], NOW)
        days = found[listed[0].asked]["days"]
        self.assertEqual({d["gust_mph"] for d in days}, {None})
        self.assertNotIn(None, {d["snow_in"] for d in days})

    def test_a_wrong_answer_is_refused_as_a_whole(self):
        points = [p.asked for p in parsed(ONE, TWO)]
        for answer in (sample.past(1), {"hourly": "no"}, [1, 2], None):
            with self.subTest(str(answer)[:20]), self.assertRaises(SourceError):
                place_past.read(FakeFetcher(lambda url, a=answer: a), points, NOW)

    def test_the_request_has_rounded_points_and_no_name(self):
        url = place_past.url([p.asked for p in parsed(ONE, TWO)])
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["latitude"], ["47.12,46.5"])
        self.assertEqual(query["longitude"], ["-121.65,-121.65"])
        self.assertEqual(query["past_days"], ["22"])
        for word in ("Place", "a-place", "Route", "123456"):
            self.assertNotIn(word, url)


class Kept(unittest.TestCase):
    def update(self, listed, now=NOW, answers=sample.answers):
        fetcher = FakeFetcher(answers)
        self.past.update(fetcher, listed, now)
        return [count(u) for u in fetcher.urls]

    def setUp(self):
        self.past = place_past.Past()

    def test_one_request_a_day_for_all_places(self):
        listed = parsed(ONE, TWO)
        self.assertEqual(self.update(listed), [2])
        self.assertEqual(self.update(listed, NOW + timedelta(hours=3)), [])
        self.assertEqual(self.update(listed, NOW + timedelta(days=1)), [2])

    def test_a_new_place_is_asked_for_alone_and_changes_no_other(self):
        self.update(parsed(ONE))
        before = dict(self.past.rows)
        listed = parsed(ONE, TWO)
        self.assertEqual(self.update(listed), [1])
        self.assertEqual(len(self.past.rows), 2)
        self.assertEqual(self.past.rows[listed[0].asked], before[listed[0].asked])

    def test_a_new_route_asks_for_nothing(self):
        self.update(parsed(ONE))
        more = [*ONE["routes"], {**ONE["routes"][0], "id": "b-route"}]
        self.assertEqual(self.update(parsed({**ONE, "routes": more})), [])

    def test_a_place_that_left_the_list_is_forgotten(self):
        self.update(parsed(ONE, TWO))
        self.update(parsed(TWO))
        self.assertEqual(list(self.past.rows), [parsed(TWO)[0].asked])

    def test_a_place_that_comes_back_on_the_same_day_is_asked_for_again(self):
        both = parsed(ONE, TWO)
        self.update(both)
        # The row goes at the next read, and here a third place is the reason for one.
        self.update(parsed(TWO, {**TWO, "id": "c-place", "name": "C Place", "lat": 46.0}))
        self.assertNotIn(both[0].asked, self.past.rows)
        self.assertEqual(self.update(both, NOW + timedelta(minutes=5)), [1])
        self.assertIn(both[0].asked, self.past.rows)

    def test_an_hour_goes_by_between_a_failed_read_and_the_next(self):
        def fails(url):
            raise error

        listed, at = parsed(ONE), NOW
        for error in (SourceError("http_500"), RuntimeError("a fault")):
            with self.subTest(type(error).__name__):
                self.past = place_past.Past()
                if isinstance(error, SourceError):
                    with self.assertLogs(level=logging.WARNING):
                        self.assertEqual(self.update(listed, at, fails), [1])
                else:
                    with self.assertRaises(RuntimeError):
                        self.update(listed, at, fails)
                early = at + timedelta(minutes=59)
                self.assertEqual(self.past.wanted(listed, early), [])
                self.assertEqual(self.update(listed, early), [])
                self.assertEqual(self.update(listed, at + timedelta(hours=1)), [1])
                # A good read stops the wait: a new place is asked for at once.
                more = parsed(ONE, TWO)
                self.assertEqual(self.update(more, at + timedelta(minutes=61)), [1])

    def test_a_failed_read_keeps_the_old_days_and_tries_again(self):
        def fails(url):
            raise SourceError("http_500")

        listed = parsed(ONE)
        self.update(listed)
        before, later = dict(self.past.rows), NOW + timedelta(days=1)
        with self.assertLogs(level=logging.WARNING) as logs:
            self.assertEqual(self.update(listed, later, fails), [1])
        self.assertEqual(self.past.rows, before)
        self.assertNotIn("Place", "".join(logs.output))
        self.assertEqual(self.update(listed, later + timedelta(hours=3)), [1])


FLOW = {
    "climb_measured_ft": 2950,
    "climb_published_ft": 3100,
    "miles_up": 2.5,
    "good_for": "A short day",
    "terrain_class": {"class": "challenging", "from": "our_reading"},
}


class Answer(unittest.TestCase):
    """What the page gets, from a list with invented places."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.list = self.folder / "list.json"
        self.newest = place_weather.Newest(lambda seconds: None)

    def update(self, *rows, answers=sample.answers, at=NOW):
        self.list.write_text(listing(*rows), encoding="utf-8")
        self.fetcher = FakeFetcher(answers)
        self.assertEqual(self.newest.update(self.fetcher, self.list, self.folder, at), "written")
        return place_page.load(self.folder, at)["places"]

    def test_the_answer_has_what_the_list_says(self):
        full = {**route(**FLOW), "area": "An Area"}
        one, two = self.update(full, TWO)
        self.assertEqual((one["area"], two["area"]), ("An Area", None))
        found, empty = one["routes"][0], two["routes"][0]
        self.assertEqual(found["climb"], {"ft": 2950, "from": "measured"})
        self.assertEqual((found["miles_up"], found["good_for"]), (2.5, "A short day"))
        text = "Challenging terrain (our reading of the sources, not checked)"
        want = {"class": "challenging", "from": "our_reading", "text": text}
        self.assertEqual(found["terrain_class"], want)
        for name in ("climb", "miles_up", "good_for", "terrain_class"):
            self.assertIsNone(empty[name], name)

    def test_the_published_climb_counts_when_none_is_measured(self):
        for given, want in (
            ({"climb_published_ft": 3100}, {"ft": 3100, "from": "published"}),
            ({"climb_measured_ft": None, "climb_published_ft": None}, None),
        ):
            with self.subTest(given):
                found = parsed(route(**given))[0]
                self.assertEqual(place_weather._route(found.routes[0])["climb"], want)

    def test_the_miles_have_one_decimal(self):
        for given, want in ((2.3456, 2.3), (0.1, 0.1), (3, 3.0), (None, None)):
            with self.subTest(given):
                found = parsed(route(miles_up=given))[0]
                self.assertEqual(place_weather._route(found.routes[0])["miles_up"], want)

    def test_the_sources_that_nobody_opened_are_counted(self):
        source = ONE["routes"][0]["sources"][0]
        given = [source, {**source, "opened": False}, {**source, "opened": False}]
        found = parsed(route(sources=given))[0].routes[0]
        self.assertEqual(place_weather._route(found)["sources_not_opened"], 2)

    def test_five_whole_dates_of_each_forecast(self):
        place = self.update(ONE)[0]
        days = place["five_days"]
        self.assertEqual([d["date"] for d in days], [d["date"] for d in place["days"][:5]])
        for day in days:
            self.assertEqual(list(day["forecasts"]), list(rules.CENTERS))
        # The fresh snow is of the date and the two before it, in each forecast by itself.
        last, sums = days[2], []
        for center in rules.CENTERS:
            if last["forecasts"][center] is not None:
                sums.append(sum(d["forecasts"][center]["snow_in"] for d in days[:3]))
        fresh = last["fresh_snow_in"]
        self.assertEqual(fresh["centers"], len(sums))
        self.assertGreater(fresh["high"], 0)
        self.assertAlmostEqual(fresh["low"], min(sums), delta=0.3)
        self.assertAlmostEqual(fresh["high"], max(sums), delta=0.3)
        self.assertIsNotNone(days[0]["fresh_snow_in"])

    def test_the_gusts_of_the_five_days_are_the_gusts(self):
        for given, want in ((80, {50}), (None, {None})):

            def answers(url, given=given):
                made = sample.answers(url)
                if "/v1/forecast" in url and not sample.is_past(url):
                    for row in made:
                        hours = len(row["hourly"]["time"])
                        row["hourly"]["wind_gusts_10m"] = [given] * hours
                return made

            self.newest = place_weather.Newest(lambda seconds: None)
            with self.subTest(given):
                days = self.update(ONE, answers=answers)[0]["five_days"]
                votes = [v for d in days for v in d["forecasts"].values() if v is not None]
                self.assertEqual({v["gust_mph"] for v in votes}, want)
                self.assertNotIn(None, {v["snow_in"] for v in votes})

    def test_a_forecast_that_is_not_there_is_null(self):
        canada = [m.name for m in open_meteo.MODELS if m.center == "canada"]

        def answers(url):
            if any(f"models={name}&" in url for name in canada):
                raise SourceError("http_500")
            return sample.answers(url)

        with self.assertLogs(level=logging.WARNING):
            day = self.update(ONE, answers=answers)[0]["five_days"][0]
        self.assertIsNone(day["forecasts"]["canada"])
        self.assertIsNotNone(day["forecasts"]["ecmwf"])
        self.assertEqual(day["fresh_snow_in"]["centers"], 4)

    def test_the_past_is_read_one_time_a_day_and_is_in_each_answer(self):
        self.assertEqual(len(self.update(ONE)[0]["past"]["days"]), 21)
        self.assertEqual([count(u) for u in past_urls(self.fetcher)], [1])
        place = self.update(ONE, at=NOW + timedelta(hours=3))[0]
        self.assertEqual(past_urls(self.fetcher), [])
        self.assertEqual(len(place["past"]["days"]), 21)

    def test_without_the_past_the_forecast_is_there(self):
        for error in (SourceError("http_500"), RuntimeError("a fault")):

            def answers(url, error=error):
                if sample.is_past(url):
                    raise error
                return sample.answers(url)

            self.newest = place_weather.Newest(lambda seconds: None)
            with self.subTest(error), self.assertLogs(level=logging.WARNING):
                place = self.update(ONE, answers=answers)[0]
                self.assertIsNone(place["past"])
                self.assertIsNotNone(place["five_days"][0]["fresh_snow_in"])

    def test_no_past_is_asked_for_when_the_app_stops(self):
        stops = iter((False, True))
        self.newest = place_weather.Newest(lambda seconds: next(stops))
        self.assertIsNone(self.update(ONE)[0]["past"])
        self.assertEqual(past_urls(self.fetcher), [])

    def test_a_new_place_leaves_the_others_as_they_were(self):
        alone = self.update(ONE)[0]
        both = self.update(ONE, {**TWO, "area": "New"}, at=NOW)
        self.assertEqual(json.dumps(both[0]), json.dumps(alone))


if __name__ == "__main__":
    unittest.main()
