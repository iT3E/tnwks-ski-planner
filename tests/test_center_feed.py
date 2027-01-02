"""The reader of the forecast (ski_planner/center_feed.py). No request leaves
the test. Each answer is made by hand: the center, the zones, the names and the
levels are invented."""

import importlib
import importlib.util
import json
import random
import sys
import unittest
from copy import deepcopy
from datetime import date, datetime, timedelta

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON, ROOT

from ski_planner import center_feed
from ski_planner.backcountry import cautions, danger, feed, shared, view
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.feed import Center, FeedError
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.backcountry.view import Settings
from ski_planner.fetch import Fetcher, SourceError
from ski_planner.skiday import MOUNTAIN_TIME

SAMPLE = Center("sample", "SAMPLE", "Sample Avalanche Center")
HOUR = timedelta(hours=1)
SECRET = "Sample Forecaster"


def layer(**levels) -> dict:
    features = [
        {
            "type": "Feature",
            "id": number,
            "properties": {
                "name": f"zone-{name}",
                "center_id": "SAMPLE",
                "danger_level": level,
                "travel_advice": "Generally safe",
            },
        }
        for number, (name, level) in enumerate(levels.items(), 1)
    ]
    other = {"id": 99, "properties": {"name": "zone-p", "center_id": "OTHER", "danger_level": 1}}
    return {"type": "FeatureCollection", "features": [other, *features]}


def product(number=1, lower=1, middle=2, upper=3, **changes) -> dict:
    return {
        "product_type": "forecast",
        "status": "published",
        "author": SECRET,
        "bottom_line": f"Text of the center by {SECRET}",
        "published_time": (NOW - 2 * HOUR).isoformat(),
        "expires_time": (NOW + 22 * HOUR).isoformat(),
        "danger": [
            {"valid_day": "current", "lower": lower, "middle": middle, "upper": upper},
            {"valid_day": "tomorrow", "lower": 1, "middle": 1, "upper": 1},
        ],
        "avalanche_center": {"id": "SAMPLE", "name": "x"},
        "forecast_zone": [{"id": number, "name": "x", "url": "https://example.org/sample"}],
        **changes,
    }


class Fake:
    """Answers by the end of the address. An exception is raised."""

    def __init__(self, layer, *products):
        self.answers, self.asked = {"/SAMPLE": layer}, []
        for number, answer in enumerate(products, 1):
            self.answers[f"zone_id={number}"] = answer

    def get_json(self, url):
        self.asked.append(url)
        answer = next(a for end, a in self.answers.items() if url.endswith(end))
        if isinstance(answer, Exception):
            raise answer
        return deepcopy(answer)


def update(fake, copy=None, wanted=("zone-p",), now=NOW, setting=ON, **more):
    return center_feed.update(setting, fake, copy, wanted, now, center=SAMPLE, **more)


def at_page(copy, now):
    """The copy as forecast_store.for_page gives it: with the latest time that it can be."""
    return copy and {**copy, "latest_now": now.isoformat()}


def zone(highest=3):
    return feed.Zone(1, "zone-p", highest)


class Reading(unittest.TestCase):
    def test_each_band_is_unchanged_with_its_credit(self):
        copy = update(Fake(layer(p=3), product()))
        self.assertEqual(copy["faults"], {})
        found = feed.levels(json.loads(json.dumps(copy)), DAY)
        self.assertEqual(
            [(x.zone, x.band, x.danger, x.rating) for x in found],
            [
                ("zone-p", "below_treeline", 1, "Low"),
                ("zone-p", "near_treeline", 2, "Moderate"),
                ("zone-p", "above_treeline", 3, "Considerable"),
            ],
        )
        for x in found:
            self.assertEqual((x.center_name, x.link), (SAMPLE.name, "https://example.org/sample"))
            self.assertEqual((x.issued, x.valid_to), (NOW - 2 * HOUR, NOW + 22 * HOUR))
            self.assertEqual(x.read_at, NOW)

    def test_no_name_and_no_text_of_the_center_is_copied(self):
        text = json.dumps(update(Fake(layer(p=3), product())))
        for word in (SECRET, "Text of the center", "Generally safe", "author", "tomorrow"):
            self.assertNotIn(word, text)

    def test_an_answer_that_gives_no_level(self):
        day = product()["danger"][0]
        for change, code in (
            ({"product_type": "summary"}, "not_a_forecast"),
            ({"status": "draft"}, "not_published"),
            ({"avalanche_center": {"id": "OTHER"}}, "other_center"),
            ({"avalanche_center": None}, "other_shape"),
            ({"forecast_zone": []}, "other_zone"),
            ({"forecast_zone": [{"id": 2, "url": "https://example.org"}]}, "other_zone"),
            ({"forecast_zone": [{"id": 1, "url": ""}]}, "credit_missing"),
            ({"forecast_zone": [{"id": 1, "url": "http://example.org"}]}, "credit_missing"),
            ({"danger": []}, "no_single_current_rating"),
            ({"danger": [day, day]}, "no_single_current_rating"),
            ({"danger": [{**day, "valid_day": "tomorrow"}]}, "no_single_current_rating"),
            ({"danger": None}, "other_shape"),
            ({"published_time": None}, "time_unreadable"),
            ({"published_time": "2027-01-16T02:00:00"}, "time_unreadable"),
            ({"expires_time": "soon"}, "time_unreadable"),
            ({"expires_time": (NOW - 3 * HOUR).isoformat()}, "time_unreadable"),
        ):
            with self.assertRaises(FeedError) as caught:
                feed.reading(product(**change), zone(), SAMPLE, NOW)
            self.assertEqual(str(caught.exception), code, change)
        for bad in (None, [], "x", 1):
            with self.assertRaises(FeedError):
                feed.reading(bad, zone(), SAMPLE, NOW)

    def test_a_missing_or_strange_band_never_becomes_a_low_level(self):
        for value, expected in (
            (None, None),
            (6, None),
            (True, None),
            (1.0, None),
            ("1", None),
            (0, 0),
            (-1, 0),
        ):
            found = feed.reading(product(lower=value), zone(), SAMPLE, NOW)["ratings"]
            self.assertEqual(found["lower"]["danger"], expected, value)
            self.assertEqual(found["upper"]["danger"], 3)

    def test_a_higher_level_on_the_map_gives_no_level(self):
        for number in (4, 5):
            copy = update(Fake(layer(p=number), product()))
            self.assertEqual(copy["readings"][0]["map_danger"], number)
            found = feed.levels(copy, DAY)
            self.assertEqual({x.danger for x in found}, {None})
            self.assertTrue(all(danger.may_be_high(x, DAY, NOW) for x in found))
            self.assertFalse(any(danger.may_be_shown(x, NOW) for x in found))
        for lower in (-1, 0, 2, 3):
            self.assertIsNone(feed.reading(product(), zone(lower), SAMPLE, NOW)["map_danger"])
        for bad in (9, None, "3", 3.0, True):
            with self.assertRaises(FeedError):
                feed.reading(product(), zone(bad), SAMPLE, NOW)

    def test_a_high_of_the_day_before_has_no_level_and_still_counts(self):
        long = product(upper=4, expires_time=(NOW + 72 * HOUR).isoformat())
        found = feed.levels(update(Fake(layer(p=4), long)), DAY + timedelta(days=1))
        self.assertEqual(
            [(x.band, x.danger, x.rating) for x in found], [("above_treeline", None, "High")]
        )

    def test_a_rating_counts_for_one_ski_day(self):
        """The end time is three days later, and the second day has no level."""
        long = product(expires_time=(NOW + 72 * HOUR).isoformat())
        copy = update(Fake(layer(p=3), long))
        self.assertEqual(len(feed.levels(copy, DAY)), 3)
        self.assertEqual(feed.levels(copy, DAY + timedelta(days=1)), [])

    def test_the_ski_day_of_an_issue_time(self):
        for hour, minute, expected in (
            (0, 5, 16),
            (7, 0, 16),
            (7, 1, 16),
            (16, 59, 16),
            (17, 0, 17),
            (18, 0, 17),
        ):
            issued = datetime(2027, 1, 16, hour, minute, tzinfo=MOUNTAIN_TIME)
            self.assertEqual(feed.last_ski_day(issued), date(2027, 1, expected))


class Update(unittest.TestCase):
    def test_off_makes_no_request_and_keeps_no_copy(self):
        copy = update(Fake(layer(p=3), product()))
        for setting in (Settings(), Settings(terrain_class=True)):
            fake = Fake(layer(p=3), product())
            self.assertIsNone(update(fake, copy, setting=setting))
            self.assertEqual(fake.asked, [])

    def test_one_read_for_each_update(self):
        fake = Fake(layer(p=3, q=3), product(), product(2))
        copy = update(fake, wanted=("zone-p", "zone-q"))
        self.assertEqual(len(fake.asked), 3)
        for hours in (0, 1, 2.8):
            again = update(fake, copy, ("zone-p", "zone-q"), NOW + hours * HOUR)
            self.assertEqual(again, copy)
        self.assertEqual(len(fake.asked), 3)
        update(fake, copy, ("zone-p", "zone-q"), NOW + 3 * HOUR - timedelta(minutes=5))
        self.assertEqual(len(fake.asked), 6)

    def test_a_failed_read_also_waits(self):
        fake = Fake(SourceError("http_429"))
        copy = update(fake)
        update(fake, copy, now=NOW + HOUR)
        self.assertEqual(len(fake.asked), 1)

    def test_no_place_no_request(self):
        fake = Fake(layer(p=3), product())
        self.assertEqual(update(fake, wanted=())["readings"], [])
        self.assertEqual(fake.asked, [])

    def test_no_answer_keeps_the_old_reading_with_its_old_time(self):
        copy = update(Fake(layer(p=3), product()))
        later = NOW + 3 * HOUR
        for fake in (
            Fake(SourceError("timeout")),
            Fake(layer(p=3), SourceError("http_503")),
        ):
            after = update(fake, copy, now=later)
            self.assertEqual(after["readings"], copy["readings"])
            self.assertEqual(set(after["faults"]), {"zone-p"})
            self.assertEqual(after["tried_at"], later.isoformat())

    def test_an_answer_with_no_level_removes_the_old_reading(self):
        copy = update(Fake(layer(p=3), product()))
        for fake in (
            Fake({"features": None}),
            Fake(layer(q=3), product()),
            Fake(layer(p=3), product(product_type="summary")),
        ):
            after = update(fake, copy, now=NOW + 3 * HOUR)
            self.assertEqual(after["readings"], [])
            self.assertEqual(set(after["faults"]), {"zone-p"})

    def test_an_old_high_stays_when_the_new_answer_is_unreadable(self):
        old = update(Fake(layer(p=4), product(upper=4)))
        later = NOW + 3 * HOUR
        for fake in (
            Fake({"features": None}),
            Fake(layer(q=3), product()),
            Fake(layer(p=3), product(product_type="summary")),
            Fake(layer(p=3), product(expires_time="soon")),
            Fake(layer(p=3), product(upper=None)),
        ):
            copy = json.loads(json.dumps(update(fake, old, now=later)))
            self.assertEqual([x["ratings"]["upper"]["danger"] for x in copy["held"]], [4])
            levels = feed.levels(at_page(copy, later), DAY)
            self.assertIn("newest_forecast_not_read", {danger.fault(x, DAY, later) for x in levels})
            self.assertTrue(any(danger.may_be_high(x, DAY, later) for x in levels))
            # It stays through the next failures, and also when it is not yet time.
            again = update(Fake(SourceError("timeout")), copy, now=later + 3 * HOUR)
            self.assertEqual(again["held"], copy["held"])
            self.assertEqual(update(fake, copy, now=later + HOUR)["held"], copy["held"])
            # A readable answer removes it, and so does its end time.
            good = update(Fake(layer(p=2), product(upper=2)), copy, now=later + 3 * HOUR)
            self.assertEqual((good["held"], len(good["readings"])), ([], 1))
            self.assertEqual(update(fake, copy, now=NOW + 22 * HOUR)["held"], [])

    def test_the_keep_time_does_not_remove_a_high_that_is_not_over(self):
        old = update(Fake(layer(p=4), product(upper=4)))
        fake = Fake(SourceError("timeout"))
        copy = update(fake, old, now=NOW + 7 * HOUR, keep=6 * HOUR)
        self.assertEqual((copy["readings"], len(copy["held"])), ([], 1))

    def test_a_held_high_with_a_wrong_end_time_ends_after_72_hours(self):
        """Its end time is years away. It counts until 72 hours after its issue
        time, in the copy and on a page that reads an old copy."""
        far = (NOW + 9000 * HOUR).isoformat()
        issued, second = NOW - 2 * HOUR, timedelta(seconds=1)
        old = update(Fake(layer(p=4), product(upper=4, expires_time=far)))
        broken = Fake(SourceError("timeout"))
        held = update(broken, old, now=NOW + 60 * HOUR)
        self.assertEqual(len(held["held"]), 1)
        last = issued + 72 * HOUR
        for now, counts in ((last, True), (last + second, False)):
            day = now.astimezone(MOUNTAIN_TIME).date()
            levels = feed.levels(at_page(held, now), day)
            self.assertEqual(any(danger.may_be_high(x, day, now) for x in levels), counts)
            self.assertEqual(len(update(broken, held, now=now)["held"]), int(counts))
            # Its place has no level in both cases: it never becomes better.
            self.assertNotIn(None, {danger.fault(x, day, now) for x in levels})

    def test_a_high_of_the_newest_answer_counts_until_its_own_end(self):
        far = (NOW + 9000 * HOUR).isoformat()
        copy = update(Fake(layer(p=4), product(upper=4, expires_time=far)))
        now = NOW + 80 * HOUR
        day = now.astimezone(MOUNTAIN_TIME).date()
        self.assertTrue(any(danger.may_be_high(x, day, now) for x in feed.levels(copy, day)))

    def test_an_old_reading_leaves_the_copy(self):
        copy = update(Fake(layer(p=3), product()))
        fake = Fake(SourceError("timeout"))
        keep = 6 * HOUR
        self.assertEqual(len(update(fake, copy, now=NOW + 6 * HOUR, keep=keep)["readings"]), 1)
        self.assertEqual(update(fake, copy, now=NOW + 7 * HOUR, keep=keep)["readings"], [])

    def test_the_keep_time(self):
        self.assertEqual(center_feed.keep_time({}), 48 * HOUR)
        self.assertEqual(center_feed.keep_time({"AVALANCHE_KEEP_HOURS": "6"}), 6 * HOUR)
        for bad in ("5", "169", "x", "-6", "6.5"):
            with self.assertRaises(ValueError):
                center_feed.keep_time({"AVALANCHE_KEEP_HOURS": bad})

    def test_no_level_and_no_zone_in_the_log(self):
        fake = Fake(layer(p=3, q=3), product(), product(2, status="draft"))
        with self.assertLogs("ski_planner", "DEBUG") as logs:
            update(fake, wanted=("zone-p", "zone-q"))
        text = "\n".join(logs.output)
        self.assertIn("1 of 2 zones", text)
        self.assertIn("not_published", text)
        for word in ("zone-p", "zone-q", "Considerable", SECRET):
            self.assertNotIn(word, text)

    def test_only_the_known_host_with_our_own_name(self):
        asked = []

        def opened(request, timeout):
            asked.append(request)
            raise OSError

        fetcher = Fetcher(
            {center_feed.HOST},
            api_hosts={center_feed.HOST},
            open_=opened,
            sleep=lambda _: None,
        )
        with self.assertLogs("ski_planner"):
            center_feed.update(ON, fetcher, None, ("x",), NOW)
        self.assertEqual({r.host for r in asked}, {"api.avalanche.org"})
        self.assertTrue(asked[0].get_header("User-agent").startswith("tnwks-ski-planner/"))


class ToThePage(unittest.TestCase):
    def page(self, copy, now=NOW):
        touches = tuple(Touch("zone-p", band, (SAMPLE.id,)) for band in shared.BANDS)
        place = Place(
            "p", touches, "https://example.org/sample", bands_proven=True, sources_not_read=0
        )
        inputs = Inputs(
            feed.levels(at_page(copy, now), DAY),
            {"p": make.ground()},
            {"p": make.votes(read_at=now)},
        )
        return view.view(ON, [place], lambda: inputs, DAY, now)["places"][0]

    def test_from_the_answer_to_the_page(self):
        item = self.page(update(Fake(layer(p=3), product())))
        self.assertEqual((item["line"]["published"]["danger"], item["rank"]), (3, 1))
        self.assertEqual(
            [(c["band"], c["rating"]) for c in item["line"]["published"]["credits"]],
            [
                ("below_treeline", "Low"),
                ("near_treeline", "Moderate"),
                ("above_treeline", "Considerable"),
            ],
        )

    def test_a_high_on_the_map_stops_the_call(self):
        copy = update(
            Fake(layer(p=4, q=1), product(), product(2, 1, 1, 1)), wanted=("zone-p", "zone-q")
        )
        places = [
            Place(
                n,
                tuple(Touch("zone-" + n, band, (SAMPLE.id,)) for band in shared.BANDS),
                "https://example.org/sample",
                bands_proven=True,
                sources_not_read=0,
            )
            for n in "pq"
        ]
        inputs = Inputs(
            feed.levels(at_page(copy, NOW), DAY),
            {n: make.ground() for n in "pq"},
            {n: make.votes() for n in "pq"},
        )
        found = view.view(ON, places, lambda: inputs, DAY, NOW)
        self.assertEqual(found["call"]["text"], "No call for this day")
        self.assertEqual({x["rank"] for x in found["places"]}, {None})
        self.assertNotIn('"High"', json.dumps(found))

    def test_the_page_says_that_the_newest_forecast_could_not_be_read(self):
        old = update(Fake(layer(p=4), product(upper=4)))
        later = NOW + 3 * HOUR
        copy = update(Fake(layer(p=3), product(status="draft")), old, now=later)
        place = Place(
            "p",
            tuple(Touch("zone-p", band, (SAMPLE.id,)) for band in shared.BANDS),
            "https://example.org/sample",
            bands_proven=True,
            sources_not_read=0,
        )
        ground, votes = {"p": make.ground()}, {"p": make.votes(read_at=later)}
        inputs = Inputs(feed.levels(at_page(copy, later), DAY), ground, votes)
        found = view.view(ON, [place], lambda: inputs, DAY, later)
        self.assertEqual(found["call"]["text"], "No call for this day")
        item = found["places"][0]
        self.assertEqual((item["line"], item["rank"]), (None, None))
        self.assertIn("newest forecast could not be read", item["reasons"][0]["text"])
        self.assertEqual(item["not_placed"]["sources"][0]["band"], "above_treeline")
        self.assertNotIn('"High"', json.dumps(found))

    def test_no_data_is_never_a_low_level(self):
        good = update(Fake(layer(p=3), product()))
        broken = deepcopy(good)
        del broken["readings"][0]["link"]
        for copy, now in (
            (None, NOW),
            (broken, NOW),
            (good, NOW + 6 * HOUR + timedelta(seconds=1)),
            (update(Fake(layer(p=3), product(lower=None))), NOW),
            (update(Fake(layer(p=3), product(lower=-1))), NOW),
        ):
            item = self.page(copy, now)
            self.assertEqual((item["line"], item["rank"]), (None, None))
            self.assertTrue(item["reasons"])


SAMPLE_FILE = ROOT / "examples" / "forecast-copy-sample.json"


PQ = ("zone-p", "zone-q")
LOW_Q = product(2, 1, 1, 1)


def no_products_key(**bands) -> dict:
    """A forecast whose key for the danger has another name."""
    found = product()
    found.pop("danger")
    return {**found, "levels": [{"valid_day": "current", **bands}]}


# A warning is over only when this is the whole text. Each of these says more.
NOT_OVER = (
    "The avalanche warning has expired and a new one is in effect.",
    "Avalanche warning expired. A new warning has been issued for today.",
    "The avalanche warning has expired for the coast. It is in effect for this zone.",
    "Avalanche warning ended up being extended through Sunday.",
    "Avalanche warning has expired? No, it is in force.",
    "Do not think the avalanche warning has ended.",
    "Avalanche warning expired; the special bulletin is in force, stay off all slopes.",
    # One word more, one sentence more, or another sign.
    "Avalanche warning has expired?",
    "Avalanche warning has expired&quest;",
    "Avalanche warning has expired&#63;",
    "Avalanche warning has expired...",
    "Avalanche warning has expired today",
    "Avalanche warning has not expired",
    "Has the avalanche warning expired",
    "The avalanche warning has expired. It is back.",
    "The avalanche warning has expired. The avalanche warning has expired.",
    "Avalanche warning expired 4",
    # Words in < and >, as a tag or to be read, and signs that are not of our letters.
    "The avalanche warning has expired <a new one is in effect>",
    "The avalanche warning <for the coast only> has expired",
    "The avalanche warning has expired &#60;a new one is in effect&#62;",
    "The avalanche warning has expired &#x3c;a new one is in effect&#x3e;",
    "The avalanche warning has expired &lt;a new one is in effect&gt;",
    '<img src="a.png" alt="A new one is in effect">The avalanche warning has expired',
    '<a href="/a" title="A new one is in effect">The avalanche warning has expired</a>',
    '<p title="A new one is in effect">The avalanche warning has expired</p>',
    "<b a new one is in effect>The avalanche warning has expired</b>",
    "The avalanche warning has expired <!-- a new one is in effect -->",
    "The avalanche warning has expired <",
    "The avalanche warning has expired >",
    "The avalanche warning has expired &amp;",
    "The avalanche warning has expired \u2260",
    "The avalanche warning has expired \u2014",
    "The avalanche warning has e\u0301xpired",
    "The avalanche warning has expired\u200b",
    # Calm for a reader. They stop the call too, and that is accepted.
    "The avalanche warning has expired&nbsp;",
    "The avalanche warning has expired\xa0",
    "No, the avalanche warning has expired.",
    "The avalanche warning is over, and the danger is moderate.",
    "The avalanche watch ended and the danger is low.",
)


class NoAnswerLosesAHigh(unittest.TestCase):
    """No failed, old, odd or renamed answer loses or lowers a High without a
    word. Place q is Low, with all of its data."""

    LATER = NOW + 3 * HOUR

    def setUp(self):
        self.old = update(Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q), wanted=PQ)

    def page(self, copy, now=LATER):
        places = [
            Place(
                n,
                tuple(Touch("zone-" + n, band, (SAMPLE.id,)) for band in shared.BANDS),
                "https://example.org/sample",
                bands_proven=True,
                sources_not_read=0,
            )
            for n in "pq"
        ]
        copy = at_page(copy, now)
        inputs = Inputs(
            feed.levels(json.loads(json.dumps(copy)), DAY),
            {n: make.ground() for n in "pq"},
            {n: make.votes(read_at=now) for n in "pq"},
            zones_on_map=feed.zones_on_map(json.loads(json.dumps(copy))),
            ended=feed.ended(json.loads(json.dumps(copy))),
        )
        return view.view(ON, places, lambda: inputs, DAY, now)

    def assert_stops(self, copy, msg=None, now=LATER):
        found = self.page(copy, now)
        self.assertEqual(found["call"]["text"], "No call for this day", msg)
        self.assertEqual({x["rank"] for x in found["places"]}, {None}, msg)

    def item(self, copy, name="p", now=LATER):
        return next(x for x in self.page(copy, now)["places"] if x["id"] == name)

    def assert_no_level_and_no_stop(self, copy, msg=None, now=LATER):
        items = {x["id"]: x for x in self.page(copy, now)["places"]}
        self.assertIsNone(items["p"]["line"], msg)
        self.assertEqual(items["q"]["rank"], 1, msg)

    # F1
    def test_the_map_is_high_and_the_zone_gives_no_answer(self):
        for answer in (
            SourceError("timeout"),
            SourceError("not_json"),
            None,
            {"x": 1},
            product(status="draft"),
            product(product_type="summary", danger=[]),
        ):
            for old in (self.old, None):
                for number in (4, 5):
                    fake = Fake(layer(p=number, q=1), answer, LOW_Q)
                    copy = update(fake, old, PQ, self.LATER)
                    self.assert_stops(copy, (answer, number))
                    # The next update cannot read the map either.
                    again = update(Fake(SourceError("timeout")), copy, PQ, self.LATER + 3 * HOUR)
                    self.assert_stops(again, answer, self.LATER + 3 * HOUR)
            # Higher than the old bands, and below High.
            copy = update(Fake(layer(p=3, q=1), answer, LOW_Q), self.old, PQ, self.LATER)
            self.assert_no_level_and_no_stop(copy, answer)

    def test_a_high_of_the_map_goes_away(self):
        broken = SourceError("timeout")
        copy = update(Fake(layer(p=4, q=1), broken, LOW_Q), self.old, PQ, self.LATER)
        much_later = self.LATER + 3 * HOUR
        good = update(Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q), copy, PQ, much_later)
        self.assertEqual(good["possible_high"], [])
        # The map alone is no answer for a zone that we want.
        half = update(Fake(layer(p=1, q=1), broken, LOW_Q), copy, PQ, much_later)
        self.assert_stops(half, now=much_later)
        for hours, count in ((72, 1), (73, 0)):
            left = update(Fake(broken), copy, PQ, self.LATER + hours * HOUR)["possible_high"]
            self.assertEqual(len(left), count, hours)

    # F2
    def test_only_a_newer_answer_that_is_not_over_removes_a_high(self):
        old = update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), wanted=PQ)
        for issued, expires, stays in (
            (NOW - 5 * HOUR, NOW + 22 * HOUR, True),
            (NOW - HOUR, NOW + HOUR, True),
            (NOW - HOUR, self.LATER, True),
            (NOW + 9 * HOUR, NOW + 22 * HOUR, True),
            (NOW - 2 * HOUR, NOW + 22 * HOUR, False),
            (NOW - HOUR, NOW + 22 * HOUR, False),
        ):
            times = {"published_time": issued.isoformat(), "expires_time": expires.isoformat()}
            fake = Fake(layer(p=1, q=1), product(1, 1, 1, 1, **times), LOW_Q)
            copy = update(fake, old, PQ, self.LATER)
            self.assertEqual(len(copy["held"]), int(stays), (issued, expires))
            if stays:
                self.assert_stops(copy, (issued, expires))

    def test_an_answer_that_the_map_does_not_agree_with_removes_no_high(self):
        old = update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), wanted=PQ)
        fake = Fake(layer(p=3, q=1), product(1, 1, 1, 1), LOW_Q)
        self.assertEqual(len(update(fake, old, PQ, self.LATER)["held"]), 1)

    # J2
    def test_a_newer_forecast_with_no_high_ends_the_old_high(self):
        """The map says 3 and the new forecast 2. They differ, so the place has no
        level. But both are below High, and the forecast came out after the High."""
        high = Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q)
        silent = Fake(layer(p=4, q=1), SourceError("timeout"), LOW_Q)
        after = {"published_time": (NOW + HOUR).isoformat()}
        for first, part in ((high, "held"), (silent, "possible_high")):
            old = update(first, None, PQ, NOW)

            def then(on_map, *bands, now=self.LATER, old=old, **times):
                answer = product(1, *bands, **{**after, **times})
                return update(Fake(layer(p=on_map, q=1), answer, LOW_Q), old, PQ, now)

            copy = then(3, 2, 2, 2)
            self.assertEqual((copy["held"], copy["possible_high"]), ([], []), part)
            self.assert_no_level_and_no_stop(copy, part)
            for name, copy in {
                "a band is empty": then(3, 2, 2, None),
                "a band has no rating": then(3, 2, 2, 0),
                "nobody can read a band": then(3, 2, 2, "2"),
                "the map is High": then(4, 2, 2, 2),
                "it came out before": then(3, 2, 2, 2, published_time=(NOW - HOUR).isoformat()),
                "it came out at that time": then(3, 2, 2, 2, published_time=NOW.isoformat()),
                "it is over": then(3, 2, 2, 2, expires_time=self.LATER.isoformat()),
                "it is not out": then(3, 2, 2, 2, published_time=(NOW + 4 * HOUR).isoformat()),
            }.items():
                self.assert_stops(copy, (part, name))
            # A High in the new forecast shows as its own line.
            item = self.item(then(3, 2, 2, 4))
            self.assertEqual((item["line"]["published"]["word"], item["rank"]), ("High", None))
            # Seen again after that forecast came out: it stays.
            again = update(first, old, PQ, NOW + 3 * HOUR)
            copy = then(3, 2, 2, 2, old=again, now=NOW + 6 * HOUR)
            self.assert_stops(copy, part, NOW + 6 * HOUR)

    # F3
    def test_a_level_of_the_map_that_is_not_a_whole_number(self):
        for number in ("4", 4.0, "5", "High", "4 - High", [4]):
            for answer in (product(1, 1, 1, 1), SourceError("timeout")):
                copy = update(Fake(layer(p=number, q=1), answer, LOW_Q), self.old, PQ, self.LATER)
                self.assert_stops(copy, (number, answer))
        for number in ("1", 1.0, None, True, "Low", 6):
            fake = Fake(layer(p=number, q=1), product(1, 1, 1, 1), LOW_Q)
            copy = update(fake, self.old, PQ, self.LATER)
            self.assert_no_level_and_no_stop(copy, number)
            # N3: with no answer, nobody has said that the zone is below High.
            fake = Fake(layer(p=number, q=1), SourceError("timeout"), LOW_Q)
            copy = update(fake, self.old, PQ, self.LATER)
            self.assert_stops(copy, number)

    def test_a_high_in_an_answer_that_nobody_can_read(self):
        def odd(high):
            day = {"valid_day": "current", "lower": 1, "middle": 1, "upper": high}
            calm = {"valid_day": "current", "lower": 1, "middle": 1, "upper": 1}
            return (
                product(danger=[{"valid_day": "current", "low": 1, "mid": 1, "top": high}]),
                product(danger=[{**day, "valid_day": "today"}]),
                product(danger=[calm, day]),
                product(danger=day),
                product(danger={"current": day}),
                [product(danger=[calm]), product(danger=[day])],
                product(forecast_zone=[{"id": 7, "name": "p north"}], danger=[day]),
                product(expires_time="soon", danger=[day]),
                no_products_key(lower=1, middle=1, upper=high),
            )

        for high in (4, 5, "4", 4.0, "high", "Extreme"):
            for answer in (product(1, 1, 1, high), *odd(high)):
                if answer == product(1, 1, 1, high) and high in (4, 5) and type(high) is int:
                    continue  # that one can be read
                copy = update(Fake(layer(p=1, q=1), answer, LOW_Q), self.old, PQ, self.LATER)
                self.assert_stops(copy, answer)
        for answer in odd(2):
            copy = update(Fake(layer(p=1, q=1), answer, LOW_Q), self.old, PQ, self.LATER)
            self.assert_no_level_and_no_stop(copy, answer)

    def test_texts_and_tomorrow_are_no_possible_high(self):
        text = "High winds move the snow, and the danger is not high on any slope of the zone"
        days = product(1, 1, 1, 1)["danger"]
        days = [{**days[0], "valid_day": "today"}, {**days[1], "upper": 4}]
        answer = product(danger=days, bottom_line=text, danger_text=text)
        copy = update(Fake(layer(p=1, q=1), answer, LOW_Q), self.old, PQ, self.LATER)
        self.assert_no_level_and_no_stop(copy)
        self.assertNotIn(text, json.dumps(copy))
        # N5: a sentence that says High counts, as the word alone does.
        text = "The danger stays high on steep ground above the trees for all of the day"
        answer = product(danger=days, bottom_line="x", danger_text=text)
        copy = update(Fake(layer(p=1, q=1), answer, LOW_Q), self.old, PQ, self.LATER)
        self.assert_stops(copy)
        self.assertNotIn(text, json.dumps(copy))

    def test_a_high_in_a_zone_of_the_map_that_we_do_not_know(self):
        renamed = layer(**{"p north": 4, "q": 1})
        copy = update(Fake(renamed, product(1, 1, 1, 1), LOW_Q), self.old, PQ, self.LATER)
        self.assert_stops(copy)
        nameless = layer(p=1, q=1, x=4)
        nameless["features"][3]["properties"]["name"] = None
        copy = update(Fake(nameless, product(1, 1, 1, 1), LOW_Q), self.old, PQ, self.LATER)
        self.assert_stops(copy)
        # With both zones read, a High somewhere else is not theirs.
        fake = Fake(layer(p=1, q=1, x=4), product(1, 1, 1, 1), LOW_Q)
        found = self.page(update(fake, self.old, PQ, self.LATER))
        self.assertEqual([x["rank"] for x in found["places"]], [1, 1])

    def test_a_zone_that_stands_twice_on_the_map(self):
        for first, second in ((1, 4), (4, 1)):
            twice = layer(p=first, q=1, x=second)
            twice["features"][3]["properties"]["name"] = "zone-p"
            copy = update(Fake(twice, product(1, 1, 1, 1), LOW_Q), self.old, PQ, self.LATER)
            self.assertEqual(copy["faults"]["zone-p"], "zone_twice")
            self.assert_stops(copy)

    def test_a_high_of_another_center_is_not_ours(self):
        other = layer(p=1, q=1)
        other["features"][0]["properties"]["danger_level"] = 5
        copy = update(Fake(other, product(1, 1, 1, 1), LOW_Q), self.old, PQ, self.LATER)
        self.assertEqual(copy["possible_high"], [])

    # F4
    def test_a_forecast_of_the_day_says_nothing_on_tomorrow(self):
        day = datetime(2027, 1, 15, tzinfo=MOUNTAIN_TIME)
        for hour, minute, counts in (
            (6, 59, False),
            (7, 1, False),
            (12, 0, False),
            (16, 59, False),
            (17, 0, True),
            (18, 0, True),
        ):
            issued = day.replace(hour=hour, minute=minute)
            times = {
                "published_time": issued.isoformat(),
                "expires_time": (day + timedelta(days=1, hours=18)).isoformat(),
            }
            low = product(1, 1, 1, 1, **times)
            items = self.page(update(Fake(layer(p=1, q=1), low, LOW_Q), wanted=PQ), NOW)["places"]
            line = {x["id"]: x for x in items}["p"]["line"]
            self.assertEqual(line is not None, counts, (hour, minute))
            high = product(1, 1, 1, 4, **times)
            copy = update(Fake(layer(p=4, q=1), high, LOW_Q), wanted=PQ)
            self.assertEqual(
                self.page(copy, NOW)["call"]["text"] == "No call for this day", not counts
            )

    # F5
    def test_a_date_that_no_clock_can_hold(self):
        extreme = "9999-12-31T23:00:00-08:00"
        high = product(2, 1, 1, 4)
        bad = product(1, 1, 1, 1, expires_time=extreme)
        copy = update(Fake(layer(p=1, q=4), bad, high), wanted=PQ)
        self.assertEqual(copy["faults"], {"zone-p": "time_unreadable"})
        self.assertTrue(any(x.danger == 4 for x in feed.levels(copy, DAY)))
        # The same in a copy that is already stored.
        copy = update(Fake(layer(p=1, q=4), product(1, 1, 1, 1), high), wanted=PQ)
        for key in ("issued", "expires", "read_at"):
            for value in (extreme, "0001-01-01T00:00:00+08:00", "x", None):
                broken = json.loads(json.dumps(copy))
                broken["readings"][0][key] = value
                self.assertTrue(any(x.danger == 4 for x in feed.levels(broken, DAY)), value)
                after = update(Fake(SourceError("timeout")), broken, PQ, self.LATER)
                self.assertTrue(any(x.danger == 4 for x in feed.levels(after, DAY)), value)
        own = product(1, 1, 1, 4, expires_time=extreme)
        self.assert_stops(update(Fake(layer(p=1, q=1), own, LOW_Q), wanted=PQ), now=NOW)

    # F6
    def test_one_name_for_the_center(self):
        self.assertEqual(center_feed.NWAC.id, shared.NWAC)
        # The register of places writes this name into its files.
        self.assertEqual(shared.NWAC, "nwac")
        self.assertEqual(center_feed.NWAC.feed_id, "NWAC")
        copy = update(Fake(layer(p=3), product()))
        self.assertEqual({x.center for x in feed.levels(copy, DAY)}, {SAMPLE.id})
        if importlib.util.find_spec("ski_planner.places"):
            places = importlib.import_module("ski_planner.places")
            self.assertIn(shared.NWAC, places.AVALANCHE_CENTERS)

    def test_an_answer_with_an_empty_band_removes_no_high(self):
        high = update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), wanted=PQ)
        times = {
            "published_time": self.LATER.isoformat(),
            "expires_time": (self.LATER + 20 * HOUR).isoformat(),
        }
        calm = product(1, 1, 1, 1, **times)
        self.assertEqual(self.after(high, calm)["held"], [])
        empty = product(1, 1, 1, None, **times)
        self.assertEqual(len(self.after(high, empty)["held"]), 1)
        self.assert_stops(self.after(high, empty))

    def test_an_old_low_does_not_come_back_before_the_next_request(self):
        """The map went up to Considerable and the zone gives no answer."""
        copy = update(
            Fake(layer(p=3, q=1), SourceError("timeout"), LOW_Q), self.old, PQ, self.LATER
        )
        self.assert_no_level_and_no_stop(copy)
        for hours in (1, 2):
            now = self.LATER + hours * HOUR
            copy = update(Fake(None), copy, PQ, now)
            self.assert_no_level_and_no_stop(copy, hours, now)
        now = self.LATER + 3 * HOUR
        copy = update(Fake(SourceError("timeout")), copy, PQ, now)
        self.assertIsNone(self.item(copy, now=now)["line"])

    def test_a_high_on_the_map_outlives_the_old_forecast(self):
        """17:30: the map has the new High. The zone still gives the forecast that
        ends at 18:00, or it gives no answer."""
        at = NOW - 2.5 * HOUR
        ends = {
            "published_time": (at - 23 * HOUR).isoformat(),
            "expires_time": (at + HOUR / 2).isoformat(),
        }
        low_q = product(2, 1, 1, 1, published_time=(at - HOUR / 6).isoformat())
        low, high = product(1, 1, 1, 1, **ends), product(1, 4, 4, 4, **ends)
        for old, level, answer in ((low, 1, low), (high, 4, SourceError("timeout"))):
            copy = update(Fake(layer(p=level, q=1), old, low_q), None, PQ, at - 3 * HOUR)
            copy = update(Fake(layer(p=4, q=1), answer, low_q), copy, PQ, at)
            for now in (at, NOW - HOUR, NOW):
                self.assert_stops(copy, (level, now), now)

    def test_a_high_on_the_map_outlives_the_old_high(self):
        """17:30: the map has the new High. The zone still gives the old High, which
        ends at 18:00, and no request fails."""
        at = NOW - 2.5 * HOUR
        old = {
            "published_time": (at - 23 * HOUR).isoformat(),
            "expires_time": (at + HOUR / 2).isoformat(),
        }
        low_q = product(2, 1, 1, 1, published_time=(at - HOUR / 6).isoformat())
        copy = update(Fake(layer(p=4, q=1), product(1, 4, 4, 4, **old), low_q), None, PQ, at)
        for now in (at, NOW - HOUR, NOW):
            copy = update(Fake(None), copy, PQ, now)
            self.assert_stops(copy, now, now)

    def test_a_high_on_the_map_outlives_a_high_that_ends_during_the_ski_day(self):
        noon = NOW + 16 * HOUR
        for hours in (15, 9, 1):  # the last read before noon
            at = noon - hours * HOUR
            low_q = product(2, 1, 1, 1, expires_time=(NOW + 30 * HOUR).isoformat())
            high = product(1, 4, 4, 4, expires_time=noon.isoformat())
            copy = update(Fake(layer(p=4, q=1), high, low_q), None, PQ, at)
            for now in (at, noon - HOUR / 2, noon, noon + HOUR):
                self.assert_stops(copy, (hours, now), now)

    # J1
    def test_a_late_end_time_does_not_hold_back_the_high_of_the_map(self):
        """The High was issued at 17:00 for the next day and ends 6 days later. After
        its last read the zone is silent, and the map says Moderate. Its own High
        ends 72 hours after the issue time, and the High of the map takes over."""
        issued = NOW - 3 * HOUR
        times = {
            "published_time": issued.isoformat(),
            "expires_time": (issued + 145 * HOUR).isoformat(),
        }
        seen = issued + 71 * HOUR
        silent = SourceError("timeout")
        for level in (2, 4):
            copy = update(
                Fake(layer(p=4, q=1), product(1, 1, 1, 4, **times), LOW_Q), None, PQ, seen
            )
            (item,) = copy["possible_high"]
            self.assertEqual(item["until"], (issued + 72 * HOUR).isoformat())
            for hours in range(3, 70, 3):
                now = seen + hours * HOUR
                local = now.astimezone(MOUNTAIN_TIME)
                ski_day = local.date() + timedelta(days=local.hour >= 17)
                copy = update(Fake(layer(p=level, q=1), silent, LOW_Q), copy, PQ, now)
                words = [x.rating for x in feed.levels(copy, ski_day) if x.newest_not_read]
                self.assertIn("High", words, (level, hours))

    def test_a_high_that_covers_the_ski_day_keeps_its_line(self):
        copy = update(Fake(layer(p=4, q=1), product(1, 4, 4, 4), LOW_Q), None, PQ, NOW)
        (item,) = copy["possible_high"]
        self.assertEqual(item["until"], copy["readings"][0]["expires"])
        self.assertEqual(self.item(copy, now=NOW)["line"]["published"]["word"], "High")
        self.assertEqual(len(feed.levels(copy, DAY)), 6)
        for wrong in ("no time", 5, "0001-01-01T00:00:00+14:00"):
            item["until"] = wrong  # nobody can read it, so the High counts
            self.assertEqual(len(feed.levels(copy, DAY)), 7, wrong)

    def test_a_lower_level_on_the_map_does_not_replace_a_possible_high(self):
        """The random test found this. The zone has given no answer since the High,
        and now the map is lower, but still higher than the old reading."""
        copy = update(Fake(layer(p=4, q=1), {"x": 1}, LOW_Q), self.old, PQ, self.LATER)
        now = self.LATER + 3 * HOUR
        # One band is not readable, so this forecast does not clear the High.
        copy = update(Fake(layer(p=2, q=1), product(1, 1, 1, "2"), LOW_Q), copy, PQ, now)
        self.assert_stops(copy, "one band", now)
        now += 3 * HOUR
        copy = update(Fake(layer(p=2, q=1), SourceError("timeout"), LOW_Q), copy, PQ, now)
        self.assert_stops(copy, "no answer", now)

    def test_a_possible_high_stays_between_two_updates(self):
        for fake in (
            Fake(layer(p=4, q=1), SourceError("timeout"), LOW_Q),
            Fake(layer(p=1, q=1), {"danger": "High"}, LOW_Q),
        ):
            copy = update(fake, self.old, PQ, self.LATER)
            for hours in (1, 2):
                now = self.LATER + hours * HOUR
                copy = update(Fake(None), copy, PQ, now)
                self.assertEqual(len(copy["possible_high"]), 1)
                self.assert_stops(copy, hours, now)

    def test_a_band_or_a_day_that_we_do_not_know(self):
        def answer(*more, **bands):
            days = product(1, 1, 1, 1)["danger"]
            return product(danger=[{**days[0], **bands}, days[1], *more])

        for high in (4, "High", "4"):
            for odd in (
                answer(alpine=high),
                answer({"valid_day": "today", "lower": high, "middle": 1, "upper": 1}),
                answer({"valid_day": None, "lower": high}),
                answer({"lower": high}),
            ):
                self.assert_stops(self.after(self.old, odd), odd["danger"])
        # Below High it gives no level, and it does not stop the call.
        copy = self.after(self.old, answer(alpine=3))
        self.assertEqual(copy["faults"], {"zone-p": "band_not_known"})
        self.assert_no_level_and_no_stop(copy)
        copy = self.after(self.old, answer({"valid_day": "today", "lower": 2}))
        self.assertEqual(copy["faults"], {"zone-p": "day_not_known"})
        self.assert_no_level_and_no_stop(copy)
        # A part with no value, or a number of the row, is no band.
        copy = self.after(self.old, answer(alpine=None, id=4, zone_id=5))
        self.assertEqual(copy["faults"], {})
        self.assertEqual(self.item(copy)["rank"], 1)

    def test_more_fields_beside_the_bands(self):
        def answer(**more):
            days = product(1, 2, 3, 3)["danger"]
            return product(danger=[{**days[0], **more}, days[1]])

        layer_3 = layer(p=3, q=1)
        plain = (None, "", "  ", [], {}, True, False, "2027-01-16", "2027-01-16T12:00:00Z")
        for value in (*plain, "2027-01-16 12:00", "2027-01-16T12:00:00.5+00:00"):
            copy = update(Fake(layer_3, answer(alpine=value), LOW_Q), None, PQ, NOW)
            self.assertEqual(copy["faults"], {}, value)
            self.assertEqual(self.item(copy, now=NOW)["line"]["published"]["word"], "Considerable")
        refused = (1, 0, 2.5, float("nan"), [1], ["x"], {"a": None}, "1", "2027", "16 January")
        scale = ("Low", "moderate", "CONSIDERABLE", "very high", "low-angle", "x Extreme x")
        odd = ("2027-13-45", "2027-01-16 High", "\u0663")
        # J3: the list says what is allowed. No other text is, also a harmless one.
        words = ("four", "IV", "red", "highest", "HighDanger", "severe", "published")
        # A Greek or a Cyrillic letter, one with no width, and one of full width.
        words += ("\u0397igh", "H\u0456gh", "Hi\u200bgh", "\u200b", "\uff28igh")
        words += ("\u0662\u0660\u0662\u0667-01-16", "2027-01-16T04", "2027-01-16x12:00")
        for value in (*refused, *scale, *odd, *words):
            copy = update(Fake(layer_3, answer(alpine=value), LOW_Q), None, PQ, NOW)
            self.assertEqual(copy["faults"], {"zone-p": "band_not_known"}, value)
            self.assertIsNone(self.item(copy, now=NOW)["line"], value)
        for value in (4, "4", "High", ["Extreme"], {"rating": 5}):
            self.assert_stops(self.after(self.old, answer(alpine=value)), value)
        # The case of the review: all else is Low, and so was the map.
        for value in words:
            days = product(1, 1, 1, 1)["danger"]
            odd = product(danger=[{**days[0], "alpine": value}, days[1]])
            copy = self.after(self.old, odd)
            if value in ("Hi\u200bgh", "\uff28igh"):  # N5: this is the word High
                self.assert_stops(copy, value)
            else:
                self.assert_no_level_and_no_stop(copy, value)
        # A day with another name is never left out, also when it has no level.
        for day in ({"valid_day": "today"}, {"valid_day": True}, {}):
            days = product(1, 2, 3, 3)["danger"]
            copy = update(Fake(layer_3, product(danger=[*days, day]), LOW_Q), None, PQ, NOW)
            self.assertEqual(copy["faults"], {"zone-p": "day_not_known"}, day)

    # K3
    def test_an_unknown_text_with_no_level_on_the_map(self):
        days = product(1, 1, 1, 1)["danger"]
        unknown = (
            product(danger=[{**days[0], "alpine": "four"}, days[1]]),
            product(danger=[*days, {"valid_day": "today", "lower": 1}]),
            product(danger="four"),
            product(1, 1, 1, "two"),
            {**product(1, 1, 1, 1), "danger_rating": "four"},
            {"x": 1},
            None,
            SourceError("not_json"),
        )
        whole = (
            product(1, 1, 1, 1),
            product(danger=[days[0], {**days[1], "alpine": "four"}]),
        )
        clear = (
            *whole,
            product(1, None, None, None),
            product(status="draft"),
            product(danger=[{**days[0], "alpine": 3}, days[1]]),
            {"product_type": "summary", "danger_level_text": "x"},
            {"product_type": "summary"},
            SourceError("timeout"),
        )
        for level in (None, -1, 0, "Low", "1", 2.5, True):
            for answer in unknown:
                fake = Fake(layer(p=level, q=1), answer, LOW_Q)
                copy = update(fake, self.old, PQ, self.LATER)
                self.assert_stops(copy, (level, answer))
                item = self.item(copy)
                self.assertIn("It may hold a High rating", item["not_placed"]["text"])
            # N3: a map level that nobody can read needs an answer with all bands.
            for answer in clear if level in (-1, 0) and level is not True else whole:
                fake = Fake(layer(p=level, q=1), answer, LOW_Q)
                copy = update(fake, self.old, PQ, self.LATER)
                self.assertEqual(copy["possible_high"], [], (level, answer))
        # The map says a level below High: only this place loses its level.
        for answer in unknown:
            copy = update(Fake(layer(p=2, q=1), answer, LOW_Q), self.old, PQ, self.LATER)
            self.assert_no_level_and_no_stop(copy, answer)

    # J4
    def test_a_level_at_a_place_that_we_do_not_know(self):
        def beside(**more):
            days = product(1, 1, 1, 1)["danger"]
            return product(danger=[{**days[0], **more}, days[1]])

        def outside(**more):
            return {**product(1, 1, 1, 1), **more}

        for high in (4, "4", "High", [5], {"upper": 4}):
            for answer in (
                beside(rating_id=high),
                beside(danger_level_id=high),
                outside(danger_upper=high),
                outside(highestRating=high),
                outside(Danger=high),
                outside(more={"x": [{"danger_level": high}]}),
                outside(rating_id=high),
                outside(alpine_upper=high),
                outside(danger_level_text=high),
            ):
                self.assert_stops(self.after(self.old, answer), answer)
        # Below High the place has no level, and the call does not stop.
        for answer, fault in (
            (beside(rating_id=3), "band_not_known"),
            (beside(other_id=1), "band_not_known"),
            (outside(danger_upper=3), "level_not_known"),
            (outside(danger_rating="three"), "level_not_known"),
            (outside(more=[{"rating_id": 1}]), "level_not_known"),
            (outside(alpine_upper=3), "level_not_known"),
            (outside(above_treeline="two"), "level_not_known"),
            (outside(operating_rating=1), "level_not_known"),
            (outside(danger_level_text=3), "level_not_known"),
            (outside(more={"danger_level_text": "x"}), "level_not_known"),
        ):
            copy = self.after(self.old, answer)
            self.assertEqual(copy["faults"], {"zone-p": fault}, answer)
            self.assert_no_level_and_no_stop(copy, answer)
        # An answer as we expect it, also with an empty field or a number of a row.
        for answer in (
            product(1, 1, 1, 1),
            beside(id=4, zone_id=5, center_id=4),
            outside(danger_note=None, rating_time="2027-01-16", id=4, x_id=4, x=4),
        ):
            copy = self.after(self.old, answer)
            self.assertEqual(copy["faults"], {}, answer)
            self.assertEqual(self.item(copy)["rank"], 1, answer)

    def test_a_forecast_with_each_field_that_the_app_of_the_center_names(self):
        """The names are from the schema in docs/backcountry-feed.md, the values are
        invented. A strict rule on names must not refuse a normal forecast."""
        problem = {
            "id": 4,
            "forecast_id": 5,
            "avalanche_problem_id": 4,
            "rank": 4,
            "name": "Sample problem",
            "likelihood": "likely",
            "location": ["north upper", "east lower"],
            "size": ["1", "4"],
            "discussion": "High on the slope",
            "problem_description": "x",
            "icon": "https://example.org/4",
            "media": {"id": 4, "url": {}, "type": "image", "title": "x", "caption": "High"},
        }
        more = {
            "id": 4,
            "created_at": NOW.isoformat(),
            "updated_at": None,
            "announcement": "4 new things",
            "hazard_discussion": "Extreme care above treeline",
            "forecast_avalanche_problems": [problem],
            "weather_discussion": None,
            "weather_data": {"weather_product_id": 5},
            "media": [],
            "operating_zone": "x",
        }
        for text in (None, "", "Low", "Travel is as usual today", "High winds, " * 9):
            answer = {**product(1, 1, 1, 1), **more, "danger_level_text": text}
            copy = self.after(self.old, answer)
            self.assertEqual(copy["faults"], {}, text)
            self.assertEqual(self.item(copy)["rank"], 1, text)
        # The text may say High when a band says it too. Its place has the line then.
        answer = {**product(1, 1, 1, 4), **more, "danger_level_text": "High"}
        self.assertEqual(self.after(self.old, answer)["faults"], {})

    # N5
    NORMAL = (
        "Low",
        "  moderate ",
        "<b>Considerable</b>",
        "No rating",
        "The danger is not high today.",
        "Today the avalanche danger is not high or extreme on any slope of this zone.",
        "The danger is no longer high, and it goes down during the day.",
        "High winds on the ridges move the snow, and the danger stays moderate there.",
        "The danger is greatest at high elevations.",
        "It&#8217;s a day with little new snow &amp; no wind &#9999999; on the slopes.",
        "The danger is highly variable from one slope to the next.",
        "You can find extreme terrain near slopes with a low danger.",
        "High pressure brings sun and a low danger on all slopes today.",
        "The hazard is low, with high clouds and extreme cold on the summits.",
        "High-elevation slopes have a moderate danger, and all others a low one.",
        "There are strong gusts on high ridges, so the rating there is considerable.",
        "The danger is never high today, and it stays low on each slope.",
        "The danger isn\u2019t high today on any slope of this zone.",
        "Look at the snow for yourself before you go on a slope.",
        "A weak layer formed 5 days ago, 14 inches below the surface.",
        # Of the second review.
        "Our confidence in this forecast is high",
        "Small slides have high consequences",
        "Danger dropped from High to Moderate",
        "Yesterday the danger was high. Today it is moderate",
        "Danger won't be high today",
        "The danger is not high, but small loose slides are likely",
        "There is a high degree of uncertainty in the danger of today.",
        "High temps and high precipitation make the snow heavy, the danger is moderate.",
        "There is no avalanche warning today, and the danger is low.",
        # Of the third review.
        "Travel in avalanche terrain is not recommended",
        "Avalanche warning has expired",
        "The avalanche watch has ended.",
        "<b>Avalanche warning</b>: expired",
        "<div><p>The <STRONG>avalanche</STRONG> warning<br/> has expired.</p></div>",
        "<h3>Avalanche watch ended</h3>",
        "There is no avalanche watch today, and the danger is low.",
        "Yesterday the danger was high. Today the danger is down to moderate.",
        "Yesterday the avalanche danger was extreme, now it has dropped to considerable.",
        "Confidence in the forecast remains high today",
        "The danger is moderate today. Note: high winds on the slopes.",
    )
    SAYS_HIGH = (
        "high",
        "HIGH danger",
        "4 - High",
        "High&nbsp;",
        "H&#105;gh",
        "Today the avalanche danger is&nbsp;h&#x69;gh on all steep slopes above the trees.",
        "High" + " " * 60,
        "<span class='the-level-of-the-day-in-large-letters'>High</span>",
        "High on all slopes above trees",
        "There is high danger on all steep slopes above the trees today.",
        "Expect HIGH avalanche danger on all steep slopes above the trees.",
        "Expect <b>high</b>\n avalanche danger on all steep slopes above the trees.",
        "Today the avalanche danger is high on all steep slopes above the trees.",
        "The danger on slopes above the trees will be very high from noon to the evening.",
        "Avalanche danger: HIGH. Stay away from all steep slopes and from the ground below.",
        "The danger is moderate in the morning and then rises to high during the day.",
        "The avalanche danger is not high but extreme on all steep slopes of the zone.",
        # The two of the review.
        "Avalanche danger will rise from Moderate to High by noon",
        "HIGH avalanche conditions near and above treeline today",
        "The danger will reach High in the afternoon on all sunny slopes.",
        "Expect a danger rating of High above the trees by the evening.",
        "Considerable to High danger on slopes above the trees for the whole day.",
        "Moderate below the trees, high above them, for the whole of the day.",
        "The hazard climbs quickly to EXTREME when the storm comes in tonight.",
        "The danger could be high on slopes with a lot of new snow.",
        "High and rising avalanche hazard on each slope that has new snow.",
        "Danger: HIGH\nWinds are strong and there is a lot of new snow.",
        "Danger today is High. Winds are strong and there is a lot of snow.",
        "Danger today is high - winds are strong and there is much new snow.",
        "<p>Danger above the trees today: High</p><p>Winds are strong there.</p>",
        "Danger above the trees today: High&mdash;winds are strong there.",
        "The danger is not high yet, and it goes up during the whole day.",
        "The danger is not high now but it rises during the day.",
        "The danger is not only high above the trees, but on each slope.",
        "The danger is considerable, if not high, on each slope above the trees.",
        "The danger is not high below the trees and it is high above them.",
        "High north slopes have the worst danger of the whole zone today.",
        "Use extreme caution on each slope, the danger is there all day.",
        "Conditions above the trees are high and there is a lot of snow.",
        "Yesterday the danger was not high. Now the avalanche danger is extreme here.",
        # Of the second review.
        "High wind slab avalanche danger above treeline this afternoon.",
        "High alpine avalanche danger on all aspects through tonight.",
        "The danger is not high this morning and will climb there this afternoon.",
        "The danger is not high below treeline. Above treeline it is.",
        "Danger is high winds and heavy snow overnight built new slabs.",
        "Avalanche risk is high above treeline for the whole day today.",
        "Avalanche warning in effect",
        "An avalanche warning is in effect for the whole zone today.",
        "Very dangerous avalanche conditions",
        "Expect very dangerous avalanche conditions on each slope of the zone.",
        "Today is the highest level of the scale",
        # High and calm in one text: the stop wins.
        "Yesterday the danger was high. Today it is moderate, and high above treeline.",
        "Yesterday the danger was high and it still is, with moderate winds.",
        "Yesterday the danger was high. It can change by the evening, from moderate.",
        "Danger dropped from High to Moderate but it climbs back this evening.",
        "The danger drops from High to Moderate in the course of the day.",
        "Our confidence is high that the danger is high on all slopes.",
        "The danger is not high, but it could be on the ridges by noon.",
        "The danger won't be high this morning, and it worsens during the day.",
        "The danger is not high, however the wind builds new slabs all day.",
        "The danger was not high at dawn, and it has gone up since.",
        "High consequences and a high avalanche danger on all steep slopes.",
        # Of the third review. "Yesterday" needs the level of today beside it.
        "Yesterday the danger was high and it has not come down to moderate.",
        "Yesterday the danger was high. Nobody thinks that it is moderate.",
        "Yesterday the danger was high. Today it is not moderate yet.",
        "Yesterday the danger was high. Today it is moderate to high.",
        "Danger fell from High to Considerable in the valley. Ridges are unchanged.",
        "Danger fell from High to Moderate, and it is unchanged on sunny slopes.",
        "The danger is not high in the valley, the ridge is another thing.",
        "Avalanche danger: high temps and heavy rain make every slope unstable.",
        "<b>Hazard:</b> <i>extreme</i> cold and new slabs on all of the slopes.",
        "Danger above the trees today: high winds and heavy snow on all slopes.",
        "The danger today is just as high as it was on the day of the storm.",
        "Confidence in the danger rating is high",
        "Our confidence is low and slopes are high on the list today.",
        "Our confidence in the danger today is high",
        "Danger goes up as high winds move the snow to the slopes.",
        "Avalanche Watch is in effect",
        "An Avalanche Watch is in effect for the whole zone today.",
        "The avalanche warning has expired in the valley and continues on the ridges.",
        "The first avalanche warning has expired. An avalanche warning is in effect.",
        "The avalanche warning is over 12 hours old and it stands.",
        *NOT_OVER,
    )
    ODD = (
        "four",
        "IV",
        "red",
        "severe",
        "not low",
        "2 - Moderate",
        "H\u0456gh",
        "\u0397igh danger on all steep slopes above the trees today and tomorrow",
        "The danger level is now at four on all steep slopes above the trees.",
        "Today the danger is level 4 on all steep slopes above the trees.",
        "Danger rating of 5 on all steep slopes above the trees for the whole day.",
    )

    def test_a_text_with_no_field_for_danger(self):
        """It has to speak of the danger itself."""
        for text, is_high in (
            ("Avalanche risk is high above treeline for the whole day today.", True),
            ("The avalanche potential stays high on all steep slopes today.", True),
            ("There is a high likelihood of large slides on all slopes today.", True),
            ("Avalanche warning in effect", True),
            ("Very dangerous avalanche conditions on all of the slopes today.", True),
            ("Stay high on the ridge and look at each slope below you.", False),
            ("There is no avalanche warning for this zone on this day.", False),
            ("Avalanche Watch is in effect for the zone on this day.", True),
            ("Travel in avalanche terrain is not recommended on this day.", False),
        ):
            self.assertEqual(feed._text_says_high(text, is_on_danger=False), is_high, text)

    def test_the_closed_list_of_a_warning_that_is_over(self):
        """Exactly these, and nobody adds one without this test."""
        ends = ("expired", "has expired", "ended", "has ended")
        named = [f"avalanche {name} {end}" for name in ("warning", "watch") for end in ends]
        self.assertEqual(feed.WARNING_OVER, {*named, *("the " + x for x in named)})
        self.assertEqual(len(feed.WARNING_OVER), 16)

    def test_the_danger_text_beside_low_levels(self):
        def after(text, **levels):
            answer = {**product(1, 1, 1, 1), "danger_level_text": text}
            return update(Fake(layer(**{"p": 1, "q": 1} | levels), answer, LOW_Q), None, PQ)

        for text in self.NORMAL:
            copy = after(text)
            self.assertEqual(copy["faults"], {}, text)
            self.assertEqual(self.item(copy, now=NOW)["rank"], 1, text)
        for text in self.SAYS_HIGH:
            copy = after(text)
            self.assertEqual(copy["faults"], {"zone-p": "level_not_known"}, text)
            self.assert_stops(copy, text, NOW)
        for text in self.ODD:
            copy = after(text)
            self.assertEqual(copy["faults"], {"zone-p": "level_not_known"}, text)
            self.assert_no_level_and_no_stop(copy, text, NOW)
            # With no level on the map, nobody has said that it is below High.
            self.assert_stops(after(text, p=-1), text, NOW)

    def test_a_long_text_in_an_answer_with_no_danger(self):
        """Then each text of the answer is searched, also an advice for the way."""
        calm = "Stay high on the ridge and look for a good way down to the lake."
        says = "Above the trees we have high avalanche conditions for the whole day."
        for text, stops in ((calm, False), (says, True)):
            odd = {"product_type": "summary", "bottom_line": text}
            copy = self.after(self.old, odd)
            (self.assert_stops if stops else self.assert_no_level_and_no_stop)(copy, text)

    def test_the_words_of_the_map_beside_a_low_number(self):
        def after(text, key, zone):
            on_map = deepcopy(layer(p=1, q=1, other=1))
            for about in (x["properties"] for x in on_map["features"]):
                if (about["name"], about["center_id"]) == (zone, "SAMPLE"):
                    about[key] = text
            return update(Fake(on_map, product(1, 1, 1, 1), LOW_Q), None, PQ)

        for key in ("danger", "danger_level_text"):
            for zone in ("zone-p", "zone-other"):
                for text in (None, "", "none", *self.NORMAL):
                    copy = after(text, key, zone)
                    self.assertEqual(copy["possible_high"], [], (key, zone, text))
                    self.assertEqual(self.item(copy, now=NOW)["rank"], 1, (key, zone, text))
                for text in (*self.SAYS_HIGH, *self.ODD):
                    # The same as the number 4 in this zone.
                    copy = after(text, key, zone)
                    names = [x["zone"] for x in copy["possible_high"]]
                    self.assertEqual(names, [zone], (key, zone, text))
                    if zone == "zone-p":
                        self.assert_stops(copy, (key, zone, text), NOW)

    def test_no_level_on_the_map_and_no_full_answer(self):
        """N3. Nobody has said that the zone is below High."""
        no_level = (None, "2", 2.0, "x", [], True, 7)
        old = {"expires_time": (NOW - HOUR).isoformat()}
        for level in no_level:
            for answer in (
                product(1, 1, 1, None),
                product(1, 1, 1, 0),
                product(1, 1, 1, 1, status="draft"),
                product(1, 1, 1, 1, **old),
                {},
                SourceError("timeout"),
                SourceError("not_json"),
            ):
                copy = update(Fake(layer(p=level, q=1), answer, LOW_Q), None, PQ)
                self.assert_stops(copy, (level, answer), NOW)
            # All bands say that it is below High. The place itself has no level.
            copy = update(Fake(layer(p=level, q=1), product(1, 1, 1, 1), LOW_Q), None, PQ)
            self.assertEqual(copy["faults"], {"zone-p": "map_level_unreadable"}, level)
            self.assert_no_level_and_no_stop(copy, level, NOW)
        # A map that says "No rating" can be read.
        for level in (0, -1, 1, 3):
            copy = update(Fake(layer(p=level, q=1), product(1, 1, 1, None), LOW_Q), None, PQ)
            self.assert_no_level_and_no_stop(copy, level, NOW)

    def test_a_warning_beside_low_levels_is_a_possible_high(self):
        """N1. All numbers are Low, and the map or the forecast has a warning."""
        empty = (None, "", [], {}, {"product": None}, {"a": {"b": []}, "c": ""})
        unknown = ("High", "x", " ", 0, 1, True, False, [None], [{}], {"a": {"b": 0}})

        def answers(value):
            low = product(1, 1, 1, 1)
            on_map = layer(p=1, q=1)
            on_map["features"][1]["properties"]["warning"] = value
            deep = {**low, "danger": [{**low["danger"][0], "warning": value}]}
            yield "map", on_map, low
            yield "forecast", layer(p=1, q=1), {**low, "warning": value}
            yield "other name", layer(p=1, q=1), {**low, "avalancheWarnings": value}
            yield "deep", layer(p=1, q=1), deep

        for value in unknown:
            for where, on_map, low in answers(value):
                copy = update(Fake(on_map, low, LOW_Q), None, PQ)
                self.assert_stops(copy, (where, value), NOW)
                self.assertIsNone(self.item(copy, now=NOW)["line"], (where, value))
                self.assertEqual([x["zone"] for x in copy["possible_high"]], ["zone-p"])
        for value in empty:
            for where, on_map, low in answers(value):
                if where == "deep" and value not in (None, "", [], {}):
                    continue  # the rule for a field beside the bands is stricter
                copy = update(Fake(on_map, low, LOW_Q), None, PQ)
                self.assertEqual(copy["faults"], {}, (where, value))
                self.assertEqual(copy["possible_high"], [], (where, value))
                self.assertEqual(self.item(copy, now=NOW)["rank"], 1, (where, value))

    def test_a_warning_does_not_hide_a_high_that_the_center_gives(self):
        high = {**product(1, 1, 1, 4), "warning": {"product": "x"}}
        copy = update(Fake(layer(p=4, q=1), high, LOW_Q), None, PQ)
        self.assertEqual(copy["faults"], {})
        self.assertIn("High", str(self.item(copy, now=NOW)["line"]))
        self.assertIsNone(self.item(copy, now=NOW)["rank"])

    def test_a_warning_with_very_many_levels_of_brackets(self):
        deep = None
        for _ in range(200_000):
            deep = {"x": deep}
        self.assertFalse(feed.has_warning({"warning": deep}))
        self.assertTrue(feed.has_warning({"warning": [deep]}))

    def test_an_answer_with_very_many_levels_of_brackets(self):
        deep = "High"
        for _ in range(200_000):
            deep = [deep]

        class Deep(Fake):
            def get_json(self, url):
                answer = next(a for end, a in self.answers.items() if url.endswith(end))
                if answer is RecursionError:  # json.loads raises it
                    raise RecursionError
                return answer

        high = update(Fake(layer(p=4, q=1), product(1, 4, 4, 4), LOW_Q), wanted=PQ)
        many = {"product_type": "forecast", "danger": deep}
        self.assert_stops(update(Deep(layer(p=1, q=1), many, LOW_Q), self.old, PQ, self.LATER))
        on_map = layer(p=1, q=1)
        on_map["features"].append({"properties": {"center_id": "SAMPLE", "danger_level": deep}})
        self.assert_stops(update(Deep(on_map, LOW_Q, LOW_Q), self.old, PQ, self.LATER))
        for fake in (Deep(layer(p=1, q=1), RecursionError, LOW_Q), Deep(RecursionError)):
            copy = update(fake, self.old, PQ, self.LATER)
            self.assertEqual(copy["faults"]["zone-p"], "not_json")
            self.assertIsNone(self.item(copy)["line"])
            self.assert_stops(update(fake, high, PQ, self.LATER))

    def test_the_text_for_a_high_that_is_only_possible(self):
        guess = "The newest forecast could not be read. It may hold a High rating."
        known = "The center has a newer or higher rating"
        odd = layer(p=1, q=1)
        odd["features"][1]["properties"]["danger_level"] = "4"
        for fake, begin in (
            (Fake(layer(p=1, q=1), {"danger": "High"}, LOW_Q), guess),
            (Fake(layer(p=1, q=1), product(1, 1, 1, "high"), LOW_Q), guess),
            (Fake(odd, product(1, 1, 1, 1), LOW_Q), guess),
            (Fake(layer(p=4, q=1), SourceError("timeout"), LOW_Q), known),
            (Fake(layer(p=4, q=1), {"danger": "High"}, LOW_Q), known),
            (Fake(layer(p=4, q=1), product(1, 1, 1, 1), LOW_Q), known),
        ):
            copy = update(fake, self.old, PQ, self.LATER)
            self.assert_stops(copy, begin)
            found = self.item(copy)["not_placed"]["text"]
            self.assertTrue(found.startswith(begin), found)

    def test_a_zone_that_cannot_be_read_twice_in_a_row(self):
        text = "could not be read in two updates in a row"

        def warnings(fake, copy, now):
            with self.assertLogs("ski_planner.center_feed", "INFO") as logs:
                copy = update(fake, copy, PQ, now)
            for word in ("zone-p", "zone-q", "High", "Low", "Sample"):
                self.assertNotIn(word, "".join(logs.output))
            return copy, sum(text in line for line in logs.output)

        good = Fake(layer(p=1, q=1), product(1, 1, 1, 1), LOW_Q)
        for bad in (
            Fake(layer(p=1, q=1), {"danger": "High"}, LOW_Q),
            Fake(layer(p=1, q=1), product(1, 1, 1, "high"), LOW_Q),
            Fake(layer(p=1, q=1), SourceError("not_json"), LOW_Q),
            Fake(layer(q=1), LOW_Q),
            Fake({"x": 1}),
        ):
            copy, count = warnings(bad, self.old, self.LATER)
            self.assertEqual(count, 0)
            # Between two updates nothing is read, and nothing is forgotten.
            copy = update(Fake(None), copy, PQ, self.LATER + HOUR)
            copy, count = warnings(bad, copy, self.LATER + 3 * HOUR)
            self.assertEqual(count, 1)
            copy, count = warnings(good, copy, self.LATER + 6 * HOUR)
            self.assertEqual(count, 0)
            _, count = warnings(bad, copy, self.LATER + 9 * HOUR)
            self.assertEqual(count, 0)

    def test_the_map_keeps_the_stop_small(self):
        """The zone of p gives no answer, and the map has it below High. A High
        of q is then not about p."""
        high_q = product(2, 4, 4, 4)
        copy = update(Fake(layer(p=2, q=4), {"x": 1}, high_q), self.old, PQ, self.LATER)
        self.assertIsNone(self.item(copy)["not_placed"])
        self.assertIsNone(self.item(copy)["line"])
        self.assertEqual(self.item(copy, "q")["line"]["published"]["danger"], 4)
        kept = update(Fake(None), copy, PQ, self.LATER + HOUR)
        self.assertEqual(kept["zones_on_map"], copy["zones_on_map"])
        # Each map that does not show this keeps the wide stop.
        odd = layer(p=2, q=4)
        odd["features"][1]["properties"]["danger_level"] = 2.0
        now = self.LATER + 3 * HOUR
        for on_map in (SourceError("timeout"), {"x": 1}, odd):
            again = update(Fake(on_map, {"x": 1}, high_q), copy, PQ, now)
            self.assertNotIn("zone-p", [x["zone"] for x in again["zones_on_map"]])
            self.assertIsNotNone(self.item(again, now=now)["not_placed"], on_map)
        gone = update(Fake(layer(other=2, q=4), {"x": 1}, high_q), self.old, PQ, self.LATER)
        self.assertIsNotNone(self.item(gone)["not_placed"])

    def after(self, copy, answer):
        return update(Fake(layer(p=1, q=1), answer, LOW_Q), copy, PQ, self.LATER)

    def test_the_word_of_a_band_that_is_not_a_level(self):
        for value in ("4", 4.0, "high", "Extreme"):
            copy = update(Fake(layer(p=1), product(1, 1, 1, value)))
            band = copy["readings"][0]["ratings"]["upper"]
            self.assertEqual(band, {"danger": None, "rating": "High"}, value)
        for value in ("2", None, 2.0, "low"):
            copy = update(Fake(layer(p=1), product(1, 1, 1, value)))
            band = copy["readings"][0]["ratings"]["upper"]
            self.assertEqual(band, {"danger": None, "rating": None}, value)

    def test_a_date_in_the_copy_that_our_own_clock_can_not_hold(self):
        copy = update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), wanted=PQ)
        for item in copy["readings"]:
            if item["zone"] == "zone-q":
                item["issued"] = "0001-01-01T00:00:00+00:00"
        self.assert_stops(copy)

    def test_a_possible_high_ends_after_72_hours_and_says_why(self):
        copy = {
            "possible_high": [center_feed._possible(SAMPLE, "zone-p", "High", NOW, is_guess=True)]
        }
        (level,) = feed.levels(copy, DAY)
        self.assertTrue(danger.may_be_high(level, DAY, NOW + 72 * HOUR))
        self.assertFalse(danger.may_be_high(level, DAY, NOW + 73 * HOUR))
        touches = (Touch("zone-p", shared.BANDS[0], (SAMPLE.id,)),)
        found = danger.published(touches, [level], DAY, NOW, proven=True)
        self.assertIn(danger.NEWEST_NOT_READ, found.faults)
        self.assertNotIn(danger.NAME_NOT_KNOWN, found.faults)

    # F7
    def test_no_wanted_zone_keeps_the_high_and_the_time_of_the_request(self):
        old = update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), wanted=PQ)
        fake = Fake(layer(p=1), product(1, 1, 1, 1))
        empty = update(fake, old, (), NOW + HOUR)
        self.assertEqual((empty["readings"], len(empty["held"])), ([], 1))
        self.assertEqual(empty["tried_at"], old["tried_at"])
        again = update(fake, empty, PQ, NOW + 2 * HOUR)
        self.assertEqual(fake.asked, [])
        self.assert_stops(again, now=NOW + 2 * HOUR)

    def test_cut_json_is_an_answer_that_nobody_can_read(self):
        """The document says so: the old reading goes, and an old High stays."""
        cut = SourceError("not_json")
        for fake in (Fake(cut), Fake(layer(p=1, q=1), cut, LOW_Q)):
            copy = update(fake, self.old, PQ, self.LATER)
            self.assertNotIn("zone-p", {x["zone"] for x in copy["readings"]})
        old = update(Fake(layer(p=4, q=1), product(1, 1, 1, 4), LOW_Q), wanted=PQ)
        for fake in (Fake(cut), Fake(layer(p=1, q=1), cut, LOW_Q)):
            copy = update(fake, old, PQ, self.LATER)
            self.assertEqual(len(copy["held"]), 1)
            self.assert_stops(copy)

    def test_only_both_settings_make_a_request(self):
        for setting in (
            Settings(),
            Settings(avalanche_data=True),
            Settings(terrain_class=True),
            Settings("on", True),
            Settings(True, "on"),
            Settings(1, 1),
        ):
            fake = Fake(layer(p=3), product())
            self.assertIsNone(update(fake, self.old, setting=setting), setting)
            self.assertEqual(fake.asked, [])


class RandomAnswers(unittest.TestCase):
    """Good, late, failed, odd and renamed answers in any order. Beside the code, a
    list of each High that an answer has shown is kept here. A High leaves this
    list only by its end time, or by a good answer for its zone that is not older,
    or when a forecast came out after the High was last seen and the map and all of
    its bands are below High.
    While it is there, the page has no rank, or the place has a line with it. Each
    page is made for the next ski day and for the one after it."""

    SEEDS = (20261231, 1, 2, 3, 4)
    RUNS = 50  # for each seed

    def test_no_high_is_lost_and_no_level_is_lower(self):
        self.pages = self.stops = self.ranks = 0
        with self.assertLogs("ski_planner.center_feed"):
            for seed in self.SEEDS:
                rng = random.Random(seed)
                for number in range(self.RUNS):
                    self.run_one(rng, (seed, number))
        # The test looks at enough pages of both kinds.
        self.assertGreater(self.pages, 8000)
        self.assertGreater(self.stops, 4000)
        self.assertGreater(self.ranks, 400)

    def forecast(self, rng, now):
        """Most come out at 18:00 for the next day. Some do not."""
        evening = NOW - 2 * HOUR
        while evening > now:
            evening -= 24 * HOUR
        issued = rng.choice((evening,) * 5 + (now - HOUR / 2, now - 12 * HOUR))
        ends = issued + rng.choice((24, 24, 24, 14, 30)) * HOUR
        bands = [rng.choice((1, 1, 2, 2, 3)) for _ in range(3)]
        if rng.random() < 0.2:
            bands[rng.randrange(3)] = rng.choice((4, 5))
        return {"issued": issued, "ends": ends, "bands": bands}

    def answer(self, rng, number, kind, forecast):
        """The answer for a zone, and if it holds a High that nobody can read."""
        bands = forecast["bands"]
        times = {
            "published_time": forecast["issued"].isoformat(),
            "expires_time": forecast["ends"].isoformat(),
        }
        good = product(number, *bands, **times)
        is_high = max(bands) >= 4
        if kind == "draft":
            return {**good, "status": "draft"}, is_high
        if kind == "band":
            level = rng.choice((1, 4))
            if rng.random() < 0.5:
                good["danger"][0]["alpine"] = level
            else:
                good["danger"].append({"valid_day": "today", "lower": level})
            return good, is_high or level == 4
        if kind == "words":
            good["danger"][0]["upper"] = str(bands[2])
            return good, is_high
        if kind == "shape":
            return {"x": 1}, False
        if kind in ("timeout", "not_json"):
            return SourceError(kind), False
        return good, False

    def run_one(self, rng, number):
        now = NOW - rng.choice((27, 12, 6, 3, 0, 0)) * HOUR
        touched = {n: rng.choice((shared.BANDS, *((b,) for b in shared.BANDS))) for n in "pq"}
        places = [
            Place(
                n,
                tuple(Touch("zone-" + n, band, (SAMPLE.id,)) for band in touched[n]),
                "https://example.org/sample",
                bands_proven=True,
                sources_not_read=0,
            )
            for n in "pq"
        ]
        forecasts = {n: [self.forecast(rng, now)] for n in "pq"}
        good, seen, on_map = {}, {"p": [], "q": []}, {}
        copy = None
        for _ in range(6):
            for n in "pq":
                if rng.random() < 0.3:
                    forecasts[n].append(self.forecast(rng, now))
            copy = self.one_update(rng, now, copy, forecasts, good, seen, on_map)
            for hours in (0, 1, 2.5):
                at = now + hours * HOUR
                if hours:
                    copy = update(Fake(None), copy, PQ, at)
                local = at.astimezone(MOUNTAIN_TIME)
                first = local.date() + timedelta(days=local.hour >= 17)
                for ski_day in (first, first + timedelta(days=1)):
                    msg = (number, at.isoformat(), ski_day.isoformat())
                    self.look(places, touched, copy, at, ski_day, good, seen, on_map, msg)
            now += 3 * HOUR

    def one_update(self, rng, now, copy, forecasts, good, seen, on_map):
        map_kind = rng.choice(("good",) * 9 + ("timeout", "not_json", "shape", "renamed", "odd"))
        levels = {n: max(rng.choice(forecasts[n][-2:])["bands"]) for n in "pq"}
        if rng.random() < 0.6:  # else the map can be older or newer than the zone
            levels = {n: max(forecasts[n][-1]["bands"]) for n in "pq"}
        for n in "pq":  # often the map goes up first
            levels[n] = min(5, levels[n] + rng.choice((0, 0, 0, 1)))
        served = {n: rng.choice((forecasts[n][-1],) * 5 + (forecasts[n][-2:][0],)) for n in "pq"}
        kinds = ("good",) * 6 + (
            "timeout",
            "timeout",
            "not_json",
            "shape",
            "draft",
            "band",
            "words",
        )
        kind = {n: rng.choice(kinds) for n in "pq"}
        answers = {n: self.answer(rng, i, kind[n], served[n]) for i, n in enumerate("pq", 1)}
        the_map = layer(**levels)
        if map_kind == "renamed":
            the_map["features"][1]["properties"]["name"] = "p north"
        elif map_kind == "odd":
            the_map["features"][1]["properties"]["danger_level"] = str(levels["p"])
        elif map_kind == "shape":
            the_map = {"x": 1}
        elif map_kind != "good":
            the_map = SourceError(map_kind)
        copy = update(Fake(the_map, *(answers[n][0] for n in "pq")), copy, PQ, now)
        if map_kind in ("timeout", "not_json", "shape"):
            return copy  # nothing new was seen
        for n in "pq":
            level, item = levels[n], served[n]
            if map_kind == "renamed" and n == "p":
                good.pop(n, None)
                if level >= 4:
                    seen[n].append({"from": "new name", "at": now})
                else:
                    seen[n] = [x for x in seen[n] if x["from"] != "new name"]
                continue
            # The old name is back, so nothing stands under a new name.
            seen[n] = [x for x in seen[n] if x["from"] != "new name"]
            is_read = kind[n] == "good" and not (map_kind == "odd" and n == "p")
            bands = item["bands"]
            is_now = item["issued"] <= now < item["ends"]
            if is_read and is_now and level <= max(bands):
                seen[n] = [
                    x for x in seen[n] if x["from"] == "bands" and x["issued"] > item["issued"]
                ]
                if level >= 4:
                    # The old answer has a High too, and the map can already have
                    # the one of the next forecast. They look the same.
                    seen[n].append({"from": "map", "at": now, "until": item["ends"]})
            elif level >= 4:
                seen[n].append({"from": "map", "at": now})
            elif is_read and is_now and max(bands) < 4:
                seen[n] = [x for x in seen[n] if x["at"] >= item["issued"]]
            if is_read and max(bands) >= 4:
                seen[n].append({"from": "bands", "at": now, **item})
            if answers[n][1] or (map_kind == "odd" and n == "p" and max(bands) >= 4):
                is_answer = kind[n] not in ("timeout", "not_json", "shape")
                seen[n] += [{"from": "unreadable", "at": now}] if is_answer else []
            on_map[n] = level
            # With one band that nobody can read, the other bands still count.
            if is_read or (kind[n] == "words" and not (map_kind == "odd" and n == "p")):
                good[n] = item
        return copy

    @staticmethod
    def counts(x, mine, ski_day, now):
        """Must this High show on the page of this ski day?"""
        if x["from"] == "bands":
            return x["ends"] > now and any(x["bands"][i] >= 4 for i in mine)
        # Until the end of the old answer, its own levels are there.
        return "until" not in x or x["until"] < danger.ski_hours(ski_day)[1]

    def look(self, places, touched, copy, now, ski_day, good, seen, on_map, msg):
        copy = at_page(json.loads(json.dumps(copy)), now)
        votes = make.votes(read_at=now, ski_day=ski_day, window=cautions.window(ski_day))
        inputs = Inputs(
            feed.levels(copy, ski_day),
            {n: make.ground() for n in "pq"},
            {n: votes for n in "pq"},
            zones_on_map=feed.zones_on_map(copy),
        )
        found = view.view(ON, places, lambda: inputs, ski_day, now)
        self.assertEqual(found["failed_checks"], [], msg)
        items = {x["id"]: x for x in found["places"]}
        ranks = {x["rank"] for x in items.values()} - {None}
        self.pages += 1
        self.ranks += bool(ranks)
        for n in "pq":
            line = items[n]["line"]
            level = line["published"]["danger"] if line else 0
            mine = [shared.BANDS.index(band) for band in touched[n]]
            is_high = any(self.counts(x, mine, ski_day, now) for x in seen[n])
            if is_high and level < 4:
                self.stops += 1
                self.assertEqual(ranks, set(), (msg, n, seen[n]))
                self.assertEqual(found["call"]["text"], "No call for this day", (msg, n, seen[n]))
            if line:
                self.assertEqual(level, max(good[n]["bands"][i] for i in mine), (msg, n))
                self.assertLessEqual(on_map[n], max(good[n]["bands"]), (msg, n))


def sample_text() -> str:
    note = "SAMPLE DATA, made by hand. No center, zone or level here is real."
    copy = update(
        Fake(layer(p=3, q=2), product(), SourceError("timeout")), wanted=("zone-p", "zone-q")
    )
    return json.dumps({"sample": note, **copy}, indent=2) + "\n"


class Sample(unittest.TestCase):
    def test_the_sample_file_is_the_output_of_the_code(self):
        self.assertEqual(SAMPLE_FILE.read_text(), sample_text())


if __name__ == "__main__":
    if "--write" in sys.argv:
        SAMPLE_FILE.write_text(sample_text())
        sys.exit()
    unittest.main()
