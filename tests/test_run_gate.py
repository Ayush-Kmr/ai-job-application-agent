"""The gate itself: a resume below the compatibility target never reaches the application form."""
import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import agent.run as run_module
from agent.apply.browser import apply_job  # noqa: F401  (import check)
from agent.config import load_settings
from agent.evaluate import Compatibility
from agent.screen import Screening
from agent.tailor import TailorResult
from agent.tracker import LocalTracker

from .test_tailor import job


@pytest.mark.parametrize("after,claims,submitted,tab", [
    (94, [], False, "Manual_Pending"),
    (99, ["Led a team"], False, "Manual_Pending"),
    (None, [], False, "Manual_Pending"),
    (95, [], True, "Dry_Run"),
])
def test_gate(monkeypatch, tmp_path, profile, template, after, claims, submitted, tab):
    pdf, report = tmp_path / "r.pdf", tmp_path / "r.md"
    score = None if after is None else Compatibility(after, unsupported_claims=claims)
    result = TailorResult(pdf, template, False, "notes", Compatibility(60), score, report)
    applied = AsyncMock(return_value=SimpleNamespace(status="dry_run", reason="", screenshot=None))
    tracker = LocalTracker(tmp_path)
    for name, value in {
        "load_profile": lambda: profile, "load_resume_template": lambda: template,
        "make_tracker": lambda *a: tracker, "OpenAILLM": lambda m: None, "fetch_snapshot": lambda *a: [],
        "select_jobs": lambda *a, **k: [job()], "fetch_details": lambda *a: None,
        "screen": lambda *a: Screening("APPLY", 90, "fits", [], []), "tailor": lambda *a, **k: result,
        "apply_job": applied,
    }.items():
        monkeypatch.setattr(run_module, name, value)
    pw = SimpleNamespace(chromium=SimpleNamespace(launch=AsyncMock(return_value=AsyncMock())), stop=AsyncMock())
    monkeypatch.setattr("playwright.async_api.async_playwright", lambda: SimpleNamespace(start=AsyncMock(return_value=pw)))

    settings = replace(load_settings(), candidate_key="x", dry_run=True, out_dir=tmp_path, min_compatibility=95)
    stats = asyncio.run(run_module.run(settings))
    assert not stats["errors"] and applied.await_count == int(submitted)
    rows = tracker._rows(tab)
    assert len(rows) == 1 and rows[0]["Compat_After"] == ("" if after is None else str(after))
