"""Who fills the table of the zones of each place (docs/zone-join.md).

The forecast loop of the collector asks after each good turn. The files are read again each time.
A place whose answer does not rest on its inputs of now gets a new one. All others keep theirs.
A process of its own makes each answer (zone_run.py), and this module stores it. It has a thread
for that, so a join never holds up a level.

It is off with the avalanche part, and while one of its settings is missing. Then it opens no
file, starts no process, and the loop asks for no map but the one that it always reads.
"""

import json
import logging
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta

from . import forecast_store, place_join, place_zones, places, zone_inputs, zone_outlines
from .config import Config

log = logging.getLogger(__name__)

# Our own numbers.
LONGEST = timedelta(minutes=30)  # for one place
TRIES = 3  # one in each turn
LATER = timedelta(days=1)  # and then one a day, until an input of the place changes
LOOK_S = 1.0  # how soon a stop is seen

COMMAND = (sys.executable, "-m", "ski_planner.zone_run")
# The process gets no address of the database and no key.
KEPT_ENV = ("PATH", "PYTHONPATH", "LANG")


class JoinError(Exception):
    """The text is a word of ours or the class of an error."""


class Stopped(Exception):
    """The collector ends."""


def wanted(settings: Config, listed: Sequence[places.Place]) -> dict[str, dict]:
    """What the answer of each place must rest on, by its ID, without the outlines."""
    files = zone_inputs.load(settings.areas_file, settings.elevation_list)
    found = zone_inputs.of_places(files, [(p.id, [r.id for r in p.routes]) for p in listed])
    return {p.id: {"listed": place_zones.form_of_place(p), **found[p.id]} for p in listed}


class Caller:
    def __init__(
        self,
        settings: Config,
        stop: threading.Event,
        connect: Callable,
        center_id: str,
        command: Sequence[str] = COMMAND,
    ):
        """center_id is the center whose copy has the hash of the outlines."""
        self._settings, self._stop, self._connect = settings, stop, connect
        self._center_id, self._command = center_id, command
        self._outlines: zone_outlines.Outlines | None = None
        self._thread: threading.Thread | None = None
        self._ending = threading.Event()
        # By the ID of the place: for which inputs, how often, and when the last time.
        self._failed: dict[str, tuple[dict, int, datetime]] = {}
        self._strays = 0

    # --- the loop calls these --------------------------------------------------

    def saw(self, maps: Mapping[str, object]) -> str | None:
        """The maps of this read, by center. The answer goes into the copy of the forecast: the
        hash of the outlines, or None when they are not known."""
        try:
            self._outlines = zone_outlines.read(maps, self._settings.map_zones)
        except zone_outlines.OutlinesError as e:
            log.warning("zone join: no outlines: %s", e)
            self._outlines = None
        return self._outlines and self._outlines.version

    def after_turn(self, clock: Callable[[], datetime]) -> None:
        if not self._settings.joins_zones or self.is_busy:
            return
        try:
            listed = places.load(self._settings.places_file)
        except places.PlaceError:
            return  # the loop has said it
        self._tell_strays(listed)
        outlines = self._outlines
        if outlines is None:  # the last read had none, or there was no read since the start
            log.info("zone join: no outlines yet")
            return
        now, want = clock(), wanted(self._settings, listed)
        want = {place: {**x, "outlines": outlines.version} for place, x in want.items()}
        self._failed = {k: v for k, v in self._failed.items() if want.get(k) == v[0]}
        with self._connect(self._settings.database_uri) as db:
            todo = [place for place in place_zones.old_ones(db, want) if self._may_try(place, now)]
        if not todo:
            return
        todo.sort(key=lambda place: place in self._failed)  # one that fails holds up no other
        log.info("zone join: %d of %d places need a new answer", len(todo), len(want))
        self._thread = threading.Thread(
            target=self._run,
            args=({place: want[place] for place in todo}, outlines, now),
            name="zones",
            daemon=True,
        )
        self._thread.start()

    @property
    def is_busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def join(self, seconds: float) -> None:
        if self._thread is not None:
            self._thread.join(seconds)

    def end(self) -> None:
        """Before the command ends: the process must not go on alone."""
        self._ending.set()
        self.join(10 * LOOK_S)

    # --- its own ---------------------------------------------------------------

    def _tell_strays(self, listed: Sequence[places.Place]) -> None:
        """When the number changes, and not in each turn."""
        areas = zone_inputs.load(self._settings.areas_file, None).areas
        number = place_join.areas_of_nobody({p.id for p in listed}, areas)
        if number and number != self._strays:
            log.warning(
                "zone join: %d of the drawn areas name a place that is not in the list. So no "
                "place is known. Put the place into the list, or take its areas out of the file",
                number,
            )
        self._strays = number

    def _may_try(self, place: str, now: datetime) -> bool:
        if place not in self._failed:
            return True
        _, times, last = self._failed[place]
        return times < TRIES or not timedelta(0) <= now - last < LATER

    def _run(
        self, todo: Mapping[str, dict], outlines: zone_outlines.Outlines, now: datetime
    ) -> None:
        faults: Counter[str] = Counter()
        for place, want in todo.items():
            try:
                rows = self._ask(place, want, outlines)
                with self._connect(self._settings.database_uri) as db:
                    self._store(db, rows, outlines.version)
            except Stopped:
                return
            except place_zones.OldError:
                log.info("zone join: the map has changed since, so the rest waits")
                break
            except Exception as e:  # noqa: BLE001  a fault of one place costs only its answer
                times = self._failed[place][1] + 1 if place in self._failed else 1
                self._failed[place] = (want, times, now)
                faults[str(e) if isinstance(e, JoinError) else type(e).__name__] += 1
            else:
                self._failed.pop(place, None)
        for kind, number in sorted(faults.items()):
            log.warning("zone join: no new answer for %d places: %s", number, kind)

    def _store(self, db, rows: list[dict], version: str) -> None:
        def is_of_now() -> bool:
            return forecast_store.outlines_of(db, self._center_id) == version

        place_zones.store(self._settings.avalanche, db, rows, is_of_now)
        zones = {touch["zone"] for row in rows for touch in row["touches"]}
        if missing := len(zones - set(self._settings.avalanche_zones)):
            log.warning(
                "zone join: %d zones of a place are not in AVALANCHE_ZONES, so it has no level",
                missing,
            )

    def _ask(self, place: str, want: dict, outlines: zone_outlines.Outlines) -> list[dict]:
        work = {
            "places": str(self._settings.places_file),
            "areas": str(self._settings.areas_file),
            "elevation_list": str(self._settings.elevation_list),
            "place": place,
            "versions": want,
            "zones": outlines.zones,
        }
        text: str | None = json.dumps(work)
        end = time.monotonic() + LONGEST.total_seconds()
        with subprocess.Popen(
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # a trace can hold the ID of a place
            env={name: os.environ[name] for name in KEPT_ENV if name in os.environ},
            text=True,
        ) as process:
            try:
                while True:
                    try:
                        answer, _ = process.communicate(text, timeout=LOOK_S)
                        break
                    except subprocess.TimeoutExpired:
                        text = None  # it is on its way already
                    if self._stop.is_set() or self._ending.is_set():
                        raise Stopped
                    if time.monotonic() > end:
                        raise JoinError("too_slow")
            finally:
                if process.poll() is None:
                    process.kill()
        try:
            found = json.loads(answer)
        except ValueError:  # it was killed, or it had no memory left for an answer
            raise JoinError(f"ended_with_{process.returncode}") from None
        if process.returncode or "rows" not in found:
            raise JoinError(found.get("error", "no_answer"))
        return found["rows"]
