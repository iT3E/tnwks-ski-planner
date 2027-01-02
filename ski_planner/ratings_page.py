"""The avalanche part of the page: the forecast copy, the rules and the summary together
(docs/backcountry-page.md). It is off by default, and then nobody makes a RatingsPage.

Each answer of the page reads the copy again. Nothing of it is stored.
"""

import logging
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path

from ski_planner import forecast_page, place_votes, place_zones, summary, zone_inputs
from ski_planner.backcountry.view import Inputs, Place, Settings, view, weather_of

log = logging.getLogger(__name__)

# The longest that one answer waits for the database. The visitors wait with it.
WAIT_S = 2.0


def rule_places(data: Mapping, zones: Mapping[str, Mapping]) -> list[Place]:
    """The places of the collector, for the rules.

    The list says which center has the forecast, and not which zones and bands the area of
    the place touches. Only the stored answer of the join says that (place_zones.py). A place
    with no such answer is not proven: it has no level, no class and no rank, and each High of
    a center stops the call for all places."""
    return [place_zones.place_of(p, zones.get(p["id"])) for p in data["places"]]


def no_ground(ski_day: date, now: datetime) -> dict:
    """The parts of Inputs that are not of a center and not of the votes: terrain and
    longest_drive_min.
    Nothing makes them yet, and a place without them is "No data"."""
    return {}


def weather(data: Mapping, ski_day: date) -> dict:
    """The five votes of each place, and the snow of the known hours of a vote with a gap.
    They are in the same file as the list of the places (place_votes.py)."""
    return weather_of(place_votes.read(data, ski_day), place_votes.read_at_least(data, ski_day))


class OneRead:
    """One read of what is stored for all days of an answer, so that they rest on the same row.

    The limits of a connection do not cover each way in which a database can hang. So the
    read has a thread of its own, and the answer waits WAIT_S for it. A read that hangs
    is the only one: no other starts beside it."""

    def __init__(self, read: Callable[[datetime], Mapping | None], wait_s: float = WAIT_S):
        self._read, self._wait_s = read, wait_s
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._at: datetime | None = None
        self._copy: Mapping | None = None
        self._fault: str | None = None
        self._has_failed = False

    def at(self, now: datetime) -> Mapping | None:
        with self._lock:
            if self._at != now:
                self._copy, self._fault = self._ask(now)
                self._at = now
                self._tell()
            if self._fault:
                raise LookupError(self._fault)
            return self._copy

    def _ask(self, now: datetime) -> tuple[Mapping | None, str | None]:
        if self._thread and self._thread.is_alive():
            return None, "the last read still runs"
        found: list[tuple[Mapping | None, str | None]] = []

        def run() -> None:
            try:
                found.append((self._read(now), None))
            except Exception as e:  # noqa: BLE001  its text can hold the address
                found.append((None, type(e).__name__))

        self._thread = threading.Thread(target=run, name="forecast-copy", daemon=True)
        self._thread.start()
        self._thread.join(self._wait_s)
        return found[0] if found else (None, "no answer in time")

    def _tell(self) -> None:
        """One line for each change, and not one for each answer."""
        if self._fault and not self._has_failed:
            log.warning("no avalanche ratings from the database: %s", self._fault)
        elif self._has_failed and not self._fault:
            log.info("the avalanche ratings can be read again")
        self._has_failed = bool(self._fault)


class Names(Mapping):
    """The name of each place, from the list as it is now."""

    def __init__(self, listed: Callable[[], Mapping]):
        self._listed = listed
        self._data: Mapping | None = None
        self._names: dict[str, str] = {}

    def _all(self) -> dict[str, str]:
        data = self._listed()
        if data is not self._data:
            self._names = {p["id"]: p["name"] for p in data["places"]}
            self._data = data
        return self._names

    def __getitem__(self, key: str) -> str:
        return self._all()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._all())

    def __len__(self) -> int:
        return len(self._all())


class RatingsPage:
    """Makes the finished answer of the rules for a ski day."""

    def __init__(
        self,
        setting: Settings,
        listed: Callable[[], Mapping],
        read: Callable[[datetime], Mapping | None],
        places: Callable[[Mapping, Mapping], Sequence[Place]] = rule_places,
        ground: Callable[[date, datetime], Mapping] = no_ground,
        wait_s: float = WAIT_S,
        has_votes: bool = False,
        zones: Callable[[], Mapping[str, Mapping]] = dict,
        ground_now: Callable[[Sequence[Mapping]], Mapping[str, Mapping]] = lambda _: {},
    ):
        """listed gives the places of the collector, read the copy, and zones the stored
        answers of the join, by the ID of the place. places makes the places of the rules from
        the first and the last. ground_now gives the areas and the elevation of each place as the
        files have them now. ground is for what is not built yet: the terrain. Without has_votes
        nobody looks at the votes in the list, and the weather is not known."""
        self._setting, self._listed = setting, listed
        # In one thread and with one wait. A fault of one of them is a fault of both.
        self._stored = OneRead(lambda now: (read(now), zones()), wait_s)
        self._places, self._ground = places, ground
        self._has_votes = has_votes
        self._ground_now = ground_now

    def _inputs(self, data: Mapping, ski_day: date, now: datetime) -> Inputs:
        copy, _ = self._stored.at(now)
        if copy is None:  # no row, or all of it is over: as if the read had failed
            raise LookupError("there is no copy")
        parts = forecast_page.parts(copy, ski_day)
        votes = weather(data, ski_day) if self._has_votes else {}
        return Inputs(**parts, **{**self._ground(ski_day, now), **votes})

    def _zones(self, data: Mapping, now: datetime) -> Mapping[str, Mapping]:
        """Only answers that rest on the files of now and on the map of this same copy."""
        try:
            copy, rows = self._stored.at(now)
        except LookupError:  # the inputs fail in the same way, and then no place has a level
            return {}
        outlines = (copy or {}).get("outlines")
        return place_zones.of_these_inputs(rows, outlines, self._ground_now(data["places"]))

    def answer(self, ski_day: date, now: datetime) -> dict:
        data = self._listed()
        places = self._places(data, self._zones(data, now))
        return view(self._setting, places, lambda: self._inputs(data, ski_day, now), ski_day, now)


def ratings(
    setting: Settings,
    uri: str,
    listed: Callable[[], Mapping],
    has_votes: bool = False,
    zone_files: tuple[Path | None, Path | None] = (None, None),
) -> summary.Ratings:
    """What the summary needs. With the part off, or with no database and so no copy,
    nothing is made that could open a connection."""
    if not (setting.on and uri):
        return summary.Ratings(setting)

    def read(now: datetime) -> Mapping | None:
        return forecast_page.read(setting, uri, now)

    def zones() -> Mapping[str, Mapping]:
        return place_zones.read(setting, uri)

    made = RatingsPage(
        setting,
        listed,
        read,
        has_votes=has_votes,
        zones=zones,
        ground_now=zone_inputs.Reader(*zone_files),
    )
    return summary.Ratings(setting, made.answer, Names(listed))
