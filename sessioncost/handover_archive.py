"""The handover file keeps only the newest handover; older ones move to an archive file next to it (owner,
2026-12-22): a whole read of NEXT-SESSION.md had grown to ~57k tokens. One archive per project, at most KEEP
handovers in it; the user can delete it, after a yes. SessionCost moves the text itself: an agent doing it would
read the whole file, the very cost this saves."""
from __future__ import annotations

import fnmatch
from pathlib import Path

from .fixer_store import HANDOVER_END, HANDOVER_NAME, handover_file
from .whole_write import write_whole

ARCHIVE_NAME = "NEXT-SESSION-archive.md"
IGNORE_LINE = "NEXT-SESSION*.md"       # one .gitignore line covers the handover and its archive
KEEP = 20                              # handovers kept in the archive (owner, 2026-12-22)


def archive_file(project) -> Path:
    return Path(project) / ARCHIVE_NAME


def _blocks(text: str) -> tuple[list[str], str]:
    """The handovers (each up to and with its end line) and the text after the last one (the user's own notes, or
    old handovers written before the end line existed)."""
    blocks, cur = [], []
    for line in text.splitlines(keepends=True):
        cur.append(line)
        if line.strip() == HANDOVER_END:
            blocks.append("".join(cur))
            cur = []
    return blocks, "".join(cur)


def move_old(project) -> int:
    """Move every handover but the newest from the handover file to the top of the archive; keep the newest KEEP
    there. The user's own text after the last handover stays where it is. Returns how many were moved."""
    f, a = handover_file(project), archive_file(project)
    try:
        # a cloned project may bring either file as a link to a file of yours elsewhere: never written through (review 2026-12-29)
        here = Path(project).resolve()
        if not f.is_file() or any(p.is_symlink() or p.resolve().parent != here for p in (f, a)):
            return 0
        blocks, rest = _blocks(f.read_bytes().decode("utf-8"))       # bytes: the line ends stay as they are
        if len(blocks) < 2:
            return 0
        old_blocks, old_rest = _blocks(a.read_bytes().decode("utf-8")) if a.is_file() else ([], "")
        kept = (blocks[1:] + old_blocks)[:KEEP]
        write_whole(a, "".join(kept) + old_rest)    # the archive first: a stop in between doubles, never loses, a
        write_whole(f, blocks[0] + rest)            # handover. Whole or not at all: a full disk leaves the old file
        return len(blocks) - 1
    except (OSError, UnicodeDecodeError):
        return 0


def describe(project) -> str:
    a = archive_file(project)
    if not a.is_file():
        return f"No handover archive in {Path(project).as_posix()}."
    n = len(_blocks(a.read_text(encoding="utf-8", errors="replace"))[0])
    return (f"Handover archive: {a.as_posix()} ({n} older handover{'s' if n != 1 else ''}; the newest {KEEP} are kept). "
            f"{HANDOVER_NAME} keeps only the newest one.")


def delete(project) -> str:
    a = archive_file(project)
    if not a.is_file():
        return f"No handover archive in {Path(project).as_posix()}: nothing deleted."
    a.unlink()
    return f"Deleted {a.as_posix()}. {HANDOVER_NAME} (the newest handover) is untouched."


def unignored(lines: list[str]) -> bool:
    """A .gitignore (its lines) that does not keep the handover or its archive out of git."""
    pats = [x.strip().lstrip("/") for x in lines if x.strip() and not x.startswith("#")]
    return not all(any(fnmatch.fnmatch(name, p) for p in pats) for name in (HANDOVER_NAME, ARCHIVE_NAME))


def main(argv: list[str]) -> int:
    """`sessioncost fix handover-archive [--delete]` (the agent asks the user for a yes before --delete)."""
    import argparse
    import os
    ap = argparse.ArgumentParser(prog="sessioncost fix handover-archive",
                                 description="Show, or delete, the older handovers kept next to the handover file.")
    ap.add_argument("--delete", action="store_true", help="delete the archive (the newest handover stays)")
    ap.add_argument("--project", help="the project (default: the current folder)")
    args = ap.parse_args(argv)
    project = args.project or os.getcwd()
    print(delete(project) if args.delete else describe(project))
    return 0
