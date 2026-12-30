"""Pages Codex opened with its own web search (end-to-end test of 2026-12-27, row 2.1).

Codex sends no hook for that tool, so the guard never heard that a page came in: a page's address went into AGENTS.md
without a question, and a plain "yes" was enough for a stopped step. Codex does write the page to its chat file, so
before each Codex step the new lines of that file are read, and a page there counts like one another agent opened.

The form of that file is not promised by Codex: when it changes, or no file is named, the guard is as it was before."""
from __future__ import annotations

import contextlib
import json
import os

from .guard_store import _write, state_path

MOST = 4_000_000             # bytes read at once: the newest ones (a step must not wait for a huge file)
_WEB_CALL = ("web__", "web.run", "web_search")      # in the script Codex runs, or the name of the tool


def _path(inp: dict) -> str:
    p = str(inp.get("transcript_path") or "") if inp.get("_agent") == "codex" else ""
    return p if p.endswith(".jsonl") else ""


def new_message(inp: dict, st: dict) -> None:
    """Your message starts a new turn: what the file held before it is not looked at again."""
    if p := _path(inp):
        try:
            st["web_at"] = os.path.getsize(p)
        except OSError:                       # no chat file yet: all of it belongs to this turn
            st["web_at"] = 0
        st["web_calls"] = []


def _new_lines(p: str, at: int | None) -> tuple[list[bytes], int]:
    """The whole lines written since `at`, and where they end. No `at` (the guard was turned on in the middle of a
    turn): the lines since your last message."""
    size = os.path.getsize(p)
    start = max(at or 0, size - MOST)
    if size <= start:
        return [], at if at is not None else size
    with open(p, "rb") as f:
        f.seek(start)
        data = f.read(size - start)
    data = data[:data.rfind(b"\n") + 1]       # a line still being written waits for the next step
    lines = data.splitlines()
    if at is None:
        said = [i for i, ln in enumerate(lines) if b'"role":"user"' in ln[:400]]
        lines = lines[said[-1] + 1:] if said else lines
    return lines, start + len(data)


def _page(d: dict) -> dict | None:
    """The input of the web step this line records, as Claude Code would name it (None: not a web step)."""
    p = d.get("payload")
    if not isinstance(p, dict):
        return None
    it = p.get("item") if p.get("type") == "item_completed" and isinstance(p.get("item"), dict) else {}
    if it.get("kind") == "web.search" or it.get("type") == "WebSearch":
        p = it
    elif p.get("type") not in ("web_search_call", "web_search_end"):
        return None
    act = p.get("action") if isinstance(p.get("action"), dict) else {}
    url = str(act.get("url") or "")
    return {"tool_name": "WebFetch", "tool_input": {"url": url}} if url else \
        {"tool_name": "WebSearch", "tool_input": {"query": str(p.get("query") or act.get("query") or "")}}


def _text(out) -> str:
    return out if isinstance(out, str) else "\n".join(
        str(x.get("text") or "") for x in out if isinstance(x, dict)) if isinstance(out, list) else ""


def _found(lines: list[bytes], calls: list) -> list[dict]:
    """The web steps in these lines, and the text they gave the agent. `calls`: the ids of web calls still without
    their text; kept up to date here."""
    steps, last = [], {"tool_name": "WebSearch", "tool_input": {"query": ""}}
    for ln in lines:
        if b"web" not in ln and b"WebSearch" not in ln and not any(str(c).encode() in ln for c in calls):
            continue
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        p = d.get("payload") if isinstance(d, dict) else None
        if not isinstance(p, dict):
            continue
        cid, kind = p.get("call_id"), p.get("type")
        if page := _page(d):
            last = page
            steps.append(page)
        elif kind in ("custom_tool_call", "function_call") and cid and \
                any(w in f"{p.get('name')} {p.get('input') or p.get('arguments')}" for w in _WEB_CALL):
            calls.append(cid)
        elif kind in ("custom_tool_call_output", "function_call_output") and cid in calls:
            calls.remove(cid)
            if text := _text(p.get("output")):
                steps.append({**last, "tool_response": text})
    return steps


def look(inp: dict, st: dict) -> bool:
    """Tell the guard about the pages opened since its last look. True: the chat's state changed, read it again."""
    if not (p := _path(inp)):
        return False
    with contextlib.suppress(OSError):
        at, calls = st.get("web_at"), list(st.get("web_calls") or [])
        lines, end = _new_lines(p, at)
        if end == at:
            return False
        steps = _found(lines, calls)
        st["web_at"], st["web_calls"] = end, calls[-20:]
        _write(state_path(inp.get("session_id")), st)
        from .guard_post import on_post
        for i, step in enumerate(steps):
            on_post({**{k: inp[k] for k in ("session_id", "cwd", "_agent") if k in inp}, **step, "tool_use_id": f"web-{end}-{i}"})
        return bool(steps)
    return False
