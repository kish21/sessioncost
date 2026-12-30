"""Copilot Chat inside VS Code: the same hooks file as Copilot CLI, another form (read in the code of VS Code's own Copilot
extension 0.79.0 on 2026-12-26; seen in a live chat on 2026-12-28).

- a step comes as {hook_event_name: "PreToolUse", session_id, cwd, tool_name, tool_input, tool_use_id}
- the decision is read from hookSpecificOutput only: Copilot CLI's top-level permissionDecision is ignored without a word
- an MCP tool is called mcp_<server>_<tool>: the server's name in small letters, anything but a-z 0-9 _ . - as "_", cut to
  13 characters; a second server with the same short name gets a 2 behind it (read in VS Code's own code, 2026-12-26)"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

_SHORT = 13             # what VS Code leaves of a server's name: 18 characters with "mcp_" before it and "_" after it


def _user_folder() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return Path.home() / "Library" / "Application Support" if sys.platform == "darwin" else Path.home() / ".config"


def mcp_configs(cwd: str) -> dict[str, dict]:
    """{name: config} of the MCP servers set up for VS Code: the project's and the user's mcp.json. Never started here
    (`_held`): VS Code asks the user first, and a config may name values only VS Code can fill in."""
    out = {}
    files = [(Path(cwd) / ".vscode" / "mcp.json", {"_project": True})] if cwd else []
    for f, more in files + [(_user_folder() / app / "User" / "mcp.json", {}) for app in ("Code", "Code - Insiders")]:
        try:
            text = f.read_text(encoding="utf-8-sig")
            # VS Code allows comments and a comma after the last entry; an address (https://) in quotes stays
            text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
            text = re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", text)
            found = json.loads(text).get("servers")
        except (OSError, ValueError, AttributeError):
            continue
        for n, c in found.items() if isinstance(found, dict) else ():
            if isinstance(c, dict):
                out.setdefault(n, {**c, "_from": "vscode", "_held": True, **more})
    return out


def mcp_name(name: str, cwd: str) -> str:
    """mcp_<server>_<tool> as mcp__<server>__<tool>. Both parts may hold a "_", so the servers set up here decide, the
    longest name first; none fits (an extension's own server): the first part."""
    from .guard_inventory import mcp_servers
    rest, best = name[4:], ("", "")
    for n in mcp_servers(cwd, "copilot"):
        short = re.sub(r"[^a-z0-9_.-]+", "_", n.lower())[:_SHORT]
        m = re.match(rf"(?:{re.escape(short)}|{re.escape(short[:_SHORT - 1])}[2-9])_(?=.)", rest)
        if m and len(m.group(0)) > len(best[0]):
            best = (m.group(0), n)
    server, tool = (best[1], rest[len(best[0]):]) if best[0] else rest.split("_", 1)
    return f"mcp__{server}__{tool}"


# VS Code's own browser: each of these answers with the page as it then is (a real chat, 2026-12-28)
_BROWSER = {"openBrowserPage", "navigatePage", "readPage", "clickElement", "typeInPage", "hoverElement", "dragElement",
            "handleDialog", "screenshotPage", "runPlaywrightCode"}
_PAGE_URL = re.compile(r"^\s*URL:\s*(\S+)", re.M)


def page(name: str, args, event: str, result: str) -> str | None:
    """The address of the page a browser step opens or came back with; None when it is no such step, or not known yet.
    Only what VS Code writes above the page itself is read: a page could name another address. A step that acts on a page
    (a click, typing, a script) stays that step before it runs, also with an address in its arguments."""
    from .risk_agents import VSCODE_ACTS
    if name not in _BROWSER or not isinstance(args, dict):
        return None
    if event == "post" and (m := _PAGE_URL.search(str(result or "").split("Snapshot:", 1)[0])):
        return m.group(1)
    if name in VSCODE_ACTS:
        return "" if event == "post" else None
    return str(args.get("url") or "") or ("" if event == "post" else None)


def step(name: str, args, cwd: str = ""):
    """(name, arguments) of a VS Code step, in a form the Copilot table knows."""
    if not isinstance(args, dict):
        return name, args
    path = args.get("filePath") or args.get("path") or ""
    if name == "apply_patch" and isinstance(args.get("input"), str):
        return name, args["input"]
    if name == "create_and_run_task" and isinstance(args.get("task"), dict):
        t = args["task"]                      # a task may hold another command for one system: each is looked at
        forms = [t, *(t[k] for k in ("windows", "osx", "linux") if isinstance(t.get(k), dict))]
        words = lambda f: f["args"] if isinstance(f.get("args"), list) else []
        lines = [" ".join(str(x) for x in (f.get("command") or t.get("command") or "", *words(f))) for f in forms]
        return "run_in_terminal", {"command": "\n".join(dict.fromkeys(lines))}
    if name == "edit_notebook_file":
        code = args.get("newCode")
        return "insert_edit_into_file", {"filePath": path, "code": "\n".join(map(str, code)) if isinstance(code, list) else code or ""}
    if name == "view_image":
        return "view", {"path": path}
    if name.startswith("mcp_") and not name.startswith("mcp__") and name.count("_") > 1:
        return mcp_name(name, cwd), args
    return name, args


def result(inp: dict) -> str:
    """What a step gave back, as text."""
    r = inp.get("tool_response")
    return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) if r is not None else ""


def answer(event: str, hs: dict) -> str:
    """One answer both read: Copilot CLI its top level, VS Code hookSpecificOutput."""
    if event == "pre" and hs.get("permissionDecision") in ("deny", "ask"):
        said = {k: hs.get(k) or "" for k in ("permissionDecision", "permissionDecisionReason")}
        return json.dumps({**said, "hookSpecificOutput": {"hookEventName": "PreToolUse", **said}})
    # after a step: a warning about what it brought in. What a hook answers to your own message is dropped by Copilot
    name = {"session-start": "SessionStart", "post": "PostToolUse"}.get(event)
    if name and (ctx := hs.get("additionalContext")):
        return json.dumps({"additionalContext": ctx, "hookSpecificOutput": {"hookEventName": name, "additionalContext": ctx}})
    return ""                                       # nothing to say: Copilot's own permissions decide
