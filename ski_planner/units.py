"""US units for all that a person sees. No other module converts.

The sources give metric values, and the facts keep them as they are. The rule
of the call and the answers of the server use the units of this module.
"""

from decimal import ROUND_HALF_UP, Decimal

CM_PER_INCH = Decimal("2.54")
FEET_PER_METER = 1 / 0.3048
MILES_PER_KM = 1 / 1.609344
TENTH = Decimal("0.1")


def tenth(value: float | Decimal) -> Decimal:
    """One decimal, and a half goes up."""
    return Decimal(str(value)).quantize(TENTH, rounding=ROUND_HALF_UP)


def snow_in(cm: float | Decimal | None) -> Decimal | None:
    """Snow in inches with one decimal. This is the only rounding of a value:
    the rule compares the same number that the page shows. So the input is the
    value of the source, not a rounded one."""
    return None if cm is None else tenth(Decimal(str(cm)) / CM_PER_INCH)


def feet(meters: float | None, step: int = 1) -> int | None:
    return None if meters is None else round(meters * FEET_PER_METER / step) * step


def fahrenheit(celsius: float | None) -> int | None:
    return None if celsius is None else round(celsius * 9 / 5 + 32)


def fahrenheit_change(celsius: float | None) -> int | None:
    """A difference of two temperatures, so without the 32."""
    return None if celsius is None else round(celsius * 9 / 5)


def mph(kmh: float | None) -> int | None:
    return None if kmh is None else round(kmh * MILES_PER_KM)
