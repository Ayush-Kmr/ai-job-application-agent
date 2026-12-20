import subprocess
import time
from pathlib import Path

import pytest

from agent.llm import CodexLLM, LLMUnavailable, _run


def fake_codex(monkeypatch, answers, code=0):
    calls, answers = [], iter(answers)

    def run(cmd, prompt, cwd, limit):
        calls.append((cmd, prompt))
        if code == 0:
            Path(cmd[cmd.index("-o") + 1]).write_text(next(answers))
        return code, "usage limit reached"

    monkeypatch.setattr("agent.llm.shutil.which", lambda name: "/bin/codex")
    monkeypatch.setattr("agent.llm._run", run)
    return calls


def test_reads_json_and_retries_bad_answers(monkeypatch):
    calls = fake_codex(monkeypatch, ["sorry", '```json\n{"a": 1}\n```'])
    assert CodexLLM().json("rules", "job text") == {"a": 1} and len(calls) == 2


def test_runs_without_tools_and_prompt_is_not_an_argument(monkeypatch):
    calls = fake_codex(monkeypatch, ["{}"])
    CodexLLM().json("rules", "--dangerous job text")
    cmd, prompt = calls[0]
    assert cmd[cmd.index("--sandbox") + 1] == "read-only" and "shell_tool" in cmd and "--ignore-user-config" in cmd
    assert "job text" not in " ".join(cmd) and "job text" in prompt


def test_plan_limit_is_reported(monkeypatch):
    fake_codex(monkeypatch, [], code=1)
    with pytest.raises(LLMUnavailable, match="usage limit"):
        CodexLLM().json("rules", "x")


def test_timeout_stops_a_stuck_child_too(tmp_path):
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        _run(["/bin/sh", "-c", "sleep 30 & wait"], "", str(tmp_path), 0.5)
    assert time.monotonic() - start < 10
