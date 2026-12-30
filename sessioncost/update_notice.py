"""A newer SessionCost is out: said once a day, in the first reply of a new chat.

Most agents do not update SessionCost by themselves, and nothing told the user (owner 2026-12-20). The background run
after an answer asks PyPI for the newest version number, at most once a day; nothing about the user or the chat is
sent. Off with token tips ("turn token tips off") and in offline mode; silent when PyPI cannot be reached.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from . import __version__
from .guard_store import _read, _write, home, offline_on

DAY_S = 86400
TIMEOUT_S = 5.0
KEEP_CHATS = 20                # chats that started and have not had their first message yet


def _file() -> Path:
    return home() / "update.json"


def _saved() -> dict:
    """What was kept, whatever is in the file ({} for a damaged one)."""
    st = _read(_file(), {})
    st = dict(st) if isinstance(st, dict) else {}
    st["new_chats"] = [c for c in st["new_chats"] if isinstance(c, str)] if isinstance(st.get("new_chats"), list) else []
    return st


def _parts(version: str) -> tuple[int, ...]:
    """1.2.11 as numbers; () for anything else (a test release is never announced)."""
    return tuple(int(x) for x in version.split(".")) if re.fullmatch(r"\d+(?:\.\d+)*", version or "") else ()


def _recent(at, now: float) -> bool:
    """Less than a day ago. A time in the future (the clock was changed) does not count."""
    return isinstance(at, (int, float)) and 0 <= now - at < DAY_S


def check() -> None:
    """Ask PyPI for the newest version, at most once a day, a failed try included."""
    st, now = _saved(), time.time()
    if offline_on() or _recent(st.get("checked_at"), now):
        return
    _write(_file(), {**st, "checked_at": now})        # first: a second background run does not ask too
    from .update import resolve_latest_version
    if latest := resolve_latest_version(TIMEOUT_S):
        _write(_file(), {**_saved(), "latest": latest})


def how(here: Path | None = None) -> str:
    """How this copy is updated, in the words for the user."""
    from .update import kind
    what = kind(here or Path(__file__).resolve().parent)
    if what == "editor extension":
        return "Update the SessionCost extension in your editor to get it."
    if what == "Cursor plugin":
        return "To get it: in Cursor, open Customize, find the marketplace with SessionCost, then Refresh."
    return 'Say "update SessionCost" and I will update it.'


def take(event: str, chat: str, agent: str) -> str:
    """What the agent is told, once a day while a newer version is out. Claude Code and Codex: at a new chat's first
    message (a chat opened and left empty uses nothing up). Cursor and Copilot take text only when a chat starts;
    Antigravity does not say when one starts, so there it comes with the day's first message."""
    st, now = _saved(), time.time()
    latest = str(st.get("latest") or "")
    if not _parts(__version__) or _parts(latest) <= _parts(__version__) or offline_on() or _recent(st.get("told_at"), now):
        return ""
    if agent in ("claude", "codex"):
        new = [c for c in st.get("new_chats") or [] if c != chat]
        if event == "session-start":
            _write(_file(), {**st, "new_chats": [*new, chat][-KEEP_CHATS:]})
            return ""
        if chat not in (st.get("new_chats") or []):
            return ""
        st["new_chats"] = new
    _write(_file(), {**st, "told_at": now})
    return ("SessionCost: a newer version is out. End your first reply with this line, as written, as a quote block (begin it "
            f'with "> "), and do not update anything unless the user asks: SessionCost {latest} is out (you have '
            f"{__version__}). {how()}")
