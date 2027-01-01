"""The results from the database, for a page that runs apart from the collector.

One thread asks for a newer row. A visitor gets the last good results from the
memory, so a new read, a slow database or a lost one never stops the page. How
old the results are is in them (run_at), and the page says it.
"""

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from .. import summary
from . import api

log = logging.getLogger("ski_planner.web")

EVERY_S = 60


class StoredResults:
    what = "results"

    def __init__(
        self,
        read: Callable[[str | None], Mapping | None],
        ratings: summary.Ratings = summary.NO_RATINGS,
    ):
        """`read` gets the time of the results that we have, and gives newer ones
        or None."""
        self._read, self._ratings = read, ratings
        self._data: api.Answer | None = None
        self._run_at: str | None = None
        self._failed = False

    @property
    def backcountry_on(self) -> bool:
        return self._ratings.setting.on

    def get(self) -> dict:
        if self._data is None:
            raise api.NoResults("no_results")
        return self._data.get(datetime.now(UTC))

    def _take(self, data: Mapping | None) -> None:
        if data is not None:
            self._data, self._run_at = api.Answer(data, self._ratings), data["run_at"]

    def refresh(self) -> None:
        try:
            self._take(self._read(self._run_at))
        except Exception as e:
            # The text can hold the address of the database. One line for each
            # change, and not one for each minute.
            if not self._failed:
                log.warning("no new %s from the database: %s", self.what, type(e).__name__)
            self._failed = True
        else:
            if self._failed:
                log.info("the database answers again")
            self._failed = False

    def keep_fresh(self, stop: threading.Event) -> None:
        self.refresh()
        while not stop.wait(EVERY_S):
            self.refresh()


class StoredPlaces(StoredResults):
    """The backcountry places. They can also go away: an empty answer means that
    the list is off, and then the memory keeps nothing of it."""

    what = "places"

    def get(self) -> dict:
        data = self._data
        if data is None:
            raise api.NoResults("no_places")
        return data

    def _take(self, data: Mapping | None) -> None:
        if data is None:
            return
        self._data, self._run_at = (dict(data), data["run_at"]) if data else (None, None)
