"""A fact: one value with its unit, its source and its two times."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

# How the time of the source is known.
STATED = "stated"  # the source gives it
ESTIMATED = "estimated"  # we compute it from the data, see docs/sources.md
RUN_BEFORE = "run_before"  # from the run before the newest one, time computed
NOT_GIVEN = "not_given"  # the source gives none, so nobody knows the age

FORECAST_SNOW = "forecast_snow"
STATION_WATER = "station_water"
STATION_DEPTH = "station_depth"
REPORT_NEW_24H = "report_new_snow_24h"
REPORT_NEW_48H = "report_new_snow_48h"
REPORT_NEW_72H = "report_new_snow_72h"
REPORT_DEPTH_BASE = "report_depth_base"
REPORT_DEPTH_TOP = "report_depth_top"
REPORT_LIFTS_OPEN = "report_lifts_open"
REPORT_TRAILS_OPEN = "report_trails_open"
KINDS = (
    FORECAST_SNOW,
    STATION_WATER,
    STATION_DEPTH,
    REPORT_NEW_24H,
    REPORT_NEW_48H,
    REPORT_NEW_72H,
    REPORT_DEPTH_BASE,
    REPORT_DEPTH_TOP,
    REPORT_LIFTS_OPEN,
    REPORT_TRAILS_OPEN,
)


@dataclass(frozen=True)
class Fact:
    kind: str
    source_key: str
    value: float
    unit: str
    source: str
    link: str
    source_time: datetime | None
    read_at: datetime
    source_time_basis: str = STATED
    resort_id: str | None = None
    station_id: str | None = None
    center: str | None = None
    model: str | None = None
    ski_day: date | None = None
    detail: Mapping[str, float | str] = field(default_factory=dict)

    @property
    def id(self) -> str:
        """The same value of the same source and time always has the same ID,
        so a second read adds no row."""
        parts = (
            self.kind,
            self.source_key,
            self.resort_id,
            self.station_id,
            self.model,
            self.ski_day,
            self.source_time.timestamp() if self.source_time else None,
            f"{self.value:.6f}",
            self.unit,
        )
        return "f_" + hashlib.sha256(repr(parts).encode()).hexdigest()[:24]
