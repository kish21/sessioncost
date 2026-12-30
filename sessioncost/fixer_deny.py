"""ignore-folders in Claude Code: beside the rule, a Read deny line per folder in the project's personal settings, so its
file tools cannot open them. Only for folders that never hold the project's own files; dist, build, coverage and the like
can be real work, so there the rule alone asks. Shell commands are not covered: that is what the rule is for."""
from __future__ import annotations

import json

INSTALLED = ("node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".tox")


def lines(folders: list[str]) -> list[str]:
    return [f"Read(./{f}/**)" for f in INSTALLED if f in folders]


def add(text: str | None, folders: list[str]) -> tuple[str | None, str]:
    """(the settings with the deny lines, or None: nothing to add; why they could not be added)."""
    want = lines(folders)
    if not want:
        return None, ""
    try:
        data = json.loads(text) if text and text.strip() else {}
    except ValueError:
        data = None
    perms = data.get("permissions", {}) if isinstance(data, dict) else None
    have = perms.get("deny", []) if isinstance(perms, dict) else None
    if not isinstance(have, list):            # not in the shape Claude Code reads: never overwritten
        return None, "the settings file is not in the form Claude Code uses"
    new = [x for x in want if x not in have]
    if not new:
        return None, ""
    data = {**data, "permissions": {**perms, "deny": have + new}}
    nl = "\r\n" if text and "\r\n" in text else "\n"
    return json.dumps(data, indent=2, ensure_ascii=False).replace("\n", nl) + nl, ""
