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
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

from ski_planner.backcountry.feed import MAPS

from . import center_feed, forecast_store, open_meteo, place_zones, places, zone_caller
from .config import Config
from .fetch import Fetcher, SourceError, Stamp

CENTER = center_feed.NWAC

log = logging.getLogger(__name__)

EACH = timedelta(hours=1)  # from start to start, and not the interval of the weather
AGAIN = timedelta(minutes=10)  # after a turn that failed
# Below OPEN_MAX of the store, so a center that is only slow is no broken update.
TURN_MAX = timedelta(minutes=10)
ONCE_WAIT = timedelta(minutes=15)  # with no interval, the command waits for the turn
STOP_WAIT = timedelta(seconds=10)
# One value for one point, whole degrees in the middle of the state. Only the time counts.
TIME_URL = (
    f"https://{open_meteo.HOST}/v1/forecast"
    "?latitude=47&longitude=-121&current=temperature_2m&forecast_days=1"
)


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


def checked(stamps: Iterable[Stamp]) -> dict | None:
    """How far our clock is from the newest Date header of the weather service. None when
    no answer had a time that we can use.

    Only the one host: a resort whose server has a wrong clock would stop the call. An answer
    of a cache is no check. Not each cache says so, and then its time is old. So the newest
    header counts."""
    found = []
    for x in stamps:
        if x.host != open_meteo.HOST or x.is_cached:
            continue
        try:
            found.append((parsedate_to_datetime(x.date) - x.at, x.at))
        except (TypeError, ValueError, OverflowError):  # none, no date, or no time zone
            continue
    if not found:
        return None
    off, at = max(found)
    return {"at": at.isoformat(), "seconds_off": round(off.total_seconds())}


def is_wrong(check: Mapping) -> bool:
    return abs(check["seconds_off"]) > forecast_store.CLOCK_OFF_MAX.total_seconds()


def ask_time(settings: Config) -> dict | None:
    """One small request to the weather service, for the time in its answer. Without it, a
    clock that stood still would stay unseen until the next read of the weather. It is tried
    one time only. When it fails there is no new check, and the old one gets older."""
    hosts = {open_meteo.HOST}
    fetcher = Fetcher(hosts, settings.version, settings.contact, hosts, tries=1)
    try:
        fetcher.get(TIME_URL)
    except SourceError as e:
        log.warning("forecast: the time could not be read: %s", e)
        return None
    check = checked(fetcher.dates)
    if check is None:
        log.warning("forecast: the answer had no time, so the clock is not checked")
    elif is_wrong(check):
        log.warning("forecast: the clock is wrong, so the page gives no level")
    return check


def tidy_zones(settings: Config) -> None:
    """The names of the zones of a place go with the avalanche part, with the place, and when its
    ground changes."""

    def wanted() -> dict[str, dict] | None:
        if not settings.joins_zones:
            return {}
        try:
            return zone_caller.wanted(settings, places.load(settings.places_file))
        except (OSError, ValueError, places.PlaceError) as e:  # its text can name a place
            log.warning("forecast: the list of places could not be read: %s", type(e).__name__)
            return None

    with connect(settings.database_uri) as db:
        place_zones.tidy(settings.avalanche, db, wanted)


def turn(
    settings: Config,
    check: dict | None = None,
    saw: Callable[[Mapping[str, object]], str | None] | None = None,
) -> None:
    """Each of the two deletes what is its own, also when the other one fails. saw gets the maps
    of this read, when the join of the zones is on."""
    try:
        _turn(settings, check, saw)
    finally:
        tidy_zones(settings)


def _turn(settings: Config, check: dict | None, saw: Callable | None) -> None:
    setting = settings.avalanche
    with open_rows(settings) as rows:
        if rows is None:
            return
        if not setting.on:
            forecast_store.tick(setting, rows, None, (), clock)
            return
        check = ask_time(settings) or check
        fetcher = InTime(make_fetcher(settings))
        keep = center_feed.keep_time()
        zones = settings.avalanche_zones
        others = tuple(c for c in MAPS if c.id != CENTER.id)
        more = [center_feed.OtherMaps(others, saw)] if saw and settings.joins_zones else []
        forecast_store.tick(setting, rows, fetcher, zones, clock, keep, CENTER, check, *more)


class Loop:
    def __init__(
        self,
        settings: Config,
        stop: threading.Event,
        log_stop: Callable[[Exception], None],
    ):
        self._settings, self._stop, self._log_stop = settings, stop, log_stop
        self._check: dict | None = None
        self._is_new = threading.Event()  # a check that no turn has stored
        self._zones = zone_caller.Caller(settings, stop, connect, CENTER.id)
        self._thread = threading.Thread(target=self.run, name="forecast", daemon=True)

    def start(self) -> "Loop":
        if self._settings.database_uri:
            self._thread.start()
        elif self._settings.avalanche.on:
            log.warning("forecast: there is no database, so nothing is read")
        return self

    def weather_read(self, stamps: Iterable[Stamp]) -> None:
        """After each read of the weather: check the clock with its answers. They are
        there anyway, so this makes no request."""
        if not self._settings.avalanche.on:
            return
        check = checked(stamps)
        if check is None:
            log.warning("forecast: no weather answer had a time, so the clock is not checked")
            return
        if is_wrong(check):
            log.warning("forecast: the clock is wrong, so the page gives no level")
        self._check = check
        self._is_new.set()

    def _wait(self, seconds: float) -> bool:
        """True at a stop. A new check of the clock ends the wait within a minute."""
        while seconds > 0:
            if self._stop.wait(min(seconds, 60)):
                return True
            if self._is_new.is_set():
                return False
            seconds -= 60
        return False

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
            if self._wait(max(left.total_seconds(), 60)):
                return

    def _one_turn(self) -> bool:
        self._is_new.clear()
        try:
            turn(self._settings, self._check, self._zones.saw)
            self._zones.after_turn(clock)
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
        is_once = self._settings.interval is None and not self._stop.is_set()
        while self._thread.is_alive() or self._zones.is_busy:
            is_once = is_once and not self._stop.is_set()
            if waited >= (ONCE_WAIT if is_once else STOP_WAIT):
                self._zones.end()
                return
            # The one that still works. To wait for a thread that has ended takes no time.
            (self._thread if self._thread.is_alive() else self._zones).join(1)
            waited += timedelta(seconds=1)
        if is_once and self._is_new.is_set():
            self._one_turn()  # the weather was not read yet in the first one
        self._zones.end()
