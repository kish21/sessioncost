"""Where a rule goes in an instruction file: under SessionCost's own heading, never inside a code block."""
from __future__ import annotations

import re
from pathlib import Path

from .fixer_store import HEAD

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)$")


def in_code(lines: list[str]) -> list[bool]:
    """For each line: is it part of a fenced code block (its two fences included)? One never closed runs to the end."""
    out, fence = [], ""
    for x in lines:
        m = _FENCE.match(x)
        if fence:
            out.append(True)
            if m and m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip():
                fence = ""
        else:
            fence = m[1] if m and not (m[1][0] == "`" and "`" in m[2]) else ""
            out.append(bool(fence))
    return [*out, bool(fence)]                # one more: is a block still open after the last line


def add_rule(text: str | None, rule: str, path: Path) -> str:
    """The file with one rule more, under SessionCost's own heading; everything else as it was."""
    nl = "\r\n" if text and "\r\n" in text else "\n"
    bullet = f"- {rule}"
    if not text or not text.strip():
        top = (f"---{nl}description: SessionCost rules that cut token waste{nl}alwaysApply: true{nl}---{nl}{nl}"
               if path.suffix == ".mdc" else "")
        return f"{top}{HEAD}{nl}{nl}{bullet}{nl}"
    lines = text.splitlines()
    code = in_code(lines)
    stop = len(lines)
    if code[-1]:                              # a block never closed: what comes after it would be code too
        while stop and code[stop - 1]:
            stop -= 1
    i = next((n for n, x in enumerate(lines[:stop]) if x == HEAD and not code[n]), None)
    if i is not None:
        end = next((j for j in range(i + 1, stop) if lines[j].startswith("#") and not code[j]), stop)
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        lines.insert(end, bullet)
        return nl.join(lines) + nl
    if stop < len(lines):
        return nl.join([*lines[:stop], HEAD, "", bullet, "", *lines[stop:]]) + nl
    return text.rstrip("\r\n") + nl + nl + HEAD + nl + nl + bullet + nl
