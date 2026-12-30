"""`sessioncost startup`: what a new chat in this project sends before you say a word: rules files, MCP servers, skills and
the agent's own part, and which servers and skills the last chats left unused. No model, nothing started, nothing changed.

Rules files are measured as they are now. Servers and skills are measured from the last chats, because only a running
server knows its tools: this command never starts one. An agent that does not log a size gets "size not known"."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import locate, readers, rules
from .fixer_trim import BIG_SECTION, section_tokens
from .fixes.common import tok
from .fixes.unused_skills import OWN, used_skills
from .fixes.unused_tools import AGENT_OWN, _loose, server_name, server_of

NAMES = {"claude-code": "Claude Code", "codex": "Codex", "cursor": "Cursor", "antigravity": "Antigravity",
         "copilot": "Copilot CLI", "copilot-vscode": "Copilot in VS Code"}
CHATS = 5                    # the last chats looked at for what was used
READ_S = 6.0                 # no further chat is opened after this long: the newest ones count most
SKILLS_SHOWN = 8


def recent(project, agent: str | None, want: int = CHATS) -> tuple[str, list]:
    """(the agent, its newest chats here). No agent named: the one of the newest chat."""
    out: list = []
    end = time.monotonic() + READ_S
    for _, path in locate.sessions(project):
        if len(out) >= want or (out and time.monotonic() > end):
            break
        try:
            s = readers.read(path)
        except Exception:                     # one chat that cannot be read never stops the check
            continue
        if not s.calls or (agent and s.agent != agent):
            continue
        agent = s.agent
        out.append(s)
    return agent or "claude-code", out


def _rules(agent: str, project, logged, home) -> list[dict]:
    """The files sent in every chat: SessionCost's own list for the agent, and others the newest chat names."""
    known = {os.path.normcase(os.path.realpath(p)) for _, p in rules.files(agent, str(project), home)}
    out = [{"name": f["name"], "tokens": f["tokens"]} for f in rules.check(agent, str(project), home)["files"]
           if f["every_call"]]
    for part in logged.setup.files if logged else []:
        p = Path(part.what) if Path(part.what).is_absolute() else Path(project) / part.what
        if os.path.normcase(os.path.realpath(p)) not in known and p.is_file():
            out.append({"name": p.name, "tokens": tok(part.chars)})
    return sorted(out, key=lambda x: -x["tokens"])


def _servers(agent: str, chats: list, logged, configured: list[str]) -> list[dict]:
    """Each connected server: its tokens in the newest chat that logs them (None: not known) and whether a chat used it
    (None: not known; only Claude Code's log names the server of every tool, so only there "not used" is certain)."""
    size: dict[str, int] = {}
    for t in logged.setup.tools if logged else []:
        if sv := server_of(t.what):
            size[sv] = size.get(sv, 0) + tok(t.chars)
    for ad in logged.added if logged else []:         # announced after the first call: sent from then on
        each = [server_of(n) for n in ad.tools] if ad.kind == "tools" else ad.servers if ad.kind == "instructions" else []
        for sv in filter(None, each):
            size[sv] = size.get(sv, 0) + tok(ad.chars // len(each))
    used = {_loose(server_of(a.tool)) for s in chats for a in s.actions() if server_of(a.tool)}
    out, seen = [], set()
    for sv in [*size, *configured]:
        key = _loose(sv)
        if key in AGENT_OWN or any(key == k or (len(key) > 3 and k.endswith(key)) for k in seen):
            continue                          # the editor's own bridge; a plugin's server under its longer name
        seen.add(key)
        out.append({"name": server_name(sv), "tokens": size.get(sv),
                    "used": (any(key == u or key in u or u in key for u in used)
                             if chats and agent == "claude-code" else None)})
    return sorted(out, key=lambda x: -(x["tokens"] or 0))


def collect(project, agent: str | None = None, home: Path | None = None, want: int = CHATS) -> dict:
    from .guard_inventory import mcp_servers
    agent, chats = recent(project, agent, want)
    logged = next((s for s in chats if s.setup.parts or s.setup.tools), None)
    try:
        configured = list(mcp_servers(str(project), {"claude-code": "claude"}.get(agent, agent)))   # reads settings only
    except Exception:
        configured = []
    skilled = next((s for s in chats if s.setup.skills), None)
    used = set().union(*(used_skills(s) for s in chats)) if chats else set()
    servers = _servers(agent, chats, logged, configured)
    own = 0
    if logged:                                # the rest: system prompt, the agent's own tools, its lists
        parts = [p for p in logged.setup.parts if not p.what.lower().startswith(("instruction files", "skill list"))]
        own = max(0, sum(tok(p.chars) for p in parts)
                  - sum(tok(t.chars) for t in logged.setup.tools if server_of(t.what)))
    skills = [{"name": k.what, "tokens": tok(k.chars), "used": bool({k.what, k.what.split(":")[-1]} & (used | OWN))}
              for k in (skilled.setup.skills if skilled else [])]
    return {"agent": agent, "project": str(project), "chats": len(chats), "sizes_known": logged is not None,
            "rules": _rules(agent, project, logged, home), "sc_rules": section_tokens(project), "servers": servers,
            "skills": sorted(skills, key=lambda x: -x["tokens"]), "own": own}


def _t(n: int | None) -> str:
    from .fixer_store import _tok
    return "size not known" if n is None else f"~{_tok(n)}"


def render(d: dict) -> str:
    n = d["chats"]
    last = "last chat" if n == 1 else f"last {n} chats"
    parts = {k: sum(x["tokens"] or 0 for x in d[k]) for k in ("rules", "servers", "skills")}
    out = [f"Startup check: {NAMES.get(d['agent'], d['agent'])} in {Path(d['project']).name}. Nothing was started or changed."]
    if d["sizes_known"]:
        out.append(f"Every message sends about {_t(sum(parts.values()) + d['own'])[1:]} tokens before you say a word "
                   "(an estimate: 4 characters per token).")
    elif n:
        out.append(f"{NAMES.get(d['agent'], d['agent'])}'s saved chats do not say how big its own part, tools and skills "
                   "are: only the rules files are measured.")
    else:
        out.append("No earlier chat here, so only the rules files are measured. After one chat this shows more.")
    out.append(f"\nRules files, as they are now: {_t(parts['rules'])}")
    out += [f"  {_t(x['tokens'])}  {x['name']}" for x in d["rules"]] or ["  none"]
    out += [f"  SessionCost's rules in {name} are ~{size} tokens of that. To shorten them, say \"clean up my rules\"."
            for name, size in d["sc_rules"].items() if size > BIG_SECTION]
    if d["servers"]:
        out.append("\nMCP servers and connectors:")
        out += [f"  {_t(x['tokens'])}  {x['name']}" + (f" (not used in your {last})" if x["used"] is False else "")
                for x in d["servers"]]
    if d["skills"]:
        idle = [x for x in d["skills"] if not x["used"]]
        out.append(f"\nSkills: {_t(parts['skills'])} for {len(d['skills'])}; {len(idle)} not used in your {last}"
                   + (":" if idle else ""))
        out += [f"  {_t(x['tokens'])}  {x['name']}" for x in idle[:SKILLS_SHOWN]]
        if len(idle) > SKILLS_SHOWN:
            out.append(f"  and {len(idle) - SKILLS_SHOWN} more")
    if d["own"]:
        out.append(f"\nThe agent's own part (its instructions and tools): {_t(d['own'])}. You cannot change this.")
    idle_n = sum(1 for x in d["servers"] if x["used"] is False) + sum(1 for x in d["skills"] if not x["used"])
    if idle_n and n:
        out.append('\nTo switch off what you do not need, say "fix my token waste" in a chat (or type `sessioncost fix`).')
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="sessioncost startup",
                                 description="What a new chat in this project sends before you say a word, and what the "
                                             "last chats did not use. Reads files on this computer only; starts nothing.")
    ap.add_argument("--project", help="project folder (default: the current folder)")
    ap.add_argument("--agent", choices=sorted(NAMES), help="the agent to check (default: the one of the newest chat here)")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON")
    args = ap.parse_args(argv)
    project = Path(os.path.abspath(args.project or os.getcwd()))
    if not project.is_dir():
        print(f"sessioncost startup: no folder {project}", file=sys.stderr)
        return 2
    d = collect(project, args.agent)
    print(json.dumps(d, indent=2, ensure_ascii=False) if args.json else render(d))
    return 0
