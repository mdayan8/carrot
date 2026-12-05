"""Carrot configuration: ``.carrot.json`` plus ``CARROT_*`` environment overrides.

No YAML dependency: config is JSON so the tool runs on the standard library.
Every key can also be set as ``CARROT_<UPPER_SNAKE>``, which is how the GitHub
Action passes its inputs. Bad values fail fast with a message that names the key.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

SEVERITIES = ("blocker", "major", "minor", "nit")

DEFAULTS: dict = {
    "provider": "anthropic",   # anthropic | openai | gemini | groq | openrouter | ollama | openai-compatible
    "model": "claude-sonnet-4-5",
    "base_url": "",            # only for openai-compatible, or to override a preset
    "api_key_env": "",         # name of the env var holding the key, to override a preset
    "severity_threshold": "minor",
    "max_comments": 20,
    "max_files": 30,
    "max_patch_lines_per_file": 400,
    "max_prompt_chars": 120_000,
    "ignore_paths": ["*.lock", "*.min.js", "*.min.css", "dist/*", "build/*",
                     "node_modules/*", "vendor/*", "*.snap", "*.map", "package-lock.json"],
    "tone": "direct and helpful, like a senior engineer on the team",
    "extra_instructions": "",
    "suggestions": True,       # allow one-line GitHub "suggested change" blocks
    "redact_secrets": True,    # scrub well-known token shapes from the diff before it leaves your machine
}


class ConfigError(ValueError):
    """Raised for an unusable configuration value."""


@dataclass
class Config:
    values: dict = field(default_factory=lambda: dict(DEFAULTS))

    def __getattr__(self, name: str):
        try:
            return self.__dict__["values"][name]
        except KeyError:
            raise AttributeError(name) from None

    def severity_rank(self, severity: str) -> int:
        return SEVERITIES.index(severity) if severity in SEVERITIES else len(SEVERITIES)

    def severity_allowed(self, severity: str) -> bool:
        return self.severity_rank(severity) <= self.severity_rank(self.values["severity_threshold"])


def _coerce(key: str, raw, default):
    try:
        if isinstance(default, bool):
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            if text in ("1", "true", "yes", "on"):
                return True
            if text in ("0", "false", "no", "off", ""):
                return False
            raise ValueError(text)
        if isinstance(default, int):
            if isinstance(raw, bool):
                raise ValueError(raw)
            return int(raw)
        if isinstance(default, list):
            if isinstance(raw, list):
                return [str(p) for p in raw]
            return [p.strip() for p in str(raw).split(",") if p.strip()]
        return str(raw)
    except (TypeError, ValueError):
        raise ConfigError(f"invalid value for '{key}': {raw!r}") from None


def _validate(values: dict) -> None:
    if values["severity_threshold"] not in SEVERITIES:
        raise ConfigError(f"severity_threshold must be one of {', '.join(SEVERITIES)}, "
                          f"got {values['severity_threshold']!r}")
    for key in ("max_comments", "max_files", "max_patch_lines_per_file", "max_prompt_chars"):
        if values[key] < 1:
            raise ConfigError(f"'{key}' must be at least 1")


def load_config(repo_root: str = ".", environ: dict | None = None) -> Config:
    values = dict(DEFAULTS)
    path = os.path.join(repo_root, ".carrot.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                user_cfg = json.load(fh)
        except json.JSONDecodeError as e:
            raise ConfigError(f"{path} is not valid JSON: {e}") from None
        if not isinstance(user_cfg, dict):
            raise ConfigError(f"{path} must contain a JSON object")
        for key, raw in user_cfg.items():
            if key in DEFAULTS:        # unknown keys are ignored so newer files load on older versions
                values[key] = _coerce(key, raw, DEFAULTS[key])
    env = environ if environ is not None else os.environ
    for key, default in DEFAULTS.items():
        env_key = f"CARROT_{key.upper()}"
        if env.get(env_key, "") != "":
            values[key] = _coerce(key, env[env_key], default)
    _validate(values)
    return Config(values=values)
