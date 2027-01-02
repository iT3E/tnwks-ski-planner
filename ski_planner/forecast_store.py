"""Where the copy of the published forecast stays, and when it goes
(docs/backcountry-copy.md).

Off by default, like the reader, and nothing calls it yet. The collector calls
"tick". The page calls "for_page", which only reads. With the setting off, "tick"
deletes the copy, and "for_page" does not read it.

Three things hold here. Only the fields that the rules need are kept. Each part
goes at its own end, and the row says when all of it is over. And a High never
goes with a copy without a word: a copy that is lost, broken or half done counts
as one that may hold a High, until the map of the center can be read again.
"""

import logging
from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Protocol

from ski_planner import center_feed
from ski_planner.backcountry.feed import (
    BAD_ITEM,
    BANDS,
    HIGH,
    ISSUE_MAX_AGE,
    MAP_MAX_AGE,
    NO_RATING,
    NO_RATING_WORD,
    NWAC,
    WORDS,
    Center,
    age_of,
    can_be_stored,
    has_high,
    high_ends,
    possible_ends,
    sounds_high,
    time_of,
)
from ski_planner.backcountry.view import Settings

log = logging.getLogger(__name__)

KEEP = timedelta(hours=center_feed.KEEP_HOURS)
# Our own number. An update takes a few minutes. When it is open for longer, the
# collector stopped in it, and nobody knows what the center said.
OPEN_MAX = timedelta(minutes=15)
CLOCKS = timedelta(minutes=1)  # our own number: how far two clocks may differ
# Our own number: how long a turn waits for a clock that does not fit to the row.
WAIT_MAX = timedelta(hours=3)
# Our own numbers for the check of the clock. A Date header has whole seconds, and an
# answer can take half a minute. Five minutes are more than that, and nothing beside the
# 6 hours that a read counts.
CLOCK_OFF_MAX = timedelta(minutes=5)
# The weather is read each 6 hours. One hour more, so that the next check can come first.
CLOCK_KEEP = timedelta(hours=7)
# The collector checks the clock each hour, and a turn can take some minutes. So the next
# check is in the row at most this long after the last one. Our own number.
CLOCK_NEXT = timedelta(minutes=65)
RATINGS = {NO_RATING: NO_RATING_WORD, **WORDS}


@dataclass(frozen=True)
class Row:
    data: object = field(repr=False)  # a log can not show a level
    delete_after: datetime
    open_since: datetime | None = None  # an update has begun, and is not stored
    # Another one after each change of the row, by whoever made it.
    version: str = field(default="", compare=False)


class Busy(Exception):
    """Another collector has the lock."""


class Changed(Exception):
    """The row is not the one that we have read or written last."""


class Rows(Protocol):
    """The one row of a center. A fault of the storage is raised. "old" is the row
    as the caller knows it, and None when there is none. When the storage has
    another one, nothing is changed and Changed is raised."""

    def locked(self) -> AbstractContextManager:
        """Only one collector at a time. Busy when another one is at work: it does
        not wait, because "now" would be old after that."""

    def read(self) -> Row | None: ...

    def put(self, old: Row | None, new: Row) -> Row:
        """Gives the new row with its version."""

    def remove(self, old: Row) -> None: ...

    def clear(self) -> None:
        """The setting is off: nothing stays, whoever wrote it."""


@dataclass(frozen=True)
class Kept:
    copy: dict | None = field(repr=False)  # None when nothing is left
    delete_after: datetime | None  # the end of the last part
    too_old: int  # each High that ends by its age, and by no answer and no end time


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or not can_be_stored(value):
        raise ValueError("text")
    return value


def _rating(part: Mapping) -> dict:
    number, word = part["danger"], part["rating"]
    if number is None:
        if word not in (None, WORDS[HIGH]):
            raise ValueError("rating")
    elif type(number) is not int or word != RATINGS[number]:
        raise ValueError("rating")
    return {"danger": number, "rating": word}


def _reading(item: Mapping) -> dict:
    """The fields that feed.levels reads, and no other one."""
    on_map = item["map_danger"]
    if on_map is not None and (type(on_map) is not int or on_map not in WORDS):
        raise ValueError("map_danger")
    return {
        **{key: _text(item[key]) for key in ("center", "center_name", "zone", "link")},
        **{key: time_of(item[key]).isoformat() for key in ("issued", "expires", "read_at")},
        "ratings": {band: _rating(item["ratings"][band]) for band in BANDS},
        "map_danger": on_map,
    }


def _possible(item: Mapping, now: datetime) -> dict:
    if item["word"] not in WORDS.values():
        raise ValueError("possible")
    # A time that is not here yet counts as now, so that the High does not go.
    read_at = min(time_of(item["read_at"]), now)
    until = item.get("until")
    return {
        **{key: _text(item[key]) for key in ("center", "center_name")},
        "zone": "" if item["zone"] == "" else _text(item["zone"]),
        "word": item["word"],
        "is_guess": item.get("is_guess") is True,
        "until": None if until is None else time_of(until).isoformat(),
        "read_at": read_at.isoformat(),
    }


def _marks(item: Mapping) -> list[dict]:
    """What stays of a reading that has ended: that it was here, and when it ended.
    No rating, no text and no link."""
    if item["map_danger"] is not None:
        return []
    return [
        {"center": item["center"], "zone": item["zone"], "band": band, "ended": item["expires"]}
        for band in BANDS
        if item["ratings"][band]["danger"] in WORDS
    ]


def _mark(item: Mapping) -> dict:
    if item["band"] not in BANDS:
        raise ValueError("band")
    return {
        "center": _text(item["center"]),
        "zone": _text(item["zone"]),
        "band": item["band"],
        "ended": time_of(item["ended"]).isoformat(),
    }


def _ended(marks: Iterable, readings: list[dict], now: datetime) -> list[dict]:
    """The marks that may stay: for 72 hours, and not beside a new reading. One that
    nobody can read goes. It only gives a reason, so no High can go with it."""
    new = {(x["center"], x["zone"]) for x in readings}
    found: dict[tuple, dict] = {}
    for raw in marks if isinstance(marks, list) else ():
        try:
            mark = _mark(raw)
            key, at = (mark["center"], mark["zone"], mark["band"]), time_of(mark["ended"])
            is_new = key not in found or time_of(found[key]["ended"]) < at
            if key[:2] not in new and at <= now <= at + ISSUE_MAX_AGE and is_new:
                found[key] = mark
        except BAD_ITEM:
            continue
    return [found[key] for key in sorted(found)]


def _end_of(marks: list[dict]) -> datetime:
    return max(time_of(x["ended"]) for x in marks) + ISSUE_MAX_AGE


def _on_map(item: Mapping) -> dict:
    if type(item["danger"]) is not int or not NO_RATING < item["danger"] < HIGH:
        raise ValueError("danger")
    return {
        "center": _text(item["center"]),
        "zone": _text(item["zone"]),
        "danger": item["danger"],
        "read_at": time_of(item["read_at"]).isoformat(),
    }


def lost(center: Center, at: datetime, zones: Collection[str] = ()) -> list[dict]:
    """Nobody can say what the copy held. A High of any zone is possible, so the
    page gives no rank. The first one goes with the next map that can be read. Each
    zone that we want has its own one, which stays until that zone gives an answer."""
    return [
        {
            "center": center.id,
            "center_name": center.name,
            "zone": zone,
            "word": WORDS[HIGH],
            "is_guess": True,
            "until": None,
            "read_at": at.isoformat(),
        }
        for zone in ("", *sorted(zones))
    ]


def _is_ahead(at: object, now: datetime) -> bool:
    try:
        return time_of(at) > now + CLOCKS
    except BAD_ITEM:
        return False


def _seen(at: object, now: datetime, latest: datetime | None) -> str:
    """The time of a read. The clock of the page can be a little behind the one of
    the collector, and then a read of just now is still to come. No read was after
    "latest", whatever a clock that was early wrote down."""
    found = time_of(at)
    found = now if now < found <= now + CLOCKS else found
    return (found if latest is None else min(found, latest)).isoformat()


def _waited_since(copy: Mapping) -> datetime | None:
    """A turn has waited, so each read of the row was before that time. If it was the
    late clock of that turn, the reads only look older than they are."""
    try:
        return time_of(copy["ahead_since"])
    except BAD_ITEM:
        return None


def _items(copy: Mapping, part: str) -> Iterable:
    items = copy.get(part)
    if items is None:
        return ()
    if not isinstance(items, list):
        raise TypeError(part)
    return items


def _is_high(item: Mapping) -> bool:
    ratings = [value for band in BANDS for value in item["ratings"][band].values()]
    return any(map(sounds_high, [item["map_danger"], *ratings]))


def needed(
    copy: object,
    now: datetime,
    keep: timedelta = KEEP,
    center: Center = NWAC,
    zones: Collection[str] = (),
) -> Kept:
    """What may stay of a copy. A part that nobody can read goes, and "lost"
    takes its place when it can have held a High."""
    ends: list[datetime] = []
    found: dict[str, list] = {
        "readings": [],
        "held": [],
        "possible_high": [],
        "zones_on_map": [],
    }
    too_old, over = 0, []
    is_lost = not isinstance(copy, Mapping) or copy.get("schema") != center_feed.SCHEMA
    copy = {} if is_lost else copy
    # A request that is still to come: a clock was wrong, and what that turn has
    # deleted is not known.
    is_ahead = _is_ahead(copy.get("tried_at"), now)
    is_lost = is_lost or is_ahead
    # While it is still ahead, its reads stay ahead too, and give no level.
    latest = None if is_ahead else _waited_since(copy)

    for part in ("readings", "held"):
        try:
            items = _items(copy, part)
        except TypeError:
            is_lost = True
            continue
        for raw in items:
            try:
                item = _reading(raw)
                item["read_at"] = _seen(item["read_at"], now, latest)
                expires, high_to = time_of(item["expires"]), high_ends(item)
                kept_to = min(expires, time_of(item["read_at"]) + keep)
                is_new = part == "readings" and timedelta(0) <= age_of(item["read_at"], now) <= keep
                if is_new and expires > now:
                    found["readings"].append(item)
                    ends.append(max(kept_to, high_to) if _is_high(item) else kept_to)
                elif has_high(item, now):
                    # Its High is not over, so it stays for that only.
                    found["held"].append(item)
                    ends.append(high_to)
                elif expires <= now:
                    over += _marks(item)
                elif _is_high(item):
                    too_old += 1
            except BAD_ITEM:
                is_lost = True

    try:
        possible = _items(copy, "possible_high")
    except TypeError:
        possible, is_lost = (), True
    for raw in possible:
        try:
            item = _possible(raw, now)
            end = possible_ends(item)
            if end >= now:
                found["possible_high"].append(item)
                ends.append(end)
            else:
                too_old += sounds_high(item["word"])
        except BAD_ITEM:
            is_lost = True
    if is_lost:
        found["possible_high"] += lost(center, now, zones)
        ends.append(now + ISSUE_MAX_AGE)

    # The rest only makes the stop smaller, or the log better. In doubt it goes.
    try:
        for raw in _items(copy, "zones_on_map"):
            item = _on_map(raw)
            item["read_at"] = _seen(item["read_at"], now, latest)
            if timedelta(0) <= age_of(item["read_at"], now) <= MAP_MAX_AGE:
                found["zones_on_map"].append(item)
                ends.append(time_of(item["read_at"]) + MAP_MAX_AGE)
    except BAD_ITEM:
        found["zones_on_map"] = []
    tried_at, faults = None, {}
    try:
        at = time_of(_seen(copy["tried_at"], now, latest))
        if timedelta(0) <= now - at <= MAP_MAX_AGE:
            tried_at = at.isoformat()
            ends.append(at + MAP_MAX_AGE)
            # A code of ours is one word. Anything else can be a text of the center.
            faults = {
                _text(zone): code if isinstance(code, str) and code.isidentifier() else "other"
                for zone, code in copy["faults"].items()
            }
    except BAD_ITEM:
        pass
    outlines = copy.get("outlines")
    marks = copy.get("ended")
    marks = _ended([*(marks if isinstance(marks, list) else ()), *over], found["readings"], now)
    if marks:
        ends.append(_end_of(marks))
    if not ends:
        return Kept(None, None, too_old)
    kept = {"schema": center_feed.SCHEMA, "tried_at": tried_at, **found, "faults": faults}
    if marks:
        kept["ended"] = marks
    if tried_at and isinstance(outlines, str):  # it is from that read, and ends with it
        kept["outlines"] = outlines
    return Kept(kept, max(ends), too_old)


def _checked(data: object) -> dict | None:
    """The last check of the clock, as the row has it: when, and how far off."""
    try:
        check = data["clock"]
        off = check["seconds_off"]
        if type(off) is not int:
            return None
        return {"at": time_of(check["at"]).isoformat(), "seconds_off": off}
    except BAD_ITEM:
        return None


def clock_is_right(data: object, now: datetime) -> bool:
    """Only a check says so. None, an old one, or one that nobody can read does not."""
    check = _checked(data)
    return (
        check is not None
        and -CLOCKS <= now - time_of(check["at"]) <= CLOCK_KEEP
        and abs(check["seconds_off"]) <= CLOCK_OFF_MAX.total_seconds()
    )


def _with_no_clock(copy: dict, now: datetime, center: Center) -> dict:
    """With a wrong clock, an old rating can look new. So no reading gives a level, and
    a High is possible everywhere. What the copy knows of a High stays."""
    highs = [x for x in copy["readings"] if has_high(x, now)]
    return {
        **copy,
        "readings": [],
        "held": [*copy["held"], *highs],
        "possible_high": [*copy["possible_high"], *lost(center, now)],
        "zones_on_map": [],
    }


def _of_row(
    row: Row | None,
    now: datetime,
    keep: timedelta,
    center: Center,
    open_max: timedelta | None,  # None: each open update is one that broke off
    zones: Collection[str] = (),
) -> Kept:
    if row is None:
        return Kept(None, None, 0)
    data = row.data
    since = row.open_since
    is_running = open_max is not None and since and -CLOCKS <= now - since <= open_max
    if since is not None and not is_running:
        # An update began, and its answers were never stored. The old data can
        # say "Low" where the center has said High since.
        since = min(since, now)
        data = dict(data) if isinstance(data, Mapping) else {}
        possible = data.get("possible_high")
        possible = [*possible] if isinstance(possible, list) else []
        data |= {"possible_high": [*possible, *lost(center, since, zones)]}
        data["tried_at"] = since.isoformat()
        data.pop("outlines", None)  # the answer that was lost can have had others
    kept = needed(data, now, keep, center, zones)
    if row.delete_after >= now:
        return kept
    # All of it is over. Only the marks say so.
    marks = (kept.copy or {}).get("ended")
    if not marks:
        return Kept(None, None, kept.too_old)
    only = needed({"schema": center_feed.SCHEMA, "ended": marks}, now, keep, center)
    return replace(only, too_old=kept.too_old)


def _waiting(row: Row, now: datetime) -> Row | None:
    """The row with the time since when it waits, or None when the turn can go on.

    The last request of the row is still to come. So this clock is late, or the one
    of that turn was early, and the row does not say which. With a late clock, each
    time that this turn stores would be too old as soon as the clock is right, and a
    High would end with it. So the turn leaves all as it is. When that does not end,
    the early clock was the one before, and the store goes on with the time of now."""
    data = row.data if isinstance(row.data, Mapping) else {}
    is_open_ahead = row.open_since is not None and row.open_since > now + CLOCKS
    if not is_open_ahead and not _is_ahead(data.get("tried_at"), now):
        return None
    try:
        since = min(time_of(data["ahead_since"]), now)
    except BAD_ITEM:
        since = now
    if now - since >= WAIT_MAX:
        return None
    return replace(row, data={**data, "ahead_since": since.isoformat()})


class _OpensFirst:
    """Marks the row before the first request. When that fails, there is no
    request: an answer that nobody can store is no use."""

    def __init__(self, fetcher, before: Callable[[], None]):
        self.fetcher, self.before, self.is_open = fetcher, before, False

    def get_json(self, url: str) -> object:
        if not self.is_open:
            self.before()
            self.is_open = True
        return self.fetcher.get_json(url)


def tick(
    setting: Settings,
    rows: Rows,
    fetcher,
    wanted: Collection[str],
    clock: Callable[[], datetime],
    keep: timedelta = KEEP,
    center: Center = NWAC,
    check: Mapping | None = None,
    maps: center_feed.OtherMaps | None = None,
) -> dict | None:
    """One turn of the collector: delete what is over, read the center when it is
    time, and store the result. The old parts go before the request, so they also
    go when the center does not answer or the update breaks off.

    It holds the lock from the first read to the last write. If that lock fails,
    each write still needs the row as this turn knows it, so an old answer can not
    take the place of a newer one.

    It asks the clock after it has the lock. An older time, such as the start of
    the run, would make what another collector has just stored a thing to come.

    "check" is a new check of the clock (forecast_loop.checked). Without one, the check
    of the row stays, and gets old."""
    if not setting.on:
        rows.clear()
        return None
    with rows.locked():
        return _turn(setting, rows, fetcher, wanted, clock(), keep, center, check, maps)


def _turn(
    setting: Settings,
    rows: Rows,
    fetcher,
    wanted: Collection[str],
    now: datetime,
    keep: timedelta,
    center: Center,
    check: Mapping | None,
    maps: center_feed.OtherMaps | None,
) -> dict | None:
    row = rows.read()
    stored = _checked(row and row.data)
    # The newer one. With two collectors, the one in the row can be newer than ours. A time
    # that is still to come is of a clock that was early, and says nothing.
    if check is None or (stored and time_of(check["at"]) < time_of(stored["at"]) <= now + CLOCKS):
        check = stored

    def with_check(kept: Kept) -> Kept:
        return replace(kept, copy={**kept.copy, "clock": check}) if kept.copy and check else kept

    if row is not None and (waiting := _waiting(row, now)):
        log.warning("forecast: the stored time is ahead of the clock, this turn waits")
        if waiting.data != row.data:
            rows.put(row, waiting)
        return _of_row(waiting, now, keep, center, OPEN_MAX, wanted).copy
    # Only one collector runs at a time, so an open update is one that broke off.
    kept = _of_row(row, now, keep, center, None, wanted)
    if row is None and wanted:
        # The first start, or somebody has deleted the row. It can have held a High.
        kept = needed(None, now, keep, center, wanted)
        log.warning("forecast: there is no copy")
    kept = with_check(kept)
    if kept.too_old:
        log.warning("forecast: %d entries ended by age", kept.too_old)
    if row is not None and row.open_since is not None:
        log.warning("forecast: the last update was not stored")
    if kept.copy is None:
        if row is not None:
            rows.remove(row)
            row = None
    elif row is None or row.data != kept.copy or row.open_since is not None:
        row = rows.put(row, Row(kept.copy, kept.delete_after))

    def begin() -> None:
        nonlocal row
        end = now + ISSUE_MAX_AGE
        data = {"schema": center_feed.SCHEMA}
        if row is not None:
            data, end = row.data, max(end, row.delete_after)
        row = rows.put(row, Row(data, end, now))

    copy = center_feed.update(
        setting, _OpensFirst(fetcher, begin), kept.copy, wanted, now, keep, center, maps
    )
    # The reader does not know the marks. One stays only for a zone that we want.
    marks = [x for x in (kept.copy or {}).get("ended", ()) if x["zone"] in wanted]
    new = with_check(needed({**copy, "ended": marks}, now, keep, center))
    if new.copy is None:
        if row is not None:
            rows.remove(row)
    elif row is None or row.data != new.copy or row.open_since is not None:
        rows.put(row, Row(new.copy, new.delete_after))
    return new.copy


def for_page(
    setting: Settings,
    read: Callable[[], Row | None],
    now: datetime,
    keep: timedelta = KEEP,
    center: Center = NWAC,
) -> dict | None:
    """The copy for feed.levels, and nothing that is over, also when the
    collector has not deleted it yet. Call it for each view: a copy in memory gets
    old. A fault of the storage is raised, and the rules then have no level."""
    if not setting.on:
        return None
    row = read()
    copy = _of_row(row, now, keep, center, OPEN_MAX).copy
    if copy is None:
        return None
    if not clock_is_right(row.data, now):
        return _with_no_clock(copy, now, center)
    # The clock of this page can be late, and the check shows that only when it is still to
    # come for the page. So the true time can be as late as the next check.
    latest = time_of(_checked(row.data)["at"]) + CLOCK_NEXT
    return {**copy, "latest_now": latest.isoformat()}


def has_table(db) -> bool:
    found = db.execute("SELECT to_regclass('forecast_copy') IS NOT NULL AS found").fetchone()
    return found["found"]


def outlines_of(db, center_id: str) -> str | None:
    """The hash of the outlines in the copy, as it is stored now."""
    row = db.execute(
        "SELECT data->>'outlines' AS outlines FROM forecast_copy WHERE center = %s", (center_id,)
    ).fetchone()
    return row and row["outlines"]


class PostgresRows:
    """The table forecast_copy. db is one connection of psycopg with autocommit and
    rows as dicts, and it stays the same for a whole turn.

    The lock is its own one. With the lock of PostgresStore, a slow center would
    hold up the storage of the weather, and that storage would hold up this one.

    The lock belongs to a session. So each write also needs the session that took
    it: a pool that gives us another one makes the write fail with Changed.

    The version is xmin, the number that PostgreSQL gives to each change."""

    KEY = "hashtext('tnwks-ski-planner-forecast')"
    LOCK = f"SELECT pg_try_advisory_lock({KEY}) AS done, pg_backend_pid() AS session"
    UNLOCK = f"SELECT pg_advisory_unlock({KEY})"
    # With no lock there is no session to compare, and then the version is enough.
    SAME = "pg_backend_pid() = coalesce(%s::int, pg_backend_pid())"
    READ = (
        "SELECT data, delete_after, open_since, xmin::text AS version "
        "FROM forecast_copy WHERE center = %s"
    )
    INSERT = (
        "INSERT INTO forecast_copy (data, delete_after, open_since, center) "
        f"SELECT %s::jsonb, %s::timestamptz, %s::timestamptz, %s::text WHERE {SAME} "
        "ON CONFLICT (center) DO NOTHING RETURNING xmin::text AS version"
    )
    UPDATE = (
        "UPDATE forecast_copy SET data = %s, delete_after = %s, open_since = %s "
        f"WHERE center = %s AND xmin::text = %s AND {SAME} RETURNING xmin::text AS version"
    )
    DELETE = f"DELETE FROM forecast_copy WHERE center = %s AND xmin::text = %s AND {SAME}"

    def __init__(self, db, center: Center = NWAC):
        self.db, self.center = db, center.id
        self.session: int | None = None  # the one that has the lock

    @contextmanager
    def locked(self):
        took = self.db.execute(self.LOCK).fetchone()
        if took["done"] is not True:
            raise Busy
        self.session = took["session"]
        try:
            yield
        finally:
            self.session = None
            if not self.db.closed:  # the lock ends with its session
                self.db.execute(self.UNLOCK)

    def read(self) -> Row | None:
        found = self.db.execute(self.READ, (self.center,)).fetchone()
        return Row(**found) if found else None

    def put(self, old: Row | None, new: Row) -> Row:
        from psycopg.types.json import Jsonb

        values = (Jsonb(new.data), new.delete_after, new.open_since, self.center)
        if old is None:
            done = self.db.execute(self.INSERT, (*values, self.session)).fetchone()
        else:
            done = self.db.execute(self.UPDATE, (*values, old.version, self.session)).fetchone()
        if done is None:
            raise Changed
        return replace(new, version=done["version"])

    def remove(self, old: Row) -> None:
        values = (self.center, old.version, self.session)
        if self.db.execute(self.DELETE, values).rowcount != 1:
            raise Changed

    def clear(self) -> None:
        self.db.execute("DELETE FROM forecast_copy")
