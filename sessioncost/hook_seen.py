"""Codex skips a hook it was not told to trust (a new or changed one) and says nothing, so the guard, token tips and
the new-version notice go quiet there. Each Codex chat start and message that reaches SessionCost leaves the time in
~/.sessioncost/guard/seen-codex; a newer Codex chat that got an answer without one means Codex skipped the hooks."""
from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path

ANSWER_S = 20          # a chat written to this long after it started has had a message: its message hook would have run
_START = re.compile(r"rollout-(\d{4})-(\d\d)-(\d\d)T(\d\d)-(\d\d)-(\d\d)")


def _file(agent: str) -> Path:
    from .guard_store import home
    return home() / f"seen-{agent}"


def mark(agent: str, event: str) -> None:
    """At each hook: Codex's chat start and message note that its hooks run. Never fails a step."""
    if agent != "codex" or event not in ("session-start", "prompt"):
        return
    try:
        p = _file(agent)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{time.time():.0f}", encoding="utf-8")
    except OSError:
        pass


def _newest_chat(sessions: Path) -> tuple[float, float] | None:
    """(start, last write) of the newest Codex chat log (sessions/YYYY/MM/DD/rollout-<local time>-<id>.jsonl)."""
    days = sorted(sessions.glob("*/*/*"), reverse=True)[:3]
    logs = [f for d in days for f in d.glob("rollout-*.jsonl")]
    if not logs:
        return None
    f = max(logs, key=lambda x: x.name)                 # the name starts with the time
    m = _START.search(f.name)
    if not m:
        return None
    try:
        return datetime(*map(int, m.groups())).timestamp(), f.stat().st_mtime
    except (OSError, ValueError):
        return None


def codex_skipped(home_dir: Path | None = None) -> bool:
    """Codex has SessionCost's hooks, and its newest chat began after they were written and got an answer, but no
    hook of it reached SessionCost: Codex is skipping them."""
    from .cli_setup import _has_hooks
    from .guard_setup import _hooks_file
    from .readers.codex import codex_home
    if not _has_hooks("codex", home_dir):
        return False
    try:
        written = _hooks_file("codex", home_dir).stat().st_mtime
    except OSError:
        return False
    try:
        seen = float(_file("codex").read_text(encoding="utf-8") or 0)
    except FileNotFoundError:
        seen = 0.0                                      # never seen running
    except (OSError, ValueError):
        return False
    chat = _newest_chat((home_dir / ".codex" if home_dir else codex_home()) / "sessions")
    if not chat:
        return False
    start, last = chat
    return start > written and seen < start and last > start + ANSWER_S


SKIPPED = ("Codex did not run SessionCost's hooks in its last chat, so the guard and token tips are off there "
           "(/sessioncost still works when you ask). In the Codex app open Settings > Hooks and click Trust; in Codex "
           "in a terminal, type /hooks. If they are trusted already, Codex itself is not starting them.")


def warnings(home_dir: Path | None = None) -> list[str]:
    return [SKIPPED] if codex_skipped(home_dir) else []
