"""The quick estimate: many jobs per call, remembered, and only used to order and leave out jobs."""
import json

import pytest

from agent.llm import LLMUnavailable
from agent.screen import Screening
from agent.tailor import TailorResult
from agent.triage import BATCH, MAX_CHARS, Estimates, focus

from .conftest import FakeLLM
from .test_run import do_run
from .test_tailor import job


def marks(*pairs):
    return {"jobs": [{"id": n, "match": m, "blocker": b} for n, (m, b) in enumerate(pairs, 1)]}


def test_one_call_for_many_jobs_and_never_twice(tmp_path):
    jobs = [job(id=str(i)) for i in range(BATCH + 1)] + [job(id="unread", jd="")]
    llm = FakeLLM(marks(*[(60, "")] * BATCH), marks((20, "")))
    first = Estimates(tmp_path / "e.json", "facts")
    first.add(jobs, llm)
    assert len(llm.calls) == 2 and first.too_low(jobs[BATCH], 50) and not first.too_low(jobs[0], 50)
    assert not first.too_low(jobs[-1], 50)  # unread: no verdict
    again = Estimates(tmp_path / "e.json", "facts")
    again.add(jobs, FakeLLM())  # nothing left to ask
    assert again.jobs == first.jobs
    assert Estimates(tmp_path / "e.json", "new facts").jobs == {}  # she learned something: estimate again


def test_bad_answers_are_ignored_and_a_limit_is_passed_on(tmp_path):
    e = Estimates(tmp_path / "e.json", "facts")
    e.add([job(id="a")], FakeLLM({"jobs": [{"id": 7, "match": 90}, {"id": "x"}, "?", {"id": 1, "match": "high"}]}))
    assert e.jobs == {}

    class Broken:
        error = RuntimeError("invalid JSON")

        def json(self, *a):
            raise self.error
    e.add([job(id="a")], Broken())
    Broken.error = LLMUnavailable("limit")
    with pytest.raises(LLMUnavailable):
        e.add([job(id="a")], Broken())
    (tmp_path / "e.json").write_text("not json")
    assert Estimates(tmp_path / "e.json", "facts").jobs == {}


def test_focus_keeps_the_requirements():
    jd = "We are great. " * 600 + "Requirements: Java and Selenium. " + "Perks. " * 300
    assert "Java and Selenium" in focus(jd) and len(focus(jd)) == MAX_CHARS
    assert focus("short") == "short"


def test_run_starts_with_the_best_estimate_and_leaves_out_weak_ones(monkeypatch, tmp_path, profile, template):
    jobs = [job(id=i, title=f"SDET {i}") for i in ("weak", "ok", "best", "senior")]
    llm = FakeLLM(marks((20, ""), (60, ""), (90, ""), (95, "5+ years")))
    result = TailorResult(tmp_path / "r.pdf", template, False, "notes")
    stats, tracker = do_run(monkeypatch, tmp_path, profile, template, jobs, [Screening("APPLY", 90, "", [], [])] * 2,
                            lambda *a, **k: result, llm=llm)
    assert [r["Job_ID"] for r in tracker._rows("To_Apply")] == ["best", "ok"] and stats["estimated_too_low"] == 2
    assert json.loads((tmp_path / "estimates.json").read_text())["jobs"]["senior"] == [95, "5+ years"]
