from agent.tracker import COLUMNS, LocalTracker, _ID_COL, _URL_COL


def test_handled_jobs_are_remembered(tmp_path):
    t = LocalTracker(tmp_path)
    t.record("To_Apply", {"Job_ID": "1", "Job_Link": "https://a"})
    t.record("Rejected", {"Job_ID": "2", "Job_Link": "https://b"})
    assert t.seen() == ({"1", "2"}, {"https://a", "https://b"})


def test_sheet_column_letters():
    assert len(COLUMNS) <= 26
    assert COLUMNS[ord(_ID_COL) - 65] == "Job_ID" and COLUMNS[ord(_URL_COL) - 65] == "Job_Link"
