"""Windows: uninstall run by a Python that sits inside SessionCost's own folder (the editor extension, npx)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def remove_around(p: Path, own: Path, keep: Path | None) -> list[str]:
    """Everything in `p` but `own` goes (into `keep` first, for a backup). What could not go."""
    from .uninstall import _delete_path, _is_link_or_junction
    failed = []
    for child in sorted(p.iterdir()):
        if child == own:
            continue
        if child in own.parents:
            failed += remove_around(child, own, keep and keep / child.name)
            continue
        try:
            if keep is not None and not _is_link_or_junction(child):
                keep.mkdir(parents=True, exist_ok=True)
                shutil.move(str(child), str(keep / child.name))
            else:
                _delete_path(child)
        except OSError as e:
            failed.append(f"{child} ({e.strerror or e})")
    return failed


def after_exit(own: Path, top: Path) -> None:
    """Windows: a small hidden command removes `own` once this program has ended (tries for about 30 seconds), then the
    folders above it up to `top`, only when they are empty."""
    system = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32"
    ups = [d for d in own.parents if d == top or top in d.parents]
    if any(c in str(own) for c in '%"'):
        raise OSError(f"delete {own} by hand")
    script = (f'for /l %i in (1,1,30) do @if exist "{own}" ("{system / "ping.exe"}" -n 2 127.0.0.1 >nul & rd /s /q "{own}")'
              + "".join(f' & rd "{d}"' for d in ups))
    subprocess.Popen(f'"{system / "cmd.exe"}" /d /s /c "{script}"', cwd=str(top.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
