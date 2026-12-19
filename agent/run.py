"""One scheduled run: discover -> screen -> tailor and score -> apply (or queue) -> log to the tracker.

    uv run python -m agent.run              # uses env settings (DRY_RUN defaults to true)
    uv run python -m agent.run --limit 2    # handle at most 2 jobs, handy for a first test

Logs print counts only when CI=true: run logs of a public repository can be read by anyone.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from datetime import timezone

import httpx

from .answers import Answerer
from .apply.browser import apply_job
from .config import (SetupIncomplete, Settings, load_profile, load_resume_template, load_settings,
                     require_candidate_key)
from .details import fetch_details
from .jobs import Job, fetch_snapshot, normalize_url, select_jobs
from .llm import OpenAILLM
from .screen import screen
from .tailor import cover_letter, tailor
from .tracker import make_tracker, now_ist

UA = "ai-job-application-agent/0.1 (+https://github.com/Ayush-Kmr/ai-job-application-agent)"


def _row(job: Job, **extra) -> dict:
    return {
        "Job_ID": job.id, "Logged_At": now_ist(), "Company": job.company, "Title": job.title,
        "Location": job.location, "Posted_At": job.posted_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "ATS": job.ats, "Fit_Score": job.score, "Apply_URL": job.apply_url, **extra,
    }


def _needs_cover_letter(job: Job) -> bool:
    return any("cover letter" in (q.get("label") or "").lower() and q.get("required") for q in job.questions)


async def run(settings: Settings, limit: int | None = None) -> Counter:
    stats: Counter = Counter()
    log = (lambda msg: print(msg)) if settings.log_details else (lambda msg: None)

    require_candidate_key(settings)
    profile = load_profile()
    template = load_resume_template()
    tracker = make_tracker(settings.tracker, settings.out_dir, profile)
    llm = OpenAILLM(settings.openai_model)

    with httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True) as client:
        snapshot = fetch_snapshot(settings.snapshot_url, client)
        seen_ids, seen_urls = tracker.seen()
        jobs = select_jobs(snapshot, candidate_key=settings.candidate_key, min_score=settings.min_score,
                           max_age_hours=settings.max_age_hours, regions=settings.regions, seen_ids=seen_ids,
                           seen_urls={normalize_url(u) for u in seen_urls})
        stats["snapshot_jobs"] = len(snapshot)
        stats["fresh_relevant"] = len(jobs)
        jobs = jobs[: min(settings.max_screen_per_run, limit or 10**6)]

        applied_today = tracker.count_today("Applied")
        apply_budget = settings.max_apply_per_run
        if not settings.dry_run:
            apply_budget = min(apply_budget, max(0, settings.max_apply_per_day - applied_today))

        browser = None
        pw = None
        try:
            for job in jobs:
                screened = False
                try:
                    fetch_details(job, client)
                    s = screen(job, profile, llm)
                    screened = True
                    stats[f"ai_{s.decision.lower()}"] += 1
                    log(f"[{s.decision} {s.score}] {job.company} - {job.title} ({job.ats})")
                    base = {"AI_Score": s.score, "Missing_Must_Haves": ", ".join(s.missing_must_haves)}
                    if s.decision == "REJECT":
                        tracker.record("Rejected", _row(job, Status="rejected by AI screen", Reason=s.reason, **base))
                        continue

                    if job.auto_apply_supported and s.decision == "APPLY" and apply_budget <= 0:
                        stats["deferred_budget"] += 1  # not logged, so a later run picks it up while it is fresh
                        continue

                    t = tailor(job, profile, template, llm, settings.out_dir / "resumes",
                               target=settings.min_compatibility, max_pages=settings.max_resume_pages)
                    stats["resume_fallback" if t.used_fallback else "resume_tailored"] += 1
                    pdf_link = tracker.upload(t.pdf_path, "resume")
                    base |= {"Resume_PDF": pdf_link, "Resume_Notes": t.notes}
                    if t.before and t.after:
                        base |= {"Compat_Before": t.before.percent, "Compat_After": t.after.percent,
                                 "Compat_Rating": t.after.rating, "Keywords_Not_Claimed": ", ".join(t.after.not_claimed),
                                 "Compat_Report": tracker.upload(t.report_path, "report")}

                    if not job.auto_apply_supported or s.decision != "APPLY":
                        why = (f"{job.ats}: needs an account or has no supported form - apply manually"
                               if not job.auto_apply_supported else f"AI review: {s.reason}")
                        tracker.record("Manual_Pending", _row(job, Status="manual", Reason=why, **base))
                        stats["manual"] += 1
                        continue

                    if not t.passed(settings.min_compatibility):
                        score = f"{t.after.percent}%" if t.after else "not scored"
                        tracker.record("Manual_Pending", _row(
                            job, Status="below compatibility target",
                            Reason=f"resume compatibility {score}, target {settings.min_compatibility}%: "
                                   "review the report, then apply manually", **base))
                        stats["below_compat_target"] += 1
                        continue

                    if browser is None:
                        from playwright.async_api import async_playwright

                        pw = await async_playwright().start()
                        browser = await pw.chromium.launch(headless=True)
                    context = await browser.new_context(locale="en-IN", timezone_id="Asia/Kolkata",
                                                        viewport={"width": 1280, "height": 1800})
                    page = await context.new_page()
                    try:
                        letter = cover_letter(job, profile, llm) if _needs_cover_letter(job) else ""
                        answerer = Answerer(profile, job_country_india=job.region == "india", cover_letter=letter)
                        shot = settings.out_dir / "screens" / t.pdf_path.with_suffix(".png").name
                        r = await asyncio.wait_for(
                            apply_job(page, job, t.pdf_path, answerer, dry_run=settings.dry_run, shot=shot),
                            timeout=180)
                    finally:
                        await context.close()
                    apply_budget -= 1
                    shot_link = tracker.upload(r.screenshot, "screenshot") if r.screenshot and r.screenshot.exists() else ""
                    tab = {"submitted": "Applied", "dry_run": "Dry_Run"}.get(r.status, "Manual_Pending")
                    tracker.record(tab, _row(job, Status=r.status, Reason=r.reason, Screenshot=shot_link, **base))
                    stats[r.status] += 1
                    log(f"    -> {r.status}: {r.reason}")
                except SetupIncomplete:
                    raise
                except Exception as exc:  # one bad job must not stop the run
                    stats["errors"] += 1
                    log(f"    !! {type(exc).__name__}: {exc}")
                    if not screened:
                        continue  # e.g. OpenAI unreachable: leave it unlogged so the next run retries it
                    try:
                        tracker.record("Manual_Pending", _row(job, Status="error",
                                                              Reason=f"agent error ({type(exc).__name__}); apply manually"))
                    except Exception:
                        pass
        finally:
            if browser is not None:
                await browser.close()
            if pw is not None:
                await pw.stop()
    return stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="handle at most N jobs this run")
    args = parser.parse_args()
    settings = load_settings()
    print(f"mode: {'DRY RUN (nothing is submitted)' if settings.dry_run else 'LIVE (applications are submitted)'}; "
          f"tracker: {settings.tracker}; model: {settings.openai_model}")
    try:
        stats = asyncio.run(run(settings, args.limit))
    except SetupIncomplete as exc:
        print(f"::warning::Setup incomplete, nothing done: {exc}. See README > Setup.")
        return 0
    print("summary: " + ", ".join(f"{k}={v}" for k, v in sorted(stats.items())))
    handled = sum(v for k, v in stats.items() if k.startswith("ai_"))
    return 1 if stats.get("errors") and not handled else 0  # fail the run only when nothing could be screened


if __name__ == "__main__":
    sys.exit(main())
