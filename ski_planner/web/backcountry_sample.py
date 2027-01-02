"""Invented places and ski days for the backcountry screen.

The setting BACKCOUNTRY_SAMPLE decides: "on" and nothing else. config.py ends the start when a
setting for real data is there as well. These days have their own address, PATH, and come from
the file next to this module, which tests/backcountry_days.py writes.
"""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .. import skiday
from . import sample_land

FILE = Path(__file__).resolve().parent / "backcountry_sample.json"
PATH = "/api/backcountry-sample"
# web/src looks for this tag in the HTML before it asks for PATH.
MARK = b'<meta name="backcountry-sample" content="on" />'
TEXT = "Sample data, not real conditions"
BEFORE_NOW = {"read_at": 1, "issued_at": 2}  # hours


def moved(value, by: timedelta):
    """Shifts every date and time in the file by whole days and keeps the local hour."""
    if isinstance(value, dict):
        return {k: moved(v, by) for k, v in value.items()}
    if isinstance(value, list):
        return [moved(v, by) for v in value]
    if not isinstance(value, str) or value[:2] != "20":
        return value
    try:
        if len(value) == 10:
            return (date.fromisoformat(value) + by).isoformat()
        at = datetime.fromisoformat(value)
    except ValueError:
        return value
    local = at.astimezone(skiday.MOUNTAIN_TIME).replace(tzinfo=None) + by
    return local.replace(tzinfo=skiday.MOUNTAIN_TIME).astimezone(UTC).isoformat()


def read_lately(value, now: datetime):
    """The forecasts of all five days count as read one hour ago and as issued two hours ago. A
    day later in the list would else show a reading that has not happened yet."""
    if isinstance(value, list):
        return [read_lately(v, now) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: read_lately(v, now) for k, v in value.items()}
    for key, hours in BEFORE_NOW.items():
        if out.get(key):
            at = (now - timedelta(hours=hours)).astimezone(UTC)
            out[key] = at.replace(minute=0, second=0, microsecond=0).isoformat()
    return out


class SampleDays:
    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC), file: Path = FILE):
        self._now = now
        self._data = json.loads(file.read_text(encoding="utf-8"))
        self.land = sample_land.SampleLand(self._data["places"])

    def get(self) -> dict:
        """Day one becomes the coming ski day, so every value is still valid."""
        now = self._now()
        by = skiday.days_to_call(now)[0] - date.fromisoformat(self._data["days"][0]["ski_day"])
        made = read_lately(moved(self._data, by), now)
        return {
            **made,
            "sample": TEXT,
            "server_time": now.astimezone(UTC).isoformat(),
            "land": sample_land.PATH,
        }


def mark(page: bytes) -> bytes:
    return page.replace(b"</head>", MARK + b"</head>", 1)
