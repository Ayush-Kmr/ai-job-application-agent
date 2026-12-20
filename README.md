# AI Job Application Agent

Finds relevant jobs, customizes the resume for each one and lists them in a Google Sheet. **You apply by hand.** The
agent never opens an application form, creates an account or submits anything. It runs in one of two ways:

| | On your computer | On GitHub Actions |
|---|---|---|
| AI | your ChatGPT plan, through the Codex CLI (no API key) | OpenAI API key, pay per use |
| Sheet | `To_Apply.csv` in a folder you choose | Google Sheet + Drive (one-time setup) |
| When | daily, while the computer is on | once a day, computer can be off |

OpenAI says not to use the ChatGPT sign-in for public repositories' CI, so it is never stored in GitHub.

1. **Discover** – takes the open jobs (≤ 60 days old; rated a fit, or a junior technical title asking for at most 2 years) that
   [JobRadar India](https://ayush-kmr.github.io/jobradar-india-site/) already pulled from ~1,400 public company job
   boards and scored for the candidate. Jobs already in the sheet (same ID or same link) and jobs
   only in the profile's `excluded_locations` are skipped.
2. **Rank** – reads every description, puts the jobs whose tools the candidate has first, and scores the original
   resume. If that is below 50%, everything in the profile and `experience_bank` is scored too; a job those facts cover
   less than 50% of goes to `Rejected` with the missing must-haves.
3. **Screen** – the AI reads the real job description against the candidate's *verified* profile. Clear
   mismatches (senior roles, 3+ years mandatory, non-tech, unverified must-have skills...) go to the `Rejected` tab.
4. **Customize and score** – the job's requirements are listed once; the original and the rewritten resume are marked
   against that same list, up to four rounds, aiming for 90%. The best honest version is kept, and its row says
   `To apply` (90% or more), `Below 90%` or `Not scored`. The page is then laid out so it is completely filled.
5. **List** – one row per job in the `To_Apply` tab. Next to each resume: a report (with a LinkedIn message and a cover
   letter draft) and, on the computer, a `.json` file with the whole assessment for other tools.

The score weighs required skills 35%, experience 25%, duties 20%, qualifications 10%, and preferred skills and domain
knowledge 10%; kinds a posting doesn't mention drop out.

## The sheet
`To_Apply` has the company, title, job link, customized resume (PDF and LaTeX), compatibility before and after,
keyword alignment, shortlisting potential (Low / Moderate / High / Very High), recommendation (Strongly Apply / Apply /
Manual Review), strengths, risks, keywords left out, a draft email to the recruiter and a link to the full report.
Change `Status` as you apply. Don't rename the tabs, reorder the columns or delete rows: that is how the agent
remembers which jobs it has handled. Scores are AI estimates, not the company's ATS score.

## Honesty guards
- `experience_bank` holds facts the candidate confirmed, each starting with the employer it belongs to (or "Place not
  stated"). To raise a score, confirm more real facts there; nothing is made up to fill a gap.
- Missing keywords are added only if the verified profile proves them; the rest are listed as not claimed.
- A version is rejected if it changes the template's look or contact lines, adds a number, skill or claim that isn't
  verified, adds file/shell commands, or runs over one page. If every version fails, the approved resume is used.
- Scoring is a separate AI call that is not told the target. The percentage is
  computed in code from matches proven by a quote; a missing mandatory requirement caps it at 89%.

## Privacy: this repository is public
* No personal data is committed. The profile and resume live in **encrypted Actions secrets**; locally in `private/`
  (git-ignored). `tests/test_no_personal_data.py` fails CI if an email, phone number, name or key slips in.
* Run logs (public) show only counts: no job titles, no resume text.
* Resumes and reports go to the owner's Google Drive, never to Actions artifacts (public on public repos).
* Sheet writes use `RAW` input so a job title like `=IMPORTXML(...)` cannot become a formula.

## Run it on your computer with ChatGPT
Needs [`uv`](https://docs.astral.sh/uv/), `tectonic` (`brew install tectonic`) and the Codex CLI signed in with ChatGPT
(`codex login`). Put your files in `private/` (step 2 below) and create `private/local.env`:
```
CANDIDATE_KEY=<key>
LLM_PROVIDER=codex
TRACKER=local
OUT_DIR="/path/to/a/folder"
```
```bash
uv run --env-file private/local.env python -m agent.run --limit 5
```
Codex runs in an empty folder with its tools switched off, because job descriptions are untrusted text. If the plan's
usage limit is reached the run stops, and the remaining jobs are picked up next time. Optional: `CODEX_MODEL`.

**Daily:** `scripts/run_daily.sh` does one run and shows a notification with the number of new jobs. On a Mac, start it
from a launchd agent in `~/Library/LaunchAgents` (`ProgramArguments`: `/bin/zsh`, then the script's full path;
`StartCalendarInterval`: the time). If the Mac is asleep at that time, launchd runs it when the Mac wakes.

**From the JobRadar page:** `scripts/serve.sh` starts a helper on `127.0.0.1:8799`. The "Customized resumes" section of
[JobRadar](https://ayush-kmr.github.io/jobradar-india-site/) uses it to start a run and to show the jobs,
scores, resumes and recruiter emails. Nothing is uploaded: the page reads them from this computer, in this computer's
Chrome only (Chrome asks for permission the first time). Requests from any other website are refused. To allow a different
page, set `ALLOWED_ORIGINS`. Only one run happens at a time, whether started by the page, the schedule or by hand.

## Setup for GitHub Actions
Prerequisites: [`uv`](https://docs.astral.sh/uv/), `gh` logged in to the repo owner's account.

### 1. OpenAI key
Create a key at platform.openai.com (billing is separate from ChatGPT Plus), then:
```bash
gh secret set OPENAI_API_KEY --repo Ayush-Kmr/ai-job-application-agent   # paste when prompted; not echoed
```

### 2. Profile and resume
```bash
cp private/profile.example.json private/profile.json   # fill in real, verified values only
# save the approved LaTeX resume as private/resume.tex
uv run python scripts/pack_secrets.py                  # validates both and stores them as secrets
```
Put extra real facts about each job in `experience_bank`: they are what the 7-12 points are written from.
To test what is stored: **Actions → find jobs → Run workflow** with *check only* ticked.

### 3. Google Sheet + Drive (one time, ~5 minutes)
1. console.cloud.google.com → new project → **APIs & Services → Library** → enable **Google Drive API** and
   **Google Sheets API**.
2. **Google Auth Platform → Branding**: app name, support email. **Audience**: External, then **Publish app**
   (status *In production*). Only the non-sensitive `drive.file` scope is used, so no Google review is needed and the
   token does not expire after 7 days. You will see an "unverified app" notice once during sign-in.
3. **Clients → Create client → Desktop app** → download the JSON.
4. `uv run python scripts/google_auth.py ~/Downloads/client_secret_XXXX.json` → sign in with the Google account
   that should own the sheet. The token goes straight into the `GOOGLE_OAUTH_JSON` secret.

The first run creates the folder **AI Job Applications** (with `Resumes/`) and the sheet
**AI Job Application Tracker** inside it.

### 4. Repo variables
`CANDIDATE_KEY` (the candidate's key in the JobRadar snapshot, already set). Optional: `OPENAI_MODEL` (default
`gpt-5-mini`), `MIN_SCORE` (75), `MAX_ESTIMATE_PER_RUN` (200 jobs get a quick estimate, ten per AI call), `MAX_SCREEN_PER_RUN` (25 get the full scoring and a resume, caps AI cost), `PARALLEL_JOBS` (3), `TARGET_COMPATIBILITY` (90), `MIN_MATCH` (50), `MAX_YEARS` (2), `MAX_AGE_HOURS` (1440),
`MAX_RESUME_PAGES` (1).

### 5. First run
**Actions → find jobs → Run workflow** with `limit = 3`, then check the sheet and the PDFs.

## Schedule
`apply.yml` runs once a day at 09:30 IST (after JobRadar's morning snapshot; GitHub can start it late). Each scheduled run also re-enables
its own schedule (GitHub disables schedules of public repos after 60 days without activity).

## Local development
```bash
uv sync
uv run pytest -q                          # LaTeX tests skip if tectonic is missing
```
