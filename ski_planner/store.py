"""What the commands read from the storage and write to it.

PostgresStore (postgres.py) is the real one. The tests hold a second one in
memory, and one set of tests checks both.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from .facts import Fact
from .rules import RULES_VERSION, Call, Score


@dataclass(frozen=True)
class Person:
    id: str
    lat: float
    lon: float
    limit_minutes: int
    reference: bool = False  # a public town for the score, and nobody


@dataclass(frozen=True)
class Drive:
    person_id: str
    resort_id: str
    ski_day: date
    lat: float
    lon: float
    depart_at: str
    minutes: int  # rules.NO_ROUTE when no road goes there
    km: float | None
    closed: tuple[str, ...]
    source: str
    read_at: datetime


@dataclass(frozen=True)
class Vote:
    resort_id: str
    center: str
    raw_cm: float
    factor: float
    snow_in: Decimal  # raw_cm with the factor, as the rule compares it
    fact_id: str


@dataclass(frozen=True)
class ResortFacts:
    """What stands beside the vote of a resort on the page."""

    open_status: str
    pass_status: str
    report_mode: str
    conflicts: tuple[str, ...] = ()
    report_fact_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class NewCall:
    id: str
    ski_day: date
    window: tuple[datetime, datetime]
    decided_at: datetime
    call: Call
    votes: tuple[Vote, ...]
    resorts: Mapping[str, ResortFacts]
    drives: Mapping[tuple[str, str], int | None]  # (person, resort) to minutes
    limits: Mapping[str, int]
    choices: Mapping[str, str | None]
    rules_version: str = RULES_VERSION
    reference: bool = False  # from the reference starts, so the pick of nobody


@dataclass(frozen=True)
class OldCall:
    """The part of a stored call that the score needs."""

    id: str
    ski_day: date
    outcome: str
    choices: Mapping[str, str | None]
    medians: Mapping[str, float] = field(default_factory=dict)  # inches
    raw_votes: Mapping[tuple[str, str], float] = field(default_factory=dict)
    reference: bool = False


@dataclass(frozen=True)
class PageRun:
    """One run of the page, and whether each of its calls is in the storage."""

    run_at: datetime
    calls_stored: bool


class Store(Protocol):
    def migrate(self) -> list[int]: ...

    def save_page(self, data: Mapping) -> None: ...

    def page_run_before(self, at: datetime) -> PageRun | None:
        """The newest results of the page before that time."""

    def calls_are_stored(self, run_at: datetime) -> None:
        """The mark that each call of this run is in the storage, or did not change."""

    def save_places(self, data: Mapping) -> None: ...

    def remove_places(self) -> None: ...

    def begin_run(self, slot: str, started_at: datetime) -> None: ...

    def save_read(
        self,
        slot: str,
        source_key: str,
        read_at: datetime,
        facts: Iterable[Fact] = (),
        error: str | None = None,
    ) -> None: ...

    def finish_run(self, slot: str, at: datetime, requests: Mapping[str, int]) -> None: ...

    def last_read_at(self, source_key: str) -> datetime | None: ...

    def newest_facts(self, prefix: str, since: datetime) -> list[Fact]:
        """The facts of the last read of each source whose key starts with
        prefix. A source whose last read failed, or is before since, gives
        nothing: its old values are not shown as new."""

    def station_readings(self, since: datetime) -> list[Fact]: ...

    def people(self) -> list[Person]:
        """The active people. With none, the two reference starts of the score,
        and never both kinds."""

    def drives(self, ski_day: date) -> list[Drive]: ...

    def save_drives(self, drives: Iterable[Drive]) -> None: ...

    def publish(self, new: NewCall) -> bool:
        """Store a call and put it on the page. False when it is there."""

    def call_before(
        self, ski_day: date, cutoff: datetime, complete_since: datetime | None = None
    ) -> OldCall | None:
        """The newest call before cutoff. With complete_since: the newest one of the
        reference that has choices to score, and that is not older."""

    def save_scores(
        self, call: OldCall, scores: Iterable[Score], stations: int, at: datetime
    ) -> None: ...

    def save_vote_errors(
        self, ski_day: date, errors: Mapping[tuple[str, str], tuple[float, float]]
    ) -> None: ...

    def vote_errors(self) -> dict[tuple[str, str], list[tuple[float, float]]]:
        """For each (center, resort): the last 30 days, oldest first."""
