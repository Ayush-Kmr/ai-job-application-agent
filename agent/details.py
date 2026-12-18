"""Full job description (and form questions where the ATS publishes them) from the ATS's public API.

Only official public job-board APIs are called; for other listings the public job page text is used.
"""
from __future__ import annotations

import html
import re

import httpx

from .jobs import Job

MAX_JD_CHARS = 12_000
_GH_RE = re.compile(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)")
_LEVER_RE = re.compile(r"jobs\.(eu\.)?lever\.co/([\w.-]+)/([0-9a-f-]{36})")
_ASHBY_RE = re.compile(r"jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]{36})")
_SR_RE = re.compile(r"smartrecruiters\.com/([^/]+)/(\d+)")


def html_to_text(raw: str) -> str:
    raw = html.unescape(raw or "")  # Greenhouse returns HTML-escaped HTML
    raw = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", raw)
    raw = re.sub(r"(?i)<li[^>]*>", "\n- ", raw)
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()[:MAX_JD_CHARS]


def _greenhouse(job: Job, client: httpx.Client) -> None:
    m = _GH_RE.search(job.apply_url) or _GH_RE.search(job.job_url)
    if not m:
        return
    board, jid = m.groups()
    for host in ("boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"):
        resp = client.get(f"https://{host}/v1/boards/{board}/jobs/{jid}", params={"questions": "true"})
        if resp.status_code == 200:
            data = resp.json()
            job.jd = html_to_text(data.get("content", ""))
            job.questions = [
                {
                    "label": q.get("label", ""),
                    "required": bool(q.get("required")),
                    "fields": [
                        {
                            "name": f.get("name"),
                            "type": f.get("type"),
                            "options": [v.get("label", "") for v in (f.get("values") or [])],
                        }
                        for f in q.get("fields") or []
                    ],
                }
                for q in data.get("questions") or []
            ]
            return


def _lever(job: Job, client: httpx.Client) -> None:
    m = _LEVER_RE.search(job.apply_url) or _LEVER_RE.search(job.job_url)
    if not m:
        return
    eu, site, pid = m.groups()
    resp = client.get(f"https://api.{'eu.' if eu else ''}lever.co/v0/postings/{site}/{pid}")
    if resp.status_code == 200:
        data = resp.json()
        parts = [data.get("descriptionPlain") or html_to_text(data.get("description", ""))]
        for block in data.get("lists") or []:
            parts.append(f"{block.get('text', '')}:\n{html_to_text(block.get('content', ''))}")
        parts.append(data.get("additionalPlain") or "")
        job.jd = "\n\n".join(p for p in parts if p).strip()[:MAX_JD_CHARS]


def _ashby(job: Job, client: httpx.Client) -> None:
    m = _ASHBY_RE.search(job.apply_url) or _ASHBY_RE.search(job.job_url)
    if not m:
        return
    org, pid = m.groups()
    resp = client.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}")
    if resp.status_code == 200:
        for posting in resp.json().get("jobs") or []:
            if posting.get("id") == pid:
                job.jd = (posting.get("descriptionPlain") or html_to_text(posting.get("descriptionHtml", "")))[:MAX_JD_CHARS]
                return


def _smartrecruiters(job: Job, client: httpx.Client) -> None:
    m = _SR_RE.search(job.job_url) or _SR_RE.search(job.apply_url)
    if not m:
        return
    company, pid = m.groups()
    resp = client.get(f"https://api.smartrecruiters.com/v1/companies/{company}/postings/{pid}")
    if resp.status_code == 200:
        sections = (resp.json().get("jobAd") or {}).get("sections") or {}
        job.jd = html_to_text("\n".join((s or {}).get("text", "") for s in sections.values()))


def _himalayas(job: Job, client: httpx.Client) -> None:
    """Himalayas job pages refuse scripted fetches (403), so use its official search API and match the listing."""
    base = job.apply_url.split("?")[0].rstrip("/")
    resp = client.get("https://himalayas.app/jobs/api/search", params={"q": job.title})
    if resp.status_code == 200:
        for j in resp.json().get("jobs") or []:
            if str(j.get("guid") or "").split("?")[0].rstrip("/") == base:
                job.jd = html_to_text(j.get("description") or "")
                return


def _page_text(job: Job, client: httpx.Client) -> None:
    if "himalayas.app" in job.apply_url:
        _himalayas(job, client)
        return
    resp = client.get(job.job_url, follow_redirects=True)
    if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", ""):
        job.jd = html_to_text(resp.text)


_FETCHERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby, "smartrecruiters": _smartrecruiters}


def fetch_details(job: Job, client: httpx.Client) -> None:
    """Fill job.jd (and job.questions for Greenhouse). Network errors leave the description empty."""
    try:
        _FETCHERS.get(job.ats, _page_text)(job, client)
        if not job.jd and job.ats in _FETCHERS:
            _page_text(job, client)
    except httpx.HTTPError:
        pass
