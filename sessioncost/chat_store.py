"""The small per-chat files under ~/.sessioncost that the guard hooks read on every tool step (where a chat started).
Kept apart from fixer_store so a hook does not load every fix check just to read one chat file; fixer_store
imports these back, so `fixer_store.start_folder` and the rest still work."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .guard_store import _again


def base() -> Path:
    return Path(os.environ.get("SESSIONCOST_DIR") or Path.home() / ".sessioncost")


def chat_file(chat) -> Path:
    return base() / "fixes" / "chats" / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', str(chat or 'unknown'))[:80]}.json"


def _load(p: Path, default):
    try:
        data = json.loads(_again(lambda: p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def _save(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        _again(lambda: os.replace(tmp, p))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def start_folder(chat: str, cwd: str) -> str:
    """The folder a chat started in. It stays the chat's project when the agent changes folder later (cd backend),
    so its fixes and its to-do list belong to that project, not to wherever the agent is now."""
    if not chat or not cwd:
        return cwd
    st = _load(chat_file(chat), {})
    if st.get("cwd"):
        return str(st["cwd"])
    st["cwd"] = cwd
    try:
        _save(chat_file(chat), st)
    except OSError:                           # noted at the next step; the guard's check of this one goes on
        pass
    return cwd
