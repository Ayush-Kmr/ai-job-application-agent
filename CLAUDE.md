# AI Job Application Agent: working notes

Read this first in every session; update **Status** and **Session log** before finishing one.
This repo is PUBLIC: never write names, emails, phone numbers, CTC, resume text, sheet links or keys here.

## What it is
GitHub Actions (`.github/workflows/apply.yml`, 07:00 / 15:00 / 23:00 IST) runs `python -m agent.run`:
JobRadar snapshot -> select -> fetch job description -> OpenAI screen -> score + customize LaTeX resume -> one row per
job in the Google Sheet. The owner applies by hand from the sheet. Setup steps are in `README.md`.

## Rules
- Repo lives on the personal account `Ayush-Kmr`, never the work account. Commit with that account's noreply email.
- The agent never applies or opens forms (owner's decision, 2026-12-19). Never invent experience or skills.
- Personal data only in Actions secrets or git-ignored `private/`. Public run logs show counts only.

- Every resume is scored before and after customizing (`agent/evaluate.py`), aiming for 95%, one page, 7-12 points per
  job. Missing keywords go in only when the profile proves them. Don't loosen this to raise scores.
- Emphasise SAP only for jobs that ask for SAP.

## Commands
- Tests: `uv run pytest -q` (LaTeX tests skip if tectonic is missing)
- Leak check before every push: `uv run pytest -q tests/test_no_personal_data.py`
- Store profile + resume secrets: `uv run python scripts/pack_secrets.py`
- Google sign-in: `uv run python scripts/google_auth.py <client_secret.json>`
- Trial run: `gh workflow run apply.yml -R Ayush-Kmr/ai-job-application-agent -f limit=3`
- Check stored profile + resume: same command with `-f check_only=true`

## Status (2026-12-19)
- [x] `PROFILE_JSON_B64` and `RESUME_TEX_B64` (from the owner's ChatGPT chat)
- [ ] `OPENAI_API_KEY` (owner)
- [ ] `GOOGLE_OAUTH_JSON` (owner, README Setup step 3)
- [ ] Trial run with limit 3, owner reviews the sheet and PDFs

## Session log
- 2026-12-18: built the agent, published the repo, schedule on, dry run on.
- 2026-12-19: confirmed the job feed is fresh and scheduled runs stop at missing secrets; added this file; set the
  personal Git identity for new commits.
- 2026-12-19: added the compatibility check the owner asked for (before/after score, report in Drive, 95% gate, 7-12
  points per job, up to 2 pages). Tested with fake AI replies only; real scores are unknown until the key is set.
- 2026-12-19 (later): owner changed the goal: fill the sheet with job link, company and customized resume, they apply by
  hand. Form filling, dry run and Playwright removed; shortlisting assessment, recruiter email draft and .tex added.
