"""Longitude and latitude to the metres of a UTM grid (WGS 84), with the series of Krueger.

It is exact to less than a millimetre in and beside its zone. The grid of the terrain
tool is UTM zone 10."""

import math
from collections.abc import Callable

_A, _F = 6378137.0, 1 / 298.257223563
_N = _F / (2 - _F)
SCALE = 0.9996
EAST_M = 500000.0
_RADIUS = _A / (1 + _N) * (1 + _N**2 / 4 + _N**4 / 64)
_SERIES = (
    _N / 2 - 2 / 3 * _N**2 + 5 / 16 * _N**3,
    13 / 48 * _N**2 - 3 / 5 * _N**3,
    61 / 240 * _N**3,
)


def middle(zone: int) -> float:
    """The longitude in the middle of the zone."""
    return zone * 6.0 - 183.0


def to_grid(zone: int) -> Callable[[float, float], tuple[float, float]]:
    """A function from longitude and latitude to east and north, for the north half."""
    center, e = middle(zone), 2 * math.sqrt(_N) / (1 + _N)

    def convert(lon: float, lat: float) -> tuple[float, float]:
        s, turn = math.sin(math.radians(lat)), math.radians(lon - center)
        t = math.sinh(math.atanh(s) - e * math.atanh(e * s))
        x, y = math.atan2(t, math.cos(turn)), math.atanh(math.sin(turn) / math.hypot(1, t))
        east, north = y, x
        for j, a in enumerate(_SERIES, 1):
            east += a * math.cos(2 * j * x) * math.sinh(2 * j * y)
            north += a * math.sin(2 * j * x) * math.cosh(2 * j * y)
        return EAST_M + SCALE * _RADIUS * east, SCALE * _RADIUS * north

    return convert


def stretch(east_m: float) -> float:
    """How many metres of the grid one metre of ground has at this east, at most."""
    return SCALE * math.cosh((east_m - EAST_M) / (SCALE * 6335000.0))
