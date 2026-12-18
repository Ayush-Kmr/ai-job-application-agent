from agent.tracker import LocalTracker, now_ist


def test_local_tracker_seen_and_count(tmp_path):
    t = LocalTracker(tmp_path)
    t.record("Applied", {"Job_ID": "1", "Logged_At": now_ist(), "Apply_URL": "https://a"})
    t.record("Rejected", {"Job_ID": "2", "Logged_At": "2020-01-01 10:00 IST", "Apply_URL": "https://b"})
    assert t.seen() == ({"1", "2"}, {"https://a", "https://b"})
    assert t.count_today("Applied") == 1 and t.count_today("Rejected") == 0
