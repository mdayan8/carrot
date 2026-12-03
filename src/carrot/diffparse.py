"""Parse unified diffs into per-file hunks with new-file line numbers."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass
class Hunk:
    new_start: int
    lines: list[tuple[int, str]] = field(default_factory=list)  # (new_line_no, text) for added/context


@dataclass
class FileDiff:
    path: str
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def added_lines(self) -> int:
        return sum(1 for h in self.hunks for _, t in h.lines if t.startswith("+"))

    @property
    def max_new_line(self) -> int:
        m = 0
        for h in self.hunks:
            for n, _ in h.lines:
                m = max(m, n)
        return m

    def changed_lines(self) -> set[int]:
        """New-file line numbers that are added lines (commentable as RIGHT side)."""
        out: set[int] = set()
        for h in self.hunks:
            for n, t in h.lines:
                if t.startswith("+"):
                    out.add(n)
        return out


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    current: FileDiff | None = None
    hunk: Hunk | None = None
    new_line = 0
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git"):
            current = None
            hunk = None
            continue
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            if path.startswith("b/"):
                path = path[2:]
            if path == "/dev/null":
                current = None
                continue
            current = FileDiff(path=path)
            files.append(current)
            hunk = None
            continue
        m = HUNK_RE.match(raw)
        if m and current is not None:
            new_line = int(m.group(1))
            hunk = Hunk(new_start=new_line)
            current.hunks.append(hunk)
            continue
        if hunk is not None and current is not None:
            if raw.startswith("+") and not raw.startswith("+++"):
                hunk.lines.append((new_line, raw))
                new_line += 1
            elif raw.startswith("-") and not raw.startswith("---"):
                continue  # removed line: no new-file line number
            elif raw.startswith("\\"):
                continue
            else:
                # context line
                hunk.lines.append((new_line, " " + raw if not raw.startswith(" ") else raw))
                new_line += 1
    return files


def render_file_diff(fd: FileDiff, context_only: bool = False) -> str:
    """Re-render a FileDiff as unified-diff-ish text for the LLM prompt."""
    out = [f"--- a/{fd.path}", f"+++ b/{fd.path}"]
    for h in fd.hunks:
        count = len(h.lines)
        out.append(f"@@ -? +{h.new_start},{count} @@")
        for _, t in h.lines:
            out.append(t)
    return "\n".join(out)
