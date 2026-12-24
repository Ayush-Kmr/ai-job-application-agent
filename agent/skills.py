"""Technologies: which ones a job names, and which ones the candidate has never confirmed."""
from __future__ import annotations

import re

# A term counts as invented when it is absent from both the resume and the verified profile.
TECH_TERMS = (
    "Java", "Python", "JavaScript", "TypeScript", "Golang", "Rust", "C\\+\\+", "C#", "Kotlin", "Swift", "Scala",
    "Ruby", "PHP", "SQL", "NoSQL", "MongoDB", "PostgreSQL", "MySQL", "Redis", "Kafka", "Spark", "Hadoop", "Airflow",
    "Docker", "Kubernetes", "Terraform", "Ansible", "AWS", "Azure", "GCP", "Jenkins", "GitHub Actions", "GitLab CI",
    "Selenium", "Playwright", "Cypress", "Appium", "TestNG", "JUnit", "PyTest", "Cucumber", "REST Assured", "Postman",
    "JMeter", "LoadRunner", "Karate", "Spring Boot", "Spring", "Hibernate", "Django", "Flask", "FastAPI", "Node.js",
    "React", "Angular", "Vue", "Next.js", "GraphQL", "gRPC", "Microservices", "LangChain", "LlamaIndex", "RAG",
    "Vector DB", "Pinecone", "TensorFlow", "PyTorch", "Scikit-learn", "Pandas", "NumPy", "Tableau", "Power BI",
    "Snowflake", "Databricks", "dbt", "SAP ABAP", "ABAP", "SAP BTP", "Fiori", "UI5", "S/4HANA", "HANA", "Salesforce",
    "ServiceNow", "Linux", "Bash", "Git", "JIRA", "Agile", "Scrum", "CI/CD", "OpenAI", "LLM", "MLOps",
)


def _has_term(term: str, text: str) -> bool:
    return re.search(rf"(?<![\w]){term}(?![\w])", text, re.I) is not None


def invented_tech(text: str, template: str, profile: dict, keyword: bool = False) -> list[str]:
    """Technologies and skills in `text` that the candidate has not confirmed anywhere.

    An unverified skill may be named as often as in the template ("cut manual testing effort by 40%" is no claim to have
    done manual testing), and never when `text` is a keyword that is about to be claimed."""
    t_body = template.split("\\begin{document}", 1)[-1]
    verified = " | ".join([*(profile.get("verified_skills") or []), *(profile.get("experience_bank") or [])])
    found = [t.replace("\\", "") for t in TECH_TERMS
             if _has_term(t, text) and not _has_term(t, t_body) and not _has_term(t, verified)]

    def count(skill: str, where: str) -> int:
        return len(re.findall(rf"(?<!\w){re.escape(skill)}(?!\w)", re.sub(r"\s+", " ", where), re.I))

    found += [s for s in profile.get("unverified_skills") or [] if count(s, text) > (0 if keyword else count(s, t_body))]
    return sorted(set(found))


_YEARS = re.compile(r"\b(?:[3-9]|1\d)\s*(?:\+|-|\u2013|to)?\s*\d*\s*\+?\s*years", re.I)


def tool_overlap(jd: str, facts: str) -> float:
    """Cheap first guess, without AI: the share of the technologies a description names that the candidate has."""
    named = [t for t in TECH_TERMS if _has_term(t, jd)]
    if len(named) < 2:
        return 0.0
    have = sum(_has_term(t, facts) for t in named)
    return max(0.0, have / (len(named) + 2) + 0.03 * have - (0.35 if _YEARS.search(jd) else 0))
