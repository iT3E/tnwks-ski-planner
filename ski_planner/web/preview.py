"""The preview site: sample results and sample drives, for work that nobody has
reviewed. It is on only when PREVIEW_DIR is set, and the live site never sets it.

It asks no other host. The strip on the page says what it is. Code of a branch
can remove that strip, so the name of the host is the real mark.
"""

import json
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .. import skiday, summary
from ..register import ResortEntry
from ..router import RouterError
from . import api

DRIVES = "drives.json"
NO_DRIVE = "no_drive_in_the_preview"
STYLE = "/preview.css"
# A town of the page has two decimals, so half a step is the same town.
SAME_TOWN = 0.005
KEEP = timedelta(hours=1)
DAY = re.compile(r'(?<=")\d{4}-\d{2}-\d{2}', re.ASCII)

STRIP = (
    '<p class="preview-strip" role="note"><strong>Preview of unreviewed work.</strong> '
    "Sample snow and sample drives, not a forecast. Only the towns of the list have a "
    "drive time: any other start has no drive time in the preview. "
    "Do not enter a real address.</p>"
)


class SampleResults(api.Results):
    """The sample file, with its days moved so that the first one is the next
    ski day. Else the page would call it too old after a day."""

    def __init__(
        self,
        folder: Path,
        now=lambda: datetime.now(UTC),
        ratings: summary.Ratings = summary.NO_RATINGS,
    ):
        super().__init__(folder, ratings)
        self._now = now
        self._moved_at: datetime | None = None

    def get(self) -> dict:
        now = self._now()
        with self._lock:
            if self._moved_at is None or now - self._moved_at >= KEEP:
                try:
                    data = moved(self.path.read_text(encoding="utf-8"), now)
                    self._data = api.Answer(data, self.ratings)
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    raise api.NoResults("no_results") from None
                self._moved_at = now
            return self._data.get(now)


def moved(text: str, now: datetime) -> dict:
    first = min(day["date"] for day in json.loads(text)["days"])
    by = skiday.days_to_call(now)[0] - date.fromisoformat(first)
    data = json.loads(DAY.sub(lambda m: (date.fromisoformat(m[0]) + by).isoformat(), text))
    data["run_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return data


class SampleDrives:
    """In the place of the router: fixed minutes from the towns of the list."""

    def __init__(self, file: Path, resorts: Iterable[ResortEntry]):
        self.towns = list(json.loads(file.read_text(encoding="utf-8"))["towns"].values())
        self.ids = {(r.lat, r.lon): r.id for r in resorts}

    def drive(self, start, end, ski_day, closures) -> tuple[int, float | None]:
        for town in self.towns:
            if all(
                abs(town[k] - v) < SAME_TOWN for k, v in zip(("lat", "lon"), start, strict=True)
            ):
                minutes = town["minutes"].get(self.ids.get(tuple(end)))
                if minutes is not None:
                    return minutes, None
        raise RouterError(NO_DRIVE)


def mark(page: bytes) -> bytes:
    """A page with the strip on top. The content policy permits no style in the
    page, so it is a file."""
    link = f'<link rel="stylesheet" href="{STYLE}" /></head>'.encode()
    page = page.replace(b"</head>", link, 1).replace(b"<title>", b"<title>PREVIEW: ", 1)
    return page.replace(b"<body>", b"<body>" + STRIP.encode(), 1)
