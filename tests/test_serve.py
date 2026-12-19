import http.client
import json
import sys
import threading
from http.server import ThreadingHTTPServer

import pytest

from agent.run import is_running, single_run
from agent.serve import Helper, make_handler

PAGE = "https://page.example"


@pytest.fixture
def helper(tmp_path):
    out = tmp_path / "out"
    h = Helper(out, [sys.executable, "-c", "import time; time.sleep(30)"], tmp_path / "log.txt")
    (out / "r.pdf").write_bytes(b"%PDF")
    (tmp_path / "secret.txt").write_text("secret")
    h.tracker.record("To_Apply", {"Job_ID": "1", "Company": "Acme", "Resume_PDF": str(out / "r.pdf"),
                                  "Report": str(tmp_path / "secret.txt")})  # a path outside the folder
    h.tracker.record("Rejected", {"Job_ID": "2", "Company": "Nope", "Notes": "5+ years"})
    yield h
    if h.proc:
        h.proc.kill()
        h.proc.wait()


@pytest.fixture
def call(helper):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(helper, frozenset({PAGE})))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def request(method, path, origin=PAGE, host=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{port}", **({"Origin": origin} if origin else {})}
        c.request(method, path, headers=headers)
        r = c.getresponse()
        return r.status, r.read(), dict(r.getheaders())

    yield request
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("who", [{"origin": "https://evil.example"}, {"origin": None}, {"origin": "null"},
                                 {"host": "evil.example:8799"}])
@pytest.mark.parametrize("method,path", [("GET", "/state"), ("GET", "/file?job=1&kind=pdf"), ("POST", "/run"), ("OPTIONS", "/run")])
def test_other_sites_get_nothing(call, helper, who, method, path):
    status, body, headers = call(method, path, **who)
    assert status == 403 and b"Acme" not in body and "Access-Control-Allow-Origin" not in headers
    assert helper.proc is None


def test_state_lists_jobs_without_file_paths(call, tmp_path):
    status, body, headers = call("GET", "/state")
    data = json.loads(body)
    assert status == 200 and headers["Access-Control-Allow-Origin"] == PAGE and not data["running"]
    assert data["jobs"][0]["Company"] == "Acme" and data["jobs"][0]["files"] == ["pdf"]
    assert data["rejected"][0]["Notes"] == "5+ years" and str(tmp_path) not in body.decode()


def test_files_only_from_the_output_folder(call):
    assert call("GET", "/file?job=1&kind=pdf")[:2] == (200, b"%PDF")
    for path in ("/file?job=1&kind=report", "/file?job=9&kind=pdf", "/file?job=1&kind=../x", "/file", "/../secret.txt"):
        assert call("GET", path)[0] == 404


def test_run_starts_once(call):
    assert call("POST", "/run")[0] == 202
    assert json.loads(call("GET", "/state")[1])["running"] is True
    assert call("POST", "/run")[0] == 409


def test_run_lock(tmp_path):
    with single_run(tmp_path) as first:
        assert first and is_running(tmp_path)
    assert not is_running(tmp_path)
