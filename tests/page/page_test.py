"""The pages in a real browser, on a phone and on a desk.

  ASSETS_DIR=... SHOTS_DIR=... python3 tests/page/page_test.py

It needs Playwright and the files of ski_planner.web.assets, so it is no part
of the unit tests. The starts are Olympia and Yakima, and the router is the
stub of tests/test_web.py.
"""

import asyncio
import base64
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import expect, sync_playwright
from test_web import CLOSURES, DRY, EXAMPLE, SNOWY, StubRouter

from ski_planner.web import api, server

ASSETS = Path(os.environ["ASSETS_DIR"])
SHOTS = Path(os.environ["SHOTS_DIR"])
WARM = "2027-01-06"  # the snow line is above the base of some resorts
PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "has_touch": True}
DESK = {"viewport": {"width": 1440, "height": 900}}
STARTS = [
    {"name": "Olympia", "lat": 47.04, "lon": -122.9, "limit_min": 240},
    {"name": "Yakima", "lat": 46.6, "lon": -120.51, "limit_min": 240},
]
SHEETS = {
    "levels": [("phone-call",), ("phone-call-dark",), ("phone-why",), ("phone-factor",)],
    "others": [("phone-mountain",), ("phone-starts",), ("phone-no-pick",), ("phone-old",)],
    "full": [("phone-call-full", n) for n in range(4)],
    "factors": [("factor-weather",), ("factor-station",), ("factor-drive",), ("phone-source",)],
    "reports": [("report-factor",), ("report-source",), ("report-link-only",)],
}
SOFTWARE_GL = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


def example(hours: float = 1) -> str:
    """The example, as if the read was some hours ago."""
    file, stamp = json.loads(EXAMPLE.read_text()), "%Y-%m-%dT%H:%M:%SZ"
    read = datetime.now(UTC) - timedelta(hours=hours)
    later = read - datetime.fromisoformat(file["run_at"])
    for day in file["days"]:
        for row in day["resorts"]:
            fields = row["report"]["fields"]
            for k in {"time", "read_at", "none_open_time"} & {k for k, v in fields.items() if v}:
                fields[k] = (datetime.fromisoformat(fields[k]) + later).strftime(stamp)
    return json.dumps(file).replace(file["run_at"], read.strftime(stamp))


# A handler asks the server of the test on this machine, so it needs far less.
MOST_S = 60


async def handlers_end(page, most_s):
    """page.unroute_all(behavior="wait") with a limit, which Playwright does not have. False
    when a handler still runs then. A fault of a handler comes out of it as before."""
    wait = asyncio.ensure_future(page._impl_obj.unroute_all(behavior="wait"))
    done, _ = await asyncio.wait({wait}, timeout=most_s)
    for one in done:
        one.result()
    return bool(done)


class PageTest(unittest.TestCase):
    def setUp(self):
        # A job that is cut shows no list of faults. So the last name tells where it was.
        print(f"starts: {self.id()}", flush=True)

    def close(self, context, most_s=MOST_S):
        """Each test closes its pages with this. First it takes the routes off and lets the
        handlers that run come to their end: a context that closes ends the requests of a
        handler, which then fails with "Response has been disposed".

        It hides nothing, so a fault of a handler still fails the test. So does a route that
        never gets an answer: where a test wants that, page.unroute takes it off before."""
        try:
            for page in context.pages:
                if not page._sync(handlers_end(page, most_s)):
                    self.fail(f"{self.id()}: a route has no answer after {most_s} seconds")
        finally:
            context.close()


class Pages(PageTest):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        (Path(folder.name) / "results.json").write_text(example())
        cls.file = Path(folder.name) / "results.json"
        cls.server = server.Server(
            ("127.0.0.1", 0), api.Results(Path(folder.name)), StubRouter(), CLOSURES, ASSETS
        )
        cls.at = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        play = sync_playwright().start()
        cls.addClassCleanup(play.stop)
        cls.chromium = play.chromium
        cls.browser = play.chromium.launch(args=SOFTWARE_GL)
        cls.addClassCleanup(cls.browser.close)
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls.addClassCleanup(cls.sheets)

    @classmethod
    def sheets(cls):
        """Four pictures side by side, to look at them faster."""

        def tag(name, part=0):
            data = base64.b64encode((SHOTS / f"{name}.jpg").read_bytes()).decode()
            style = "width:390px;height:844px;object-fit:cover;object-position:0 "
            return f'<img style="{style}{-844 * part}px" src="data:image/jpeg;base64,{data}">'

        page = cls.browser.new_page(viewport={"width": 1590, "height": 844})
        for name, parts in SHEETS.items():
            tags = "".join(tag(*part) for part in parts if (SHOTS / f"{part[0]}.jpg").is_file())
            style = "margin:0;display:flex;gap:10px;background:#777"
            page.set_content(f'<body style="{style}">{tags}</body>')
            page.wait_for_timeout(300)
            page.screenshot(path=SHOTS / f"sheet-{name}.jpg", type="jpeg", quality=80)

    def open(
        self,
        where="",
        size=PHONE,
        dark=False,
        starts=STARTS,
        day=SNOWY,
        browser=None,
        wait=".days",
        before=None,
    ):
        context = (browser or self.browser).new_context(
            **size, color_scheme="dark" if dark else "light", reduced_motion="reduce"
        )
        self.addCleanup(self.close, context)
        context.add_init_script(
            "if (!localStorage.getItem('ski.starts')) localStorage.setItem('ski.starts', "
            + json.dumps(json.dumps(starts))
            + ")"
        )
        page = context.new_page()
        self.faults, self.outside = [], []
        page.on("pageerror", lambda e: self.faults.append(str(e)))
        page.on("console", lambda m: m.type == "error" and self.faults.append(m.text))

        def seen(request):
            if not request.url.startswith((self.at, "blob:", "data:")):
                self.outside.append(request.url)

        page.on("request", seen)
        if before:
            before(page)
        page.goto(self.at + "/")
        page.wait_for_selector(wait)
        if day:
            index = [d["date"] for d in json.loads(EXAMPLE.read_text())["days"]].index(day)
            page.locator(".days button").nth(index).click()
        if where:
            page.evaluate("w => { location.hash = w }", where)
        page.wait_for_load_state("networkidle")
        return page

    def check(self, page):
        """No fault, no other host, nothing wider than the window."""
        self.assertEqual(self.faults, [])
        self.assertNotIn("[object", page.locator("body").inner_text())
        self.assertEqual(self.outside, [])
        # US units in each text and label, also in a drawing.
        words = page.evaluate(
            """() => [document.body.textContent, ...[...document.querySelectorAll('[aria-label], [alt]')]
              .map(e => (e.ariaLabel ?? '') + ' ' + (e.getAttribute('alt') ?? ''))].join(' | ')"""
        )
        self.assertIsNone(re.search(r"\d\s?(cm|mm|m|km|km/h)\b|°\s?C\b|\bin (cm|km)\b", words))
        wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        self.assertLessEqual(wide, 0)
        small = page.evaluate(
            """() => [...document.querySelectorAll('button, .rows a, .all a, #tabs a, select')]
              .filter(e => e.offsetParent && !e.closest('.maplibregl-map'))
              .filter(e => e.getBoundingClientRect().height < 44)
              .map(e => e.className + ' ' + e.textContent)"""
        )
        self.assertEqual(small, [])

    def shot(self, page, name, **more):
        page.wait_for_timeout(400)
        page.screenshot(path=SHOTS / f"{name}.jpg", type="jpeg", quality=70, **more)

    def test_the_call(self):
        page = self.open()
        pick = page.locator(".call h1").inner_text()
        self.assertIn(
            pick.lower(), {r["name"].lower() for r in self.server.results.get()["resorts"]}
        )
        call = page.locator(".call")
        expect(call).to_contain_text("weather centers put it close to their best resort")
        expect(call).to_contain_text("Low confidence")
        expect(call).to_contain_text("The app cannot check yet if the resort is open")
        expect(call).to_contain_text("This is a test version")
        expect(call).to_contain_text("no track record yet")
        self.assertNotIn("Yakima", call.inner_text())
        # On a phone the picture is above the name, and the backers are in the
        # first window.
        self.assertLess(page.locator(".art").bounding_box()["y"], 200)
        backers = page.locator(".backers").bounding_box()
        self.assertLess(backers["y"] + backers["height"], 844 - 64)
        expect(page.get_by_role("button", name="Use this limit")).to_be_hidden()
        self.check(page)
        self.shot(page, "phone-call")
        self.shot(page, "phone-call-full", full_page=True)

    def test_the_call_in_the_dark(self):
        page = self.open(dark=True)
        self.check(page)
        self.shot(page, "phone-call-dark")

    def test_the_call_on_a_desk(self):
        page = self.open(size=DESK)
        self.check(page)
        self.shot(page, "desk-call")

    def test_four_levels_each_one_tap_deeper(self):
        page = self.open()
        page.get_by_role("link", name="Why this one").click()
        expect(page.locator(".rows").first.locator("li")).to_have_count(3)
        expect(page.locator(".deep")).to_contain_text("One against it")
        expect(page.locator(".deep")).to_contain_text("The runner-up")
        self.check(page)
        self.shot(page, "phone-why")
        page.locator(".rows a").first.click()
        expect(page.locator("h1")).to_have_text("The spread of the votes")
        self.check(page)
        self.shot(page, "phone-factor")
        page.get_by_role("link", name="The source").click()
        expect(page.locator(".deep")).to_contain_text("ecmwf_ifs")
        expect(page.locator(".deep")).to_contain_text("Model run")
        self.shot(page, "phone-source")
        self.check(page)
        page.get_by_role("link", name="The Call").click()
        page.wait_for_selector(".call h1")

    def test_each_factor_and_source(self):
        page = self.open()
        for key in ("votes", "weather", "station", "drive"):
            for level in ("factor", "source"):
                page.evaluate("w => { location.hash = w }", f"#/{level}/crystal-mountain/{key}")
                page.wait_for_selector(".levels .here")
                self.check(page)
            page.evaluate("w => { location.hash = w }", f"#/factor/crystal-mountain/{key}")
            page.wait_for_selector(".levels .here")
            self.shot(page, f"factor-{key}")

    def test_the_reports_of_the_resorts(self):
        first = json.loads(EXAMPLE.read_text())["days"][0]["date"]
        page = self.open("#/factor/mt-spokane/station", day=first)
        deep = page.locator(".deep")
        expect(deep).to_contain_text("The resort reports 3.0 in of new snow in 24 hours")
        expect(deep).to_contain_text("The resort is open.")
        self.check(page)
        self.shot(page, "report-factor")
        page.evaluate("location.hash = '#/source/mt-spokane/station'")
        expect(deep).to_contain_text("Open trails")
        expect(deep.locator("a", has_text="www.mtspokane.com")).to_have_count(1)
        self.check(page)
        self.shot(page, "report-source")
        page.evaluate("location.hash = '#/factor/mt-bachelor/station'")
        expect(deep).to_contain_text("Open status not known.")
        page.evaluate("location.hash = '#/factor/white-pass/station'")
        expect(deep).to_contain_text("Report: link only")
        expect(deep).to_contain_text(re.compile(r"\d\.\d in at the station"))
        expect(deep).to_contain_text("We do not read the report of this resort")
        self.check(page)
        self.shot(page, "report-link-only")

    def test_a_report_of_zero(self):
        """The resort stays in the call, and the page says what its report says."""
        file = json.loads(example())
        first = file["days"][0]["date"]
        rows = {r["id"]: r for r in file["days"][0]["resorts"]}
        said = rows["mt-spokane"]["report"]["fields"]
        said |= {"open_status": "not_known", "trails_open": 0, "none_open": "trails"}
        said["none_open_time"] = said["time"]
        for row in file["days"][0]["resorts"]:
            if row["id"] != "mt-bachelor":  # so each pick of this day has a zero
                row["report"] |= {"state": "read", "fields": said}
        self.addCleanup(self.file.write_text, example())
        self.file.write_text(json.dumps(file))
        with_time = re.compile(
            r"Report: 0 trails open, as of [A-Z][a-z]{2} \d{1,2}:\d\d [AP]M\. Check before you go\."
        )
        page = self.open(day=first)
        expect(page.get_by_role("link", name="Why this one")).to_be_visible()
        expect(page.locator(".call .none-open")).to_have_text(with_time)
        self.check(page)
        self.shot(page, "report-zero-call")
        page = self.open("#/factor/mt-spokane/station", day=first)
        expect(page.locator(".deep .none-open")).to_have_text(with_time)
        expect(page.locator(".deep")).to_contain_text("Open status not known.")
        page.evaluate("location.hash = '#/why/mt-spokane'")
        expect(page.locator(".deep .none-open")).to_have_text(with_time)
        page.evaluate("location.hash = '#/factor/mt-bachelor/station'")
        expect(page.locator(".deep .none-open")).to_have_text(
            "Report: 0 lifts running. The resort gives no time for it. Check before you go."
        )
        self.check(page)
        # The zero of today says nothing about a later day.
        page = self.open("#/factor/mt-bachelor/station")
        expect(page.locator(".deep")).to_contain_text("Open status not known.")
        expect(page.locator(".deep .none-open")).to_have_count(0)

    def test_a_report_with_hostile_text_and_an_old_one(self):
        file = json.loads(example())
        rows = {r["id"]: r for r in file["days"][0]["resorts"]}
        bad = "<img src=x onerror=alert(1)>"
        rows["mt-spokane"]["report"]["fields"] |= {
            "new_24h_cm": bad,
            "open_status": bad,
            "text": bad,
        }
        rows["mt-bachelor"]["report"]["fields"]["time"] = "2026-01-01T00:00:00Z"
        old = {"time": "2026-01-01T00:00:00Z", "read_at": "2026-01-01T00:00:00Z"}
        both = {"state": "read", "url": "https://example.org/"}
        now = rows["mt-bachelor"]["report"]["fields"]["read_at"]
        timed = {"none_open": "trails", "none_open_time": old["time"], "read_at": now}
        rows["white-pass"]["report"] = both | {"fields": old | {"none_open": "lifts"}}
        rows["crystal-mountain"]["report"] = both | {"fields": old | timed}
        self.addCleanup(self.file.write_text, example())
        self.file.write_text(json.dumps(file))
        page = self.open("#/factor/mt-spokane/station", day=file["days"][0]["date"])
        deep = page.locator(".deep")
        expect(deep).to_contain_text("The resort reports no number for new snow")
        expect(deep).to_contain_text("Open status not known.")
        self.assertNotIn("onerror", page.content())
        page.evaluate("location.hash = '#/source/mt-bachelor/station'")
        expect(deep).to_contain_text("so we do not use it")
        page.evaluate("location.hash = '#/factor/mt-bachelor/station'")
        expect(deep).to_contain_text("The report is old")
        # Its lifts are from our read of just now, so their zero stays.
        expect(deep.locator(".none-open")).to_contain_text("The resort gives no time for it.")
        for resort in ("white-pass", "crystal-mountain"):  # an old read, and an old zero
            page.evaluate("w => { location.hash = w }", f"#/factor/{resort}/station")
            expect(deep.locator("a[href='https://example.org/']")).to_have_count(1)
            expect(deep.locator(f"a[href='#/source/{resort}/station']").first).to_be_visible()
            expect(deep.locator(".none-open")).to_have_count(0)
        self.check(page)

    def test_what_flips_it(self):
        page = self.open()
        pick = page.locator(".flip .answer .sign").inner_text()
        slider = page.locator(".flip input")
        slider.press("End")
        self.assertNotEqual(page.locator(".flip .answer .sign").inner_text(), pick)
        page.get_by_role("button", name="Your limit").click()
        page.locator(".flip input").press("Home")
        page.get_by_role("button", name="Use this limit").click()
        page.wait_for_selector(".call[aria-busy=false]")
        saved = page.evaluate("JSON.parse(localStorage.getItem('ski.starts'))[0].limit_min")
        self.assertEqual(saved, 120)
        self.check(page)

    def test_a_value_of_the_run_before(self):
        file = json.loads(example())
        vote = next(d for d in file["days"] if d["date"] == SNOWY)
        vote = next(r for r in vote["resorts"] if r["id"] == "mt-baker")["votes"]
        vote["dwd"]["source_time_basis"] = "run_before"
        for field in ("source_time", "source_time_basis"):
            vote["ukmo"].pop(field, None)  # a file of before has no such field
        self.addCleanup(self.file.write_text, example())
        self.file.write_text(json.dumps(file))
        page = self.open("#/source/mt-baker/votes")
        expect(page.locator(".deep")).to_contain_text("The value comes from the run before")
        expect(page.locator(".deep")).to_contain_text("not known")
        self.check(page)

    def test_no_pick(self):
        page = self.open(day=DRY)
        expect(page.locator("h1")).to_have_text("No resort gets much new snow")
        self.assertEqual(page.get_by_text("confidence").count(), 0)
        self.check(page)
        self.shot(page, "phone-no-pick")
        page = self.open(starts=[{**STARTS[0], "limit_min": 15}])
        expect(page.locator("h1")).to_have_text("No resort fits each limit")
        expect(page.locator(".call")).to_contain_text("The nearest is")
        self.check(page)

    def test_an_old_file(self):
        self.addCleanup(self.file.write_text, example())
        self.file.write_text(example(13))
        page = self.open()
        expect(page.locator(".old")).to_contain_text(
            "These forecasts are old. The last read was 13 h ago"
        )
        self.assertLess(page.locator(".old").bounding_box()["y"], 100)
        self.check(page)
        self.shot(page, "phone-old")
        self.file.write_text(example(25))
        page = self.open(day=None, wait="h1")
        expect(page.locator("h1")).to_have_text("The forecasts are too old")
        for where in ("#/why/mt-baker", "#/mountain/mt-baker", "#/starts"):
            page.evaluate("w => { location.hash = w }", where)
            expect(page.locator("h1")).to_have_text("The forecasts are too old")
        self.assertEqual(page.locator(".days, .all, .flip").count(), 0)
        self.check(page)

    def test_a_first_visit(self):
        page = self.open(starts=[], day=None)
        expect(page.locator("h1")).to_have_text("Where do you start?")
        page.get_by_role("link", name="Add a start").click()
        page.locator(".towns").get_by_role("button", name="Olympia").click()
        page.locator(".towns").get_by_role("button", name="Yakima").click()
        expect(page.locator(".start")).to_have_count(2)
        expect(page.locator(".dot-start")).to_have_count(2)
        page.locator(".start-map canvas").scroll_into_view_if_needed()
        page.wait_for_timeout(2500)
        self.check(page)
        self.shot(page, "phone-map")
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "phone-starts")
        page.locator(".start-map canvas").scroll_into_view_if_needed()
        page.locator(".start-map canvas").click(position={"x": 150, "y": 160})
        expect(page.locator(".start")).to_have_count(3)
        expect(page.locator(".dot-start")).to_have_count(3)
        page.get_by_role("link", name="See the call").click()
        page.wait_for_selector(".call h1")
        page.reload()
        page.wait_for_selector(".call h1")
        self.assertEqual(self.outside, [])

    def test_the_mountain(self):
        for name, size, dark in (("phone", PHONE, False), ("desk", DESK, True)):
            with self.subTest(size=name):
                page = self.open("#/mountain/crystal-mountain", size=size, dark=dark, day=WARM)
                page.wait_for_selector(".land[data-ready=yes]", timeout=90_000)
                looking = page.locator(".looking")
                expect(looking).to_have_text("You look at the south side")
                self.shot(page, f"{name}-mountain")
                page.get_by_role("button", name="Turn right").click()
                page.get_by_role("button", name="Turn right").click()
                expect(looking).not_to_have_text("You look at the south side")
                self.check(page)

    def test_one_finger_turns_the_mountain(self):
        page = self.open("#/mountain/mt-baker")
        page.wait_for_selector(".land[data-ready=yes]", timeout=90_000)
        before = page.locator(".looking").inner_text()
        page.mouse.move(100, 300)
        page.mouse.down()
        page.mouse.move(340, 300, steps=6)
        page.mouse.up()
        self.assertNotEqual(page.locator(".looking").inner_text(), before)
        self.check(page)

    def test_a_phone_with_no_webgl(self):
        browser = self.chromium.launch(args=["--disable-3d-apis"])
        self.addCleanup(browser.close)
        page = self.open("#/mountain/mt-baker", browser=browser)
        expect(page.locator(".looking")).to_contain_text("does not work on this phone")
        page.evaluate("location.hash = '#/starts'")
        expect(page.locator(".deep")).to_contain_text("Choose a town")
        page.evaluate("location.hash = '#/'")
        page.wait_for_selector(".call h1")
        self.assertEqual(self.outside, [])

    def closes(self, answer):
        """Close a page while the handler of a route works. It has begun for certain, and
        it is slow on purpose."""
        page = self.open()

        def handler(route):
            found = route.fetch(url=self.at + "/api/results")
            page.evaluate("document.title = 'the handler works'")
            page.wait_for_timeout(1000)
            answer(route, found)

        page.route("**/api/slow", handler)
        page.evaluate("() => { fetch('/api/slow').catch(() => {}); }")
        expect(page).to_have_title("the handler works")
        self.close(page.context)

    def test_a_handler_ends_before_its_page_closes(self):
        ended = []

        def answer(route, found):
            data = found.json()
            route.fulfill(json=data)
            ended.append(len(data["days"]) > 0)

        self.closes(answer)
        self.assertEqual(ended, [True])

    def test_a_fault_of_a_handler_still_fails_the_test(self):
        def answer(*_):
            raise ValueError("a fault of the handler")

        with self.assertRaisesRegex(ValueError, "a fault of the handler"):
            self.closes(answer)

    def test_a_route_without_an_answer_fails_its_test(self):
        """close() stops waiting by itself, and says which test it was. The page gives an
        answer after five seconds, so this test also ends when close() has no limit."""
        page, held = self.open(), []

        def never(route):
            held.append(route)
            page.evaluate("document.title = 'the handler works'")

        page.route("**/api/never", never)
        page.on("console", lambda m: m.text == "late" and held[0].abort())
        page.evaluate("""() => {
          fetch('/api/never').catch(() => {});
          setTimeout(() => console.log('late'), 5000);
        }""")
        expect(page).to_have_title("the handler works")
        with self.assertRaisesRegex(
            self.failureException, "test_a_route_without_an_answer_fails_its_test.* no answer"
        ):
            self.close(page.context, most_s=1)

    def test_each_test_says_its_name_when_it_starts(self):
        """At once, in a line of its own: a job that is cut shows no list of faults."""
        with mock.patch("builtins.print") as said:
            self.setUp()
        said.assert_called_once_with(f"starts: {self.id()}", flush=True)

    def test_backcountry_says_nothing_yet(self):
        page = self.open("#/backcountry")
        expect(page.locator("h1")).to_have_text("Backcountry comes later")
        self.check(page)

    def test_the_warnings_are_only_on_the_new_page(self):
        """Nothing of it while the avalanche part is off or the server does not know it."""

        def answer(state):
            def results(route):
                data = route.fetch().json()
                data["avalanche_state"] = state
                if state == "absent":
                    del data["avalanche_state"]
                route.fulfill(json=data)

            return lambda page: page.route("**/api/results", results)

        for state, count in (("absent", 0), ("off", 0), ("ok", 1), ("missing", 1), ("new", 1)):
            with self.subTest(state):
                page = self.open(before=answer(state))
                line = page.get_by_text("Avalanche warnings are only on the new page.")
                for where in ("#/", "#/backcountry"):
                    page.evaluate("w => { location.hash = w }", where)
                    expect(line).to_have_count(count)
                if count:
                    link = line.get_by_role("link")
                    expect(link).to_have_attribute("href", "/next/")
                    self.assertGreaterEqual(link.bounding_box()["height"], 44)
                self.check(page)


if __name__ == "__main__":
    unittest.main(verbosity=2)
