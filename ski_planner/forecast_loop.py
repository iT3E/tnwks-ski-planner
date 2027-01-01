"""The loop of the forecast copy, beside the one of the weather
(docs/backcountry-copy.md).

Off by default. It has a thread, a reader and a database session of its own, so a
slow or failing center never holds up the weather, the stored page or the score,
and none of them holds up this loop. What it reads goes into one table, and never
into the results of the page.

With one of the two settings off it asks nobody and takes no lock. It only deletes
what an earlier run has left.
"""

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from . import center_feed, forecast_store
from .config import Config
from .fetch import Fetcher, SourceError

CENTER = center_feed.NWAC

log = logging.getLogger(__name__)

EACH = timedelta(hours=1)  # from start to start, and not the interval of the weather
AGAIN = timedelta(minutes=10)  # after a turn that failed
# Below OPEN_MAX of the store, so a center that is only slow is no broken update.
TURN_MAX = timedelta(minutes=10)
ONCE_WAIT = timedelta(minutes=15)  # with no interval, the command waits for the turn
STOP_WAIT = timedelta(seconds=10)


def clock() -> datetime:
    return datetime.now(UTC)


def connect(uri: str, *, read_only: bool = False):
    """One session. No pool: the lock of a turn belongs to its session."""
    import psycopg
    from psycopg.rows import dict_row

    options = "-c statement_timeout=10s"
    if read_only:
        options += " -c default_transaction_read_only=on"
    return psycopg.connect(
        uri,
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=5 if read_only else 15,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=3,
        options=options,
    )


@contextmanager
def open_rows(settings: Config) -> Iterator[forecast_store.Rows | None]:
    """The storage for one turn, in one session from the start to the end. None
    when there is no table and so nothing to delete."""
    with connect(settings.database_uri) as db:
        if not forecast_store.has_table(db):
            if not settings.avalanche.on:
                yield None
                return
            # The weather loop does this too, but only after its first read.
            from .postgres import PostgresStore

            with PostgresStore(settings.database_uri) as store:
                store.migrate()
        yield forecast_store.PostgresRows(db, CENTER)


def make_fetcher(settings: Config) -> Fetcher:
    """It knows one host, and names the app and no person."""
    hosts = {center_feed.HOST}
    return Fetcher(hosts, settings.version, api_hosts=hosts)


class InTime:
    """A reader that stops asking when the turn takes too long. The zones that are
    left count as zones with no answer."""

    def __init__(self, fetcher, monotonic: Callable[[], float] = time.monotonic):
        self._fetcher, self._monotonic = fetcher, monotonic
        self._end = monotonic() + TURN_MAX.total_seconds()

    def get_json(self, url: str) -> object:
        if self._monotonic() >= self._end:
            raise SourceError("turn_too_long")
        return self._fetcher.get_json(url)


def turn(settings: Config) -> None:
    setting = settings.avalanche
    with open_rows(settings) as rows:
        if rows is None:
            return
        if not setting.on:
            forecast_store.tick(setting, rows, None, (), clock)
            return
        fetcher = InTime(make_fetcher(settings))
        keep = center_feed.keep_time()
        forecast_store.tick(setting, rows, fetcher, settings.avalanche_zones, clock, keep, CENTER)


class Loop:
    def __init__(
        self,
        settings: Config,
        stop: threading.Event,
        log_stop: Callable[[Exception], None],
    ):
        self._settings, self._stop, self._log_stop = settings, stop, log_stop
        self._thread = threading.Thread(target=self.run, name="forecast", daemon=True)

    def start(self) -> "Loop":
        if self._settings.database_uri:
            self._thread.start()
        elif self._settings.avalanche.on:
            log.warning("forecast: there is no database, so nothing is read")
        return self

    def run(self) -> None:
        if self._settings.avalanche.on and not self._settings.avalanche_zones:
            log.warning("forecast: no zone is set, so nothing is read")
        while True:
            started = clock()
            each = EACH if self._one_turn() else AGAIN
            if self._settings.interval is None:
                return
            # Never more than one time, also when somebody sets the clock in a turn.
            left = min(started + each - clock(), each)
            if self._stop.wait(max(left.total_seconds(), 60)):
                return

    def _one_turn(self) -> bool:
        try:
            turn(self._settings)
        except forecast_store.Busy:
            log.info("forecast: another collector is at work")
        except Exception as e:  # noqa: BLE001  a fault here must not end the loop
            self._log_stop(e)
        else:
            return True
        return False

    def finish(self) -> None:
        """Before the command ends. An update that breaks off costs the rank until
        each zone has answered again, so it gets a moment to end."""
        waited = timedelta()
        while self._thread.is_alive():
            is_once = self._settings.interval is None and not self._stop.is_set()
            if waited >= (ONCE_WAIT if is_once else STOP_WAIT):
                return
            self._thread.join(1)
            waited += timedelta(seconds=1)
