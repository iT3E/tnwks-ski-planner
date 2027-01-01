"""collect, decide and score together, with sources that answer from the test."""

import contextlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from fakes import FakeFetcher, MemoryStore, station_fact

from ski_planner import (
    __main__ as main,
)
from ski_planner import (
    commands,
    config,
    open_meteo,
    poc,
    register,
    reports,
    router,
    rules,
    skiday,
    snotel,
    snow,
    units,
)
from ski_planner.fetch import SourceError
from ski_planner.store import Person
from ski_planner.web import api

UTC = UTC
NOW = datetime(2026, 12, 30, 21, 37, tzinfo=UTC)
REGISTER = register.load()
CENTER = {m.name: m.center for m in open_meteo.MODELS}
DAY = date(2026, 12, 31)
# Olympia and Yakima, the two public start towns of Appendix C.
PEOPLE = [Person("p1", 47.04, -122.90, 240), Person("p2", 46.60, -120.51, 240)]
REFERENCE = [
    Person("5e0b7c1a-93d4-4f6e-8a21-0c4d5f3b0001", 47.04, -122.90, 240, True),
    Person("5e0b7c1a-93d4-4f6e-8a21-0c4d5f3b0002", 46.60, -120.51, 240, True),
]
SNOW = {"white-pass": 9.0, "stevens-pass": 8.0, "mt-spokane": 30.0}


def newest_run(run_file, now):
    """The run times that the sources had on 2026-12-30: a run each 6 hours,
    here after 6 hours, and after 3 hours for HRDPS."""
    ready = now - timedelta(hours=3 if run_file == "cmc_gem_hrdps" else 6)
    return ready.replace(hour=ready.hour // 6 * 6, minute=0, second=0, microsecond=0)


def sources(now=NOW, snow=SNOW, fail=(), water=None, page=None, bachelor=None):
    """The outside world: one amount of water a day for each resort."""

    def answer(url):
        parts = urlsplit(url)
        for name in fail:
            if name in url:
                return SourceError("http_503")
        if parts.path.endswith("meta.json"):
            run = newest_run(parts.path.split("/")[2], now)
            return {
                "last_run_initialisation_time": int(run.timestamp()),
                "data_end_time": int(run.timestamp()) + 400 * 3600,
            }
        if parts.hostname == open_meteo.HOST:
            first = datetime(now.year, now.month, now.day, tzinfo=UTC) - timedelta(days=1)
            times = [int(first.timestamp()) + 3600 * n for n in range(13 * 24)]
            return [
                {
                    "hourly_units": {"precipitation": "mm", "temperature_2m": "°C"},
                    "hourly": {
                        "time": times,
                        "precipitation": [snow.get(r.id, 0.0) / 24] * len(times),
                        "temperature_2m": [-5.0] * len(times),
                    },
                }
                for r in REGISTER.resorts
            ]
        if parts.hostname == snotel.HOST:
            return water or []
        if page and "mtspokane" in url:
            return page
        if bachelor and "mtbachelor" in url:
            return bachelor["lifts" in url]
        return SourceError("http_404")

    return FakeFetcher(answer)


def page(at):
    """The results of the page, as each run of the collector stores them first."""
    return {"schema": 1, "run_at": at.isoformat(), "days": []}


def station_answer(*inches):
    """The water at the station of White Pass at 07:00 of 30 and 31 December."""
    dates = ("2026-12-30 07:00", "2026-12-31 07:00")
    values = [{"date": d, "value": v} for d, v in zip(dates, inches, strict=True)]
    element = {"elementCode": "WTEQ", "storedUnitCode": "in"}
    return [
        {"stationTriplet": "692:WA:SNTL", "data": [{"stationElement": element, "values": values}]}
    ]


class FakeRouter(router.Router):
    """Minutes by resort, and a record of what was asked."""

    def __init__(self, minutes=None, down=False):
        super().__init__("http://router.example/route", time(6, 0), open_=self.never)
        self.minutes = minutes or {}
        self.down, self.asked = down, 0

    def never(self, *_, **__):
        raise AssertionError("a test calls no router")

    def drive(self, start, end, ski_day, closures):
        self.asked += 1
        if self.down:
            raise router.RouterError("no_connection")
        resort = next(r.id for r in REGISTER.resorts if (r.lat, r.lon) == end)
        return self.minutes.get(resort, 120), 100.0


FAR = FakeRouter({"mt-spokane": 300})


class NoAnswerFor(FakeRouter):
    """The router gives no drive to one resort."""

    def __init__(self, resort):
        super().__init__({"mt-spokane": 300})
        self.end = next((r.lat, r.lon) for r in REGISTER.resorts if r.id == resort)

    def drive(self, start, end, ski_day, closures):
        if end == self.end:
            raise router.RouterError("broken_answer")
        return super().drive(start, end, ski_day, closures)


class Slow(FakeRouter):
    """Each drive takes 20 seconds of a clock of its own."""

    def __init__(self):
        super().__init__({"mt-spokane": 300})
        self.clock, self.pairs = 1000.0, []

    def drive(self, start, end, ski_day, closures):
        self.clock += 20
        self.pairs.append((start, end, ski_day))
        return super().drive(start, end, ski_day, closures)


class Flow(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.store = MemoryStore(PEOPLE)

    def collect(self, now=NOW, **more):
        self.store.save_page(page(now))
        return commands.collect(self.store, REGISTER, sources(now, **more), now)

    def decide(self, now=NOW, drives=None):
        drives = drives or FakeRouter({"mt-spokane": 300})
        calls = commands.decide(self.store, REGISTER, drives, now)
        return {c.ski_day: c for c in calls}

    def test_from_the_sources_to_the_call(self):
        result = self.collect()
        self.assertEqual(result["votes"], sorted(rules.CENTERS))
        calls = self.decide()
        self.assertEqual(len(calls), 10)
        call = calls[DAY].call
        self.assertEqual((call.outcome, call.pick), (rules.PICK, "white-pass"))
        self.assertEqual(call.confidence_before_steps, "high")
        self.assertEqual(call.steps, [rules.STEP_OPEN, rules.STEP_PASS])
        self.assertEqual(call.confidence, "low")
        self.assertEqual(calls[DAY].choices["nbm"], "white-pass")

    def test_the_first_model_of_a_center_votes_where_it_reaches(self):
        self.collect()
        used = {}
        for (day, resort, center), f in commands.choose_votes(
            self.store.newest_facts("open_meteo:", NOW)
        ).items():
            if resort == "white-pass" and center in ("noaa", "canada"):
                used.setdefault(f.model, []).append(day.isoformat())
        self.assertEqual(sorted(used["gem_hrdps_continental"]), ["2026-12-31", "2027-01-01"])
        self.assertEqual(sorted(used["ncep_rrfs_conus"])[-1], "2027-01-02")
        self.assertEqual(sorted(used["gem_global"])[0], "2027-01-02")
        self.assertEqual(sorted(used["gfs_global"])[0], "2027-01-03")

    def test_the_fallback_votes_when_the_first_model_fails(self):
        self.collect(fail=["ncep_rrfs_conus"])
        votes = self.decide()[DAY].votes
        f = self.store.facts[
            next(v.fact_id for v in votes if (v.resort_id, v.center) == ("white-pass", "noaa"))
        ]
        self.assertEqual(f.model, "gfs_global")

    def test_each_command_two_times_adds_no_row(self):
        self.collect()
        self.decide()
        sizes = [len(x) for x in (self.store.facts, self.store.calls, self.store.publications)]
        self.collect(NOW + timedelta(minutes=2))
        self.decide(NOW + timedelta(minutes=3))
        self.assertEqual(
            sizes, [len(x) for x in (self.store.facts, self.store.calls, self.store.publications)]
        )
        self.assertEqual(len(self.store.runs), 1)

    def test_a_failed_source_is_a_missing_vote_and_never_the_old_value(self):
        self.collect()
        later = NOW + timedelta(hours=6)
        self.collect(later, fail=["ecmwf_ifs", "icon_global", "ukmo"])
        call = self.decide(later)[DAY]
        row = next(r for r in call.call.rows if r.id == "white-pass")
        self.assertEqual(row.votes_arrived, 2)
        self.assertEqual((call.call.pick, call.call.confidence_before_steps), ("white-pass", "low"))

    def test_with_no_forecast_at_all(self):
        self.assertEqual(self.collect(fail=["open-meteo"])["votes"], [])
        self.assertEqual(self.decide()[DAY].call.outcome, rules.NO_FORECAST)

    def test_old_reads_do_not_count(self):
        self.collect()
        self.assertEqual(self.decide(NOW + timedelta(hours=12))[DAY].call.outcome, rules.PICK)
        late = self.decide(NOW + timedelta(hours=12, seconds=1))
        self.assertEqual(late[DAY].call.outcome, rules.NO_FORECAST)

    def test_no_snow_and_no_pick(self):
        self.collect(snow={"white-pass": 4.9})
        self.assertEqual(self.decide()[DAY].call.outcome, rules.NO_NEW_SNOW)

    def test_with_no_people_there_is_no_pick_and_no_score(self):
        self.store.the_people = []
        self.collect()
        call = self.decide()[DAY]
        self.assertEqual((call.call.outcome, call.choices), (rules.NO_PEOPLE, {}))

    def test_the_reference_starts_give_a_call_that_says_so(self):
        self.store.the_people = REFERENCE
        self.collect()
        calls = self.decide()
        self.assertEqual({c.reference for c in calls.values()}, {True})
        self.assertEqual(
            (calls[DAY].call.pick, set(calls[DAY].limits.values())), ("white-pass", {240})
        )
        self.store.the_people = [*REFERENCE, PEOPLE[0]]
        calls = self.decide()
        self.assertEqual({c.reference for c in calls.values()}, {False})
        self.assertEqual(calls[DAY].limits, {"p1": 240})
        self.store.the_people = REFERENCE
        self.assertEqual({c.reference for c in self.decide().values()}, {True})

    def test_the_log_says_that_a_call_is_of_the_reference(self):
        logging.disable(logging.NOTSET)
        self.collect()
        for people, there in ((REFERENCE, True), (PEOPLE, False)):
            self.store.the_people = people
            with self.assertLogs("ski_planner.commands", "INFO") as log:
                self.decide()
            self.assertEqual({"(reference starts" in x for x in log.output}, {there})

    def test_the_call_of_a_person_is_the_same_with_and_without_the_reference(self):
        """Also on the first morning, when the call of the evening before was of the
        reference, and the station got nothing of what it said."""
        found = []
        for others in (REFERENCE, []):
            self.store = MemoryStore(others)
            self.collect()
            self.assertEqual(self.decide()[DAY].reference, bool(others))
            self.store.the_people = [*others, PEOPLE[1]]
            self.station(DAY, 2.0)
            morning = datetime(2026, 12, 31, 18, 20, tzinfo=UTC)
            self.collect(morning)
            found.append(self.decide(morning))
        self.assertEqual(found[0], found[1])
        call = found[0][date(2027, 1, 1)]
        self.assertEqual((call.call.outcome, call.reference), (rules.PICK, False))
        self.assertIn(rules.STEP_MISSED, call.call.steps)

    def test_a_router_that_is_down_is_not_a_drive_past_the_limit(self):
        self.collect()
        down = FakeRouter(down=True)
        self.assertEqual(self.decide(drives=down)[DAY].call.outcome, rules.DRIVES_NOT_KNOWN)
        self.assertEqual(down.asked, 3)
        self.assertEqual(self.store.the_drives, {})

    def test_a_drive_is_asked_one_time_a_day_and_again_for_a_new_area(self):
        self.collect()
        first = FakeRouter()
        self.decide(drives=first)
        self.assertEqual(first.asked, 2 * 18 * 10)
        second = FakeRouter()
        self.decide(drives=second)
        self.assertEqual(second.asked, 0)
        self.store.the_people = [PEOPLE[0], Person("p2", 47.0, -120.5, 240)]
        third = FakeRouter()
        self.decide(drives=third)
        self.assertEqual(third.asked, 18 * 10)

    def test_no_start_point_leaves_the_app(self):
        """Section 7, row 5: no outside request and no log holds an area."""
        logging.disable(logging.NOTSET)
        fetcher = sources()
        with self.assertLogs("ski_planner", "DEBUG") as log:
            commands.collect(self.store, REGISTER, fetcher, NOW)
            self.decide(drives=FakeRouter(down=True))
            self.decide()
        # As numbers: the text "46.6" is also the start of 46.638, White Pass.
        starts = {n for p in PEOPLE for n in (p.lat, p.lon)}
        for text in (*fetcher.urls, *log.output):
            numbers = {float(n) for n in re.findall(r"-?\d+\.\d+", text)}
            self.assertEqual(numbers & starts, set())
        known = {(str(r.lat), str(r.lon)) for r in REGISTER.resorts}
        for url in fetcher.urls:
            query = parse_qs(urlsplit(url).query)
            if "latitude" in query:
                points = zip(query["latitude"][0].split(","), query["longitude"][0].split(","))
                self.assertLessEqual(set(points), known)

    def test_the_collector_calls_the_hosts_of_the_network_policy_only(self):
        fetcher = sources()
        commands.collect(self.store, REGISTER, fetcher, NOW)
        self.assertEqual({urlsplit(u).hostname for u in fetcher.urls}, poc.HOSTS)
        self.assertEqual(
            poc.HOSTS,
            {
                "api.open-meteo.com",
                "wcc.sc.egov.usda.gov",
                "api.mtbachelor.com",
                "www.mtspokane.com",
            },
        )

    def test_the_report_is_stored_and_counts_for_the_next_ski_day(self):
        page = (Path(__file__).resolve().parent / "data" / "mt-spokane.html").read_text()
        result = self.collect(page=page)
        self.assertEqual(result["failed"]["report:mt-bachelor"], "http_404")
        calls = self.decide()
        about = [calls[DAY + timedelta(days=n)].resorts["mt-spokane"] for n in range(2)]
        self.assertEqual([a.open_status for a in about], ["open", "not_known"])
        self.assertEqual(len(about[0].report_fact_ids), 5)

    def test_a_command_on_its_own_reads_a_report_four_times_a_day_at_most(self):
        asked = 0
        for hour in range(24):
            at = NOW + timedelta(hours=hour)
            fetcher = sources(at)
            commands.collect(self.store, REGISTER, fetcher, at)
            asked += sum("mtspokane" in u for u in fetcher.urls)
        self.assertEqual(asked, 4)

    def test_a_report_of_before_is_not_stored_as_a_new_read(self):
        newest = reports.Newest(NOW - timedelta(hours=1))
        commands.collect(self.store, REGISTER, sources(), NOW, newest)
        self.assertIsNone(self.store.last_read_at("report:mt-spokane"))

    def station(self, day, mm):
        start, end = skiday.window(day)
        found = [
            station_fact("692:WA:SNTL", start, 500.0, NOW),
            station_fact("692:WA:SNTL", end, 500.0 + mm, NOW),
            station_fact("791:WA:SNTL", start, 300.0, NOW),
            station_fact("791:WA:SNTL", end, 320.0, NOW),
        ]
        self.store.facts |= {f.id: f for f in found}

    def test_the_score_and_the_day_after_a_miss(self):
        """The evening call said 9 cm at White Pass, and the station got 2 mm."""
        self.collect()
        self.decide()
        self.station(DAY, 2.0)
        morning = datetime(2026, 12, 31, 18, 20, tzinfo=UTC)
        for _ in range(2):
            scores = commands.score(self.store, REGISTER, morning)
        self.assertEqual(list(scores), [DAY])
        by_picker = {s.picker: s for s in scores[DAY]}
        self.assertEqual(by_picker["rule"].ratio, 0.1)
        self.assertEqual(len(by_picker), 8)
        self.assertEqual(self.store.errors[DAY, "ecmwf", "white-pass"], (9.0, 2.0))
        self.collect(morning)
        call = self.decide(morning)[date(2027, 1, 1)]
        self.assertIn(rules.STEP_MISSED, call.call.steps)
        self.assertIn("yesterday_missed_station", call.resorts["white-pass"].conflicts)

    def test_the_score_takes_the_call_of_the_evening_before(self):
        self.collect()
        self.decide()
        night = datetime(2026, 12, 31, 9, 37, tzinfo=UTC)
        self.collect(night, snow={"stevens-pass": 30.0})
        self.assertEqual(self.decide(night)[DAY].call.pick, "stevens-pass")
        self.station(DAY, 2.0)
        scores = commands.score(self.store, REGISTER, datetime(2026, 12, 31, 18, 20, tzinfo=UTC))
        self.assertEqual(scores[DAY][0].resort_id, "white-pass")

    @mock.patch.object(snow, "CORRECTION_ON", True)
    def test_the_correction_after_30_days_when_it_is_on(self):
        for n in range(30):
            day = DAY - timedelta(days=n + 1)
            for c in rules.CENTERS:
                self.store.errors[day, c, "white-pass"] = (10.0, 5.0)
        self.collect()
        call = self.decide()[DAY]
        self.assertEqual(call.call.pick, "stevens-pass")
        vote = next(v for v in call.votes if (v.resort_id, v.center) == ("white-pass", "ecmwf"))
        self.assertEqual((vote.raw_cm, vote.factor, str(vote.snow_in)), (9.0, 0.5, "1.8"))
        rival = next(v for v in call.votes if (v.resort_id, v.center) == ("white-pass", "nbm"))
        self.assertEqual(rival.factor, 1.0)


class ReferenceRuns:
    """Runs of the reference that lack a drive. A subclass gives self.store."""

    MORNING = datetime(2026, 12, 31, 18, 20, tzinfo=UTC)

    def run_at(self, at, way):
        self.store.save_page(page(at))
        commands.collect(self.store, REGISTER, sources(at), at)
        calls = commands.decide(self.store, REGISTER, way, at)
        return next(c for c in calls if c.ski_day == DAY)

    def rule_score(self):
        """The score of the rule for 31 December, or None when the day has none."""
        water = station_answer(20.0, 20.4)
        commands.collect(self.store, REGISTER, sources(self.MORNING, water=water), self.MORNING)
        found = commands.score(self.store, REGISTER, self.MORNING)[DAY]
        return next((s for s in found if s.picker == "rule"), None)

    def test_a_missing_drive_gives_no_pick_and_no_score(self):
        new = self.run_at(NOW, NoAnswerFor("white-pass"))
        self.assertEqual((new.call.outcome, new.call.pick), (rules.DRIVES_NOT_KNOWN, None))
        self.assertEqual((new.choices, new.reference), ({}, True))
        self.assertIsNone(self.rule_score())

    def test_a_day_with_no_pick_is_not_a_day_with_no_complete_run(self):
        self.store.save_page(page(NOW))
        commands.collect(self.store, REGISTER, sources(NOW, snow={}), NOW)
        new = commands.decide(self.store, REGISTER, FAR, NOW)[0]
        self.assertEqual(new.call.outcome, rules.NO_NEW_SNOW)
        self.assertEqual(self.rule_score().status, rules.SCORE_NO_PICK)

    def test_a_later_complete_run_stores_the_pick(self):
        """The same forecast, and only the drive is new."""
        self.run_at(NOW, NoAnswerFor("white-pass"))
        new = self.run_at(NOW + timedelta(hours=1), FAR)
        self.assertEqual((new.call.outcome, new.call.pick), (rules.PICK, "white-pass"))
        score = self.rule_score()
        self.assertEqual((score.status, score.resort_id), (rules.SCORED, "white-pass"))

    def test_an_incomplete_run_does_not_hide_the_complete_one_before(self):
        self.run_at(NOW, FAR)
        self.forget_the_drives()
        new = self.run_at(NOW + timedelta(hours=6), NoAnswerFor("white-pass"))
        self.assertEqual(new.call.outcome, rules.DRIVES_NOT_KNOWN)
        self.assertEqual(self.rule_score().resort_id, "white-pass")

    def test_a_complete_run_of_two_days_before_is_too_old(self):
        self.run_at(NOW - timedelta(days=1), FAR)
        self.forget_the_drives()
        self.run_at(NOW, NoAnswerFor("white-pass"))
        self.assertIsNone(self.rule_score())

    def test_a_complete_run_can_stand_in_for_24_hours(self):
        """The number itself, on both sides: until 20:00 Pacific of 30 December."""
        evening = datetime(2026, 12, 31, 4, 0, tzinfo=UTC)
        self.run_at(evening - timedelta(hours=24, seconds=1), FAR)
        self.forget_the_drives()
        self.run_at(evening - timedelta(hours=1), NoAnswerFor("white-pass"))
        self.assertIsNone(self.rule_score())

    def test_a_complete_run_of_just_24_hours_before_still_counts(self):
        evening = datetime(2026, 12, 31, 4, 0, tzinfo=UTC)
        self.run_at(evening - timedelta(hours=24), FAR)
        self.forget_the_drives()
        self.run_at(evening - timedelta(hours=1), NoAnswerFor("white-pass"))
        self.assertEqual(self.rule_score().resort_id, "white-pass")

    EVENING = datetime(2026, 12, 31, 4, 0, tzinfo=UTC)  # 20:00 Pacific

    def test_a_stop_of_25_hours_gives_no_score_and_is_counted(self):
        """The page showed no call on that evening. The call itself was complete."""
        new = self.run_at(self.EVENING - timedelta(hours=25), FAR)
        self.assertEqual(new.call.pick, "white-pass")
        score = self.rule_score()
        self.assertEqual((score.status, score.ratio), (rules.SCORE_TOO_OLD, None))
        found = commands.score(self.store, REGISTER, self.MORNING)[DAY]
        self.assertEqual({s.status for s in found}, {rules.SCORE_TOO_OLD})
        self.assertEqual({s.picker for s in found}, {"rule", *new.choices})
        self.assertEqual(self.scored_call(), new.id)

    def test_a_stop_after_a_missing_drive_is_counted_too(self):
        self.run_at(self.EVENING - timedelta(hours=25), NoAnswerFor("white-pass"))
        self.assertEqual(self.rule_score().status, rules.SCORE_TOO_OLD)

    def test_the_score_has_the_edge_of_the_page(self):
        """At just 24 hours both have a call, and one second later none has."""
        for more, there in ((0, True), (1, False)):
            with self.subTest(more):
                self.start_again()
                at = self.EVENING - timedelta(hours=24, seconds=more)
                self.run_at(at, FAR)
                self.assertEqual(self.rule_score().status == rules.SCORED, there)
                data = {"run_at": at.isoformat(), "days": [{"date": str(DAY), "resorts": []}]}
                data["resorts"] = []
                start = [api.Start(47.04, -122.90, 240)]
                shown = api.make_call(data, DAY, start, FAR, (), self.EVENING)
                self.assertEqual(shown["reason"] != "forecasts_too_old", there)

    def test_an_unchanged_call_of_a_running_collector_is_scored(self):
        """Its one publication is 30 hours old, and the page had newer results. Today a
        pick cannot stay the same for so long, because the rules refuse an old run of a
        model. So this test sets the state itself: a later run with no change stores the
        page and the mark."""
        self.run_at(self.EVENING - timedelta(hours=30), FAR)
        later = self.EVENING - timedelta(hours=5)
        self.store.save_page(page(later))
        self.store.calls_are_stored(later)
        self.assertEqual(self.publications(), 1)
        self.assertEqual(self.rule_score().status, rules.SCORED)

    def test_a_second_run_with_no_change_has_the_mark(self):
        """The same as above with two real runs, one hour apart."""
        first = self.run_at(NOW, FAR)
        at = NOW + timedelta(hours=1)
        self.assertEqual(self.run_at(at, FAR).id, first.id)
        self.assertEqual(self.publications(), 1)
        self.assertEqual(self.store.page_run_before(self.EVENING).run_at, at)
        self.assertEqual(self.rule_score().status, rules.SCORED)

    def test_a_page_with_no_calls_gives_no_score_and_is_counted(self):
        """The calls stopped 30 hours before the evening, or in the last run only. The page
        went on, as after a failed migration, and showed what nobody can judge now."""
        for hours in (30, 11):
            with self.subTest(hours):
                self.start_again()
                old = self.run_at(self.EVENING - timedelta(hours=hours), FAR)
                self.store.save_page(page(self.EVENING - timedelta(hours=5)))
                score = self.rule_score()
                self.assertEqual((score.status, score.ratio), (rules.SCORE_CALLS_MISSING, None))
                self.assertEqual(self.scored_call(), old.id)

    def test_a_later_try_of_the_same_run_sets_the_mark(self):
        at = self.EVENING - timedelta(hours=5)
        self.run_at(at - timedelta(hours=6), FAR)
        self.store.save_page(page(at))
        self.assertFalse(self.store.page_run_before(self.EVENING).calls_stored)
        self.run_at(at, FAR)
        self.assertEqual(self.rule_score().status, rules.SCORED)

    def test_a_run_that_stops_in_its_calls_has_no_mark(self):
        at = self.EVENING - timedelta(hours=5)
        with (
            mock.patch.object(self.store, "publish", side_effect=RuntimeError("not expected")),
            self.assertRaises(RuntimeError),
        ):
            self.run_at(at, FAR)
        self.assertFalse(self.store.page_run_before(self.EVENING).calls_stored)

    def test_the_mark_finds_the_page_of_a_run_with_parts_of_a_second(self):
        at = NOW.replace(microsecond=123456)
        self.store.save_page(page(NOW.replace(microsecond=0)))
        commands.collect(self.store, REGISTER, sources(at), at)
        commands.decide(self.store, REGISTER, FAR, at)
        self.assertTrue(self.store.page_run_before(self.EVENING).calls_stored)

    def test_the_score_names_the_call_that_it_judged(self):
        """The complete one, and not the newer one that lacks a drive."""
        good = self.run_at(NOW, FAR)
        self.forget_the_drives()
        newer = self.run_at(NOW + timedelta(hours=6), NoAnswerFor("white-pass"))
        self.assertNotEqual(good.id, newer.id)
        self.rule_score()
        self.assertEqual(self.scored_call(), good.id)

    def test_no_forecast_keeps_its_own_outcome(self):
        """Also when a drive is missing: the drive is not the reason."""
        for way in (NoAnswerFor("white-pass"), FAR):
            new = commands.decide(self.store, REGISTER, way, NOW)[0]
            self.assertEqual((new.call.outcome, new.choices), (rules.NO_FORECAST, {}))

    def test_no_older_pick_stands_in_for_a_missing_forecast(self):
        self.assertEqual(self.run_at(NOW - timedelta(hours=13), FAR).call.pick, "white-pass")
        new = commands.decide(self.store, REGISTER, FAR, NOW)[0]
        self.assertEqual(new.call.outcome, rules.NO_FORECAST)
        self.assertIsNone(self.rule_score())

    def test_a_run_asks_for_ten_minutes_and_the_next_one_goes_on(self):
        slow = Slow()
        with mock.patch.object(commands, "monotonic", lambda: slow.clock):
            for n in range(2):
                at = NOW + timedelta(hours=6 * n)
                commands.collect(self.store, REGISTER, sources(at), at)
                calls = commands.decide(self.store, REGISTER, slow, at)
                self.assertEqual(len(slow.pairs), 30 * (n + 1))
                self.assertEqual(calls[-1].call.outcome, rules.DRIVES_NOT_KNOWN)
        self.assertEqual(len(set(slow.pairs)), 60)  # none was asked two times
        self.assertEqual(calls[0].call.pick, "white-pass")  # the next day is complete


class ReferenceInMemory(ReferenceRuns, unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.store = MemoryStore(REFERENCE)

    def forget_the_drives(self):
        self.store.the_drives.clear()

    def start_again(self):
        self.store = MemoryStore(REFERENCE)

    def publications(self):
        return sum(day == DAY for day, _, _ in self.store.publications)

    def scored_call(self):
        return self.store.scored_calls[DAY, "rule"]

    def warnings_of(self, way):
        logging.disable(logging.NOTSET)
        with self.assertLogs("ski_planner.commands", "WARNING") as log:
            self.run_at(NOW, way)
        return [r.getMessage() for r in log.records if "not complete" in r.getMessage()]

    def test_a_warning_names_the_resort_that_has_no_drive(self):
        said = self.warnings_of(NoAnswerFor("white-pass"))
        self.assertEqual(
            said[0], "day 2026-12-31: this run is not complete, no drive to white-pass"
        )
        for text in said:
            for private in ("Olympia", "Yakima", "47.04", "46.6", REFERENCE[0].id):
                self.assertNotIn(private, text)

    def test_the_warning_is_short_when_no_resort_has_a_drive(self):
        way = FakeRouter()
        with mock.patch.object(way, "drive", side_effect=router.RouterError("timeout")):
            said = self.warnings_of(way)
        self.assertRegex(said[0], r"no drive to [a-z0-9-]+, [a-z0-9-]+, [a-z0-9-]+ and 15 more$")

    def test_a_missing_drive_of_a_person_gives_no_such_warning(self):
        self.store.the_people = PEOPLE
        logging.disable(logging.NOTSET)
        with self.assertLogs("ski_planner.commands", "INFO") as log:
            self.run_at(NOW, NoAnswerFor("white-pass"))
        self.assertNotIn("not complete", " ".join(log.output))

    def test_the_log_of_a_day_with_no_complete_run(self):
        self.run_at(NOW, NoAnswerFor("white-pass"))
        logging.disable(logging.NOTSET)
        with self.assertLogs("ski_planner.commands", "INFO") as log:
            self.rule_score()
        self.assertIn("day 2026-12-31: no complete call", " ".join(log.output))

    def test_a_person_still_gets_a_call_with_a_missing_drive(self):
        """As before: the rule leaves the resort out and says so."""
        self.store.the_people = PEOPLE
        new = self.run_at(NOW, NoAnswerFor("white-pass"))
        self.assertEqual((new.call.outcome, new.call.pick), (rules.PICK, "stevens-pass"))
        self.assertIn("rule", new.choices)


class RunAll(unittest.TestCase):
    """The score and the calls do not wait for each other."""

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.store = MemoryStore(REFERENCE)
        at = datetime(2026, 12, 30, 21, 37, tzinfo=UTC)
        self.store.save_page(page(at))
        commands.collect(self.store, REGISTER, sources(at), at)
        commands.decide(self.store, REGISTER, FAR, at)
        self.store.the_drives.clear()
        self.before = len(self.store.calls)

    def run_all(self, way):
        at = datetime(2026, 12, 31, 18, 20, tzinfo=UTC)
        water = station_answer(20.0, 20.4)
        commands.run_all(self.store, REGISTER, sources(at, water=water), None, way, at)

    def test_a_broken_way_to_the_calls_leaves_the_score(self):
        way = FakeRouter()
        with (
            mock.patch.object(way, "drive", side_effect=RuntimeError("not expected")),
            self.assertRaises(RuntimeError),
        ):
            self.run_all(way)
        self.assertEqual(self.store.scores[DAY, "rule"].resort_id, "white-pass")
        self.assertEqual(len(self.store.calls), self.before)

    def test_a_broken_score_leaves_the_calls(self):
        with (
            mock.patch.object(self.store, "save_scores", side_effect=RuntimeError("not expected")),
            self.assertRaises(RuntimeError),
        ):
            self.run_all(FAR)
        self.assertEqual(self.store.scores, {})
        self.assertGreater(len(self.store.calls), self.before)

    def test_the_log_has_both_errors_when_both_fail(self):
        way = FakeRouter()
        logging.disable(logging.NOTSET)
        with (
            mock.patch.object(self.store, "save_scores", side_effect=KeyError("private")),
            mock.patch.object(way, "drive", side_effect=ZeroDivisionError("private")),
            self.assertLogs("ski_planner", "ERROR") as log,
        ):
            try:
                self.run_all(way)
            except Exception as e:
                main.log_stop(e)
        said = " ".join(log.output)
        self.assertIn("KeyError", said)
        self.assertIn("ZeroDivisionError", said)
        self.assertNotIn("private", said)


class BothPaths(unittest.TestCase):
    """The stored call and the call of the page, from the same answers."""

    DATA = Path(__file__).resolve().parent / "data"

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.store = MemoryStore(PEOPLE)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_both(self, now, **more):
        """For each day: the stored call, the answer of the page and its rows."""
        commands.collect(self.store, REGISTER, sources(now, **more), now)
        stored = commands.decide(self.store, REGISTER, FakeRouter(), now)
        poc.run(sources(now, **more), REGISTER, self.folder, now)
        page = api.page_data(json.loads((self.folder / "results.json").read_text()))
        starts = [api.Start(p.lat, p.lon, p.limit_minutes) for p in PEOPLE]
        rows = {d["date"]: {r["id"]: r for r in d["resorts"]} for d in page["days"]}
        out = []
        for call in stored:
            if str(call.ski_day) in rows:
                answer = api.make_call(
                    page, call.ski_day, starts, FakeRouter(), REGISTER.closures, now
                )
                out.append((call, answer, rows[str(call.ski_day)]))
        return out

    def test_the_same_pick_after_30_days_of_scores(self):
        """With the correction in one path only, White Pass would lose half of
        its snow there, and the pick would be Stevens Pass."""
        for n in range(40):
            for c in rules.CENTERS:
                self.store.errors[DAY - timedelta(days=n + 1), c, "white-pass"] = (10.0, 5.0)
        found = self.run_both(NOW, snow={"white-pass": 9.0, "stevens-pass": 8.0})
        self.assertEqual(len(found), 7)
        for call, answer, _ in found:
            self.assertEqual((call.call.pick, answer["pick"]), ("white-pass", "white-pass"))
            self.assertEqual({v.factor for v in call.votes}, {1.0})
            medians = {r.id: float(r.median_in) for r in call.call.rows}
            self.assertEqual(medians, {r["id"]: r["median_in"] for r in answer["ranking"]})

    def bachelor(self, stated, lift="closed"):
        text = (self.DATA / "mt-bachelor-snow.txt").read_text()
        said = "Published Date: 2026-12-30 07:30:00"
        self.assertIn(said, text)
        text = text.replace(said, f"Published Date: {stated}" if stated else "")
        lifts = (self.DATA / "mt-bachelor-lifts-at-night.txt").read_text()
        return text, re.sub(r"(Lift (2|3|14) .*?)closed", rf"\1{lift}", lifts)

    def first(self, resort, now, **more):
        """The next ski day. Snow falls at this resort only, so only its report
        could take the pick away."""
        call, answer, rows = self.run_both(now, snow={resort: 20.0}, **more)[0]
        self.assertEqual((call.call.pick, answer["pick"]), (resort, resort))
        row = next(r for r in call.call.rows if r.id == resort)
        self.assertIsNone(row.removed)
        self.assertEqual(call.call.steps, answer["confidence_steps"])
        self.assertEqual(
            call.resorts[resort].open_status, rows[resort]["report"]["fields"]["open_status"]
        )
        return call.call.steps, rows[resort]["report"]["fields"]

    def test_zero_lifts_never_take_a_resort_out(self):
        for name, stated, now in (
            ("stated 06:00, read 11:30", "2026-12-30 06:00:00", (19, 30)),
            ("stated the day before", "2026-12-29 15:00:00", (19, 30)),
            ("a wind hold at noon", "2026-12-30 11:55:00", (20, 0)),
        ):
            with self.subTest(name):
                self.setUp()
                now = datetime(2026, 12, 30, *now, tzinfo=UTC)
                steps, said = self.first("mt-bachelor", now, bachelor=self.bachelor(stated))
                self.assertEqual(steps, [rules.STEP_OPEN, rules.STEP_PASS])
                self.assertEqual((said["lifts_open"], said["none_open"]), (0, "lifts"))
                self.assertIsNone(said["none_open_time"])

    def test_zero_trails_never_take_a_resort_out(self):
        page = (self.DATA / "mt-spokane.html").read_text().replace("<td>48</td>", "<td>0</td>")
        now = datetime(2026, 12, 30, 19, 30, tzinfo=UTC)
        steps, said = self.first("mt-spokane", now, page=page)
        self.assertEqual(steps, [rules.STEP_OPEN, rules.STEP_PASS])
        self.assertEqual(said["none_open"], "trails")
        self.assertEqual(said["none_open_time"], "2026-12-30T13:00:00Z")

    def test_a_zero_with_no_time_at_all(self):
        steps, said = self.first("mt-bachelor", NOW, bachelor=self.bachelor(None))
        self.assertEqual(steps, [rules.STEP_REPORT, rules.STEP_OPEN, rules.STEP_PASS])
        self.assertEqual((said["none_open"], said["none_open_time"]), ("lifts", None))
        self.assertIsNone(said["time"])

    def test_a_count_above_zero_is_open(self):
        steps, said = self.first(
            "mt-bachelor", NOW, bachelor=self.bachelor("2026-12-30 07:30:00", "open")
        )
        self.assertEqual(steps, [rules.STEP_PASS])
        self.assertEqual((said["lifts_open"], said["none_open"]), (3, None))

    def test_an_old_report_does_not_count(self):
        """One second over 24 hours. Before that the same report says open."""
        limit = datetime(2026, 12, 31, 13, tzinfo=UTC)
        page = (self.DATA / "mt-spokane.html").read_text()
        steps, _ = self.first("mt-spokane", limit, page=page)
        self.assertEqual(steps, [rules.STEP_PASS])
        for text in (page, page.replace("<td>48</td>", "<td>0</td>")):
            self.setUp()
            steps, said = self.first("mt-spokane", limit + timedelta(seconds=1), page=text)
            self.assertEqual(steps, [rules.STEP_REPORT, rules.STEP_OPEN, rules.STEP_PASS])
            self.assertEqual((said["trails_open"], said["none_open"]), (None, None))


class StoredVote(unittest.TestCase):
    """The stored path rounds a vote one time, after the factor."""

    # An extra rounding to 0.1 cm, 0.01 cm or 0.01 in changes one of these.
    CASES = ((4.951, "1.9"), (4.9532, "2.0"), (4.9428, "1.9"))

    def vote(self, cm, days=0):
        store = MemoryStore(PEOPLE)
        for n in range(days):
            for c in rules.CENTERS:
                store.errors[DAY - timedelta(days=n + 1), c, "white-pass"] = (10.0, 5.0)
        commands.collect(store, REGISTER, sources(snow={"white-pass": cm}), NOW)
        call = commands.decide(store, REGISTER, FakeRouter(), NOW)[0]
        return next(v for v in call.votes if (v.resort_id, v.center) == ("white-pass", "ecmwf"))

    def test_with_no_correction(self):
        for cm, shown in self.CASES:
            with self.subTest(cm):
                self.assertEqual(str(self.vote(cm).snow_in), shown)

    @mock.patch.object(snow, "CORRECTION_ON", True)
    def test_after_the_factor(self):
        for cm, shown in self.CASES:
            with self.subTest(cm):
                vote = self.vote(2 * cm, days=30)
                self.assertEqual((vote.factor, str(vote.snow_in)), (0.5, shown))

    def test_a_new_version_of_the_rules_gives_a_new_call(self):
        store = MemoryStore(PEOPLE)
        commands.collect(store, REGISTER, sources(), NOW)
        first, same = (commands.decide(store, REGISTER, FakeRouter(), NOW)[0].id for _ in "ab")
        self.assertEqual(first, same)
        with mock.patch.object(rules, "RULES_VERSION", "next"):
            self.assertNotEqual(commands.decide(store, REGISTER, FakeRouter(), NOW)[0].id, first)


class Command(unittest.TestCase):
    """The poc command with and without a database."""

    URI = "postgresql://someone@db.example/ski"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "results.json"
        self.env = {"RESULTS_DIR": folder.name}
        self.fetcher = sources(datetime.now(UTC))
        self.store = MemoryStore(PEOPLE)

    def poc(self, open_store, **env):
        router_ = FakeRouter({"mt-spokane": 300})
        out = io.StringIO()
        with (
            mock.patch.object(main, "Fetcher", lambda *_: self.fetcher),
            mock.patch.object(main, "Router", lambda *_: router_),
            mock.patch.object(main, "open_store", open_store),
            mock.patch.object(main.forecast_loop, "turn"),
            mock.patch.object(main.signal, "signal"),
            contextlib.redirect_stdout(out),
        ):
            code = main.run_poc(config.load(self.env | env))
        return code, json.loads(out.getvalue())

    def test_with_no_database_the_app_runs_as_before(self):
        def never(_):
            raise AssertionError("there is no database")

        for env in ({}, {"DATABASE_URI": ""}, {"DATABASE_URI": "  "}):
            with self.subTest(env):
                code, result = self.poc(never, **env)
                self.assertEqual((code, len(result["votes"])), (0, 5))
                self.assertNotIn("database", result)
                self.assertEqual(json.loads(self.file.read_text())["schema"], 1)

    def test_with_no_database_the_library_is_not_loaded(self):
        code = "import sys, ski_planner.__main__; sys.exit('psycopg' in sys.modules)"
        path = os.pathsep.join(p for p in sys.path if p)
        done = subprocess.run([sys.executable, "-c", code], env=os.environ | {"PYTHONPATH": path})
        self.assertEqual(done.returncode, 0)

    def test_a_stored_command_needs_the_database(self):
        for name in main.STORED:
            with (
                mock.patch.dict(os.environ, self.env | {"DATABASE_URI": ""}),
                contextlib.redirect_stderr(io.StringIO()) as said,
            ):
                self.assertEqual(main.main([name]), 2)
            self.assertIn("DATABASE_URI is not set", said.getvalue())

    def test_the_same_read_goes_to_the_file_and_to_the_storage(self):
        code, result = self.poc(lambda _: self.store, DATABASE_URI=self.URI)
        self.assertEqual((code, result["database"]), (0, "stored"))
        self.assertEqual(self.store.pages, [json.loads(self.file.read_text())])
        self.assertEqual(len(self.fetcher.urls), len(set(self.fetcher.urls)))
        self.assertEqual(sum("ncep_nbm" in u for u in self.fetcher.urls), 2)
        day = json.loads(self.file.read_text())["days"][0]
        votes = {
            (v.resort_id, v.center): v.snow_in
            for c in self.store.calls.values()
            if str(c.ski_day) == day["date"]
            for v in c.votes
            if v.center in rules.CENTERS
        }
        file = {
            (r["id"], c): units.snow_in(v["cm"])
            for r in day["resorts"]
            for c, v in r["votes"].items()
            if v
        }
        self.assertEqual(votes, file)
        self.assertEqual(len(votes), 18 * 5)

    def test_the_page_is_stored_before_the_calls(self):
        """The calls can take minutes, or fail, and the page waits for neither."""
        order = []

        class Watched(MemoryStore):
            def __getattribute__(self, name):
                if name in ("save_page", "begin_run", "people", "publish", "save_scores"):
                    order.append(name)
                return super().__getattribute__(name)

        self.store = Watched(REFERENCE)
        self.poc(lambda _: self.store, DATABASE_URI=self.URI)
        self.assertEqual((order[0], order.count("save_page")), ("save_page", 1))
        self.assertIn("publish", order)

    def test_the_page_gets_nothing_of_the_reference(self):
        """The reference has a pick in the storage, and the file and the row that the
        page reads hold no pick, no start and no word of it."""
        self.store = MemoryStore(REFERENCE)
        code, result = self.poc(lambda _: self.store, DATABASE_URI=self.URI)
        self.assertEqual((code, result["database"]), (0, "stored"))
        self.assertIn(rules.PICK, {c.call.outcome for c in self.store.calls.values()})
        text = self.file.read_text()
        self.assertEqual(self.store.pages, [json.loads(text)])
        shown = (text + json.dumps(result)).lower()
        for word in ("reference", "olympia", "yakima", "pick", *(p.id for p in REFERENCE)):
            self.assertNotIn(word, shown)

    def test_a_database_that_fails_stops_nothing(self):
        def broken(_):
            raise OSError("no way to " + self.URI)

        with self.assertLogs("ski_planner", "ERROR") as log:
            code, result = self.poc(broken, DATABASE_URI=self.URI)
        self.assertEqual((code, result["database"]), (0, "failed"))
        self.assertTrue(self.file.is_file())
        self.assertNotIn("db.example", " ".join(log.output))
        self.assertNotIn("someone", " ".join(log.output))

    def test_the_address_of_the_database_is_not_in_the_settings_text(self):
        c = config.load(self.env | {"DATABASE_URI": self.URI})
        self.assertEqual(c.database_uri, self.URI)
        self.assertNotIn("db.example", repr(c))


def empty_database(test):
    """A new database: the migrations have run, and nobody is in it."""
    import psycopg

    from ski_planner.postgres import PostgresStore

    logging.disable(logging.CRITICAL)
    test.addCleanup(logging.disable, logging.NOTSET)
    url = os.environ["TEST_POSTGRES_URL"]
    with psycopg.connect(url, autocommit=True) as db:
        db.execute("DROP SCHEMA public CASCADE")
        db.execute("CREATE SCHEMA public")
    store = PostgresStore(url)
    test.addCleanup(store.close)
    store.migrate()
    return url, store


@unittest.skipUnless(os.environ.get("TEST_POSTGRES_URL"), "no TEST_POSTGRES_URL")
class ReferenceInPostgres(ReferenceRuns, unittest.TestCase):
    def setUp(self):
        _, self.store = empty_database(self)

    def forget_the_drives(self):
        self.store.db.execute("DELETE FROM drives")

    def start_again(self):
        self.store.close()
        _, self.store = empty_database(self)

    def publications(self):
        sql = "SELECT count(*) AS n FROM call_publications WHERE ski_day = %s"
        return self.store.db.execute(sql, (DAY,)).fetchone()["n"]

    def scored_call(self):
        row = self.store.db.execute(
            "SELECT call_id FROM scores WHERE ski_day = %s AND picker = 'rule'", (DAY,)
        ).fetchone()
        return row["call_id"]


@unittest.skipUnless(os.environ.get("TEST_POSTGRES_URL"), "no TEST_POSTGRES_URL")
class FlowInPostgres(unittest.TestCase):
    """The same flow on the real storage, two times."""

    def test_two_times(self):
        import psycopg

        from ski_planner.postgres import PostgresStore

        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        url = os.environ["TEST_POSTGRES_URL"]
        with psycopg.connect(url, autocommit=True) as db:
            db.execute("DROP SCHEMA public CASCADE")
            db.execute("CREATE SCHEMA public")
        tables = "facts source_reads collect_runs drives calls call_resorts call_votes "
        tables += "call_drives call_choices call_publications scores vote_errors"
        water = [
            {
                "stationTriplet": "692:WA:SNTL",
                "data": [
                    {
                        "stationElement": {"elementCode": "WTEQ", "storedUnitCode": "in"},
                        "values": [
                            {"date": "2026-12-30 07:00", "value": 20.0},
                            {"date": "2026-12-31 07:00", "value": 20.4},
                        ],
                    }
                ],
            }
        ]
        with PostgresStore(url) as store:
            store.migrate()
            store.db.execute(
                "INSERT INTO people (area_lat, area_lon, limit_minutes) "
                "VALUES (47.04, -122.90, 240), (46.60, -120.51, 240)"
            )

            def sizes():
                return {
                    t: store.db.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]  # noqa: S608
                    for t in tables.split()
                }

            evening, morning = [], []
            for n in range(2):
                at = NOW + timedelta(minutes=n)
                store.save_page(page(at))
                commands.collect(store, REGISTER, sources(at), at)
                calls = commands.decide(store, REGISTER, FakeRouter({"mt-spokane": 300}), at)
                self.assertEqual(calls[0].call.pick, "white-pass")
                evening.append(sizes())
            for n in range(2):
                at = datetime(2026, 12, 31, 18, 20 + n, tzinfo=UTC)
                commands.collect(store, REGISTER, sources(at, water=water), at)
                scores = commands.score(store, REGISTER, at)
                self.assertEqual(scores[DAY][0].ratio, 1.0)
                morning.append(sizes())
        self.assertEqual(evening[0], evening[1])
        self.assertEqual(morning[0], morning[1])
        self.assertEqual((evening[0]["calls"], morning[0]["scores"]), (10, 8))
        self.assertGreater(morning[0]["vote_errors"], 0)

    def test_the_reference_from_an_empty_table_to_the_score(self):
        from ski_planner import postgres

        url, store = empty_database(self)

        def one(sql):
            return tuple(store.db.execute(sql).fetchone().values())

        self.assertEqual(one("SELECT count(*) FROM people WHERE NOT reference"), (0,))
        page = {"schema": 1, "run_at": "2026-12-30T21:37:00Z", "days": []}
        store.save_page(page)
        commands.collect(store, REGISTER, sources(NOW), NOW)
        commands.decide(store, REGISTER, FAR, NOW)
        call = "SELECT pick, reference FROM calls WHERE ski_day = '2026-12-31'"
        self.assertEqual(one(call), ("white-pass", True))
        self.assertEqual(one("SELECT count(*) FROM calls WHERE NOT reference"), (0,))

        morning = datetime(2026, 12, 31, 18, 20, tzinfo=UTC)
        water = station_answer(20.0, 20.4)
        commands.collect(store, REGISTER, sources(morning, water=water), morning)
        commands.score(store, REGISTER, morning)
        rule = "SELECT status, resort_id, ratio::float, reference FROM scores WHERE picker = 'rule'"
        self.assertEqual(one(rule), ("scored", "white-pass", 1.0, True))
        self.assertEqual(one("SELECT count(*) FROM scores WHERE NOT reference"), (0,))
        summary = "SELECT reference, days_scored FROM score_summary WHERE picker = 'rule'"
        self.assertEqual(one(summary), (True, 1))

        # The page has no way to the reference: it shows the same with no such table.
        self.assertEqual(one("SELECT count(*) FROM current_calls"), (0,))
        self.assertEqual(postgres.newest_page(url, 1), page)
        store.db.execute("DROP TABLE people, drives, calls, call_choices, scores CASCADE")
        self.assertEqual(postgres.newest_page(url, 1), page)
        self.assertEqual(postgres.stored_places(url, 1), {})

    def test_a_person_gets_the_same_call_with_and_without_the_reference(self):
        found = []
        morning = datetime(2026, 12, 31, 18, 20, tzinfo=UTC)
        water = station_answer(20.0, 20.1)
        for forget in (False, True):
            _, store = empty_database(self)
            if forget:
                store.db.execute("DELETE FROM people WHERE reference")
            commands.collect(store, REGISTER, sources(NOW), NOW)
            commands.decide(store, REGISTER, FAR, NOW)
            store.db.execute(
                "INSERT INTO people (id, area_lat, area_lon, limit_minutes) VALUES "
                "('aaaaaaaa-0000-4000-8000-00000000000a', 46.60, -120.51, 240)"
            )
            commands.collect(store, REGISTER, sources(morning, water=water), morning)
            found.append(commands.decide(store, REGISTER, FAR, morning))
            shown = store.db.execute("SELECT id FROM current_calls ORDER BY ski_day").fetchall()
            self.assertLessEqual({c.id for c in found[-1]}, {r["id"] for r in shown})
            store.close()
        self.assertEqual(found[0], found[1])
        self.assertEqual({c.reference for c in found[0]}, {False})
        self.assertEqual(found[0][0].call.outcome, rules.PICK)

    def test_the_command_against_a_database_that_is_not_there(self):
        settings = config.load(
            {
                "RESULTS_DIR": tempfile.gettempdir(),
                "DATABASE_URI": "postgresql://x@127.0.0.1:1/x",
            }
        )
        with self.assertLogs("ski_planner", "ERROR") as log:
            self.assertEqual(main.store_run(settings, REGISTER, sources(), None, NOW), "failed")
        self.assertNotIn("127.0.0.1", " ".join(log.output))


if __name__ == "__main__":
    unittest.main()
