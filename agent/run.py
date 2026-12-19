"""One scheduled run: discover -> read and rank -> score the original -> screen -> tailor -> one row per job.

    uv run python -m agent.run              # uses env settings
    uv run python -m agent.run --limit 2    # handle at most 2 jobs, handy for a first test

The agent never applies: the owner opens each job link and submits the customized resume by hand.
Logs print counts only when CI=true: run logs of a public repository can be read by anyone.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .config import (SetupIncomplete, Settings, load_profile, load_resume_template, load_settings,
                     require_candidate_key)
from .details import fetch_details
from .evaluate import facts_text
from .jobs import Job, fetch_snapshot, normalize_url, select_jobs
from .llm import LLMUnavailable, make_llm
from .screen import screen
from .tailor import TailorResult, recruiter_email, score_original, tailor, tool_overlap
from .tracker import Tracker, make_tracker, now_ist

UA = "ai-job-application-agent/0.1 (+https://github.com/Ayush-Kmr/ai-job-application-agent)"


def _row(job: Job, **extra) -> dict:
    return {
        "Job_ID": job.id, "Added_At": now_ist(), "Company": job.company, "Title": job.title, "Location": job.location,
        "Posted_At": job.posted_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "Fit_Score": job.score, "Job_Link": job.apply_url, **extra,
    }


def _resume_columns(t: TailorResult, tracker: Tracker) -> dict:
    cols = {"Resume_PDF": tracker.upload(t.pdf_path), "Resume_LaTeX": tracker.upload(t.pdf_path.with_suffix(".tex"))}
    if t.before and t.after:
        cols |= {
            "Recommendation": t.after.recommendation, "Shortlisting": t.after.shortlisting,
            "Compat_Before": t.before.percent, "Compat_After": t.after.percent,
            "Improvement": t.after.percent - t.before.percent, "Keyword_Alignment": t.after.keyword_alignment,
            "Strengths": "; ".join(t.after.strengths), "Risks": "; ".join(t.after.gaps),
            "Keywords_Not_Claimed": ", ".join(t.after.not_claimed), "Report": tracker.upload(t.report_path),
        }
    return cols


def _closest_first(jobs: list[Job], facts: str, min_score: int, client: httpx.Client) -> list[Job]:
    """Read every description and put the jobs whose tools she has first; a new posting wins a close call.
    Unreadable ones come last, and only when JobRadar already rated them a fit."""
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda j: fetch_details(j, client), jobs))
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    ranked = sorted(((tool_overlap(j.jd, facts) + (0.1 if j.posted_at > week_ago else 0), j) for j in jobs if j.jd),
                    key=lambda x: -x[0])
    return [j for _, j in ranked] + [j for j in jobs if not j.jd and j.score >= min_score]


def _status(t: TailorResult, target: int) -> str:
    if not t.after:
        return "Not scored"
    return "To apply" if t.after.percent >= target else f"Below {target}%"


def run(settings: Settings, limit: int | None = None) -> Counter:
    stats: Counter = Counter()
    log = print if settings.log_details else (lambda msg: None)

    require_candidate_key(settings)
    profile = load_profile()
    template = load_resume_template()
    tracker = make_tracker(settings.tracker, settings.out_dir, profile)
    llm = make_llm(settings.llm_provider, settings.openai_model, settings.codex_model)

    with httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True) as client:
        snapshot = fetch_snapshot(settings.snapshot_url, client)
        seen_ids, seen_urls = tracker.seen()
        jobs = select_jobs(snapshot, candidate_key=settings.candidate_key, min_score=settings.min_score,
                           max_age_hours=settings.max_age_hours, regions=settings.regions, seen_ids=seen_ids,
                           excluded_locations=profile.get("excluded_locations") or (), max_years=settings.max_years,
                           seen_urls={normalize_url(u) for u in seen_urls})
        stats["snapshot_jobs"] = len(snapshot)
        stats["fresh_relevant"] = len(jobs)
        jobs = _closest_first(jobs, facts_text(profile, template), settings.min_score, client)

        for job in jobs[: min(settings.max_screen_per_run, limit or 10**6)]:
            screened = False
            try:
                scored = score_original(job, profile, template, llm)
                before = scored[1]
                if before and before.percent < settings.min_original:
                    screened = True
                    stats["match_too_low"] += 1
                    log(f"[MATCH {before.percent}%] {job.company} - {job.title}")
                    lacking = ", ".join(r.text for r, m in before.checks if r.required and m == "none")[:300]
                    tracker.record("Rejected", _row(job, Status="match too low", Compat_Before=before.percent,
                                                    Notes=f"Her resume matches {before.percent}%. Missing: {lacking or 'see the job'}"))
                    continue
                s = screen(job, profile, llm)
                screened = True
                stats[f"ai_{s.decision.lower()}"] += 1
                log(f"[{s.decision} {s.score}] {job.company} - {job.title}")
                if s.decision == "REJECT":
                    tracker.record("Rejected", _row(job, Status="rejected by AI screen", Notes=s.reason))
                    continue
                t = tailor(job, profile, template, llm, settings.out_dir / "resumes",
                           target=settings.target_compatibility, max_pages=settings.max_resume_pages, scored=scored)
                notes = t.notes if s.decision == "APPLY" else f"Check first: {s.reason} | {t.notes}"
                tracker.record("To_Apply", _row(
                    job, Status=_status(t, settings.target_compatibility), Notes=notes, **_resume_columns(t, tracker),
                    Recruiter_Email=recruiter_email(job, profile, template, llm) if job.jd else ""))
                stats["added_to_sheet"] += 1
                stats["at_target"] += bool(t.after and t.after.percent >= settings.target_compatibility)
                stats["resume_base" if t.used_fallback else "resume_customized"] += 1
            except SetupIncomplete:
                raise
            except LLMUnavailable as exc:  # nothing is logged for this job, so the next run picks it up
                stats["stopped_ai_unavailable"] = 1
                log(f"    !! stopped: {exc}")
                break
            except Exception as exc:  # one bad job must not stop the run
                stats["errors"] += 1
                log(f"    !! {type(exc).__name__}: {exc}")
                if not screened:
                    continue  # e.g. OpenAI unreachable: leave it unlogged so the next run retries it
                try:
                    tracker.record("To_Apply", _row(job, Status="No resume",
                                                    Notes=f"agent error ({type(exc).__name__}): use the base resume"))
                except Exception:
                    pass
    return stats


@contextmanager
def single_run(out_dir: Path):
    """Yields False when another run holds the lock. The system drops the lock if a run crashes."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / ".run.lock").open("w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def is_running(out_dir: Path) -> bool:
    with single_run(out_dir) as free:
        return not free


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="handle at most N jobs this run")
    args = parser.parse_args()
    settings = load_settings()
    print(f"tracker: {settings.tracker}; AI: {settings.llm_provider}")
    with single_run(settings.out_dir) as free:
        if not free:
            print("another run is in progress, nothing done")
            return 0
        started, stats, problem = now_ist(), Counter(), "crashed"
        try:
            stats = run(settings, args.limit)
            problem = "ai_unavailable" if stats.get("stopped_ai_unavailable") else ""
        except SetupIncomplete as exc:
            problem = "setup_incomplete"
            print(f"::warning::Setup incomplete, nothing done: {exc}. See README > Setup.")
            return 0
        finally:
            (settings.out_dir / "last_run.json").write_text(json.dumps(
                {"started": started, "finished": now_ist(), "problem": problem, "stats": stats}), encoding="utf-8")
    print("summary: " + ", ".join(f"{k}={v}" for k, v in sorted(stats.items())))
    handled = sum(v for k, v in stats.items() if k.startswith("ai_"))
    return 1 if stats.get("errors") and not handled else 0  # fail the run only when nothing could be screened


if __name__ == "__main__":
    sys.exit(main())
