"""Check private/profile.json + private/resume.tex and store them as repo secrets (base64), without printing them.

    uv run python scripts/pack_secrets.py [--repo Ayush-Kmr/ai-job-application-agent]
"""
import argparse
import base64
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.config import PRIVATE, load_profile, load_resume_template  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="Ayush-Kmr/ai-job-application-agent")
    args = ap.parse_args()
    load_profile()  # raises with a clear message if a required field is missing
    load_resume_template()
    for name, file in (("PROFILE_JSON_B64", "profile.json"), ("RESUME_TEX_B64", "resume.tex")):
        value = base64.b64encode((PRIVATE / file).read_bytes()).decode()
        subprocess.run(["gh", "secret", "set", name, "--repo", args.repo], input=value, text=True, check=True)
        print(f"Saved {name} ({len(value)} chars, value not shown).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
