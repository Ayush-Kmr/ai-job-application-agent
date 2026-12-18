"""This repository is public: fail if any committed file contains personal data or secrets."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {
    "email address": re.compile(r"[\w.+-]+@(gmail|yahoo|outlook|hotmail|icloud|proton)\.\w+", re.I),
    "Indian mobile number": re.compile(r"(\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}"),
    "candidate name": re.compile(r"sanjana|shsanjana", re.I),
    "OpenAI key": re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    "Google OAuth secret": re.compile(r"GOCSPX-[\w-]{10,}|1//0[\w-]{20,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
ALLOWED = {"+91 90000 00000"}


def tracked_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                         capture_output=True, text=True)
    return [ROOT / f for f in out.stdout.splitlines()] if out.returncode == 0 else []


def test_no_personal_data_in_repo():
    hits = []
    for path in tracked_files():
        if path.name in {Path(__file__).name, "uv.lock"} or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for what, rx in PATTERNS.items():
            for m in rx.finditer(text):
                if m.group(0) not in ALLOWED and not any(m.group(0) in a for a in ALLOWED):
                    hits.append(f"{path.relative_to(ROOT)}: {what}")
    assert not hits, "personal data or secrets would be published:\n" + "\n".join(sorted(set(hits)))
