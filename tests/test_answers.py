from agent.answers import Answerer, pick_option


def test_standard_fields(profile):
    a = Answerer(profile)
    assert a.answer("First Name *").value == "Jane"
    assert a.answer("Last name").value == "Doe"
    assert a.answer("Email").value == profile["email"]
    assert a.answer("Phone *").value == profile["phone"]
    assert a.answer("LinkedIn Profile").value == profile["linkedin"]
    assert a.answer("Current Company").value == "Example Corp"
    assert a.answer("What is your notice period?").value == "30 days"
    assert a.answer("Expected CTC").value == "9 LPA"
    assert a.answer("Total experience").value == "1.5"


def test_skill_specific_years_not_answered_with_total(profile):
    assert Answerer(profile).answer("How many years of experience do you have with Kubernetes?") is None


def test_sponsorship_depends_on_country(profile):
    assert Answerer(profile, job_country_india=True).answer("Will you require visa sponsorship?").value == "No"
    assert Answerer(profile, job_country_india=False).answer("Will you require visa sponsorship?").value == "Yes"
    assert Answerer(profile).answer("Are you legally authorized to work in India?").value == "Yes"


def test_eeo_declines_and_legal_left_for_human(profile):
    a = Answerer(profile)
    assert a.answer("Gender", "select", ["Male", "Female", "Decline to self-identify"]).value == "Decline to self-identify"
    assert a.answer("Gender", "select", ["Male", "Female"]) is None
    assert a.answer("I agree to the privacy policy", "checkbox") is None
    assert Answerer({**profile, "auto_accept_privacy_consent": True}).answer(
        "I agree to the privacy policy", "checkbox").value is True


def test_custom_answers_win(profile):
    assert Answerer(profile).answer("Are you willing to work from the office 3 days a week?").value == "Yes"


def test_pick_option():
    assert pick_option("Yes", ["Select...", "Yes, I am", "No"]) == "Yes, I am"
    assert pick_option("30 days", ["Immediate", "30 days", "60 days"]) == "30 days"
    assert pick_option("Bengaluru", ["Pune", "Hyderabad"]) is None
