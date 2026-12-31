"""The new page in a real browser, with pictures and measurements.

  ASSETS_DIR=... SHOTS_DIR=... python3 tests/page/next_test.py

ASSETS_DIR has the files of the image build: "next" (the page), "mountains" (the
maps) and the fonts. The start is a public town, and the router is a stub. WebGL
draws in software here, so a frame takes far longer than on a phone.
"""

import base64
import json
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path

from page_test import ASSETS, SHOTS, SOFTWARE_GL, STARTS, StubRouter, example
from playwright.sync_api import expect, sync_playwright
from test_web import CLOSURES, DRY, SNOWY

from ski_planner.web import api, server

ROOT = Path(__file__).resolve().parents[2]
PHONE = {
    "viewport": {"width": 390, "height": 844},
    "device_scale_factor": 3,
    "is_mobile": True,
    "has_touch": True,
}
DESK = {"viewport": {"width": 1440, "height": 900}, "device_scale_factor": 1.5}
NO_MAP = "2026-12-31"  # the pick of this day has no map yet
DRAWN = "[data-map='3d']"
TARGETS = """() => [...document.querySelectorAll('button, select, a, [role=radio], [role=slider]')]
  .filter((e) => e.offsetParent && !e.closest('p'))
  .map((e) => {
    // The row of the slider takes the finger, and not only its thumb.
    const box = (e.closest('[data-slot=slider]') ?? e).getBoundingClientRect();
    return [e.getAttribute('aria-label') ?? e.textContent, box.width, box.height];
  })
  .filter(([, w, h]) => w < 43.5 || h < 43.5)"""
SHEETS = {
    "next-states": ["next-no-pick", "next-no-map", "next-first", "next-loading"],
    "next-faults": ["next-error", "next-old", "next-zero", "next-flat", "next-slow"],
    "next-moves": [
        "next-near",
        "next-lift",
        "next-run",
        "next-turned",
        "next-summary",
        "next-sources",
    ],
    "next-full": ["next-below", "next-resorts", "next-opened", "next-list", "next-end"],
}
MAPS = json.loads((ASSETS / "mountains/index.json").read_text())
SHEETS["next-moves"] += [f"map-{name}" for name in MAPS]  # on the phone
SHEETS["next-faults"] += [f"desk-{name}" for name in MAPS]
# Seen from behind and low, and from far away: no angle shows a cut side of the land.
EDGES = (
    "crystal-mountain",
    "timberline",
    "white-pass",
    "willamette-pass",
    "summit-at-snoqualmie",
    "stevens-pass",
)
for view in ("turned", "out"):
    SHEETS["next-moves"] += [f"map-{name}-{view}" for name in EDGES]
    SHEETS["next-faults"] += [f"desk-{name}-{view}" for name in EDGES]
NO_NAME = """const real = WebGL2RenderingContext.prototype.getParameter;
WebGL2RenderingContext.prototype.getParameter = function (name) {
  return name === 0x9246 ? "Test chip" : real.call(this, name);
};"""
numbers: dict = {}


class NextPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.file = Path(folder.name) / "results.json"
        cls.file.write_text(example())
        cls.server = server.Server(
            ("127.0.0.1", 0), api.Results(Path(folder.name)), StubRouter(), CLOSURES, ASSETS
        )
        cls.at = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        play = sync_playwright().start()
        cls.addClassCleanup(play.stop)
        cls.browser = play.chromium.launch(args=[*SOFTWARE_GL, "--enable-precise-memory-info"])
        cls.addClassCleanup(cls.browser.close)
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls.addClassCleanup(cls.sheets)
        cls.addClassCleanup(
            lambda: (SHOTS / "numbers.txt").write_text(json.dumps(numbers, indent=1))
        )

    @classmethod
    def sheets(cls):
        """Pictures side by side in rows, to look at them faster."""
        page = cls.browser.new_page(
            viewport={"width": 1990, "height": 844}, device_scale_factor=1.5
        )
        for name, parts in SHEETS.items():
            files = [SHOTS / f"{part}.jpg" for part in parts]
            tags = "".join(
                f'<img style="width:{656 if f.stem.startswith("desk-") else 390}px" '
                'src="data:image/jpeg;base64,' + base64.b64encode(f.read_bytes()).decode() + '">'
                for f in files
                if f.is_file()
            )
            page.set_content(
                f'<body style="margin:0;display:flex;flex-wrap:wrap;gap:10px;background:#777">{tags}</body>'
            )
            page.screenshot(path=SHOTS / f"{name}.jpg", type="jpeg", quality=84, full_page=True)

    def open(self, size=PHONE, starts=STARTS[:1], query="?detail=medium", before=None, still=True):
        context = self.browser.new_context(
            **size, reduced_motion="reduce" if still else "no-preference", locale="en-US"
        )
        self.addCleanup(context.close)
        text = json.dumps(json.dumps(starts))
        context.add_init_script(
            f"localStorage.getItem('ski.starts') ?? localStorage.setItem('ski.starts', {text})"
        )
        page = context.new_page()
        self.faults, self.outside = [], []
        page.on("pageerror", lambda e: self.faults.append(str(e)))
        page.on("console", lambda m: m.type in ("error", "warning") and self.faults.append(m.text))
        page.on(
            "request",
            lambda r: r.url.startswith((self.at, "blob:")) or self.outside.append(r.url),
        )
        if before:
            before(page)
        page.goto(self.at + "/next/" + query)
        return page

    def day(self, page, date):
        page.get_by_role("radio").first.wait_for()
        index = [d["date"] for d in json.loads(self.file.read_text())["days"]].index(date)
        page.get_by_role("radio").nth(index).click()

    def shot(self, page, name):
        page.wait_for_timeout(500)
        page.screenshot(path=SHOTS / f"{name}.jpg", type="jpeg", quality=86)

    def clean(self, faults=()):
        self.assertEqual(self.outside, [], "the page asked a third party")
        left = [f for f in self.faults if not any(x in f for x in (*faults, "[.WebGL-"))]
        self.assertEqual(left, [])

    def test_1_the_pick(self):
        page = self.open(query="?detail=high")
        self.day(page, SNOWY)
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "next-pick")
        expect(page.get_by_text("Open lifts not known.")).to_be_visible()
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        body = page.inner_text("body")
        self.assertNotRegex(body, r"\d ?cm\b|null|undefined|NaN")
        wide = page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(wide, 390, "the page scrolls to the side")
        page.get_by_role("button", name="Zoom in").click()
        page.get_by_role("button", name="Zoom in").click()
        self.shot(page, "next-near")
        self.clean()

    def test_2_a_run_from_the_list(self):
        page = self.open()
        self.day(page, SNOWY)
        page.wait_for_selector(DRAWN, timeout=240_000)
        # One picture of the whole page is too tall for a browser to open.
        page.evaluate("scrollTo(0, 480)")
        self.shot(page, "next-below")
        page.get_by_role("button", name="141 runs and 11 lifts").click()
        expect(page.get_by_text("5 short connectors with no name")).to_have_count(1)
        expect(page.get_by_text("1 open bowl with no name")).to_have_count(1)
        expect(page.get_by_text("Run with no name")).to_have_count(0)
        page.get_by_role("button", name="141 runs and 11 lifts").evaluate(
            "(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 40)"
        )
        self.shot(page, "next-list")
        page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
        self.shot(page, "next-end")
        page.get_by_role("button", name="Green Valley").first.click()
        expect(page.locator("[aria-live=polite]")).to_contain_text("4-seat chairlift")
        self.shot(page, "next-lift")
        page.get_by_role("button", name="Snorting Elk").first.click()
        expect(page.locator("[aria-live=polite]")).to_contain_text("drops")
        self.shot(page, "next-run")
        self.clean()

    def test_2b_the_list_of_resorts(self):
        page = self.open()
        self.day(page, SNOWY)
        section = page.get_by_role("region", name="All resorts")
        rows = section.get_by_role("button")
        resorts = json.loads(self.file.read_text())["resorts"]
        expect(rows).to_have_count(len(resorts))
        expect(rows.first).to_contain_text("Crystal Mountain")
        expect(rows.first).to_contain_text("Pick")
        # The badge stands in the line of the drive, and not in a line of its own.
        badge = rows.first.locator("[data-pick]")
        line = badge.locator("xpath=..").bounding_box()
        self.assertLess(line["height"], 1.5 * badge.bounding_box()["height"])
        expect(section.locator("[aria-current]")).to_have_count(1)
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        section.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 40)")
        self.shot(page, "next-resorts")
        rows.nth(1).click()
        name = page.get_by_role("heading", level=1)
        expect(name).not_to_have_text("Crystal Mountain")
        expect(name).to_be_focused()
        expect(page.get_by_text("The pick is Crystal Mountain.")).to_be_visible()
        self.assertRegex(page.url, r"#resort=[a-z0-9-]+$")
        page.wait_for_timeout(4000)
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "next-opened")
        page.go_back()
        expect(name).to_have_text("Crystal Mountain")
        rows.nth(2).click()
        page.get_by_role("button", name="Back to the pick").click()
        expect(name).to_have_text("Crystal Mountain")
        wide = page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(wide, 390, "the page scrolls to the side")
        self.clean(["CONTEXT_LOST"])

    def test_2d_the_summary(self):
        self.addCleanup(self.file.write_text, self.file.read_text())
        self.file.write_text(example())
        page = self.open()
        self.day(page, SNOWY)
        part = page.get_by_role("region", name="Automatic summary")
        expect(part).to_be_visible(timeout=60_000)
        items = part.locator("> ul > li")
        links = [items.nth(k).get_by_role("link").count() for k in range(items.count())]
        self.assertTrue(links)
        self.assertTrue(all(links), "a sentence has no source")
        more = part.get_by_role("button").first
        more.scroll_into_view_if_needed()
        part.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 60)")
        self.shot(page, "next-summary")
        more.click()
        expect(part.get_by_role("button", name="Fewer sources")).to_have_count(1)
        self.assertGreater(items.first.get_by_role("link").count(), 1)
        self.shot(page, "next-sources")
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        wide = page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(wide, 390, "the page scrolls to the side")
        self.clean(["CONTEXT_LOST"])

    def test_2e_an_old_summary_is_not_shown(self):
        def old(route):
            data = route.fetch().json()
            for day in data["days"]:
                day["summary"]["good_until"] = "2026-01-01T00:00:00Z"
            route.fulfill(json=data)

        page = self.open(before=lambda p: p.route("**/api/results", old))
        self.day(page, SNOWY)
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        expect(page.get_by_role("region", name="Automatic summary")).to_have_count(0)
        self.clean(["CONTEXT_LOST"])

    def test_2c_the_list_with_no_start(self):
        page = self.open(starts=[])
        rows = page.get_by_role("region", name="All resorts").get_by_role("button")
        rows.nth(3).click()
        expect(page.get_by_text("Add your start to see the drive and the pick.")).to_be_visible()
        self.clean(["CONTEXT_LOST"])

    def test_3_states(self):
        page = self.open()
        self.day(page, DRY)
        expect(page.get_by_role("heading", level=1)).to_have_text("No clear pick")
        self.shot(page, "next-no-pick")
        self.clean()
        page = self.open(
            before=lambda p: p.route("**/mountains/index.json", lambda r: r.fulfill(json=[]))
        )
        self.day(page, NO_MAP)
        expect(page.get_by_text("We have no map of this resort yet.")).to_be_visible()
        expect(page.get_by_role("button", name="Zoom in")).to_have_count(0)
        self.shot(page, "next-no-map")
        self.clean()
        page = self.open(starts=[])
        expect(page.get_by_role("heading", level=1)).to_have_text("Where do you start?")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "next-first")
        page.get_by_label("Choose a town near you").select_option("Yakima")
        expect(page.get_by_text("My drive limit").first).to_be_visible()
        kept = json.loads(page.evaluate("localStorage.getItem('ski.starts')"))
        self.assertEqual([s["name"] for s in kept], ["Yakima"])
        self.clean()

    def test_4_loading_and_errors(self):
        held = []
        page = self.open(before=lambda p: p.route("**/api/results", held.append))
        expect(page.get_by_role("status")).to_be_visible()
        self.shot(page, "next-loading")
        page = self.open(
            before=lambda p: p.route("**/api/results", lambda r: r.fulfill(status=503, json={}))
        )
        expect(page.get_by_role("heading", level=1)).to_have_text("No forecast yet")
        expect(page.get_by_text("Drawing the mountain")).to_have_count(0)
        self.shot(page, "next-error")
        page.unroute("**/api/results")
        page.get_by_role("button", name="Try again").click()
        expect(page.get_by_role("radio").first).to_be_visible()
        self.clean(["503"])
        page = self.open(
            before=lambda p: p.route("**/api/call", lambda r: r.fulfill(status=503, json={}))
        )
        expect(page.get_by_role("heading", level=1)).to_have_text("No answer")
        self.clean(["503"])

    def test_5_old_forecasts(self):
        self.addCleanup(self.file.write_text, self.file.read_text())
        self.file.write_text(example(14))
        page = self.open()
        self.day(page, SNOWY)
        expect(page.get_by_text("These forecasts are old")).to_be_visible()
        self.shot(page, "next-old")
        self.file.write_text(example(30))
        page = self.open()
        expect(page.get_by_role("heading", level=1)).to_have_text("The forecasts are too old")
        self.assertEqual(page.get_by_role("radio").count(), 0)
        self.clean()

    def test_5b_a_report_of_zero_lifts(self):
        def zero(route):
            data = route.fetch().json()
            now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            for row in data["days"][0]["resorts"] + data["days"][5]["resorts"]:
                fields = {"none_open": "lifts", "none_open_time": now, "read_at": now}
                row["report"] = row["report"] | {"state": "read", "fields": fields}
            route.fulfill(json=data)

        page = self.open(before=lambda p: p.route("**/api/results", zero))
        self.day(page, SNOWY)
        line = page.get_by_text("Report: 0 lifts running, as of")
        expect(line).to_contain_text("Check before you go.")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "next-zero")
        self.clean()

    def test_6_keys_and_the_flat_map(self):
        page = self.open()
        self.day(page, SNOWY)
        page.wait_for_selector(DRAWN, timeout=240_000)
        on_top = page.locator("[data-map] canvas").last
        on_top.focus()
        expect(page.get_by_role("button", name="The needle shows north")).to_be_visible()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        back = page.get_by_role("button", name="Back to the first view")
        expect(back).to_be_visible()
        self.shot(page, "next-turned")
        page.keyboard.press("0")
        expect(page.get_by_role("button", name="The needle shows north")).to_be_visible()
        self.clean()
        page = self.open(query="?detail=flat")
        self.day(page, SNOWY)
        page.wait_for_selector("[data-map='flat']")
        self.shot(page, "next-flat")
        self.clean()

    def test_6b_a_device_with_no_graphics_chip(self):
        page = self.open(query="")
        self.day(page, SNOWY)
        page.wait_for_selector("[data-map='flat']", timeout=240_000)
        expect(page.get_by_text("3D is slow on this device.")).to_be_visible()
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        self.shot(page, "next-slow")
        page.get_by_role("button", name="Open the 3D mountain").click()
        page.wait_for_selector(DRAWN, timeout=240_000)
        expect(page.get_by_role("button", name="Open the 3D mountain")).to_have_count(0)
        self.assertEqual(
            page.evaluate("document.activeElement.getAttribute('role')"), "application"
        )
        self.clean(["CONTEXT_LOST"])

    def test_6c_frames_that_stay_too_slow(self):
        """The renderer hides its name here, so only the frame time can tell."""
        page = self.open(query="", before=lambda p: p.add_init_script(NO_NAME), still=False)
        self.day(page, SNOWY)
        page.wait_for_selector(DRAWN, timeout=240_000)
        box = page.locator("[data-map]").bounding_box()
        x, y = box["x"] + 150, box["y"] + 200
        page.mouse.move(x, y)
        page.mouse.down()
        flat, end, k = page.locator("[data-map='flat']"), time.monotonic() + 120, 0
        while not flat.count() and time.monotonic() < end:
            k += 1
            page.mouse.move(x + 3 * (k % 30), y)
        page.mouse.up()
        expect(page.get_by_role("button", name="Open the 3D mountain")).to_be_visible()
        self.clean(["CONTEXT_LOST"])

    def test_7_the_desk(self):
        page = self.open(size=DESK, query="?detail=high")
        self.day(page, SNOWY)
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "next-desk")
        self.clean()

    def test_8_numbers(self):
        """A cold start in 3D with the lowest detail. With no start the page asks
        for one and shows Crystal Mountain."""
        context = self.browser.new_context(**PHONE)
        self.addCleanup(context.close)
        page = context.new_page()
        wire = context.new_cdp_session(page)
        sizes, names = {}, {}
        wire.on(
            "Network.responseReceived",
            lambda e: names.update({e["requestId"]: e["response"]["url"]}),
        )
        wire.on(
            "Network.loadingFinished",
            lambda e: sizes.update({e["requestId"]: e["encodedDataLength"]}),
        )
        wire.send("Network.enable")
        # About the speed of a phone with a weak signal.
        wire.send(
            "Network.emulateNetworkConditions",
            {"offline": False, "latency": 100, "downloadThroughput": 1e6, "uploadThroughput": 4e5},
        )
        page.goto(self.at + "/next/?detail=low")
        page.wait_for_selector(DRAWN, timeout=240_000)
        page.wait_for_timeout(1500)
        paint = page.evaluate(
            "performance.getEntriesByType('paint').map((e) => [e.name, Math.round(e.startTime)])"
        )
        map_ms = page.evaluate("Number(document.querySelector('[data-map] canvas').dataset.ready)")
        box = page.locator("[data-map]").bounding_box()
        x, y = box["x"] + 200, box["y"] + 200
        page.mouse.move(x, y)
        page.mouse.down()
        for k in range(60):
            page.mouse.move(x + 2 * (k % 30), y)
            time.sleep(0.02)
        page.mouse.up()
        page.wait_for_timeout(1500)
        canvas = page.evaluate("({...document.querySelector('[data-map] canvas').dataset})")
        heap = page.evaluate("performance.memory?.usedJSHeapSize")
        numbers.update(
            {
                "network": "8 Mbit/s, 100 ms",
                "first_paint_ms": dict(paint),
                "mountain_ms": map_ms,
                "sent_bytes": {names[k].replace(self.at, ""): v for k, v in sizes.items()},
                "sent_total": sum(sizes.values()),
                "canvas": canvas,
                "heap_mb": round((heap or 0) / 1e6, 1),
            }
        )
        print(json.dumps(numbers, indent=1))
        self.assertLess(numbers["sent_total"], 900_000)

    def test_9_every_map(self):
        """Each map on the phone and on the desk, with its size and its frame time."""
        numbers["maps"] = {}
        for name in MAPS:
            copy = json.loads((ROOT / f"mountains/{name}.osm.json").read_text())
            label = f"{len(copy['runs'])} runs and {len(copy['lifts'])} lifts"
            for kind, size in (("map", PHONE), ("desk", DESK | {"device_scale_factor": 1})):
                with self.subTest(name, kind=kind):
                    sent = []
                    page = self.open(
                        size=size,
                        query=f"?detail=medium#resort={name}",
                        before=lambda p, sent=sent: p.on("requestfinished", sent.append),
                    )
                    page.wait_for_selector(DRAWN, timeout=240_000)
                    self.shot(page, f"{kind}-{name}")
                    expect(page.get_by_role("button", name=label)).to_have_count(1)
                    if kind == "map":
                        numbers["maps"][name] = self.turn(page) | {
                            "sent": sum(
                                r.sizes()["responseBodySize"]
                                for r in sent
                                if f"/mountains/{name}" in r.url
                            )
                        }
                    if name in EDGES:
                        self.edges(page, f"{kind}-{name}")
                    self.clean()
                    page.context.close()
        print(json.dumps(numbers["maps"], indent=1))

    def edges(self, page, name):
        """The other side of the mountain from the lowest angle, and all of it from far away."""
        for view, keys in (
            ("turned", ["0"] + ["ArrowRight"] * 18 + ["ArrowDown"] * 12),
            ("out", ["0"] + ["ArrowRight"] * 5 + ["-"] * 4),
        ):
            page.evaluate(
                """(keys) => {
                  const map = [...document.querySelectorAll("[data-map] canvas")].at(-1);
                  for (const key of keys)
                    map.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
                }""",
                keys,
            )
            page.wait_for_timeout(2500)
            self.shot(page, f"{name}-{view}")

    def turn(self, page):
        """Turn the map a step in each frame and take the middle time of a frame.

        The test takes the time itself. The page drops a gap of more than a second
        after a rest, as if the tab was hidden, and a large map in software is that slow.
        A frame can come before the one of before is drawn, so the test reads a pixel:
        that waits until the drawing is done.
        """
        times = page.evaluate(
            """async () => {
              const all = [...document.querySelectorAll("[data-map] canvas")];
              const [map, gl] = [all.at(-1), all[0].getContext("webgl2")];
              const next = async () => {
                await new Promise(requestAnimationFrame);
                gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
                return performance.now();
              };
              const times = [];
              let last = await next();
              for (let k = 0; k < 12; k++) {
                map.dispatchEvent(
                  new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
                );
                const now = await next();
                times.push(now - last);
                last = now;
              }
              return times;
            }"""
        )
        expect(page.get_by_role("button", name="Back to the first view")).to_be_visible()
        # The first frames still hold work from before the turn.
        times = sorted(times[3:])
        data = page.evaluate("({...document.querySelector('[data-map] canvas').dataset})")
        data.pop("frameMs", None)
        return data | {
            "frame_ms": round(times[len(times) // 2], 1),
            "slowest_ms": round(times[-1], 1),
        }


if __name__ == "__main__":
    unittest.main(verbosity=2)
