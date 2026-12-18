import os
from pathlib import Path

import pytest

from agent.answers import Answerer
from agent.apply.browser import apply_job

from .conftest import FIXTURES
from .test_tailor import job

pytestmark = pytest.mark.browser


@pytest.fixture
async def page():
    pw_mod = pytest.importorskip("playwright.async_api")
    pw = await pw_mod.async_playwright().start()
    try:
        exe = os.environ.get("PW_CHROMIUM")  # optional: an already-installed Chromium build
        browser = await pw.chromium.launch(headless=True, **({"executable_path": exe} if exe else {}))
    except Exception as exc:  # browser binary not installed
        await pw.stop()
        pytest.skip(f"chromium unavailable: {exc}")
    pg = await browser.new_page()
    yield pg
    await browser.close()
    await pw.stop()


def form(tmp_path: Path, extra: str = "") -> str:
    path = tmp_path / "form.html"
    path.write_text((FIXTURES / "form_basic.html").read_text().replace("EXTRA", extra))
    return path.as_uri()


@pytest.fixture
def pdf(tmp_path) -> Path:
    p = tmp_path / "resume.pdf"
    p.write_bytes(b"%PDF-1.4\n%%EOF\n")
    return p


async def test_dry_run_fills_everything_and_does_not_submit(page, profile, tmp_path, pdf):
    r = await apply_job(page, job(apply_url=form(tmp_path)), pdf, Answerer(profile), dry_run=True, shot=tmp_path / "s.png")
    assert r.status == "dry_run", r.reason
    assert await page.input_value("#first_name") == "Jane"
    assert await page.input_value("#email") == profile["email"]
    assert await page.locator("#notice").evaluate("e => e.value") == "30 days"
    assert await page.locator("input[name=sponsor][value='0']").is_checked()
    assert await page.locator("#gender").evaluate("e => e.value") == "Decline to self-identify"
    assert await page.locator("#resume").evaluate("e => e.files.length") == 1
    assert "Thank you" not in await page.locator("body").inner_text()
    assert (tmp_path / "s.png").exists()


async def test_live_submit_sees_confirmation(page, profile, tmp_path, pdf):
    r = await apply_job(page, job(apply_url=form(tmp_path)), pdf, Answerer(profile), dry_run=False, shot=tmp_path / "s.png")
    assert r.status == "submitted", r.reason


async def test_unknown_required_question_goes_manual(page, profile, tmp_path, pdf):
    extra = '<label for="q1">Describe your experience with Kafka *</label><textarea id="q1" required></textarea>'
    r = await apply_job(page, job(apply_url=form(tmp_path, extra)), pdf, Answerer(profile), dry_run=False,
                        shot=tmp_path / "s.png")
    assert r.status == "manual" and "Kafka" in r.reason
    assert "Thank you" not in await page.locator("body").inner_text()


async def test_required_consent_goes_manual(page, profile, tmp_path, pdf):
    extra = '<label><input type="checkbox" name="gdpr" required> I agree to the privacy policy *</label>'
    r = await apply_job(page, job(apply_url=form(tmp_path, extra)), pdf, Answerer(profile), dry_run=True,
                        shot=tmp_path / "s.png")
    assert r.status == "manual" and "privacy" in r.reason


async def test_login_wall_goes_manual(page, profile, tmp_path, pdf):
    extra = '<label for="pw">Password</label><input id="pw" type="password">'
    r = await apply_job(page, job(apply_url=form(tmp_path, extra)), pdf, Answerer(profile), dry_run=True,
                        shot=tmp_path / "s.png")
    assert r.status == "manual" and "account" in r.reason
