"""Sources that answer from the test."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if (ROOT / "ski_planner").is_dir():  # in the image the package is on the path
    sys.path.insert(0, str(ROOT))

from ski_planner import facts  # noqa: E402
from ski_planner.fetch import SourceError  # noqa: E402


class FakeFetcher:
    """answers: a function from the URL to bytes, text, JSON or a SourceError."""

    def __init__(self, answers):
        self.answers = answers
        self.urls = []
        self.requests = {}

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
