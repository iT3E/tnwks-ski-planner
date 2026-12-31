"""The reader of the forecast (ski_planner/center_feed.py). No request leaves
the test. Each answer is made by hand: the center, the zones, the names and the
levels are invented."""

import json
import sys
import unittest
from copy import deepcopy
from datetime import date, datetime, timedelta

import backcountry_sample as make
from backcountry_sample import DAY, NOW, ON, ROOT

from ski_planner import center_feed
from ski_planner.backcountry import danger, feed, shared, view
from ski_planner.backcountry.danger import Touch
from ski_planner.backcountry.feed import Center, FeedError
from ski_planner.backcountry.place import Inputs, Place
from ski_planner.backcountry.view import Settings
from ski_planner.fetch import Fetcher, SourceError
from ski_planner.skiday import MOUNTAIN_TIME

SAMPLE = Center("SAMPLE", "Sample Avalanche Center")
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
        for lower in (None, -1, 0, 2, 3):
            self.assertIsNone(feed.reading(product(), zone(lower), SAMPLE, NOW)["map_danger"])
        with self.assertRaises(FeedError):
            feed.reading(product(), zone(9), SAMPLE, NOW)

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
        for hour, minute, expected in ((0, 5, 16), (7, 0, 16), (7, 1, 17), (18, 0, 17)):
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
            levels = feed.levels(copy, DAY)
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
            levels = feed.levels(held, day)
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
        touches = tuple(Touch("zone-p", band, ("SAMPLE",)) for band in shared.BANDS)
        place = Place("p", touches, "https://example.org/sample", bands_proven=True)
        inputs = Inputs(
            feed.levels(copy, DAY), {"p": make.ground()}, {"p": make.votes(read_at=now)}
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
                tuple(Touch("zone-" + n, band, ("SAMPLE",)) for band in shared.BANDS),
                "https://example.org/sample",
                bands_proven=True,
            )
            for n in "pq"
        ]
        inputs = Inputs(
            feed.levels(copy, DAY),
            {n: make.ground() for n in "pq"},
            {n: make.votes() for n in "pq"},
        )
        found = view.view(ON, places, lambda: inputs, DAY, NOW)
        self.assertEqual(found["call"]["text"], "No call today")
        self.assertEqual({x["rank"] for x in found["places"]}, {None})
        self.assertNotIn('"High"', json.dumps(found))

    def test_the_page_says_that_the_newest_forecast_could_not_be_read(self):
        old = update(Fake(layer(p=4), product(upper=4)))
        later = NOW + 3 * HOUR
        copy = update(Fake(layer(p=3), product(status="draft")), old, now=later)
        place = Place(
            "p",
            tuple(Touch("zone-p", band, ("SAMPLE",)) for band in shared.BANDS),
            "https://example.org/sample",
            bands_proven=True,
        )
        ground, votes = {"p": make.ground()}, {"p": make.votes(read_at=later)}
        inputs = Inputs(feed.levels(copy, DAY), ground, votes)
        found = view.view(ON, [place], lambda: inputs, DAY, later)
        self.assertEqual(found["call"]["text"], "No call today")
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
