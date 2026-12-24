"""Check the stored profile and resume without AI or Google: uv run python -m agent.check

Prints no personal data, because CI logs of a public repository can be read by anyone.
"""
import sys

from .config import SetupIncomplete, load_profile, load_resume_template


def main() -> int:
    try:
        load_profile()
        load_resume_template()
    except SetupIncomplete as exc:
        print(f"::error::Setup incomplete: {exc}")
        return 1
    print("profile and resume OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
