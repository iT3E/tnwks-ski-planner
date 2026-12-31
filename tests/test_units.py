"""US units for all that a person sees (owner decision of 2026-12-31)."""

import unittest
from decimal import Decimal

import fakes  # noqa: F401  (puts the package on the path)

from ski_planner import units


class Units(unittest.TestCase):
    def test_snow_has_one_decimal_and_a_half_goes_up(self):
        for cm, inches in ((5.08, "2.0"), (0.3, "0.1"), (0, "0.0"), (0.127, "0.1"), (4.953, "2.0")):
            with self.subTest(cm):
                self.assertEqual(units.snow_in(cm), Decimal(inches))

    def test_the_others_are_whole_numbers(self):
        self.assertEqual((units.feet(1372), units.feet(700, 100)), (4501, 2300))
        self.assertEqual((units.fahrenheit(0), units.fahrenheit(-5.5)), (32, 22))
        self.assertEqual(units.mph(50), 31)

    def test_a_missing_value_stays_missing(self):
        for convert in (units.snow_in, units.feet, units.fahrenheit, units.mph):
            self.assertIsNone(convert(None))


if __name__ == "__main__":
    unittest.main()
