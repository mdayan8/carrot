"""Scrub likely secrets from the diff before it is sent to a model provider.

Replacement happens inside a line and never adds or removes lines, so finding
line numbers stay correct. This is a best-effort filter for well-known token
shapes, not a guarantee. Disable it with ``"redact_secrets": false``.
"""
from __future__ import annotations

import re

PLACEHOLDER = "[REDACTED]"

_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),                              # AWS access key id
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),                    # GitHub tokens
    re.compile(r"github_pat_[A-Za-z0-9_]{40,}"),                  # GitHub fine-grained token
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),                    # Anthropic key
    re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{32,}"),              # OpenAI-style key
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),                        # Google API key
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),                 # Slack token
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*"),          # private key header line (+ same-line body)
]
_ASSIGNMENT = re.compile(
    r"""(?i)\b((?:[a-z0-9_\-]*(?:password|passwd|secret|token|api[_\-]?key|access[_\-]?key))\s*[:=]\s*)
        (["'])([^"'\n]{8,})\2""", re.X)


def redact_line(line: str) -> tuple[str, int]:
    count = 0
    for pattern in _PATTERNS:
        line, n = pattern.subn(PLACEHOLDER, line)
        count += n
    line, n = _ASSIGNMENT.subn(lambda m: f"{m.group(1)}{m.group(2)}{PLACEHOLDER}{m.group(2)}", line)
    return line, count + n


def redact_text(text: str) -> tuple[str, int]:
    """Return (scrubbed text, number of replacements). Line count is preserved."""
    total, out = 0, []
    for line in text.split("\n"):
        new, n = redact_line(line)
        total += n
        out.append(new)
    return "\n".join(out), total
