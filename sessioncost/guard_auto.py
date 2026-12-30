"""After each answer: the auto report build and the live fix tip."""
from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

from .guard_store import _locked, _read, _safe_id, _write, fix_auto_on, home

AUTO_GAP_S = 60       # auto mode: at most one report build a minute per chat
AUTO_KEEP_S = 2 * 86400   # a chat the guard is not on for: when its report was last built, kept two days in auto.json


def reports_on() -> bool:
    """Reports after each answer (#14): on unless you turned them off (`sessioncost auto off`)."""
    return _read(home() / "config.json", {}).get("auto", True) is not False


def _fix_auto() -> bool:
    """`sessioncost fix auto on`: after each answer, look for new token waste; the next reply lists it (fixer.py)."""
    return fix_auto_on(_read(home() / "config.json", {}))


# The to-do list reaches the agent where its hooks can add text for the model, and only at the start of a reply
# (the agent is told to say it as the reply's last line):
# Claude Code and Codex at the user's next message (UserPromptSubmit additionalContext); Antigravity before the first
# model call of a turn (PreInvocation injectSteps, antigravity.google/docs/hooks); Cursor and Copilot drop what a
# prompt hook answers (cursor.com/docs/hooks, docs.github.com hooks-configuration), so there it comes when the next
# chat starts (sessionStart additional context).
TIP_EVENTS = {"claude": ("prompt", "session-start"), "codex": ("prompt", "session-start"),
              "cursor": ("session-start",), "copilot": ("session-start",), "antigravity": ("invocation",)}


def _fix_tip(event: str, inp: dict, raw: dict, agent: str) -> str:
    if event not in TIP_EVENTS.get(agent, ()):
        return ""
    from . import fixer, unsafe_code, update_notice
    sid = str(inp.get("session_id") or "")
    code = unsafe_code.take(sid)              # unsafe code written earlier in this chat (unsafe_code.py)
    cwd = fixer.start_folder(sid, str(inp.get("cwd") or ""))    # the project: where the chat started, not where it is now
    if agent == "antigravity":                # runs before every model call: once per user message
        said = str(inp.get("prompt") or "")   # guard_agents._agy_in found it, under any of its names
        tip = fixer.tip(sid, cwd, prompt=said, turn=hashlib.sha1(said.encode()).hexdigest()[:16], agent=agent)
    else:
        tip = fixer.tip(sid, cwd, prompt=str(inp.get("prompt") or ""), start=event == "session-start", agent=agent)
    # a newer SessionCost is out. Not in a Cursor chat without a folder: Cursor starts several hidden ones as it opens,
    # and the first used the day's notice before the user's real chat (owner, 2026-12-21)
    hidden = agent == "cursor" and not str(inp.get("cwd") or "")
    news = update_notice.take(event, sid, agent) if _fix_auto() and not hidden else ""
    return "\n\n".join(x for x in (code, tip, news) if x).strip()


def _with_tip(event: str, out: dict | None, tip: str, agent: str) -> dict | None:
    if not tip:
        return out
    out = dict(out or {})
    hs = dict(out.get("hookSpecificOutput") or {"hookEventName": "SessionStart" if event == "session-start"
                                                 else "UserPromptSubmit"})
    hs["additionalContext"] = (str(hs.get("additionalContext") or "") + "\n\n" + tip).strip()
    out["hookSpecificOutput"] = hs
    return out


def cursor_carry(event: str, inp: dict, out: dict | None) -> dict | None:
    """What Cursor's after-step hook answers goes to the agent only, so for the user an injection warning found there is kept
    and goes out as `late` with the chat's next step (outside review 12-25). A message shows a line only when it is
    stopped, so the warning stays kept after one (review 2026-12-29)."""
    p, sid = home() / "cursor_lines.json", _safe_id(inp.get("session_id"))
    if not p.exists() and not (event == "post" and (out or {}).get("systemMessage")) and not inp.get("_said"):
        return out
    with _locked(p):                          # all chats share the file
        if event == "post" and (line := (out or {}).get("systemMessage")):
            kept = {k: v for k, v in _read(p, {}).items() if k != sid}
            _write(p, dict(list(kept.items())[-50:]) | {sid: line})
        elif event in ("pre", "read", "prompt"):
            line = (kept := _read(p, {}) if p.exists() else {}).pop(sid, None)
            if line and event != "prompt":
                _write(p, kept)
            said = inp.get("_said") if event == "prompt" else ""     # what a switch in your own message did
            if late := " ".join(x for x in (line, said, (out or {}).get("late")) if x):
                return {**(out or {}), "late": late}
        return out


def agy_carry(event: str, inp: dict, out: dict | None) -> dict | None:
    """Antigravity's after-step hook can only replace the step's result (antigravity.google/docs/hooks), so a line found there
    is kept and goes in with the chat's next model call."""
    p, sid = home() / "agy_lines.json", _safe_id(inp.get("session_id"))
    line = (out or {}).get("systemMessage") if event == "post" else ""
    if not line and (event != "invocation" or not p.exists()):
        return out
    with _locked(p):                          # all chats share the file
        kept = _read(p, {})
        before = kept.pop(sid, "")
        if line:
            _write(p, dict(list(kept.items())[-50:]) | {sid: " ".join(x for x in (before, line) if x)})
        elif before:
            _write(p, kept)
            return {**(out or {}), "systemMessage": " ".join(x for x in (before, (out or {}).get("systemMessage")) if x)}
    return out


def codex_carry(event: str, inp: dict, out: dict | None) -> dict | None:
    """Codex shows no hook line, so a Stop hook's line (the report's path, the guard's count) reached nobody (a Mac
    user, 2026-11-19). It is kept, and at the chat's next message the agent is given it to say in its reply."""
    p, sid = home() / "codex_lines.json", _safe_id(inp.get("session_id"))
    if event not in ("stop", "prompt"):
        return out
    with _locked(p):                          # all chats share the file
        if event == "stop" and (line := (out or {}).get("systemMessage")):
            kept = {k: v for k, v in _read(p, {}).items() if k != sid}
            _write(p, dict(list(kept.items())[-50:]) | {sid: line})
        elif event == "prompt" and (line := (kept := _read(p, {})).pop(sid, None)):
            _write(p, kept)
            return _with_tip(event, out, "SessionCost: after your last answer, this line could not be shown to the user. "
                                         f'Put it in this reply, as written, as a quote block (begin it with "> "): {line}',
                             "codex")
        return out


def _auto_report(inp: dict, st: dict) -> str:
    """Auto mode: build this chat's report in the background after each answer (never waits for it). The first
    time in a chat it returns a line naming where the report is."""
    import subprocess
    reports, fix = reports_on(), _fix_auto()
    if not (reports or fix) or time.time() - st.get("report_at", 0) < AUTO_GAP_S:
        return ""
    st["report_at"] = time.time()
    tp = str(inp.get("transcript_path") or "")
    target = tp if tp and os.path.isfile(tp) and tp.endswith((".jsonl", ".db")) else "last"
    from .names import starter
    run = [str(starter())]
    # --live: also write this chat's to-do list (fix auto), and build the report only when reports are on
    from .chat_store import start_folder
    cwd = start_folder(str(inp.get("session_id") or ""), str(inp.get("cwd") or ""))
    cmd =[sys.executable, *run, target, "--no-open", *(["--project", cwd] if cwd else []),
           *(["--live"] if fix else [])]
    # no window, never "detached": there a virtual environment's python.exe opens a visible one (Cursor, 2026-12-28)
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, creationflags=flags, start_new_session=os.name != "nt")
    except OSError:
        return ""
    if st.get("report_told") or not reports:
        return ""
    st["report_told"] = True
    from .locate import session_id            # the report is named by the chat's id; Codex's log has a date in front of it
    where = Path(os.environ.get("SESSIONCOST_DIR") or Path.home() / ".sessioncost") / "reports" / (f"{session_id(Path(target))}.html" if target != "last" else "")
    # a file:/// address: chat panels and terminals make it a link to click; a bare path has to be copied
    return f"SessionCost report (updated after each answer): {where.resolve().as_uri()}"


def _report_unguarded(inp: dict) -> dict | None:
    """A chat the guard is not on for: only its report after each answer, timed in auto.json (one entry a chat)."""
    if not (reports_on() or _fix_auto()):
        return None
    p, sid, now = home() / "auto.json", _safe_id(inp.get("session_id")), time.time()
    done = {k: v for k, v in _read(p, {}).items() if isinstance(v, dict) and now - v.get("at", 0) < AUTO_KEEP_S}
    st = {"report_at": done.get(sid, {}).get("at", 0), "report_told": done.get(sid, {}).get("told", False)}
    line = _auto_report(inp, st)
    if st["report_at"] != done.get(sid, {}).get("at", 0):
        done[sid] = {"at": st["report_at"], "told": st.get("report_told", False)}
        _write(p, done)
    return {"systemMessage": line} if line else None
