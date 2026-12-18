"""Answers to application-form questions, from the candidate's private profile only.

Order: the profile's own "answers" rules (regex -> answer) first, then built-in rules for standard fields.
Anything unanswered that is required sends the job to the manual sheet with the question text, so the answers
bank can be extended. Legal declarations and consent boxes are left to a human unless the profile opts in.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

LEGAL = re.compile(r"\b(i (hereby )?(certify|declare|confirm|acknowledge|agree|consent)|signature|sign here|"
                   r"terms|privacy (policy|notice)|data (processing|protection)|gdpr|background check)\b", re.I)
EEO = re.compile(r"\b(gender|sex|race|ethnic|veteran|disabilit|hispanic|latino|sexual orientation|pronoun)\b", re.I)
DECLINE = re.compile(r"decline|prefer not|don.?t wish|do not wish|not to (say|disclose|answer)|rather not", re.I)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*:?]+\s*$", "", (text or "").strip())).strip().lower()


@dataclass
class Answer:
    value: str | bool
    source: str  # "profile", "builtin", "eeo-decline", "consent"


class Answerer:
    def __init__(self, profile: dict, job_country_india: bool = True, cover_letter: str = ""):
        self.p = profile
        self.india = job_country_india
        self.cover_letter = cover_letter
        self.custom = [(re.compile(r["match"], re.I), r["answer"]) for r in profile.get("answers", [])
                       if r.get("match") and r.get("answer") is not None]

    def _yes_no(self, value: bool) -> str:
        return "Yes" if value else "No"

    def _builtin(self, q: str) -> str | None:
        p = self.p
        full = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        rules: list[tuple[str, object]] = [
            (r"^(legal )?first name|^given name|preferred (first )?name", p.get("preferred_name") or p.get("first_name")),
            (r"^(legal )?last name|^surname|^family name", p.get("last_name")),
            (r"^(full |your )?name$|^full legal name", full),
            (r"e-?mail", p.get("email")),
            (r"phone|mobile|contact number", p.get("phone")),
            (r"linkedin", p.get("linkedin")),
            (r"github", p.get("github")),
            (r"portfolio|personal (web)?site|^website", p.get("portfolio") or p.get("linkedin")),
            (r"current (company|employer|organi[sz]ation)|^company$|most recent (company|employer)", p.get("current_company")),
            (r"current (job )?(title|designation|role|position)", p.get("designation")),
            (r"(current |your )?(location|city)( of residence)?$|where are you (currently )?(based|located)", p.get("location")),
            # total experience only; "years of experience with Kubernetes" is a skill question and stays unanswered
            (r"^(total )?(years of )?(professional |work |overall )?experience( \(?in years\)?| \(years\))?$|"
             r"^how many years of (professional |work |total |overall )?experience( do you have)?$", p.get("years_experience")),
            (r"notice period|how soon can you (join|start)|earliest (start|joining)", p.get("notice_period_text")),
            (r"current (ctc|salary|compensation)|current annual", p.get("current_ctc_text")),
            (r"expected (ctc|salary|compensation)|salary expectation|desired (salary|compensation)", p.get("expected_ctc_text")),
            (r"how did you (hear|find|learn)|source of (application|referral)|where did you (hear|find)", p.get("source_answer", "Job board")),
            (r"willing to relocate|open to relocat", self._yes_no(bool(p.get("willing_to_relocate", True)))),
            (r"university|college|school|institution", p.get("university")),
            (r"degree|qualification", p.get("degree")),
            (r"graduat.*year|year of graduation|passing year", p.get("graduation_year")),
        ]
        if re.search(r"(require|need).{0,40}(sponsor|visa)", q):
            return self._yes_no(False if self.india else bool(p.get("needs_sponsorship_abroad", True)))
        if re.search(r"(legally )?(authori[sz]ed|eligible|right) to work", q):
            return self._yes_no(True if self.india else bool(p.get("authorized_abroad", False)))
        if re.search(r"cover letter", q) and self.cover_letter:
            return self.cover_letter
        for pattern, value in rules:
            if value not in (None, "") and re.search(pattern, q):
                return str(value)
        return None

    def answer(self, label: str, kind: str = "text", options: list[str] | None = None) -> Answer | None:
        q = norm(label)
        if not q:
            return None
        for rx, value in self.custom:
            if rx.search(q):
                return Answer(value, "profile")
        if EEO.search(q):
            if options:
                choice = next((o for o in options if DECLINE.search(o)), None)
                return Answer(choice, "eeo-decline") if choice else None
            return None
        if LEGAL.search(q) or kind == "checkbox":
            return Answer(True, "consent") if self.p.get("auto_accept_privacy_consent") and LEGAL.search(q) else None
        value = self._builtin(q)
        return Answer(value, "builtin") if value not in (None, "") else None


def pick_option(value: str, options: list[str]) -> str | None:
    """Best option for an answer: exact, then yes/no, then prefix/contains match."""
    if not options:
        return None
    v = norm(str(value))
    clean = [(o, norm(o)) for o in options if norm(o) and not norm(o).startswith(("select", "please select", "--"))]
    for o, n in clean:
        if n == v:
            return o
    if v in {"yes", "no"}:
        for o, n in clean:
            if n.split()[0].strip(",.") == v:
                return o
    for o, n in clean:
        if n.startswith(v) or v.startswith(n):
            return o
    for o, n in clean:
        if v in n:
            return o
    return None
