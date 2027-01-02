"""The command "serve": the pages, results.json and the call.

Plain Python, one process, no write to the disk. The access log has the
method, the route, the status and the time, and nothing that a person sent.
"""

import gzip
import hashlib
import json
import logging
import re
import signal
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .. import place_page
from ..register import Closure
from ..router import Router
from . import api, backcountry_sample, day_call_page, sample_land

log = logging.getLogger("ski_planner.web")

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 4096
MAX_CALLS = 4  # at the same time, over all visitors
READ_TIMEOUT_S = 15

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".bin": "application/octet-stream",
    ".txt": "text/plain; charset=utf-8",
}
PACKED = {".html", ".css", ".js", ".mjs", ".json", ".svg", ".txt", ".bin"}
# The build gives these files a name with a checksum, so they never change.
LASTING = "/next/assets/"
QUESTIONS = ("/api/call", "/api/place-drives", day_call_page.PATH)
TILE = re.compile(r"/tiles/(\d{1,2})/(\d{1,6})/(\d{1,6})\.png", re.ASCII)

HEADERS = {
    # The page can reach this server and nothing else. MapLibre starts its
    # worker from a file of ours.
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; worker-src 'self' blob:; connect-src 'self'; "
        "img-src 'self' blob: data:; style-src 'self'; font-src 'self'; manifest-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Robots-Tag": "noindex, nofollow",
}


class File:
    """A small file, held in memory with its packed form."""

    def __init__(self, path: Path, body: bytes | None = None):
        self.type = TYPES[path.suffix]
        self.can_pack = path.suffix in PACKED
        self.hold(path.read_bytes() if body is None else body)

    def hold(self, body: bytes) -> None:
        self.body = body
        self.packed = gzip.compress(body, 6, mtime=0) if self.can_pack else None
        self.tag = '"' + hashlib.sha256(body).hexdigest()[:20] + '"'


def load_files(static: Path, assets: Path) -> dict[str, File]:
    files = {}
    roots = (
        (static, "/"),
        (assets / "vendor", "/vendor/"),
        (assets / "next", "/next/"),
        (assets / "mountains", "/mountains/"),
    )
    for root, prefix in roots:
        for path in sorted(root.rglob("*")) if root.is_dir() else ():
            if path.is_file() and path.suffix in TYPES:
                files[prefix + path.relative_to(root).as_posix()] = File(path)
    for folder in ("/", "/next/"):
        if index := files.get(folder + "index.html"):
            files[folder] = index
    index = assets / "tiles" / "index.json"
    if index.is_file():
        files["/tiles/index.json"] = File(index)
    return files


class Places(Protocol):
    def get(self) -> dict:
        """The places, or api.NoResults when no list is set."""


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(
        self,
        address: tuple[str, int],
        results: api.Results,
        router: Router,
        closures: tuple[Closure, ...],
        assets: Path,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        static: Path = STATIC,
        mark: Callable[[bytes], bytes] | None = None,
        places: Places | None = None,
        sample: backcountry_sample.SampleDays | None = None,
    ):
        self.results = results
        self.router = router
        self.closures = closures
        self.now = now
        self.places = places
        self.sample = sample  # None: this server knows no invented days
        self.files = load_files(static, assets)
        if sample and (page := self.files.get("/next/index.html")):
            page.hold(backcountry_sample.mark(page.body))
        # "/" and "/index.html" are one file, so each file gets the mark one time.
        for file in {id(f): f for f in self.files.values()}.values() if mark else ():
            if file.type == TYPES[".html"]:
                file.hold(mark(file.body))
        self.tiles = assets / "tiles"
        self.calls = threading.BoundedSemaphore(MAX_CALLS)
        super().__init__(address, Handler)

    def handle_error(self, request, client_address):
        # The default prints a trace with the address of the visitor.
        log.warning("a connection ended with an error")


class Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "ski-planner", ""
    timeout = READ_TIMEOUT_S

    def do_GET(self):
        self._answer(self._get)

    do_HEAD = do_GET

    def do_POST(self):
        self._answer(self._post)

    def _answer(self, handle: Callable[[str], str]) -> None:
        began, self.sent = time.monotonic(), 0
        path = urlsplit(self.path).path
        try:
            route = handle(path)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
            route = "gone"
        except Exception as e:
            # The text of the error can hold a value of a person.
            log.error("stopped: %s", type(e).__name__)
            self.close_connection = True
            route = "error"
            if not self.sent:
                self._json(500, {"error": "server_error"})
        took = round((time.monotonic() - began) * 1000)
        log.info("%s %s %s %sms", self.command, route, self.sent, took)

    def _get(self, path: str) -> str:
        if path == "/healthz":
            self._json(200, {"status": "ok"})
            return path
        if path == "/readyz":
            try:
                self.server.results.get()
                self._json(200, {"status": "ready"})
            except api.NoResults as e:
                self._json(503, {"error": str(e)})
            return path
        if path == "/api/results":
            try:
                self._json(200, self.server.results.get())
            except api.NoResults as e:
                self._json(503, {"error": str(e)})
            return path
        if path == "/api/places":
            try:
                self._json(200, self._places())
            except api.NoResults as e:
                # The usual state: no list is set, so the page has no entry for it.
                self._json(200, {"places": None, "reason": str(e)})
            return path
        if path == backcountry_sample.PATH and self.server.sample:
            self._json(200, self.server.sample.get())
            return path
        if path.startswith(sample_land.PATH) and self.server.sample:
            name = path.removeprefix(sample_land.PATH)
            if (body := self.server.sample.land.get(name)) is not None:
                self._file(File(Path(name), body), lasting=False)
                return sample_land.PATH
        if file := self.server.files.get(path):
            self._file(file, lasting=path.startswith(("/vendor/", LASTING)))
            return "static"
        if tile := TILE.fullmatch(path):
            # Digits only, so the path stays inside the folder.
            z, x, y = tile.groups()
            place = self.server.tiles / str(int(z)) / str(int(x)) / f"{int(y)}.png"
            try:
                body = place.read_bytes()
            except OSError:
                self._json(404, {"error": "no_such_tile"})
            else:
                self._send(200, "image/png", body, "public, max-age=2592000, immutable")
            return "/tiles"
        self._json(405 if self._is_question(path) else 404, {"error": "not_found"})
        return "unknown"

    def _is_question(self, path: str) -> bool:
        """The sample has an address only where the sample is on."""
        is_sample = path == day_call_page.SAMPLE_PATH and self.server.sample is not None
        return path in QUESTIONS or is_sample

    def _places(self) -> dict:
        if self.server.places is None:
            raise api.NoResults("no_places")
        return place_page.with_age(self.server.places.get(), self.server.now())

    def _place_drives(self, day: date, starts: list[api.Start]) -> dict:
        data = self._places()
        if data["too_old"]:
            raise api.NoResults("forecasts_too_old")
        part = self._backcountry(day)
        return place_page.drives(data, day, starts, self.server.router, self.server.closures, part)

    def _backcountry(self, day: date) -> dict | None:
        """The lists of this day. Nobody asks for them while the part is off."""
        if not self.server.results.backcountry_on:
            return None
        try:
            days = self.server.results.get()["days"]
        except api.NoResults:
            return None
        return next((d.get("backcountry") for d in days if d["date"] == day.isoformat()), None)

    def _post(self, path: str) -> str:
        if not self._is_question(path):
            self.close_connection = True
            self._json(404, {"error": "not_found"})
            return "unknown"
        kind = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if kind != "application/json" or self.headers.get("Sec-Fetch-Site", "same-origin") not in (
            "same-origin",
            "none",
        ):
            self.close_connection = True
            self._json(415, {"error": "wrong_type"})
            return path
        length = self.headers.get("Content-Length", "")
        # Python refuses to read a number of thousands of digits, so its length comes first.
        is_number = length.isascii() and length.isdigit() and len(length) < 10
        if not is_number or int(length) > MAX_BODY:
            self.close_connection = True
            self._json(413, {"error": "wrong_size"})
            return path
        body = self.rfile.read(int(length))
        if not self.server.calls.acquire(timeout=5):
            self._json(503, {"error": "busy"})
            return path
        try:
            self._json(200, self._answer_to(path, body))
        except api.BadRequest as e:
            self._json(400, {"error": str(e)})
        except api.NoResults as e:
            self._json(503, {"error": str(e)})
        finally:
            self.server.calls.release()
        return path

    def _answer_to(self, path: str, body: bytes) -> dict:
        if path == day_call_page.SAMPLE_PATH:
            question = day_call_page.parse(body, is_sample=True)
            return day_call_page.make_sample(question, self.server.sample.get(), self.server.now())
        if path == day_call_page.PATH:
            return self._day_call(day_call_page.parse(body))
        day, starts = api.parse_call(body)
        if path == "/api/place-drives":
            return self._place_drives(day, starts)
        return api.make_call(
            self.server.results.get(),
            day,
            starts,
            self.server.router,
            self.server.closures,
            self.server.now(),
        )

    def _day_call(self, question: day_call_page.Question) -> dict:
        try:
            places = self._places()
        except api.NoResults:
            places = None
        return day_call_page.make(
            question,
            self.server.results.get(),
            places,
            self._backcountry(question.day),
            self.server.router,
            self.server.closures,
            self.server.now(),
        )

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        packed = None
        if len(body) > 1024 and "gzip" in self.headers.get("Accept-Encoding", ""):
            packed = gzip.compress(body, 5, mtime=0)
        self._send(status, "application/json", packed or body, "no-store", packed is not None)

    def _file(self, file: File, lasting: bool) -> None:
        cache = "public, max-age=86400" if lasting else "no-cache"
        if self.headers.get("If-None-Match") == file.tag:
            self._send(304, file.type, b"", cache, tag=file.tag)
            return
        pack = file.packed is not None and "gzip" in self.headers.get("Accept-Encoding", "")
        self._send(200, file.type, file.packed if pack else file.body, cache, pack, file.tag)

    def _send(
        self,
        status: int,
        kind: str,
        body: bytes,
        cache: str,
        packed: bool = False,
        tag: str | None = None,
    ) -> None:
        self.sent = status
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", cache)
        self.send_header("Vary", "Accept-Encoding")
        if packed:
            self.send_header("Content-Encoding", "gzip")
        if tag:
            self.send_header("ETag", tag)
        if status != 304:
            self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD" and status != 304:
            self.wfile.write(body)

    def log_message(self, format, *args):
        """No default log: it has the address of the visitor and the path."""


def run(server: Server) -> int:
    def stop(*_):
        # shutdown() waits for the loop, so it needs another thread.
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("serving on port %s, %s files", server.server_address[1], len(server.files))
    with server:
        server.serve_forever()
    return 0
