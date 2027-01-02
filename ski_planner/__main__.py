"""The commands of the image:

poc   read the forecasts, stations and reports, and write results.json, one time
      or each INTERVAL_MINUTES
serve the pages, and the call for the starts of a group, on PORT

With DATABASE_URI, poc also stores what it read, the call and the score. These
do one part of it, one time, and more than one can follow each other:

migrate, collect, decide, score
"""

import argparse
import json
import logging
import resource
import signal
import sys
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from . import (
    commands,
    config,
    forecast_loop,
    place_page,
    place_votes,
    place_weather,
    poc,
    ratings_page,
    register,
    reports,
    summary,
)
from .fetch import Fetcher, Once
from .router import Router
from .web import api, backcountry_sample, preview, server, stored

log = logging.getLogger("ski_planner")

STORED = ("migrate", "collect", "decide", "score")
STORE_AGAIN = timedelta(minutes=10)
NO_PLACES: Mapping = {"places": ()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ski-planner", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("command", nargs="+", choices=("poc", "serve", *STORED))
    args = parser.parse_args(argv)
    stored = set(args.command) <= set(STORED)
    if not stored and len(args.command) > 1:
        parser.error("poc and serve run alone")
    try:
        settings = config.load()
        if stored and not settings.database_uri:
            raise config.ConfigError("DATABASE_URI is not set")
    except config.ConfigError as e:
        print(f"ski-planner: {e}", file=sys.stderr)
        return 2
    logging.basicConfig(
        level=settings.log_level, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr
    )
    if stored:
        return run_stored(settings, args.command)
    return run_serve(settings) if args.command == ["serve"] else run_poc(settings)


def open_store(settings: config.Config):
    # Only here: with no database the app does not even load the library.
    from .postgres import PostgresStore

    return PostgresStore(settings.database_uri)


def log_stop(e: Exception) -> None:
    """The text of an error can hold a value of a person or the address of the
    database, so the log gets the place and the class."""
    at = e.__traceback__
    while at and at.tb_next:
        at = at.tb_next
    where = f"{at.tb_frame.f_code.co_name}:{at.tb_lineno}" if at else "?"
    state = getattr(e, "sqlstate", None)
    log.error("storage stopped: %s at %s, sqlstate %s", type(e).__name__, where, state)


def run_stored(settings: config.Config, names: list[str]) -> int:
    places, code = register.load(), 0
    try:
        with open_store(settings) as store:
            for name in names:
                now, result = datetime.now(UTC), {}
                if name == "migrate":
                    result = {"applied": store.migrate()}
                elif name == "collect":
                    fetcher = Fetcher(poc.HOSTS, settings.version, settings.contact, poc.API_HOSTS)
                    result = commands.collect(store, places, fetcher, now)
                    # One missing source is normal. With no vote at all it failed.
                    code = code or int(not result["votes"])
                elif name == "decide":
                    way = Router(settings.router_url, settings.depart)
                    calls = commands.decide(store, places, way, now)
                    result = {str(c.ski_day): [c.call.outcome, c.call.pick] for c in calls}
                elif name == "score":
                    found = commands.score(store, places, now)
                    result = {str(k): {s.picker: s.status for s in v} for k, v in found.items()}
                print(json.dumps({"command": name, "result": result}), flush=True)
    except Exception as e:
        log_stop(e)
        return 1
    return code


def store_places(store, settings: config.Config) -> None:
    if settings.places_file is None:
        store.remove_places()
        return
    try:
        text = (settings.results_dir / place_weather.FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return  # No forecast yet. The stored places stay and tell their age.
    store.save_places(json.loads(text))


def store_run(settings, places, fetcher, newest, now: datetime) -> str:
    """The page file is there already, so a database that fails stops nothing."""
    try:
        with open_store(settings) as store:
            # First the page, and then the parts that nobody looks at yet.
            migrated = True
            try:
                store.migrate()
            except Exception as e:
                # It is one transaction, so the tables are as before, and the page
                # needs only them. The run still ends as failed.
                log_stop(e)
                migrated = False
            file = settings.results_dir / poc.FILE
            store.save_page(json.loads(file.read_text(encoding="utf-8")))
            if not migrated:
                return "failed"
            way = Router(settings.router_url, settings.depart)
            commands.run_all(store, places, fetcher, newest, way, now)
        return "stored"
    except Exception as e:
        log_stop(e)
        return "failed"


def store_list(settings: config.Config) -> str:
    try:
        with open_store(settings) as store:
            store_places(store, settings)
        return "stored"
    except Exception as e:
        log_stop(e)
        return "failed"


def store_parts(todo: list[Callable[[], str]]) -> str:
    """Each part in its order. A part that failed stays in the list, with the
    ones after it, for the next try."""
    while todo:
        if todo[0]() == "failed":
            return "failed"
        todo.pop(0)
    return "stored"


def store_until(stop: threading.Event, until: datetime, again: Callable[[], str]) -> str:
    """The page of its own pod sees the database only, so one failure must not
    cost it a whole interval. No source is asked again: Once has the answers."""
    outcome = again()
    while outcome == "failed" and datetime.now(UTC) + STORE_AGAIN < until:
        if stop.wait(STORE_AGAIN.total_seconds()):
            break
        outcome = again()
    return outcome


def stored_results(uri: str, ratings: summary.Ratings) -> stored.StoredResults:
    def read(after: str | None):
        # Only here: with no database the app does not even load the library.
        from .postgres import newest_page

        return newest_page(uri, poc.SCHEMA, after)

    return stored.StoredResults(read, ratings)


def stored_places(uri: str) -> stored.StoredPlaces:
    """For the route of the places, with place_page.with_age."""

    def read(have: str | None):
        from . import postgres

        return postgres.stored_places(uri, place_weather.SCHEMA, have)

    return stored.StoredPlaces(read)


def listed_places(source: server.Places) -> Mapping:
    """The places for the rules. With no list there is no place, and no rating."""
    try:
        return source.get()
    except api.NoResults:
        return NO_PLACES


def make_server(settings: config.Config, address: tuple[str, int]) -> server.Server:
    places, samples = register.load(), settings.preview_dir
    # None, unless somebody asks for invented days.
    sample = backcountry_sample.SampleDays() if settings.backcountry_sample else None
    if samples:
        # The preview has no database, so with the avalanche part on it says "missing".
        ratings = summary.Ratings(settings.avalanche)
        return server.Server(
            address,
            preview.SampleResults(samples, ratings=ratings),
            preview.SampleDrives(samples / preview.DRIVES, places.resorts),
            places.closures,
            settings.assets_dir,
            mark=preview.mark,
            sample=sample,
        )
    listed = (
        stored_places(settings.database_uri)
        if settings.database_uri
        else place_page.PlacesFile(settings.results_dir)
    )
    # Off by default.
    ratings = ratings_page.ratings(
        settings.avalanche,
        settings.database_uri,
        lambda: listed_places(listed),
        has_votes=settings.place_votes,
        zone_files=(settings.areas_file, settings.elevation_list),
    )
    return server.Server(
        address,
        stored_results(settings.database_uri, ratings)
        if settings.database_uri
        else api.Results(settings.results_dir, ratings),
        Router(settings.router_url, settings.depart),
        places.closures,
        settings.assets_dir,
        places=listed,
        sample=sample,
    )


def run_serve(settings: config.Config) -> int:
    made = make_server(settings, ("", settings.port))
    never = threading.Event()  # the threads are daemons: they end with the server
    for source in (made.results, made.places):
        if isinstance(source, stored.StoredResults):
            threading.Thread(target=source.keep_fresh, args=(never,), daemon=True).start()
    return server.run(made)


def run_poc(settings: config.Config) -> int:
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    places, newest = register.load(), reports.Newest()
    more = place_votes.collected if settings.place_votes else None  # off by default
    backcountry = place_weather.Newest(stop.wait, more)
    forecast = forecast_loop.Loop(settings, stop, log_stop).start()  # off by default
    while True:
        started = datetime.now(UTC)
        fetcher = Fetcher(poc.HOSTS, settings.version, settings.contact, poc.API_HOSTS)
        if settings.database_uri:
            fetcher = Once(fetcher)
        result = poc.run(fetcher, places, settings.results_dir, started, newest)
        forecast.weather_read(fetcher.dates)
        todo: list[Callable[[], str]] = []
        if settings.database_uri:
            # The resorts first: the places wait a minute before their read.
            todo.append(lambda at=started, f=fetcher: store_run(settings, places, f, newest, at))
            store_parts(todo)
        result["places"] = backcountry.update(
            fetcher, settings.places_file, settings.results_dir, started
        )
        if settings.database_uri:
            todo.append(lambda: store_list(settings))
            until = started + (settings.interval or timedelta())
            result["database"] = store_until(stop, until, lambda t=todo: store_parts(t))
        result["requests"] = dict(fetcher.requests)
        now = datetime.now(UTC)
        used = resource.getrusage(resource.RUSAGE_SELF)
        numbers = {
            "seconds": round((now - started).total_seconds(), 1),
            "cpu_seconds": round(used.ru_utime + used.ru_stime, 2),
            "max_rss_mib": round(used.ru_maxrss / 1024, 1),
        }
        print(json.dumps({"command": "poc", **result, **numbers}), flush=True)
        if settings.interval is None:
            forecast.finish()
            # One missing source is normal. With no vote at all the run failed.
            return 0 if result["votes"] else 1
        if stop.wait(poc.next_run(started, now, settings.interval)):
            forecast.finish()
            return 0


if __name__ == "__main__":
    sys.exit(main())
