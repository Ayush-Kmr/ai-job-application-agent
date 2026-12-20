"""Job discovery: pick relevant, not-yet-handled jobs from the JobRadar India snapshot.

JobRadar (a separate repo) already pulls ~1,400 public company job boards once a day and scores every job
for the candidate (role, skills, experience and location fit, hard rules for senior / 4+ years / non-tech roles).
That fit score misses many jobs whose description matches well, so junior technical titles are taken too; run.py then
ranks them by their real description.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import httpx

_SOURCE_TO_ATS = {
    "greenhouse": "greenhouse",
    "lever": "lever",
    "ashby": "ashby",
    "smartrecruiters": "smartrecruiters",
    "workable": "workable",
}
_HOST_TO_ATS = (
    ("greenhouse.io", "greenhouse"),
    ("lever.co", "lever"),
    ("ashbyhq.com", "ashby"),
    ("smartrecruiters.com", "smartrecruiters"),
    ("workable.com", "workable"),
    ("myworkdayjobs.com", "workday"),
)


_TECH_TITLE = re.compile(r"software|developer|programmer|\bsde\b|sdet|\bqa\b|test|quality|automation|back-?end|python|\bjava\b|"
                         r"abap|\bsap\b|platform|support engineer|application support|data (?:analyst|engineer)|full-?\s?stack|\bai\b.*engineer|"
                         r"(?:solutions?|implementation|integration|applications?|associate|graduate|trainee|forward[- ]deployed) engineer|"
                         r"engineer trainee|machine learning|\bml\b.*engineer|data scien|\bbi\b|business intelligence|\bsql\b|\betl\b|"
                         r"database|\bweb\b|\bapis?\b|technical (?:consultant|analyst)|technology (?:consultant|analyst)|\bdevops\b", re.I)
_NOT_JUNIOR = re.compile(r"senior|\bsr\b|lead|staff|principal|manager|architect|head|director|\biii\b|\biv\b|\bintern(?:ship)?\b|"
                         r"expert|sales|account", re.I)


@dataclass
class Job:
    id: str
    title: str
    company: str
    ats: str
    apply_url: str
    job_url: str
    posted_at: datetime
    score: int
    tier: str
    sap: bool
    region: str
    locations: list[str]
    why: list[str]
    gaps: list[str]
    source: str
    jd: str = ""  # plain-text job description, filled by details.fetch_details

    @property
    def location(self) -> str:
        return ", ".join(self.locations)


def detect_ats(source: str, apply_url: str) -> str:
    """ATS of the apply link. Aggregator listings (Himalayas, Jobicy...) are classified by where they link to."""
    host = urlsplit(apply_url).netloc.lower()
    for needle, ats in _HOST_TO_ATS:
        if host.endswith(needle):
            return ats
    if "gh_jid=" in apply_url:
        return "greenhouse_custom"  # Greenhouse job embedded on a company site
    return _SOURCE_TO_ATS.get(source.lower().replace(" ", ""), "other")


def normalize_url(url: str) -> str:
    """Apply URL without query string or trailing slash, to catch the same job listed by two sources."""
    parts = urlsplit(url.strip())
    path = re.sub(r"/(apply|application)/?$", "", parts.path.rstrip("/"))
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", "")).lower()


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def fetch_snapshot(url: str, client: httpx.Client) -> list[dict]:
    resp = client.get(url, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        raise ValueError("snapshot is not a JSON list of jobs")
    return data


def only_in(locations: list[str], excluded: list[str] | tuple[str, ...]) -> bool:
    """True when every place the job offers is excluded; a job also open elsewhere or remotely stays."""
    words = re.compile("|".join(rf"\b{re.escape(e)}\b" for e in excluded), re.I) if excluded else None
    return bool(words and locations) and all(words.search(place) for place in locations)


def select_jobs(
    snapshot: list[dict],
    *,
    candidate_key: str,
    min_score: int,
    max_age_hours: int,
    regions: tuple[str, ...],
    seen_ids: set[str],
    seen_urls: set[str] = frozenset(),
    excluded_locations: list[str] | tuple[str, ...] = (),
    max_years: float | None = None,
    now: datetime | None = None,
) -> list[Job]:
    """Jobs the candidate fits, best first: SAP matches (her first choice), then score, then newest.

    With `max_years`, junior technical titles asking for no more experience than that are taken without a fit score."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=max_age_hours)
    picked: dict[str, Job] = {}
    for raw in snapshot:
        fit = raw.get(candidate_key) or {}
        title = raw.get("title") or ""
        junior = (max_years is not None and _TECH_TITLE.search(title) and not _NOT_JUNIOR.search(title)
                  and ((raw.get("experience") or {}).get("min") or 0) <= max_years)
        if raw.get("status", "active") != "active" or raw.get("region") not in regions:
            continue
        if not junior and (not fit or int(fit.get("score", 0)) < min_score):
            continue
        if only_in(raw.get("locations") or [], excluded_locations):
            continue
        posted = _parse_time(raw.get("posted_at"))
        if posted is None or posted < cutoff:  # undated jobs are skipped: their age can't be checked
            continue
        job_id = str(raw["id"])
        apply_url = raw.get("apply_url") or raw.get("job_url") or ""
        url_key = normalize_url(apply_url)
        if not apply_url or job_id in seen_ids or url_key in seen_urls or url_key in picked:
            continue
        source = (raw.get("sources") or ["other"])[0]
        picked[url_key] = Job(
            id=job_id,
            title=raw.get("title", "").strip(),
            company=(raw.get("company") or {}).get("name", "").strip(),
            ats=detect_ats(source, apply_url),
            apply_url=apply_url,
            job_url=raw.get("job_url") or apply_url,
            posted_at=posted,
            score=int(fit.get("score", 0)),
            tier=fit.get("tier", ""),
            sap=bool(fit.get("sap")),
            region=raw.get("region", ""),
            locations=list(raw.get("locations") or []),
            why=list(fit.get("why") or []),
            gaps=list(fit.get("gaps") or []),
            source=source,
        )
    return sorted(picked.values(), key=lambda j: (not j.sap, -j.score, -j.posted_at.timestamp()))
