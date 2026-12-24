# AI Job Application Agent: working notes

Read this first in every session; update **Status** and **Session log** before finishing one.
This repo is PUBLIC: never write names, emails, phone numbers, CTC, resume text, sheet links or keys here.

## What it is
`python -m agent.run`: JobRadar snapshot -> pick junior tech jobs -> read descriptions -> quick estimate, ten jobs per AI
call (`triage.py`) -> for the best 25, three at a time: list the job's requirements and score the resume (`evaluate.py`)
-> AI screen (`screen.py`) -> recruiter email, LinkedIn note, cover letter (`messages.py`) -> one row per job, plus an .md
report and a .json in `OUT_DIR/reports`. The agent does NOT write resumes (removed 2026-12-24 at the owner's request;
the old code is in git before that date). The owner applies by hand.

It really runs on the owner's Mac, daily at 09:30, with their ChatGPT plan through the Codex CLI (`LLM_PROVIDER=codex`),
no API key; the sheet is `To_Apply.csv` / `Rejected.csv` in `OUT_DIR`, settings in `private/local.env` (git-ignored).
The GitHub copy (`.github/workflows/apply.yml`, 09:30 IST) needs `OPENAI_API_KEY` and does nothing without it.

## Rules
- Never put the Codex/ChatGPT sign-in (`~/.codex/auth.json`) in GitHub: OpenAI rules it out for public repos.
- Repo lives on the personal account `Ayush-Kmr`, never the work account. Commit with that account's noreply email.
- The agent never applies or opens forms (owner's decision, 2026-12-19). Never invent experience or skills.
- Personal data only in Actions secrets or git-ignored `private/`. Public run logs show counts only.

- Never bring resume writing back unless the owner asks. `private/resume.tex` is only read: it is the resume jobs are
  scored against and a source of facts. Sheet columns `Resume_PDF`, `Resume_LaTeX`, `Compat_After` and `Improvement`
  stay for the 80 older rows, whose files are still in `OUT_DIR/resumes`: don't remove or reorder them.
- Resumes and results are never published to JobRadar (public site). The helper stays on 127.0.0.1 with its Origin and
  Host checks; don't loosen them.
- Messages: plain human voice, open with one real story, end with a question, name the exact job title (`job_name`), no
  stock phrases, no number or skill missing from her confirmed facts, never salary. A draft that breaks this gets one
  rewrite; one still claiming something unconfirmed is left empty.
- One row per posting: same company and title is handled once per run.
- A run first estimates up to 200 new jobs, ten per AI call (`agent/triage.py`, saved in `OUT_DIR/estimates.json`), then fully
  works on the best 25, three at a time. Estimates only order and leave out jobs; they are never shown as scores.
- The owner's instructions (2026-12-20) still built in: score weights in `evaluate.py` (KINDS), decisions and job JSON in `run.py`.

## Commands
- Run on the Mac with ChatGPT: `uv run --env-file private/local.env python -m agent.run --limit 5`
- Tests: `uv run pytest -q`
- Leak check before every push: `uv run pytest -q tests/test_no_personal_data.py`
- Store profile + resume secrets: `uv run python scripts/pack_secrets.py`
- Google sign-in: `uv run python scripts/google_auth.py <client_secret.json>`
- Long runs by hand: prefix `caffeinate -i` (a sleeping Mac froze a run). Output goes to a file only at the end unless
  printed with flush.
- Estimates are kept in `OUT_DIR/estimates.json` and redone automatically when the profile or resume changes.
- Trial run: `gh workflow run apply.yml -R Ayush-Kmr/ai-job-application-agent -f limit=3`
- Check stored profile + resume: same command with `-f check_only=true`

## Status (2026-12-24)
- [x] Resume generation removed (branch `feat/remove-resume-generation`): `tailor.py`, `layout.py`, tectonic and pypdf are
  gone; `skills.py` and `messages.py` hold what the rest still needs. JobRadar's tab is renamed "Job agent" (its branch
  `feat/job-agent-tab`). The one-off scripts in `private/audit/` import the removed code and no longer run.
- [ ] Both pull requests need the owner's OK to merge; the website changes with the next publish after that.
- [x] Works on the Mac with the ChatGPT plan: launchd agent `com.ayushkumar.job-agent` runs `scripts/run_daily.sh` at
  09:30, log in `~/Library/Logs/job-agent.log`. Stop it: `launchctl bootout gui/$(id -u)/com.ayushkumar.job-agent`.
  The Mac must be awake at 09:30.
- [x] JobRadar tab (called "Customized resumes" until the rename is published) is live (`agent/serve.py`, port 8799, launchd agent
  `com.ayushkumar.job-agent-helper`, log `~/Library/Logs/job-agent-helper.log`)
- [x] Merged: PR #6 (owner's spec, scoring), #7 (human messages, once-a-day schedule), #8 (estimates, three at once,
  wording checks, exact titles). 95 tests pass.
- [x] Sheet (2026-12-21 evening): 45 jobs to apply, best 87% (a QA job); 3 marked Strongly Apply, 5 Apply. No job reached 90%: the gaps are skills she
  hasn't done yet (test case writing, cloud, lab or domain systems). Backups beside `OUT_DIR`, dated.
- [x] 2026-12-21: owner confirmed manual testing and checking data with SQL at her current job; both moved to verified
  in the private profile (backup beside it). Writing test cases and test plans are still unconfirmed: keep them out.
  The fact change resets the estimate cache, so the next run re-estimates everything once.
- [x] 2026-12-21 09:30 run: 15 jobs added in 3 h 10 min (ChatGPT is slow with three at once); no errors.
- [ ] Some Himalayas descriptions can't be read: those jobs get no score.
- [ ] `experience_bank` holds only what the candidate has really done; most of the 16 facts confirmed on 2026-12-20 were
  later said to be still to learn and were removed. Add each one only once it is done; own builds start with "Project".
- [ ] Optional, only for GitHub runs: `OPENAI_API_KEY` and `GOOGLE_OAUTH_JSON`.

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
- 2026-12-21 (01:00-01:50): live runs on real jobs: 12 jobs in 19 minutes (was over 5 minutes a job), 11 added; every
  new resume one page, readable, honest; messages checked one by one. Owner approved: PR #8 merged.
- 2026-12-21 (12:40): owner confirmed manual testing and SQL data checks; private profile updated. The 09:30 run was still
  going after 3 hours (6 jobs added by then).
- 2026-12-21 (16:30-17:30): testing jobs redone with the new facts (6 of 14 improved and swapped in, e.g. Eurofins 80->81, Photon 73->76; the rest kept their old, higher version). Full audit of all 45 rows: fixed a cover letter naming the other Eurofins job, 4 subjects and 2 LinkedIn notes missing the exact title, 14 stock phrases in cover letters, 7 resumes opening with weak verbs. All rows now pass; 3 rows with no readable job description still lack a note and letter.
- 2026-12-24: owner asked to remove the resume generation logic completely. Done on a branch; job search, scoring, screening and
  messages stay, existing resumes and sheet rows untouched. Today's 09:30 run (old code) took 6.5 hours, 7 jobs added.
