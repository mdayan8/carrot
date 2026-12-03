"""Parse unified diffs into files, hunks and numbered lines.

The parser is driven by hunk line counts, not by sniffing prefixes, so an
added line that happens to read ``++ x`` (shown as ``+++ x``) or a removed SQL
comment (``-- note``, shown as ``--- note``) is never mistaken for a file
header. It handles git and plain ``diff -u`` output, renames, new and deleted
files, binary files, quoted paths, CRLF content and "no newline" markers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterator, Optional

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class Line:
    kind: str                # "+", "-" or " "
    old: Optional[int]       # line number in the old file (None for additions)
    new: Optional[int]       # line number in the new file (None for removals)
    text: str                # content without the diff prefix


@dataclass
class Hunk:
    old_start: int
    new_start: int
    lines: list[Line] = field(default_factory=list)


@dataclass
class FileDiff:
    old_path: Optional[str] = None
    new_path: Optional[str] = None
    hunks: list[Hunk] = field(default_factory=list)
    binary: bool = False
    truncated: bool = False

    @property
    def path(self) -> str:
        return self.new_path or self.old_path or ""

    @property
    def is_deleted(self) -> bool:
        return self.new_path is None and self.old_path is not None

    @property
    def is_new(self) -> bool:
        return self.old_path is None and self.new_path is not None

    @property
    def is_rename(self) -> bool:
        return bool(self.old_path and self.new_path and self.old_path != self.new_path)

    def added_line_numbers(self) -> set[int]:
        """New-file line numbers a review comment can attach to (RIGHT side)."""
        return {l.new for h in self.hunks for l in h.lines if l.kind == "+" and l.new}

    def line_count(self) -> int:
        return sum(len(h.lines) for h in self.hunks)

    def added_count(self) -> int:
        return sum(1 for h in self.hunks for l in h.lines if l.kind == "+")


def unquote_path(raw: str) -> str:
    """Undo git's C-style quoting and drop a trailing tab-separated timestamp."""
    raw = raw.split("\t", 1)[0].rstrip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        body = raw[1:-1]
        octal = re.sub(r"(?:\\[0-7]{3})+",
                       lambda m: bytes(int(o, 8) for o in re.findall(r"[0-7]{3}", m.group(0)))
                       .decode("utf-8", errors="replace"), body)
        return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), octal)
    return raw


def clean_path(raw: str) -> Optional[str]:
    path = unquote_path(raw)
    if path == "/dev/null":
        return None
    for prefix in ("a/", "b/"):
        if path.startswith(prefix):
            return path[len(prefix):]
    return path


def _split_git_header(rest: str) -> tuple[Optional[str], Optional[str]]:
    """Best-effort paths from ``diff --git a/x b/y`` for diffs with no ---/+++ lines."""
    if rest.startswith('"'):
        m = re.match(r'("(?:[^"\\]|\\.)*")\s+(.*)$', rest)
        if m:
            return clean_path(m.group(1)), clean_path(m.group(2))
    idx = rest.rfind(" b/")
    if idx > 0:
        return clean_path(rest[:idx]), clean_path(rest[idx + 1:])
    return None, None


def _split_lines(text: str) -> list[str]:
    # Not str.splitlines(): that also splits on form feeds and U+2028 inside code.
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [l[:-1] if l.endswith("\r") else l for l in lines]


def _read_hunk(lines: list[str], i: int, old_start: int, old_count: int,
               new_start: int, new_count: int) -> tuple[Hunk, int]:
    hunk = Hunk(old_start=old_start, new_start=new_start)
    old_no, new_no = old_start, new_start
    old_left, new_left = old_count, new_count
    while i < len(lines) and (old_left > 0 or new_left > 0 or lines[i].startswith("\\")):
        raw = lines[i]
        if raw.startswith("\\"):
            i += 1
            continue
        if raw.startswith(("diff --git ", "@@ ")):
            break  # never valid hunk content (content is always prefixed): counts were wrong
        kind = raw[:1] if raw[:1] in "+- " and raw else " "
        text = raw[1:] if raw else ""
        if kind == "+":
            hunk.lines.append(Line("+", None, new_no, text))
            new_no += 1
            new_left -= 1
        elif kind == "-":
            hunk.lines.append(Line("-", old_no, None, text))
            old_no += 1
            old_left -= 1
        else:
            hunk.lines.append(Line(" ", old_no, new_no, text))
            old_no += 1
            new_no += 1
            old_left -= 1
            new_left -= 1
        i += 1
    return hunk, i


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    lines = _split_lines(diff_text)
    files: list[FileDiff] = []
    current: Optional[FileDiff] = None
    i = 0
    while i < len(lines):
        raw = lines[i]
        if raw.startswith("diff --git "):
            old, new = _split_git_header(raw[len("diff --git "):])
            current = FileDiff(old_path=old, new_path=new)
            files.append(current)
        elif raw.startswith("--- ") and (current is None or current.hunks):
            current = FileDiff(old_path=clean_path(raw[4:]))
            files.append(current)
        elif current is not None and not current.hunks:
            _apply_header_line(current, raw)
        if raw.startswith("@@") and current is not None:
            m = HUNK_RE.match(raw)
            if m:
                old_start, old_count, new_start, new_count = m.groups()
                hunk, i = _read_hunk(lines, i + 1, int(old_start),
                                     1 if old_count is None else int(old_count),
                                     int(new_start),
                                     1 if new_count is None else int(new_count))
                current.hunks.append(hunk)
                continue
        i += 1
    return files


def _apply_header_line(fd: FileDiff, raw: str) -> None:
    if raw.startswith("--- "):
        fd.old_path = clean_path(raw[4:])
    elif raw.startswith("+++ "):
        fd.new_path = clean_path(raw[4:])
    elif raw.startswith("new file mode"):
        fd.old_path = None
    elif raw.startswith("deleted file mode"):
        fd.new_path = None
    elif raw.startswith("rename from "):
        fd.old_path = unquote_path(raw[len("rename from "):])
    elif raw.startswith("rename to "):
        fd.new_path = unquote_path(raw[len("rename to "):])
    elif raw.startswith("Binary files ") or raw.startswith("GIT binary patch"):
        fd.binary = True


def iter_rendered(fd: FileDiff, max_lines: int) -> Iterator[str]:
    """Yield numbered diff lines for the model, stopping at ``max_lines``."""
    emitted = 0
    for hunk in fd.hunks:
        yield f"@@ new line {hunk.new_start} @@"
        for ln in hunk.lines:
            if emitted >= max_lines:
                fd.truncated = True
                return
            number = f"{ln.new:>5}" if ln.new is not None else "     "
            yield f"{number} {ln.kind} {ln.text}"
            emitted += 1


def render_file_diff(fd: FileDiff, max_lines: int = 10**9) -> str:
    header = f"=== {fd.path}" + (f" (renamed from {fd.old_path})" if fd.is_rename else "")
    body = list(iter_rendered(fd, max_lines))
    if fd.truncated:
        body.append("[diff truncated: only the lines above were sent for review]")
    return "\n".join([header, *body])
