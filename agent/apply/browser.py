"""Fill (and, when not a dry run, submit) a no-account application form with Playwright.

Generic label-driven filler for Greenhouse, Lever and Ashby forms:
  1. open the form; stop if it asks to log in / create an account, or shows a CAPTCHA (never solved or bypassed);
  2. attach the tailored PDF;
  3. read every visible field's label and fill it from the Answerer (private profile only);
  4. any required field left unanswered -> manual sheet, with the question text so the answers bank can grow;
  5. dry run: screenshot, do not submit. Live: click submit and wait for a confirmation message; anything unclear
     is reported as "verify manually" and never retried automatically.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from playwright.async_api import Page, TimeoutError as PWTimeout

from ..answers import Answerer, pick_option
from ..jobs import Job

CONFIRM_RE = re.compile(r"thank(s| you) for (applying|your application|your interest)|application (has been |was )?"
                        r"(received|submitted)|we('ve| have) received your application|successfully (submitted|applied)", re.I)
CAPTCHA_SRC_RE = re.compile(r"recaptcha/api2/(anchor|bframe)(?!.*size=invisible)|hcaptcha\.com/.*(checkbox|challenge)|"
                            r"challenges\.cloudflare\.com", re.I)
SUBMIT_RE = re.compile(r"^\s*(submit( your)?( application)?|send application|apply( now)?)\s*$", re.I)

COLLECT_JS = r"""
() => {
  const txt = el => (el ? (el.innerText || el.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const visible = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return (r.width > 0 || r.height > 0) && s.visibility !== 'hidden' && s.display !== 'none'; };
  const forLabel = el => el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
  const labelOf = el => {
    const al = el.getAttribute('aria-label'); if (al) return al;
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(/\s+/).map(i => txt(document.getElementById(i))).join(' ').trim(); if (t) return t; }
    const l = forLabel(el); if (l) return txt(l);
    const wrap = el.closest('label'); if (wrap && txt(wrap)) return txt(wrap);
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const c = p.querySelector('label, legend, .application-label, [class*="label" i]');
      if (c && !c.contains(el) && txt(c)) return txt(c);
    }
    return el.getAttribute('placeholder') || el.name || '';
  };
  const groupQuestion = el => {
    const peers = el.name ? document.querySelectorAll(`input[name="${CSS.escape(el.name)}"]`).length : 1;
    let p = el.parentElement;
    while (p && p !== document.body) {
      const n = el.name ? p.querySelectorAll(`input[name="${CSS.escape(el.name)}"]`).length : 1;
      if (n >= peers) {
        const lg = p.querySelector('legend'); if (lg && txt(lg)) return txt(lg);
        const lines = (p.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
        if (lines.length > peers) return lines[0];
      }
      p = p.parentElement;
    }
    return labelOf(el);
  };
  const out = []; let idx = 0;
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = el.tagName === 'SELECT' ? 'select' : el.tagName === 'TEXTAREA' ? 'textarea' : (el.type || 'text').toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type)) continue;
    if (type !== 'file' && !visible(el)) continue;
    const id = 'f' + (idx++);
    el.setAttribute('data-agent-idx', id);
    const item = { id, type, name: el.name || '', role: el.getAttribute('role') || '', value: el.value || '',
                   label: labelOf(el), required: el.required || el.getAttribute('aria-required') === 'true' };
    if (type === 'file') item.done = !!(el.files && el.files.length);
    if (type === 'select') item.options = Array.from(el.options).map(o => o.text.trim());
    if (type === 'radio' || type === 'checkbox') {
      const l = forLabel(el);
      item.option = l ? txt(l) : (txt(el.closest('label')) || el.value);
      item.group = el.name || id;
      item.question = groupQuestion(el);
      item.checked = el.checked;
    }
    if (/\*\s*$/.test(item.label) || /\*\s*$/.test(item.question || '')) item.required = true;
    out.push(item);
  }
  return out;
}
"""


@dataclass
class ApplyResult:
    status: str  # "submitted" | "dry_run" | "manual"
    reason: str
    screenshot: Path | None = None
    filled: int = 0
    unknown: list[str] = field(default_factory=list)


def form_url(job: Job) -> str:
    url = job.apply_url.split("?")[0].rstrip("/")
    if job.ats == "lever" and not url.endswith("/apply"):
        return url + "/apply"
    if job.ats == "ashby" and not url.endswith("/application"):
        return url + "/application"
    return job.apply_url


async def _has_captcha(page: Page) -> bool:
    for frame in page.frames:
        if CAPTCHA_SRC_RE.search(frame.url or ""):
            try:
                el = await frame.frame_element()
                box = await el.bounding_box()
                if box and box["width"] > 60 and box["height"] > 40:
                    return True
            except Exception:
                continue
    return False


async def _needs_account(page: Page) -> bool:
    return await page.locator("input[type=password]:visible").count() > 0


async def _open_form(page: Page, job: Job) -> None:
    await page.goto(form_url(job), wait_until="domcontentloaded", timeout=45_000)
    try:
        await page.wait_for_load_state("networkidle", timeout=15_000)
    except PWTimeout:
        pass
    if await page.locator("input[type=file]").count() == 0:  # some boards show the form behind an Apply button
        button = page.get_by_role("button", name=re.compile(r"^\s*apply", re.I)).or_(
            page.get_by_role("link", name=re.compile(r"^\s*apply( for this job| now)?\s*$", re.I)))
        if await button.count():
            await button.first.click()
            await page.wait_for_timeout(2500)


async def _attach_resume(page: Page, fields: list[dict], pdf: Path) -> bool:
    files = [f for f in fields if f["type"] == "file"]
    if not files:
        return False
    target = next((f for f in files if re.search(r"resume|cv", f"{f['label']} {f['name']}", re.I)), files[0])
    await page.locator(f'[data-agent-idx="{target["id"]}"]').set_input_files(str(pdf))
    await page.wait_for_timeout(2000)  # boards parse the resume and may prefill fields
    target["done"] = True
    return True


async def _fill_fields(page: Page, fields: list[dict], answerer: Answerer) -> tuple[int, list[str]]:
    filled, unknown = 0, []
    groups: dict[str, list[dict]] = {}
    for f in fields:
        if f["type"] in {"radio", "checkbox"}:
            groups.setdefault(f["group"], []).append(f)
            continue
        if f["type"] == "file":
            if f.get("required") and not f.get("done"):
                unknown.append(f["label"] or "file upload")
            continue
        loc = page.locator(f'[data-agent-idx="{f["id"]}"]')
        kind = "select" if f["type"] == "select" or f["role"] == "combobox" else f["type"]
        ans = answerer.answer(f["label"], kind, f.get("options"))
        if ans is None or ans.value in (None, "", True, False):
            if f.get("required") and not f.get("value"):
                unknown.append(f["label"])
            continue
        value = str(ans.value)
        try:
            if f["type"] == "select":
                choice = pick_option(value, f.get("options") or [])
                if not choice:
                    if f.get("required"):
                        unknown.append(f["label"])
                    continue
                await loc.select_option(label=choice)
            elif f["role"] == "combobox":
                await loc.click()
                await loc.fill(value)
                await page.wait_for_timeout(900)
                await loc.press("Enter")
            else:
                await loc.fill(value)
            filled += 1
        except Exception:
            if f.get("required"):
                unknown.append(f["label"])

    for items in groups.values():
        question = items[0].get("question") or items[0]["label"]
        required = any(i.get("required") for i in items)
        kind = "radio" if items[0]["type"] == "radio" else "checkbox"
        options = [i.get("option", "") for i in items]
        if kind == "checkbox" and len(items) == 1:  # a lone checkbox: consent or a yes/no statement
            ans = answerer.answer(items[0].get("option") or question, "checkbox")
            if ans and ans.value is True:
                await page.locator(f'[data-agent-idx="{items[0]["id"]}"]').check()
                filled += 1
            elif required:
                unknown.append(items[0].get("option") or question)
            continue
        ans = answerer.answer(question, kind, options)
        choice = pick_option(str(ans.value), options) if ans and ans.value not in (None, True, False) else None
        if choice:
            target = items[options.index(choice)]
            await page.locator(f'[data-agent-idx="{target["id"]}"]').check()
            filled += 1
        elif required and not any(i.get("checked") for i in items):
            unknown.append(question)
    return filled, unknown


async def _submit(page: Page) -> str:
    button = page.get_by_role("button", name=SUBMIT_RE)
    if not await button.count():
        button = page.locator("button[type=submit], input[type=submit]")
    if not await button.count():
        return "no_submit_button"
    await button.first.click()
    for _ in range(20):
        await page.wait_for_timeout(1000)
        body = await page.locator("body").inner_text()
        if CONFIRM_RE.search(body) or re.search(r"confirm|thank", page.url, re.I):
            return "confirmed"
        if await _has_captcha(page):
            return "captcha_on_submit"
    return "no_confirmation"


async def apply_job(page: Page, job: Job, pdf: Path, answerer: Answerer, *, dry_run: bool, shot: Path) -> ApplyResult:
    shot.parent.mkdir(parents=True, exist_ok=True)
    await _open_form(page, job)
    if await _needs_account(page):
        return ApplyResult("manual", "login or account creation required")
    if await _has_captcha(page):
        return ApplyResult("manual", "CAPTCHA on the form (left for a human)")

    fields = await page.evaluate(COLLECT_JS)
    if not await _attach_resume(page, fields, pdf):
        return ApplyResult("manual", "no resume upload field found (form layout not recognised)")
    fields = await page.evaluate(COLLECT_JS)  # re-read: resume parsing may add or prefill fields
    filled, unknown = await _fill_fields(page, fields, answerer)
    await page.screenshot(path=str(shot), full_page=True)

    if unknown:
        listed = "; ".join(dict.fromkeys(u[:80] for u in unknown))
        return ApplyResult("manual", f"unanswered required questions: {listed}", shot, filled, unknown)
    if dry_run:
        return ApplyResult("dry_run", f"form filled ({filled} fields), not submitted (dry run)", shot, filled)

    outcome = await _submit(page)
    await page.screenshot(path=str(shot), full_page=True)
    if outcome == "confirmed":
        return ApplyResult("submitted", f"submitted, confirmation seen ({filled} fields)", shot, filled)
    reasons = {
        "captcha_on_submit": "CAPTCHA appeared on submit (left for a human); check whether it went through",
        "no_submit_button": "submit button not found",
        "no_confirmation": "clicked submit but saw no confirmation: verify before re-applying",
    }
    return ApplyResult("manual", reasons[outcome], shot, filled)
