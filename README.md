# AI Job Application Agent

Runs on GitHub Actions three times a day, with no server to keep alive:

1. **Discover** – takes the fresh jobs (≤ 72 h old, fit score ≥ 75) that
   [JobRadar India](https://ayush-kmr.github.io/jobradar-india-site/) already pulled from ~1,400 public company job
   boards and scored for the candidate. Jobs already in the tracker sheet (same ID or same apply URL) are skipped.
2. **Screen** – an OpenAI model reads the real job description against the candidate's *verified* profile and
   decides `APPLY`, `MANUAL_REVIEW` or `REJECT` (senior roles, 3+ years mandatory, manual-testing-only, non-tech,
   internships, unverified must-have skills...).
3. **Tailor and score** – every resume is scored against the job description before and after tailoring:
   compatibility %, Low/Moderate/High, skills / qualifications / experience, strengths, gaps and missing keywords.
   The approved LaTeX resume is rewritten (summary, skills, 7-12 points per job) using only missing keywords that can be
   backed by a quote from the verified profile, then compiled with Tectonic and scored again, up to three rounds.
   Scoring is a separate AI call that is not told the target. Guards reject any version that changes the template's
   look or contact lines, adds a number, skill or claim that isn't verified, adds file/shell commands, or runs over
   two pages. **A resume below 95% is never submitted**: the job goes to `Manual_Pending` with the best honest version,
   its report, and the keywords that were left out because nothing in the profile proves them.
4. **Apply** – Greenhouse, Lever and Ashby forms (no account needed) are filled with Playwright from the private
   profile and the tailored PDF is attached. **Dry run by default:** the form is filled and screenshotted, never submitted.
5. **Track** – everything lands in a Google Sheet (`Applied`, `Dry_Run`, `Manual_Pending`, `Rejected`) with links to
   the tailored PDF and the screenshot in Google Drive.

Everything that needs a person goes to **Manual_Pending** with the reason and the tailored resume ready: account
creation / login, CAPTCHA, OTP, legal declarations and consent boxes, unknown required questions (listed so they can be
added to the answers bank), unsupported job sites (SmartRecruiters, Workable, Workday, aggregators), and
`MANUAL_REVIEW` decisions, and resumes below the compatibility target. The agent never creates accounts, never solves or bypasses a CAPTCHA, never uses a
password, never invents experience, and never applies to the same job twice.

```
JobRadar snapshot ──► select (fresh, ≥75, unseen) ──► fetch JD (ATS public APIs) ──► AI screen
                                                                                    │
         ┌─────────────── REJECT ◄──────────────────────────────────────────────────┤
         ▼                                                                          ▼
     Rejected tab                                               tailor ► PDF ► score (≥95% to apply) ► Drive
                                                                                    │
                       Greenhouse / Lever / Ashby + APPLY ◄─────────────────────────┤──► everything else
                                    │                                                          │
                       Playwright fill ► (dry run: screenshot) / (live: submit)          Manual_Pending tab
                                    │
                         Dry_Run / Applied / Manual_Pending tab
```

## Why this design (and not n8n on a VM)

| | This repo | n8n + Oracle VM plan |
|---|---|---|
| Server | none (GitHub Actions) | VM to provision, patch and keep from being reclaimed as idle |
| Discovery | reuses JobRadar's ~1,400 boards | rebuild per-company scrapers |
| Google auth | one `drive.file` token, app in production, no 7-day expiry | Gmail/Sheets/Drive OAuth in testing mode expires every 7 days |
| Cost | GitHub Actions free (public repo) + OpenAI usage | same OpenAI usage + VM risk |

## Privacy: this repository is public

* No personal data is committed. The profile and resume template live in **encrypted Actions secrets**; locally in
  `private/` (git-ignored). `tests/test_no_personal_data.py` fails CI if an email, phone number, name or key slips in.
* Run logs (public) show only counts (`LOG_DETAILS=false` in CI): no job titles, no answers.
* Resumes and screenshots go to the candidate's Google Drive, never to Actions artifacts (public on public repos).
* Sheet writes use `RAW` input so a job title like `=IMPORTXML(...)` cannot become a formula.

## Setup

Prerequisites: [`uv`](https://docs.astral.sh/uv/), `gh` logged in to the repo owner's account.

### 1. OpenAI key
Create a key at platform.openai.com (billing is separate from ChatGPT Plus), then:
```bash
gh secret set OPENAI_API_KEY --repo Ayush-Kmr/ai-job-application-agent   # paste when prompted; not echoed
```

### 2. Profile and resume template
```bash
cp private/profile.example.json private/profile.json   # fill in real, verified values only
# save the approved LaTeX resume as private/resume.tex
uv run python scripts/pack_secrets.py                  # validates both and stores them as secrets
```
`answers` in the profile are `{"match": "<regex on the question>", "answer": "<text>"}` rules, checked before the
built-in ones. Questions that show up as "unanswered required questions" in `Manual_Pending` are the ones to add.

### 3. Google Sheet + Drive (one time, ~5 minutes)
1. console.cloud.google.com → new project → **APIs & Services → Library** → enable **Google Drive API** and
   **Google Sheets API**.
2. **Google Auth Platform → Branding**: app name, support email. **Audience**: External, then **Publish app**
   (status *In production*). Only the non-sensitive `drive.file` scope is used, so no Google review is needed and the
   token does not expire after 7 days. You will see an "unverified app" notice once during sign-in.
3. **Clients → Create client → Desktop app** → download the JSON.
4. `uv run python scripts/google_auth.py ~/Downloads/client_secret_XXXX.json` → sign in with the Google account
   that should own the tracker. The token goes straight into the `GOOGLE_OAUTH_JSON` secret.

The first run creates the folder **AI Job Applications** (with `Resumes/`, `Screenshots/`) and the sheet
**AI Job Application Tracker** inside it.

### 4. Repo variables
```bash
gh variable set CANDIDATE_KEY --body <key>   # the candidate's key in the JobRadar snapshot (already set)
gh variable set DRY_RUN --body true
```
Optional: `OPENAI_MODEL` (default `gpt-5-mini`), `MIN_SCORE` (75), `MAX_APPLY_PER_DAY` (20), `MAX_APPLY_PER_RUN` (5),
`MAX_SCREEN_PER_RUN` (15, caps AI cost),
`MIN_COMPATIBILITY` (95, % needed to submit automatically), `MAX_RESUME_PAGES` (2).

### 5. First run, then go live
**Actions → apply → Run workflow** with `limit = 3`. Open the sheet: check `Dry_Run` screenshots and the tailored
PDFs. When ~5 look right and the candidate has approved applying on her behalf:
```bash
gh variable set DRY_RUN --body false
```
Back to dry run at any time with `--body true`, or tick *force dry run* on a manual run.

## Schedule and limits
`apply.yml` runs at 07:00, 15:00 and 23:00 IST (an hour after JobRadar publishes). At most 15 jobs are screened per
run, 5 forms are filled per run and 20 real submissions per IST day. A job that was due for auto-apply but hit the
cap is left unlogged so a later run picks it up while it is still fresh. Each scheduled run also re-enables its own
schedule (GitHub disables schedules of public repos after 60 days without activity).

## Local development
```bash
uv sync
uv run playwright install chromium        # once
uv run pytest -q                          # browser + LaTeX tests skip if Chromium / tectonic are missing
CANDIDATE_KEY=<key> OPENAI_API_KEY=... uv run python -m agent.run --limit 2   # local CSV tracker in out/
```
