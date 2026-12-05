"""The review pipeline: select files, build the prompt, parse and filter findings."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import llm
from .config import SEVERITIES, Config
from .diffparse import FileDiff, parse_unified_diff, render_file_diff
from .redact import redact_text

SUMMARY_MARKER = "<!-- carrot:summary -->"
SEVERITY_ALIASES = {
    "critical": "blocker", "high": "major", "error": "major", "medium": "minor",
    "warning": "minor", "warn": "minor", "low": "nit", "info": "nit", "style": "nit",
    "suggestion": "nit",
}
MAX_COMMENT_CHARS = 2000
SKIP_PHRASE = "[skip carrot]"


@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    severity: str
    title: str
    comment: str
    suggestion: str = ""

    @property
    def fingerprint(self) -> str:
        key = f"{self.file}\0{self.line}\0{self.title.lower()}"
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


@dataclass
class ReviewResult:
    findings: list[Finding] = field(default_factory=list)      # shown, ranked, capped
    total_found: int = 0                                       # valid findings before the cap
    dropped_off_diff: int = 0                                  # model pointed outside added lines
    files_reviewed: int = 0
    files_skipped: int = 0                                     # over max_files
    files_truncated: int = 0
    model: str = ""
    secrets_redacted: int = 0                                  # replacements made before sending
    prompt_chars: int = 0


# ---- file selection --------------------------------------------------------------

def should_ignore(path: str, patterns: list[str]) -> bool:
    """Match a pattern against the full path, the file name, or any parent directory chain.

    ``node_modules/*`` therefore also ignores ``pkg/node_modules/a/b.js``.
    """
    name = path.rsplit("/", 1)[-1]
    parts = path.split("/")
    suffixes = ["/".join(parts[i:]) for i in range(len(parts))]
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(name, p) or
               any(fnmatch.fnmatch(s, p) for s in suffixes) for p in patterns)


def reviewable(files: list[FileDiff], cfg: Config) -> list[FileDiff]:
    """Drop binary, deleted, pure-rename and ignored files."""
    return [f for f in files
            if f.hunks and not f.binary and not f.is_deleted
            and f.added_count() > 0 and not should_ignore(f.path, cfg.ignore_paths)]


def build_prompt(files: list[FileDiff], cfg: Config) -> tuple[str, int]:
    """Render files within the prompt budget. Returns (prompt, files_truncated)."""
    parts = ["Review this pull request diff.\n<diff>"]
    used = len(parts[0])
    for fd in files:
        block = render_file_diff(fd, cfg.max_patch_lines_per_file)
        if used + len(block) > cfg.max_prompt_chars:
            remaining = max(cfg.max_prompt_chars - used, 0)
            block = block[:remaining].rsplit("\n", 1)[0] + \
                "\n[diff truncated: prompt size limit reached]"
            fd.truncated = True
        parts.append(block)
        used += len(block) + 1
        if used >= cfg.max_prompt_chars:
            break
    parts.append("</diff>")
    return "\n".join(parts), sum(1 for f in files if f.truncated)


# ---- model output ----------------------------------------------------------------

def _normalize_path(path: str) -> str:
    path = path.strip().strip("`")
    for prefix in ("a/", "b/", "./"):
        if path.startswith(prefix):
            return path[len(prefix):]
    return path


def _as_line(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None
    return number if number >= 1 else None


def _iter_objects(raw: str):
    """Yield every JSON object in ``raw`` that looks like a finding.

    Tolerates code fences, surrounding prose, a wrapper like {"findings": [...]},
    and output cut off mid-array (every complete object before the cut survives).
    """
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        pos = raw.find("{", pos)
        if pos == -1:
            return
        try:
            obj, end = decoder.raw_decode(raw, pos)
        except json.JSONDecodeError:
            pos += 1
            continue
        if isinstance(obj, dict) and "file" in obj and "comment" in obj:
            yield obj
            pos = end
        else:
            pos += 1  # a wrapper object: keep scanning inside it


def parse_findings(raw: str) -> list[Finding]:
    found: dict[tuple, Finding] = {}
    for item in _iter_objects(raw or ""):
        line = _as_line(item.get("line"))
        file = _normalize_path(str(item.get("file", "")))
        comment = str(item.get("comment", "")).strip()
        if not (line and file and comment):
            continue
        severity = str(item.get("severity", "minor")).strip().lower()
        severity = SEVERITY_ALIASES.get(severity, severity)
        if severity not in SEVERITIES:
            severity = "minor"
        finding = Finding(
            file=file, line=line, severity=severity,
            title=(str(item.get("title") or "").strip() or comment.split(".")[0])[:120],
            comment=comment[:MAX_COMMENT_CHARS],
            suggestion=str(item.get("suggestion") or "").rstrip("\n"))
        key = (file, line, finding.title.lower())
        best = found.get(key)
        if best is None or SEVERITIES.index(severity) < SEVERITIES.index(best.severity):
            found[key] = finding
    return list(found.values())


def select_findings(findings: list[Finding], files: list[FileDiff],
                    cfg: Config) -> tuple[list[Finding], int, int]:
    """Keep findings on added lines above the threshold. Returns (kept, total, dropped_off_diff)."""
    commentable = {f.path: f.added_line_numbers() for f in files}
    on_diff, dropped = [], 0
    for f in findings:
        if f.line in commentable.get(f.file, ()):
            on_diff.append(f)
        else:
            dropped += 1
    eligible = [f for f in on_diff if cfg.severity_allowed(f.severity)]
    eligible.sort(key=lambda f: (SEVERITIES.index(f.severity), f.file, f.line))
    return eligible[: cfg.max_comments], len(eligible), dropped


# ---- rendering -------------------------------------------------------------------

def format_inline(f: Finding, allow_suggestion: bool = True) -> str:
    body = f"**{f.severity.upper()}**: {f.title}\n\n{f.comment}"
    if allow_suggestion and f.suggestion and "\n" not in f.suggestion:
        body += f"\n\n```suggestion\n{f.suggestion}\n```"
    return f"{body}\n\n<sub>🥕 Carrot</sub>\n<!-- carrot:{f.fingerprint} -->"


def format_summary(result: ReviewResult) -> str:
    lines = [SUMMARY_MARKER, "## 🥕 Carrot review", ""]
    shown = result.findings
    if not shown:
        lines.append("No issues found at or above the configured severity threshold."
                     if result.files_reviewed else "Nothing to review in this diff "
                     "(only ignored, binary, deleted or rename-only changes).")
    else:
        counts = {s: sum(1 for f in shown if f.severity == s) for s in SEVERITIES}
        parts = [f"**{n} {s}**" for s, n in counts.items() if n]
        lines.append(f"Found {', '.join(parts)} across {result.files_reviewed} file(s).")
        blockers = [f for f in shown if f.severity == "blocker"]
        if blockers:
            lines += ["", "**Blockers:**"]
            lines += [f"- `{b.file}:{b.line}` {b.title}" for b in blockers]
    notes = []
    if result.total_found > len(shown):
        notes.append(f"showing the top {len(shown)} of {result.total_found} findings "
                     f"(raise `max_comments` in `.carrot.json` to see more)")
    if result.files_skipped:
        notes.append(f"{result.files_skipped} file(s) skipped (over `max_files`)")
    if result.files_truncated:
        notes.append(f"{result.files_truncated} large file(s) only partly reviewed")
    if notes:
        lines += ["", "<sub>" + "; ".join(notes) + "</sub>"]
    lines += ["", f"<sub>Self-hosted review by [Carrot](https://github.com/mdayan8/carrot) "
                  f"· model `{result.model}` · your key, your code, your servers</sub>"]
    return "\n".join(lines)


# ---- entry point -----------------------------------------------------------------

def run_review(diff_text: str, cfg: Config,
               complete: Optional[Callable[..., str]] = None,
               estimate_only: bool = False) -> ReviewResult:
    all_files = reviewable(parse_unified_diff(diff_text), cfg)
    files = all_files[: cfg.max_files]
    result = ReviewResult(files_reviewed=len(files), files_skipped=len(all_files) - len(files),
                          model=cfg.model)
    if not files:
        return result
    prompt, result.files_truncated = build_prompt(files, cfg)
    if cfg.redact_secrets:
        prompt, result.secrets_redacted = redact_text(prompt)
    result.prompt_chars = len(prompt)
    if estimate_only:
        return result
    raw = (complete or llm.complete)(cfg, prompt)
    findings = parse_findings(raw)
    result.findings, result.total_found, result.dropped_off_diff = \
        select_findings(findings, files, cfg)
    return result


def should_skip(title: str, body: str) -> bool:
    return SKIP_PHRASE in f"{title}\n{body or ''}".lower()
