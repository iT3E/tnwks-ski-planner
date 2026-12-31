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
from datetime import UTC, datetime

from . import commands, config, place_weather, poc, register, reports
from .fetch import Fetcher, Once
from .router import Router
from .web import api, preview, server

log = logging.getLogger("ski_planner")

STORED = ("migrate", "collect", "decide", "score")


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


def store_run(settings, places, fetcher, newest, now: datetime) -> str:
    """The page file is there already, so a database that fails stops nothing."""
    try:
        with open_store(settings) as store:
            way = Router(settings.router_url, settings.depart)
            commands.run_all(store, places, fetcher, newest, way, now)
        return "stored"
    except Exception as e:
        log_stop(e)
        return "failed"


def make_server(settings: config.Config, address: tuple[str, int]) -> server.Server:
    places, samples = register.load(), settings.preview_dir
    if samples:
        return server.Server(
            address,
            preview.SampleResults(samples),
            preview.SampleDrives(samples / preview.DRIVES, places.resorts),
            places.closures,
            settings.assets_dir,
            mark=preview.mark,
        )
    return server.Server(
        address,
        api.Results(settings.results_dir),
        Router(settings.router_url, settings.depart),
        places.closures,
        settings.assets_dir,
    )


def run_serve(settings: config.Config) -> int:
    return server.run(make_server(settings, ("", settings.port)))


def run_poc(settings: config.Config) -> int:
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    places, newest = register.load(), reports.Newest()
    backcountry = place_weather.Newest()
    while True:
        started = datetime.now(UTC)
        fetcher = Fetcher(poc.HOSTS, settings.version, settings.contact, poc.API_HOSTS)
        if settings.database_uri:
            fetcher = Once(fetcher)
        result = poc.run(fetcher, places, settings.results_dir, started, newest)
        if settings.database_uri:
            result["database"] = store_run(settings, places, fetcher, newest, started)
        result["places"] = backcountry.update(
            fetcher, settings.places_file, settings.results_dir, started
        )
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
            # One missing source is normal. With no vote at all the run failed.
            return 0 if result["votes"] else 1
        if stop.wait(poc.next_run(started, now, settings.interval)):
            return 0


if __name__ == "__main__":
    sys.exit(main())
