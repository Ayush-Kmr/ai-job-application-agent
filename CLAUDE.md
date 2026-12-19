# AI Job Application Agent: working notes

Read this first in every session; update **Status** and **Session log** before finishing one.
This repo is PUBLIC: never write names, emails, phone numbers, CTC, resume text, sheet links or keys here.

## What it is
GitHub Actions (`.github/workflows/apply.yml`, 07:00 / 15:00 / 23:00 IST) runs `python -m agent.run`:
JobRadar snapshot -> select -> fetch job description -> OpenAI screen -> score + tailor LaTeX resume -> fill form
(Greenhouse / Lever / Ashby only) -> log to Google Sheet. Setup steps are in `README.md`.

## Rules
- Repo lives on the personal account `Ayush-Kmr`, never the work account. Commit with that account's noreply email.
- `DRY_RUN` stays `true` until the owner explicitly says to go live.
- Never create accounts, solve CAPTCHAs, use a password, or invent experience or skills.
- Personal data only in Actions secrets or git-ignored `private/`. Public run logs show counts only.

- Every resume is scored before and after tailoring (`agent/evaluate.py`); below 95% it is never submitted. 7-12 points
  per job, missing keywords added only when the profile proves them. Don't loosen this to raise scores.

## Commands
- Tests: `uv run pytest -q` (browser and LaTeX tests skip if Chromium / tectonic are missing)
- Leak check before every push: `uv run pytest -q tests/test_no_personal_data.py`
- Store profile + resume secrets: `uv run python scripts/pack_secrets.py`
- Google sign-in: `uv run python scripts/google_auth.py <client_secret.json>`
- Trial run: `gh workflow run apply.yml -R Ayush-Kmr/ai-job-application-agent -f limit=3 -f force_dry_run=true`

## Status (2026-12-19)
Code is built and scheduled, but every run so far exits with "Setup incomplete": no secrets are set.
- [ ] `PROFILE_JSON_B64` (from `private/profile.json`)
- [ ] `RESUME_TEX_B64` (from `private/resume.tex`)
- [ ] `OPENAI_API_KEY`
- [ ] `GOOGLE_OAUTH_JSON`
- [ ] Trial dry run with limit 3, owner reviews the sheet and PDFs
- [ ] Owner approves going live (`DRY_RUN=false`)

## Session log
- 2026-12-18: built the agent, published the repo, schedule on, dry run on.
- 2026-12-19: confirmed the job feed is fresh and scheduled runs stop at missing secrets; added this file; set the
  personal Git identity for new commits.
- 2026-12-19: added the compatibility check the owner asked for (before/after score, report in Drive, 95% gate, 7-12
  points per job, up to 2 pages). Tested with fake AI replies only; real scores are unknown until the key is set.
