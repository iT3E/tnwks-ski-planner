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
CREDIT = "pt-1 text-center text-[11px] leading-snug text-pale"
NO_MAP = "2026-12-31"  # the pick of this day has no map yet
DRAWN = "[data-map='3d']"
SPOT_DRAWN = "[data-spot-map='3d']"
MADE_UP = "Ground: Made up for this sample. It is no real mountain"
TARGETS = """() => [...document.querySelectorAll('button, select, a, [role=radio], [role=slider]')]
  .filter((e) => e.offsetParent && !e.closest('p'))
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
    "flow-beta-0",
    "flow-beta-1",
    "flow-3d-0",
    "flow-3d-turned",
    "flow-3d-list",
    "flow-3d-slow",
    "flow-3d-none",
    *(f"flow-avalanche-{part}" for part in range(3)),
    "flow-weather-0",
    "flow-weather-1",
    "flow-no-call-0",
    "flow-area-no-call-0",
    "flow-area-no-call-1",
]
SHEETS["next-desk"] = [
    "desk-pick",
    *(
        f"desk-flow-{name}"
        for name in ("home", "area", "beta", "3d", "3d-turned", "avalanche", "weather", "no-call")
    ),
    *(f"flow-high-area-{part}" for part in range(2)),
    "flow-high-0",
    *(f"flow-high-tab-{part}" for part in range(2)),
    "flow-none-0",
    "flow-clock",
    "flow-ended",
    "flow-failed",
    "flow-small",
    "flow-small-weather",
]
# The one screen comes first in two sheets that have room.
ONE = ("closed", "open", "place", "home", "no-map", "shut", "mark")
SHEETS["next-full"] = [f"one-{name}" for name in ONE] + SHEETS["next-full"]
SHEETS["next-moves"] = [
    "desk-one-closed",
    "desk-one-open",
    "one-start",
    "one-strip",
    "one-warned",
    "one-warned-below",
    "one-clock",
    "one-390",
    "one-390-open",
    "one-360",
    "one-360-open",
    "one-near",
    *SHEETS["next-moves"],
]
MAPS = json.loads((ASSETS / "mountains/index.json").read_text())
SHEETS["next-moves"] += [f"map-{name}" for name in MAPS]  # on the phone
SHEETS["next-faults"] += [f"desk-{name}" for name in MAPS]
# Each mountain on the one screen, with its name. The artifact had a single picture, and that
# one comes last.
ONE_MAP = "one-map-"
SHEETS["desk-mountain"] = [
    *(f"{ONE_MAP}{name}" for name in MAPS),
    *(f"desk-{ONE_MAP}{name}" for name in MAPS),
    "desk-mountain",
]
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
        def tag(f):
            wide = 656 if f.stem.startswith("desk-") else 390
            data = base64.b64encode(f.read_bytes()).decode()
            picture = f'<img style="width:{wide}px" src="data:image/jpeg;base64,{data}">'
            if ONE_MAP not in f.stem:
                return picture
            title = f.stem.partition(ONE_MAP)[2]
            style = "margin:0;font:20px/30px sans-serif;text-align:center;color:#fff"
            return f'<figure style="{style}">{picture}<br>{title}</figure>'

        tags = "".join(tag(f) for f in files)
        page.set_content(
            f'<body style="margin:0;display:flex;flex-wrap:wrap;align-items:flex-start;gap:10px;background:#777">{tags}</body>'
        )
        height = page.evaluate("document.documentElement.scrollHeight * devicePixelRatio")
        print(f"sheet {name}: {len(files)} pictures, {height} pixels high", flush=True)
        if height > SHEET_LIMIT:
            raise AssertionError(f"sheet {name} is too high: {height} pixels")
        return page.screenshot(type="jpeg", quality=84, full_page=True)

    def open(
        self,
        size=PHONE,
        starts=STARTS[:1],
        query="?detail=medium",
        before=None,
        still=True,
        address="#details",
    ):
        """The page with the details, or the one screen with address=""."""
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
        page.goto(self.at + "/next/" + query + ("" if "#" in query else address))
        return page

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

    # --- the one screen, DESIGN.md ------------------------------------------------

    def one(self, **options):
        return self.open(address="", **options)

    def top(self, page):
        return page.locator("[data-one-screen] h1 button")

    def days_of(self, page):
        return page.get_by_role("group", name="Days").get_by_role("button")

    def choose_day(self, page, date):
        index = [d["date"] for d in json.loads(self.file.read_text())["days"]].index(date)
        self.days_of(page).nth(index).click()

    def fits(self, page, size=PHONE):
        """Nothing to scroll, and each target is large enough for a finger."""
        self.assertEqual(page.evaluate(TARGETS), [], "a target is under 44 px")
        box = page.evaluate(
            "[document.documentElement.scrollWidth, document.documentElement.scrollHeight]"
        )
        view = size["viewport"]
        self.assertLessEqual(box[0], view["width"])
        self.assertLessEqual(box[1], view["height"])

    def test_01_the_closed_screen_is_the_mountain_and_numbers(self):
        for size, name in ((PHONE, "one-closed"), (DESK, "desk-one-closed")):
            page = self.one(size=size)
            expect(self.days_of(page)).to_have_count(7)
            self.choose_day(page, SNOWY)
            expect(self.top(page)).to_have_accessible_name(
                "Crystal Mountain, 9 inches of new snow, 2 hours 15 minutes of driving. All places"
            )
            page.wait_for_selector(DRAWN, timeout=240_000)
            self.shot(page, name)
            self.fits(page, size)
            # Without the credits and without what only a screen reader gets.
            words = page.evaluate(
                "[...document.querySelectorAll('[data-one-screen] button')]"
                ".map((b) => b.innerText).join(' ')"
            )
            self.assertIn("Crystal Mountain", words)
            seen = "[...document.querySelectorAll('[data-one-screen] p')].map((p) => p.className)"
            self.assertEqual([c for c in page.evaluate(seen) if "sr-only" not in c], [CREDIT])
            allowed = {"Crystal", "Mountain", "in", "h", "min"}
            left = {w for w in re.findall(r"[A-Za-z]+", words) if len(w) > 1} - allowed
            self.assertEqual(left - {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}, set())
            if size is PHONE:
                # The snow comes behind the numbers, and they stay readable.
                page.locator("canvas[role=application]").focus()
                for _ in range(4):
                    page.keyboard.press("+")
                self.shot(page, "one-near")
            credit = page.locator("[data-one-screen] p.text-center")
            for source in ("© OpenStreetMap contributors", "Terrain Tiles", "USGS", "Open-Meteo"):
                expect(credit).to_contain_text(source)
            self.clean()

    def test_01b_each_name_fits_a_small_phone(self):
        """No name, drive or number is cut or runs into another one."""
        cut = """() => [...document.querySelectorAll("[data-one-screen] button span")]
          .filter((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== "inline")
          .map((e) => e.innerText)"""
        lines = """() => { const e = document.querySelector("[data-one-screen] h1 span span");
          return Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)); }"""
        fonts = "[...document.fonts].filter((f) => f.status === 'loaded').map((f) => f.family)"
        for width in (390, 360):
            size = PHONE | {"viewport": {"width": width, "height": 740}}
            page = self.one(size=size, query="?detail=flat")
            self.choose_day(page, SNOWY)
            for resort in self.resorts():
                with self.subTest(width=width, resort=resort["id"]):
                    page.evaluate("(id) => { location.hash = '#place=' + id; }", resort["id"])
                    expect(self.top(page)).to_have_accessible_name(
                        re.compile("^" + re.escape(resort["name"]))
                    )
                    self.assertEqual(page.evaluate(cut), [])
                    self.assertLessEqual(page.evaluate(lines), 2)
            self.assertIn("Archivo Variable", " ".join(page.evaluate(fonts)))
            page.evaluate("location.hash = '#place=summit-at-snoqualmie'")
            expect(self.top(page)).to_have_accessible_name(re.compile("^Summit"))
            self.fits(page, size)
            self.shot(page, f"one-{width}")
            self.top(page).click()
            expect(self.places(page)).to_have_count(len(self.resorts()))
            self.assertEqual(page.evaluate(cut), [])
            self.fits(page, size)
            self.shot(page, f"one-{width}-open")
            self.clean()

    def test_02_a_day_has_its_own_pick_and_mountain(self):
        page = self.one()
        self.choose_day(page, SNOWY)
        page.wait_for_selector(DRAWN, timeout=240_000)
        bars = self.days_of(page)
        for bar in bars.all():
            expect(bar).not_to_have_accessible_name(re.compile("Reading"))
        said = [bars.nth(i).get_attribute("aria-label") for i in range(7)]
        self.assertIn("White Pass, 2.6 inches", said[0])
        self.assertIn("Stay home", said[1])
        self.assertIn("Crystal Mountain, 14.5 inches", said[6])
        self.choose_day(page, NO_MAP)
        expect(self.top(page)).to_have_accessible_name(re.compile("^White Pass, 2.6 inches"))
        expect(page.locator("canvas[role=application]")).to_have_attribute(
            "aria-label", "White Pass with its runs and lifts", timeout=240_000
        )
        self.choose_day(page, DRY)
        expect(self.top(page)).to_have_accessible_name("Stay home. All places")
        self.assertEqual(page.locator("[data-number]").inner_text().strip(), "")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "one-home")
        self.clean()

    def test_03_the_places_and_the_way_back(self):
        for size, name in ((PHONE, "one-open"), (DESK, "desk-one-open")):
            page = self.one(size=size)
            self.choose_day(page, SNOWY)
            page.wait_for_selector(DRAWN, timeout=240_000)
            self.top(page).click()
            rows = page.get_by_role("list", name="Places").get_by_role("button")
            expect(rows).to_have_count(len(json.loads(self.file.read_text())["resorts"]))
            expect(rows.first).to_have_accessible_name(re.compile("^Crystal Mountain, 9 inches"))
            expect(rows.first).to_have_attribute("aria-current", "true")
            self.shot(page, name)
            self.fits(page, size)
        page.keyboard.press("Escape")
        expect(rows).to_have_count(0)
        page = self.one()
        self.choose_day(page, SNOWY)
        self.top(page).click()
        page.get_by_role("button", name=re.compile("^White Pass")).click()
        expect(self.top(page)).to_have_accessible_name(re.compile("^White Pass, 7.1 inches"))
        expect(page.get_by_role("list", name="Places")).to_have_count(0)
        self.assertRegex(page.url, "#place=white-pass$")
        for bar in self.days_of(page).all():
            expect(bar).to_have_accessible_name(re.compile("White Pass"))
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "one-place")
        page.get_by_role("button", name="Back to the pick").click()
        expect(self.top(page)).to_have_accessible_name(re.compile("^Crystal Mountain"))
        expect(page.get_by_role("button", name="Back to the pick")).to_have_count(0)
        page.go_back()
        expect(self.top(page)).to_have_accessible_name(re.compile("^White Pass"))
        self.clean()

    def test_03b_the_week_of_the_pick(self):
        """A tap on the pick opens the week of that place, as with each other place."""
        page = self.one(query="?detail=flat")
        self.choose_day(page, SNOWY)
        self.top(page).click()
        expect(self.places(page).first).to_have_accessible_name(re.compile("^Crystal Mountain"))
        self.places(page).first.click()
        self.assertRegex(page.url, "#place=crystal-mountain$")
        expect(self.top(page)).to_be_focused()
        for bar in self.days_of(page).all():
            expect(bar).to_have_accessible_name(re.compile("Crystal Mountain"))
        # The focus has a place to be after each way back.
        self.top(page).click()
        self.places(page).nth(2).focus()
        page.keyboard.press("Escape")
        expect(self.places(page)).to_have_count(0)
        expect(self.top(page)).to_be_focused()
        page.get_by_role("button", name="Back to the pick").click()
        expect(self.days_of(page).nth(1)).to_have_accessible_name(re.compile("Stay home"))
        expect(self.top(page)).to_be_focused()
        self.clean()

    def test_04_all_the_details_are_one_tap_away(self):
        page = self.one()
        self.choose_day(page, SNOWY)
        page.get_by_role("button", name="All about Crystal Mountain").click()
        expect(page.get_by_text("Best pick for")).to_be_visible()
        expect(page.get_by_role("region", name="All resorts")).to_be_visible()
        page.get_by_role("button", name="Back to the mountain").click()
        self.top(page).click()
        page.get_by_role("button", name=re.compile("^White Pass")).click()
        page.get_by_role("button", name="All about White Pass").click()
        self.assertRegex(page.url, "#resort=white-pass$")
        expect(page.get_by_role("heading", level=1)).to_have_text("White Pass")
        page.get_by_role("button", name="Back to the mountain").click()
        expect(self.top(page)).to_have_accessible_name(re.compile("^White Pass, 7.1 inches"))
        self.clean()

    def rewrite(self, change):
        """Other results from the server, for one test."""
        old = self.file.read_text()
        self.addCleanup(self.file.write_text, old)
        made = json.loads(old)
        for day in made["days"]:
            for row in day["resorts"]:
                change(day["date"], row)
        self.file.write_text(json.dumps(made))

    @staticmethod
    def shut(_, row):
        """The report of the pick says that it is closed."""
        now = zulu(datetime.now(UTC) - timedelta(hours=1))
        if row["id"] == "crystal-mountain":
            fields = row["report"]["fields"] | {"open_status": "closed", "time": now}
            row["report"] |= {"state": "read", "fields": fields | {"read_at": now}}

    @staticmethod
    def calls(change):
        """Puts a change between the call of the server and the page."""

        def handle(route):
            data = route.fetch().json()
            change(data)
            route.fulfill(json=data)

        return lambda page: page.route("**/api/call", handle)

    def places(self, page):
        return page.get_by_role("list", name="Places").get_by_role("button")

    def test_05_a_closed_place_has_no_inches_and_is_not_the_pick(self):
        self.rewrite(self.shut)
        page = self.one()
        self.choose_day(page, SNOWY)
        expect(self.top(page)).not_to_have_accessible_name(re.compile("Crystal|Reading"))
        self.top(page).click()
        last = page.get_by_role("list", name="Places").get_by_role("button").last
        expect(last).to_have_accessible_name(re.compile("^Crystal Mountain, closed"))
        last.click()
        expect(self.top(page)).to_have_accessible_name(re.compile("^Crystal Mountain, closed"))
        expect(page.locator("[data-number]")).to_have_text("Closed")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "one-shut")
        self.clean()

    def test_05b_a_closed_place_with_no_answer(self):
        """The report alone says it, while the call is on its way and after it failed."""
        self.rewrite(self.shut)
        held = []
        for name, handle in (("failed", lambda r: r.abort()), ("on its way", held.append)):
            with self.subTest(name):
                page = self.one(
                    query="?detail=flat#place=crystal-mountain",
                    before=lambda p, handle=handle: p.route("**/api/call", handle),
                )
                self.addCleanup(page.unroute, "**/api/call")
                self.choose_day(page, SNOWY)
                shut = re.compile("^Crystal Mountain, closed")
                expect(self.top(page)).to_have_accessible_name(shut)
                expect(page.locator("[data-number]")).to_have_text("Closed")
                for bar in self.days_of(page).all():
                    expect(bar).to_have_accessible_name(re.compile("Crystal Mountain, closed"))
                self.top(page).click()
                expect(self.places(page).filter(has_text="Crystal")).to_have_accessible_name(shut)
        self.assertTrue(held)

    def test_06_a_place_with_no_map_has_no_mountain(self):
        page = self.one()
        self.choose_day(page, SNOWY)
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.top(page).click()
        page.get_by_role("button", name=re.compile("^Mt. Hood Meadows")).click()
        expect(self.top(page)).to_have_accessible_name(re.compile("^Mt. Hood Meadows"))
        page.wait_for_timeout(1500)
        expect(page.locator("canvas")).to_have_count(0)
        # No map and no ground, but the drive time is from the same map data.
        credit = page.locator("[data-one-screen] p.text-center")
        expect(credit).not_to_contain_text("Ground")
        expect(credit).to_contain_text("Drive © OpenStreetMap contributors")
        self.shot(page, "one-no-map")
        self.clean()

    def test_07_one_mark_for_what_is_old_or_missing(self):
        mark = "Something is old or missing"
        page = self.one()
        self.choose_day(page, SNOWY)
        expect(self.top(page)).to_have_accessible_name(re.compile("^Crystal"))
        expect(page.get_by_role("button", name=mark)).to_have_count(0)
        self.days_of(page).last.click()
        page.get_by_role("button", name=mark).click()
        expect(page.get_by_text("3 of 5 forecasts.")).to_be_visible()
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "one-mark")
        self.clean()
        # With no answer of the server there is no pick, and it is not "Stay home".
        page = self.one(
            query="?detail=flat", before=lambda p: p.route("**/api/call", lambda r: r.abort())
        )
        page.get_by_role("button", name=mark).click()
        expect(page.get_by_text("No answer from our server.")).to_be_visible()
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
        expect(page.get_by_text("Stay home")).to_have_count(0)
        expect(page.locator("[data-number]")).to_have_text("\u2013")
        expect(page.locator("canvas")).to_have_count(0)

    MARK = "Something is old or missing"

    def test_07b_a_day_at_home_with_a_gap(self):
        """The mark tells a plain day at home from one that rests on missing data."""
        mark = {"role": "button", "name": self.MARK}
        page = self.one(query="?detail=flat")
        self.choose_day(page, DRY)
        expect(self.top(page)).to_have_accessible_name("Stay home. All places")
        expect(page.get_by_role(**mark)).to_have_count(0)

        def no_drive(call):
            row = next(r for r in call["ranking"] if r["id"] == "white-pass")
            row["removed"] = "drive_not_known"
            call["drives"][0]["minutes"]["white-pass"] = None

        page = self.one(query="?detail=flat", before=self.calls(no_drive))
        self.choose_day(page, DRY)
        expect(self.top(page)).to_have_accessible_name("Stay home. All places")
        page.get_by_role(**mark).click()
        expect(page.get_by_text("No drive time.")).to_be_visible()

        def fewer(date, row):
            if date == DRY and row["id"] == "white-pass":
                row["votes"]["ecmwf"] = row["votes"]["noaa"] = None
                row["votes_arrived"] = sum(v is not None for v in row["votes"].values())

        self.rewrite(fewer)
        page = self.one(query="?detail=flat")
        self.choose_day(page, DRY)
        expect(self.top(page)).to_have_accessible_name("Stay home. All places")
        page.get_by_role(**mark).click()
        expect(page.get_by_text("3 of 5 forecasts.")).to_be_visible()
        self.clean()

    def test_07c_the_server_says_too_old(self):
        """The clock of the device is wrong, and the data looks new to it."""

        def old(call):
            call |= {"pick": None, "reason": "forecasts_too_old", "ranking": []}

        for address in ("", "#place=white-pass"):
            with self.subTest(address):
                page = self.one(query="?detail=flat" + address, before=self.calls(old))
                self.choose_day(page, SNOWY)
                expect(page.locator("[data-number]")).to_have_text("–")
                page.get_by_role("button", name=self.MARK).click()
                expect(page.get_by_text("The forecasts are too old.")).to_be_visible()
                expect(page.get_by_text("Stay home")).to_have_count(0)
                self.top(page).click()
                expect(self.places(page).filter(has_text="Crystal")).to_have_accessible_name(
                    re.compile("snow not known")
                )

    def test_07d_an_answer_that_never_comes(self):
        """A late answer shows no other place. One that never comes stops no later day."""
        late, never = [], []
        days = [d["date"] for d in json.loads(self.file.read_text())["days"]]

        def handle(route):
            date = route.request.post_data_json["date"]
            if date == days[2]:
                return never.append(route)
            return late.append(route) if date == days[0] and not late else route.continue_()

        def before(page):
            page.clock.install()
            page.route("**/api/call", handle)

        page = self.one(query="?detail=flat", before=before)
        self.addCleanup(page.unroute, "**/api/call")
        bars = self.days_of(page)
        page.clock.run_for(2000)
        expect(bars).to_have_count(7)
        if self.top(page).get_attribute("aria-label").startswith("Reading"):
            expect(page.locator("canvas")).to_have_count(0)
        late[0].continue_()
        expect(bars.first).to_have_accessible_name(re.compile("White Pass"))
        # The time of a question begins when it is asked, so the clock waits for that.
        for _ in range(100):
            if never:
                break
            page.wait_for_timeout(100)
        self.assertEqual(len(never), 1)
        expect(bars.nth(2)).to_have_accessible_name(re.compile("Reading"))
        page.clock.run_for(21_000)
        for index in (3, 4, 5, 6):
            expect(bars.nth(index)).not_to_have_accessible_name(re.compile("Reading"))
        expect(bars.nth(2)).to_have_accessible_name(re.compile("snow not known"))

    def test_07e_a_map_that_does_not_load(self):
        down = [True]

        def handle(route):
            return route.abort() if down[0] else route.continue_()

        page = self.one(
            query="?detail=flat#place=white-pass",
            before=lambda p: p.route("**/mountains/white-pass*", handle),
        )
        self.choose_day(page, SNOWY)
        page.get_by_role("button", name=self.MARK).click()
        expect(page.get_by_text("The map did not load.")).to_be_visible()
        expect(page.locator("canvas")).to_have_count(0)
        down[0] = False
        page.get_by_role("button", name="Try again").click()
        expect(page.locator("[data-map='flat'] canvas").first).to_be_visible()
        expect(page.get_by_role("button", name=self.MARK)).to_have_count(0)

    def test_08_the_first_visit(self):
        page = self.one(starts=[])
        expect(page.get_by_role("heading", level=1)).to_have_text("Where do you start?")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "one-start")
        page.get_by_role("combobox").select_option("Olympia")
        expect(self.days_of(page)).to_have_count(7)
        # With no backcountry side on the server there is nothing to switch to.
        expect(page.get_by_role("group", name="Side")).to_have_count(0)
        self.clean()

    def test_08b_the_two_sides(self):
        self.addCleanup(setattr, self, "at", self.at)
        self.at = self.invented[1]
        page = self.one()
        self.choose_day(page, SNOWY)
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "one-strip")
        self.fits(page)
        side = page.get_by_role("group", name="Side")
        expect(side.get_by_role("button")).to_have_text(["Resort", "Backcountry"])
        side.get_by_role("button", name="Backcountry").click()
        self.assertRegex(page.url, "#backcountry$")
        page.get_by_role("button", name="Back to the resorts").click()
        expect(self.days_of(page)).to_have_count(7)
        self.clean()

    def whole(self, page, part):
        """Each word of a warning can come into sight by a scroll of the page alone."""
        expect(part).to_be_visible()
        faults = part.evaluate(
            """(part) => {
              const faults = [];
              for (const e of part.querySelectorAll("h2, h3, p, a, li")) {
                const say = (what) => faults.push(what + ": " + e.textContent.slice(0, 60));
                for (let p = e.parentElement; p && p.id !== "root"; p = p.parentElement)
                  if (getComputedStyle(p).overflowY !== "visible" && p.scrollHeight > p.clientHeight + 1)
                    say("in a box that cuts it");
                e.scrollIntoView({ block: "center", behavior: "instant" });
                const r = e.getBoundingClientRect();
                if (r.width < 2) continue;
                const hit = document.elementFromPoint(r.x + Math.min(r.width / 2, 8), r.y + r.height / 2);
                if (!hit || !part.contains(hit)) say("covered or out of sight");
              }
              return faults;
            }"""
        )
        self.assertEqual(faults, [])

    def test_09_a_possible_high_is_on_the_closed_screen(self):
        page, _ = self.with_ratings(address="", query="?detail=medium")
        high = self.high(page)
        expect(high).to_be_in_viewport()
        self.shot(page, "one-warned")
        self.whole(page, high)
        # Under it is the whole screen, as on a day with no warning.
        self.days_of(page).first.scroll_into_view_if_needed()
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.assertGreater(page.locator("canvas").first.bounding_box()["height"], 500)
        self.shot(page, "one-warned-below")
        # It stays when the list is open.
        self.top(page).click()
        expect(self.places(page).first).to_be_visible()
        self.whole(page, high)

    def test_09c_a_wrong_clock_with_a_high(self):
        """Two boxes on a small phone. The High is first, also after a tap on a day that
        stands under the boxes, and each word of both can be read."""

        def ratings(made):
            made["items"] = None  # the sentences of the weather
            made["ratings_not_shown"] = [published("High", "Example Zone 5")]

        behind = "window.serverTime = () => new Date(Date.now() + 6 * 60000).toISOString()"
        small = PHONE | {"viewport": {"width": 320, "height": 568}}
        page, _ = self.with_ratings(ratings, size=small, script=behind, address="")
        clock = page.get_by_role("region", name=self.WRONG_CLOCK)
        high = self.high(page)
        expect(high.get_by_role("heading", level=2)).to_be_in_viewport(ratio=1)
        expect(high.get_by_text("had a rating that is or may be High")).to_be_in_viewport(ratio=1)
        self.shot(page, "one-clock")
        self.assertLess(high.bounding_box()["y"], clock.bounding_box()["y"])
        self.whole(page, clock)
        self.whole(page, high)
        self.days_of(page).first.scroll_into_view_if_needed()
        expect(self.days_of(page).first).to_be_in_viewport()

    def test_09b_each_mountain_on_the_one_screen(self):
        """All mountains in one open page, as when a person goes through the list."""
        found = numbers["one"] = {}
        for kind, size in (("", PHONE), ("desk-", DESK)):
            page = self.one(size=size | {"device_scale_factor": 1.5 if not kind else 1})
            self.days_of(page).first.wait_for()
            for name in MAPS:
                page.evaluate("(name) => { location.hash = '#place=' + name; }", name)
                title = next(r["name"] for r in self.resorts() if r["id"] == name)
                top = page.locator(f"canvas[aria-label='{title} with its runs and lifts']")
                top.wait_for(timeout=60_000)
                ground = page.locator(f"{DRAWN} canvas[data-ready]")
                ground.wait_for(timeout=60_000)
                self.shot(page, f"{kind}{ONE_MAP}{name}")
                found[kind + name] = json.loads(ground.get_attribute("data-front"))
                with self.subTest(kind + name):
                    # The runs are in sight, and the mountain is no low strip.
                    self.assertGreater(found[kind + name]["seen"], 0.8)
                    self.assertGreater(found[kind + name]["fill"], 0.45)
            self.clean()
            self.close(page.context)

    def resorts(self):
        return json.loads(self.file.read_text())["resorts"]

    def test_1_the_pick(self):
        page = self.open(query="?detail=high")
        self.day(page, SNOWY)
        expect(page.get_by_role("heading", level=1)).to_have_text("Crystal Mountain")
        page.wait_for_selector(DRAWN, timeout=240_000)
        self.shot(page, "phone-pick")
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

    def test_3c_the_backcountry_places(self):
        """Weather only, in the order of the list. With no list there is no entry."""
        page = self.open(query="?detail=flat")
        self.day(page, SNOWY)
        entry = page.get_by_role("button", name="Backcountry weather")
        expect(page.get_by_role("region", name="All resorts")).to_be_visible()
        expect(entry).to_have_count(0)
        self.clean()
        sample = json.loads(PLACES.read_text())
        sample["run_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        file = self.file.with_name("places.json")
        self.addCleanup(file.unlink)
        file.write_text(json.dumps(sample))
        page = self.open(query="?detail=flat")
        entry = page.get_by_role("button", name="Backcountry weather")
        entry.click()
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
        expect(entry).to_be_visible()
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
        query="?detail=flat",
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

        page = self.open(query=query, before=before, **options)
        if options.get("address") == "":
            self.choose_day(page, SNOWY)
        elif not too_old:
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
        page.get_by_role("button", name="Backcountry weather").wait_for(state="detached")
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
                page.get_by_role("button", name="Backcountry weather").click()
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
                    page.get_by_role("button", name="Backcountry weather").click()
                    page.get_by_role("radio", name="Tuesday, January 5").click()
                    held = page.get_by_role("button", name="Back to the resorts")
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
                    page.get_by_role("button", name="Backcountry weather").click()
                    page.get_by_role("radio", name="Tuesday, January 5").click()
                    held = page.get_by_role("button", name="Back to the resorts")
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
                        page.get_by_role("button", name="Backcountry weather").click()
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
                page.get_by_role("button", name="Backcountry weather").click()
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
                page.get_by_role("button", name="Backcountry weather").click()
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
                page.get_by_role("button", name="Backcountry weather").click()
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
        page.get_by_role("button", name="Backcountry weather").click()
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
        page.get_by_role("button", name="Back to the resorts").click()
        page.get_by_role("button", name="Backcountry weather").wait_for()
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
                        page.get_by_role("button", name="Backcountry weather").click()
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
                    page.get_by_role("button", name="Backcountry weather").click()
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
                page.get_by_role("button", name="Backcountry weather").click()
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
        page.get_by_role("button", name="Backcountry weather").click()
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
                    page.get_by_role("button", name="Backcountry weather").click()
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
                """async (keys) => {
                  const all = [...document.querySelectorAll("[data-map] canvas")];
                  const [map, gl] = [all.at(-1), all[0].getContext("webgl2")];
                  for (const key of keys)
                    map.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
                  // With reduced motion the next frame is the last one. Reading a pixel waits
                  // until it is drawn.
                  for (let k = 0; k < 3; k++) {
                    await new Promise(requestAnimationFrame);
                    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
                  }
                }""",
                keys,
            )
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
              for (let k = 0; k < 7; k++) {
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
        times = sorted(times[2:])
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
      const map = document.querySelector('[data-map-of-areas]').getBoundingClientRect();
      const over = [...document.querySelectorAll('.glass')].map((box) => box.getBoundingClientRect());
      const isCovered = (part) => {
        const a = part.getBoundingClientRect();
        return a.width > 0 && over.some((b) =>
          a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top);
      };
      return [...document.querySelectorAll('[data-pin]')].filter((pin) => {
        const { left, right, top, bottom } = pin.getBoundingClientRect();
        const hit = document.elementFromPoint((left + right) / 2, (top + bottom) / 2);
        return left < map.left || right > map.right || top < map.top || bottom > map.bottom
          || !pin.contains(hit) || [...pin.children].some(isCovered);
      }).map((pin) => pin.dataset.pin);
    }"""

    def enter(self, size=PHONE, site=0, before=None, waits=True, query="?detail=medium"):
        """Starts on the resorts and goes in through the button."""
        self.at = self.invented[site]
        page = self.open(size=size, before=before, query=query)
        page.get_by_role("button", name="Backcountry " + self.LABEL).click()
        if waits:
            expect(page.get_by_role("heading", level=1)).to_have_text("What kind of day?")
        return page

    def ski_day(self, page, n):
        page.locator("[aria-label='Ski day'] [role=radio]").nth(n).click()

    def kind(self, page, name):
        page.get_by_role("radio", name=name, exact=True).click()

    def into(self, page, name):
        """Through the row of the list, to an area or to a spot."""
        page.get_by_role("button", name=re.compile("^" + name)).last.click()
        expect(page.get_by_role("heading", level=1)).to_have_text(name)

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
        for card in page.locator("[data-place], [data-warning], [data-call]").all():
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
        # The address says nothing to this server, so the page opens as with no address.
        expect(self.days_of(page)).to_have_count(7)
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
        self.parts(page, "flow-home", 2)
        found = {}
        for kind in ("Gentler terrain", "Chill day", "Big workout", "Fresh snow", "Anything"):
            self.kind(page, kind)
            self.inspect(page)
            found[kind] = page.locator("[data-area]").evaluate_all(
                "all => all.map((a) => a.dataset.area)"
            )
        self.assertEqual(found["Gentler terrain"], ["sample-hills", "sample-pass", "sample-crest"])
        self.assertEqual(found["Big workout"], ["sample-hills", "sample-volcano", "sample-crest"])
        self.assertEqual(len(found["Anything"]), 5)
        self.assertNotIn("sample-volcano", found["Fresh snow"])  # the gusts are too strong
        page.get_by_label("Longest drive").select_option("2 hours")
        expect(page.locator("[data-area=sample-plateau]")).to_have_count(0)
        expect(page.get_by_role("button", name="Sample Plateau", exact=True)).to_be_visible()
        page.get_by_label("Driving from").select_option("Sample Town")
        expect(page.locator("[data-area]").first).to_contain_text("from Sample Town")
        self.kind(page, "Fresh snow")
        self.ski_day(page, 4)
        expect(page.get_by_role("heading", name="No route fits")).to_be_visible()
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

    def test_b4_one_area_and_its_spots(self):
        page = self.enter()
        page.locator("[data-pin=sample-crest]").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Sample Crest")
        self.assertEqual(page.evaluate(self.PINS), [])
        self.shot(page, "flow-area-first")
        for share in (0, 0.5, 1):
            page.evaluate("v => scrollTo(0, v * document.body.scrollHeight)", share)
            self.inspect(page)
        self.kind(page, "Anything")
        self.parts(page, "flow-area", 3)
        meadow = page.locator("[data-place=meadow]")
        for words in (
            "All 3 routes fit",
            "2 h 20 min to 2 h 35 min",
            "Highest level of the zone, all elevations",
            "We could not read 2 of its sources",
            "Challenging terrain",
        ):
            expect(meadow.get_by_text(words)).to_be_visible()
        expect(meadow.get_by_text(re.compile("^Rank 4$"))).to_be_visible()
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
        expect(page.get_by_role("heading", level=1)).to_have_text("What kind of day?")
        self.clean()

    def test_b5_one_spot_with_its_four_tabs(self):
        page = self.enter()
        self.kind(page, "Anything")
        self.into(page, "Sample Crest")
        self.into(page, "Sample Meadow")
        self.shot(page, "flow-spot-first")
        for name, words in {
            "Beta": (
                "Winter access",
                "Turn around",
                "Wind slab under the ridge",
                "Sample guide page",
            ),
            "3D": ("Our sketch", "Dashed line: way down", "1.4 times as tall", MADE_UP),
            "Avalanche": (
                "The cautions",
                "What this app cannot know",
                "Model output, no field check",
                "Simple terrain can still avalanche",
                "We could not read 2 of its sources",
                "Highest level of the zone, all elevations",
                "This is an upper number for caution",
            ),
            "Weather": ("Next five days", "Past three weeks", "One day is not known"),
        }.items():
            page.get_by_role("tab", name=name, exact=True).click()
            if name == "3D":
                page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
            for text in words:
                expect(page.get_by_role("tabpanel").get_by_text(text).first).to_be_visible()
            for share in (0, 0.5, 1):
                page.evaluate("v => scrollTo(0, v * document.body.scrollHeight)", share)
                self.inspect(page)
            self.parts(page, "flow-" + name.lower(), 3)
        page.get_by_role("button", name=re.compile("^Each forecast for")).click()
        expect(page.get_by_role("row")).to_have_count(6)
        expect(page.locator("[data-past]")).to_have_count(21)
        expect(page.locator("[data-past=not-known]")).to_have_count(1)
        page.reload()
        expect(page.get_by_role("tab", name="Weather")).to_have_attribute("aria-selected", "true")
        page.get_by_role("button", name="Back to Sample Crest").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Sample Crest")
        self.clean()

    def test_b6_a_high_is_in_sight_before_its_tab(self):
        page = self.enter()
        self.kind(page, "Anything")
        self.ski_day(page, 1)
        volcano = page.locator("[data-area=sample-volcano]")
        expect(volcano.get_by_text("Look at the avalanche part first")).to_be_visible()
        self.into(page, "Sample Volcano")
        self.inspect(page)
        self.parts(page, "flow-high-area", 2)
        self.into(page, "Sample Peak")
        warning = page.locator("[data-warning]")
        expect(warning).to_contain_text("High danger")
        self.inspect(page)
        self.parts(page, "flow-high", 1)
        for name in ("3D", "Weather", "Beta"):
            page.get_by_role("tab", name=name, exact=True).click()
            expect(warning).to_be_visible()
        warning.get_by_role("button", name="Read the avalanche part").click()
        tab = page.get_by_role("tab", name="Avalanche")
        expect(tab).to_have_attribute("aria-selected", "true")
        expect(tab).to_be_focused()
        self.parts(page, "flow-high-tab", 2)
        self.clean()

    def test_b7_desk_and_keyboard(self):
        page = self.enter(size=DESK)
        self.assertEqual(page.evaluate(self.PINS), [])
        self.inspect(page, 1440)
        self.shot(page, "desk-flow-home")
        self.kind(page, "Anything")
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
        for name in ("Beta", "3D", "Avalanche", "Weather"):
            tab = page.get_by_role("tab", name=name, exact=True)
            expect(tab).to_have_attribute("aria-selected", "true" if name == "Beta" else "false")
            if name == "Beta":
                tab.focus()
            else:
                page.keyboard.press("ArrowRight")
                expect(tab).to_have_attribute("aria-selected", "true")
            if name == "3D":
                page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
            self.inspect(page, 1440)
            self.shot(page, "desk-flow-" + name.lower())
        self.ski_day(page, 2)
        page.get_by_role("button", name="Back to Sample Crest").click()
        self.shot(page, "desk-flow-no-call")
        page.get_by_role("button", name="Back to all areas").click()
        page.get_by_role("button", name="Back to the resorts").click()
        expect(page.get_by_text(self.LABEL)).to_have_count(1)  # the button that leads in
        self.clean()

    def test_b8_small_phone_on_the_preview_site(self):
        small = {**PHONE, "viewport": {"width": 320, "height": 640}}
        page = self.enter(size=small, site=1)
        self.inspect(page, 320)
        self.shot(page, "flow-small")
        self.assertEqual(page.evaluate(self.PINS), [])
        self.kind(page, "Anything")
        self.into(page, "Sample Crest")
        self.inspect(page, 320)
        self.assertEqual(page.evaluate(self.PINS), [])
        self.into(page, "Sample Meadow")
        for name in ("Avalanche", "Weather"):
            page.get_by_role("tab", name=name).click()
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
        self.kind(page, "Anything")
        for place in ("Sample Crest", "Sample Volcano"):
            self.into(page, place)
            text = page.locator("main").inner_text()
            for words in ("published danger", "Considerable", "Challenging terrain", "Rank "):
                self.assertNotIn(words, text)
            expect(page.locator("[data-danger]")).to_have_count(0)
            expect(page.locator("[data-place]").first).to_contain_text("new snow, three days")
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
        self.kind(page, "Anything")
        self.ski_day(page, 4)
        self.into(page, "Sample Hills")
        expect(page.get_by_text(re.compile("^Rank "))).to_have_count(0)
        expect(page.get_by_text("We cannot say how many").first).to_be_visible()
        self.inspect(page)
        self.clean()

    def to_the_mountain(self, page, has_view=True):
        """To the 3D tab of a spot. Gives the canvas that gets the fingers."""
        self.kind(page, "Anything")
        self.into(page, "Sample Crest")
        self.into(page, "Sample Meadow")
        page.get_by_role("tab", name="3D", exact=True).click()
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

        self.kind(page, "Anything")
        self.into(page, "Sample Crest")
        self.into(page, "Sample Meadow")
        page.wait_for_load_state("networkidle")
        self.assertEqual(late(), [], "it loads before somebody opens the tab")
        page.get_by_role("tab", name="3D", exact=True).click()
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
        rows = page.get_by_role("group", name="Routes on the map").get_by_role("button")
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
        lines = page.get_by_role("group", name="Routes on the map")
        expect(lines).to_have_count(0)
        self.inspect(page)
        self.shot(page, "flow-3d-slow")
        page.get_by_role("button", name="Open the 3D mountain").click()
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        self.assertEqual(
            page.evaluate("document.activeElement.getAttribute('role')"), "application"
        )
        expect(lines).to_be_visible()
        self.clean(["CONTEXT_LOST"])

        no_chip = """const real = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (kind, ...more) {
          return kind === "webgl2" ? null : real.call(this, kind, ...more);
        };"""
        page = self.enter(before=lambda p: p.add_init_script(no_chip))
        self.to_the_mountain(page)
        expect(page.get_by_text("This browser cannot draw the 3D mountain.")).to_be_visible()
        expect(page.get_by_role("group", name="Routes on the map")).to_have_count(0)
        expect(page.get_by_role("button", name="Zoom in")).to_have_count(0)
        self.inspect(page)
        self.shot(page, "flow-3d-none")
        page.get_by_role("tab", name="Beta", exact=True).click()
        expect(page.get_by_role("tabpanel").get_by_text("Turn around").first).to_be_visible()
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
        page.get_by_role("tab", name="Beta", exact=True).click()
        panel = page.get_by_role("tabpanel")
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

        routes = {"role": "group", "name": "Routes on the map"}
        for sources in ({}, {"ground_sources": []}, {"ground_sources": [{"title": " "}]}):
            with self.subTest(sources=sources):
                page = self.enter(before=ground(sources))
                self.to_the_mountain(page)
                why = "No 3D view: nobody named the source of this ground."
                expect(page.get_by_text(why)).to_be_visible()
                expect(page.locator("[data-spot-map] canvas")).to_have_count(0)
                expect(page.get_by_role(**routes)).to_have_count(0)
                self.inspect(page)
                self.clean()

        named = [
            {"title": "Sample survey", "url": "https://example.org/survey"},
            {"title": "Sample photos", "url": "http://example.org/photos"},
        ]
        page = self.enter(before=ground({"ground_sources": named}))
        self.to_the_mountain(page)
        page.wait_for_selector(SPOT_DRAWN, timeout=240_000)
        items = page.get_by_role("list", name="Sources of the ground").get_by_role("listitem")
        expect(items).to_have_count(2)
        expect(items.first.get_by_role("link")).to_have_attribute("href", named[0]["url"])
        expect(items.last).to_have_text("Ground: Sample photos")
        expect(items.last.get_by_role("link")).to_have_count(0)
        self.inspect(page)
        self.clean()


if __name__ == "__main__":
    unittest.main(verbosity=2)
