"""One scheduled run: discover -> read and rank -> score the resume -> screen -> draft messages -> one row per job.

    uv run python -m agent.run              # uses env settings
    uv run python -m agent.run --limit 2    # handle at most 2 jobs, handy for a first test

The agent never applies: the owner opens each job link and applies by hand.
Logs print counts only when CI=true: run logs of a public repository can be read by anyone.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import re
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .config import (SetupIncomplete, Settings, load_profile, load_resume_template, load_settings,
                     require_candidate_key)
from .details import fetch_details
from .evaluate import Compatibility, best_possible, facts_text, report, score_original
from .jobs import Job, fetch_snapshot, normalize_url, select_jobs
from .llm import LLMUnavailable, make_llm
from .messages import outreach
from .screen import Screening, screen
from .skills import tool_overlap
from .tracker import Tracker, make_tracker, now_ist
from .triage import Estimates

UA = "ai-job-application-agent/0.1 (+https://github.com/Ayush-Kmr/ai-job-application-agent)"


def _row(job: Job, **extra) -> dict:
    return {
        "Job_ID": job.id, "Added_At": now_ist(), "Company": job.company, "Title": job.title, "Location": job.location,
        "Posted_At": job.posted_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "Fit_Score": job.score, "Job_Link": job.apply_url, **extra,
    }


def _match_columns(c: Compatibility | None) -> dict:
    if not c:
        return {}
    return {"Shortlisting": c.shortlisting, "Compat_Before": c.percent, "Keyword_Alignment": c.keyword_alignment,
            "Strengths": "; ".join(c.strengths), "Risks": "; ".join(c.gaps), "Keywords_Not_Claimed": ", ".join(c.not_claimed)}


def _closest_first(jobs: list[Job], facts: str, min_score: int, client: httpx.Client) -> list[Job]:
    """Read every description and put the jobs whose tools she has first; a new posting wins a close call.
    Unreadable ones come last, and only when JobRadar already rated them a fit."""
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda j: fetch_details(j, client), jobs))
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)

    def closeness(j: Job) -> float:
        tools = tool_overlap(j.jd, facts)
        abap = bool(tools) and all("abap" in text.lower() for text in (j.title + j.jd, facts))  # her first choice
        return tools + 0.3 * abap + 0.1 * (j.posted_at > week_ago)

    ranked = sorted(((closeness(j), j) for j in jobs if j.jd), key=lambda x: -x[0])
    return [j for _, j in ranked] + [j for j in jobs if not j.jd and j.score >= min_score]


def decide(s: Screening, c: Compatibility | None) -> str:
    """STRONGLY_APPLY, APPLY or MANUAL_REVIEW; a job that gets this far is not a SKIP."""
    if s.decision != "APPLY" or not c or c.percent < 65:
        return "MANUAL_REVIEW"
    return "STRONGLY_APPLY" if c.recommendation == "Strongly Apply" else "APPLY"


def job_record(job: Job, profile: dict, s: Screening, c: Compatibility | None, mail: dict, decision: str) -> dict:
    """Everything about one processed job, for other tools. Saved next to the report, never published."""
    said = {k: f"{score}%: {text}" for k, (score, text) in (c.categories if c else {}).items()}
    return {
        "candidate_name": f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip(),
        "company_name": job.company, "job_title": job.title, "job_id": job.id, "job_url": job.apply_url,
        "job_location": job.location, "role_category": s.role_category, "required_experience": s.required_experience,
        "sap_required": s.sap_required, "compatibility_score": c.percent if c else None,
        "verified_keyword_coverage": c.keyword_coverage if c else None, "compatibility_rating": c.rating if c else None,
        "skills_assessment": said.get("skills", ""), "qualifications_assessment": said.get("qualifications", ""),
        "experience_assessment": said.get("experience", ""), "shortlisting_potential": c.shortlisting if c else None,
        "shortlisting_strengths": c.strengths if c else [],
        "remaining_gaps": {"mandatory": c.missing(True), "preferred": c.missing(False)} if c else {},
        "rejection_risks": c.gaps if c else [], "application_decision": decision, "decision_reason": s.reason,
        "recruiter_email_subject": mail.get("subject", ""), "recruiter_email_body": mail.get("body", ""),
        "linkedin_message": mail.get("linkedin", ""), "cover_letter": mail.get("cover_letter", ""),
    }


def finish_job(job: Job, profile: dict, s: Screening, c: Compatibility | None, mail: dict, out_dir: Path, tracker: Tracker) -> dict:
    """Write the job's report and JSON, and return its row for the sheet."""
    decision = decide(s, c)
    name = re.sub(r"[^A-Za-z0-9]+", "_", f"{job.company}_{job.title}").strip("_")[:80]
    path = out_dir / f"{name}_{re.sub(r'[^A-Za-z0-9]', '', job.id)}.md"  # the ID: a company can post one title twice
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".json").write_text(
        json.dumps(job_record(job, profile, s, c, mail, decision), indent=2, ensure_ascii=False), encoding="utf-8")
    head = report(job, c) if c else f"# {job.title} at {job.company}\n\nJob link: {job.apply_url}\n\nNot scored: the description says too little.\n"
    path.write_text(f"{head}\n## Decision\n{decision}: {s.reason}\n\n## LinkedIn message\n{mail.get('linkedin') or 'none'}\n"
                    f"\n## Cover letter\n{mail.get('cover_letter') or 'none'}\n", encoding="utf-8")
    return _row(job, Status="Not scored" if not c else "Check first" if decision == "MANUAL_REVIEW" else "To apply",
                Notes=s.reason if s.decision == "APPLY" else f"Check first: {s.reason}",
                **_match_columns(c), Recommendation=decision.replace("_", " ").title(), Report=tracker.upload(path),
                Recruiter_Email=f"Subject: {mail['subject']}\n\n{mail['body']}" if mail.get("body") else "")


def run(settings: Settings, limit: int | None = None) -> Counter:
    stats: Counter = Counter()
    log = (lambda msg: print(msg, flush=True)) if settings.log_details else (lambda msg: None)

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
        facts = facts_text(profile, template)
        estimates = Estimates(settings.out_dir / "estimates.json", facts)
        jobs = [j for j in jobs if not estimates.too_low(j, settings.min_match)]  # a weak match is not read again
        jobs = _closest_first(jobs, facts, settings.min_score, client)
        try:
            estimates.add(jobs[: settings.max_estimate_per_run], llm)
        except LLMUnavailable as exc:
            stats["stopped_ai_unavailable"] = 1
            log(f"    !! stopped: {exc}")
            return stats
        jobs = sorted((j for j in jobs if not estimates.too_low(j, settings.min_match)), key=lambda j: -estimates.rank(j))
        stats["estimated_too_low"] = stats["fresh_relevant"] - len(jobs)
        jobs = list({(j.company.lower(), j.title.lower()): j for j in reversed(jobs)}.values())[::-1]  # one per same posting

        stop, writing = threading.Event(), threading.Lock()

        def record(tab: str, row: dict) -> None:
            with writing:
                tracker.record(tab, row)

        def count(what: str, n: int = 1) -> None:
            with writing:
                stats[what] += n

        def handle(job: Job) -> None:
            if stop.is_set():  # the AI is at its limit: the rest wait for the next run
                return
            screened = False
            try:
                scored = score_original(job, profile, template, llm)
                before = scored[1]
                match = before.percent if before else 100
                if match < settings.min_match:  # the resume may leave out facts she has confirmed
                    match = max(match, best_possible(job, profile, template, llm, scored[0]))
                if match < settings.min_match:
                    screened = True
                    count("match_too_low")
                    log(f"[MATCH {match}%] {job.company} - {job.title}")
                    lacking = ", ".join(r.text for r, m in before.checks if r.required and m == "none")[:300]
                    record("Rejected", _row(job, Status="match too low", Compat_Before=before.percent,
                                           Notes=f"Her confirmed experience covers {match}%. Missing: {lacking or 'see the job'}"))
                    return
                s = screen(job, profile, llm, facts)
                screened = True
                count(f"ai_{s.decision.lower()}")
                log(f"[{s.decision} {s.score}] {job.company} - {job.title}")
                if s.decision == "REJECT":
                    record("Rejected", _row(job, Status="rejected by AI screen", Notes=s.reason))
                    return
                mail = outreach(job, profile, template, llm) if job.jd else {}
                with writing:  # also covers uploads: the Google client can't be shared by threads
                    tracker.record("To_Apply", finish_job(job, profile, s, before, mail, settings.out_dir / "reports", tracker))
                count("added_to_sheet")
            except SetupIncomplete:
                raise
            except LLMUnavailable as exc:  # nothing is logged for this job, so the next run picks it up
                stats["stopped_ai_unavailable"] = 1
                log(f"    !! stopped: {exc}")
                stop.set()
                return
            except Exception as exc:  # one bad job must not stop the run
                count("errors")
                log(f"    !! {type(exc).__name__}: {exc}")
                if not screened:
                    return  # e.g. OpenAI unreachable: leave it unlogged so the next run retries it
                try:
                    record("To_Apply", _row(job, Status="Check first", Notes=f"agent error ({type(exc).__name__}): no messages"))
                except Exception:
                    pass

        with ThreadPoolExecutor(settings.parallel_jobs) as pool:
            list(pool.map(handle, jobs[: min(settings.max_screen_per_run, limit or 10**6)]))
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
