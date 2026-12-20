import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pypdf import PdfReader

from agent.evaluate import Compatibility, Requirement
from agent.jobs import Job
from agent.tailor import (CompileError, _feedback, job_name, own_path, style_issues, compile_tex, experience_points, for_tectonic, invented_tech, label_pdf,
                          outreach, tailor,
                          validate)

from .conftest import FIXTURES, FakeLLM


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


REQS = {"requirements": [{"text": f"Need {n}", "required": False} for n in range(20)]}  # each one is worth 5%


def scored(percent: int, missing=(), claims=()) -> dict:
    checks = [{"id": n + 1, "match": "full", "quote": "jane.doe@example.com"} for n in range(percent // 5)]
    return {"checks": checks, "keyword_alignment": 88, "skills": {"score": percent, "assessment": "ok"}, "strengths": ["Java"],
            "gaps": ["No Docker"], "missing_keywords": list(missing), "unsupported_claims": list(claims)}


def with_points(template: str, n: int) -> str:
    first = "  \\item Automated 120 regression tests for REST APIs with REST Assured and Postman.\n"
    verbs = ("Ran", "Ran", "Kept", "Kept", "Fixed", "Fixed", "Moved", "Moved")
    return template.replace(first, first + "".join(f"  \\item {v} the Selenium suite in Jenkins.\n" for v in verbs[:n - 3]))


def one_page(tex, out):
    return 1


def test_scores_before_and_after_and_writes_report(template, profile, tmp_path):
    llm = FakeLLM(REQS, scored(70, [{"keyword": "API testing", "evidence": "regression tests for REST APIs"},
                              {"keyword": "Docker", "required": False, "evidence": "Jenkins"},
                              {"keyword": "Zephyr", "evidence": "Zephyr Scale"}]),
                  {"latex": with_points(template, 7), "changes": ["reordered"]}, scored(95))
    res = tailor(job(), profile, template, llm, tmp_path, compiler=one_page)
    assert (res.before.percent, res.after.percent) == (70, 95) and not res.used_fallback
    writer_prompt = llm.calls[2][1]
    assert "<add_keywords>API testing</add_keywords>" in writer_prompt
    assert "<do_not_claim>Docker, Zephyr</do_not_claim>" in writer_prompt  # unverified, and evidence not in the facts
    text = res.report_path.read_text()
    for line in ("Original resume compatibility: 70% (Moderate), 14 of 20 requirements",
                 "Customized resume compatibility: 95% (High), 19 of 20 requirements", "| Need 15 | no | none | full |",
                 "improvement: +25 points", "keyword alignment: 88%", "Shortlisting potential: Very High",
                 "Recommendation: Strongly Apply", "Job link: https://x"):
        assert line in text
    assert res.pdf_path.with_suffix(".tex").read_text() == res.tex


def test_keyword_found_in_the_facts_is_never_banned(template, profile, tmp_path):
    profile["experience_bank"] = ["Example Corp: wrote test plans"]
    llm = FakeLLM(REQS, scored(70, [{"keyword": "test plans", "evidence": ""}, {"keyword": "Zephyr", "evidence": ""}]),
                  {"latex": with_points(template, 7)}, scored(95))
    tailor(job(), profile, template, llm, tmp_path, compiler=one_page)
    assert "<do_not_claim>Zephyr</do_not_claim>" in llm.calls[2][1]


def test_evaluator_is_not_told_the_target(template, profile, tmp_path):
    llm = FakeLLM(REQS, scored(95), {"latex": with_points(template, 7)}, scored(95))
    tailor(job(), profile, template, llm, tmp_path, compiler=one_page)
    assert all("90%" not in part and "target" not in part.lower() for i in (0, 1, 3) for part in llm.calls[i])


def test_keeps_best_honest_version_below_target(template, profile, tmp_path):
    v = [with_points(template, n) for n in (7, 8, 9, 10)]
    llm = FakeLLM(REQS, scored(60), {"latex": v[0]}, scored(80), {"latex": v[1]}, scored(85), {"latex": v[2]}, scored(75),
                  {"latex": v[3]}, scored(70))
    compiled = []
    res = tailor(job(), profile, template, llm, tmp_path, compiler=lambda tex, out: compiled.append(tex) or 1, target=90)
    assert res.tex == v[1] and res.after.percent == 85
    assert compiled[-1] == v[1]  # the PDF on disk is the version that was chosen


def test_unsupported_claims_are_never_used(template, profile, tmp_path):
    edits = [x for n in (7, 8, 9, 10) for x in ({"latex": with_points(template, n)}, scored(100, claims=["Led a team"]))]
    res = tailor(job(), profile, template, FakeLLM(REQS, scored(60), *edits), tmp_path, compiler=one_page)
    assert res.used_fallback and res.tex == template


def test_missing_mandatory_requirement_never_reaches_target(template, profile, tmp_path):
    reqs = {"requirements": [*REQS["requirements"][:19], {"text": "Docker", "required": True}]}  # 19 of 21 = 90.5%
    llm = FakeLLM(reqs, scored(60), *[x for n in (7, 8, 9, 10) for x in ({"latex": with_points(template, n)}, scored(95))])
    res = tailor(job(), profile, template, llm, tmp_path, compiler=one_page)
    assert res.after.percent == 89


def test_posting_without_requirements_is_not_scored(template, profile, tmp_path):
    llm = FakeLLM({"requirements": [{"text": "Quality Engineer", "required": True}]})
    res = tailor(job(jd="Quality Engineer"), profile, template, llm, tmp_path, compiler=one_page)
    assert res.used_fallback and res.after is None and "doesn't say" in res.notes


def test_thin_job_gets_another_round_then_is_accepted(template, profile, tmp_path):
    llm = FakeLLM(REQS, scored(60), *[{"latex": good_edit(template)}, scored(95)] * 4)
    res = tailor(job(), profile, template, llm, tmp_path, compiler=one_page)
    assert "under 7 points" in llm.calls[4][1] and res.after.percent == 95 and "add more real facts" in res.notes


def test_point_counts(template):
    assert experience_points(with_points(template, 10)) == [10]
    macros = ("\\begin{document}\\section{Work Experience}\\resumeItemListStart\\resumeItem{a}\\resumeItem{b}"
              "\\resumeItemListEnd\\section{Projects}\\begin{itemize}\\item x\\end{itemize}")
    assert experience_points(macros) == [2]


def test_too_many_points_and_unproven_keyword_rejected(template, profile):
    assert any("more than 10" in p for p in validate(template, with_points(template, 11), profile))
    tex = template.replace("Postman.", "Postman and Zephyr.")
    assert any("no proof" in p for p in validate(template, tex, profile, banned=["Zephyr"]))


def test_experience_bank_facts_are_allowed(template, profile):
    tex = template.replace("Wrote SQL checks", "Ran 40 Kafka and SQL checks")
    assert validate(template, tex, profile)
    profile["experience_bank"] = ["Example Corp: ran 40 Kafka checks"]
    assert validate(template, tex, profile) == []


def test_rejected_edit_is_explained_to_the_writer(template, profile, tmp_path):
    bad = {"latex": template.replace("Automated 120", "Automated 999")}
    llm = FakeLLM(REQS, scored(60), bad, {"latex": with_points(template, 7)}, scored(95))
    res = tailor(job(), profile, template, llm, tmp_path, compiler=one_page)
    assert not res.used_fallback and "attempt 2" in res.notes
    assert "Automated 999" in llm.calls[3][1] and "rejected" in llm.calls[3][1]  # it sees its own last version


def test_years_of_experience_may_be_stated(template, profile):
    tex = template.replace("Wrote SQL checks", "In 1.7 years, wrote SQL checks")
    assert validate(template, tex, {**profile, "years_experience": ""})
    assert validate(template, tex, {**profile, "years_experience": "1.7"}) == []


def test_too_many_pages_then_fallback(template, profile, tmp_path):
    llm = FakeLLM(REQS, scored(60), *[{"latex": with_points(template, 7)}] * 4)
    pages = iter([3, 3, 3, 3, 1])
    res = tailor(job(), profile, template, llm, tmp_path, compiler=lambda tex, out: next(pages))
    assert res.used_fallback and res.tex == template and "1 page(s)" in res.notes


def test_compile_error_feedback(template, profile, tmp_path):
    def compiler(tex, out):
        if tex != template:
            raise CompileError("! Misplaced alignment tab character &.")
        return 1
    llm = FakeLLM(REQS, scored(60), *[{"latex": good_edit(template)}] * 4)
    res = tailor(job(), profile, template, llm, tmp_path, compiler=compiler)
    assert res.used_fallback and "alignment" in llm.calls[3][1]


def test_no_description_uses_base_resume_without_ai(template, profile, tmp_path):
    res = tailor(job(jd=""), profile, template, FakeLLM(), tmp_path, compiler=one_page)
    assert res.used_fallback and res.after is None and res.tex == template and "could not be read" in res.notes


def test_outreach_signs_and_drops_unverified_skills(template, profile):
    ok = outreach(job(), profile, template, FakeLLM(*[{"subject": "SDET", "body": "I automate APIs in Java.",
                                                       "linkedin": "I run Kubernetes.", "cover_letter": "I use Java."}] * 2))
    assert ok["subject"] == "SDET" and "Jane Doe" in ok["body"] and ok["body"].endswith("The role: https://x")
    assert profile["linkedin"] in ok["body"] and ok["linkedin"] == "" and ok["cover_letter"] == "I use Java."
    assert outreach(job(), profile, template, FakeLLM(*[{"subject": "SDET", "body": "I run Kubernetes."}] * 2))["body"] == ""


def test_stock_phrases_get_one_rewrite(template, profile):
    llm = FakeLLM({"subject": "SDET", "body": "I am writing to apply."}, {"subject": "SDET: 120 tests", "body": "Hi Acme team, a suite kept failing. Can we talk?"})
    got = outreach(job(), {**profile, "notice_period": "30 days"}, template, llm)
    assert "kept failing" in got["body"] and "I am writing" in llm.calls[1][1] and "30 days" in llm.calls[0][1]
    ok = FakeLLM({"subject": "SDET: 120 tests", "body": "Hi Acme team, a suite kept failing. Can we talk?"})
    assert outreach(job(), profile, template, ok)["subject"] == "SDET: 120 tests" and len(ok.calls) == 1


def test_messages_name_the_job_and_use_only_known_numbers(template, profile):
    bad = {"subject": "Developer: 120 tests", "body": "Hi Acme team, I cut failures by 77%. Can we talk for 10 minutes?", "linkedin": "Hi, the SDET role?"}
    llm = FakeLLM(bad, bad)
    got = outreach(job(title="SDET - Payments (Remote)"), profile, template, llm)
    assert got["subject"] == "" and got["body"] == ""  # 77 is nowhere in her facts
    assert "77" in llm.calls[1][1] and "SDET - Payments" in llm.calls[1][1]
    good = {**bad, "body": "Hi Acme team, I automated 120 tests. Can we talk for 10 minutes?"}
    got = outreach(job(title="SDET - Payments (Remote)"), profile, template, FakeLLM(good, good))
    assert got["subject"] == "SDET - Payments: 120 tests" and "120 tests" in got["body"]


def test_job_names():
    for title, name in {"QA Engineer | Offshore": "QA Engineer", "QA - ATP": "QA - ATP", "SDET": "SDET",
                        "Software Engineer, New Grad": "Software Engineer, New Grad", "SDE1 - Quality": "SDE1 - Quality",
                        "SDE - Customer Engineering | Automation (Selenium)": "SDE - Customer Engineering",
                        "Graduate Software Engineer, Open Source and Linux": "Graduate Software Engineer"}.items():
        assert job_name(title) == name


def test_another_job_never_overwrites_a_resume(tmp_path):
    pdf = tmp_path / "r.pdf"
    assert own_path(pdf, job(id="a")) == pdf
    pdf.with_suffix(".json").write_text('{"job_id": "a"}')
    assert own_path(pdf, job(id="a")) == pdf and own_path(pdf, job(id="b-1")).name == "r_b1.pdf"


def test_weak_wording_gets_exactly_one_more_round(template, profile, tmp_path):
    weak = with_points(template, 7).replace("Kept the", "Worked on the")
    assert any("starts weakly" in i for i in style_issues(weak)) and not style_issues(with_points(template, 7))
    llm = FakeLLM(REQS, scored(60), {"latex": weak}, scored(95), {"latex": with_points(template, 7)}, scored(95))
    res = tailor(job(), profile, template, llm, tmp_path, compiler=one_page)
    assert "Worked on" not in res.tex and "Wording to fix" in llm.calls[4][1]
    llm = FakeLLM(REQS, scored(60), *[{"latex": weak}, scored(95)] * 2)
    assert tailor(job(), profile, template, llm, tmp_path, compiler=one_page).after.percent == 95 and not llm.responses


def test_lost_matches_are_named_in_the_feedback():
    java, sql = Requirement("Java", True), Requirement("SQL", True)
    said = _feedback(Compatibility(50, [(java, "none"), (sql, "full")]), False, 0, Compatibility(50, [(java, "full"), (sql, "none")]))
    assert "showed these better, bring that back: Java" in said


def test_official_title_must_stay(template, profile):
    tex = template.replace(profile["designation"], "SDET")
    assert any("designation" in p for p in validate(template, tex, profile))


def test_pdftex_only_lines_are_dropped_for_tectonic():
    src = (FIXTURES / "resume_macros.tex").read_text()
    out = for_tectonic(src)
    assert "pdftex" in src and "pdftex" not in out and "glyphtounicode" not in out and "pdfgentounicode" not in out
    assert "\\usepackage[hidelinks]{hyperref}" in out and experience_points(src) == [2]


@pytest.mark.latex
@pytest.mark.skipif(not shutil.which("tectonic"), reason="tectonic not installed")
@pytest.mark.parametrize("name", ["resume_sample.tex", "resume_macros.tex"])
def test_sample_templates_compile_to_one_page(name, tmp_path):
    assert compile_tex((FIXTURES / name).read_text(), tmp_path / "r.pdf") == 1
    assert (tmp_path / "r.pdf").stat().st_size > 1000


@pytest.mark.latex
@pytest.mark.skipif(not shutil.which("tectonic"), reason="tectonic not installed")
def test_pdf_text_reads_like_an_ats_needs_it(template, profile, tmp_path):
    profile["email"] = "official.finder@example.com"
    tex = template.replace("jane.doe@example.com", profile["email"]).replace("Wrote SQL checks", "Wrote efficient SQL checks")
    compile_tex(tex, tmp_path / "r.pdf")
    assert label_pdf(tmp_path / "r.pdf", profile, job())
    reader = PdfReader(str(tmp_path / "r.pdf"))
    text = reader.pages[0].extract_text()
    assert profile["email"] in text and "efficient" in text and reader.metadata.title == "Jane Doe - SDET"


def test_naming_an_unverified_skill_is_not_claiming_it(template, profile):
    profile["unverified_skills"] = ["Manual testing"]
    base = template.replace("Wrote SQL checks", "Cut manual\ntesting effort with SQL checks")
    assert validate(base, base.replace("Cut manual\ntesting", "Reduced manual testing"), profile) == []
    assert any("not verified" in p for p in validate(base, base.replace("Postman.", "Postman and manual testing."), profile))
    assert invented_tech("manual testing", base, profile, keyword=True) == ["Manual testing"]
