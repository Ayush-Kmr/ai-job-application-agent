import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent.jobs import Job

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def iso(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def job(**kw) -> Job:
    base = dict(id="1", title="SDET", company="Acme & Co", ats="greenhouse", apply_url="https://x", job_url="https://x",
                posted_at=datetime(2026, 12, 18, tzinfo=timezone.utc), score=80, tier="high", sap=False,
                region="india", locations=["Bengaluru"], why=[], gaps=[], source="Greenhouse",
                jd="Need Java, Selenium and API testing.")
    return Job(**{**base, **kw})


@pytest.fixture
def profile() -> dict:
    return json.loads((Path(__file__).parent.parent / "private" / "profile.example.json").read_text())


@pytest.fixture
def template() -> str:
    return (FIXTURES / "resume_sample.tex").read_text()


class FakeLLM:
    """Returns queued responses in order; records the prompts."""

    def __init__(self, *responses: dict):
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def json(self, system: str, user: str) -> dict:
        self.calls.append((system, user))
        return self.responses.pop(0)
