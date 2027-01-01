"""collect, decide and score: from the sources to the stored results.

Nothing here runs with no database. The poc command then writes its file only.

Each command takes the time from its caller, and each can run twice: the same
input gives the same rows. A log line holds IDs and codes, and never a
coordinate, a name or a text of a source.
"""

import hashlib
import json
import logging
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from time import monotonic

from . import facts, open_meteo, reports, router, rules, skiday, snotel, snow, units
from .fetch import Fetcher, Once, SourceError
from .register import READ, Register
from .store import Drive, NewCall, Person, ResortFacts, Store, Vote

log = logging.getLogger(__name__)

# How old a read may be and still count. The collector reads every 6 hours, so
# one missed run keeps the votes and two do not. Appendix B has the same 12
# hours for a weather value.
FORECAST_READ_MAX_AGE = timedelta(hours=12)
# A report has its own limit of 24 hours (rules.REPORT_MAX_AGE).
REPORT_READ_MAX_AGE = timedelta(hours=24)
# A drive has no traffic, so it changes only with the date and the map.
DRIVE_MAX_AGE = timedelta(hours=24)
# One run asks the router no longer than this. The next run goes on from there.
DRIVES_MAX_TIME = timedelta(minutes=10)
# How far before the evening a complete call of the reference may be and still get
# the score, when the last runs before the evening did not know each drive.
REFERENCE_MAX_AGE = timedelta(hours=24)

# The page gives no call from results that are older (TOO_OLD_AFTER in web/api.py), so
# the score judges none either. A test holds both to the same edge.
PAGE_MAX_AGE = timedelta(hours=24)

# So many resorts with no drive get their name in a warning. With a router that is
# down it is each of them, for each day.
NAMED = 3
# Stations can fill a gap later, so the score looks at the last days again.
SCORE_DAYS = 3

CONFLICT_REPORT = "report_contradicts_itself"
CONFLICT_STATION = "yesterday_missed_station"
CONFLICT_FORECAST = "yesterday_missed_report"


# --- collect ----------------------------------------------------------------


def run_all(
    store: Store,
    register: Register,
    fetcher: Fetcher | Once,
    newest: reports.Newest,
    drive: router.Router,
    now: datetime,
) -> None:
    """After each read of the poc command: the same answers, into the storage."""
    store.migrate()
    collect(store, register, fetcher, now, newest)
    # The score first: it needs no router. If one of the two fails, the other runs.
    try:
        score(store, register, now)
    except Exception as e:
        # Only the last error gets out of here, and the calls can fail too. The
        # class only, as in log_stop.
        log.error("the score stopped: %s", type(e).__name__)
        raise
    finally:
        decide(store, register, drive, now)


def collect(
    store: Store,
    register: Register,
    fetcher: Fetcher | Once,
    now: datetime,
    newest: reports.Newest | None = None,
) -> dict:
    slot = now.strftime("%Y-%m-%dT%HZ")
    store.begin_run(slot, now)
    failed: dict[str, str] = {}
    saved = 0

    def save(key: str, found=(), error: str | None = None) -> None:
        nonlocal saved
        store.save_read(slot, key, now, found, error)
        saved += len(found)
        if error:
            failed[key] = error
            log.warning("source %s: %s", key, error)

    centers = set()
    for model in open_meteo.MODELS:
        try:
            found = open_meteo.read(fetcher, model, register.resorts, now)
            save(model.source_key, found, None if found else "no_whole_day")
            if found:
                centers.add(model.center)
        except SourceError as e:
            save(model.source_key, error=str(e))

    try:
        stations = snotel.read(fetcher, register.stations.values(), now)
        for station, found in stations.items():
            save(snotel.source_key(station), found, None if found else "no_values")
    except SourceError as e:
        for station in register.stations:
            save(snotel.source_key(station), error=str(e))

    if newest is None:
        # A command on its own knows the last read from the storage.
        keys = [reports.source_key(r.id) for r in register.resorts if r.report == READ]
        last = [at for key in keys if (at := store.last_read_at(key))]
        newest = reports.Newest(max(last, default=None))
    said = newest.get(fetcher, register.resorts, now)
    if newest.read_at == now:  # and if not, the reports are in the storage
        for resort_id, found in said.items():
            save(reports.source_key(resort_id), list(found.values()))
        for resort_id, error in newest.failed.items():
            save(reports.source_key(resort_id), error=error)

    store.finish_run(slot, now, fetcher.requests)
    return {
        "slot": slot,
        "facts": saved,
        "votes": sorted(centers - {rules.RIVAL}),
        "failed": failed,
        "requests": dict(fetcher.requests),
    }


# --- decide -----------------------------------------------------------------


def choose_votes(found: list[facts.Fact]) -> dict[tuple[date, str, str], facts.Fact]:
    """For each day, resort and center: the first model that reaches the day."""
    order = {m.name: n for n, m in enumerate(open_meteo.MODELS)}
    chosen: dict[tuple[date, str, str], facts.Fact] = {}
    for f in sorted((f for f in found if f.model in order), key=lambda f: order[f.model]):
        chosen.setdefault((f.ski_day, f.resort_id, f.center), f)
    return chosen


def _drives(
    store: Store,
    register: Register,
    drive: router.Router,
    people: list[Person],
    day: date,
    now: datetime,
    down: list[str],
    until: float,
) -> dict[tuple[str, str], int | None]:
    depart = drive.depart.strftime("%H:%M")
    closed = tuple(c.id for c in register.closures if c.closed_on(day))
    old = {(d.person_id, d.resort_id): d for d in store.drives(day)}
    out: dict[tuple[str, str], int | None] = {}
    for p in people:
        for r in register.resorts:
            have = old.get((p.id, r.id))
            same = have and (have.lat, have.lon, have.depart_at, have.closed) == (
                p.lat,
                p.lon,
                depart,
                closed,
            )
            if same and now - have.read_at < DRIVE_MAX_AGE:
                out[p.id, r.id] = have.minutes
                continue
            out[p.id, r.id] = None
            if len(down) >= 3:
                continue  # the router is down, so do not wait for each drive
            if monotonic() >= until:
                continue  # the time of this run is over
            try:
                minutes, km = drive.drive((p.lat, p.lon), (r.lat, r.lon), day, register.closures)
            except router.RouterError as e:
                log.warning("router, resort %s, day %s: %s", r.id, day, e)
                down.append(str(e))
                continue
            down.clear()
            out[p.id, r.id] = minutes
            found = Drive(
                p.id, r.id, day, p.lat, p.lon, depart, minutes, km, closed, router.SOURCE, now
            )
            # Each one at once, so a run that stops here loses none.
            store.save_drives([found])
    return out


def _yesterday(
    store: Store, register: Register, report: Mapping[str, dict], now: datetime
) -> dict[str, list[str]]:
    """For each resort: what the median of the last complete day missed."""
    day = skiday.last_complete_day(now)
    call = store.call_before(day, skiday.scored_call_cutoff(day))
    if call is None:
        return {}
    readings = store.station_readings(skiday.window(day)[0] - snotel.READING_MAX_GAP)
    out: dict[str, list[str]] = {}
    for r in register.resorts:
        median = call.medians.get(r.id)
        if median is None:
            continue
        station = register.score_station(r.id)
        if station:
            water = snotel.new_water([f for f in readings if f.station_id == station], day)
            if water is not None and rules.missed(
                median, units.snow_in(water * snow.SNOW_CM_PER_MM)
            ):
                out.setdefault(r.id, []).append(CONFLICT_STATION)
        said = report.get(r.id, {}).get(facts.REPORT_NEW_24H)
        # The report of that morning covers the same 24 hours, more or less.
        if said and said.source_time and skiday.local_date(said.source_time) == day:
            if rules.missed(median, units.snow_in(said.value)):
                out.setdefault(r.id, []).append(CONFLICT_FORECAST)
    return out


def decide(store: Store, register: Register, drive: router.Router, now: datetime) -> list[NewCall]:
    votes = choose_votes(store.newest_facts("open_meteo:", now - FORECAST_READ_MAX_AGE))
    report: dict[str, dict[str, facts.Fact]] = {}
    for f in store.newest_facts("report:", now - REPORT_READ_MAX_AGE):
        report.setdefault(f.resort_id, {})[f.kind] = f
    people = store.people()
    limits = {p.id: p.limit_minutes for p in people}
    reference = any(p.reference for p in people)
    yesterday = _yesterday(store, register, report, now)
    errors = store.vote_errors() if snow.CORRECTION_ON else {}
    down: list[str] = []
    until = monotonic() + DRIVES_MAX_TIME.total_seconds()
    out = []
    for day in skiday.days_to_call(now):
        drives = _drives(store, register, drive, people, day, now, down, until)
        inputs, beside, used = [], {}, []
        for r in register.resorts:
            inches = {}
            for center in (*rules.CENTERS, rules.RIVAL):
                fact = votes.get((day, r.id, center))
                if fact is None:
                    continue
                # NBM is the silent rival: it stays as it is.
                factor = 1.0
                if center != rules.RIVAL:
                    factor = snow.correction(errors.get((center, r.id), ()))
                inches[center] = units.snow_in(fact.value * factor)
                used.append(
                    Vote(r.id, center, fact.value, round(factor, 3), inches[center], fact.id)
                )
            said = report.get(r.id, {})
            new = [
                said[k].value if k in said else None
                for k in (facts.REPORT_NEW_24H, facts.REPORT_NEW_48H, facts.REPORT_NEW_72H)
            ]
            contradicts = rules.report_contradicts_itself(*new)
            old = bool(said) and rules.report_is_old(reports.report_time(said), now)
            conflicts = [CONFLICT_REPORT] if contradicts else []
            conflicts += yesterday.get(r.id, [])
            status = reports.status_on(day, said, now)
            inputs.append(
                rules.Resort(
                    id=r.id,
                    votes={c: inches.get(c) for c in rules.CENTERS},
                    drives={p.id: drives[p.id, r.id] for p in people},
                    open_status=status,
                    # No source for the live status of a pass is connected yet
                    # (section 4.1.4), and nobody may read that as open.
                    pass_status_known=False,
                    report_doubtful=old or contradicts,
                    missed_yesterday=r.id in yesterday,
                    rival_in=inches.get(rules.RIVAL),
                )
            )
            beside[r.id] = ResortFacts(
                open_status=status,
                pass_status=rules.NOT_KNOWN,
                report_mode=r.report,
                conflicts=tuple(conflicts),
                report_fact_ids=tuple(sorted(f.id for f in said.values())),
            )
        call = rules.decide(inputs, limits)
        check(call, inputs, limits)
        if reference and None in drives.values() and call.outcome != rules.NO_FORECAST:
            # The rule chose from the resorts whose drives came, so its pick says
            # nothing about the rule. A later run with each drive is another call.
            call = rules.Call(rules.DRIVES_NOT_KNOWN, call.rows, best=call.best)
            gone = sorted({resort for (_, resort), minutes in drives.items() if minutes is None})
            more = f" and {len(gone) - NAMED} more" if len(gone) > NAMED else ""
            log.warning(
                "day %s: this run is not complete, no drive to %s%s",
                day,
                ", ".join(gone[:NAMED]),
                more,
            )
        # A day where the app lacked an input says nothing about the rule or
        # its rivals, so it stays out of the score.
        choices = {}
        if call.outcome not in (rules.NO_PEOPLE, rules.DRIVES_NOT_KNOWN, rules.NO_FORECAST):
            choices = {"rule": call.pick, **rules.rivals(inputs, call.rows)}
        new_call = NewCall(
            id=_call_id(day, inputs, limits, used, beside),
            ski_day=day,
            window=skiday.window(day),
            decided_at=now,
            call=call,
            votes=tuple(used),
            resorts=beside,
            drives=drives,
            limits=limits,
            choices=choices,
            reference=reference,
        )
        changed = store.publish(new_call)
        log.info(
            "day %s%s: %s %s, confidence %s, %s",
            day,
            " (reference starts, for the score only)" if reference else "",
            call.outcome,
            call.pick or "",
            call.confidence,
            "new" if changed else "no change",
        )
        out.append(new_call)
    # Only now: a run that stops before has a page with no calls of its own.
    store.calls_are_stored(now)
    return out


def check(call: rules.Call, resorts: list[rules.Resort], limits: Mapping[str, int]) -> None:
    """The check on each stored result (section 4.4): a pick is never past the
    drive limit of a person, never closed, and never below the floor."""
    if call.pick is None:
        return
    pick = next(r for r in resorts if r.id == call.pick)
    row = next(r for r in call.rows if r.id == call.pick)
    in_limits = all(
        pick.drives.get(p) is not None and pick.drives[p] <= m for p, m in limits.items()
    )
    if not limits or not in_limits or pick.open_status == rules.CLOSED:
        raise RuntimeError("the pick breaks a limit")
    if row.median_in is None or row.median_in < rules.FLOOR_IN:
        raise RuntimeError("the pick is below the floor")


def _call_id(day, inputs, limits, used, beside) -> str:
    """The same input gives the same ID, so a second run adds no call."""
    body = json.dumps(
        [
            str(day),
            rules.RULES_VERSION,
            sorted(limits.items()),
            [[v.resort_id, v.center, v.fact_id, v.factor] for v in used],
            [[r.id, sorted(r.drives.items()), r.report_doubtful] for r in inputs],
            [
                [i, b.open_status, b.pass_status, b.report_mode, b.conflicts, b.report_fact_ids]
                for i, b in sorted(beside.items())
            ],
        ]
    )
    return "c_" + hashlib.sha256(body.encode()).hexdigest()[:24]


# --- score ------------------------------------------------------------------


def score(store: Store, register: Register, now: datetime) -> dict[date, list[rules.Score]]:
    """Score the last complete days against the stations (section 4.1.2)."""
    last = skiday.last_complete_day(now)
    station_of = {r.id: register.score_station(r.id) for r in register.resorts}
    out = {}
    for n in range(SCORE_DAYS):
        day = last - timedelta(days=n)
        cutoff = skiday.scored_call_cutoff(day)
        call = store.call_before(day, cutoff)
        if call is None:
            log.info("day %s: no call from the evening before, so no score", day)
            continue
        page = store.page_run_before(cutoff)
        # Not by published_at: a call that did not change keeps its first time there,
        # while the collector runs.
        status = None
        if page is None or cutoff - page.run_at > PAGE_MAX_AGE:
            status, why = rules.SCORE_TOO_OLD, "the results of the evening before were too old"
        elif not page.calls_stored:
            status, why = rules.SCORE_CALLS_MISSING, "the evening before has a page with no calls"
        if status:
            if call.outcome != rules.NO_PEOPLE:
                pickers = ("rule", *rules.rivals((), ()))
                out[day] = [rules.Score(p, status) for p in pickers]
                store.save_scores(call, out[day], 0, now)
            log.warning("day %s: %s, no score", day, why)
            continue
        judged = call
        # Only a missing drive lets an older pick stand in: the forecast was there. With
        # no forecast, the app had no answer that evening, and the day has no score.
        if call.reference and call.outcome == rules.DRIVES_NOT_KNOWN:
            judged = store.call_before(day, cutoff, cutoff - REFERENCE_MAX_AGE) or call
        readings = store.station_readings(skiday.window(day)[0] - snotel.READING_MAX_GAP)
        water = {
            s.id: snotel.new_water([f for f in readings if f.station_id == s.id], day)
            for s in register.stations.values()
            if s.water
        }
        found = rules.score(judged.choices, station_of, water)
        stations = sum(w is not None for w in water.values())
        store.save_scores(judged, found, stations, now)
        errors = {}
        for (center, resort), cm in call.raw_votes.items():
            measured = water.get(station_of.get(resort))
            if measured is not None:
                errors[center, resort] = (cm, measured)
        store.save_vote_errors(day, errors)
        out[day] = found
        if found:
            log.info("day %s: scored with %s stations", day, stations)
        else:
            log.info("day %s: no complete call from the evening before, so no score", day)
    return out
