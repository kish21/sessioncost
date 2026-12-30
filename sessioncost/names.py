"""The names users type, in one place: a rename changes this file only (owner 2026-11-09). Skill folders, their
`name:` lines, the README, the help site and the tests are text the agents and people read, so they are renamed by
search and replace."""

import json
import os
import re
from pathlib import Path

GUARD_CMD = "liveguard"              # /liveguard: the live guard's on, off, strict and allow command
OLD_GUARD_CMDS = ("livesession",)    # earlier names: `sessioncost setup` removes their skills

# <python> -S <folder>/guard.py hook pre claude: the guard's own command, whatever the folder it runs from is called.
# A hook.py is ours only in a sessioncost folder: the name is common, and a user's own hook is never taken out
_EVENT = r"(?:session-start|prompt|pre|post|fail|stop|end|gate|note|invocation)"
_AGENT = r"(?:claude|codex|cursor|antigravity|copilot)"
_OUR_HOOK = re.compile(rf"[\\/]guard\.py[\\\"']*\s+hook\s+{_EVENT}\s+{_AGENT}\b|(?:sessioncost|SESSIO~\d)[\\/]+hook\.py[\\\"']*\s+hook\s|"
                       rf"(?:sessioncost|SESSIO~\d)[^\n;&|]*?[\\\"']*\s+hook\s+{_EVENT}(?:\s+{_AGENT}\b|[\\\"'\s]*(?=$|[\\\"',;&|}}]))", re.I)


def starter() -> Path:
    """The file that starts this copy of SessionCost, never `-m sessioncost`, which looks in the open project first: run.py
    of the repo or a plugin, or the installed package's own. A run.py beside installed packages belongs to someone else."""
    here = Path(__file__).resolve().parent
    beside = here.parent / "run.py"
    return beside if here.parent.name not in ("site-packages", "dist-packages") and beside.is_file() else here / "run.py"


def our_hook(text: str) -> bool:
    """This hook command, entry or hooks file (as text) holds the guard's own hook."""
    return bool(_OUR_HOOK.search(text))


def without_ours(entries: list) -> list:
    """An event's hook entries without the guard's own; a hook of the user's in the same group stays."""
    out = []
    for e in entries:
        if isinstance(e, dict) and isinstance(e.get("hooks"), list):
            left = [h for h in e["hooks"] if not our_hook(json.dumps(h))]
            if left or not e["hooks"]:
                out.append({**e, "hooks": left})
        elif not our_hook(json.dumps(e)):
            out.append(e)
    return out


def claude_dir(home: Path | None = None) -> Path:
    """Claude Code's folder: CLAUDE_CONFIG_DIR when it is set (Claude Code reads its settings, skills and plugins there),
    else ~/.claude. `home`: another user folder, which that setting says nothing about."""
    own = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(own).expanduser() if own and (home is None or home == Path.home()) else (home or Path.home()) / ".claude"


def agent_dir(folder: str, home: Path | None = None) -> Path:
    """An agent's folder by its usual name (".codex"): where CLAUDE_CONFIG_DIR, CODEX_HOME or COPILOT_HOME moved it, else
    in the home folder. `home`: as for claude_dir."""
    if folder == ".claude":
        return claude_dir(home)
    moved = {".codex": "CODEX_HOME", ".copilot": "COPILOT_HOME"}.get(folder)
    own = os.environ.get(moved) if moved else None
    return Path(own).expanduser() if own and (home is None or home == Path.home()) else (home or Path.home()) / folder
