"""``carrot init``: write the GitHub Actions workflow (and optionally .carrot.json)."""
from __future__ import annotations

import json
import os

WORKFLOW_PATH = os.path.join(".github", "workflows", "carrot.yml")

PROVIDERS = {
    "anthropic": ("ANTHROPIC_API_KEY", "claude-sonnet-4-5"),
    "openai": ("OPENAI_API_KEY", "gpt-4o"),
    "gemini": ("GEMINI_API_KEY", "gemini-3.5-flash-lite"),
    "groq": ("GROQ_API_KEY", ""),
    "openrouter": ("OPENROUTER_API_KEY", ""),
}

HEADER = """name: carrot
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
permissions:
  pull-requests: write
  contents: read
jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: mdayan8/carrot@v0.3.0
        with:
"""


def render_workflow(provider: str) -> str:
    env_name, _ = PROVIDERS[provider]
    if provider == "anthropic":
        body = f"          anthropic-api-key: ${{{{ secrets.{env_name} }}}}\n"
    elif provider == "openai":
        body = f"          openai-api-key: ${{{{ secrets.{env_name} }}}}\n"
    else:
        body = (f"          provider: {provider}\n"
                f"          api-key: ${{{{ secrets.{env_name} }}}}\n"
                f"          api-key-env: {env_name}\n")
    return HEADER + body


def run_init(root: str, provider: str, model: str, force: bool) -> tuple[int, list[str]]:
    """Write files under ``root``. Returns (exit code, messages). Never overwrites without force."""
    if provider not in PROVIDERS:
        return 2, [f"unknown provider '{provider}' (choose from {', '.join(PROVIDERS)})"]
    msgs: list[str] = []
    path = os.path.join(root, WORKFLOW_PATH)
    if os.path.exists(path) and not force:
        return 1, [f"{WORKFLOW_PATH} already exists (use --force to overwrite)"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(render_workflow(provider))
    msgs.append(f"wrote {WORKFLOW_PATH}")
    default_model = PROVIDERS[provider][1]
    chosen = model or default_model
    cfg_path = os.path.join(root, ".carrot.json")
    if chosen and chosen != "claude-sonnet-4-5" and not os.path.exists(cfg_path):
        with open(cfg_path, "w", encoding="utf-8") as fh:
            json.dump({"provider": provider, "model": chosen}, fh, indent=2)
            fh.write("\n")
        msgs.append("wrote .carrot.json")
    elif provider != "anthropic" and not os.path.exists(cfg_path):
        msgs.append(f"set CARROT_MODEL or add .carrot.json with a model for {provider}")
    env_name = PROVIDERS[provider][0]
    msgs.append(f"next: add a repository secret named {env_name} (Settings > Secrets and variables > Actions)")
    return 0, msgs
