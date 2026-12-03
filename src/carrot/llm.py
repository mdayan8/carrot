"""LLM backends: Anthropic and OpenAI, bring-your-own-key, stdlib only."""
from __future__ import annotations

import os

from .http import request

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"

REVIEW_SYSTEM = """You are Carrot, a senior-engineer code reviewer inside a pull request.
Review ONLY the changed lines in the diff. Find real defects and risks, not style noise.
Rank every finding by severity:
- blocker: will break production, corrupt data, or is a security hole
- major: likely bug, broken edge case, missing error handling on a failure path
- minor: maintainability or clarity problem worth fixing
- nit: trivial polish (use sparingly)
Be {tone}.
Return ONLY a JSON array, no prose, no fences:
[{{"file": "<path>", "line": <new-file line number of an ADDED line>, "severity": "blocker|major|minor|nit", "title": "<5-10 words>", "comment": "<what and why, 1-3 sentences>"}}]
If the diff is clean, return [].
Never comment on lines that are not in the diff. Never invent files.{extra}"""


def complete(provider: str, model: str, prompt: str, tone: str,
             extra_instructions: str = "", environ: dict | None = None) -> str:
    env = environ if environ is not None else os.environ
    system = REVIEW_SYSTEM.format(tone=tone, extra=("\n" + extra_instructions) if extra_instructions else "")
    if provider == "anthropic":
        key = env.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        resp = request("POST", ANTHROPIC_URL, {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }, {
            "model": model,
            "max_tokens": 4096,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        })
        return "".join(b.get("text", "") for b in resp.get("content", []))
    if provider == "openai":
        key = env.get("OPENAI_API_KEY", "")
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        resp = request("POST", OPENAI_URL, {
            "Authorization": f"Bearer {key}",
        }, {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        })
        return resp["choices"][0]["message"]["content"]
    raise RuntimeError(f"unknown provider: {provider}")
