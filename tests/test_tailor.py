import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent.jobs import Job
from agent.tailor import CompileError, compile_tex, tailor, validate

from .conftest import FakeLLM


def job(**kw) -> Job:
    base = dict(id="1", title="SDET", company="Acme & Co", ats="greenhouse", apply_url="https://x", job_url="https://x",
                posted_at=datetime(2026, 12, 18, tzinfo=timezone.utc), score=80, tier="high", sap=False,
                region="india", locations=["Bengaluru"], why=[], gaps=[], source="Greenhouse",
                jd="Need Java, Selenium and API testing.")
    return Job(**{**base, **kw})


def good_edit(template: str) -> str:
    return template.replace(
        "\\item Built Jenkins pipelines that run the Selenium suite on every merge.\n",
        "\\item Built Jenkins CI pipelines running the Selenium UI suite on every merge.\n")


def test_valid_edit_passes(template, profile):
    assert validate(template, good_edit(template), profile) == []


@pytest.mark.parametrize("mutate,expected", [
    (lambda t: t.replace("[10pt]", "[11pt]"), "preamble"),
    (lambda t: t.replace("Automated 120", "Automated 450"), "numbers"),
    (lambda t: t.replace("Postman.", "Postman and Docker."), "not verified"),
    (lambda t: t.replace("Postman.", "Postman and Kubernetes."), "not verified"),
    (lambda t: t.replace("\\section*{Skills}", "\\input{/etc/passwd}\\section*{Skills}"), "forbidden"),
    (lambda t: t.replace("jane.doe@example.com", "other@example.com"), "contact"),
    (lambda t: t.split("\\section*{Experience}")[0] + "\\end{document}", "length"),
])
def test_guards(template, profile, mutate, expected):
    problems = validate(template, mutate(template), profile)
    assert any(expected in p for p in problems), problems


def test_retries_then_succeeds(template, profile, tmp_path):
    bad = {"latex": template.replace("Automated 120", "Automated 999")}
    llm = FakeLLM(bad, {"latex": good_edit(template), "changes": ["reordered"]})
    pages = iter([1])
    res = tailor(job(), profile, template, llm, tmp_path, compiler=lambda tex, out: next(pages))
    assert not res.used_fallback and "attempt 2" in res.notes
    assert "999" in llm.calls[1][1] and "rejected" in llm.calls[1][1]


def test_two_pages_then_fallback(template, profile, tmp_path):
    llm = FakeLLM(*[{"latex": good_edit(template)}] * 3)
    pages = iter([2, 2, 2, 1])
    res = tailor(job(), profile, template, llm, tmp_path, compiler=lambda tex, out: next(pages))
    assert res.used_fallback and res.tex == template and "one page" in res.notes


def test_compile_error_feedback(template, profile, tmp_path):
    def compiler(tex, out):
        if tex != template:
            raise CompileError("! Misplaced alignment tab character &.")
        return 1
    llm = FakeLLM(*[{"latex": good_edit(template)}] * 3)
    res = tailor(job(), profile, template, llm, tmp_path, compiler=compiler)
    assert res.used_fallback and "alignment" in llm.calls[1][1]


@pytest.mark.latex
@pytest.mark.skipif(not shutil.which("tectonic"), reason="tectonic not installed")
def test_sample_template_compiles_to_one_page(template, tmp_path):
    assert compile_tex(template, tmp_path / "r.pdf") == 1
    assert (tmp_path / "r.pdf").stat().st_size > 1000
