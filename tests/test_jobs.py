from agent.jobs import detect_ats, normalize_url, select_jobs

from .conftest import NOW, iso


def raw(id, score=80, hours=10, region="india", url=None, sap=False, source="Greenhouse", **kw):
    return {"id": id, "title": f"SDET {id}", "company": {"name": "Acme"}, "locations": ["Bengaluru"],
            "posted_at": iso(hours), "region": region, "status": "active", "sources": [source],
            "apply_url": url or f"https://job-boards.greenhouse.io/acme/jobs/{id}",
            "cand": {"score": score, "tier": "high", "sap": sap, "why": [], "gaps": []}, **kw}


def pick(snapshot, **kw):
    args = dict(candidate_key="cand", min_score=75, max_age_hours=72, regions=("india", "remote_global"),
                seen_ids=set(), now=NOW)
    return select_jobs(snapshot, **{**args, **kw})


def test_filters_score_age_region_seen_and_undated():
    snap = [raw("1"), raw("2", score=70), raw("3", hours=80), raw("4", region="global"), raw("5"),
            {**raw("6"), "posted_at": None}, {k: v for k, v in raw("7").items() if k != "cand"}]
    assert [j.id for j in pick(snap, seen_ids={"5"})] == ["1"]


def test_dedupes_same_apply_url_and_seen_urls():
    a = raw("1", url="https://jobs.lever.co/acme/aaaaaaaa-0000-0000-0000-000000000000/apply?src=x")
    b = raw("2", url="https://jobs.lever.co/acme/aaaaaaaa-0000-0000-0000-000000000000")
    assert len(pick([a, b])) == 1
    assert pick([b], seen_urls={normalize_url(a["apply_url"])}) == []


def test_sort_sap_first_then_score_then_newest():
    snap = [raw("1", score=90), raw("2", score=76, sap=True), raw("3", score=90, hours=1)]
    assert [j.id for j in pick(snap)] == ["2", "3", "1"]


def test_detect_ats():
    assert detect_ats("Himalayas", "https://jobs.lever.co/x/y") == "lever"
    assert detect_ats("Greenhouse", "https://boards.eu.greenhouse.io/nice/jobs/1") == "greenhouse"
    assert detect_ats("Greenhouse", "https://careers.acme.com/jobs?gh_jid=12") == "greenhouse_custom"
    assert detect_ats("SmartRecruiters", "https://jobs.smartrecruiters.com/A/1") == "smartrecruiters"
    assert detect_ats("Himalayas", "https://himalayas.app/companies/a/jobs/b") == "other"


def test_excluded_locations_drop_only_jobs_with_no_other_place():
    snap = [{**raw(str(n)), "locations": places} for n, places in enumerate(
        (["Delhi NCR"], ["Noida", "Delhi NCR"], ["Noida", "Pune"], ["Delhi NCR", "Remote India"], ["Bengaluru"], []))]
    assert sorted(j.id for j in pick(snap, excluded_locations=["Delhi", "Noida"])) == ["2", "3", "4", "5"]
    assert len(pick(snap)) == 6


def test_junior_titles_are_taken_without_a_fit_score():
    def plain(id, title, years=None):
        return {**{k: v for k, v in raw(id).items() if k != "cand"}, "title": title, "experience": {"min": years}}
    snap = [plain("1", "Associate SDE", 0), plain("2", "QA Engineer"), plain("3", "Senior QA Engineer"),
            plain("4", "Python Developer", 4), plain("5", "Nurse"), plain("6", "International Sales Developer"),
            plain("7", "SAP Technical Consultant", 1), plain("8", "SAP ABAP Consultant", 5)]
    assert sorted(j.id for j in pick(snap, max_years=2)) == ["1", "2", "7"]
    assert pick(snap) == []
