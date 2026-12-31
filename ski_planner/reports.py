"""The reports of the resorts that permit a reader (Design Doc, Appendix A).

A reader takes numbers and times only, each in a range, and never a text. A
page that changed gives a missing report and never a guess. Each reader needs
a note in docs/resort-terms/ first.
"""

import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit

from . import facts
from .fetch import Fetcher, SourceError
from .register import READ, ResortEntry
from .rules import NOT_KNOWN, OPEN, report_is_old
from .skiday import MOUNTAIN_TIME, days_to_call

log = logging.getLogger(__name__)

IN_CM = 2.54

# Section 4.1.2: a page four times a day at most. One minute less than 6 hours,
# for a loop that starts a little early.
MIN_INTERVAL = timedelta(hours=6) - timedelta(minutes=1)

# Ranges in inches, or in lifts and trails. A number outside is a broken page.
LIMITS = {
    facts.REPORT_NEW_24H: (0, 84),
    facts.REPORT_NEW_48H: (0, 120),
    facts.REPORT_NEW_72H: (0, 150),
    facts.REPORT_DEPTH_BASE: (0, 400),
    facts.REPORT_DEPTH_TOP: (0, 400),
    facts.REPORT_LIFTS_OPEN: (0, 60),
    facts.REPORT_TRAILS_OPEN: (0, 300),
}
COUNTS = {facts.REPORT_LIFTS_OPEN: "lifts", facts.REPORT_TRAILS_OPEN: "trails"}


@dataclass(frozen=True)
class Report:
    values: dict[str, float]  # in the unit of the page
    time: datetime | None
    # The values that come from a page with no time of its own.
    no_time: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Reader:
    urls: tuple[str, ...]
    parse: Callable[..., Report]


def _number(pattern: str, text: str) -> float | None:
    found = re.findall(pattern, text)
    # Two different numbers for one label: we do not know which one is right.
    return float(found[0]) if len(set(found)) == 1 else None


def _local(at: datetime) -> datetime:
    return at.replace(tzinfo=MOUNTAIN_TIME).astimezone(UTC)


def parse_mt_bachelor(snow: str, lifts: str) -> Report:
    """Two plain texts that the resort offers to agents."""
    values = {}
    for kind, label in (
        (facts.REPORT_NEW_24H, "24 Hour Total"),
        (facts.REPORT_NEW_48H, "48 Hour Total"),
        (facts.REPORT_NEW_72H, "72 Hour Total"),
    ):
        values[kind] = _number(rf"(?m)^{label}: (\d+(?:\.\d+)?) inch(?:es)?\s*$", snow)
    values[facts.REPORT_DEPTH_BASE] = _number(r"(?m)^Base Depth: (\d+(?:\.\d+)?)\s*$", snow)
    published = re.search(r"(?m)^Published Date: (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s*$", snow)

    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in lifts.splitlines()
        if line.startswith("|")
    ]
    if rows and rows[0][:3] == ["Name", "Sector", "Status"]:
        # The summer rows of the same lifts are in the table too.
        winter = [r for r in rows[2:] if len(r) > 2 and "BIKE" not in r[1].upper()]
        if winter:
            values[facts.REPORT_LIFTS_OPEN] = sum(r[2].lower() == "open" for r in winter)
    at = _local(datetime.fromisoformat(published.group(1))) if published else None
    # The time is the one of the snow report. The table of lifts states none.
    return Report(values, at, frozenset({facts.REPORT_LIFTS_OPEN}))


class _Text(HTMLParser):
    BLOCKS = {"p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4", "table", "section"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        self.parts.append("\n" if tag in self.BLOCKS else " ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        self.parts.append("\n" if tag in self.BLOCKS else " ")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_text(page: str) -> str:
    parser = _Text()
    parser.feed(page)
    parser.close()
    text = "".join(parser.parts).replace("\xa0", " ").replace("”", '"').replace("″", '"')
    lines = (re.sub(r"[ \t\r]+", " ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def parse_mt_spokane(page: str) -> Report:
    """A table with one label and one number in each row."""
    text = html_text(page)
    # The resort serves the same table as HTML, and as Markdown for agents.
    gap = r"[\s|*]*"
    inches = gap + r"(\d+(?:\.\d+)?)\s*\""
    values = {
        facts.REPORT_NEW_24H: _number(r"New Snow in Last 24 Hours" + inches, text),
        facts.REPORT_NEW_48H: _number(r"New Snow in Last 48 Hours" + inches, text),
        facts.REPORT_DEPTH_BASE: _number(r"Base Depth" + inches, text),
        facts.REPORT_DEPTH_TOP: _number(r"Summit Depth" + inches, text),
        facts.REPORT_TRAILS_OPEN: _number(r"Number of Trails Open" + gap + r"(\d+)\b", text),
    }
    stated = re.search(
        r"[A-Z][a-z]+day, ([A-Z][a-z]+ \d{1,2}, \d{4})\s*\|\s*(\d{1,2})(?::(\d\d))?\s*([ap])m\b",
        text,
    )
    at = None
    if stated:
        day, hour, minute, half = stated.groups()
        try:
            at = _local(
                datetime.strptime(f"{day} {hour}:{minute or '00'} {half}m", "%B %d, %Y %I:%M %p")
            )
        except ValueError:
            at = None
    return Report(values, at)


READERS = {
    "mt-bachelor": Reader(
        (
            "https://api.mtbachelor.com/api/v1/dor/agent-friendly/snow-reports",
            "https://api.mtbachelor.com/api/v1/dor/agent-friendly/lifts",
        ),
        parse_mt_bachelor,
    ),
    "mt-spokane": Reader(("https://www.mtspokane.com/conditions",), parse_mt_spokane),
}
HOSTS = frozenset(urlsplit(url).hostname for r in READERS.values() for url in r.urls)
# The feed that Mt. Bachelor offers to agents. Its host has no robots file: the
# address leads to the home page of the resort. See docs/sources.md.
API_HOSTS = frozenset({"api.mtbachelor.com"})


def source_key(resort_id: str) -> str:
    return "report:" + resort_id


def read(fetcher: Fetcher, resort: ResortEntry, now: datetime) -> list[facts.Fact]:
    reader = READERS[resort.id]
    pages = [fetcher.get(url).decode("utf-8", "replace") for url in reader.urls]
    try:
        report = reader.parse(*pages)
        at = report.time
        # A time in the future is a broken page. One hour is for a slow clock.
        future = at is not None and at > now + timedelta(hours=1)
    except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError):
        raise SourceError("unknown_format") from None
    if future:
        raise SourceError("report_from_the_future")
    out = []
    for kind, value in report.values.items():
        if value is None:
            continue
        low, high = LIMITS[kind]
        if not low <= value <= high:
            raise SourceError("number_out_of_range")
        count = kind in COUNTS
        stated = None if kind in report.no_time else at
        out.append(
            facts.Fact(
                kind=kind,
                source_key=source_key(resort.id),
                value=float(value) if count else round(value * IN_CM, 2),
                unit="count" if count else "cm",
                source=resort.name,
                link=resort.link,
                source_time=stated,
                source_time_basis=facts.STATED if stated else facts.NOT_GIVEN,
                read_at=now,
                resort_id=resort.id,
                detail={} if count else {"stated_value": value, "stated_unit": "in"},
            )
        )
    if not out:
        raise SourceError("no_number_found")
    return out


def report_time(found: Mapping[str, facts.Fact]) -> datetime | None:
    """The time that the resort states. A count can have none of its own."""
    return max((f.source_time for f in found.values() if f.source_time), default=None)


def none_open(
    day: date, found: Mapping[str, facts.Fact], now: datetime
) -> tuple[str, datetime | None] | None:
    """What the resort counts as zero, "lifts" or "trails", and the time of
    that count. The page shows it, and the rule does not use it.

    It is for the next ski day only, as the open status is. Its own time tells
    if it is too old, and not the time of another part of the report. A count
    with no time of its own is as old as our read."""
    if day != days_to_call(now)[0]:
        return None
    for kind, name in COUNTS.items():
        zero = found.get(kind)
        if zero and zero.value == 0 and not report_is_old(zero.source_time or zero.read_at, now):
            return name, zero.source_time
    return None


def status_on(day: date, found: Mapping[str, facts.Fact], now: datetime) -> str:
    """The open status for the rule: open, or not known. A report tells about
    today, so it counts for the next ski day only. An old report tells nothing.

    A count of zero never means closed. It can be from before the lifts start,
    or from a day of strong wind, and the next day can be open. rules.CLOSED is
    for a source that says it in words, and no reader gives that today."""
    if day != days_to_call(now)[0] or report_is_old(report_time(found), now):
        return NOT_KNOWN
    counts = [found[k].value for k in COUNTS if k in found]
    return OPEN if counts and min(counts) > 0 else NOT_KNOWN


class Newest:
    """The newest report of each resort, read four times a day at most. A
    resort that fails is not in the answer, and does not stop the others."""

    def __init__(self, read_at: datetime | None = None):
        self.read_at = read_at
        self.found: dict[str, dict[str, facts.Fact]] = {}
        self.failed: dict[str, str] = {}

    def get(
        self, fetcher: Fetcher, resorts: Iterable[ResortEntry], now: datetime
    ) -> Mapping[str, Mapping[str, facts.Fact]]:
        if self.read_at is None or now - self.read_at >= MIN_INTERVAL:
            self.read_at, self.found, self.failed = now, {}, {}
            for resort in resorts:
                if resort.report != READ:
                    continue
                try:
                    self.found[resort.id] = {f.kind: f for f in read(fetcher, resort, now)}
                except SourceError as e:
                    self.failed[resort.id] = str(e)
                    log.warning("source %s: %s", source_key(resort.id), e)
        return self.found
