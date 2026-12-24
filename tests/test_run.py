"""A whole run with fakes: what lands in the sheet, and that nothing is lost when one job fails."""
import json
from dataclasses import replace
from pathlib import Path

import agent.run as run_module
from agent.config import load_settings
from agent.evaluate import Compatibility
from agent.llm import LLMUnavailable
from agent.screen import Screening
from agent.tracker import LocalTracker

from .conftest import FakeLLM, job


def do_run(monkeypatch, tmp_path, profile, template, jobs, screens, original=70, possible=0, llm=None, parallel=1, outreach=None):
    tracker = LocalTracker(tmp_path)
    screens = iter(screens)

    def screen(*a):
        s = next(screens)
        if isinstance(s, Exception):
            raise s
        return s

    for name, value in {
        "load_profile": lambda: profile, "load_resume_template": lambda: template, "make_tracker": lambda *a: tracker,
        "make_llm": lambda *a: llm or FakeLLM(*[{"jobs": []}] * 9), "fetch_snapshot": lambda *a: [], "select_jobs": lambda *a, **k: jobs,
        "fetch_details": lambda *a: None, "best_possible": lambda *a: possible, "screen": screen,
        "score_original": lambda *a: ([], original if isinstance(original, Compatibility) else Compatibility(original)),
        "outreach": outreach or (lambda *a: {"subject": "hi", "body": "Hello", "linkedin": "Hi there", "cover_letter": "Dear team"}),
    }.items():
        monkeypatch.setattr(run_module, name, value)
    stats = run_module.run(replace(load_settings(), candidate_key="x", out_dir=tmp_path, parallel_jobs=parallel))
    return stats, tracker


def test_sheet_rows(monkeypatch, tmp_path, profile, template):
    match = Compatibility(72, strengths=["Java"], gaps=["Spring"], not_claimed=["Docker"], addable=["SQL"])
    screens = [Screening("APPLY", 90, "fits", [], []), Screening("REJECT", 20, "5+ years", [], []),
               Screening("MANUAL_REVIEW", 70, "shift work", [], []), RuntimeError("OpenAI down")]
    stats, tracker = do_run(monkeypatch, tmp_path, profile, template, [job(id=str(i), title=f"SDET {i}") for i in range(4)],
                            screens, original=match)
    rows = tracker._rows("To_Apply")
    assert [r["Job_ID"] for r in rows] == ["0", "2"] and stats["added_to_sheet"] == 2
    assert rows[0]["Company"] == "Acme & Co" and rows[0]["Job_Link"] == "https://x"
    assert (rows[0]["Compat_Before"], rows[0]["Recommendation"], rows[0]["Status"]) == ("72", "Apply", "To apply")
    assert rows[0]["Recruiter_Email"].startswith("Subject: hi")
    assert rows[1]["Status"] == "Check first" and "Check first: shift work" in rows[1]["Notes"]
    text = Path(rows[0]["Report"]).read_text()
    for line in ("Resume compatibility: 72%", "- SQL", "- Docker", "Hi there", "Dear team", "Job link: https://x"):
        assert line in text
    saved = json.loads(Path(rows[1]["Report"]).with_suffix(".json").read_text())
    assert saved["application_decision"] == "MANUAL_REVIEW" and saved["linkedin_message"] == "Hi there"
    assert [r["Job_ID"] for r in tracker._rows("Rejected")] == ["1"]
    assert "3" not in tracker.seen()[0]  # not screened, so the next run tries it again


def test_no_resume_is_ever_written(monkeypatch, tmp_path, profile, template):
    _, tracker = do_run(monkeypatch, tmp_path, profile, template, [job()], [Screening("APPLY", 90, "", [], [])])
    row = tracker._rows("To_Apply")[0]
    assert not any(row[c] for c in ("Resume_PDF", "Resume_LaTeX", "Compat_After", "Improvement"))
    assert not [p for p in tmp_path.rglob("*") if p.suffix in (".pdf", ".tex")]


def test_plan_limit_stops_the_run_and_keeps_jobs_for_later(monkeypatch, tmp_path, profile, template):
    def limit(*a):
        raise LLMUnavailable("usage limit reached")
    stats, tracker = do_run(monkeypatch, tmp_path, profile, template, [job(id="1"), job(id="2")],
                            [Screening("APPLY", 90, "", [], [])], outreach=limit)
    assert stats["stopped_ai_unavailable"] == 1 and tracker.seen() == (set(), set())


def test_job_link_is_kept_when_the_messages_fail(monkeypatch, tmp_path, profile, template):
    def boom(*a):
        raise RuntimeError("x")
    _, tracker = do_run(monkeypatch, tmp_path, profile, template, [job()], [Screening("APPLY", 90, "", [], [])], outreach=boom)
    row = tracker._rows("To_Apply")[0]
    assert row["Job_Link"] == "https://x" and row["Status"] == "Check first"


def test_far_off_jobs_are_rejected_before_screening(monkeypatch, tmp_path, profile, template):
    stats, tracker = do_run(monkeypatch, tmp_path, profile, template, [job()], [], original=45)
    row = tracker._rows("Rejected")[0]
    assert stats["match_too_low"] == 1 and "covers 45%" in row["Notes"] and not tracker._rows("To_Apply")


def test_confirmed_facts_count_even_when_the_old_resume_leaves_them_out(monkeypatch, tmp_path, profile, template):
    stats, _ = do_run(monkeypatch, tmp_path, profile, template, [job()], [Screening("APPLY", 90, "", [], [])],
                      original=45, possible=88)
    assert stats["added_to_sheet"] == 1 and not stats["match_too_low"]


def test_closest_descriptions_come_first(monkeypatch):
    far, near = job(id="far", jd="Kafka, Spark, Scala and Java"), job(id="near", jd="Java, Selenium and SQL")
    unread, unread_fit = job(id="unread", jd="", score=0), job(id="fit", jd="", score=90)
    monkeypatch.setattr(run_module, "fetch_details", lambda *a: None)
    order = run_module._closest_first([unread, far, unread_fit, near], "Java Selenium SQL", 75, None)
    assert [j.id for j in order] == ["near", "far", "fit"]
    sap = job(id="sap", jd="SAP ABAP, HANA, Fiori and Java")
    assert run_module._closest_first([near, sap], "Java Selenium SQL SAP ABAP", 75, None)[0].id == "sap"


def test_same_posting_twice_is_handled_once(monkeypatch, tmp_path, profile, template):
    jobs = [job(id="1"), job(id="2"), job(id="3", title="QA Engineer")]
    _, tracker = do_run(monkeypatch, tmp_path, profile, template, jobs, [Screening("APPLY", 90, "", [], [])] * 2)
    assert sorted(r["Job_ID"] for r in tracker._rows("To_Apply")) == ["1", "3"]


def test_three_jobs_at_once(monkeypatch, tmp_path, profile, template):
    import threading
    together = threading.Barrier(3, timeout=10)  # passes only when three jobs are being worked on at the same moment

    def outreach(*a):
        together.wait()
        return {}
    jobs = [job(id=str(i), title=f"SDET {i}") for i in range(6)]
    stats, tracker = do_run(monkeypatch, tmp_path, profile, template, jobs, [Screening("APPLY", 90, "", [], [])] * 6, parallel=3,
                            outreach=outreach)
    assert stats["added_to_sheet"] == 6 and len(tracker._rows("To_Apply")) == 6 and not stats["errors"]
