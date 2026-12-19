"""A whole run with fakes: what lands in the sheet, and that nothing is lost when one job fails."""
from dataclasses import replace

import agent.run as run_module
from agent.config import load_settings
from agent.evaluate import Compatibility
from agent.llm import LLMUnavailable
from agent.screen import Screening
from agent.tailor import TailorResult
from agent.tracker import LocalTracker

from .test_tailor import job


def do_run(monkeypatch, tmp_path, profile, template, jobs, screens, tailor):
    tracker = LocalTracker(tmp_path)
    screens = iter(screens)

    def screen(*a):
        s = next(screens)
        if isinstance(s, Exception):
            raise s
        return s

    for name, value in {
        "load_profile": lambda: profile, "load_resume_template": lambda: template, "make_tracker": lambda *a: tracker,
        "make_llm": lambda *a: None, "fetch_snapshot": lambda *a: [], "select_jobs": lambda *a, **k: jobs,
        "fetch_details": lambda *a: None, "screen": screen, "tailor": tailor,
        "recruiter_email": lambda *a: "Subject: hi",
    }.items():
        monkeypatch.setattr(run_module, name, value)
    stats = run_module.run(replace(load_settings(), candidate_key="x", out_dir=tmp_path))
    return stats, tracker


def test_sheet_rows(monkeypatch, tmp_path, profile, template):
    result = TailorResult(tmp_path / "r.pdf", template, False, "notes", Compatibility(60),
                          Compatibility(82, strengths=["Java"], gaps=["Spring"], not_claimed=["Docker"]), tmp_path / "r.md")
    screens = [Screening("APPLY", 90, "fits", [], []), Screening("REJECT", 20, "5+ years", [], []),
               Screening("MANUAL_REVIEW", 70, "shift work", [], []), RuntimeError("OpenAI down")]
    stats, tracker = do_run(monkeypatch, tmp_path, profile, template, [job(id=str(i)) for i in range(4)], screens,
                            lambda *a, **k: result)
    rows = tracker._rows("To_Apply")
    assert [r["Job_ID"] for r in rows] == ["0", "2"] and stats["added_to_sheet"] == 2
    assert rows[0]["Company"] == "Acme & Co" and rows[0]["Job_Link"] == "https://x"
    assert rows[0]["Resume_PDF"].endswith("r.pdf") and rows[0]["Resume_LaTeX"].endswith("r.tex")
    assert (rows[0]["Compat_After"], rows[0]["Improvement"], rows[0]["Recommendation"]) == ("82", "22", "Apply")
    assert rows[0]["Status"] == "Below 90%" and stats["at_target"] == 0
    assert "Check first: shift work" in rows[1]["Notes"]
    assert [r["Job_ID"] for r in tracker._rows("Rejected")] == ["1"]
    assert "3" not in tracker.seen()[0]  # not screened, so the next run tries it again


def test_plan_limit_stops_the_run_and_keeps_jobs_for_later(monkeypatch, tmp_path, profile, template):
    def limit(*a, **k):
        raise LLMUnavailable("usage limit reached")
    stats, tracker = do_run(monkeypatch, tmp_path, profile, template, [job(id="1"), job(id="2")],
                            [Screening("APPLY", 90, "", [], [])], limit)
    assert stats["stopped_ai_unavailable"] == 1 and tracker.seen() == (set(), set())


def test_job_link_is_kept_when_tailoring_fails(monkeypatch, tmp_path, profile, template):
    def boom(*a, **k):
        raise RuntimeError("x")
    _, tracker = do_run(monkeypatch, tmp_path, profile, template, [job()], [Screening("APPLY", 90, "", [], [])], boom)
    row = tracker._rows("To_Apply")[0]
    assert row["Job_Link"] == "https://x" and row["Status"] == "No resume"
