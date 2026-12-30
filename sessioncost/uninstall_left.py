"""What `sessioncost uninstall` leaves in place, said before it asks: the fixes in your own files."""
from __future__ import annotations

from pathlib import Path


def fixed_projects() -> list[str]:
    """The projects with a SessionCost fix that was not undone, by the notes the fixes keep."""
    from .fixer_store import base
    from .guard_store import _read
    out = []
    for f in sorted((base() / "fixes").glob("*.json")):
        note = _read(f, {})
        if isinstance(note, dict) and note.get("applied") and note.get("project") and Path(note["project"]).is_dir():
            out.append(str(note["project"]))
    return out


def fixes_text(backup: bool) -> str:
    """The lines about them, or "" when there are none."""
    projects = fixed_projects()
    if not projects:
        return ""
    copies = "The copies that undo them go into the backup." if backup else "The copies that undo them are removed with SessionCost."
    return ("Not removed: the rules and settings SessionCost's fixes put into your own files. " + copies +
            " To take them out, answer no and first run, once for each fix:\n" +
            "\n".join(f'  sessioncost fix --undo --project "{p}"' for p in projects))
