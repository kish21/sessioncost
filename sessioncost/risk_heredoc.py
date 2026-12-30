"""Where text written into a command starts and ends: bash here-documents (<<EOF … EOF) and PowerShell here-strings
(@' … '@). Only that text is no step of the shell; every other line is one.

The command is read character by character, quotes, comments, $(...) and arithmetic included, because a line that only
looks like a start (echo "me@", cat <<< hi, echo "<<EOF", 1<<n) hid every line after it from the guard (review
2026-12-26). The guard does not know which shell runs a command, so a here-document counts only when it stands outside
quotes for bash and for PowerShell. With any doubt, or no end word, the lines stay in and are checked."""
from __future__ import annotations

from . import lazy_re as re
from functools import lru_cache
from typing import NamedTuple

MAX_BLOCKS = 200
_START = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]+)'|\"([^\"\n$`\\]+)\"|(\\?)([\w.+-]+))(?=[\s;&|<>()]|$)")
_HERE_STRING = re.compile(r"@(['\"])[ \t]*\r?\n")
_WORD_ENDS = " \t\r\n;&|("
_NEXT = re.compile(r"[\\$(){}`\"'#<@\n]")       # the characters that can change anything; the rest is skipped


class Block(NamedTuple):
    at: int                    # where its << or @' stands
    body: int                  # the first character of its text
    end: int                   # after its text
    stop: int                  # after its end word (here-document: with the line end)
    quoted: bool               # nothing in the text is expanded
    powershell: bool


def _bash(t: str, done: int) -> tuple[list, int]:
    """(the starts after `done` that share one line end, where their text begins); ([], -1) when there are no more."""
    stack, found, i, n = ["cmd"], [], 0, len(t)
    while m := _NEXT.search(t, i):
        i = m.start()
        c, top = t[i], stack[-1]
        if c == "\\":
            i += 2
            continue
        if t.startswith("$((", i) or (c == "(" and top in ("cmd", ")", "`") and t.startswith("((", i)):
            stack.append("))")
            i += 3 if c == "$" else 2
            continue
        if t.startswith(("$(", "${"), i):
            stack.append(")" if t[i + 1] == "(" else "}")
            i += 2
            continue
        if top == "))":                                     # arithmetic: << is a shift
            if t.startswith("))", i):
                stack.pop()
                i += 1
            elif c == "(":
                stack.append("+")
        elif top == "+":
            if c in "()":
                stack.pop() if c == ")" else stack.append("+")
        elif c == "`":
            stack.pop() if top == "`" else stack.append("`")
        elif c == '"':
            stack.pop() if top == '"' else stack.append('"')
        elif top == '"':
            pass
        elif c == "'":
            if i and t[i - 1] == "$":                       # $'it\'s'
                i += 1
                while i < n and t[i] != "'":
                    i += 2 if t[i] == "\\" else 1
            else:
                i = t.find("'", i + 1)
                if i < 0:
                    break
        elif top == "}":
            if c == "}":
                stack.pop()
        elif c == "#" and (not i or t[i - 1] in _WORD_ENDS):
            i = t.find("\n", i)
            if i < 0:
                break
            continue
        elif c == "(":
            stack.append(")")
        elif c == ")":
            if top == ")":
                stack.pop()
        elif t.startswith("<<<", i):
            i += 2
        elif t.startswith("<<", i):
            if m := _START.match(t, i):
                if i >= done:
                    found.append(m)
                i = m.end()
                continue
            i += 1
        elif c == "\n" and found:
            return found, i + 1
        i += 1
    return found, -1


def _powershell(t: str, done: int, until: int = -1) -> re.Match | bool | None:
    """The first here-string that starts after `done`; with `until`: whether that place stands outside quotes."""
    if until < 0 and not _HERE_STRING.search(t, done):
        return None
    stack, i = ["cmd"], 0
    while m := _NEXT.search(t, i):
        i = m.start()
        if i == until:
            return stack[-1] != '"'
        if 0 <= until < i:
            return False
        c, top = t[i], stack[-1]
        if c == "`":
            i += 2
            continue
        if c == '"':
            stack.pop() if top == '"' else stack.append('"')
        elif t.startswith("$(", i):
            stack.append(")")
            i += 1
        elif top == '"':
            pass
        elif c == "@" and (m := _HERE_STRING.match(t, i)) and (not i or t[i - 1] in _WORD_ENDS + "=,{"):
            if until < 0 and i >= done:
                return m
            i = m.end()
            continue
        elif c == "'":
            i = t.find("'", i + 1)
            if i < 0:
                break
        elif t.startswith("<#", i):
            i = t.find("#>", i)
            if i < 0:
                break
        elif c == "#" and (not i or t[i - 1] in _WORD_ENDS):
            i = t.find("\n", i)
            if i < 0:
                break
            continue
        elif c == "(":
            stack.append(")")
        elif c == ")" and top == ")":
            stack.pop()
        i += 1
    return False if until >= 0 else None


def _end_word(t: str, at: int, word: str, tabs: bool) -> tuple[int, int] | None:
    """(start, end with its line end) of the line that is only this word, as bash wants it."""
    m = re.compile(rf"^{chr(9) + '*' if tabs else ''}{re.escape(word)}\r?(?:\n|\Z)", re.M).search(t, at)
    return m.span() if m else None


@lru_cache(maxsize=64)
def blocks(cmd: str) -> tuple[Block, ...]:
    """Every text written into the command, in order."""
    if "<<" not in cmd and not _HERE_STRING.search(cmd):
        return ()
    out: list[Block] = []
    t, done = cmd, 0                          # t: the texts found so far blanked out, so their quotes count for nothing
    while len(out) < MAX_BLOCKS:
        starts, body = _bash(t, done)
        here = _powershell(t, done)
        if here and (not starts or here.start() < starts[0].start()):
            end = t.find("\n" + here.group(1) + "@", here.end() - 1)
            if end < 0:
                done = here.end()
                continue
            out.append(Block(here.start(), here.end(), end + 1, end + 3, here.group(1) == "'", True))
            t = t[:here.start()] + " " * (end + 3 - here.start()) + t[end + 3:]
            done = end + 3
            continue
        if not starts or body < 0:
            break
        new, at = [], body
        for m in starts:
            word = m.group(2) or m.group(3) or m.group(5)
            found = _end_word(t, at, word, bool(m.group(1))) if _powershell(t, 0, m.start()) else None
            if not found:
                new = []
                break
            new.append(Block(m.start(), at, found[0], found[1], m.group(5) is None or bool(m.group(4)), False))
            at = found[1]
        out += new
        if new:
            t = t[:body] + " " * (at - body) + t[at:]
        done = at if new else body
    return tuple(out)
