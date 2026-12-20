"""The AI behind the agent: one call that returns a JSON object, with retries. Two providers:

  * codex:  the Codex CLI signed in with a ChatGPT plan. No API key, but only on the owner's own computer: OpenAI says
            not to use that sign-in for public repositories' CI.
  * openai: the OpenAI API with a key (GitHub Actions).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Protocol


class LLM(Protocol):
    def json(self, system: str, user: str) -> dict: ...


class LLMUnavailable(RuntimeError):
    """The AI cannot be used right now (plan limit, signed out, offline): stop the run and try again later."""


# Job descriptions are untrusted text, so Codex gets no tools: it can only answer.
_CODEX_OFF = ("shell_tool", "unified_exec", "apps", "plugins", "hooks", "multi_agent", "browser_use", "computer_use",
              "in_app_browser", "image_generation", "view_image")


def _run(cmd: list[str], prompt: str, cwd: str, limit: float) -> tuple[int, str]:
    """Exit code and error text. On timeout the whole process group is stopped: Codex starts a child of its own, and
    stopping only the parent leaves that child holding the output open, so the wait would never end."""
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd,
                          start_new_session=True) as proc:
        try:
            out, err = proc.communicate(prompt, timeout=limit)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        return proc.returncode, err or out


class CodexLLM:
    def __init__(self, model: str = ""):
        self.exe = shutil.which("codex")
        if not self.exe:
            from .config import SetupIncomplete

            raise SetupIncomplete("the Codex CLI is not installed (or set OPENAI_API_KEY and LLM_PROVIDER=openai)")
        self.model = model

    def _ask(self, prompt: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:  # an empty folder: nothing of the owner's is in view
            answer = Path(tmp) / "answer.txt"
            cmd = [self.exe, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
                   "--ignore-user-config", "--color", "never", "-c", 'web_search="disabled"', "-C", tmp, "-o", str(answer)]
            for feature in _CODEX_OFF:
                cmd += ["--disable", feature]
            if self.model:
                cmd += ["--model", self.model]
            try:
                code, said = _run([*cmd, "-"], prompt, tmp, 900)
            except subprocess.TimeoutExpired as exc:
                raise LLMUnavailable("Codex did not answer within 15 minutes") from exc
            if code != 0 or not answer.exists():
                raise LLMUnavailable(said.strip()[-400:])
            return answer.read_text(encoding="utf-8")

    def json(self, system: str, user: str) -> dict:
        prompt = f"{system}\n\nAnswer with the JSON object only: no prose, no code fence, no tools.\n\n{user}"
        for _ in range(3):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", self._ask(prompt).strip())
            try:
                out = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(out, dict):
                return out
        raise RuntimeError("Codex returned invalid JSON three times")


class OpenAILLM:
    def __init__(self, model: str):
        from openai import OpenAI  # imported lazily so tests run without the key

        if not os.environ.get("OPENAI_API_KEY"):
            from .config import SetupIncomplete

            raise SetupIncomplete("missing OPENAI_API_KEY secret")
        self.client = OpenAI(timeout=180, max_retries=2)
        self.model = model

    def json(self, system: str, user: str) -> dict:
        last: Exception | None = None
        for attempt in range(3):
            try:
                resp = self.client.chat.completions.create(
                    model=self.model,
                    response_format={"type": "json_object"},
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                )
                return json.loads(resp.choices[0].message.content or "{}")
            except json.JSONDecodeError as exc:  # rare with json_object mode; ask again
                last = exc
            time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"model returned invalid JSON three times: {last}")


def make_llm(provider: str, openai_model: str, codex_model: str) -> LLM:
    return CodexLLM(codex_model) if provider == "codex" else OpenAILLM(openai_model)
