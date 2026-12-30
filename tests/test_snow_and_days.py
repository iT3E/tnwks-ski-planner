"""Snow of one vote, and the 24 hours of a ski day."""

import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import fakes  # noqa: F401

from ski_planner import skiday, snow

UTC = UTC


class Snow(unittest.TestCase):
    def test_share_on_each_limit(self):
        cases = ((-20, 1), (0, 1), (0.5, 0.75), (1, 0.5), (1.5, 0.25), (2, 0), (9, 0))
        for temperature, share in cases:
            self.assertEqual(snow.snow_share(temperature), share)

    def test_1_mm_of_water_is_1_cm_of_snow(self):
        self.assertEqual(snow.snow_cm(3, -5), 3)
        self.assertEqual(snow.snow_cm(3, 1), 1.5)

    def test_the_window_takes_24_hours_and_not_the_start(self):
        start, end = skiday.window(date(2026, 12, 31))
        hourly = {start + timedelta(hours=n): (1.0, -3.0) for n in range(-3, 30)}
        self.assertEqual(snow.window_snow(hourly, start, end), (24.0, 24.0))
        hourly[start] = (99.0, -3.0)  # the water of the hour before 07:00
        self.assertEqual(snow.window_snow(hourly, start, end), (24.0, 24.0))
        hourly[end] = (2.0, -3.0)
        self.assertEqual(snow.window_snow(hourly, start, end), (25.0, 25.0))

    def test_one_missing_hour_is_a_missing_vote(self):
        start, end = skiday.window(date(2026, 12, 31))
        hourly = {start + timedelta(hours=n): (1.0, -3.0) for n in range(1, 25)}
        for gap in ((None, -3.0), (1.0, None)):
            self.assertIsNone(snow.window_snow(hourly | {end: gap}, start, end))
        del hourly[end]
        self.assertIsNone(snow.window_snow(hourly, start, end))

    def test_shown_rounds_a_half_up(self):
        self.assertEqual(snow.shown(4.95), Decimal("5.0"))
        self.assertEqual(snow.shown(0.25), Decimal("0.3"))

    def test_correction_starts_after_30_days_and_has_limits(self):
        self.assertEqual(snow.correction([(10, 15)] * 29), 1)
        self.assertEqual(snow.correction([(10, 15)] * 30), 1.5)
        self.assertEqual(snow.correction([(10, 90)] * 30), 2)
        self.assertEqual(snow.correction([(10, 1)] * 30), 0.5)
        self.assertEqual(snow.correction([(0, 5)] * 30), 1)

    def test_the_snow_line_is_where_half_of_the_water_is_snow(self):
        self.assertEqual(snow.snow_line_m(1.0, 1500), 1500)
        self.assertEqual(snow.snow_line_m(7.5, 1500), 2500)
        self.assertEqual(snow.snow_line_m(-20.0, 1500), 0)


class Days(unittest.TestCase):
    def test_the_window_in_winter_time(self):
        start, end = skiday.window(date(2026, 12, 31))
        self.assertEqual(start, datetime(2026, 12, 30, 15, tzinfo=UTC))
        self.assertEqual(end, datetime(2026, 12, 31, 15, tzinfo=UTC))

    def test_the_change_to_daylight_time(self):
        """On 14 March 2027 the clock goes from 02:00 to 03:00."""
        start, end = skiday.window(date(2027, 3, 14))
        self.assertEqual(end, datetime(2027, 3, 14, 14, tzinfo=UTC))
        self.assertEqual(end - start, timedelta(hours=24))
        self.assertEqual(start.astimezone(skiday.MOUNTAIN_TIME).hour, 6)
        self.assertEqual(len(snow.hours_of(start, end)), 24)

    def test_the_change_to_standard_time(self):
        """On 7 November 2027 the clock goes from 02:00 to 01:00."""
        start, end = skiday.window(date(2027, 11, 7))
        self.assertEqual(end, datetime(2027, 11, 7, 15, tzinfo=UTC))
        self.assertEqual(start.astimezone(skiday.MOUNTAIN_TIME).hour, 8)
        self.assertEqual(len(snow.hours_of(start, end)), 24)

    def test_a_day_is_complete_at_07_00(self):
        at_7 = datetime(2026, 12, 31, 15, tzinfo=UTC)
        before = at_7 - timedelta(seconds=1)
        self.assertEqual(skiday.last_complete_day(before), date(2026, 12, 30))
        self.assertEqual(skiday.days_to_call(before)[0], date(2026, 12, 31))
        self.assertEqual(skiday.last_complete_day(at_7), date(2026, 12, 31))
        self.assertEqual(skiday.days_to_call(at_7)[0], date(2027, 1, 1))

    def test_the_date_is_the_date_of_the_mountains(self):
        """At 18:00 in the mountains it is the next day in UTC."""
        evening = datetime(2027, 1, 1, 2, tzinfo=UTC)
        self.assertEqual(skiday.days_to_call(evening)[0], date(2027, 1, 1))
        self.assertEqual(len(skiday.days_to_call(evening)), 10)

    def test_the_scored_call_is_from_the_evening_before(self):
        self.assertEqual(
            skiday.scored_call_cutoff(date(2026, 12, 31)), datetime(2026, 12, 31, 4, tzinfo=UTC)
        )


if __name__ == "__main__":
    unittest.main()
