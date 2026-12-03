"""Review pipeline: build the prompt, call the model, shape the findings."""
from __future__ import annotations

import fnmatch
import json
import re

from .config import Config
from .diffparse import FileDiff, parse_unified_diff, render_file_diff
from . import llm

FINDING_RE = re.compile(r"\[.*\]", re.DOTALL)


def should_ignore(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch("/" + path, p) for p in patterns)


def trim_file(fd: FileDiff, max_patch_lines: int) -> FileDiff | None:
    total = sum(len(h.lines) for h in fd.hunks)
    if total <= max_patch_lines:
        return fd
    kept = FileDiff(path=fd.path)
    budget = max_patch_lines
    for h in fd.hunks:
        if budget <= 0:
            break
        h2 = type(h)(new_start=h.new_start, lines=h.lines[:budget])
        kept.hunks.append(h2)
        budget -= len(h2.lines)
    return kept


def build_prompt(files: list[FileDiff]) -> str:
    parts = ["Review this pull request diff:\n"]
    for fd in files:
        parts.append(render_file_diff(fd))
        parts.append("")
    return "\n".join(parts)


def parse_findings(raw: str) -> list[dict]:
    m = FINDING_RE.search(raw)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    out = []
    for item in data if isinstance(data, list) else []:
        try:
            out.append({
                "file": str(item["file"]),
                "line": int(item["line"]),
                "severity": str(item["severity"]).lower(),
                "title": str(item.get("title", "")),
                "comment": str(item["comment"]),
            })
        except (KeyError, TypeError, ValueError):
            continue
    return out


def filter_findings(findings: list[dict], files: list[FileDiff], cfg: Config) -> list[dict]:
    """Drop findings below threshold, on non-diff lines, or over the cap."""
    by_path = {f.path: f for f in files}
    kept = []
    for f in findings:
        fd = by_path.get(f["file"])
        if fd is None:
            continue
        if f["line"] not in fd.changed_lines():
            continue
        if not cfg.severity_allowed(f["severity"]):
            continue
        kept.append(f)
    order = {"blocker": 0, "major": 1, "minor": 2, "nit": 3}
    kept.sort(key=lambda f: (order.get(f["severity"], 9), f["file"], f["line"]))
    return kept[: cfg.max_comments]


def format_inline(f: dict) -> str:
    return f"**{f['severity'].upper()}**: {f['title']}\n\n{f['comment']}\n\n— 🥕 Carrot"


def format_summary(findings: list[dict], total_found: int, files_reviewed: int,
                   model: str) -> str:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    lines = ["## 🥕 Carrot review", ""]
    if not findings:
        lines.append("No issues found at or above the configured severity threshold. Nice diff.")
    else:
        parts = [f"**{n} {sev}**" for sev, n in sorted(counts.items(),
                 key=lambda kv: ["blocker", "major", "minor", "nit"].index(kv[0]))]
        lines.append(f"Found {', '.join(parts)} across {files_reviewed} file(s).")
        if total_found > len(findings):
            lines.append(f"(showing top {len(findings)} of {total_found} findings, raise "
                         f"`max_comments` in `.carrot.json` to see more)")
        blockers = [f for f in findings if f["severity"] == "blocker"]
        if blockers:
            lines.append("")
            lines.append("**Blockers:**")
            for b in blockers:
                lines.append(f"- `{b['file']}:{b['line']}` {b['title']}")
    lines.append("")
    lines.append(f"<sub>Self-hosted AI review by [Carrot](https://github.com/mdayan8/carrot) "
                 f"· model `{model}` · your key, your code, your servers</sub>")
    return "\n".join(lines)


def run_review(diff_text: str, cfg: Config) -> tuple[list[dict], str, int]:
    """Full pipeline: diff -> (kept findings, summary markdown, total found)."""
    files = [f for f in parse_unified_diff(diff_text)
             if not should_ignore(f.path, cfg.ignore_paths)]
    files = files[: cfg.max_files]
    files = [t for t in (trim_file(f, cfg.max_patch_lines_per_file) for f in files) if t]
    if not files:
        return [], format_summary([], 0, 0, cfg.model), 0
    raw = llm.complete(cfg.provider, cfg.model, build_prompt(files), cfg.tone,
                       cfg.extra_instructions)
    findings = parse_findings(raw)
    kept = filter_findings(findings, files, cfg)
    return kept, format_summary(kept, len(kept), len(files), cfg.model), len(kept)
