"""Invented resorts for the sample of the day call. Nothing here is a real place, and the
numbers are made up, so that each answer of the rule can be seen with the sample places."""

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType

from .. import rules

RESORTS: Mapping[str, str] = MappingProxyType(
    {
        "sample-hill": "Sample Hill Resort",
        "sample-basin": "Sample Basin Resort",
        "sample-summit": "Sample Summit Resort",
    }
)
# Minutes from each town of the sample places.
DRIVES: Mapping[str, Mapping[str, int]] = MappingProxyType(
    {
        "city": {"sample-hill": 75, "sample-basin": 130, "sample-summit": 190},
        "town": {"sample-hill": 110, "sample-basin": 60, "sample-summit": 150},
        "harbor": {"sample-hill": 95, "sample-basin": 185, "sample-summit": 240},
    }
)
TOWNS = tuple(DRIVES)
# Inches in 24 hours to 7 AM for each of the five days, and what each forecast adds.
SNOW = MappingProxyType(
    {
        "sample-hill": ("0.5", "2.4", "3.0", "6.0", "0.0"),
        "sample-basin": ("1.0", "4.5", "3.5", "9.0", "0.2"),
        "sample-summit": ("2.5", "5.0", "8.0", "12.0", "0.4"),
    }
)
ADDS = ("0.0", "0.6", "-0.9", "1.8", "-0.4")
GUSTS = MappingProxyType(
    {
        "sample-hill": (18, 25, 30, 45, 12),
        "sample-basin": (22, 28, 34, 50, 15),
        "sample-summit": (30, 36, 42, 58, 20),
    }
)


def votes(resort: str, day: int) -> dict[str, Decimal]:
    middle = Decimal(SNOW[resort][day])
    return {
        c: max(Decimal("0.0"), middle + Decimal(more))
        for c, more in zip(rules.CENTERS, ADDS, strict=True)
    }


def gusts(resort: str, day: int) -> dict[str, int]:
    return {c: GUSTS[resort][day] - n for n, c in enumerate(rules.CENTERS)}
