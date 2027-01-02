"""The new page in a real browser, with pictures and measurements.

  ASSETS_DIR=... SHOTS_DIR=... python3 tests/page/next_test.py

ASSETS_DIR has the files of the image build: "next" (the page), "mountains" (the
maps) and the fonts. The start is a public town, and the router is a stub. WebGL
draws in software here, so a frame takes far longer than on a phone.
"""

import base64
import contextlib
import json
import re
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from page_test import ASSETS, SHOTS, SOFTWARE_GL, STARTS, PageTest, StubRouter, example
from playwright.sync_api import expect, sync_playwright
from test_decide_page import SameOnBothSides  # noqa: F401  (this run has the source of the page)
from test_summary_ratings import CENTERS, LINK, both, fact, make
from test_summary_state import HOUR, NAMES, NEXT, rules
from test_web import CLOSURES, DRY, EXAMPLE, PLACES, SNOWY

from ski_planner import place_page, summary
from ski_planner.backcountry import slope_above
from ski_planner.web import api, backcountry_sample, preview, server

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
SPOT_DRAWN = "[data-spot-map='3d']"
MADE_UP = "Ground: Made up for this sample. It is no real mountain"
TARGETS = """() => [...document.querySelectorAll('button, select, a, [role=radio], [role=slider]')]
  .filter((e) => e.offsetParent && (!e.closest('p') || e.closest('[data-ask]')))
  .map((e) => {
    // The row of the slider takes the finger, and not only its thumb.
    const box = (e.closest('[data-slot=slider]') ?? e).getBoundingClientRect();
    return [e.getAttribute('aria-label') ?? e.textContent, box.width, box.height];
  })
  .filter(([, w, h]) => w < 43.5 || h < 43.5)"""
# The browser begins again at the top of a picture that is higher than this.
SHEET_LIMIT = 8192
SHEET_WIDTH = 2790  # seven pictures of a phone in a row, or four of a desk
SHEETS = {
    "next-states": [
        "next-one-box",
        "next-one-box-all",
        "next-not-out",
        "next-not-out-all",
        "desk-one-box",
        "desk-not-out",
        "next-starts",
        "next-later",
        "next-places-mixed",
        "desk-starts",
        "desk-later",
        "desk-places-mixed",
        "next-published",
        "next-high",
        "next-missing",
        "next-failed",
        "next-places-published",
        "next-places-missing",
        "next-term",
        "next-news",
        "desk-published",
        "desk-high",
        "desk-missing",
        "desk-failed",
        "desk-places-published",
        "desk-places-missing",
        "desk-news",
    ],
    "next-faults": [
        "next-no-pick",
        "next-no-map",
        "next-first",
        "next-loading",
        "next-why",
        "next-source",
        "next-change",
        "next-places",
        "next-route",
        "next-error",
        "next-old",
        "next-zero",
        "next-flat",
        "next-slow",
    ],
    "next-moves": [
        "next-near",
        "next-lift",
        "next-run",
        "next-turned",
        "next-summary",
        "next-sources",
        "next-compare",
        "next-chosen",
    ],
    # And the second half of the states: the avalanche ratings. The workflow keeps this name.
    "next-full": [
        "next-below",
        "next-resorts",
        "next-opened",
        "next-list",
        "next-end",
        "next-ratings",
        "next-both",
        "next-held",
        "next-after",
        "next-too-old",
        "next-places-high",
        "next-places-after",
        "desk-places-high",
        "next-high-opened",
        "desk-high-opened",
        "next-high-source",
        "next-no-class",
        "desk-no-class",
        "next-slope-above",
        "desk-slope-above",
        "next-wrong-clock",
        "next-places-wrong-clock",
        "next-hidden-high",
        "desk-wrong-clock",
        "desk-places-wrong-clock",
        "desk-hidden-high",
    ],
}
# Two artifacts of the workflow had a single picture each. Now each is a sheet under its old name:
# the phone in parts from top to bottom, and the desk with the faults.
SHEETS["next-pick"] = [
    "phone-pick",
    "flow-first",
    "flow-home-0",
    "flow-home-1",
    "flow-area-first",
    *(f"flow-area-{part}" for part in range(3)),
    "flow-spot-first",
    *(f"flow-spot-{part}" for part in range(2)),
    *(f"flow-open-{part}" for part in range(4)),
    "flow-3d-turned",
    "flow-3d-list",
    "flow-3d-slow",
    "flow-3d-none",
    "flow-no-call-0",
    "flow-area-no-call-0",
    "flow-area-no-call-1",
    "flow-no-call-gaps-0",
]
SHEETS["next-desk"] = [
    "desk-pick",
    *(
        f"desk-flow-{name}"
        for name in ("home", "area", "spot", "3d-turned", "open", "no-call")
    ),
    *(f"flow-high-area-{part}" for part in range(2)),
    "flow-high-home-0",
    "flow-high-first",
    *(f"flow-high-{part}" for part in range(2)),
    "next-nothing",
    "next-places-failed",
    "flow-none-0",
    "flow-clock",
    "flow-ended",
    "flow-failed",
    "flow-small",
    "flow-small-weather",
    "flow-area-rest-0",
    "flow-area-rest-1",
]
# The screen that compares the sides has the artifact of a single picture as well.
SHEETS["phone-mountain"] = [
    "day-go-0",
    "day-go-1",
    "day-considerable-0",
    "day-possible-0",
    "day-weather-0",
    "day-weights-all",
    *(
        f"day-{name}"
        for name in (
            "way-resorts",
            "way-backcountry",
            "resort",
            "close",
            "gear",
            "no-rating",
            "possible",
            "high",
            "extreme",
            "high-kept",
            "high-other-limit",
            "failed",
            "clock",
            "clock-high",
            "ended",
            "link",
            "weights",
            "old",
        )
    ),
    *(
        f"desk-day-{name}"
        for name in (
            "go",
            "resort",
            "close",
            "considerable",
            "high",
            "possible",
            "no-rating",
            "failed",
            "weights",
        )
    ),
    "desk-day-800",
]
MAPS = json.loads((ASSETS / "mountains/index.json").read_text())
SHEETS["next-moves"] += ["day-real", *(f"map-{name}" for name in MAPS)]  # on the phone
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
# The words of the danger scale, and the word that the page never uses.
ABOUT = (
    "This warning is about a rating from Sample Avalanche Center "
    "that ends before this ski day starts."
)
RATING_WORDS = re.compile(r"\b(low|moderate|considerable|high|extreme|safe)\b", re.I)


def zulu(at):
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def held_ratings():
    """What the server makes of made-up ratings that it may not show: two bands of one
    place and a rating with no place may be High, and one of another place is not."""
    bands = make.BANDS
    levels = [make.level("Example Zone 1", 4, band) for band in bands[:2]]
    page, _ = both(levels, bands[:2], ground=False)
    facts = [fact(level) for level in levels]
    facts.append(fact(make.level("Example Zone 2", 4), place=None))
    facts.append(fact(make.level("Example Zone 3", 2), place="q"))
    return summary.build(
        facts,
        {},
        make.DAY,
        make.NOW,
        make.NOW,
        make.ON,
        answer=page,
        centers=CENTERS,
    )


def term():
    """The times of a made-up rating that holds now: the tests run on any day."""
    now = datetime.now(UTC)
    times = {"issued_at": -2, "valid_from": -2, "valid_to": 20}
    return {key: zulu(now + timedelta(hours=hours)) for key, hours in times.items()}


def published(rating, zone):
    line = f"Source: Example Avalanche Center. Published rating: {rating}. Issued 6:00 PM."
    credit = {
        "center": "Example Avalanche Center",
        "rating": rating,
        "url": "https://example.org/forecast",
        "line": line,
    } | term()
    row = {"places": ["q"], "zone": zone, "band": "near_treeline"}
    return row | {"conflict": False, "credit": credit}


# The time of the server in each answer with the avalanche part on, by the clock of the page.
# Most tests set the state by hand and some move the clock. window.serverTime is another one.
SERVER_TIME = """
const json = Response.prototype.json;
Response.prototype.json = async function () {
  const data = await json.call(this);
  const isOn = (data?.avalanche_state ?? "off") !== "off" || data?.avalanche_state === null;
  if (isOn && (window.serverTime || !("server_time" in data)))
    data.server_time = window.serverTime ? window.serverTime() : new Date().toISOString();
  return data;
};
"""


# Invented answers for the screen that compares the sides.
HIGH_DAY = {"level": 4, "word": "High", "call": "resort", "reason": "high_danger"}
MODERATE_DAY = {
    "level": 2,
    "word": "Moderate",
    "call": "resort",
    "reason": "compared",
    "headline": "Resort day, rated Moderate",
}


class NextPage(PageTest):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.file = Path(folder.name) / "results.json"
        cls.file.write_text(example())
        cls.server = server.Server(
            ("127.0.0.1", 0),
            api.Results(Path(folder.name)),
            StubRouter(),
            CLOSURES,
            ASSETS,
            places=place_page.PlacesFile(Path(folder.name)),
        )
        cls.at = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        # Two more servers with invented days: a plain one, and one like the preview site.
        cls.invented = [cls.serve(Path(folder.name), mark) for mark in (None, preview.mark)]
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
    def serve(cls, folder, mark):
        made = server.Server(
            ("127.0.0.1", 0),
            api.Results(folder),
            StubRouter(),
            CLOSURES,
            ASSETS,
            mark=mark,
            sample=backcountry_sample.SampleDays(),
        )
        threading.Thread(target=made.serve_forever, daemon=True).start()
        cls.addClassCleanup(made.shutdown)
        return f"http://127.0.0.1:{made.server_address[1]}"

    @classmethod
    def sheets(cls):
        """Pictures side by side in rows, to look at them faster."""
        page = cls.browser.new_page(
            viewport={"width": SHEET_WIDTH, "height": 844}, device_scale_factor=1.5
        )
        for name, parts in SHEETS.items():
            files = [f for part in parts if (f := SHOTS / f"{part}.jpg").is_file()]
            (SHOTS / f"{name}.jpg").write_bytes(cls.sheet(page, name, files))

    @staticmethod
    def sheet(page, name, files):
        tags = "".join(
            f'<img style="width:{656 if f.stem.startswith("desk-") else 390}px" '
            'src="data:image/jpeg;base64,' + base64.b64encode(f.read_bytes()).decode() + '">'
            for f in files
        )
        page.set_content(
            f'<body style="margin:0;display:flex;flex-wrap:wrap;align-items:flex-start;gap:10px;background:#777">{tags}</body>'
        )
        height = page.evaluate("document.documentElement.scrollHeight * devicePixelRatio")
        print(f"sheet {name}: {len(files)} pictures, {height} pixels high", flush=True)
        if height > SHEET_LIMIT:
            raise AssertionError(f"sheet {name} is too high: {height} pixels")
        return page.screenshot(type="jpeg", quality=84, full_page=True)

    def open(self, size=PHONE, starts=STARTS[:1], query="?detail=medium", before=None, still=True):
        context = self.browser.new_context(
            **size, reduced_motion="reduce" if still else "no-preference", locale="en-US"
        )
        self.addCleanup(self.close, context)
        text = json.dumps(json.dumps(starts))
        context.add_init_script(
            f"localStorage.getItem('ski.starts') ?? localStorage.setItem('ski.starts', {text})"
        )
        context.add_init_script(SERVER_TIME)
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

    def other_side(self, page):
        """Through the switch on top, to the backcountry."""
        page.get_by_role("button", name="Backcountry", exact=True).click()

    def details(self, page):
        """Each forecast and the reasons of the pick are one tap away."""
        page.get_by_role("button", name=re.compile("^Each forecast")).click()

    def day(self, page, date):
        page.get_by_role("radio").first.wait_for()
        index = [d["date"] for d in json.loads(self.file.read_text())["days"]].index(date)
        page.get_by_role("radio").nth(index).click()

    def shot(self, page, name, clip=None):
        page.wait_for_timeout(500)
        page.screenshot(path=SHOTS / f"{name}.jpg", type="jpeg", quality=86, clip=clip)

    def clean(self, faults=()):
        self.assertEqual(self.outside, [], "the page asked a third party")
        left = [f for f in self.faults if not any(x in f for x in (*faults, "[.WebGL-"))]
        self.assertEqual(left, [])

    def test_1_the_pick(self):
        page = self.open(query="?detail=high")
        self.day(page, SNOWY)
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "phone-pick")
        expect(page.get_by_text("Open lifts not known.")).to_be_visible()
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        tight = """(all) => all.filter((e) => [...e.children].some((c) =>
          c.getBoundingClientRect().width > e.clientWidth - 4)).length"""
        self.assertEqual(page.get_by_role("radio").evaluate_all(tight), 0, "a day is too tight")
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
        page.get_by_role("button", name="142 runs and 11 lifts").click()
        expect(page.get_by_text("5 short connectors with no name")).to_have_count(1)
        expect(page.get_by_text("1 open bowl with no name")).to_have_count(1)
        expect(page.get_by_text("Run with no name")).to_have_count(0)
        page.get_by_role("button", name="142 runs and 11 lifts").evaluate(
            "(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 40)"
        )
        self.shot(page, "next-list")
        page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
        self.shot(page, "next-end")
        page.get_by_role("button", name="Green Valley").first.click()
        expect(page.locator("[aria-live=polite]:not([data-news])")).to_contain_text(
            "4-seat chairlift"
        )
        self.shot(page, "next-lift")
        page.get_by_role("button", name="Snorting Elk").first.click()
        expect(page.locator("[aria-live=polite]:not([data-news])")).to_contain_text("drops")
        self.shot(page, "next-run")
        self.clean()

    def test_2b_the_list_of_resorts(self):
        page = self.open()
        self.day(page, SNOWY)
        section = page.get_by_role("region", name="All resorts")
        rows = section.get_by_role("listitem").get_by_role("button")
        resorts = json.loads(self.file.read_text())["resorts"]
        expect(rows).to_have_count(len(resorts))
        expect(rows.first).to_contain_text("Crystal Mountain")
        expect(rows.first).to_contain_text("Pick")
        expect(rows.first.locator("[data-pick]")).to_be_visible()
        # The columns say what they are, and each row says it again for a screen reader.
        for words in ("of drive", "inches of new snow"):
            expect(rows.first).to_contain_text(words)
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

    def test_2c2_the_sentence_is_the_filter(self):
        page = self.open()
        self.day(page, SNOWY)
        ask = page.locator("[data-ask]")
        expect(ask).to_contain_text("The most new snow within")
        ask.get_by_label("Longest drive").select_option(label="4 hours")
        ask.get_by_label("Driving from").select_option("Yakima")
        expect(ask.get_by_label("Driving from")).to_have_value("Yakima")
        expect(page.get_by_role("region", name="Your drive")).to_contain_text("From Yakima")
        kept = json.loads(page.evaluate("localStorage.getItem('ski.starts')"))
        self.assertEqual([(s["name"], s["limit_min"]) for s in kept], [("Yakima", 240)])
        self.clean(["CONTEXT_LOST"])

    def test_2f_snow_against_drive(self):
        page = self.open()
        self.day(page, SNOWY)
        part = page.get_by_role("region", name="All resorts")
        part.get_by_role("button", name="Compare").click()
        chart = part.get_by_role("slider", name="Resorts by drive time")
        expect(chart).to_have_attribute("aria-valuetext", re.compile("Crystal Mountain, .* inches"))
        self.assertGreater(part.locator("[data-dot]").count(), 10)
        part.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 60)")
        self.shot(page, "next-compare")
        chart.focus()
        page.keyboard.press("Home")
        first = chart.get_attribute("aria-valuetext")
        page.keyboard.press("ArrowRight")
        self.assertNotEqual(chart.get_attribute("aria-valuetext"), first)
        # A tap on a dot shows the numbers of its resort, or of one on top of it.
        dot = part.locator("[data-dot='white-pass']").bounding_box()
        x, y = dot["x"] + dot["width"] / 2, dot["y"] + dot["height"] / 2
        for _ in range(4):
            page.touchscreen.tap(x, y)
            if "White Pass" in chart.get_attribute("aria-valuetext"):
                break
        expect(part.get_by_role("button", name=re.compile("White Pass.*Open"))).to_be_visible()
        self.shot(page, "next-chosen")
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        wide = page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(wide, 390, "the page scrolls to the side")
        part.get_by_role("button", name=re.compile("White Pass.*Open")).click()
        expect(page.get_by_role("heading", level=1)).to_have_text("White Pass")
        # From the chart to what stands behind the resort, and back to the pick.
        why = page.get_by_role("region", name="Why White Pass")
        why.get_by_role("button", name="of new snow by 7 AM").click()
        expect(why.get_by_text("Middle", exact=False).first).to_be_visible()
        why.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 60)")
        self.shot(page, "next-both")
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        page.go_back()
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        self.details(page)
        expect(page.get_by_role("region", name="Why Crystal Mountain")).to_be_visible()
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
        # The avalanche part is off, so nothing of it is here.
        expect(part.get_by_text(re.compile("avalanche|No call", re.I))).to_have_count(0)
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
        expect(page.get_by_role("button", name="Compare")).to_have_count(0)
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

    def test_3b_each_tap_gives_more(self):
        """From the pick to a reason, to its numbers, to the source of each number."""
        page = self.open(query="?detail=flat")
        self.day(page, SNOWY)
        why = page.get_by_role("region", name="Why Crystal Mountain")
        expect(why).to_have_count(0)
        self.details(page)
        votes = why.get_by_role("button", name="forecasts put it near their best")
        expect(votes).to_have_attribute("aria-expanded", "false")
        votes.click()
        expect(why.get_by_text("A full dot backs this resort.")).to_be_visible()
        top = "e => e.scrollIntoView({block: 'start'})"
        why.evaluate(top)
        self.shot(page, "next-why")
        self.assertEqual(why.get_by_text("Model run", exact=True).count(), 0)
        why.get_by_role("button", name="Source", exact=True).click()
        expect(why.get_by_text("Model run", exact=True).first).to_be_visible()
        links = why.get_by_role("link").evaluate_all("all => all.map(a => a.href)")
        self.assertTrue(links and all(u.startswith("https://") for u in links), links)
        votes.evaluate(top)
        self.shot(page, "next-source")
        votes.click()
        why.get_by_role("button", name="of new snow by 7 AM").click()
        why.get_by_role("button", name="What would change it").click()
        expect(why.get_by_text("As forecast").first).to_be_visible()
        expect(why.get_by_text("not known", exact=True)).to_have_count(0)
        why.evaluate(top)
        self.shot(page, "next-change")
        for button in why.get_by_role("button").all():
            self.assertGreaterEqual(button.bounding_box()["height"], 44)
        self.clean()

    def test_3c2_no_list_yet_is_not_an_empty_list(self):
        """The side says that there are no places only after an answer that says so."""
        sample = json.loads(PLACES.read_text())
        sample["run_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        held, answers = [], []

        def places(route):
            if answers:
                route.fulfill(json=sample)
            else:
                held.append(route)

        page = self.open(
            query="?detail=flat", before=lambda p: p.route("**/api/places", places)
        )
        self.other_side(page)
        empty = page.get_by_text("no backcountry places yet")
        expect(page.get_by_role("status", name="Loading")).to_be_visible()
        expect(empty).to_have_count(0)
        for route in held:
            route.fulfill(status=500, body="")
        expect(page.get_by_text("We could not load the backcountry places.")).to_be_visible()
        expect(page.get_by_role("heading", level=1)).to_have_text("No answer")
        expect(empty).to_have_count(0)
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        self.shot(page, "next-places-failed")
        answers.append(True)
        page.get_by_role("button", name="Try again").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Backcountry weather")
        self.clean(["500"])

    # Each text on the band against what is painted below it, in real colors.
    CONTRAST = """() => {
      const canvas = Object.assign(document.createElement('canvas'), { width: 1, height: 1 });
      const pen = canvas.getContext('2d', { willReadFrequently: true });
      const light = (layers) => {
        pen.clearRect(0, 0, 1, 1);
        for (const color of layers) { pen.fillStyle = color; pen.fillRect(0, 0, 1, 1); }
        const [r, g, b] = [...pen.getImageData(0, 0, 1, 1).data].map((v) =>
          v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const band = document.querySelector('[data-side]');
      const found = [];
      for (const e of band.querySelectorAll('*')) {
        const hasText = [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
        const box = e.getBoundingClientRect();
        if (!hasText || e.closest('select') || box.width < 2 || !e.checkVisibility()) continue;
        const layers = [];
        for (let at = e; at; at = at === band ? null : at.parentElement)
          layers.unshift(getComputedStyle(at).backgroundColor);
        const [low, high] = [light(layers), light([...layers, getComputedStyle(e).color])]
          .sort((a, b) => a - b);
        found.push([e.textContent.trim(), Math.round((high + 0.05) / (low + 0.05) * 100) / 100]);
      }
      return found;
    }"""

    def test_3c3_the_text_on_the_band_has_contrast(self):
        self.at = self.invented[0]
        page = self.open(size=DESK, query="?detail=flat")
        for side in ("resorts", "backcountry"):
            if side == "backcountry":
                self.other_side(page)
            expect(page.locator(f"[data-side={side}] [role=radio]").first).to_be_visible()
            other = page.locator("[data-side] nav button:not([aria-current])")
            day = page.locator("[data-side] [role=radio][data-state=off]").first
            for under in (None, other, day):
                if under:
                    under.hover()
                    page.wait_for_timeout(400)
                found = page.evaluate(self.CONTRAST)
                self.assertGreater(len(found), 7, "the check finds no text")
                self.assertEqual([f for f in found if f[1] < 4.5], [], side)

    def test_3c_the_backcountry_places(self):
        """Weather only, in the order of the list. With no list the side says so."""
        page = self.open(query="?detail=flat")
        self.day(page, SNOWY)
        switch = page.get_by_role("navigation", name="Resorts or backcountry")
        expect(switch.locator("[aria-current]")).to_have_text("Resorts")
        expect(page.get_by_role("region", name="All resorts")).to_be_visible()
        self.other_side(page)
        expect(page.get_by_role("heading", level=1)).to_have_text("Nothing here yet")
        expect(switch.locator("[aria-current]")).to_have_text("Backcountry")
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        self.shot(page, "next-nothing")
        switch.get_by_role("button", name="Resorts").click()
        expect(page.get_by_role("region", name="All resorts")).to_be_visible()
        self.clean()
        sample = json.loads(PLACES.read_text())
        sample["run_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        file = self.file.with_name("places.json")
        self.addCleanup(file.unlink)
        file.write_text(json.dumps(sample))
        page = self.open(query="?detail=flat")
        self.other_side(page)
        expect(page.get_by_role("heading", level=1)).to_have_text("Backcountry weather")
        expect(page.get_by_text(sample["call"])).to_be_visible()
        cards = page.get_by_role("article")
        names = [p["name"] for p in sample["places"]]
        self.assertEqual(cards.evaluate_all("a => a.map(e => e.ariaLabel)"), names)
        for place in sample["places"]:
            card = page.get_by_role("article", name=place["name"])
            expect(card.get_by_text(place["avalanche_text"], exact=True)).to_be_visible()
            if center := place["avalanche_center"]:
                link = card.get_by_role("link", name=center["name"])
                expect(link).to_have_attribute("href", center["url"])
        self.shot(page, "next-places")
        card = page.get_by_role("article", name="Mount St. Helens")
        route = card.get_by_role("button", name=re.compile("drive,")).first
        route.click()
        expect(card.get_by_text("Hazards that the sources name")).to_be_visible()
        card.get_by_role("button", name=re.compile("^Sources: .* confidence$")).click()
        card.evaluate("e => e.scrollIntoView({block: 'start'})")
        self.shot(page, "next-route")
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        wide = page.evaluate("document.documentElement.scrollWidth")
        self.assertLessEqual(wide, 390, "the page scrolls to the side")
        page.go_back()
        expect(page.get_by_role("region", name="All resorts")).to_be_visible()
        self.clean()

    def test_3d_each_published_rating_has_its_credit(self):
        """Made up: no center, no zone and no rating here exists."""

        def credit(rating):
            line = f"Source: Example Avalanche Center. Published rating: {rating}. Issued 6:00 PM."
            return {
                "center": "Example Avalanche Center",
                "rating": rating,
                "url": "https://example.org/forecast",
                "line": line,
            } | term()

        def sentence(text, credit):
            url = "https://example.org/forecast"
            source = {"name": "Example Avalanche Center", "place": "p-1", "url": url}
            kind = {"kind": "published_danger", "conflict": False}
            return kind | {"text": text, "sources": [source], "credit": credit}

        listed = True

        def made_up(route):
            data = route.fetch().json()
            row = {"places": [], "band": "above_treeline"}
            for day in data["days"]:
                day["summary"]["good_until"] = "2099-01-01T00:00:00Z"
                day["summary"]["items"] = [
                    sentence(
                        "Sentence one.", credit("Example rating Low C") | {"ours": "It is ours."}
                    ),
                    sentence("Sentence two.", credit("Example rating Low D") | {"ours": ""}),
                    sentence("Sentence three.", None),
                ]
                if not listed:
                    day["summary"].pop("ratings_not_shown", None)
                    continue
                day["summary"]["ratings_not_shown"] = [
                    row | {"zone": "Example Zone 1", "credit": credit("Example rating Low A")},
                    row
                    | {
                        "zone": "Example Zone 2",
                        "band": "example_band",
                        "credit": credit("Example rating Low B"),
                    },
                    row | {"zone": "Example Zone 3", "credit": credit("X") | {"line": ""}},
                ]
            route.fulfill(json=data)

        page = self.open(query="?detail=flat", before=lambda p: p.route("**/api/results", made_up))
        self.day(page, SNOWY)
        part = page.get_by_role("region", name="Automatic summary")
        for rating in "ABC":
            line = part.get_by_text(credit(f"Example rating Low {rating}")["line"])
            expect(line).to_be_visible()
        links = part.get_by_role("link", name="Read the forecast of Example Avalanche Center")
        expect(links).to_have_count(3)
        expect(part.get_by_text("Sentence one.")).to_be_visible()
        expect(part.get_by_text("It is ours.")).to_be_visible()
        expect(part.get_by_text(re.compile("Sentence (two|three)|rating Low D"))).to_have_count(0)
        expect(part.get_by_text("Example Zone 1, above treeline: ")).to_be_visible()
        # A height that the page does not know is shown as it came.
        expect(part.get_by_text("Example Zone 2, example_band: ")).to_be_visible()
        expect(part.get_by_text("Example Zone 3")).to_have_count(0)
        expect(part.get_by_text("3 published ratings are not shown")).to_be_visible()
        part.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 60)")
        self.shot(page, "next-ratings")
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        self.clean()
        # A server that does not know the list yet.
        listed = False
        page = self.open(query="?detail=flat", before=lambda p: p.route("**/api/results", made_up))
        self.day(page, SNOWY)
        part = page.get_by_role("region", name="Automatic summary")
        expect(part.get_by_text("Sentence one.")).to_be_visible()
        expect(part.get_by_text(re.compile("Sentence (two|three)|rating Low D"))).to_have_count(0)
        expect(part.get_by_text("2 published ratings are not shown")).to_be_visible()
        self.clean()

    def with_ratings(
        self,
        change=lambda made: None,
        too_old=False,
        until=None,
        on=True,
        state="ok",
        script="",
        **options,
    ):
        """The page with the ratings of held_ratings() on one day."""
        made = held_ratings()
        self.assertEqual(
            [r["may_be_high"] for r in made["ratings_not_usable"]], [True] * 3 + [False]
        )
        fields = ("items", "ratings_not_shown", "ratings_not_usable", "after_good_until")
        made = {key: made[key] for key in (*fields, "places_not_shown")}
        for row in made["ratings_not_usable"]:
            if row["source"]:
                row["source"] |= term() | {"read_at": zulu(datetime.now(UTC) - timedelta(hours=1))}
        change(made)
        until = until or datetime.now(UTC) + timedelta(hours=9)

        self.on, self.down, self.reads = on, False, 0

        def results(route):
            self.reads += 1
            if self.down:
                return route.fulfill(status=503, json={})
            data = route.fetch().json()
            if not self.on:
                return route.fulfill(json=data)
            data["avalanche_state"] = state
            if state == "absent":
                del data["avalanche_state"]
            if too_old:
                data["run_at"] = zulu(datetime.now(UTC) - timedelta(hours=30))
            for day in data["days"]:
                if day["date"] == SNOWY:
                    self.sentence = day["summary"]["items"][0]["text"]
                    items = day["summary"]["items"] if made["items"] is None else made["items"]
                    if not items:
                        day["summary"]["more_conflicts"] = 0
                    day["summary"] |= made | {"items": items, "good_until": zulu(until)}
                elif too_old:
                    day["summary"] |= {"items": [], "good_until": None}
            route.fulfill(json=data)

        def places(route):
            data = json.loads(PLACES.read_text())
            two = data["places"][:2]
            for place, key, name in zip(two, "pq", ("Example Place 1", "Example Place 2")):
                center = {"name": "Example Avalanche Center", "url": LINK}
                text = "Read the official forecast of the Example Avalanche Center."
                place |= {"id": key, "name": name, "routes": [], "station": None}
                place |= {"avalanche_center": center, "avalanche_text": text}
            hours = 30 if too_old else 0
            run_at = zulu(datetime.now(UTC) - timedelta(hours=hours))
            # The server adds the limits of the age to the file.
            limits = {"old_after_hours": 12, "too_old_after_hours": 24}
            route.fulfill(json=data | limits | {"places": two, "run_at": run_at})

        def drives(route):
            asked = route.request.post_data_json
            empty = {"ends": {}, "drives": [], "closed_passes": [], "notice": []}
            route.fulfill(json=empty | {"date": asked["date"]})

        def before(page):
            page.clock.install()
            if script:
                page.add_init_script(script)
            page.route("**/api/results", results)
            page.route("**/api/places", places)
            page.route("**/api/place-drives", drives)

        page = self.open(query="?detail=flat", before=before, **options)
        if not too_old:
            self.day(page, SNOWY)
        return page, page.get_by_role("region", name="Automatic summary")

    def high(self, page):
        return page.get_by_role("region", name="Avalanche danger")

    def over(self, page):
        """The text for after good_until stands once, in the place of the possible High."""
        part = self.high(page)
        expect(part.get_by_text("The ratings here are out of date.")).to_be_visible()
        expect(page.get_by_text("The ratings here are out of date.")).to_have_count(1)
        links = part.get_by_role("link")
        expect(links.first).to_have_text("Official forecast: example.org/sample-forecast")
        self.assertEqual(links.count(), page.get_by_role("link", name="Official forecast:").count())
        for gone in (
            "No call for this day",
            "newer or higher",
            "Example Zone",
            "Sample Avalanche Center",
        ):
            expect(page.get_by_text(gone)).to_have_count(0)
        self.assertNotRegex(part.inner_text(), RATING_WORDS)

    def check_high(self, page, issued=2):
        """All of the two warnings is there and nothing of it twice, in sight at once."""
        part = self.high(page)
        expect(part).to_have_count(1)
        expect(part).to_have_accessible_name("Avalanche danger: read this first Tuesday, January 5")
        expect(part.get_by_text("The center has a newer or higher rating")).to_have_count(2)
        expect(page.get_by_text("newer or higher")).to_have_count(2)
        for text in (
            "Example Place 1, Example Zone 1, below treeline",
            "Example Place 1, Example Zone 1, near treeline",
            "Place not known, Example Zone 2, below treeline",
            "Terrain class not known",
        ):
            expect(part.get_by_text(text, exact=True)).to_be_visible()
        expect(part.get_by_text("No call for this day", exact=True)).to_have_count(2)
        expect(part.get_by_text("Source: Sample Avalanche Center. Issued")).to_have_count(issued)
        self.assertNotRegex(part.inner_text(), RATING_WORDS)
        self.assertEqual(page.evaluate("scrollY"), 0)
        warning = part.get_by_text("The center has a newer or higher rating").first.bounding_box()
        self.assertGreater(warning["y"], 0)
        self.assertLess(warning["y"] + warning["height"], page.viewport_size["height"])
        links = part.get_by_role("link", name="Read the official forecast")
        expect(links).to_have_count(2)
        for link in links.all():
            self.assertEqual(link.get_attribute("href"), LINK)
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")

    def headings(self, page):
        return page.get_by_role("heading").evaluate_all(
            "(all) => all.map((e) => e.tagName + ' ' + e.textContent)"
        )

    def test_3e_a_possible_high_is_above_the_pick(self):
        """It is all there is, and still the page shows it, with no word of a rating."""

        def only_high(made):
            made["ratings_not_usable"] = made["ratings_not_usable"][:3]

        for size, name in ((PHONE, "next-high"), (DESK, "desk-high")):
            with self.subTest(name):
                page, part = self.with_ratings(only_high, size=size)
                self.check_high(page)
                expect(part).to_have_count(0)
                pick = page.get_by_role("heading", level=1)
                high = self.high(page)
                box = high.bounding_box()
                self.assertLess(box["y"] + box["height"], pick.bounding_box()["y"])
                self.assertEqual(
                    self.headings(page)[:3],
                    [
                        "H2 Avalanche danger: read this first",
                        "H3 Not clear: a rating that we could not use",
                        "H1 Crystal Mountain",
                    ],
                )
                self.shot(page, name)
                # With the keys: from the days to the first link, the second, and the pick.
                links = high.get_by_role("link")
                links.first.focus()
                page.keyboard.press("Tab")
                expect(links.nth(1)).to_be_focused()
                page.keyboard.press("Tab")
                self.assertFalse(high.evaluate("(e) => e.contains(document.activeElement)"))
                self.assertTrue(
                    page.evaluate("document.querySelector('main').contains(document.activeElement)")
                )
                # A day with no such rating has nothing of it.
                self.day(page, DRY)
                expect(high).to_have_count(0)
                if size is DESK:
                    # The column of the desk scrolls by itself. The warning is still in sight.
                    page.get_by_role("main").evaluate("(e) => e.scrollTo(0, 900)")
                    self.day(page, SNOWY)
                    self.check_high(page)
                self.clean()

    def test_3f_the_other_ratings_and_their_end(self):
        """After good_until nothing of before stays, also in a page that stays open."""

        def all_of_them(made):
            made["items"] = None  # the sentences of the weather stay
            # A place that has no zone and no band, only a reason.
            bare = {
                "zone": None,
                "band": None,
                "reasons": [{"code": "x", "text": "Example reason"}],
            }
            made["ratings_not_usable"].append(made["ratings_not_usable"][3] | bare)
            made["after_good_until"]["official_forecasts"].append("https://example.org/forecast")
            made["ratings_not_shown"] = [
                published("Example rating Low A", "Example Zone 4") | {"conflict": True},
                published("Example rating Low B", "Example Zone 5"),
            ]

        until = datetime.now(UTC) + timedelta(hours=2)
        page, part = self.with_ratings(all_of_them, until=until)
        tops = [
            page.get_by_text(text).first.bounding_box()["y"]
            for text in (
                "The center has a newer or higher rating",
                "Example Place 2, Example Zone 3, below treeline",
                "Example Zone 4, near treeline, Example Place 2: ",
            )
        ]
        sentence = part.get_by_text(self.sentence, exact=True)
        self.assertEqual(tops, sorted(tops))
        self.assertLess(tops[0], sentence.bounding_box()["y"])
        # Those that may be High are at the top, and not here again.
        expect(self.high(page).get_by_text("newer or higher")).to_have_count(2)
        expect(page.get_by_text("newer or higher")).to_have_count(2)
        expect(part.get_by_text("newer or higher")).to_have_count(0)
        expect(part.get_by_text("Avalanche ratings that we cannot show")).to_be_visible()
        expect(part.get_by_text("Example Place 2", exact=True)).to_be_visible()
        expect(part.get_by_text("Example reason", exact=True)).to_be_visible()
        expect(part.get_by_text("Sources differ")).not_to_have_count(0)
        for rating in "AB":
            line = published(f"Example rating Low {rating}", "")["credit"]["line"]
            expect(part.get_by_text(line)).to_be_visible()
        links = part.get_by_role("link", name="Read the forecast of Example Avalanche Center")
        expect(links).to_have_count(2)
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        part.get_by_text("Avalanche ratings that we cannot show").evaluate(
            "(e) => scrollBy(0, e.getBoundingClientRect().top - 60)"
        )
        self.shot(page, "next-held")
        # The device sleeps for longer than the summary may show.
        page.clock.fast_forward("03:00:00")
        self.over(page)
        expect(part).to_have_count(0)
        for gone in (self.sentence, "Example rating"):
            expect(page.get_by_text(gone)).to_have_count(0)
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "next-after")
        self.clean()

    def test_3g_the_end_with_other_data(self):
        def none(made):
            made["after_good_until"] = None

        until = datetime.now(UTC) + timedelta(hours=2)
        page, part = self.with_ratings(none, until=until)
        expect(self.high(page)).to_be_visible()
        left = (until - datetime.now(UTC)).total_seconds()
        page.clock.fast_forward(int(left - 10) * 1000)
        expect(self.high(page)).to_be_visible()
        # The end comes while somebody looks at the page.
        expect(self.high(page)).to_have_count(0, timeout=50_000)
        expect(part).to_have_count(0)
        self.clean()

        def no_high(made):
            made["ratings_not_usable"] = made["ratings_not_usable"][3:]

        page, part = self.with_ratings(no_high, until=until)
        expect(part.get_by_text("No call for this day")).to_be_visible()
        expect(self.high(page)).to_have_count(0)
        self.open_a_resort(page)
        expect(part.get_by_text("No call for this day")).to_be_visible()
        page.clock.fast_forward("03:00:00")
        # No possible High, so the text stands in the summary.
        expect(part.get_by_text("The ratings here are out of date.")).to_be_visible()
        expect(self.high(page)).to_have_count(0)
        self.clean()

    def test_3h_old_weather_does_not_hide_a_rating(self):
        page, _ = self.with_ratings(too_old=True)
        title = page.get_by_role("heading", level=1)
        expect(title).to_have_text("The forecasts are too old")
        self.check_high(page)
        self.assertLess(self.high(page).bounding_box()["y"], title.bounding_box()["y"])
        part = page.get_by_role("region", name="Automatic summary, Tuesday, January 5")
        expect(part.get_by_text("Example Place 2, Example Zone 3, below treeline")).to_be_visible()
        expect(page.get_by_role("region", name="Automatic summary")).to_have_count(1)
        self.shot(page, "next-too-old")
        # The backcountry screen has no day to choose then, so it has each day.
        page.goto(self.at + "/next/?detail=flat#places")
        expect(title).to_have_text("Backcountry weather")
        expect(page.get_by_text("The forecasts are too old")).to_be_visible()
        self.check_high(page)
        self.clean()

    def test_3i_a_possible_high_on_the_backcountry_screen(self):
        until = datetime.now(UTC) + timedelta(hours=2)
        for size, name in ((PHONE, "next-places-high"), (DESK, "desk-places-high")):
            with self.subTest(name):
                page, _ = self.with_ratings(size=size, until=until)
                self.day(page, DRY)
                self.other_side(page)
                title = page.get_by_role("heading", level=1)
                expect(title).to_have_text("Backcountry weather")
                expect(title).to_be_focused()
                expect(page.get_by_role("article")).to_have_count(2)
                expect(self.high(page)).to_have_count(0)
                day = page.get_by_role("radio", name="Tuesday, January 5")
                day.scroll_into_view_if_needed()
                day.click()
                # The warning comes in above the days, in sight, and the focus stays.
                self.check_high(page)
                expect(day).to_be_focused()
                order = self.headings(page)
                self.assertEqual(
                    order[:4],
                    [
                        "H1 Backcountry weather",
                        "H2 Avalanche danger: read this first",
                        "H3 Not clear: a rating that we could not use",
                        "H2 Avalanche ratings, Tuesday, January 5",
                    ],
                )
                box = self.high(page).bounding_box()
                card = page.get_by_role("article").first.bounding_box()
                self.assertLess(box["y"] + box["height"], card["y"])
                self.shot(page, name)
                page.clock.fast_forward("03:00:00")
                self.over(page)
                if size is PHONE:
                    self.shot(page, "next-places-after")
                self.clean()

    def test_3j_a_new_warning_does_not_move_the_focus(self):
        """The part is off at first, and nothing of it is on the two screens."""
        for places in (False, True):
            with self.subTest(places=places):
                page, _ = self.with_ratings(on=False)
                if places:
                    self.other_side(page)
                    page.get_by_role("radio", name="Tuesday, January 5").click()
                    held = page.get_by_role("button", name="Resorts", exact=True)
                else:
                    held = page.get_by_role("slider", name="My drive limit")
                expect(held).to_be_visible()
                expect(self.high(page)).to_have_count(0)
                words = re.compile("No call for this day|out of date|Avalanche ratings", re.I)
                expect(page.get_by_text(words)).to_have_count(0)
                held.focus()
                expect(held).to_be_focused()
                held.evaluate("(e) => { window.held = e; }")
                self.on = True
                # The page stays in sight, and its own clock reads again.
                page.clock.fast_forward("00:11:00")
                expect(self.high(page)).to_be_visible()
                spoken = page.locator("[aria-live=polite][data-news]")
                expect(spoken).to_have_text("Avalanche warning at the top of this page")
                expect(held).to_be_focused()
                self.assertTrue(page.evaluate("document.activeElement === window.held"))
                self.clean()

    def test_3j2_a_new_place_in_a_box_is_announced(self):
        """The box is there from the start. A place more is news, and the same answer is not."""

        def one_place(made):
            self.made = made
            rows = made["ratings_not_usable"]
            made["ratings_not_usable"] = [r for r in rows if r["zone"] == "Example Zone 1"][:1]

        for places in (False, True):
            with self.subTest(places=places):
                page, _ = self.with_ratings(one_place)
                held = page.get_by_role("slider", name="My drive limit")
                if places:
                    self.other_side(page)
                    page.get_by_role("radio", name="Tuesday, January 5").click()
                    held = page.get_by_role("button", name="Resorts", exact=True)
                high = self.high(page)
                box = high.get_by_text("newer or higher rating")
                expect(box).to_have_count(1)
                expect(high.get_by_text("Example Place 1, Example Zone 1")).to_have_count(1)
                expect(high.get_by_text("Example Place 2")).to_have_count(0)
                held.focus()
                # A screen reader speaks when a new element comes in, so mark the one of now.
                page.wait_for_timeout(300)
                spoken = page.locator("[aria-live=polite][data-news]")
                spoken.evaluate("(e) => [...e.children].forEach((x) => { x.dataset.old = '1'; })")
                news = spoken.locator("span:not([data-old])")
                reads = self.reads
                page.clock.fast_forward("00:11:00")
                page.wait_for_timeout(1200)
                self.assertGreater(self.reads, reads)
                expect(news).to_have_count(0)
                (row,) = self.made["ratings_not_usable"]
                self.made["ratings_not_usable"] = [row, row | {"places": ["q"]}]
                page.clock.fast_forward("00:11:00")
                expect(high.get_by_text("Example Place 2, Example Zone 1")).to_be_visible()
                expect(box).to_have_count(1)
                expect(news).to_have_text("Avalanche warning at the top of this page")
                expect(held).to_be_focused()
                self.clean()

    def open_a_resort(self, page):
        section = page.get_by_role("region", name="All resorts")
        section.get_by_role("listitem").get_by_role("button").nth(1).click()
        expect(page.get_by_role("button", name="Back to the pick")).to_be_visible()
        # The page moves up to the map.
        page.wait_for_timeout(1500)

    def test_3k_an_open_resort_does_not_hide_a_rating(self):
        """Only the weather of the summary gives way to the resort."""

        def counts(made):
            made["items"] = None  # the sentences of the weather
            made["ratings_not_shown"] = [published("Example rating Low A", "Example Zone 4")]

        line = published("Example rating Low A", "")["credit"]["line"]
        until = datetime.now(UTC) + timedelta(hours=2)
        for size, name in ((PHONE, "next-high-opened"), (DESK, "desk-high-opened")):
            with self.subTest(name):
                page, part = self.with_ratings(counts, size=size, until=until)
                expect(page.get_by_text(self.sentence, exact=True)).to_be_visible()
                self.open_a_resort(page)
                title = page.get_by_role("heading", level=1)
                expect(title).not_to_have_text("Crystal Mountain")
                expect(title).to_be_focused()
                self.check_high(page)
                self.assertLess(self.high(page).bounding_box()["y"], title.bounding_box()["y"])
                expect(part.get_by_text(line)).to_be_visible()
                expect(part.get_by_text("Avalanche ratings that we cannot show")).to_be_visible()
                expect(page.get_by_text(self.sentence, exact=True)).to_have_count(0)
                self.shot(page, name)
                page.clock.fast_forward("03:00:00")
                self.over(page)
                expect(part).to_have_count(0)
                expect(title).to_be_focused()
                self.clean()

    def test_3l_a_source_with_a_missing_time(self):
        other = "https://example.org/another-page"

        def no_time(made):
            made["ratings_not_usable"] = made["ratings_not_usable"][:3]
            row = next(r for r in made["ratings_not_usable"] if r["zone"] == "Example Zone 2")
            row["source"] = row["source"] | {"issued_at": None, "url": other}

        page, _ = self.with_ratings(no_time)
        self.check_high(page, issued=1)
        part = self.high(page)
        source = part.get_by_text("Source: Sample Avalanche Center. Issue time not known. Valid ")
        expect(source).to_have_count(1)
        self.assertEqual(source.inner_text().count("not known"), 1)
        link = part.get_by_role("link", name="Read the source")
        expect(link).to_have_count(1)
        expect(link).to_have_attribute("href", other)
        source.evaluate("(e) => scrollBy(0, e.getBoundingClientRect().top - 420)")
        self.shot(page, "next-high-source")
        self.clean()

    def test_3m_a_line_with_no_source_is_counted(self):
        def no_source(made):
            source = {"name": "Example", "place": "p", "url": "http://example.org/"}
            item = {"kind": "missing", "conflict": False, "credit": None, "places": []}
            made["items"] = [item | {"text": "Example line one.", "sources": [source]}]
            made |= {"ratings_not_shown": [], "ratings_not_usable": [], "after_good_until": None}

        page, part = self.with_ratings(no_source)
        # It is all there is, and the page still says it, once.
        text = "1 line is not shown, because its source is missing."
        expect(part.get_by_text(text, exact=True)).to_be_visible()
        expect(page.get_by_text("is not shown, because")).to_have_count(1)
        expect(page.get_by_text("Example line")).to_have_count(0)
        self.open_a_resort(page)
        expect(part).to_have_count(0)
        self.clean()

    def one_published(self, made):
        """A sentence of the server about a made-up High, and one in the list."""
        text = "Example Avalanche Center published High for Example Place 2."
        url = "https://example.org/forecast"
        credit = published("High", "")["credit"] | {"ours": "This sentence is ours."}
        source = {"name": "Example Avalanche Center", "place": "q", "url": url}
        item = {"kind": "published_danger", "conflict": False, "places": ["q"]}
        made["items"] = [item | {"text": text, "sources": [source], "credit": credit}]
        made["ratings_not_shown"] = [
            published("Extreme", "Example Zone 5"),
            published("Example rating Low A", "Example Zone 6"),
        ]
        made["ratings_not_usable"] = made["ratings_not_usable"][:1]

    def test_3n_a_published_high_is_at_the_top_of_both_screens(self):
        for size, kind in ((PHONE, "next"), (DESK, "desk")):
            with self.subTest(kind):
                page, part = self.with_ratings(self.one_published, size=size)
                for screen in ("published", "places-published"):
                    if screen == "places-published":
                        self.other_side(page)
                        expect(self.high(page)).to_have_count(0)
                        day = page.get_by_role("radio", name="Tuesday, January 5")
                        day.scroll_into_view_if_needed()
                        day.click()
                    high = self.high(page)
                    expect(high).to_have_count(1)
                    # The two kinds have their own heads, and the published ones are first.
                    heads = high.get_by_role("heading", level=3)
                    expect(heads).to_have_text(
                        [
                            "Published by the avalanche center",
                            "Not clear: a rating that we could not use",
                        ]
                    )
                    cards = high.locator("ul:not(ul ul) > li")
                    expect(cards).to_have_count(3)
                    expect(cards.nth(0)).to_contain_text("Published rating: Extreme")
                    expect(cards.nth(0)).to_contain_text("Example Zone 5, near treeline")
                    expect(cards.nth(1)).to_contain_text("Published rating: High")
                    expect(cards.nth(1)).to_contain_text("published High for Example Place 2.")
                    expect(cards.nth(1)).to_contain_text("This sentence is ours.")
                    expect(cards.nth(2)).to_contain_text("newer or higher rating")
                    self.assertNotRegex(cards.nth(2).inner_text(), RATING_WORDS)
                    for card in (0, 1):
                        credit = cards.nth(card).get_by_text("Source: Example Avalanche Center.")
                        expect(credit).to_be_visible()
                        link = cards.nth(card).get_by_role("link")
                        expect(link).to_have_attribute("href", "https://example.org/forecast")
                    self.assertEqual(page.evaluate("scrollY"), 0)
                    first = cards.nth(0).get_by_text("Published rating").first.bounding_box()
                    self.assertLess(first["y"] + first["height"], page.viewport_size["height"])
                    if screen == "published":
                        pick = page.get_by_role("heading", level=1).bounding_box()
                        box = high.bounding_box()
                        self.assertLess(box["y"] + box["height"], pick["y"])
                        # Not a second time in the summary, which keeps the other rating.
                        expect(page.get_by_text("Published rating: High")).to_have_count(2)
                        expect(part.get_by_text("Example rating Low A").first).to_be_visible()
                        expect(part.get_by_text(re.compile("High|Extreme"))).to_have_count(0)
                    else:
                        card = page.get_by_role("article").first.bounding_box()
                        box = high.bounding_box()
                        self.assertLess(box["y"] + box["height"], card["y"])
                        # The rating below High is there too, under the warnings.
                        rest = page.get_by_role("region", name="Avalanche ratings")
                        line = published("Example rating Low A", "")["credit"]["line"]
                        expect(rest.get_by_text(line)).to_be_visible()
                        expect(rest.get_by_text(re.compile("High|Extreme"))).to_have_count(0)
                        self.assertLess(box["y"] + box["height"], rest.bounding_box()["y"])
                    self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                    self.shot(page, f"{kind}-{screen}")
                page.clock.fast_forward("10:00:00")
                self.over(page)
                self.clean()

    def server_data(
        self,
        answer,
        now=make.NOW,
        change=lambda data: None,
        places="pq",
        ground=None,
        **faults,
    ):
        """What the code of the server makes at this time from made-up ratings: "answer"
        gives the levels of a day, and "ground" has the places with a terrain class. The
        first day of the sample stays the same."""
        ground = places if ground is None else ground
        moved = preview.moved(EXAMPLE.read_text(), make.NOW) | {"run_at": zulu(now)}
        ratings = summary.Ratings(
            make.ON,
            lambda day, at: rules(answer(day), day, at, places=places, ground=ground),
            NAMES | {key: "Place " + key.upper() for key in places},
            CENTERS,
        )
        with mock.patch.multiple(summary, **faults) if faults else contextlib.nullcontext():
            data = api.Answer(moved, ratings).get(now)
        # A test sends one answer more than once. SERVER_TIME gives each one its own time.
        del data["server_time"]
        change(data)
        return data

    def server_answer(
        self,
        answer,
        change=lambda data: None,
        size=PHONE,
        now=make.NOW,
        results=None,
        places="pq",
        ground=None,
        **faults,
    ):
        """The page with such an answer. The clock of the browser is that of the sample."""
        data = self.server_data(answer, now, change, places, ground, **faults)
        dates = [d["date"] for d in data["days"]]
        listed = json.loads(PLACES.read_text())
        listed |= {"old_after_hours": 12, "too_old_after_hours": 24, "run_at": zulu(now)}
        listed["places"] = [json.loads(json.dumps(listed["places"][0])) for _ in places]
        for place, key in zip(listed["places"], places):
            place |= {"id": key, "name": "Example Place " + key.upper(), "routes": []}
            place |= {"station": None, "avalanche_center": {"name": "Example Center", "url": LINK}}
            for day, text in zip(place["days"], dates):
                day["date"] = text

        def before(page):
            page.clock.install(time=now)
            page.route("**/api/results", results or (lambda route: route.fulfill(json=data)))
            page.route("**/api/places", lambda route: route.fulfill(json=listed))

        page = self.open(query="?detail=flat", before=before, size=size, starts=[])
        page.get_by_role("radio").first.wait_for()
        return page, data

    def test_3o_a_rating_has_its_own_start_and_end(self):
        def at(hours):
            return zulu(make.NOW + timedelta(hours=hours))

        def terms(data):
            ends, starts = published("High", "Example Zone 5"), published("High", "Example Zone 6")
            low = published("Example rating Low A", "Example Zone 7")
            night, below = (
                published("High", "Example Zone 9"),
                published("Moderate", "Example Zone 8"),
            )
            # 10 AM is in the ski hours of the shown day, and 6 PM is after them.
            for row, begin, end in (
                (ends, -2, 0.5),
                (low, -2, 0.5),
                (starts, 14, 38),
                (below, 14, 38),
                (night, 22, 46),
            ):
                row["credit"] |= {"valid_from": at(begin), "valid_to": at(end)}
            data["avalanche_state"] = "ok"
            data["days"][0]["summary"] |= {
                "good_until": at(23),
                "items": [],
                "ratings_not_usable": [],
                "ratings_not_shown": [ends, starts, night, low, below],
            }

        page, _ = self.server_answer(lambda day: [], terms)
        part = page.get_by_role("region", name="Automatic summary")
        high = self.high(page)
        starts = high.get_by_text("An avalanche rating is not shown now. Its valid time starts")
        ended = high.get_by_text("An avalanche rating is not shown now. Its valid time ended")
        expect(high.get_by_text("Example Zone 5, near treeline")).to_be_visible()
        # The High from 10 AM on is there the evening before, and one below High is not.
        expect(high.get_by_text("Example Zone 6, near treeline")).to_be_visible()
        expect(page.get_by_text(re.compile("Example Zone [89]"))).to_have_count(0)
        expect(starts).to_be_visible()
        expect(ended).to_have_count(0)
        expect(part.get_by_text("Its valid time starts")).to_be_visible()
        expect(part.get_by_text("Example rating Low A").first).to_be_visible()
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        self.shot(page, "next-term")
        # The answer stays the same: the page looks at the times by itself.
        page.clock.fast_forward("00:31:00")
        expect(page.get_by_text("Example Zone 5")).to_have_count(0)
        expect(ended).to_be_visible()
        expect(starts).to_be_visible()
        expect(page.get_by_text("Example rating Low A")).to_have_count(0)
        expect(part.get_by_text("Its valid time ended")).to_be_visible()
        expect(high.get_by_text("Example Zone 6, near treeline")).to_be_visible()
        page.clock.fast_forward("13:30:00")
        expect(part.get_by_text("Example Zone 8, near treeline")).to_be_visible()
        expect(starts).to_be_visible()
        page.clock.fast_forward("08:00:00")
        expect(high.get_by_text("Example Zone 9, near treeline")).to_be_visible()
        expect(starts).to_have_count(0)
        self.clean()

    def each_day(self, page, data, count=3):
        """Each of the first days on the main page, and then on the backcountry screen."""
        for places in (False, True):
            if places:
                self.other_side(page)
                expect(page.get_by_role("article")).to_have_count(2)
            for k in range(count):
                page.get_by_role("radio").nth(k).click()
                yield places, k, data["days"][k]["summary"]

    def test_3u_an_answer_of_the_server(self):
        """A published High on one day, a possible one on the next, and then none."""
        later = {
            "valid_from": make.NOW + 20 * HOUR,
            "valid_to": make.NOW + 44 * HOUR,
        }
        old = {
            "issued": make.NOW - 8 * HOUR,
            "read_at": make.NOW - 7 * HOUR,
        }
        levels = {
            make.DAY: [make.level("zone-p", 4)],
            NEXT: [make.level("zone-p", 4, **later, **old)],
        }

        def listed(data):
            """The same rating in the other place where the server can put it."""
            made = data["days"][0]["summary"]
            (item,) = [i for i in made["items"] if i["kind"] == "published_danger"]
            made["items"].remove(item)
            row = {"places": ["p"], "zone": "zone-p", "band": "below_treeline"}
            made["ratings_not_shown"] = [row | {"conflict": False, "credit": item["credit"]}]

        def third_fails(day):
            if day == NEXT + timedelta(days=1):
                raise ValueError
            return levels.get(day, [])

        box = "The avalanche information could not be loaded"
        cases = (
            ("ok", lambda day: levels.get(day, []), lambda data: None),
            ("ok", lambda day: levels.get(day, []), listed),
            ("missing", third_fails, lambda data: None),
        )
        for size in (PHONE, DESK):
            for word, answer, change in cases:
                with self.subTest(size=size["viewport"], state=word, change=change.__name__):
                    page, data = self.server_answer(answer, change, size=size)
                    self.assertEqual(data["avalanche_state"], word)
                    high = self.high(page)
                    published_high = high.get_by_text("Published rating: High", exact=True)
                    possible = high.get_by_text("Not clear: a rating that we could not use")
                    for places, k, made in self.each_day(page, data):
                        # The box is there on each day, and the ratings that came with it.
                        expect(page.get_by_role("region", name=box)).to_have_count(
                            int(word == "missing")
                        )
                        expect(high).to_have_count(int(k < 2))
                        expect(published_high).to_have_count(int(k == 0))
                        if k == 1:
                            expect(possible).to_be_visible()
                            expect(high.get_by_text("Example Place P, zone-p")).to_be_visible()
                            expect(high.get_by_text("not shown now")).to_have_count(0)
                            self.assertNotRegex(high.inner_text(), RATING_WORDS)
                        rest = [
                            r for r in made.get("ratings_not_usable", []) if not r["may_be_high"]
                        ]
                        if k == 2 and word == "ok":
                            # Another call than "No call for this day", as the server sent it.
                            self.assertTrue(rest)
                            self.assertNotEqual(rest[0]["call"], "No call for this day")
                        name = "Avalanche ratings" if places else "Automatic summary"
                        part = page.get_by_role("region", name=name)
                        for row in rest:
                            expect(part.get_by_text(row["call"], exact=True).first).to_be_visible()
                    self.clean()

    def test_3w_a_high_that_starts_during_the_ski_day(self):
        """The evening before and at 8 AM, for a start at 7:01 AM, 10 AM and 4 PM."""
        for size, hours in ((PHONE, 11 + 1 / 60), (PHONE, 14), (PHONE, 20), (DESK, 14)):
            for later in (0, 12):
                with self.subTest(size=size["viewport"], start=hours, later=later):
                    now = make.NOW + later * HOUR
                    read = {"issued": now - 2 * HOUR, "read_at": now - HOUR}
                    begin = make.NOW + timedelta(hours=hours)
                    times = {"valid_from": begin, "valid_to": begin + 24 * HOUR}
                    levels = {
                        make.DAY: [
                            make.level("zone-p", 4, **times, **read),
                            make.level("zone-q", 3, valid_to=make.NOW + 30 * HOUR, **read),
                        ]
                    }
                    page, data = self.server_answer(
                        lambda day, levels=levels: levels.get(day, []), size=size, now=now
                    )
                    self.assertEqual(data["avalanche_state"], "ok")
                    high = self.high(page)
                    for places, _, _ in self.each_day(page, data, 1):
                        for text in (
                            "The center has a newer or higher rating",
                            "Example Place P, zone-p, below treeline",
                            "No call for this day",
                        ):
                            expect(high.get_by_text(text)).to_be_visible()
                        expect(page.get_by_text("not shown now")).to_have_count(0)
                        self.assertNotRegex(high.inner_text(), RATING_WORDS)
                        # The other place has its rating with the credit, under the warning.
                        name = "Avalanche ratings" if places else "Automatic summary"
                        part = page.get_by_role("region", name=name)
                        credit = part.get_by_text("Published rating: Considerable")
                        expect(credit.first).to_be_visible()
                        box = high.bounding_box()
                        self.assertLess(box["y"] + box["height"], part.bounding_box()["y"])
                        if hours == 14 and not later and not places:
                            self.shot(page, "desk-starts" if size is DESK else "next-starts")
                    self.clean()

    def test_3x_the_places_with_and_with_no_rating(self):
        levels = {make.DAY: [make.level("zone-p", 3)]}
        for size, name in ((PHONE, "next-places-mixed"), (DESK, "desk-places-mixed")):
            with self.subTest(name):
                page, data = self.server_answer(lambda day: levels.get(day, []), size=size)
                self.assertEqual(data["avalanche_state"], "ok")
                (row,) = data["days"][0]["summary"]["ratings_not_usable"]
                self.assertEqual((row["places"], row["may_be_high"]), (["q"], False))
                self.other_side(page)
                page.get_by_role("radio").first.click()
                part = page.get_by_role("region", name="Avalanche ratings, Saturday, January 16")
                expect(part.get_by_text("Published rating: Considerable")).to_be_visible()
                expect(part.get_by_text("Example Place Q", exact=True)).to_be_visible()
                expect(part.get_by_text(row["call"], exact=True)).to_be_visible()
                for reason in row["reasons"]:
                    expect(part.get_by_text(reason["text"], exact=True)).to_be_visible()
                link = part.get_by_role("link", name="Read the official forecast")
                expect(link).to_have_attribute("href", LINK)
                # Weather of the resorts has no place here, and the ratings are above the cards.
                weather = [i for i in data["days"][0]["summary"]["items"] if not i["credit"]]
                self.assertTrue(weather)
                expect(page.get_by_text(weather[0]["text"], exact=True)).to_have_count(0)
                box, card = part.bounding_box(), page.get_by_role("article").first.bounding_box()
                self.assertLess(box["y"] + box["height"], card["y"])
                self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                part.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 40)")
                self.shot(page, name)
                self.clean()

    def test_3x2_a_place_with_no_terrain_class(self):
        """The exception to rule 1: the published danger alone, with the words beside it."""
        words = "Terrain class not known"
        levels = {make.DAY: [make.level("zone-p", 3), make.level("zone-q", 1)]}
        for size, name in ((PHONE, "next-no-class"), (DESK, "desk-no-class")):
            with self.subTest(name):
                page, data = self.server_answer(
                    lambda day: levels.get(day, []), size=size, ground="q"
                )
                made = data["days"][0]["summary"]
                rows = [
                    r for k in ("items", "ratings_not_shown") for r in made[k] if r.get("credit")
                ]
                found = {tuple(r["places"]): r["credit"].get("terrain") for r in rows}
                self.assertEqual(found, {("p",): words, ("q",): None})
                self.other_side(page)
                page.get_by_role("radio").first.click()
                part = page.get_by_role("region", name="Avalanche ratings, Saturday, January 16")
                expect(part.get_by_text("Published rating: Considerable")).to_be_visible()
                note = part.get_by_text(words, exact=True)
                expect(note).to_have_count(1)
                expect(note).to_be_visible()
                self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                part.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 40)")
                self.shot(page, name)
                self.clean()

    def with_slope(self, state, size=PHONE, change=lambda data: None, **times):
        """Two places with a class, with this state of the check, and the part of the page."""
        levels = {make.DAY: [make.level("zone-" + n, k, **times) for n, k in (("p", 2), ("q", 1))]}
        with mock.patch.object(slope_above, "CHECK", state):
            page, data = self.server_answer(
                lambda day: levels.get(day, []), size=size, change=change
            )
        self.other_side(page)
        page.get_by_role("radio").first.click()
        part = page.get_by_role("region", name="Avalanche ratings, Saturday, January 16")
        expect(part.get_by_text("Terrain class: Simple")).to_have_count(2)
        # The notes of rule 4 go with the class.
        for note in ("Model output, no field check", "Simple terrain can still avalanche"):
            expect(part.get_by_text(note)).to_have_count(2)
        return page, part, data

    def test_3x3_the_class_says_that_the_slope_above_is_not_known(self):
        words = "Slope above not known"
        why = "No rank: the rule for the slope above a place has not passed its check yet"
        for size, name in ((PHONE, "next-slope-above"), (DESK, "desk-slope-above")):
            with self.subTest(name):
                page, part, _ = self.with_slope(slope_above.NOT_CHECKED, size)
                expect(part.get_by_text(words, exact=True)).to_have_count(2)
                expect(part.get_by_text(why, exact=True)).to_have_count(2)
                width = size["viewport"]["width"]
                for note in part.get_by_text(words, exact=True).all():
                    expect(note).to_be_visible()
                    box = note.bounding_box()
                    self.assertGreaterEqual(box["x"], 0)
                    self.assertLessEqual(box["x"] + box["width"], width)
                    look = note.evaluate(
                        "(e) => [getComputedStyle(e).fontSize, getComputedStyle(e).fontWeight]"
                    )
                    self.assertEqual(look, ["15px", "700"])
                self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                part.evaluate("(e) => scrollTo(0, e.getBoundingClientRect().top + scrollY - 40)")
                self.shot(page, name)
                self.clean()

    def test_3x4_a_state_that_the_page_does_not_know_is_not_checked(self):
        """The check has passed here, so the server itself says nothing of the slope."""

        def put(value):
            def change(data):
                for day in data["days"]:
                    made = day["summary"]
                    for row in [*made["items"], *made["ratings_not_shown"]]:
                        for one in (row.get("credit") or {}).get("classes", ()):
                            one["slope_above"] = value

            return change

        words = "Slope above not known"
        with self.subTest("known"):
            _, part, _ = self.with_slope(slope_above.PASSED)
            expect(part.get_by_text(words)).to_have_count(0)
            expect(part.get_by_text("No rank")).to_have_count(0)
            self.clean()
        for value in (None, {}, {"state": "passed"}, {"state": "checked", "notice": None}):
            with self.subTest(str(value)):
                _, part, _ = self.with_slope(slope_above.PASSED, change=put(value))
                expect(part.get_by_text(words, exact=True)).to_have_count(2)
                expect(part.get_by_text("No rank", exact=True)).to_have_count(2)
                self.clean()

    def no_class(self, page):
        """On both screens. The page is on the one of the places."""
        expect(page.get_by_text("Terrain class:")).to_have_count(0)
        expect(page.get_by_text("Published rating")).to_have_count(0)
        page.get_by_role("button", name="Resorts", exact=True).click()
        page.get_by_role("region", name="All resorts").wait_for()
        expect(page.get_by_text("Terrain class:")).to_have_count(0)
        self.clean()

    def test_3x5_the_class_goes_when_its_rating_ends(self):
        """Our class never stands alone. Here the last read of the rating is 6 hours old."""
        end = make.NOW + timedelta(minutes=5)
        read = end - 6 * HOUR
        times = {"read_at": read, "issued": read - HOUR, "valid_from": read - HOUR}
        for size in (PHONE, DESK):
            with self.subTest(size=size["viewport"]):
                page, _, data = self.with_slope(slope_above.PASSED, size, **times)
                self.assertEqual(data["days"][0]["summary"]["good_until"], zulu(end))
                self.go_to(page, end + timedelta(seconds=30))
                self.no_class(page)

    def test_3x6_the_class_goes_when_the_clock_is_wrong(self):
        """The server keeps its own time, so the answer that the page reads again does not fit."""

        def own_time(data):
            data["server_time"] = zulu(make.NOW)

        for size in (PHONE, DESK):
            with self.subTest(size=size["viewport"]):
                page, _, _ = self.with_slope(slope_above.PASSED, size, own_time)
                page.clock.set_system_time(make.NOW - 3 * HOUR)
                page.clock.run_for(3000)
                expect(page.get_by_role("region", name=self.WRONG_CLOCK)).to_be_visible()
                self.no_class(page)

    def test_3y_a_later_day_that_no_forecast_covers_yet(self):
        """The High ends at 6 PM of the first day. The warning of the rules stays as it is."""
        end = make.NOW + 22 * HOUR
        levels = [make.level("zone-p", 4, valid_to=end)]
        for size, name in ((PHONE, "next-later"), (DESK, "desk-later")):
            with self.subTest(name):
                page, data = self.server_answer(lambda day: levels, size=size)
                for _, k, _ in self.each_day(page, data):
                    high = self.high(page)
                    expect(high.get_by_text("Published rating: High", exact=True)).to_have_count(
                        int(k == 0)
                    )
                    if not k:
                        continue
                    for text in ("Example Place P, zone-p", "Example Place Q, zone-p"):
                        expect(high.get_by_text(text)).to_be_visible()
                    self.assertNotRegex(high.inner_text(), RATING_WORDS)
                    expect(high.get_by_text("No call for this day")).not_to_have_count(0)
                page.get_by_role("radio").nth(1).click()
                self.shot(page, name)
                self.clean()

    def test_3y2_many_places_in_one_box(self):
        """A High of each zone ends before a later day. The rows with the same call, reasons and
        link are one box, and each place, reason, source and link of the server is there."""
        end, letters = make.NOW + 22 * HOUR, "pqrstu"
        # Two zones end at the same time, so there are four sources. The last place is of no zone.
        ends = dict(zip(letters[:5], (0, 0, 1, 2, 3)))
        levels = [
            make.level("zone-" + key, 4, valid_to=end - hours * HOUR) for key, hours in ends.items()
        ]
        not_out = "The forecast for this day is not out yet."

        def proven(data):
            """As the server sends it: true for the places with a reading that ends before
            the day, and false for the last place, which has no reading."""
            rows = data["days"][1]["summary"]["ratings_not_usable"]
            said = {p: (r["not_out"], r["center"]) for r in rows for p in r["places"]}
            true = (True, "Sample Avalanche Center")
            self.assertEqual(said, dict.fromkeys("pqrst", true) | {"u": (False, None)})

        def as_today(data):
            """The reader of today can not prove the end."""
            for day in data["days"]:
                for row in day["summary"]["ratings_not_usable"]:
                    row |= {"not_out": False, "center": None}

        def one_reason_less(data):
            as_today(data)
            for day in data["days"]:
                for row in day["summary"]["ratings_not_usable"]:
                    if row["places"] == ["r"]:
                        row["reasons"] = row["reasons"][:1]

        cases = (
            (PHONE, "next-one-box", as_today),
            (DESK, "desk-one-box", as_today),
            (PHONE, "next-not-out", proven),
            (DESK, "desk-not-out", proven),
            (PHONE, None, one_reason_less),
        )
        for size, name, change in cases:
            with self.subTest(size=size["viewport"], change=change.__name__):
                page, data = self.server_answer(
                    lambda day: levels, change, size=size, places=letters
                )
                rows = data["days"][1]["summary"]["ratings_not_usable"]
                self.assertEqual({p for r in rows for p in r["places"]}, set(letters))
                self.assertTrue(all(r["may_be_high"] for r in rows))
                boxes = {}
                for row in rows:
                    why = json.dumps(sorted(r["text"] for r in row["reasons"]))
                    boxes.setdefault((row["call"], why, row["official_forecast"]), []).append(row)
                self.assertEqual(len(boxes), 3 if change is one_reason_less else 2)
                for places in (False, True):
                    if places:
                        self.other_side(page)
                        expect(page.get_by_role("article")).to_have_count(6)
                    page.get_by_role("radio").nth(1).click()
                    high = self.high(page)
                    expect(high).to_have_count(1)
                    expect(page.get_by_text("newer or higher rating")).to_have_count(len(boxes))
                    cards = high.locator("ul:not(ul ul) > li").filter(has_text="newer or higher")
                    expect(cards).to_have_count(len(boxes))
                    for card, ((call, _, link), same) in zip(cards.all(), boxes.items()):
                        expect(card.get_by_text(call, exact=True)).to_have_count(1)
                        for text in {r["text"] for row in same for r in row["reasons"]}:
                            expect(card.get_by_text(text, exact=True)).to_have_count(1)
                        for row in same:
                            (key,) = row["places"]
                            where = f"Example Place {key.upper()}"
                            expect(card.get_by_text(where)).to_have_count(1)
                            expect(card.get_by_text(where)).to_be_visible()
                        official = card.get_by_role("link", name="Read the official forecast")
                        expect(official).to_have_count(1)
                        expect(official).to_have_attribute("href", link)
                        times = {json.dumps(r["source"]) for r in same if r["source"]}
                        expect(card.get_by_text("Source: Sample Avalanche")).to_have_count(
                            len(times)
                        )
                        said = all(r["not_out"] is True for r in same)
                        self.assertEqual(said, change is proven and same[0]["places"] != ["u"])
                        expect(card.get_by_text(ABOUT)).to_have_count(int(said))
                        expect(card.get_by_text(not_out)).to_have_count(int(said))
                        expect(card.get_by_text("not out yet")).to_have_count(int(said))
                    self.assertNotRegex(high.inner_text(), RATING_WORDS)
                    # At the top, and no text runs out of the box or the page.
                    page.evaluate("scrollTo(0, 0)")
                    first = high.get_by_text("newer or higher rating").first.bounding_box()
                    self.assertLess(first["y"] + first["height"], page.viewport_size["height"])
                    wide = """(e) => [e, ...e.querySelectorAll('*')].some(
                        (x) => x.clientWidth && x.scrollWidth > x.clientWidth + 1)"""
                    self.assertFalse(high.evaluate(wide))
                    self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                    if name and places:
                        self.shot(page, name)
                        if size is PHONE:
                            # The whole box, longer than the phone.
                            page.set_viewport_size({"width": 390, "height": 1700})
                            self.shot(page, name + "-all")
                self.clean()

    def go_to(self, page, at):
        """The clock of the page at this time, however long the page took to open."""
        left = int(at.timestamp() * 1000) - page.evaluate("Date.now()")
        self.assertGreater(left, 0, "the page was too slow for this test")
        page.clock.fast_forward(left)

    def test_3z_one_of_two_highs_ends(self):
        end = make.NOW + timedelta(minutes=5)
        levels = {make.DAY: [make.level("zone-p", 4, valid_to=end), make.level("zone-q", 4)]}

        def answer(day):
            return levels.get(day, [])

        def start(route):
            """The first answer at once, and the others as "then" says."""
            asked.append(route)
            if len(asked) == 1:
                route.fulfill(json=self.server_data(answer))
            else:
                then(route)

        old = "The ratings here are out of date."
        # The new answer is slow, and it comes.
        asked, then = [], lambda route: None
        page, data = self.server_answer(answer, results=start)
        self.addCleanup(page.unroute, "**/api/results")  # not each one gets an answer
        self.assertEqual(data["days"][0]["summary"]["good_until"], zulu(end))
        high = self.high(page)
        first, other = high.get_by_text("Example Place P, zone-p"), high.get_by_text("Place Q")
        rating = high.get_by_text("Published rating: High", exact=True)
        expect(first).to_be_visible()
        expect(rating).to_be_visible()
        self.go_to(page, end - timedelta(seconds=15))
        page.wait_for_timeout(1200)
        self.assertEqual(len(asked), 1)
        self.go_to(page, end + timedelta(seconds=1))
        expect(first).to_have_count(0)
        page.wait_for_timeout(1200)
        self.assertEqual(len(asked), 2, "the page did not read at the end")
        expect(rating).to_be_visible()
        expect(other.first).to_be_visible()
        expect(page.get_by_text(old)).to_have_count(0)
        asked[1].fulfill(json=self.server_data(answer, end + timedelta(seconds=5)))
        page.clock.fast_forward("00:30")
        page.wait_for_timeout(1200)
        expect(rating).to_be_visible()
        expect(page.get_by_text(old)).to_have_count(0)
        self.assertEqual(len(asked), 2)
        self.clean()

        # The server is away, or it gives the same old answer: no storm, and an honest text.
        same = self.server_data(answer)
        for name, reply in (
            ("away", lambda route: route.fulfill(status=503, json={})),
            ("same", lambda route: route.fulfill(json=same)),
        ):
            with self.subTest(name):
                asked, then = [], reply
                page, _ = self.server_answer(answer, results=start)
                high = self.high(page)
                rating = high.get_by_text("Published rating: High", exact=True)
                self.go_to(page, end + timedelta(seconds=1))
                page.wait_for_timeout(1200)
                self.assertEqual(len(asked), 2)
                expect(rating).to_be_visible()
                page.clock.fast_forward("00:26")
                expect(rating).to_have_count(0)
                expect(high.get_by_text(old)).to_be_visible()
                for _ in range(16):
                    page.clock.fast_forward("00:30")
                    page.wait_for_timeout(150)
                self.assertLess(len(asked), 7, "a storm of requests")
                self.assertGreater(len(asked), 2)
                self.clean(["503"])

    def test_3v_an_answer_after_a_fault(self):
        """Ratings with no weather, weather with no ratings, or nothing at all."""
        broken = mock.Mock(side_effect=ValueError)
        levels = {make.DAY: [make.level("zone-p", 4)]}
        cases = (
            ("no weather", lambda day: levels.get(day, []), {"for_day": broken}, 1),
            ("no ratings", broken, {}, 0),
            (
                "nothing",
                lambda day: levels.get(day, []),
                {"for_day": broken, "only_ratings": broken},
                0,
            ),
        )
        for name, answer, faults, count in cases:
            with self.subTest(name):
                with self.assertLogs("ski_planner", "WARNING"):
                    page, data = self.server_answer(answer, **faults)
                self.assertEqual(data["avalanche_state"], "missing")
                made = data["days"][0]["summary"]
                self.assertEqual(made is None, name == "nothing")
                region = page.get_by_role("region", name="The avalanche information could not be")
                for places, k, _ in self.each_day(page, data):
                    expect(region).to_be_visible()
                    expect(region.get_by_role("link")).not_to_have_count(0)
                    expect(self.high(page)).to_have_count(count if k == 0 else 0)
                    expect(page.get_by_role("heading", level=1)).to_be_visible()
                    if name == "no ratings" and not places:
                        weather = data["days"][k]["summary"]["items"][0]["text"]
                        expect(page.get_by_text(weather, exact=True)).to_be_visible()
                self.clean()

    def test_3p_the_avalanche_information_is_missing(self):
        name = "The avalanche information could not be loaded"

        def nothing(made):
            made |= {"items": [], "ratings_not_shown": [], "ratings_not_usable": []}
            made["after_good_until"] = None

        for size, kind in ((PHONE, "next"), (DESK, "desk")):
            for state in ("missing", "a_new_word"):
                with self.subTest(kind=kind, state=state):
                    page, _ = self.with_ratings(nothing, size=size, state=state)
                    box = page.get_by_role("region", name=name)
                    expect(box).to_be_visible()
                    link = box.get_by_role("link", name="Official forecast: Example Avalanche")
                    expect(link).to_have_count(1)
                    expect(link).to_have_attribute("href", LINK)
                    pick = page.get_by_role("heading", level=1)
                    self.assertLess(box.bounding_box()["y"], pick.bounding_box()["y"])
                    self.assertNotRegex(box.inner_text(), RATING_WORDS)
                    self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                    if state == "missing":
                        self.shot(page, f"{kind}-missing")
                    self.other_side(page)
                    expect(pick).to_be_focused()
                    expect(box).to_be_visible()
                    expect(link).to_have_count(1)
                    card = page.get_by_role("article").first
                    self.assertLess(box.bounding_box()["y"], card.bounding_box()["y"])
                    if state == "missing":
                        self.shot(page, f"{kind}-places-missing")
                    self.clean()

        for state in ("off", "absent", "ok"):
            with self.subTest(state=state):
                page, _ = self.with_ratings(nothing, state=state)
                words = re.compile("avalanche", re.I)
                expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
                expect(page.get_by_text(words)).to_have_count(0)
                self.other_side(page)
                expect(page.get_by_role("article")).to_have_count(2)
                expect(page.get_by_role("region", name=name)).to_have_count(0)
                self.clean()

        # The part is on, and the summary of the day could not be made.
        def no_summary(route):
            data = route.fetch().json() | {"avalanche_state": "ok"}
            for day in data["days"]:
                if day["date"] == SNOWY:
                    day["summary"] = None
            route.fulfill(json=data)

        page = self.open(
            query="?detail=flat", before=lambda p: p.route("**/api/results", no_summary)
        )
        self.day(page, DRY)
        box = page.get_by_role("region", name=name)
        expect(box).to_have_count(0)
        self.day(page, SNOWY)
        expect(box).to_be_visible()
        # No list of places and no link of the server: the text is still there.
        expect(box.get_by_role("link")).to_have_count(0)
        self.clean()

    def test_3q_the_results_fail_and_the_places_load(self):
        for size, name in ((PHONE, "next-failed"), (DESK, "desk-failed")):
            with self.subTest(name):
                page, _ = self.with_ratings(on=False, size=size)
                self.down = True
                page.goto(self.at + "/next/?detail=flat&again=1#places")
                box = page.get_by_role("alert")
                expect(box).to_contain_text("Today's results could not be loaded")
                expect(box).to_contain_text("Something can be missing on this screen.")
                expect(page.get_by_role("article")).to_have_count(2)
                self.assertLess(
                    box.bounding_box()["y"],
                    page.get_by_role("article").first.bounding_box()["y"],
                )
                self.assertNotRegex(box.inner_text(), re.compile("avalanche|danger|rating", re.I))
                self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                self.shot(page, name)
                self.down, self.on = False, True
                box.get_by_role("button", name="Try again").click()
                expect(box).to_have_count(0)
                page.get_by_role("radio", name="Tuesday, January 5").click()
                expect(self.high(page)).to_be_visible()
                self.clean(["503"])

    def minutes(self, page, count):
        """Each minute of the page's clock by itself, with time for the server to answer."""
        for _ in range(count):
            before = self.reads
            page.clock.fast_forward("01:00")
            page.wait_for_timeout(60)
            if self.reads != before:
                page.wait_for_timeout(700)

    def test_3r_a_page_that_stays_in_sight_reads_again(self):
        """No event of a wake-up here: only the clock goes on."""
        page, _ = self.with_ratings(on=False)
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        self.assertEqual(self.reads, 1)
        self.on = True
        self.minutes(page, 9)
        self.assertEqual(self.reads, 1)
        expect(self.high(page)).to_have_count(0)
        self.minutes(page, 3)
        self.assertEqual(self.reads, 2)
        expect(self.high(page)).to_be_visible()
        old = page.get_by_text("We could not load new results")
        expect(old).to_have_count(0)
        # The server goes away. The page asks seldom, and says that nothing new came.
        self.down = True
        self.minutes(page, 40)
        self.assertGreater(self.reads, 4)
        self.assertLess(self.reads, 9)
        expect(self.high(page)).to_be_visible()
        expect(old).to_be_visible()
        self.other_side(page)
        expect(old).to_be_visible()
        # The reads that failed did not make the ratings new: their end stays.
        page.clock.fast_forward("09:00:00")
        page.get_by_role("radio", name="Tuesday, January 5").click()
        self.over(page)
        self.down = False
        self.minutes(page, 12)
        expect(old).to_have_count(0)
        self.clean(["503"])

    def test_3s_a_new_warning_while_somebody_reads_below(self):
        # The second time as in a browser that does not hold the page in its place.
        no_anchor = """const real = CSS.supports.bind(CSS);
        CSS.supports = (...a) => a[0] !== "overflow-anchor" && real(...a);
        addEventListener("DOMContentLoaded", () => {
          const sheet = new CSSStyleSheet();
          sheet.replaceSync("* { overflow-anchor: none !important }");
          document.adoptedStyleSheets = [sheet];
        });"""
        for size, name in ((PHONE, "next-news"), (DESK, "desk-news")):
            for script, late in (("", False), (no_anchor, False), (no_anchor, True)):
                if late and size is DESK:
                    continue
                with self.subTest(name=name, anchor=not script, late=late):
                    page, _ = self.with_ratings(on=False, size=size, script=script)
                    section = page.get_by_role("region", name="All resorts")
                    row = section.get_by_role("listitem").nth(3)
                    pick = page.get_by_role("heading", level=1)
                    expect(pick).to_have_text("Crystal Mountain")
                    if late:
                        # The pick is on its way when the warning comes.
                        page.route("**/api/call", lambda route: None)
                        self.addCleanup(page.unroute, "**/api/call")  # it never answers
                        page.reload()
                        self.day(page, SNOWY)
                        expect(pick).to_have_count(0)
                    row.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
                    if late:
                        # The placeholders are in the middle, and not a text.
                        page.evaluate(
                            """() => {
                              const e = document.querySelector('main [role=status]');
                              e.scrollIntoView({ block: 'center' });
                            }"""
                        )
                    page.wait_for_timeout(500)
                    held = row.get_by_role("button")
                    held.evaluate("(e) => e.focus({ preventScroll: true })")
                    # What is in the middle of the screen, and so what a person reads.
                    seen = page.get_by_role("status") if late else row
                    before = seen.bounding_box()["y"]
                    self.assertTrue(0 < before < page.viewport_size["height"], before)
                    way = page.evaluate("getComputedStyle(document.body).overflowAnchor")
                    self.assertEqual(way, "none" if script else "auto")
                    self.on = True
                    page.clock.fast_forward("00:11:00")
                    high = self.high(page)
                    expect(high).to_have_count(1)
                    button = page.get_by_role("button", name="Avalanche warning")
                    expect(button).to_be_visible()
                    # Nothing moved under the finger, and the focus stays.
                    self.assertAlmostEqual(seen.bounding_box()["y"], before, delta=1.5)
                    if late:
                        self.clean()
                        continue
                    expect(held).to_be_focused()
                    expect(high).not_to_be_in_viewport()
                    spoken = page.locator("[aria-live=polite][data-news]")
                    expect(spoken).to_have_text("Avalanche warning at the top of this page")
                    self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                    if not script:
                        self.shot(page, name)
                    button.click()
                    head = high.get_by_role("heading", level=2)
                    expect(head).to_be_in_viewport()
                    expect(head).to_be_focused()
                    expect(button).to_have_count(0)
                    # The same warning in a later answer is not new.
                    row.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
                    page.clock.fast_forward("00:11:00")
                    page.wait_for_timeout(900)
                    expect(high).to_have_count(1)
                    expect(button).to_have_count(0)
                    self.clean()

    def test_3s2_a_warning_behind_the_band_is_out_of_sight(self):
        """On a desk the column scrolls below the band, so its edge counts, not that of the window."""
        page, _ = self.with_ratings(on=False, size=DESK)
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        column = page.get_by_role("main")
        column.evaluate("(e) => e.scrollTo(0, 500)")
        self.on = True
        page.clock.fast_forward("00:11:00")
        box = self.high(page)
        button = page.get_by_role("button", name="Avalanche warning")
        expect(button).to_be_visible()
        # On the way back up, its head is inside the window and still behind the band.
        edge = column.bounding_box()["y"]
        far = box.bounding_box()["y"] - edge + 100
        column.evaluate("(e, far) => e.scrollBy(0, far)", far)
        page.wait_for_timeout(300)
        self.assertTrue(0 < box.bounding_box()["y"] < edge - 40, box.bounding_box())
        expect(button).to_be_visible()
        button.click()
        expect(box).to_be_in_viewport()
        expect(button).to_have_count(0)
        self.clean()

    WRONG_CLOCK = "No avalanche ratings: check the clock of this device"
    HIDDEN = "The last answer of our server had a rating that is or may be High."

    def no_rating(self, page):
        """The box says why, and no published rating is on the page."""
        box = page.get_by_role("region", name=self.WRONG_CLOCK)
        expect(box).to_be_visible()
        expect(box).to_contain_text("more than 5 minutes apart")
        expect(box.get_by_role("link", name="Official forecast: Example Avalanche")).to_have_count(
            1
        )
        self.assertNotRegex(box.inner_text(), RATING_WORDS)
        expect(page.get_by_text("Published rating")).to_have_count(0)
        # The words of the last link are not on the border, also when they need two lines.
        gap = box.evaluate(
            """(e) => {
              const words = document.createRange();
              words.selectNodeContents([...e.querySelectorAll("a")].at(-1));
              return e.getBoundingClientRect().bottom - words.getBoundingClientRect().bottom;
            }"""
        )
        self.assertGreaterEqual(gap, 8, "the link touches the border")
        return box

    def test_3u_the_clock_of_the_device_is_wrong(self):
        def ratings(made):
            made["items"] = None  # the sentences of the weather
            made["ratings_not_shown"] = [
                published("High", "Example Zone 5"),
                published("Moderate", "Example Zone 6"),
            ]

        def alone(made):
            ratings(made)
            made["ratings_not_usable"] = []

        def server(minutes):
            return (
                f"window.serverTime = () => new Date(Date.now() + {minutes} * 60000).toISOString()"
            )

        for size, kind in ((PHONE, "next"), (DESK, "desk")):
            for name, script in (
                ("behind", server(6)),
                ("ahead", server(-6)),
                ("no time", "window.serverTime = () => null"),
                ("odd time", "window.serverTime = () => 'x'"),
            ):
                with self.subTest(kind=kind, name=name):
                    page, part = self.with_ratings(ratings, size=size, script=script)
                    box = self.no_rating(page)
                    pick = page.get_by_role("heading", level=1)
                    self.assertLess(box.bounding_box()["y"], pick.bounding_box()["y"])
                    # A warning that names no rating stays, and so does the weather. The High
                    # that is gone leaves a caution in the same box: one box for one day.
                    expect(self.high(page)).to_have_count(1)
                    expect(self.high(page)).to_contain_text("could not use")
                    expect(self.high(page)).to_contain_text(self.HIDDEN)
                    expect(part.get_by_text(self.sentence, exact=True)).to_be_visible()
                    self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
                    if name == "behind":
                        self.shot(page, f"{kind}-wrong-clock")
                    self.other_side(page)
                    self.no_rating(page)
                    if name == "behind":
                        self.shot(page, f"{kind}-places-wrong-clock")
                    self.clean()
        for size, kind in ((PHONE, "next"), (DESK, "desk")):
            with self.subTest(kind=kind, name="no other warning"):
                page, _ = self.with_ratings(alone, size=size, script=server(6))
                self.no_rating(page)
                expect(self.high(page)).to_have_count(1)
                expect(self.high(page)).to_contain_text("read this first")
                expect(self.high(page)).to_contain_text(self.HIDDEN)
                expect(page.get_by_text("could not use")).to_have_count(0)
                self.shot(page, f"{kind}-hidden-high")
                self.clean()
        for minutes in (4, -4):
            with self.subTest(minutes=minutes):
                page, _ = self.with_ratings(ratings, script=server(minutes))
                expect(page.get_by_text(self.HIDDEN)).to_have_count(0)
                expect(page.get_by_text("Published rating: High", exact=True)).to_have_count(1)
                expect(page.get_by_role("region", name=self.WRONG_CLOCK)).to_have_count(0)
                self.clean()

    def test_3v_the_clock_goes_back_in_an_open_page(self):
        """With a server that answers no more, a rating that is over could come back."""

        def ratings(made):
            made["ratings_not_shown"] = [published("High", "Example Zone 5")]

        page, _ = self.with_ratings(ratings)
        expect(page.get_by_text("Published rating: High", exact=True)).to_have_count(1)
        self.down = True
        page.clock.set_system_time(datetime.now(UTC) - timedelta(hours=3))
        page.clock.run_for(3000)
        self.no_rating(page)
        self.down = False
        page.clock.fast_forward("00:11:00")
        # The next answer fits to the clock of the page again.
        expect(page.get_by_text("Published rating: High", exact=True)).to_have_count(1)
        expect(page.get_by_role("region", name=self.WRONG_CLOCK)).to_have_count(0)
        self.clean(["503"])

    def test_3w_a_wrong_clock_with_the_part_off(self):
        script = "window.serverTime = () => null"
        page, _ = self.with_ratings(state="off", script=script)
        page.get_by_role("heading", level=1).wait_for()
        expect(page.get_by_role("region", name=self.WRONG_CLOCK)).to_have_count(0)
        self.clean()

    def test_3t_a_row_with_missing_parts(self):
        def bare(made):
            row = made["ratings_not_usable"][0]
            del row["reasons"], row["places"]
            rating = published("High", "Example Zone 5")
            del rating["places"]
            made["ratings_not_usable"], made["ratings_not_shown"] = [row], [rating]

        page, _ = self.with_ratings(bare)
        high = self.high(page)
        expect(high.get_by_text("Example Zone 5, near treeline")).to_be_visible()
        expect(high.get_by_text(re.compile("^Place not known, Example Zone"))).to_be_visible()
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        self.clean()

    def test_4_loading_and_errors(self):
        held = []
        page = self.open(before=lambda p: p.route("**/api/results", held.append))
        self.addCleanup(page.unroute, "**/api/results")  # it never answers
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
        self.shot(page, "desk-pick")
        self.clean()

    def test_8_numbers(self):
        """A cold start in 3D with the lowest detail. With no start the page asks
        for one and shows Crystal Mountain."""
        context = self.browser.new_context(**PHONE)
        self.addCleanup(self.close, context)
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

    def test_9a_a_sheet_that_is_too_high_is_a_fault(self):
        """The browser would begin again at the top, and the last pictures would be on no sheet."""
        page = self.browser.new_page(
            viewport={"width": 1990, "height": 844}, device_scale_factor=1.5
        )
        self.addCleanup(page.close)
        with tempfile.TemporaryDirectory() as folder:
            one = Path(folder) / "next-one.jpg"
            page.screenshot(
                path=one, type="jpeg", clip={"x": 0, "y": 0, "width": 390, "height": 800}
            )
            # Five in a row. Six rows are 7,275 pixels high, and seven are 8,490.
            self.assertTrue(self.sheet(page, "good", [one] * 30))
            with self.assertRaisesRegex(AssertionError, "too high"):
                self.sheet(page, "too high", [one] * 35)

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
                    self.close(page.context)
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
            # Only the map on the phone: the browser takes no sheet over 8192 pixels.
            phone = name.startswith("map-")
            clip = page.locator("[data-map]").bounding_box() if phone else None
            self.shot(page, f"{name}-{view}", clip)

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

    LABEL = "Sample data, not real conditions"
    CALLS = (
        "Considerable danger",
        "High danger",
        "No call for this day",
        "No call for this day",
        "Moderate danger",
    )
    LABEL_ON_TOP = """() => {
      const bar = document.querySelector('[data-sample-bar]');
      const { top, bottom, width, height } = bar.getBoundingClientRect();
      const hit = document.elementFromPoint(innerWidth / 2, top + height / 2);
      return top >= 0 && Math.round(bottom) <= innerHeight && width >= innerWidth - 20
        && bar.contains(hit);
    }"""
    COLORED = """() => [...document.querySelectorAll('[data-danger]')].map((dot) => {
      const ours = [...document.querySelectorAll('p, span')]
        .filter((p) => p.innerText === 'Ours, not from the center')
        .some((p) => p.parentElement.contains(dot));
      return [Number(dot.dataset.danger), dot.parentElement.innerText.trim(), ours];
    })"""
    # Each pin in full inside the map, under no other pin, and no part of it or of its name
    # under the days or the sample label.
    PINS = """() => {
      // On a small phone the lower end of the map is below the window.
      document.querySelector('[data-map-of-areas]').scrollIntoView({ block: 'center' });
      const map = document.querySelector('[data-map-of-areas]').getBoundingClientRect();
      const over = [...document.querySelectorAll('.glass')].map((box) => box.getBoundingClientRect());
      const isCovered = (part) => {
        const a = part.getBoundingClientRect();
        return a.width > 0 && over.some((b) =>
          a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top);
      };
      const bad = [...document.querySelectorAll('[data-pin]')].filter((pin) => {
        const { left, right, top, bottom } = pin.getBoundingClientRect();
        const hit = document.elementFromPoint((left + right) / 2, (top + bottom) / 2);
        return left < map.left || right > map.right || top < map.top || bottom > map.bottom
          || !pin.contains(hit) || [...pin.children].some(isCovered);
      }).map((pin) => pin.dataset.pin);
      scrollTo(0, 0);
      return bad;
    }"""

    def enter(self, size=PHONE, site=0, before=None, waits=True, query="?detail=medium"):
        """Starts on the resorts and goes in through the switch."""
        self.at = self.invented[site]
        page = self.open(size=size, before=before, query=query)
        self.other_side(page)
        if waits:
            expect(page.locator("[data-ask]")).to_contain_text("Show me")
            expect(page.get_by_role("heading", level=1)).to_have_text("Backcountry")
        return page

    def ski_day(self, page, n):
        page.locator("[aria-label='Ski day'] [role=radio]").nth(n).click()

    def kind(self, page, name):
        page.get_by_label("Kind of day").select_option(label=name)

    def into(self, page, name):
        """Through the row of the list, to an area or to a spot."""
        rows = page.locator("main").get_by_role("button", name=re.compile("^" + name))
        if not rows.count():
            page.get_by_role("button", name=self.MORE).click()
        rows.last.click()
        expect(page.get_by_role("heading", level=1)).to_have_text(name)

    MORE = re.compile(r"^Show \d+ more that do(es)?n’t fit$")

    def part(self, page, name):
        """Opens one section of a spot, and gives it."""
        button = page.locator(f"#section-{name}-name")
        expect(button).to_have_attribute("aria-expanded", "false")
        button.click()
        expect(button).to_have_attribute("aria-expanded", "true")
        return page.locator(f"[data-section={name}]")

    def numbered(self, page, what):
        """The sign of each row is the sign of its pin."""
        rows = page.locator(f"[data-{what}]").evaluate_all(
            f"all => all.map((e) => [e.dataset.{what}, e.querySelector('[data-row-pin]').textContent])"
        )
        pins = page.locator("[data-pin]").evaluate_all(
            "all => all.map((e) => [e.dataset.pin, e.firstElementChild.textContent.trim()])"
        )
        self.assertTrue(rows)
        self.assertEqual(sorted(rows), sorted(p for p in pins if p[0] in dict(rows)))

    def parts(self, page, name, most):
        """The page from top to bottom, in windows of 1,600 pixels."""
        page.set_viewport_size({"width": 390, "height": 1600})
        high = page.evaluate("document.documentElement.scrollHeight")
        count = min(most, -(-(high - 40) // 1560))
        for part in range(count):
            page.evaluate("y => scrollTo(0, y)", part * 1560)
            self.shot(page, f"{name}-{part}")
        page.set_viewport_size(PHONE["viewport"])
        page.evaluate("scrollTo(0, 0)")

    def inspect(self, page, width=390):
        """Run at every stop: label, units, words, tap targets, width, colors, credit."""
        self.assertTrue(page.evaluate(self.LABEL_ON_TOP), "something hides the label")
        text = page.inner_text("body")
        self.assertIn(self.LABEL, text)
        self.assertEqual(text.lower().count("sample data"), 1, "the label stands once on a screen")
        expect(page.get_by_role("navigation", name="Resorts or backcountry")).to_be_visible()
        self.assertNotRegex(text, r"\d ?(cm|mm|km|m)\b|null|undefined|NaN|°C")
        self.assertNotRegex(text, r"(?i)\bsafe")
        self.assertEqual(page.evaluate(TARGETS), [], "too small for a finger")
        self.assertLessEqual(
            page.evaluate("document.documentElement.scrollWidth"), width, "wider than the window"
        )
        for number, beside, ours in page.evaluate(self.COLORED):
            word = ("Low", "Moderate", "Considerable", "High", "Extreme")[number - 1]
            self.assertIn(word, beside)
            self.assertFalse(ours, "a danger color in our own box")
        for card in page.locator(
            "[data-place], [data-warning], [data-call], [data-section=avalanche]"
        ).all():
            words = card.inner_text()
            if "published danger" in words or "highest published rating" in words:
                self.assertIn("Sample Avalanche Center", words)
                self.assertRegex(words, r"Valid \w{3} 6 PM to \w{3} 6 PM")

    def test_b1_no_trace_without_the_setting(self):
        urls = []
        page = self.open(before=lambda p: p.on("request", lambda r: urls.append(r.url)))
        page.get_by_role("radio").first.wait_for()
        page.evaluate("location.hash = '#backcountry'")
        page.wait_for_timeout(500)
        self.assertNotIn(self.LABEL, page.inner_text("body"))
        expect(page.get_by_role("radio").first).to_be_visible()
        self.assertEqual([u for u in urls if "backcountry" in u or "made-up" in u], [])
        self.clean()

    def test_b2_the_kind_of_day_picks_the_areas(self):
        page = self.enter()
        self.inspect(page)
        self.assertEqual(page.evaluate(self.PINS), [])
        self.shot(page, "flow-first")
        names = page.locator("[data-pin-name]")
        self.assertEqual(names.count(), 5)
        for n in range(5):  # a pin with no name is a riddle
            expect(names.nth(n)).to_be_visible()
        self.numbered(page, "area")
        self.parts(page, "flow-home", 2)
        found = {}
        for kind in ("gentler terrain", "a chill day", "a big workout", "fresh snow", "anything"):
            self.kind(page, kind)
            self.inspect(page)
            found[kind] = page.locator("[data-area]").evaluate_all(
                "all => all.map((a) => a.dataset.area)"
            )
        self.assertEqual(found["gentler terrain"], ["sample-hills", "sample-pass", "sample-crest"])
        self.assertEqual(found["a big workout"], ["sample-hills", "sample-volcano", "sample-crest"])
        self.assertEqual(len(found["anything"]), 5)
        self.assertNotIn("sample-volcano", found["fresh snow"])  # the gusts are too strong
        plateau = page.locator("[data-area=sample-plateau]")
        page.get_by_label("Longest drive").select_option("2 hours")
        expect(plateau).to_have_count(0)
        page.get_by_role("button", name=self.MORE).click()
        expect(plateau).to_contain_text("No route fits")
        expect(plateau).not_to_contain_text("not known")  # its drive is long, and we know it
        self.numbered(page, "area")
        self.inspect(page)
        first = page.locator("[data-area]").first
        drive = first.inner_text()
        page.get_by_label("Driving from").select_option("Sample Town")
        expect(first).not_to_have_text(drive)
        self.kind(page, "fresh snow")
        self.ski_day(page, 4)
        expect(page.get_by_role("heading", name="Nothing fits")).to_be_visible()
        self.inspect(page)
        self.parts(page, "flow-none", 1)
        self.clean()

    def test_b3_the_call_of_each_day(self):
        page = self.enter()
        for n, head in enumerate(self.CALLS):
            self.ski_day(page, n)
            expect(page.locator("[data-call] h2")).to_have_text(head)
            self.inspect(page)
        self.ski_day(page, 2)
        expect(page.get_by_text("It can be about Sample Meadow.")).to_be_visible()
        self.parts(page, "flow-no-call", 1)
        self.clean()

    def test_b4b_a_spot_that_does_not_fit_is_whole_in_the_list(self):
        page = self.enter()
        self.into(page, "Sample Crest")
        expect(page.get_by_role("button", name=self.MORE)).to_have_count(0)
        expect(page.get_by_role("heading", name="1 spot fits")).to_be_visible()
        expect(page.get_by_role("heading", name="2 spots do not fit")).to_be_visible()
        expect(page.locator("[data-place]")).to_have_count(3)
        meadow = page.locator("[data-place=meadow]")
        expect(meadow).to_contain_text("No route for gentler terrain")
        for words in (
            "We could not read 2 of its sources",
            "Considerable",
            "Sample Avalanche Center",
            "Challenging terrain",
        ):
            expect(meadow.get_by_text(words).first).to_be_visible()
        expect(meadow).to_contain_text(re.compile(r"Valid \w{3} 6 PM to \w{3} 6 PM"))
        self.inspect(page)
        self.parts(page, "flow-area-rest", 2)
        self.clean()

    def test_b4c_the_climb_in_the_list_is_that_of_all_routes(self):
        page = self.enter()
        page.get_by_label("Kind of day").select_option("chill")
        page.get_by_label("Longest drive").select_option("2 hours")
        self.into(page, "Sample Hills")
        hut = page.locator("[data-place=hut]")
        expect(hut).to_contain_text("1 of 2 routes fits")
        expect(hut.get_by_text("1,100 to 1,700 ft")).to_be_visible()
        self.clean()

    def test_b4d_a_spot_has_a_letter_and_says_that_it_has_no_rank(self):
        """A number in a circle beside "Rank 4" is taken for a rank."""
        page = self.enter()
        self.kind(page, "anything")
        self.into(page, "Sample Crest")
        signs = page.locator("[data-row-pin]").all_text_contents()
        self.assertEqual(signs, ["A", "B", "C"])
        self.numbered(page, "place")
        page.get_by_role("button", name="Back to all areas").click()
        self.ski_day(page, 1)
        self.into(page, "Sample Volcano")
        # Each spot has its rank or says that it has none, once.
        for card in page.locator("[data-place]").all():
            ranks = card.get_by_text(re.compile(r"^(No rank|Rank \d+)$"))
            expect(ranks).to_have_count(1)
        peak = page.locator("[data-place=peak]")
        expect(peak.get_by_text("No rank", exact=True)).to_be_visible()
        self.clean()

    def test_b4_one_area_and_its_spots(self):
        page = self.enter()
        page.locator("[data-pin=sample-crest]").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Sample Crest")
        self.assertEqual(page.evaluate(self.PINS), [])
        self.shot(page, "flow-area-first")
        for share in (0, 0.5, 1):
            page.evaluate("v => scrollTo(0, v * document.body.scrollHeight)", share)
            self.inspect(page)
        self.numbered(page, "place")
        page.get_by_role("button", name="Back to all areas").click()
        self.kind(page, "anything")
        self.into(page, "Sample Crest")
        self.parts(page, "flow-area", 3)
        meadow = page.locator("[data-place=meadow]")
        for words in (
            "All 3 routes fit",
            "2 h 20 to 2 h 35",
            "Highest level of the zone, all elevations",
            "We could not read 2 of its sources",
            "Challenging terrain",
        ):
            expect(meadow.get_by_text(words)).to_be_visible()
        # Both ends of a drive or a climb, in two lines at most and inside the column.
        cells = page.locator("[data-place] [data-unbroken]").evaluate_all(
            """all => all.map((e) => {
              const parts = [...e.children].map((c) => c.getBoundingClientRect());
              const cell = e.parentElement.getBoundingClientRect();
              return [e.textContent, new Set(parts.map((p) => Math.round(p.top))).size,
                Math.max(...parts.map((p) => Math.max(p.right - cell.right, cell.left - p.left)))];
            })"""
        )
        self.assertTrue([c for c in cells if " to " in c[0]], "no range in the list")
        self.assertEqual([c for c in cells if c[1] > 2 or c[2] > 0.5], [])
        row = meadow.get_by_role(
            "button", name=re.compile("Drive: 2 hours 20 minutes to 2 hours 35 minutes")
        )
        expect(row).to_have_count(1)
        rank = meadow.get_by_text(re.compile("^Rank 4$"))
        expect(rank).to_be_visible()
        self.assertLess(rank.bounding_box()["height"], 40, "the rank breaks into two lines")
        expect(page.get_by_text("is the pin on the map.")).to_be_visible()
        self.ski_day(page, 2)
        expect(meadow.get_by_text("May be High")).to_be_visible()
        expect(page.get_by_text(re.compile("^Rank "))).to_have_count(0)
        self.inspect(page)
        self.parts(page, "flow-area-no-call", 2)
        page.get_by_role("button", name="Back to all areas").click()
        self.into(page, "Sample Hills")
        ridge = page.locator("[data-place=ridge]")
        for words in ("A High may apply here too. We cannot tell.", "No data"):
            expect(ridge.get_by_text(words, exact=True).first).to_be_visible()
        expect(ridge.get_by_role("link", name="Official forecast")).to_be_visible()
        # The back button of the phone goes one step back each time.
        page.go_back()
        expect(page.get_by_label("Kind of day")).to_have_value("any")
        self.clean()

    def test_b5_one_spot_and_its_sections(self):
        page = self.enter()
        self.kind(page, "anything")
        self.into(page, "Sample Crest")
        self.into(page, "Sample Meadow")
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        note = page.locator("[data-ground-note]")
        expect(note.get_by_text(MADE_UP)).to_be_visible()
        # How to read the lines is one tap away, for a finger and for a keyboard.
        how = note.get_by_role("button", name="How to read this view")
        legend = note.get_by_text("Dashed line: way down")
        expect(legend).to_be_hidden()
        expect(note.get_by_text("No dashes: we do not know the way down.")).to_be_visible()
        # Three lines of text and the button. The way to read the lines is not among them.
        self.assertLess(note.bounding_box()["height"], 110, "too much text before the numbers")
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "flow-spot-first")
        how.press("Enter")
        expect(how).to_have_attribute("aria-expanded", "true")
        for words in ("Solid line: way up", "Dashed line: way down", "1.4 times as tall"):
            expect(note.get_by_text(words)).to_be_visible()
        how.click()
        expect(legend).to_be_hidden()
        page.evaluate("scrollTo(0, 0)")
        # From top to bottom: the mountain, its source, four numbers, and then each question.
        tops = [
            page.locator(f"[data-{it}]").bounding_box()["y"]
            for it in ("side", "spot-map", "ground-note", "numbers", "section=avalanche")
            + tuple("section=" + name for name in ("route", "forecast", "past", "there", "notes"))
        ]
        self.assertEqual(tops, sorted(tops))
        expect(page.locator("[data-numbers] dd")).to_have_count(4)
        # Closed, each section has its answer, and the rating stands beside its credit.
        expect(page.locator("[aria-expanded=true]")).to_have_count(0)
        avalanche = page.locator("[data-section=avalanche]")
        for words in ("Considerable", "published danger", "Sample Avalanche Center", "Rank 4"):
            expect(avalanche).to_contain_text(words)
        route = page.locator("[data-section=route]")
        for words in ("Pick a route", "Wind slab under the ridge", "Turn around", "Our sketch"):
            expect(route).to_contain_text(words)
        expect(page.locator("[data-day-bars] li")).to_have_count(5)
        self.inspect(page)
        self.parts(page, "flow-spot", 2)
        for name, words in {
            "avalanche": (
                "The cautions",
                "What this app cannot know",
                "Model output, no field check",
                "Simple terrain can still avalanche",
                "We could not read 2 of its sources",
                "Highest level of the zone, all elevations",
                "This is an upper number for caution",
                "Steepest part",
            ),
            "forecast": ("Three days up to", "gusts to"),
            "past": ("One day is not known", "no measurement on the ground"),
            "there": ("Winter access",),
            "notes": ("Sample guide page", "How sure the notes are"),
        }.items():
            part = self.part(page, name)
            for text in words:
                expect(part.get_by_text(text).first).to_be_visible()
        for share in (0, 0.25, 0.5, 0.75, 1):
            page.evaluate("v => scrollTo(0, v * document.body.scrollHeight)", share)
            self.inspect(page)
        self.parts(page, "flow-open", 4)
        page.get_by_role("button", name=re.compile("^Each forecast for")).click()
        expect(page.get_by_role("row")).to_have_count(6)
        expect(page.locator("[data-past]")).to_have_count(21)
        expect(page.locator("[data-past=not-known]")).to_have_count(1)
        page.get_by_role("button", name="Back to Sample Crest").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Sample Crest")
        self.clean()

    def test_b5b_an_address_of_before_opens_its_part(self):
        page = self.enter()
        for tab, name in (("avalanche", "avalanche"), ("weather", "forecast"), ("3d", None)):
            page.evaluate("t => { location.hash = '#backcountry/place/meadow/' + t }", tab)
            expect(page.get_by_role("heading", level=1)).to_have_text("Sample Meadow")
            opened = page.locator("main [aria-expanded=true]")
            expect(opened).to_have_count(1 if name else 0)
            if name:
                expect(opened).to_have_attribute("id", f"section-{name}-name")
        page.reload()
        expect(page.get_by_role("heading", level=1)).to_have_text("Sample Meadow")
        self.clean(["CONTEXT_LOST"])

    def test_b6_a_high_is_in_sight_before_its_part(self):
        page = self.enter()
        self.ski_day(page, 1)
        # The area of the High does not fit this kind of day, and its warning shows all the same.
        expect(page.locator("[data-area=sample-volcano]")).to_have_count(0)
        hidden = page.locator("[data-hidden-warning]")
        expect(hidden).to_contain_text(re.compile("High danger at [^.]*Sample Peak"))
        expect(hidden).to_contain_text("Read the avalanche part first.")
        # A published rating never stands without its center and its time.
        expect(hidden.get_by_role("link", name="Sample Avalanche Center").first).to_be_visible()
        expect(hidden).to_contain_text(re.compile(r"Valid \w{3} 6 PM to \w{3} 6 PM"))
        self.inspect(page)
        self.parts(page, "flow-high-home", 1)
        self.kind(page, "anything")
        volcano = page.locator("[data-area=sample-volcano]")
        expect(volcano.get_by_text("Read the avalanche part first.")).to_be_visible()
        expect(volcano).to_contain_text("High danger at")
        expect(volcano.get_by_role("link", name="Sample Avalanche Center").first).to_be_visible()
        # Nobody published a High for this one, and the words do not say so.
        ridge = page.locator("[data-list-warning]").filter(has_text="Sample Ridge")
        expect(ridge).to_contain_text("A High may apply at Sample Ridge. We cannot tell.")
        expect(ridge).not_to_contain_text("High danger")
        self.into(page, "Sample Volcano")
        self.inspect(page)
        # Its pin says so in the picture and in its name.
        pins = page.locator("[data-map-of-areas]").get_by_role("button", name="High danger")
        expect(pins).to_have_count(2)
        expect(pins.locator("[data-pin-warning]")).to_have_count(2)
        self.numbered(page, "place")
        self.parts(page, "flow-high-area", 2)
        self.clean()

    def test_b6b_a_high_is_in_sight_in_its_spot(self):
        page = self.enter()
        self.ski_day(page, 1)
        self.kind(page, "anything")
        self.into(page, "Sample Volcano")
        self.into(page, "Sample Peak")
        warning = page.locator("[data-warning]")
        expect(warning).to_contain_text("High danger")
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        page.evaluate("scrollTo(0, 0)")
        words = warning.get_by_text("High danger").bounding_box()
        bar = page.locator("[data-sample-bar]").bounding_box()
        self.assertLess(words["y"] + words["height"], bar["y"], "the High needs a scroll")
        self.inspect(page)
        self.shot(page, "flow-high-first")
        for name in ("forecast", "notes"):
            self.part(page, name)
            expect(warning).to_be_visible()
        warning.get_by_role("button", name="Read the avalanche part").click()
        part = page.locator("#section-avalanche-name")
        expect(part).to_have_attribute("aria-expanded", "true")
        expect(part).to_be_focused()
        self.parts(page, "flow-high", 2)
        numbers = page.locator("[data-numbers]").bounding_box()
        self.assertLess(warning.bounding_box()["y"], numbers["y"])
        self.clean()

    def test_b7_desk_and_keyboard(self):
        page = self.enter(size=DESK)
        self.assertEqual(page.evaluate(self.PINS), [])
        self.inspect(page, 1440)
        self.shot(page, "desk-flow-home")
        self.kind(page, "anything")
        pin = page.locator("[data-pin=sample-crest]")
        pin.focus()
        page.keyboard.press("Enter")
        title = page.get_by_role("heading", level=1)
        expect(title).to_have_text("Sample Crest")
        expect(title).to_be_focused()
        self.assertEqual(page.evaluate(self.PINS), [])
        self.inspect(page, 1440)
        self.shot(page, "desk-flow-area")
        self.into(page, "Sample Meadow")
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        self.inspect(page, 1440)
        self.shot(page, "desk-flow-spot")
        how = page.get_by_role("button", name="How to read this view")
        for is_open in (False, True):
            if is_open:
                how.click()
                expect(page.get_by_text("Dashed line: way down")).to_be_visible()
            note = page.locator("[data-ground-note]").bounding_box()
            bar = page.locator("[data-sample-bar]").bounding_box()
            self.assertLessEqual(
                note["y"] + note["height"], bar["y"], f"the label covers the note, open: {is_open}"
            )
        how.click()
        name = page.locator("#section-avalanche-name")
        name.focus()
        page.keyboard.press("Enter")
        expect(name).to_have_attribute("aria-expanded", "true")
        expect(page.get_by_text("The cautions")).to_be_visible()
        name.evaluate("(e) => e.scrollIntoView({block: 'start'})")
        self.inspect(page, 1440)
        self.shot(page, "desk-flow-open")
        page.keyboard.press("Space")
        expect(name).to_have_attribute("aria-expanded", "false")
        self.ski_day(page, 2)
        page.get_by_role("button", name="Back to Sample Crest").click()
        self.shot(page, "desk-flow-no-call")
        page.get_by_role("button", name="Back to all areas").click()
        page.get_by_role("button", name="Resorts", exact=True).click()
        expect(page.get_by_role("region", name="All resorts")).to_be_visible()
        expect(page.get_by_text(self.LABEL)).to_have_count(0)  # it belongs to the other side
        self.clean()

    def test_b8_small_phone_on_the_preview_site(self):
        small = {**PHONE, "viewport": {"width": 320, "height": 640}}
        page = self.enter(size=small, site=1)
        self.inspect(page, 320)
        self.shot(page, "flow-small")
        self.assertEqual(page.evaluate(self.PINS), [])
        self.kind(page, "anything")
        self.into(page, "Sample Crest")
        self.inspect(page, 320)
        self.assertEqual(page.evaluate(self.PINS), [])
        self.into(page, "Sample Meadow")
        for name in ("avalanche", "forecast"):
            self.part(page, name)
            self.inspect(page, 320)
        self.shot(page, "flow-small-weather")
        self.clean()

    @staticmethod
    def edited(edit):
        """Puts an edit between the server and the page."""

        def before(page):
            def handle(route):
                data = route.fetch().json()
                edit(data)
                route.fulfill(json=data)

            page.route("**" + backcountry_sample.PATH, handle)

        return before

    def all_hidden(self, page):
        """No level, class or rank is left, and the weather and the notes stay."""
        self.kind(page, "anything")
        for place in ("Sample Crest", "Sample Volcano"):
            self.into(page, place)
            text = page.locator("main").inner_text()
            for words in ("published danger", "Considerable", "Challenging terrain", "Rank "):
                self.assertNotIn(words, text)
            expect(page.locator("[data-danger]")).to_have_count(0)
            expect(page.locator("[data-place]").first).to_contain_text("Climb")
            self.assertTrue(page.evaluate(self.LABEL_ON_TOP))
            page.get_by_role("button", name="Back to all areas").click()

    def test_b9_clock_end_and_silence(self):
        def nine_minutes_off(data):
            at = datetime.fromisoformat(data["server_time"]) - timedelta(minutes=9)
            data["server_time"] = at.isoformat()

        page = self.enter(before=self.edited(nine_minutes_off))
        expect(page.get_by_text("check the clock of this device")).to_be_visible()
        self.shot(page, "flow-clock")
        self.all_hidden(page)
        self.clean()

        def ends_now(data):
            data["days"][0]["good_until"] = data["server_time"]

        page = self.enter(before=self.edited(ends_now))
        expect(page.locator("[data-call]")).to_contain_text("have ended")
        self.shot(page, "flow-ended")
        self.all_hidden(page)
        self.clean()

        def silent(page):
            page.route("**" + backcountry_sample.PATH, lambda route: route.fulfill(status=503))

        page = self.enter(before=silent, waits=False)
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
        self.assertTrue(page.evaluate(self.LABEL_ON_TOP))
        self.shot(page, "flow-failed")
        self.clean(("503",))

    def test_b10_one_gap_and_the_order_is_gone(self):
        def drop(data):
            del data["days"][4]["ranked"][0]["sources_not_read"]

        page = self.enter(before=self.edited(drop))
        self.kind(page, "anything")
        self.ski_day(page, 4)
        self.into(page, "Sample Hills")
        expect(page.get_by_text(re.compile("^Rank "))).to_have_count(0)
        expect(page.get_by_text("We cannot say how many").first).to_be_visible()
        self.inspect(page)
        self.clean()

    def to_the_mountain(self, page, has_view=True):
        """To a spot with its view. Gives the canvas that gets the fingers."""
        self.kind(page, "anything")
        self.into(page, "Sample Crest")
        self.into(page, "Sample Meadow")
        if has_view:
            self.to_the_middle(page)
        return page.locator("[data-spot-map] canvas").last

    @staticmethod
    def to_the_middle(page):
        """On a phone the view starts at the lower edge, where nothing can touch it."""
        page.locator("[data-spot-map]").evaluate("e => e.scrollIntoView({ block: 'center' })")

    @staticmethod
    def fingers(page, *ways):
        """Real touches. Each way is a start and an end, and all fingers move together."""
        line = page.context.new_cdp_session(page)
        for step in range(11):
            points = [
                {"x": x + (to_x - x) * step / 10, "y": y + (to_y - y) * step / 10, "id": i}
                for i, ((x, y), (to_x, to_y)) in enumerate(ways)
            ]
            kind = "touchMove" if step else "touchStart"
            line.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})
            page.wait_for_timeout(30)
        line.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        line.detach()

    @staticmethod
    def drag(page, canvas, far):
        box = canvas.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + far, y, steps=8)
        page.mouse.up()

    def test_b11_the_mountain_turns_and_loads_late(self):
        asked = []
        page = self.enter(before=lambda p: p.on("request", lambda r: asked.append(r.url)))

        def late():
            return [u for u in asked if "/land/" in u or "spot-mountain" in u]

        self.kind(page, "anything")
        self.into(page, "Sample Crest")
        page.wait_for_load_state("networkidle")
        self.assertEqual(late(), [], "it loads before somebody opens a spot")
        self.into(page, "Sample Meadow")
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        for part in ("spot-mountain", "/land/index.json", "/land/meadow.json", "/land/meadow.bin"):
            self.assertTrue(any(part in u for u in late()), part)

        self.to_the_middle(page)
        canvas = page.locator("[data-spot-map] canvas").last
        north = page.get_by_role("button", name="The needle shows north")
        back = page.get_by_role("button", name="Back to the first view")
        expect(north).to_be_visible()
        self.drag(page, canvas, 120)
        expect(back).to_be_visible()
        self.shot(page, "flow-3d-turned")
        back.click()
        expect(north).to_be_visible()
        for _ in range(2):
            page.get_by_role("button", name="Zoom in").click()
        expect(back).to_be_visible()
        page.get_by_role("button", name="Zoom out").click()
        back.click()
        expect(north).to_be_visible()
        canvas.focus()
        page.keyboard.press("ArrowRight")
        expect(back).to_be_visible()
        page.keyboard.press("0")
        expect(north).to_be_visible()

        box = canvas.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        self.fingers(page, ((x - 50, y), (x + 60, y)))
        expect(back).to_be_visible()
        back.click()
        expect(north).to_be_visible()
        self.fingers(page, ((x - 30, y), (x - 110, y)), ((x + 30, y), (x + 100, y)))
        expect(back).to_be_visible()
        back.click()
        expect(north).to_be_visible()
        # Away from the top, so that the page has room to move.
        page.evaluate("scrollTo(0, 180)")
        box = canvas.bounding_box()
        y = box["y"] + box["height"] / 2
        before = page.evaluate("scrollY")
        self.fingers(page, ((x, y - 60), (x, y + 120)))
        page.wait_for_function("y => scrollY < y - 50", arg=before)
        expect(north).to_be_visible()
        self.inspect(page)
        self.clean()

    def test_b15_the_list_and_the_lines_are_one_choice(self):
        page = self.enter()
        canvas = self.to_the_mountain(page)
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        rows = page.get_by_role("group", name="Routes").get_by_role("button")
        expect(rows).to_have_count(3)
        expect(rows.nth(2)).to_contain_text("Our sketch")
        expect(rows.filter(has_text="Our sketch")).to_have_count(1)

        def pressed():
            return [i for i in range(3) if rows.nth(i).get_attribute("aria-pressed") == "true"]

        self.assertEqual(pressed(), [0])
        seen = set()
        for i in range(3):
            if i:
                rows.nth(i).click()
            self.assertEqual(pressed(), [i])
            self.to_the_middle(page)
            page.wait_for_timeout(500)
            seen.add(canvas.screenshot())
            if i == 2:
                self.shot(page, "flow-3d-list")
        self.assertEqual(len(seen), 3, "the picture stays the same after a tap in the list")
        rows.nth(2).click()
        self.assertEqual(pressed(), [])

        self.to_the_middle(page)
        box, hit = canvas.bounding_box(), set()
        for down in range(8, 19):
            for right in range(2, 17):
                x, y = box["x"] + box["width"] * right / 20, box["y"] + box["height"] * down / 20
                page.mouse.click(x, y)
                hit |= set(pressed())
        self.assertEqual(hit, {0, 1, 2}, "a tap on a line does not choose its row")
        page.mouse.click(box["x"] + 20, box["y"] + 12)
        self.assertEqual(pressed(), [], "a tap on the sky keeps a route")
        self.inspect(page)
        self.clean()

    def test_b12_the_wheel_belongs_to_the_page_until_a_click(self):
        page = self.enter(size=DESK)
        canvas = self.to_the_mountain(page)
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        north = page.get_by_role("button", name="The needle shows north")
        back = page.get_by_role("button", name="Back to the first view")
        box = canvas.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.wheel(0, -240)
        page.wait_for_timeout(1000)
        expect(north).to_be_visible()
        self.drag(page, canvas, 260)
        expect(back).to_be_visible()
        self.shot(page, "desk-flow-3d-turned")
        back.click()
        expect(north).to_be_visible()
        canvas.focus()
        box = canvas.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.wheel(0, -240)
        expect(back).to_be_visible()
        self.clean()

    def test_b13_a_device_that_cannot_draw_gets_words(self):
        page = self.enter(query="")
        self.to_the_mountain(page)
        expect(page.get_by_text("3D is slow on this device.")).to_be_visible(timeout=60_000)
        lines = page.locator("[data-section=route] [data-line]")
        expect(lines).to_have_count(0)
        self.inspect(page)
        self.shot(page, "flow-3d-slow")
        page.get_by_role("button", name="Open the 3D mountain").click()
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        self.assertEqual(
            page.evaluate("document.activeElement.getAttribute('role')"), "application"
        )
        expect(lines).to_have_count(3)
        self.clean(["CONTEXT_LOST"])

        no_chip = """const real = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (kind, ...more) {
          return kind === "webgl2" ? null : real.call(this, kind, ...more);
        };"""
        page = self.enter(before=lambda p: p.add_init_script(no_chip))
        self.to_the_mountain(page)
        expect(page.get_by_text("This browser cannot draw the 3D mountain.")).to_be_visible()
        expect(page.locator("[data-section=route] [data-line]")).to_have_count(0)
        expect(page.get_by_role("button", name="Zoom in")).to_have_count(0)
        self.inspect(page)
        self.shot(page, "flow-3d-none")
        expect(page.get_by_text("Turn around").first).to_be_visible()
        self.clean(["no 3D view", "WebGL"])

    def test_b14_no_ground_and_an_old_answer(self):
        def old(data):
            del data["land"]
            for place in data["places"]:
                for route in place["routes"]:
                    del route["miles_up"]
                    route["winter_access"]["closures"] = [
                        {
                            "name": "Sample Road",
                            "from": "11-01",
                            "until": "05-15",
                            "url": "https://example.org/road",
                        }
                    ]

        page = self.enter(before=self.edited(old))
        self.to_the_mountain(page, has_view=False)
        expect(page.get_by_text("No 3D view yet")).to_be_visible()
        expect(page.locator("[data-section=there]")).to_contain_text("1 closed road")
        panel = self.part(page, "there")
        expect(
            panel.get_by_text("Sample Road is closed from November 1 to May 15").first
        ).to_be_visible()
        self.inspect(page)
        self.clean()

        def gone(page):
            page.route("**/land/**", lambda route: route.fulfill(status=503))

        page = self.enter(before=gone)
        self.to_the_mountain(page)
        expect(page.get_by_text("The map did not load. Try again later.")).to_be_visible()
        self.inspect(page)
        self.clean(["503"])

    def test_b15_no_ground_without_its_source(self):
        def ground(sources):
            def handle(route):
                about = route.fetch().json()
                about.pop("ground_sources")
                route.fulfill(json=about | sources)

            return lambda page: page.route("**/land/meadow.json", handle)

        for sources in ({}, {"ground_sources": []}, {"ground_sources": [{"title": " "}]}):
            with self.subTest(sources=sources):
                page = self.enter(before=ground(sources))
                self.to_the_mountain(page)
                why = "No 3D view: nobody named the source of this ground."
                expect(page.get_by_text(why)).to_be_visible()
                expect(page.locator("[data-spot-map] canvas")).to_have_count(0)
                expect(page.locator("[data-section=route] [data-line]")).to_have_count(0)
                self.inspect(page)
                self.clean()

        named = [
            {"title": "Sample survey", "url": "https://example.org/survey"},
            {"title": "Sample photos", "url": "http://example.org/photos"},
            {"title": "Sample notes", "url": 5},
        ]
        page = self.enter(before=ground({"ground_sources": named}))
        self.to_the_mountain(page)
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        items = page.get_by_role("list", name="Sources of the ground").get_by_role("listitem")
        expect(items).to_have_count(3)
        expect(items.first.get_by_role("link")).to_have_attribute("href", named[0]["url"])
        for n, title in ((1, "Sample photos"), (2, "Sample notes")):
            expect(items.nth(n)).to_have_text("Ground: " + title)
            expect(items.nth(n).get_by_role("link")).to_have_count(0)
        self.inspect(page)
        self.clean()

    def test_b16_the_view_of_the_resorts_draws_no_spot(self):
        for more in ({"routes": []}, {"ground_sources": [{"title": "Sample survey"}]}):

            def spot(page, more=more):
                def handle(route):
                    if route.request.url.endswith("/index.json"):
                        return route.fallback()
                    return route.fulfill(json=route.fetch().json() | more)

                page.route("**/mountains/*.json", handle)

            with self.subTest(more=more):
                page = self.open(before=spot)
                expect(page.get_by_text("We have no map of this resort yet.")).to_be_visible()
                expect(page.locator("[data-map] canvas")).to_have_count(0)
                self.clean()

    def test_b17_no_call_names_the_center_of_a_place_with_gaps(self):
        north = {"center": "Sample North Center", "url": "https://example.org/north"}

        def stopped(data):
            day = data["days"][4]
            day["not_ranked"] += [x | {"rank": None} for x in day["ranked"]]
            day["ranked"] = []
            day["call"] |= {"text": "No call for this day", "sources": [north]}

        page = self.enter(before=self.edited(stopped))
        self.ski_day(page, 4)
        call = page.locator("[data-call]")
        expect(call.get_by_role("heading")).to_have_text("No call for this day")
        link = call.get_by_role("link", name=north["center"])
        expect(link).to_have_attribute("href", north["url"])
        self.inspect(page)
        self.parts(page, "flow-no-call-gaps", 1)
        self.clean()

    # The screen "Resort or backcountry?". The server makes each call from its sample days.
    DAY_PATH = "**/api/day-call-sample"

    def decide(self, size=PHONE, before=None):
        """Goes in from the resorts, through the button."""
        self.at = self.invented[0]
        page = self.open(size=size, before=before)
        page.locator("[data-cant-decide]").click()
        self.expect_screen(page)
        return page

    @staticmethod
    def expect_screen(page):
        title = page.get_by_role("heading", level=1)
        expect(title).to_have_text("Resort or backcountry?")
        expect(title).to_be_focused()
        expect(page.locator("[data-side]")).to_have_attribute("data-side", "none")

    def ask(self, page, town, day, limit, kind, gear="Yes, everyone"):
        page.get_by_label("Driving from").select_option(town)
        page.get_by_label("Longest drive").select_option(str(limit))
        page.get_by_label("Kind of day").select_option(kind)
        self.ski_day(page, day)
        if gear:
            page.locator("[data-gear]").get_by_role("radio", name=gear).click()

    @staticmethod
    def call_is(page, call, headline=None):
        part = page.locator("[data-day-call]")
        # An ended rating is found by a look each second, and the time of the server has whole seconds.
        expect(part).to_have_attribute("data-day-call", call, timeout=12_000)
        if headline:
            expect(part.get_by_role("heading")).to_have_text(headline)
        return part

    def weigh(self, page, factor, choice):
        """Opens what matters when it is closed, and takes one choice."""
        part = page.locator("[data-section=weights]")
        head = part.get_by_role("button", name=re.compile("^What matters to your group"))
        if head.get_attribute("aria-expanded") == "false":
            head.click()
        page.locator(f"[data-weight={factor}]").get_by_role(
            "radio", name=choice, exact=True
        ).click()

    def look_at_day(self, page, width=390):
        self.inspect(page, width)
        text = page.inner_text("main")
        self.assertNotRegex(text, r"(?i)winner|crowd")
        self.assertEqual([f for f in page.evaluate(self.CONTRAST) if f[1] < 4.5], [])

    @staticmethod
    def day_edit(edit):
        """Edits the answer of the server, and keeps the time of the server."""

        def handle(route):
            reply = route.fetch()
            data, headers = reply.json(), {"Date": reply.headers["date"]}
            edit(data, headers)
            route.fulfill(json=data, headers=headers)

        return lambda page: page.route(NextPage.DAY_PATH, handle)

    def test_d1_the_way_in_from_both_sides_and_back(self):
        self.at = self.invented[0]
        page = self.open()
        button = page.locator("[data-cant-decide]")
        expect(button).to_contain_text(
            re.compile(r"Can’t decide\? Resort or backcountry on \w+day$")
        )
        first = page.get_by_role("heading", level=1).inner_text()
        self.shot(page, "day-way-resorts")
        button.click()
        self.expect_screen(page)
        self.assertTrue(page.url.endswith("#day"))
        expect(page.locator("[aria-current=page]")).to_have_count(0)
        self.look_at_day(page)
        page.go_back()
        expect(page.get_by_role("heading", level=1)).to_have_text(first)
        self.other_side(page)
        expect(page.get_by_role("heading", level=1)).to_have_text("Backcountry")
        self.shot(page, "day-way-backcountry")
        self.inspect(page)
        page.locator("[data-cant-decide]").click()
        self.expect_screen(page)
        page.go_back()
        expect(page.get_by_role("heading", level=1)).to_have_text("Backcountry")
        page.locator("[data-cant-decide]").click()
        self.expect_screen(page)
        sides = page.get_by_role("navigation", name="Resorts or backcountry")
        expect(sides.get_by_role("button")).to_have_count(2)
        sides.get_by_role("button", name="Resorts").click()
        expect(page.get_by_role("heading", level=1)).to_have_text(first)
        self.clean()

    def test_d2_a_clear_call_for_each_side_and_a_close_one(self):
        page = self.decide()
        self.ask(page, "city", 0, 240, "gentler")
        self.weigh(page, "drive", "Matters a lot")
        part = self.call_is(page, "backcountry", "Backcountry day")
        expect(part).to_contain_text("Read the official avalanche forecast before you go.")
        # The rating has its word, its center, its time and its link.
        danger = page.locator("[data-day-danger]")
        expect(danger).to_contain_text("Moderate")
        expect(danger).to_contain_text("published danger")
        expect(danger).to_contain_text(re.compile(r"Valid \w{3} 6 PM to \w{3} 6 PM"))
        # A long name in a narrow column takes two lines. The time stands below both.
        touch = """(all) => all.filter((a) => {
          const text = document.createRange();
          text.selectNodeContents(a.firstChild);
          return a.parentElement.nextElementSibling.getBoundingClientRect().top
            < text.getBoundingClientRect().bottom;
        }).length"""
        self.assertEqual(page.locator("[data-day-danger] a").evaluate_all(touch), 0)
        link = danger.get_by_role("link", name="Sample Avalanche Center")
        expect(link.first).to_have_attribute("href", "https://example.org/sample-forecast")
        facts = page.locator("[data-fact]")
        self.assertEqual(
            facts.evaluate_all("all => all.map((f) => f.dataset.fact)"),
            [
                "new_snow",
                "drive",
                "wind",
                "avalanche_danger",
                "weekend_or_holiday",
                "ticket_cost",
            ],
        )
        expect(page.locator("[data-sides]")).to_contain_text("Your drive: 1 h 10")
        expect(page.locator("[data-fitting]")).to_contain_text(
            "Closest does not always mean best."
        )
        self.look_at_day(page)
        page.get_by_role("button", name=re.compile("^What matters to your group")).click()
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "day-go")
        self.parts(page, "day-go", 2)
        # To the tour of the answer, and back to the same question.
        page.get_by_role("button", name="See this tour").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Sample Hut")
        page.go_back()
        self.call_is(page, "backcountry", "Backcountry day")
        self.ask(page, "town", 4, 180, "gentler")
        self.call_is(page, "resort", "Resort day")
        self.look_at_day(page)
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "day-resort")
        self.weigh(page, "drive", "Matters")
        self.ask(page, "city", 4, 180, "gentler")
        self.call_is(page, "close", "Too close to call")
        self.look_at_day(page)
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "day-close")
        self.clean()

    def test_d3_high_has_no_tour(self):
        page = self.decide()
        for town, word, name in (("city", "High", "day-high"), ("town", "Extreme", "day-extreme")):
            with self.subTest(word=word):
                self.ask(page, town, 3, 240, "any")
                part = self.call_is(page, "resort", "Resort day")
                expect(part).to_contain_text("so the app offers no tour for this day")
                danger = page.locator("[data-day-danger]")
                expect(danger).to_contain_text(re.compile("^" + word))
                # Before the question on gear, and in sight with no scroll.
                page.evaluate("scrollTo(0, 0)")
                expect(danger).to_be_in_viewport(ratio=1)
                top = danger.bounding_box()["y"]
                self.assertLess(top, page.locator("[data-gear]").bounding_box()["y"])
                expect(
                    danger.get_by_role("link", name="Sample Avalanche Center").first
                ).to_be_visible()
                expect(page.locator("[data-sides]")).not_to_contain_text("tour")
                expect(page.locator("[data-fitting], [data-scale]")).to_have_count(0)
                expect(page.get_by_role("button", name="See this tour")).to_have_count(0)
                self.look_at_day(page)
                page.evaluate("scrollTo(0, 0)")
                self.shot(page, name)
        self.clean()

    def test_d4_without_a_rating_it_is_never_a_go(self):
        page = self.decide()
        self.ask(page, "harbor", 1, 240, "any")
        no_rating = "The app has no usable avalanche rating for this tour, so this is not a go."
        for name in ("possible", "no-rating"):
            with self.subTest(name=name):
                if name == "possible":
                    self.call_is(page, "close", "Too close to call")
                    warning = page.locator("[data-fact=avalanche_danger]")
                    expect(warning).to_contain_text("A High may apply here too. We cannot tell.")
                else:
                    self.ask(page, "town", 0, 180, "gentler")
                    self.call_is(
                        page, "backcountry_if", "Backcountry only if the avalanche danger allows it"
                    )
                page.evaluate("scrollTo(0, 0)")
                # In sight with no tap and no scroll.
                conditions = page.locator("[data-conditions]")
                expect(conditions).to_contain_text(no_rating)
                expect(conditions).to_be_in_viewport(ratio=1)
                expect(page.locator("[data-day-call]")).to_contain_text(
                    re.compile("only if the avalanche danger allows it")
                )
                # No level of our own, and the way to the official forecast.
                expect(page.locator("[data-danger]")).to_have_count(0)
                danger = page.locator("[data-day-danger]")
                expect(danger.get_by_role("link", name="Official forecast")).to_be_visible()
                expect(danger).not_to_contain_text("published danger")
                self.look_at_day(page)
                page.evaluate("scrollTo(0, 0)")
                self.shot(page, "day-" + name)
                if name == "possible":
                    self.parts(page, "day-possible", 1)
        self.clean()

    def test_d5_considerable_has_its_warning(self):
        page = self.decide()
        self.ask(page, "town", 0, 240, "any")
        self.call_is(page, "resort", "Resort day")
        fact = page.locator("[data-fact=avalanche_danger]")
        expect(fact.locator("[data-danger]")).to_have_attribute("data-danger", "3")
        expect(fact).to_contain_text("Against it")
        with page.expect_response(self.DAY_PATH) as reply:
            page.reload()
        said = [w["text"] for w in reply.value.json()["warnings"]]
        self.assertTrue(said)
        for text in said:
            expect(page.locator("main")).to_contain_text(text)
        self.ask(page, "town", 0, 240, "any")
        self.look_at_day(page)
        self.parts(page, "day-considerable", 1)
        self.clean()

    def test_d6_gear_is_asked_for_each_day_and_stays_on_the_phone(self):
        asked = []

        def before(page):
            page.on(
                "request",
                lambda r: "day-call" in r.url and asked.append((r.url, json.loads(r.post_data))),
            )

        page = self.decide(before=before)
        self.ask(page, "city", 0, 240, "gentler", gear=None)
        need = "Backcountry only if everyone has avalanche gear and training"
        self.call_is(page, "backcountry_if", need)
        page.evaluate("scrollTo(0, 0)")
        expect(page.locator("[data-conditions]")).to_be_in_viewport(ratio=1)
        self.look_at_day(page)
        self.shot(page, "day-gear")
        self.assertIsNone(asked[-1][1]["group"]["gear_and_training"])
        gear = page.locator("[data-gear]")
        gear.get_by_role("radio", name="Yes, everyone").click()
        self.call_is(page, "backcountry", "Backcountry day")
        self.ski_day(page, 4)
        expect(gear.locator("[role=radio][aria-checked=true]")).to_have_count(0)
        expect(page.locator("[data-day-call]")).not_to_have_attribute(
            "data-day-call", "backcountry"
        )
        self.ski_day(page, 0)
        self.call_is(page, "backcountry", "Backcountry day")
        gear.get_by_role("radio", name="No", exact=True).click()
        part = self.call_is(page, "resort", "Resort day")
        expect(part).to_contain_text("Someone in the group has no avalanche gear or no training")
        expect(page.get_by_role("button", name="See this tour")).to_have_count(0)
        self.look_at_day(page)
        self.assertEqual({url for url, _ in asked}, {self.at + "/api/day-call-sample"})
        self.clean()

    def test_d7_settings_stay_on_the_phone_and_a_link_carries_them(self):
        def before(page):
            page.add_init_script(
                "Object.defineProperty(navigator, 'clipboard', { value: {"
                "writeText: async (t) => { if (window.noCopy) throw new Error(); window.copied = t; } } })"
            )

        page = self.decide(before=before)
        counts = page.locator("[data-section=weights]")
        expect(counts).to_contain_text("Counts: new snow, drive, wind, avalanche danger")
        self.weigh(page, "new_snow", "Matters a lot")
        self.weigh(page, "ticket_cost", "Matters")
        expect(page.locator("[data-weight=avalanche_danger] [role=radio]")).to_have_count(2)
        page.locator("[data-passes]").get_by_role("button", name="Sample Hill Resort").click()
        page.locator("[data-gear]").get_by_role("radio", name="Yes, everyone").click()
        self.look_at_day(page)
        page.evaluate("document.querySelector('[data-section=weights]').scrollIntoView()")
        self.shot(page, "day-weights")
        page.set_viewport_size({"width": 390, "height": 1600})
        page.evaluate("document.querySelector('[data-section=weights]').scrollIntoView()")
        self.shot(page, "day-weights-all")
        page.set_viewport_size(PHONE["viewport"])
        page.get_by_role("button", name="Copy a link with these settings").click()
        expect(page.get_by_text("Link copied.")).to_be_visible()
        link = page.evaluate("copied")
        weights = "new_snow=a_lot&drive=matters&wind=matters&avalanche_danger=matters"
        rest = "&weekend_or_holiday=no&ticket_cost=matters&passes=sample-hill"
        self.assertEqual(link, self.at + "/next/#day?" + weights + rest)
        page.evaluate("window.noCopy = true")
        self.weigh(page, "wind", "Matters a lot")
        page.get_by_role("button", name="Copy a link with these settings").click()
        now = link.replace("wind=matters", "wind=a_lot")
        expect(page.get_by_label("The link")).to_have_value(now)
        page.reload()
        self.expect_screen(page)
        expect(counts).to_contain_text(
            "Counts: new snow (a lot), drive, wind (a lot), avalanche danger"
        )
        gear = page.locator("[data-gear]").get_by_role("radio", name="Yes, everyone")
        expect(gear).to_have_attribute("aria-checked", "true")
        kept = page.evaluate("localStorage.getItem('ski.daycall')")

        # A link of somebody else. It changes nothing on this phone before a yes.
        page.goto(self.at + "/next/#day?drive=a_lot&wind=no&passes=")
        came = page.get_by_role("region", name="Settings of a link")
        expect(came).to_be_visible()
        # What is not in the link stays as the person has it.
        mixed = "Counts: new snow (a lot), drive (a lot), avalanche danger, ticket cost"
        expect(counts).to_contain_text(mixed)
        self.weigh(page, "drive", "Matters")
        self.look_at_day(page)
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "day-link")
        self.assertEqual(page.evaluate("localStorage.getItem('ski.daycall')"), kept)
        came.get_by_role("button", name="Use mine").click()
        expect(came).to_have_count(0)
        self.assertTrue(page.url.endswith("#day"))
        expect(counts).to_contain_text(
            "Counts: new snow (a lot), drive, wind (a lot), avalanche danger"
        )
        page.goto(self.at + "/next/#day?drive=a_lot&wind=no&passes=")
        came.get_by_role("button", name="Keep these").click()
        expect(came).to_have_count(0)
        self.assertNotEqual(page.evaluate("localStorage.getItem('ski.daycall')"), kept)
        expect(gear).to_have_attribute("aria-checked", "true")
        page.reload()
        expect(counts).to_contain_text(mixed)
        self.clean()

    def test_d7b_a_link_with_nothing_valid_changes_nothing(self):
        page = self.decide()
        self.weigh(page, "wind", "Matters a lot")
        passes = page.locator("[data-passes]")
        passes.get_by_role("button", name="Sample Hill Resort").click()
        kept = page.evaluate("localStorage.getItem('ski.daycall')")
        for link in ("new_snow=huge", "passes=<b>", "wind=&avalanche_danger=no"):
            with self.subTest(link=link):
                page.goto(self.at + "/next/#places")
                page.goto(self.at + "/next/?detail=medium&again=1#day?" + link)
                self.expect_screen(page)
                expect(page.get_by_role("region", name="Settings of a link")).to_have_count(0)
                expect(page.locator("[data-section=weights]")).to_contain_text("wind (a lot)")
                self.weigh(page, "wind", "Matters a lot")
                own = passes.get_by_role("button", name="Sample Hill Resort")
                expect(own).to_have_attribute("aria-pressed", "true")
                none = passes.get_by_role("button", name="No pass")
                expect(none).to_have_attribute("aria-pressed", "false")
                self.assertEqual(page.evaluate("localStorage.getItem('ski.daycall')"), kept)
        self.clean()

    def test_d8_missing_weather(self):
        def no_weather(data, headers):
            """As the server writes it when no forecast has the day."""
            none = {"value": None, "unit": None, "text": None}
            for fact in data["facts"]:
                if fact["factor"] in ("new_snow", "wind"):
                    fact |= {"side": None, "size": 0, "missing": True, "resort": none, "tour": none}
                    fact["text"] = "Not known for this day."
                if fact["factor"] == "drive":
                    fact |= {"side": None, "size": 0, "missing": True, "tour": none}
                    fact["text"] = "Not known for this day."
            data["tour"]["drive_min"] = None
            data["tour"]["drive_not_known"] = 2

        page = self.decide(before=self.day_edit(no_weather))
        self.ask(page, "city", 4, 180, "gentler")
        self.call_is(page, "close", "Too close to call")
        for factor in ("new_snow", "wind"):
            fact = page.locator(f"[data-fact={factor}]")
            self.assertEqual(fact.inner_text().count("not known"), 2)
            expect(fact).to_contain_text("Not known for this day.")
            expect(fact).not_to_contain_text("Edge")
        expect(page.locator("[data-sides]")).to_contain_text("Your drive: not known")
        expect(page.locator("[data-fitting]")).to_contain_text(
            "2 more with no known drive, so not compared"
        )
        self.look_at_day(page)
        self.parts(page, "day-weather", 1)
        self.clean()

    def test_d8b_old_data_has_its_warnings(self):
        older = "The forecasts of the tours are older than the ones of the resorts."
        ages = "The time of a forecast is not right, so its age is not known."

        def old(data, headers):
            codes = {"tours_older": older, "time_not_right": ages}
            data["warnings"] += [{"code": c, "text": t} for c, t in codes.items()]

        page = self.decide(before=self.day_edit(old))
        self.ask(page, "city", 4, 180, "gentler")
        for text in (older, ages):
            expect(page.locator("main")).to_contain_text(text)
        self.assertNotRegex(page.inner_text("main"), r"\d+ (hours|minutes) (old|ago)")
        self.look_at_day(page)
        page.get_by_text(older).scroll_into_view_if_needed()
        self.shot(page, "day-old")
        self.clean()

    def test_d9_no_answer_wrong_clock_and_an_ended_rating(self):
        page = self.decide(before=lambda p: p.route(self.DAY_PATH, lambda r: r.fulfill(status=503)))
        part = self.call_is(page, "failed", "No answer")
        expect(page.locator("[data-danger], [data-sides], [data-fact]")).to_have_count(0)
        self.look_at_day(page)
        self.shot(page, "day-failed")
        page.unroute(self.DAY_PATH)
        part.get_by_role("button", name="Try again").click()
        expect(part).not_to_have_attribute("data-day-call", "failed")
        expect(part).not_to_have_attribute("data-day-call", "loading")
        self.clean(["503"])

        def nine_minutes_off(data, headers):
            at = datetime.now(UTC) + timedelta(minutes=9)
            headers["Date"] = at.strftime("%a, %d %b %Y %H:%M:%S GMT")

        def no_time(data, headers):
            del headers["Date"]

        def ends_now(data, headers):
            data["good_until"] = (datetime.now(UTC) + timedelta(seconds=2)).isoformat()

        def broken(data, headers):
            data["danger"]["credits"] = []
            data["schema"] = 2

        ended = ("ended", "This answer has ended", "day-ended")
        clock = ("clock", "Check the clock of this device", "day-clock")
        for edit, (state, headline, name) in (
            (nine_minutes_off, clock),
            (no_time, clock),
            (ends_now, ended),
            (broken, ("failed", "No answer", "day-failed")),
        ):
            with self.subTest(edit=edit.__name__):
                page = self.decide(before=self.day_edit(edit))
                self.ask(page, "city", 0, 240, "gentler")
                self.call_is(page, state, headline)
                expect(page.locator("[data-danger], [data-sides], [data-fact]")).to_have_count(0)
                expect(page.locator("[data-high-before]")).to_have_count(0)
                self.assertNotRegex(page.inner_text("main"), "Backcountry day|Moderate")
                self.look_at_day(page)
                page.evaluate("scrollTo(0, 0)")
                self.shot(page, name)
                # A High, or a place where one may apply, never goes away without a word.
                for question in (("city", 3, 240, "any"), ("harbor", 1, 240, "any")):
                    self.ask(page, *question)
                    self.call_is(page, state, headline)
                    self.high_before(page)
                    expect(page.locator("[data-danger]")).to_have_count(0)
                self.look_at_day(page)
                page.evaluate("scrollTo(0, 0)")
                if state == "clock":
                    self.shot(page, "day-clock-high")
                self.clean()

    @staticmethod
    def high_before(page, is_other=False, url="https://example.org/sample-forecast"):
        high = page.locator("[data-high-before]")
        before = "With other drive limits the rating was" if is_other else "The rating before was"
        expect(high).to_contain_text(
            before + " High, or may have been. Read the official forecast."
        )
        link = high.get_by_role("link", name="Official forecast")
        expect(link).to_have_attribute("href", url)

    def kept_high(self, page):
        """The last rating with its level, center, link and time, and no call."""
        self.call_is(page, "failed", "No answer")
        high = page.locator("[data-high-before]")
        expect(high).to_contain_text("No newer answer yet. The last one for this day had:")
        expect(high.locator("[data-danger]")).to_have_attribute("data-danger", "4")
        expect(high).to_contain_text("High")
        expect(high).to_contain_text(re.compile(r"Valid \w{3} 6 PM to \w{3} 6 PM"))
        link = high.get_by_role("link", name="Sample Avalanche Center")
        expect(link.first).to_have_attribute("href", "https://example.org/sample-forecast")

    def no_network(self, page):
        page.route(self.DAY_PATH, lambda route: route.fulfill(status=503))

    def test_d9b_a_failed_read_does_not_end_a_high(self):
        page = self.decide(before=lambda p: p.clock.install())
        self.ask(page, "city", 3, 240, "any")
        self.call_is(page, "resort", "Resort day")
        expect(page.locator("[data-high-before]")).to_have_count(0)
        self.no_network(page)
        page.clock.run_for(11 * 60_000)
        self.kept_high(page)
        # Also after the next read fails too.
        page.get_by_role("button", name="Try again").click()
        self.kept_high(page)
        self.clean(["503"])

    def test_d9c_a_high_stays_when_the_settings_change_and_the_read_fails(self):
        page = self.decide()
        self.ask(page, "city", 3, 240, "any", gear=None)
        self.call_is(page, "resort", "Resort day")
        self.no_network(page)
        before = page.locator("[data-high-before]")
        page.locator("[data-gear]").get_by_role("radio", name="Yes, everyone").click()
        self.kept_high(page)
        self.look_at_day(page)
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "day-high-kept")
        self.weigh(page, "new_snow", "Matters a lot")
        self.kept_high(page)
        page.locator("[data-passes]").get_by_role("button", name="Sample Hill Resort").click()
        self.kept_high(page)
        page.get_by_label("Longest drive").select_option("300")
        self.kept_high(page)
        # Never on another day, at another start or for another kind of tour. And it is there again after.
        for change, back in (
            (lambda: self.ski_day(page, 0), lambda: self.ski_day(page, 3)),
            (
                lambda: page.get_by_label("Driving from").select_option("town"),
                lambda: page.get_by_label("Driving from").select_option("city"),
            ),
            (
                lambda: page.get_by_label("Kind of day").select_option("gentler"),
                lambda: page.get_by_label("Kind of day").select_option("any"),
            ),
        ):
            change()
            self.call_is(page, "failed", "No answer")
            expect(before).to_have_count(0)
            expect(page.locator("[data-danger]")).to_have_count(0)
            back()
            self.kept_high(page)
        # A good answer takes its place.
        page.unroute(self.DAY_PATH)
        page.get_by_role("button", name="Try again").click()
        self.call_is(page, "resort", "Resort day")
        expect(before).to_have_count(0)
        self.clean(["503"])

        def calm(data, headers):
            data |= {"call": "resort", "reason": "compared", "warnings": []}
            data["danger"] |= {"state": "ranked", "level": 2, "word": "Moderate"}

        self.day_edit(calm)(page)
        self.weigh(page, "new_snow", "Matters")
        expect(page.locator("[data-danger='2']").first).to_be_visible()
        self.call_is(page, "resort", "Resort day")
        page.unroute(self.DAY_PATH)
        self.no_network(page)
        self.weigh(page, "new_snow", "Matters a lot")
        self.call_is(page, "failed", "No answer")
        expect(before).to_have_count(0)
        self.clean(["503"])

    def test_d9d_a_kept_high_ends_with_its_time(self):
        def ends_soon(data, headers):
            data["good_until"] = (datetime.now(UTC) + timedelta(seconds=90)).isoformat()

        page = self.decide(before=lambda p: (p.clock.install(), self.day_edit(ends_soon)(p)) and None)
        self.ask(page, "city", 3, 240, "any", gear=None)
        self.call_is(page, "resort", "Resort day")
        page.unroute(self.DAY_PATH)
        self.no_network(page)
        page.locator("[data-gear]").get_by_role("radio", name="Yes, everyone").click()
        self.kept_high(page)
        page.clock.run_for(3 * 60_000)
        self.call_is(page, "failed", "No answer")
        expect(page.locator("[data-high-before], [data-danger]")).to_have_count(0)
        self.clean(["503"])

    def test_d9e_an_answer_with_no_list_of_credits_does_not_break_the_screen(self):
        def no_credits(data, headers):
            data["danger"]["credits"] = None

        page = self.decide(before=self.day_edit(no_credits))
        self.ask(page, "harbor", 1, 240, "any")
        self.call_is(page, "failed", "No answer")
        self.high_before(page)
        self.look_at_day(page)
        self.clean()

    @staticmethod
    def made_up(day, level, word, url="https://example.org/sample-forecast", **more):
        """An invented answer of the real side, with the rating of an invented center."""
        now = datetime.now(UTC)
        night = now.replace(hour=2, minute=0, second=0, microsecond=0)
        credit = {
            "center": "Sample Avalanche Center",
            "zone": "Sample Hut Zone",
            "band": "near_treeline",
            "rating": word,
            "danger": level,
            "issued_at": night.isoformat(),
            "valid_from": night.isoformat(),
            "valid_to": (night + timedelta(days=2)).isoformat(),
            "read_at": night.isoformat(),
            "url": url,
        }
        return {
            "schema": 1,
            "date": day,
            "sample": False,
            "sample_text": None,
            "score": 0,
            "headline": "Resort day",
            "text": "An invented answer.",
            "conditions": [],
            "warnings": [],
            "facts": [],
            "danger": {
                "state": "high" if level >= 4 else "ranked",
                "level": level,
                "word": word,
                "credits": [credit],
                "official_forecast": url,
            },
            "resort": None,
            "tour": None,
            "forecasts": None,
            "good_until": (now + timedelta(minutes=20)).isoformat(),
        } | more

    def two_starts(self, given):
        """The sample has one start, so this is the real side. "given" has for each limit of the
        second start an answer, or a list that holds the question. With nothing the read fails."""
        listed = json.loads(PLACES.read_text())
        del listed["sample"]

        def handle(route):
            asked = json.loads(route.request.post_data)
            made = given.get(asked["starts"][1]["limit_min"])
            if isinstance(made, list):
                made.append(route)
            elif made is None:
                route.fulfill(status=503)
            else:
                date = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")
                route.fulfill(json=self.made_up(asked["date"], **made), headers={"Date": date})

        def before(page):
            page.route("**/api/places", lambda r: r.fulfill(json=listed))
            page.route("**/api/day-call", handle)

        page = self.open(starts=STARTS, before=before)
        page.locator("[data-cant-decide]").click()
        self.expect_screen(page)
        self.call_is(page, "resort", "Resort day")
        return page, page.get_by_label("Longest drive, start 2")

    def test_d9f_with_more_starts_another_limit_does_not_hide_a_high(self):
        """The level belongs to the closest tour, and other limits can make that another tour."""
        given = {240: HIGH_DAY}
        page, limit = self.two_starts(given)
        given.clear()
        words = page.locator("[data-high-before]")
        limit.select_option("180")
        self.call_is(page, "failed", "No answer")
        self.high_before(page, is_other=True)
        # Not the level, its center or its time: they can be about another tour.
        expect(page.locator("[data-danger], [data-day-danger]")).to_have_count(0)
        self.assertEqual(page.evaluate(TARGETS), [], "too small for a finger")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertEqual([f for f in page.evaluate(self.CONTRAST) if f[1] < 4.5], [])
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "day-high-other-limit")
        # Never for another kind of tour, and with the limits of before the level is there again.
        kind = page.get_by_label("Kind of day")
        was = kind.input_value()
        kind.select_option("gentler" if was != "gentler" else "any")
        self.call_is(page, "failed", "No answer")
        expect(words).to_have_count(0)
        kind.select_option(was)
        self.high_before(page, is_other=True)
        limit.select_option("240")
        self.kept_high(page)
        limit.select_option("180")
        self.high_before(page, is_other=True)
        # Never for other starts.
        page.get_by_label("Driving from, start 2").select_option(index=1)
        self.call_is(page, "failed", "No answer")
        expect(words).to_have_count(0)
        self.clean(["503"])

    def test_d9h_a_lower_rating_here_and_a_high_with_other_limits(self):
        given = {240: HIGH_DAY, 180: MODERATE_DAY}
        page, limit = self.two_starts(given)
        limit.select_option("180")
        self.call_is(page, "resort", MODERATE_DAY["headline"])
        given.clear()
        self.weigh(page, "new_snow", "Matters a lot")
        self.call_is(page, "failed", "No answer")
        # The rating before was Moderate here, so the words say where the High was.
        self.high_before(page, is_other=True)
        expect(page.locator("[data-danger], [data-day-danger]")).to_have_count(0)
        limit.select_option("240")
        self.kept_high(page)
        self.clean(["503"])

    def test_d9i_a_load_is_no_warning_where_a_rating_is_here(self):
        given = {240: HIGH_DAY, 180: MODERATE_DAY}
        page, limit = self.two_starts(given)
        words = page.locator("[data-high-before]")
        limit.select_option("180")
        self.call_is(page, "resort", MODERATE_DAY["headline"])
        given[180] = held = []
        self.weigh(page, "new_snow", "Matters a lot")
        self.call_is(page, "loading")
        page.wait_for_timeout(300)
        self.assertEqual(len(held), 1)
        expect(words).to_have_count(0)
        held.pop().fulfill(status=503)
        self.call_is(page, "failed", "No answer")
        self.high_before(page, is_other=True)
        # After a failed read the next load does not take the words away.
        page.get_by_role("button", name="Try again").click()
        self.call_is(page, "loading")
        self.high_before(page, is_other=True)
        # And with no rating for these limits yet, they stand from the start.
        given[300] = later = []
        limit.select_option("300")
        self.call_is(page, "loading")
        page.wait_for_timeout(300)
        self.assertEqual(len(later), 1)
        self.high_before(page, is_other=True)
        later.pop().fulfill(status=503)
        self.call_is(page, "failed", "No answer")
        self.clean(["503"])

    def test_d9j_the_words_link_the_forecast_of_their_own_question(self):
        """The closest tour with other limits can be one of another center."""
        other = "https://example.org/other-forecast"
        may = [{"code": "high_may_apply", "text": "A High may apply here too. We cannot tell."}]
        given = {240: HIGH_DAY, 180: MODERATE_DAY | {"url": other, "warnings": may}}
        page, limit = self.two_starts(given)
        limit.select_option("180")
        self.call_is(page, "resort", MODERATE_DAY["headline"])
        given.clear()
        self.weigh(page, "new_snow", "Matters a lot")
        self.call_is(page, "failed", "No answer")
        self.high_before(page, url=other)
        self.clean(["503"])

    def test_d9g_an_answer_with_no_rating_does_not_end_a_high(self):
        page = self.decide()
        self.ask(page, "city", 3, 240, "any")
        self.call_is(page, "resort", "Resort day")
        before, limit = page.locator("[data-high-before]"), page.get_by_label("Longest drive")

        def fails():
            page.unroute(self.DAY_PATH)
            self.no_network(page)
            limit.select_option("240")
            self.kept_high(page)
            page.unroute(self.DAY_PATH)

        none = {"danger": None, "tour": None, "good_until": None, "warnings": [], "conditions": []}

        def no_reach(data, headers):
            data |= none | {"call": "no_call", "reason": "nothing_in_reach"}

        def too_old(data, headers):
            data |= none | {"call": "no_call", "reason": "forecasts_too_old"}

        def no_rating(data, headers):
            data |= none | {"call": "no_call", "reason": "no_rating"}
            data["danger"] = {
                "state": "no_data",
                "level": None,
                "word": None,
                "credits": [],
                "official_forecast": "https://example.org/sample-forecast",
            }

        # Each answer stands as it comes, with no word of the High.
        for edit in (no_reach, too_old, no_rating):
            with self.subTest(edit=edit.__name__):
                self.day_edit(edit)(page)
                limit.select_option("180")
                self.call_is(page, "no_call")
                expect(before).to_have_count(0)
                fails()

        # A rating that may not show, because the clock is wrong, does not end it either.
        def wrong_clock(data, headers):
            data |= {"call": "resort", "reason": "compared", "warnings": []}
            data["danger"] |= {"state": "ranked", "level": 2, "word": "Moderate"}
            headers["Date"] = "Fri, 01 Jan 2021 00:00:00 GMT"

        self.day_edit(wrong_clock)(page)
        limit.select_option("180")
        self.call_is(page, "clock")
        self.high_before(page)
        fails()
        self.clean(["503"])

    def test_d10_no_old_answer_while_the_next_one_loads(self):
        page = self.decide()
        self.ask(page, "city", 0, 240, "gentler")
        self.call_is(page, "backcountry", "Backcountry day")
        held = []
        page.route(self.DAY_PATH, held.append)
        self.ski_day(page, 3)
        self.call_is(page, "loading")
        page.wait_for_timeout(300)
        self.assertTrue(held)
        self.assertNotIn("Backcountry day", page.inner_text("main"))
        expect(page.locator("[data-danger], [data-fact]")).to_have_count(0)
        page.unroute(self.DAY_PATH)
        for route in held:
            with contextlib.suppress(
                Exception
            ):  # a question that is given up has no route any more
                route.continue_()
        expect(page.locator("[data-day-call]")).not_to_have_attribute("data-day-call", "loading")
        self.clean()

    @staticmethod
    def list_of(answer):
        """Gives the list of places, a failed read (None), or no answer yet ("later")."""
        asked = []

        def places(route):
            asked.append(route)
            if answer is None:
                route.fulfill(status=503)
            elif answer != "later":
                route.fulfill(json=answer)

        return asked, places

    def test_d11_no_way_in_without_a_list_of_tours(self):
        example = json.loads(PLACES.read_text())
        real = {name: value for name, value in example.items() if name != "sample"}
        none = {"places": None, "reason": "no_places"}
        for state, answer, ways in (
            ("a list", real, 1),
            ("no list", none, 0),
            ("an empty list", real | {"places": []}, 0),
            ("an example", example, 0),
            ("a failed read", None, 0),
            ("it loads", "later", 0),
        ):
            with self.subTest(state=state):
                asked, places = self.list_of(answer)
                page = self.open(before=lambda p, h=places: p.route("**/api/places", h))
                page.get_by_role("radio").first.wait_for()
                page.wait_for_timeout(500)
                self.assertTrue(asked)
                way = page.locator("[data-cant-decide]")
                expect(way).to_have_count(ways)
                self.other_side(page)
                expect(page.locator("[data-side]")).to_have_attribute("data-side", "backcountry")
                expect(way).to_have_count(ways)
                if answer == "later":
                    for route in asked:
                        route.fulfill(json=none)
                    page.wait_for_timeout(300)
                    expect(way).to_have_count(0)
                self.clean(["503"] if answer is None else ())

    def test_d11b_the_real_side(self):
        asked, listed = [], json.loads(PLACES.read_text())
        del listed["sample"]

        def before(page):
            page.route("**/api/places", lambda r: r.fulfill(json=listed))

        # With a link somebody can still come to a site with no list. The answer says so.
        page = self.open(
            query="?detail=medium#day",
            before=lambda p: p.on(
                "request", lambda r: "day-call" in r.url and asked.append(r.post_data)
            ),
        )
        self.expect_screen(page)
        part = self.call_is(page, "no_call", "No comparison for this day")
        expect(part).to_contain_text("This site has no list of tours.")
        expect(page.locator("[data-scale], [data-sides], [data-fact]")).to_have_count(0)
        days = page.locator("[aria-label='Ski day'] [role=radio]")
        self.assertGreater(days.count(), 5)
        tight = "(all) => all.filter((e) => e.scrollWidth > e.clientWidth).length"
        self.assertEqual(days.evaluate_all(tight), 0, "a day does not fit its button")
        sent = json.loads(asked[-1])
        self.assertEqual(set(sent), {"date", "starts", "kind", "weights", "group"})
        self.assertEqual([set(s) for s in sent["starts"]], [{"lat", "lon", "limit_min"}])
        expect(page.locator("[data-sample-bar]")).to_have_count(0)
        self.assertEqual(page.evaluate(TARGETS), [])
        self.shot(page, "day-real")
        self.clean()

        # An invented answer of a sample never stands on a real site.
        def handle(route):
            route.fulfill(
                json={
                    "schema": 1,
                    "date": json.loads(route.request.post_data)["date"],
                    "sample": self.is_sample,
                    "sample_text": "Sample",
                    "call": "resort",
                    "reason": "compared",
                    "score": -1,
                    "headline": "Resort day",
                    "text": "The resort has a small edge.",
                    "conditions": [],
                    "warnings": [],
                    "facts": [],
                    "danger": None,
                    "resort": None,
                    "forecasts": None,
                    "good_until": None,
                    "tour": {
                        "place": "example",
                        "name": "Example Place",
                        "route_name": "Example Route",
                        "drive_min": 70,
                        "fitting": 1,
                        "drive_not_known": 0,
                    },
                },
                headers={"Date": datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")},
            )

        for self.is_sample in (True, False):
            page = self.open(
                before=lambda p: (before(p), p.route("**/api/day-call", handle)) and None
            )
            page.locator("[data-cant-decide]").click()
            if self.is_sample:
                self.call_is(page, "failed", "No answer")
                continue
            self.call_is(page, "resort", "Resort day")
            page.get_by_role("button", name="See the backcountry").click()
            expect(page.locator("[data-side]")).to_have_attribute("data-side", "backcountry")
            self.assertTrue(page.url.endswith("#places"))
        self.clean()

        page = self.open(starts=[], before=before)
        page.locator("[data-cant-decide]").click()
        self.expect_screen(page)
        expect(page.get_by_role("heading", name="Say where you start")).to_be_visible()
        self.clean()

    def test_d12_desk_and_keyboard(self):
        page = self.decide(size=DESK)
        self.ask(page, "city", 0, 240, "gentler")
        self.weigh(page, "drive", "Matters a lot")
        self.call_is(page, "backcountry", "Backcountry day")
        self.look_at_day(page, 1440)
        self.shot(page, "desk-day-weights")
        self.weigh(page, "drive", "Matters")
        for name, call, *question in (
            ("go", "backcountry", "city", 0, 240, "gentler"),
            ("resort", "resort", "town", 4, 180, "gentler"),
            ("close", "close", "city", 4, 180, "gentler"),
            ("considerable", "resort", "town", 0, 240, "any"),
            ("high", "resort", "city", 3, 240, "any"),
            ("possible", "close", "harbor", 1, 240, "any"),
            ("no-rating", "backcountry_if", "town", 0, 180, "gentler"),
        ):
            self.ask(page, *question)
            self.call_is(page, call)
            self.look_at_day(page, 1440)
            page.evaluate("scrollTo(0, 0)")
            if name == "considerable":
                fact = page.locator("[data-fact=avalanche_danger]")
                expect(fact).to_contain_text("Considerable")
                fact.evaluate("(e) => e.scrollIntoView({ block: 'end' })")
                page.mouse.wheel(0, 60)  # above the label of the sample
            self.shot(page, "desk-day-" + name)
        gear = page.locator("[data-gear]").get_by_role("radio", name="Yes, everyone")
        gear.focus()
        page.keyboard.press("ArrowRight")
        no = page.locator("[data-gear]").get_by_role("radio", name="No", exact=True)
        expect(no).to_be_focused()
        page.keyboard.press("Space")
        expect(no).to_have_attribute("aria-checked", "true")
        self.call_is(page, "resort", "Resort day")
        page.route(self.DAY_PATH, lambda route: route.fulfill(status=503))
        self.ski_day(page, 1)
        self.call_is(page, "failed", "No answer")
        self.look_at_day(page, 1440)
        page.evaluate("scrollTo(0, 0)")
        self.shot(page, "desk-day-failed")
        self.clean(["503"])

    def test_d13_between_a_phone_and_a_desk(self):
        """The widths just under the one where the two columns start."""
        for width in (800, 900, 1023):
            with self.subTest(width=width):
                page = self.enter(size={"viewport": {"width": width, "height": 900}})
                self.inspect(page, width)
                self.assertEqual(page.evaluate(self.PINS), [])
                self.kind(page, "anything")
                self.into(page, "Sample Crest")
                self.inspect(page, width)
                self.into(page, "Sample Meadow")
                self.inspect(page, width)
                page.goto(self.at + "/next/#day")
                self.expect_screen(page)
                self.ask(page, "city", 0, 240, "gentler")
                self.call_is(page, "backcountry", "Backcountry day")
                self.look_at_day(page, width)
                if width == 800:
                    page.evaluate("scrollTo(0, 0)")
                    self.shot(page, "desk-day-800")
                page.goto(self.at + "/next/")
                page.get_by_role("radio").first.wait_for()
                wide = page.evaluate("document.documentElement.scrollWidth")
                self.assertLessEqual(wide, width)
                self.clean()

    def test_d14_no_words_on_lines_where_there_is_none(self):
        def no_lines(page):
            def handle(route):
                route.fulfill(json=route.fetch().json() | {"routes": []})

            page.route("**/land/meadow.json", handle)

        for before, count in ((None, 1), (no_lines, 0)):
            with self.subTest(count=count):
                page = self.enter(before=before)
                self.to_the_mountain(page)
                note = page.locator("[data-ground-note]")
                note.get_by_role("button", name="How to read this view").click()
                expect(note).to_contain_text("Heights are drawn 1.4 times as tall")
                expect(
                    note.get_by_text("Solid line: way up. Dashed line: way down.")
                ).to_have_count(count)
                if not count:
                    self.assertNotRegex(note.inner_text(), "(?i)dash|solid")
                self.clean()


if __name__ == "__main__":
    unittest.main(verbosity=2)
