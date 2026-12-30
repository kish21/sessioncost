"""Cursor's hooks turned into the Claude Code shape the handlers read (docs.grok.com/build/agents-window/hooks, read
2026-12-26). Its docs name the tools Shell, Read, Write, Grep, Delete, Task and MCP:<tool>, not the ones for the web, so
those are matched by the words in their names; not yet seen in a live chat."""
from __future__ import annotations

import hashlib
import json
import re

CURSOR_GATES = {"beforeShellExecution", "beforeMCPExecution", "beforeReadFile", "preToolUse"}
_WEB_NAMES = "[A-Za-z_]*(?:[Ww]eb|[Ff]etch|[Uu]rl|[Bb]rowser)[A-Za-z_]*"
_WEB = re.compile(_WEB_NAMES)
BEFORE = f"Write|Edit|MultiEdit|StrReplace|Delete|Grep|{_WEB_NAMES}"      # the others have hooks of their own
AFTER = f"Read|Grep|Task|Write|Edit|MultiEdit|StrReplace|{_WEB_NAMES}"    # an edit: unsafe code in it, and a fair new try


def _cursor_file(name: str, ti) -> tuple[str, dict]:
    """Cursor's Write and Delete (docs.grok.com/build/agents-window/hooks, 2026-12-25). Their fields are not documented, so
    the usual names are read, and a form not seen before counts as new text as a whole."""
    from .guard_agents import _each, _edit, _fields
    ti = _fields(ti)
    path = next((ti[k] for k in ("file_path", "path", "target_file", "filePath") if isinstance(ti.get(k), str)), "")
    if _WEB.fullmatch(name):
        if re.search(r"search", name, re.I) and not ti.get("url"):
            return "WebSearch", {"query": str(next((ti[k] for k in ("query", "search_term", "q") if ti.get(k)), "") or json.dumps(ti))}
        return "WebFetch", {"url": _each(ti.get("url") or ti.get("urls")) or json.dumps(ti)}
    if name == "Grep":                        # what it shows is not said: taken as the lines themselves
        return "Grep", {**ti, "path": str(ti.get("path") or path), "output_mode": ti.get("output_mode") or "content",
                        **({"-i": True} if ti.get("case_insensitive") or ti.get("caseInsensitive") else {})}
    if name == "Read":
        return "Read", {**ti, "file_path": path}
    if name == "Delete":
        return "Bash", {"command": f'rm -r "{path}"' if path else f"rm {json.dumps(ti)}"}      # the path can be a folder
    text = next((ti[k] for k in ("content", "contents", "file_text", "text") if isinstance(ti.get(k), str)), None)
    if text is not None:
        return "Write", {"file_path": path, "content": text}
    many = ti["edits"] if isinstance(ti.get("edits"), list) and all(isinstance(e, dict) for e in ti["edits"]) else [ti]
    said = lambda e, *names: next((e[k] for k in names if isinstance(e.get(k), str)), None)
    return "Edit", _edit(path, [(said(e, "old_string", "old_str", "oldText"), said(e, "new_string", "new_str", "newText")) for e in many], ti)


def _cursor_in(inp: dict) -> tuple[str, dict]:
    from .guard_agents import _exit_code, _failed, _fields
    ev = str(inp.get("hook_event_name") or "")
    roots = inp.get("workspace_roots") or [""]
    base = {"session_id": inp.get("conversation_id") or inp.get("session_id") or "cursor",
            "cwd": inp.get("cwd") or (roots[0] if isinstance(roots, list) and roots else ""), "_agent": "cursor"}
    tid = lambda x: f"{inp.get('generation_id', '')}:{hashlib.sha1(json.dumps(x, sort_keys=True).encode()).hexdigest()[:12]}"
    if ev in ("beforeShellExecution", "afterShellExecution"):
        ti = {"command": str(inp.get("command") or "")}
        code = _exit_code(inp) if ev.startswith("after") else 0        # counted when Cursor sends it (its docs: not read)
        # `cwd` is the folder this one command runs in: the project stays the opened folder ("/c:/work" on Windows)
        if root := re.sub(r"^/(?=[A-Za-z]:)", "", str(roots[0] or "")) if isinstance(roots, list) and roots else "":
            base = {**base, "cwd": root, **({"_dir": str(inp["cwd"])} if inp.get("cwd") else {})}
        return ("pre" if ev.startswith("before") else "post"), {**base, "tool_name": "Bash", "tool_input": ti, "tool_use_id": tid(ti),
                                                                 "tool_response": inp.get("output") or inp.get("stdout") or "",
                                                                 **(_failed(code) if code else {})}
    if ev in ("beforeMCPExecution", "afterMCPExecution"):
        name = f"mcp__{inp.get('mcp_server_name') or 'server'}__{inp.get('tool_name') or 'tool'}"
        ti = _fields(inp.get("tool_input"))   # Cursor may send the arguments as JSON text
        resp = next((inp[k] for k in ("result_json", "result", "tool_output", "output") if k in inp), "")
        return ("pre" if ev.startswith("before") else "post"), {**base, "tool_name": name, "tool_input": ti, "tool_use_id": tid(ti),
                                                                 "tool_response": resp}
    if ev == "beforeReadFile":
        ti = {"file_path": str(inp.get("file_path") or "")}
        return "read", {**base, "tool_name": "Read", "tool_input": ti, "tool_use_id": tid(ti), "tool_response": inp.get("content") or ""}
    if ev == "preToolUse":                    # file changes only (the matcher): the rest has hooks of its own
        tool, ti = _cursor_file(str(inp.get("tool_name") or ""), inp.get("tool_input"))
        return "pre", {**base, "tool_name": tool, "tool_input": ti, "tool_use_id": tid(ti), "_no_ask": True}
    if ev == "postToolUse":                   # what a page, a search, a read or a helper gave back
        name = str(inp.get("tool_name") or "")
        if not re.fullmatch(AFTER, name):     # a command, an MCP tool and an edit have hooks of their own
            return "", base
        tool, ti = _cursor_file(name, inp.get("tool_input")) if name != "Task" else ("Task", _fields(inp.get("tool_input")))
        return "post", {**base, "tool_name": tool, "tool_input": ti, "tool_use_id": tid(ti), "tool_response": inp.get("tool_output") or ""}
    if ev == "beforeSubmitPrompt":            # your message: the turn's checkpoint ("allow it", untrusted content reset)
        return "prompt", {**base, "prompt": str(inp.get("prompt") or "")}
    return {"sessionStart": "session-start", "stop": "stop", "sessionEnd": "end"}.get(ev, ""), base
