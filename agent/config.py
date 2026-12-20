"""Settings (environment variables) and the candidate's private files.

Personal data never lives in this public repo. It is read from:
  * CI: the PROFILE_JSON_B64 and RESUME_TEX_B64 repository secrets (base64 of the two files below);
  * locally: private/profile.json and private/resume.tex (git-ignored).
"""
from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT / "private"

DEFAULT_SNAPSHOT = "https://ayush-kmr.github.io/jobradar-india-site/data/jobs.json"


class SetupIncomplete(RuntimeError):
    """A secret or private file the run needs is missing."""


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    snapshot_url: str
    candidate_key: str  # key the JobRadar snapshot uses for this candidate's fit scores
    min_score: int
    max_age_hours: int
    max_estimate_per_run: int  # jobs given a quick estimate per run, ten per AI call
    max_screen_per_run: int  # jobs fully scored and written per run (cost cap)
    parallel_jobs: int  # jobs worked on at the same time
    target_compatibility: int  # rewriting stops once a resume honestly scores this
    min_match: int  # skip a job when everything she has confirmed covers less of it than this
    max_years: int  # most experience a job may ask for
    max_resume_pages: int
    regions: tuple[str, ...]
    llm_provider: str  # "codex" (ChatGPT plan, owner's computer) or "openai" (API key)
    openai_model: str
    codex_model: str  # empty: Codex's own default
    tracker: str  # "sheets" or "local"
    out_dir: Path
    log_details: bool  # print job titles; off in CI because run logs of a public repo are public


def load_settings() -> Settings:
    return Settings(
        snapshot_url=os.environ.get("SNAPSHOT_URL", DEFAULT_SNAPSHOT),
        candidate_key=os.environ.get("CANDIDATE_KEY", "").strip(),
        min_score=_int("MIN_SCORE", 75),
        max_age_hours=_int("MAX_AGE_HOURS", 60 * 24),
        max_estimate_per_run=_int("MAX_ESTIMATE_PER_RUN", 200),
        max_screen_per_run=_int("MAX_SCREEN_PER_RUN", 25),
        parallel_jobs=max(1, _int("PARALLEL_JOBS", 3)),
        target_compatibility=_int("TARGET_COMPATIBILITY", 90),
        min_match=_int("MIN_MATCH", 50),
        max_years=_int("MAX_YEARS", 2),
        max_resume_pages=_int("MAX_RESUME_PAGES", 1),
        regions=tuple(r.strip() for r in os.environ.get("REGIONS", "india,remote_global").split(",") if r.strip()),
        llm_provider=os.environ.get("LLM_PROVIDER") or (
            "openai" if os.environ.get("OPENAI_API_KEY") or _bool("CI", False) else "codex"),
        codex_model=os.environ.get("CODEX_MODEL", ""),
        openai_model=os.environ.get("OPENAI_MODEL", "gpt-5-mini"),
        tracker=os.environ.get("TRACKER", "sheets" if os.environ.get("GOOGLE_OAUTH_JSON") else "local"),
        out_dir=Path(os.environ.get("OUT_DIR", str(ROOT / "out"))),
        log_details=_bool("LOG_DETAILS", not _bool("CI", False)),
    )


def require_candidate_key(settings: "Settings") -> None:
    if not settings.candidate_key:
        raise SetupIncomplete("missing CANDIDATE_KEY repo variable (the candidate's key in the JobRadar snapshot)")


def _private_text(env_name: str, filename: str) -> str:
    b64 = os.environ.get(env_name, "").strip()
    if b64:
        return base64.b64decode(b64).decode("utf-8")
    path = PRIVATE / filename
    if path.exists():
        return path.read_text(encoding="utf-8")
    raise SetupIncomplete(f"missing {env_name} secret (or {path.relative_to(ROOT)} locally)")


REQUIRED_PROFILE_KEYS = ("first_name", "last_name", "email", "phone", "verified_skills")


def load_profile() -> dict:
    profile = json.loads(_private_text("PROFILE_JSON_B64", "profile.json"))
    missing = [k for k in REQUIRED_PROFILE_KEYS if not profile.get(k)]
    if missing:
        raise SetupIncomplete(f"profile is missing: {', '.join(missing)}")
    return profile


def load_resume_template() -> str:
    tex = _private_text("RESUME_TEX_B64", "resume.tex")
    if "\\begin{document}" not in tex or "\\end{document}" not in tex:
        raise SetupIncomplete("resume template is not a full LaTeX document")
    return tex
