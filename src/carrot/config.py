"""Carrot configuration: .carrot.json plus environment overrides.

No YAML dependency: config is JSON so the tool runs on stdlib alone.
Every key can also be set via CARROT_<UPPER_SNAKE> environment variables,
which is how the GitHub Action passes inputs.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

DEFAULTS = {
    "model": "claude-sonnet-4-5",
    "provider": "anthropic",  # anthropic | openai
    "severity_threshold": "minor",  # blocker | major | minor | nit
    "max_comments": 20,
    "max_files": 30,
    "max_patch_lines_per_file": 400,
    "ignore_paths": ["*.lock", "*.min.js", "dist/*", "node_modules/*", "*.snap"],
    "tone": "direct and helpful, like a senior engineer on the team",
    "extra_instructions": "",
}

SEVERITY_ORDER = ["blocker", "major", "minor", "nit"]


@dataclass
class Config:
    values: dict = field(default_factory=lambda: dict(DEFAULTS))

    def __getattr__(self, name):
        try:
            return self.values[name]
        except KeyError:
            raise AttributeError(name)

    def severity_allowed(self, severity: str) -> bool:
        threshold = SEVERITY_ORDER.index(self.values["severity_threshold"])
        try:
            return SEVERITY_ORDER.index(severity) <= threshold
        except ValueError:
            return False


def load_config(repo_root: str = ".", environ: dict | None = None) -> Config:
    values = dict(DEFAULTS)
    path = os.path.join(repo_root, ".carrot.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            user_cfg = json.load(fh)
        values.update({k: v for k, v in user_cfg.items() if k in DEFAULTS})
    env = environ if environ is not None else os.environ
    for key in DEFAULTS:
        env_key = f"CARROT_{key.upper()}"
        if env_key in env:
            raw = env[env_key]
            if isinstance(DEFAULTS[key], int):
                values[key] = int(raw)
            elif isinstance(DEFAULTS[key], list):
                values[key] = [p.strip() for p in raw.split(",") if p.strip()]
            else:
                values[key] = raw
    return Config(values=values)
