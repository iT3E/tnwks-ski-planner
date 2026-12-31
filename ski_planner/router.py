"""The drives, from our own Valhalla (Design Doc, section 4.1.4).

The start of a person goes to this router and nowhere else. No message and no
error of this module holds a coordinate.
"""

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from datetime import date, datetime, time
from urllib.parse import urlsplit

from .register import Closure
from .rules import NO_ROUTE, round_drive

SOURCE = "Valhalla, our own router"
TIMEOUT_S = 20
NO_PATH = 442  # Valhalla: "No path could be found for input"
MAX_SECONDS = 48 * 3600


class RouterError(Exception):
    """The router gave no usable answer. The text is a short code."""


def request_body(
    start: tuple[float, float],
    end: tuple[float, float],
    depart: datetime,
    closed: Iterable[Closure],
) -> dict:
    body = {
        "locations": [{"lat": start[0], "lon": start[1]}, {"lat": end[0], "lon": end[1]}],
        "costing": "auto",
        "units": "kilometers",
        "directions_type": "none",
        # Always the date: with no date the router uses a pass that is closed
        # in winter (section 4.1.4). The time is local, as Valhalla wants it.
        "date_time": {"type": 1, "value": depart.strftime("%Y-%m-%dT%H:%M")},
    }
    places = [{"lat": c.lat, "lon": c.lon} for c in closed]
    if places:
        body["exclude_locations"] = places
    return body


class Router:
    def __init__(self, url: str, depart: time, open_: Callable | None = None):
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("ROUTER_URL is not an http address")
        self.url = url
        self.depart = depart
        # No proxy: the start of a person must not leave the cluster.
        self._open = open_ or urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def drive(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        ski_day: date,
        closures: Iterable[Closure],
    ) -> tuple[int, float | None]:
        """Minutes, rounded up, and km. NO_ROUTE when no road goes there."""
        closed = [c for c in closures if c.closed_on(ski_day)]
        body = request_body(start, end, datetime.combine(ski_day, self.depart), closed)
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self._open(request, timeout=TIMEOUT_S) as answer:
                trip = json.loads(answer.read())["trip"]
            if trip["status"] != 0:
                raise RouterError("bad_status")
            seconds, km = float(trip["summary"]["time"]), float(trip["summary"]["length"])
        except urllib.error.HTTPError as e:
            if e.code == 400 and _error_code(e) == NO_PATH:
                return NO_ROUTE, None
            raise RouterError(f"http_{e.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise RouterError("no_connection") from None
        except http.client.HTTPException:  # for example an answer that is cut
            raise RouterError("broken_answer") from None
        except (KeyError, TypeError, ValueError):
            raise RouterError("unknown_format") from None
        if not 0 <= seconds <= MAX_SECONDS:
            raise RouterError("number_out_of_range")
        return round_drive(seconds), round(km, 1)


def _error_code(error: urllib.error.HTTPError) -> int | None:
    try:
        return json.loads(error.read()).get("error_code")
    except (ValueError, AttributeError, OSError, http.client.HTTPException):
        return None
