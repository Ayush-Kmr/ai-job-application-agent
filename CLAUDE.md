# AI Job Application Agent: working notes

Read this first in every session; update **Status** and **Session log** before finishing one.
This repo is PUBLIC: never write names, emails, phone numbers, CTC, resume text, sheet links or keys here.

## What it is
GitHub Actions (`.github/workflows/apply.yml`, once a day, 09:30 IST) runs `python -m agent.run`:
JobRadar snapshot -> select -> fetch job description -> OpenAI screen -> score + customize LaTeX resume -> one row per
job in the Google Sheet. The owner applies by hand from the sheet. Setup steps are in `README.md`.

It also runs on the owner's Mac with their ChatGPT plan through the Codex CLI (`LLM_PROVIDER=codex`), no API key; the
sheet is then `To_Apply.csv` in `OUT_DIR`. Settings are in `private/local.env` (git-ignored).

## Rules
- Never put the Codex/ChatGPT sign-in (`~/.codex/auth.json`) in GitHub: OpenAI rules it out for public repos.
- Repo lives on the personal account `Ayush-Kmr`, never the work account. Commit with that account's noreply email.
- The agent never applies or opens forms (owner's decision, 2026-12-19). Never invent experience or skills.
- Personal data only in Actions secrets or git-ignored `private/`. Public run logs show counts only.

- Every resume is scored before and after customizing (`agent/evaluate.py`) against one fixed requirement list, aiming
  for 90%, one completely filled page (`agent/layout.py`), 7-10 points per job. Missing keywords go in only when the profile proves them. Don't loosen this to raise scores.
- Resumes and results are never published to JobRadar (public site). The helper stays on 127.0.0.1 with its Origin and
  Host checks; don't loosen them.
- Emphasise SAP only for jobs that ask for SAP.
- A run first estimates up to 200 new jobs, ten per AI call (`agent/triage.py`, saved in `OUT_DIR/estimates.json`), then fully
  works on the best 25, three at a time. Estimates only order and leave out jobs; they are never shown as scores.
- The owner's full instructions (2026-12-20) are built in: role guide and writer rules in `tailor.py`, weights in
  `evaluate.py` (KINDS), decisions and the 30-field job JSON in `run.py`. Never hold a resume back for training.

## Commands
- Run on the Mac with ChatGPT: `uv run --env-file private/local.env python -m agent.run --limit 5`
- Tests: `uv run pytest -q` (LaTeX tests skip if tectonic is missing)
- Leak check before every push: `uv run pytest -q tests/test_no_personal_data.py`
- Store profile + resume secrets: `uv run python scripts/pack_secrets.py`
- Google sign-in: `uv run python scripts/google_auth.py <client_secret.json>`
- Trial run: `gh workflow run apply.yml -R Ayush-Kmr/ai-job-application-agent -f limit=3`
- Check stored profile + resume: same command with `-f check_only=true`

## Status (2026-12-19)
- [x] `PROFILE_JSON_B64` and `RESUME_TEX_B64` (from the owner's ChatGPT chat)
- [x] Works on the Mac with the ChatGPT plan (no key, no Google setup)
- [ ] Optional, only for GitHub runs: `OPENAI_API_KEY` and `GOOGLE_OAUTH_JSON`; without them those runs do nothing
- [x] Daily at 09:30 on the Mac: launchd agent `com.ayushkumar.job-agent` runs `scripts/run_daily.sh`, log in
  `~/Library/Logs/job-agent.log`. Stop it: `launchctl bootout gui/$(id -u)/com.ayushkumar.job-agent`
- [x] JobRadar section "Customized resumes" is live (`agent/serve.py`, port 8799, launchd agent
  `com.ayushkumar.job-agent-helper`, log `~/Library/Logs/job-agent-helper.log`)
- [ ] Some Himalayas descriptions can't be read: those jobs get the base resume and no score
- [ ] `experience_bank` holds only what the candidate has really done. The owner first confirmed 16 facts, then said most
  are still to be learned, so they were removed (2026-12-20). Add each one only once it is done; own builds start with "Project"
- [ ] Owner reviews the first resumes

## Session log
- 2026-12-18: built the agent, published the repo, schedule on, dry run on.
- 2026-12-19: confirmed the job feed is fresh and scheduled runs stop at missing secrets; added this file; set the
  personal Git identity for new commits.
- 2026-12-19: added the compatibility check the owner asked for (before/after score, report in Drive, 95% gate, 7-12
  points per job, up to 2 pages). Tested with fake AI replies only; real scores are unknown until the key is set.
- 2026-12-19 (later): owner changed the goal: fill the sheet with job link, company and customized resume, they apply by
  hand. Form filling, dry run and Playwright removed; shortlisting assessment, recruiter email draft and .tex added.
- 2026-12-19 (evening): owner asked to use ChatGPT instead of an API key: added the Codex provider.
- 2026-12-19 (night): owner merged the ChatGPT option and asked for a daily run; scheduled on the Mac.
- 2026-12-19 (night): added the local helper so the owner can start runs and see results from the JobRadar page; run lock.
- 2026-12-20: owner approved; PR #4 merged, helper on, a real run started from the live JobRadar page worked.
- 2026-12-20: owner asked for full pages, before/after scores, 90% target, no jobs in some cities (`excluded_locations` in
  the private profile). Added `layout.py` and checklist scoring (same resume used to vary by 8 points between checks).
- 2026-12-20 (later): owner asked for more than 80%. The search now also takes junior tech titles without a JobRadar fit
  score, up to 60 days old, ranks them by description and rejects those where the original resume is under 60%. The
  scorer itself was not loosened.
- 2026-12-20 (day): owner asked for 85-90%. Fixed: retries now see the previous version, the gate counts all confirmed
  facts, provable keywords are never banned, the scorer knows today's date, SAP titles are searched. Built in the owner's
  spec (weights, role guide, decisions, LinkedIn message, cover letter, JSON, PDF title). Unlearned skills stay out.
- 2026-12-20 (afternoon): redid the sheet (13 resumes, best 82%). Added: a timed-out Codex call is stopped completely, and
  an unverified skill named in the template ("cut manual testing effort") can't be turned into a claim. Long runs by hand
  need `caffeinate -i`: the Mac went to sleep and froze one.
- 2026-12-20 (14:30): owner asked for recruiter emails that sound human: new message writer with a stock-phrase check, and
  retries are told which matches the original showed better. Owner also asked for one scheduled run a day, in the morning:
  the GitHub schedule here is now 09:30 IST like the Mac's, and JobRadar publishes once a night before it.
- 2026-12-21: owner asked to retest everything, better resumes and emails, and more jobs. Added the quick estimate (45 jobs
  with known scores: correlation 0.79, about 6 points low), three jobs at once, more job titles, wording checks (weak or
  repeated verbs get one more round), messages that must use the exact job title and only known numbers. Fixed: two
  postings with the same company and title overwrote each other's resume; soft skills no longer force a manual review.
