"""One file of a fix: written whole or not at all, put back, and whether the user changed it since."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .chat_store import _again
from .fixer_store import _sha


def put(p: Path, data: bytes) -> None:
    """The whole file or nothing; into the file itself when the path is a link to it (dotfiles kept elsewhere)."""
    p = p.resolve() if p.is_symlink() else p
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        if p.exists():
            shutil.copymode(p, tmp)
        _again(lambda: os.replace(tmp, p))
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def back(e: dict, folder: Path, only: str = "") -> str:
    """One file as it was before the fix; what was done, in words. `only`: just when the file is the one with this hash."""
    p = Path(e["path"])
    if only and (not p.is_file() or _sha(p.read_bytes()) != only):
        said = ""
    elif e.get("existed"):
        put(p, (folder / e["backup"]).read_bytes())
        return f"  - put back {p.as_posix()}"
    else:
        p.unlink()
        said = f"  - removed {p.as_posix()} (SessionCost had made it)"
    for d in e.get("made_dirs", []) if not e.get("existed") else []:
        try:
            Path(d).rmdir()                  # only when empty: anything you put there stays
        except OSError:
            break
    return said


def edited(e: dict, folder: Path, pending: bool) -> bool:
    """The file is not what SessionCost wrote. A fix cut off half-way (`pending`): a file it had not reached yet is not edited."""
    p = Path(e["path"])
    now = p.read_bytes() if p.is_file() else None
    if now is not None and _sha(now) == e.get("written_sha256"):
        return False
    return not (pending and now == ((folder / e["backup"]).read_bytes() if e.get("existed") else None))
