# private/ (git-ignored)

Put the candidate's files here for local runs. They are never committed; CI reads them from secrets.

- `profile.json` – copy `profile.example.json` and fill in real, verified values.
- `resume.tex` – the current resume in LaTeX; jobs are scored against it, the agent never changes it.

Then `uv run python scripts/pack_secrets.py` stores both as encrypted repo secrets for CI.
