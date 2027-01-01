"""One polite reader for each outside source (Design Doc, sections 4.1.2 and 7).

It calls only the hosts it knows, names itself, follows the robots file,
waits between two requests to one host, and stops after a few tries.
"""

import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

log = logging.getLogger(__name__)

PRODUCT = "tnwks-ski-planner"
TIMEOUT_S = 30
TRIES = 3
WAIT_S = (2, 10)  # before the second and the third try
# What a cache says when the answer is its own: "HIT", "TCP_MEM_HIT", "Sample; hit", or the
# number of hits, one for each cache on the way: "0, 2".
CACHE_GAVE = re.compile(
    r"(?<![a-z])(?:hit|stale|updating)(?![a-z])|^[\s\d,]*[1-9][\s\d,]*$", re.IGNORECASE
)
MAX_WAIT_S = 60  # a longer Retry-After or Crawl-delay ends the read
MIN_INTERVAL_S = 1.0  # between two requests to one host
MAX_BYTES = 10_000_000


class SourceError(Exception):
    """A source gave no usable answer. The text is a short code: it goes to
    the log and the database, so it never holds text of a source or a URL."""


class _KnownHosts(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts: Collection[str]):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts.scheme != "https" or parts.hostname not in self.hosts:
            raise SourceError("redirect_to_unknown_host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Once:
    """A fetcher that asks each address one time and keeps the answer. The file
    and the storage then hold the same values, and no source is asked twice."""

    def __init__(self, fetcher: "Fetcher"):
        self._fetcher = fetcher
        self._answers: dict[str, bytes | str] = {}  # the text is an error code

    @property
    def requests(self) -> dict[str, int]:
        return self._fetcher.requests

    @property
    def dates(self) -> list["Stamp"]:
        return self._fetcher.dates

    def get(self, url: str) -> bytes:
        if url not in self._answers:
            try:
                self._answers[url] = self._fetcher.get(url)
            except SourceError as e:
                self._answers[url] = str(e)
        answer = self._answers[url]
        if isinstance(answer, str):
            raise SourceError(answer)
        return answer

    def get_json(self, url: str):
        try:
            return json.loads(self.get(url))
        except ValueError:
            raise SourceError("not_json") from None


@dataclass(frozen=True)
class Stamp:
    """The time of one answer. forecast_loop.checked compares it with our own clock."""

    host: str
    date: str | None  # the Date header
    at: datetime  # our own clock when the answer came
    is_cached: bool = False  # a cache gave it, and then the header can be an old one


def _stamp(host: str, headers: Mapping) -> Stamp:
    return Stamp(host, headers.get("Date"), datetime.now(UTC), _is_cached(headers))


def _is_cached(headers: Mapping) -> bool:
    """An Age that is not 0, or a header of a cache that tells of a hit. An Age that we can
    not read counts too. Each proxy has its own name for such a header."""
    age = headers.get("Age")
    if age is not None and age.strip() != "0":
        return True
    return any(
        "cache" in name.lower() and name.lower() != "cache-control" and CACHE_GAVE.search(value)
        for name, value in headers.items()
    )


class Fetcher:
    def __init__(
        self,
        hosts: Collection[str],
        version: str = "0",
        contact: str = "",
        # Hosts of a documented API whose terms permit our use. Their robots
        # file speaks to crawlers of pages. docs/sources.md gives the reason.
        api_hosts: Collection[str] = (),
        open_: Callable | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        tries: int = TRIES,
    ):
        self.hosts = frozenset(hosts)
        self.api_hosts = frozenset(api_hosts)
        about = "private, non-commercial" + (f"; {contact}" if contact else "")
        self.user_agent = f"{PRODUCT}/{version} ({about})"
        self._open = open_ or urllib.request.build_opener(_KnownHosts(self.hosts)).open
        self._sleep = sleep
        self._monotonic = monotonic
        self._next: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser] = {}
        self.requests: dict[str, int] = {}
        self.tries = tries
        self.dates: list[Stamp] = []  # of each answer, in its order

    def get(self, url: str) -> bytes:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in self.hosts:
            raise SourceError("unknown_host")
        interval = MIN_INTERVAL_S
        if parts.hostname not in self.api_hosts:
            robots = self._robots_of(parts.hostname)
            if not robots.can_fetch(PRODUCT, url):
                raise SourceError("robots_file_forbids")
            interval = max(interval, float(robots.crawl_delay(PRODUCT) or 0))
        return self._read(url, parts.hostname, interval)

    def get_json(self, url: str):
        try:
            return json.loads(self.get(url))
        except ValueError:
            raise SourceError("not_json") from None

    def _robots_of(self, host: str) -> RobotFileParser:
        if host not in self._robots:
            parser = RobotFileParser()
            try:
                text = self._read(f"https://{host}/robots.txt", host, MIN_INTERVAL_S)
                parser.parse(text.decode("utf-8", "replace").splitlines())
            except SourceError as e:
                # RFC 9309: no file means no limits. A file that we cannot
                # read means that we do not know the limits, so we stay out.
                if str(e) not in ("http_404", "http_410"):
                    raise SourceError("robots_file_not_readable") from None
                parser.parse([])
            self._robots[host] = parser
        return self._robots[host]

    def _wait_turn(self, host: str, interval: float) -> None:
        wait = self._next.get(host, 0.0) - self._monotonic()
        if wait > 0:
            self._sleep(wait)
        self._next[host] = self._monotonic() + interval

    def _read(self, url: str, host: str, interval: float) -> bytes:
        if interval > MAX_WAIT_S:
            raise SourceError("crawl_delay_too_long")
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        for attempt in range(self.tries):
            self._wait_turn(host, interval)
            self.requests[host] = self.requests.get(host, 0) + 1
            wait = WAIT_S[min(attempt, len(WAIT_S) - 1)]
            try:
                with self._open(request, timeout=TIMEOUT_S) as answer:
                    headers = getattr(answer, "headers", None) or {}
                    self.dates.append(_stamp(host, headers))
                    body = answer.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise SourceError("answer_too_large")
                return body
            except urllib.error.HTTPError as e:
                code = f"http_{e.code}"
                if e.code != 429 and e.code < 500:
                    raise SourceError(code) from None
                after = (e.headers.get("Retry-After") or "") if e.headers else ""
                if after.isdigit():
                    wait = max(wait, int(after))
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                reason = getattr(e, "reason", e)
                code = "timeout" if isinstance(reason, TimeoutError) else "no_connection"
            except http.client.HTTPException:
                code = "broken_answer"
            if attempt + 1 < self.tries and wait <= MAX_WAIT_S:
                log.info("host %s: %s, trying again in %s s", host, code, wait)
                self._sleep(wait)
            else:
                break
        raise SourceError(code)
