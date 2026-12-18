"""Thin OpenAI wrapper: one JSON-object chat call with retries."""
from __future__ import annotations

import json
import os
import time
from typing import Protocol


class LLM(Protocol):
    def json(self, system: str, user: str) -> dict: ...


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
