"""A storage in memory and a source that answers from the test."""

import json
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if (ROOT / "ski_planner").is_dir():  # in the image the package is on the path
    sys.path.insert(0, str(ROOT))

from ski_planner import facts  # noqa: E402
from ski_planner.fetch import SourceError  # noqa: E402
from ski_planner.rules import CENTERS  # noqa: E402
from ski_planner.snow import CORRECTION_AFTER_DAYS  # noqa: E402
from ski_planner.store import OldCall, PageRun  # noqa: E402


class MemoryStore:
    def __init__(self, people=()):
        self.the_people = list(people)
        self.runs, self.reads, self.facts = {}, {}, {}
        self.the_drives, self.calls, self.publications = {}, {}, []
        self.scores, self.errors = {}, {}
        self.scored_calls = {}
        self.pages = []
        self.runs_with_calls = set()
        self.places = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def migrate(self):
        return []

    def save_page(self, data):
        self.pages.append(data)

    def page_run_before(self, at):
        runs = [datetime.fromisoformat(p["run_at"]) for p in self.pages]
        newest = max((r for r in runs if r < at), default=None)
        return newest and PageRun(newest, newest in self.runs_with_calls)

    def calls_are_stored(self, run_at):
        self.runs_with_calls.add(run_at.replace(microsecond=0))

    def save_places(self, data):
        self.places = data

    def remove_places(self):
        self.places = None

    def begin_run(self, slot, started_at):
        self.runs[slot] = {"started_at": started_at, "finished_at": None}

    def save_read(self, slot, source_key, read_at, facts=(), error=None):
        assert slot in self.runs
        self.reads[slot, source_key] = (read_at, error)
        for f in facts:
            self.facts[f.id] = replace(f, read_at=read_at)

    def finish_run(self, slot, at, requests):
        self.runs[slot] |= {"finished_at": at, "requests": dict(requests)}

    def last_read_at(self, source_key):
        return max((at for (_, k), (at, _) in self.reads.items() if k == source_key), default=None)

    def newest_facts(self, prefix, since):
        newest = {}
        for (_, key), (at, error) in self.reads.items():
            if key.startswith(prefix) and (key not in newest or at > newest[key][0]):
                newest[key] = (at, error)
        good = {k: at for k, (at, error) in newest.items() if error is None and at >= since}
        return sorted(
            (f for f in self.facts.values() if good.get(f.source_key) == f.read_at),
            key=lambda f: f.id,
        )

    def station_readings(self, since):
        return [f for f in self.facts.values() if f.station_id and f.source_time >= since]

    def people(self):
        real = [p for p in self.the_people if not p.reference]
        return real or list(self.the_people)

    def drives(self, ski_day):
        return [d for d in self.the_drives.values() if d.ski_day == ski_day]

    def save_drives(self, drives):
        for d in drives:
            self.the_drives[d.person_id, d.resort_id, d.ski_day] = d

    def publish(self, new):
        self.calls.setdefault(new.id, new)
        same_day = [p for p in self.publications if p[0] == new.ski_day]
        if same_day and max(same_day, key=lambda p: p[2])[1] == new.id:
            return False
        self.publications.append((new.ski_day, new.id, new.decided_at))
        return True

    def call_before(self, ski_day, cutoff, complete_since=None):
        found = [p for p in self.publications if p[0] == ski_day and p[2] < cutoff]
        if complete_since:
            calls = {id: self.calls[id] for _, id, _ in found}
            found = [
                p
                for p in found
                if p[2] >= complete_since and calls[p[1]].reference and calls[p[1]].choices
            ]
        if not found:
            return None
        new = self.calls[max(found, key=lambda p: p[2])[1]]
        return OldCall(
            id=new.id,
            ski_day=ski_day,
            outcome=new.call.outcome,
            choices=dict(new.choices),
            medians={r.id: float(r.median_in) for r in new.call.rows if r.median_in is not None},
            raw_votes={(v.center, v.resort_id): v.raw_cm for v in new.votes if v.center in CENTERS},
            reference=new.reference,
        )

    def save_scores(self, call, scores, stations, at):
        for s in scores:
            self.scores[call.ski_day, s.picker] = s
            self.scored_calls[call.ski_day, s.picker] = call.id

    def save_vote_errors(self, ski_day, errors):
        for (center, resort), pair in errors.items():
            self.errors[ski_day, center, resort] = pair

    def vote_errors(self):
        out = {}
        for (_, center, resort), pair in sorted(self.errors.items()):
            out.setdefault((center, resort), []).append(pair)
        return {k: v[-CORRECTION_AFTER_DAYS:] for k, v in out.items()}


class FakeFetcher:
    """answers: a function from the URL to bytes, text, JSON or a SourceError."""

    def __init__(self, answers):
        self.answers = answers
        self.urls = []
        self.requests = {}
        self.dates = []  # as of answers with no Date header

    def get(self, url):
        self.urls.append(url)
        answer = self.answers(url)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, bytes):
            return answer
        return (answer if isinstance(answer, str) else json.dumps(answer)).encode()

    def get_json(self, url):
        try:
            return json.loads(self.get(url))
        except ValueError:
            raise SourceError("not_json") from None


def forecast_fact(resort, center, model, day, value, at, read_at=None):
    return facts.Fact(
        kind=facts.FORECAST_SNOW,
        source_key="open_meteo:" + model,
        value=value,
        unit="cm",
        source="Open-Meteo",
        link="https://open-meteo.com/en/docs",
        source_time=at,
        read_at=read_at or at,
        resort_id=resort,
        center=center,
        model=model,
        ski_day=day,
        detail={"water_mm": value},
    )


def station_fact(station, at, value, read_at=None):
    return facts.Fact(
        kind=facts.STATION_WATER,
        source_key="snotel:" + station,
        value=value,
        unit="mm",
        source="USDA SNOTEL",
        link="https://wcc.sc.egov.usda.gov/nwcc/site?sitenum=1",
        source_time=at,
        read_at=read_at or at,
        station_id=station,
    )
