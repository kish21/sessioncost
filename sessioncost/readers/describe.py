"""One Claude Code tool call in plain words. On its own, so the live guard can use it at every step without loading the
report's data model."""
from __future__ import annotations

import json
import re

from ._util import clean_cmd

KINDS = {
    "Read": "read", "NotebookRead": "read",
    "Grep": "search", "Glob": "search", "LS": "search", "ToolSearch": "search",
    "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit",
    "Write": "write",
    "Bash": "command", "PowerShell": "command", "BashOutput": "command", "KillShell": "command",
    "Monitor": "command", "TaskStop": "command",
    "WebSearch": "web", "WebFetch": "web",
    "Agent": "helper", "Task": "helper", "SendMessage": "helper",
    "AskUserQuestion": "question", "ExitPlanMode": "question",
    "Skill": "skill", "TodoWrite": "plan", "TaskCreate": "plan", "TaskUpdate": "plan",
}


def short(s: str, n: int = 160) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _name(p) -> str:
    return str(p or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def describe(tool: str, inp: dict) -> tuple[str, str, str]:
    """(kind, plain-words label, target) for one tool use."""
    kind = KINDS.get(tool, "other")
    f = inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or ""
    if kind == "read":
        return kind, f"read `{_name(f)}`", str(f)
    if tool == "Write":
        return kind, f"wrote `{_name(f)}`", str(f)
    if kind == "edit":
        return kind, f"edited `{_name(f)}`", str(f)
    if kind == "search":
        q = inp.get("pattern") or inp.get("query") or f
        return kind, f"searched for `{short(q, 50)}`", str(q)
    if kind == "command":
        c = str(inp.get("command") or inp.get("description") or "")
        return kind, f"ran `{clean_cmd(c)}`" if c else f"used {tool}", c
    if tool == "WebSearch":
        return kind, f"searched the web: {short(inp.get('query'), 60)}", str(inp.get("query") or "")
    if tool == "WebFetch":
        return kind, f"opened a web page: {short(inp.get('url'), 60)}", str(inp.get("url") or "")
    if kind == "helper":
        d = inp.get("description") or inp.get("subagent_type") or ""
        return kind, f"started a helper: {short(d, 60)}", str(d)
    if kind == "question":
        n = len(inp.get("questions") or []) or 1
        return kind, (f"asked you {n} question{'s' if n > 1 else ''}" if tool == "AskUserQuestion"
                      else "showed you a plan to approve"), ""
    if kind == "skill":
        args = f" ({short(inp.get('args'), 40)})" if inp.get("args") else ""     # "high": skill-cost reads the effort
        return kind, f"loaded the skill `{inp.get('skill', '')}`{args}", str(inp.get("skill") or "")
    if kind == "plan":
        return kind, "updated its to-do list", ""
    if tool.startswith("mcp__"):          # the arguments, so the watch list can check them (a key in a body, a path)
        return "other", f"used {tool.split('__')[-1]} ({tool.split('__')[1]})", json.dumps(inp, ensure_ascii=False)[:4000]
    return kind, f"used {tool}", ""
