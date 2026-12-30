"""The commands of the image:

poc   read the forecasts and the stations, and write results.json, one time
      or each INTERVAL_MINUTES
serve the pages, and the call for the starts of a group, on PORT
"""

import argparse
import json
import logging
import resource
import signal
import sys
import threading
from datetime import UTC, datetime

from . import config, open_meteo, poc, register, snotel
from .fetch import Fetcher
from .router import Router
from .web import api, server

log = logging.getLogger("ski_planner")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ski-planner", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("command", choices=("poc", "serve"))
    args = parser.parse_args(argv)
    try:
        settings = config.load()
    except config.ConfigError as e:
        print(f"ski-planner: {e}", file=sys.stderr)
        return 2
    logging.basicConfig(
        level=settings.log_level, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr
    )
    return run_serve(settings) if args.command == "serve" else run_poc(settings)


def run_serve(settings: config.Config) -> int:
    return server.run(
        server.Server(
            ("", settings.port),
            api.Results(settings.results_dir),
            Router(settings.router_url, settings.depart),
            register.load().closures,
            settings.assets_dir,
        )
    )


def run_poc(settings: config.Config) -> int:
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    places = register.load()
    while True:
        started = datetime.now(UTC)
        fetcher = Fetcher(
            {open_meteo.HOST, snotel.HOST}, settings.version, settings.contact, {open_meteo.HOST}
        )
        result = poc.run(fetcher, places, settings.results_dir, started)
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
