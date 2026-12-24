"""Local helper for the JobRadar page: start a run and read the results, from the owner's own computer only.

    uv run --env-file private/local.env python -m agent.serve

JobRadar is a public site, so the results are never uploaded to it. The page, open in the owner's browser, asks this
helper instead. It listens on 127.0.0.1 and answers only requests that carry the Origin of an allowed page. Browsers
set Origin themselves, so another website can neither read the results nor start a run; the Host check stops a site
that points its own domain at 127.0.0.1.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .config import ROOT, load_settings
from .run import is_running
from .tracker import LocalTracker

PORT = 8799
ORIGINS = frozenset(os.environ.get("ALLOWED_ORIGINS", "https://ayush-kmr.github.io").split(","))
# pdf and tex: only jobs from before 2026-12-24 have them, the agent no longer writes resumes
FILES = {"pdf": ("Resume_PDF", "application/pdf"), "tex": ("Resume_LaTeX", "text/plain; charset=utf-8"),
         "report": ("Report", "text/plain; charset=utf-8")}


class Helper:
    def __init__(self, out_dir: Path, command: list[str], log: Path):
        self.out_dir, self.command, self.log = out_dir, command, log
        self.tracker = LocalTracker(out_dir)
        self.proc: subprocess.Popen | None = None
        self.start_lock = threading.Lock()

    def running(self) -> bool:
        return (self.proc is not None and self.proc.poll() is None) or is_running(self.out_dir)

    def start(self) -> bool:
        with self.start_lock:
            if self.running():
                return False
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with self.log.open("a") as fh:
                self.proc = subprocess.Popen(self.command, stdout=fh, stderr=fh, stdin=subprocess.DEVNULL)
            return True

    def _file(self, row: dict, kind: str) -> Path | None:
        path = Path(row.get(FILES[kind][0]) or "/nonexistent").resolve()
        return path if path.is_file() and path.is_relative_to(self.out_dir.resolve()) else None

    def state(self) -> dict:
        try:
            last = json.loads((self.out_dir / "last_run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = None
        hidden = {c for c, _ in FILES.values()}
        jobs = [{**{k: v for k, v in r.items() if k not in hidden}, "files": [k for k in FILES if self._file(r, k)]}
                for r in reversed(self.tracker._rows("To_Apply"))]
        rejected = [{k: r[k] for k in ("Company", "Title", "Job_Link", "Notes", "Added_At")}
                    for r in reversed(self.tracker._rows("Rejected"))]
        return {"running": self.running(), "last_run": last, "jobs": jobs, "rejected": rejected[:50]}

    def file(self, job_id: str, kind: str) -> tuple[Path, str] | None:
        if kind not in FILES:
            return None
        for row in self.tracker._rows("To_Apply"):
            if row["Job_ID"] == job_id and (path := self._file(row, kind)):
                return path, FILES[kind][1]
        return None


def make_handler(helper: Helper, origins: frozenset[str] = ORIGINS):
    class Handler(BaseHTTPRequestHandler):
        def _allowed(self) -> bool:
            port = self.server.server_address[1]
            return (self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}
                    and self.headers.get("Origin") in origins)

        def _send(self, code: int, body: bytes = b"", ctype: str = "application/json") -> None:
            self.send_response(code)
            if self._allowed():
                self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                self.send_header("Access-Control-Allow-Methods", "GET, POST")
                self.send_header("Access-Control-Allow-Private-Network", "true")  # Chrome: public page -> this computer
            self.send_header("Vary", "Origin")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict) -> None:
            self._send(code, json.dumps(data).encode())

        def do_OPTIONS(self) -> None:
            self._send(204 if self._allowed() else 403)

        def do_GET(self) -> None:
            if not self._allowed():
                return self._json(403, {"error": "not allowed"})
            url = urlsplit(self.path)
            if url.path == "/state":
                return self._json(200, helper.state())
            if url.path == "/file":
                q = parse_qs(url.query)
                found = helper.file(q.get("job", [""])[0], q.get("kind", [""])[0])
                if found:
                    return self._send(200, found[0].read_bytes(), found[1])
            return self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if not self._allowed():
                return self._json(403, {"error": "not allowed"})
            if urlsplit(self.path).path != "/run":
                return self._json(404, {"error": "not found"})
            started = helper.start()
            return self._json(202 if started else 409, {"started": started})

        def log_message(self, *args) -> None:  # job IDs need no log of their own
            pass

    return Handler


def main() -> None:
    helper = Helper(load_settings().out_dir, ["/bin/zsh", str(ROOT / "scripts" / "run_daily.sh")],
                    Path.home() / "Library/Logs/job-agent.log")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(helper))
    print(f"job agent helper on http://127.0.0.1:{PORT}, for {', '.join(sorted(ORIGINS))}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
