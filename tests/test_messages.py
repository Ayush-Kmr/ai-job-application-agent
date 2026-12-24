from agent.messages import job_name, outreach
from agent.skills import invented_tech

from .conftest import FakeLLM, job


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


def test_naming_an_unverified_skill_is_not_claiming_it(template, profile):
    profile["unverified_skills"] = ["Manual testing"]
    base = template.replace("Wrote SQL checks", "Cut manual\ntesting effort with SQL checks")
    assert invented_tech("Reduced manual testing", base, profile) == []
    assert invented_tech("manual testing", base, profile, keyword=True) == ["Manual testing"]
    assert invented_tech("I use Docker", base, profile) == ["Docker"]
