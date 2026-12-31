"""The results from the database, for a page that runs apart from the collector.

One thread asks for a newer row. A visitor gets the last good results from the
memory, so a new read, a slow database or a lost one never stops the page. How
old the results are is in them (run_at), and the page says it.
"""

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from . import api

log = logging.getLogger("ski_planner.web")

EVERY_S = 60


class StoredResults:
    def __init__(self, read: Callable[[str | None], Mapping | None]):
        """`read` gets the time of the results that we have, and gives newer ones
        or None."""
        self._read = read
        self._data: api.Answer | None = None
        self._run_at: str | None = None
        self._failed = False

    def get(self) -> dict:
        if self._data is None:
            raise api.NoResults("no_results")
        return self._data.get(datetime.now(UTC))

    def refresh(self) -> None:
        try:
            data = self._read(self._run_at)
            if data is not None:
                self._data, self._run_at = api.Answer(data), data["run_at"]
        except Exception as e:
            # The text can hold the address of the database. One line for each
            # change, and not one for each minute.
            if not self._failed:
                log.warning("no new results from the database: %s", type(e).__name__)
            self._failed = True
        else:
            if self._failed:
                log.info("the database answers again")
            self._failed = False

    def keep_fresh(self, stop: threading.Event) -> None:
        self.refresh()
        while not stop.wait(EVERY_S):
            self.refresh()
