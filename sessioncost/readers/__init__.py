"""Readers: one per coding agent, each turning that agent's log into a `Session` (see model.py).

To add an agent: write a module with a class that has `name`,
`can_read(path) -> bool` and `read(path) -> Session`, and add it to `_readers`. Nothing else changes.

The agents' readers load only when a log is read: the guard hooks import one small piece (`readers.claude`,
`readers.copilot`) on every tool step, and loading all five readers there cost ~0.05 s per step.
"""
from __future__ import annotations

import importlib
import re
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from ._util import clean_cmd

if TYPE_CHECKING:
    from ..model import Session

_AGENTS = ("antigravity", "claude", "codex", "copilot", "cursor", "vscode_chat")


class Reader(Protocol):
    name: str

    def can_read(self, path: Path) -> bool: ...

    def read(self, path: Path) -> Session: ...


_READERS: list[Reader] = []


def _readers() -> list[Reader]:
    if not _READERS:
        from . import antigravity, claude, codex, copilot, vscode_chat
        _READERS.extend([copilot.CopilotReader(), vscode_chat.VSCodeChatReader(), claude.ClaudeCodeReader(),
                         codex.CodexReader(), antigravity.AntigravityReader()])
    return _READERS


def __getattr__(name: str):
    if name == "READERS":
        return _readers()
    if name in _AGENTS:
        return importlib.import_module(f"{__name__}.{name}")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class NotSupported(Exception):
    pass


# A command that only prints files is a read: agents often read through the shell (Codex always, Claude Code on
# Windows with Get-Content), and the checks for re-reads and one-read-per-call would miss it as a "command".
# Every part of the command must be one of these, joined by ; && or new lines; anything else keeps it a command.
_PATHS = r"((?:'[^']+'|\"[^\"]+\"|[^\s;&|,'\"]+)(?:\s*,\s*(?:'[^']+'|\"[^\"]+\"|[^\s;&|,'\"]+))*)"
_TRIM = r"(?:\s*\|\s*select-object(?:\s+-(?:first|last|skip)\s+\d+)+)?"
_PRINT = [re.compile(x, re.I) for x in (
    r"(?:get-content|gc|cat|type)\s+(?:-path\s+)?" + _PATHS + r"(?:\s+-(?:totalcount|head|tail|first|last|raw)(?:\s+\d+)?)*" + _TRIM,
    r"(?:head|tail)\s+(?:-n\s*\d+|-\d+)\s+" + _PATHS,
    r"sed\s+-n\s+['\"]?\d+(?:,\d+)?p['\"]?\s+" + _PATHS,
    r"nl\s+-ba\s+" + _PATHS + r"(?:\s*\|\s*sed\s+-n\s+['\"]?\d+(?:,\d+)?p['\"]?)?",
)]


def _printed_files(cmd: str) -> list[str]:
    """The files a command only prints, or [] when it does anything else."""
    parts = [x.strip() for x in re.split(r"\s*(?:;|&&|\n)\s*", cmd.strip()) if x.strip()]
    files: list[str] = []
    for part in parts:
        m = next((m for p in _PRINT if (m := p.fullmatch(part))), None)
        if not m:
            return []
        files += [f.strip().strip("'\"") for f in m.group(1).split(",")]
    return files


def _command_reads(s: Session) -> None:
    for c in s.all_calls:
        for a in c.actions:
            if a.kind == "command" and a.target and (files := _printed_files(a.target)):
                names = [re.split(r"[\\/]", f)[-1] for f in files]
                a.kind, a.target = "read", "\n".join(files)
                a.label = f"read `{names[0]}`" if len(names) == 1 else \
                    f"read {len(names)} files: " + ", ".join(f"`{n}`" for n in names[:3]) + (", …" if len(names) > 3 else "")


def _command_labels(s: Session) -> None:
    """Now that the project folder is known, say paths inside it relative to it ("ran `python tools/x.py`")."""
    for c in s.all_calls:
        for a in c.actions:
            if a.kind == "command" and a.target and a.label.startswith("ran `"):
                a.label = f"ran `{clean_cmd(a.target, s.cwd)}`"


def read(path) -> Session:
    from .. import risks
    s = _read(path)
    _command_reads(s)
    _command_labels(s)
    risks.mark_commit_check_skips(s)
    risks.mark_watch(s)
    return s


def _read(path) -> Session:
    try:
        return _read_log(path)
    except (AttributeError, TypeError, LookupError, OverflowError) as e:     # a damaged log, or a form not seen before: said,
        raise ValueError(f"its log is not in a form this version can read ({type(e).__name__}: {e})") from e    # not a crash


def _read_log(path) -> Session:
    from . import cursor
    if isinstance(path, cursor.CursorChat):     # Cursor keeps every chat in one database
        return cursor.CursorReader().read(path)
    p = Path(path).expanduser()
    if not p.is_file():
        raise NotSupported(f"no such file: {p}")
    for r in _readers():
        if r.can_read(p):
            return r.read(p)
    raise NotSupported(f"{p.name}: not a session log this version can read (Claude Code and Codex .jsonl, "
                       "Copilot CLI events.jsonl, VS Code Copilot Chat chatSessions files, Antigravity .db; Cursor chats "
                       "are opened by id)")
