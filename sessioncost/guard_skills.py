"""Where each agent loads its skills from, and the fingerprints of what a chat in Codex, Cursor, Antigravity or
Copilot can load (guard_inventory.py does Claude Code's). Folders: each agent's own docs, read 2026-12-26; Cursor's
from its settings folder and what it shares with the others."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

OWN = ("sessioncost", "liveguard")            # setup writes these into the user's folder; each update changes them
_SKILL = re.compile(r"(?:^|[\\/\s'\"])skills[\\/](?:[^\\/\s'\"]+[\\/])?([^\\/\s'\"]+)[\\/]+SKILL\.md\b", re.I)


def _inside(folder: Path) -> list[Path]:
    try:
        return sorted(folder.iterdir()) if folder.is_dir() else []
    except OSError:                           # a folder you may not look into: the others still count
        return []


def skill_dirs(cwd: str, agent: str) -> list[Path]:
    """The folders the agent looks for skills in: the project's (from here up to its root), then yours."""
    from .readers.copilot import copilot_home
    home_, up = Path.home(), []
    for d in [Path(cwd), *Path(cwd).parents] if cwd else []:
        if d == home_:
            break
        up.append(d)
        if (d / ".git").exists():
            break
    else:
        up = up[:1]                           # no repository: this folder only
    project = {"codex": (".agents", ".codex"), "cursor": (".cursor", ".agents", ".claude", ".codex"),
               "antigravity": (".agents", ".agent"), "copilot": (".github", ".agents", ".claude")}.get(agent, ())
    codex = Path(os.environ.get("CODEX_HOME") or home_ / ".codex")
    gemini = home_ / ".gemini"
    plugins = gemini / "config" / "plugins"
    mine = {"codex": [codex], "cursor": [home_ / ".cursor", home_ / ".claude", codex], "copilot": [copilot_home()],
            "antigravity": [gemini / "config", gemini, gemini / "antigravity", gemini / "antigravity-cli",
                            *_inside(plugins)]}.get(agent)
    if mine is None:
        return []
    found = [d / name / "skills" for d in up for name in project] + [d / "skills" for d in (home_ / ".agents", *mine)]
    return [d for d in dict.fromkeys(found) if d.is_dir()]


def inventory(cwd: str, agent: str) -> dict[str, str]:
    """{"skill:name" | "mcp:name": sha256} for what a chat of this agent in this folder can load."""
    from .guard_inventory import _hash_dir, mcp_servers
    from .readers.copilot import copilot_home
    home_, out = Path.home(), {}
    setup = {home_ / ".claude", home_ / ".cursor", home_ / ".gemini" / "config", copilot_home(),
             Path(os.environ.get("CODEX_HOME") or home_ / ".codex")}          # where setup puts our own two
    for base in skill_dirs(cwd, agent):
        for d in _inside(base):
            if not (d / "SKILL.md").is_file() or (d.name in OWN and base.parent in setup):
                continue
            key, h = f"skill:{d.name}", _hash_dir(d)
            out[key] = hashlib.sha256((out[key] + h).encode()).hexdigest() if key in out else h   # the same name in two folders
    for name, conf in mcp_servers(cwd, agent).items():
        conf = {k: v for k, v in conf.items() if not k.startswith("_")}
        out[f"mcp:{name}"] = hashlib.sha256(json.dumps(conf, sort_keys=True, default=str).encode()).hexdigest()
    return out


def skill_read(a) -> str:
    """These agents have no tool for a skill: they open its SKILL.md. The inventory entry of that step ('' for none)."""
    if a.kind not in ("read", "command"):
        return ""
    m = _SKILL.search((a.target or "").replace("\\\\", "\\"))
    return f"skill:{m.group(1)}" if m else ""
