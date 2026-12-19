"""Check the stored profile and resume without AI or Google: uv run python -m agent.check

Prints only counts, because CI logs of a public repository can be read by anyone.
"""
import sys
import tempfile
from pathlib import Path

from .config import SetupIncomplete, load_profile, load_resume_template, load_settings
from .tailor import CompileError, compile_tex, experience_points


def main() -> int:
    try:
        load_profile()
        template = load_resume_template()
        with tempfile.TemporaryDirectory() as tmp:
            pages = compile_tex(template, Path(tmp) / "resume.pdf")
    except SetupIncomplete as exc:
        print(f"::error::Setup incomplete: {exc}")
        return 1
    except CompileError:  # the LaTeX log quotes the resume, so it is not printed
        print("::error::The stored resume does not compile")
        return 1
    limit = load_settings().max_resume_pages
    print(f"profile OK; resume compiles: {pages} page(s), limit {limit}; points per job {experience_points(template)}")
    return 0 if pages <= limit else 1


if __name__ == "__main__":
    sys.exit(main())
