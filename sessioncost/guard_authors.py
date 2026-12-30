"""Files you did not write (security review R10, 2026-12-22).

The guard treats the user's own project files gently: ordinary instructions in them stay silent, and the project's
own tests may hold attack text and hidden characters on purpose. A cloned repo's README, docs or tests were written
by someone else, so they get no such pass: git says who wrote them. A file whose history has an author other than
you (your git user.email or user.name) is judged like a web page.

Asked only when a result already shows signs, so ordinary reads cost nothing. Not a git repo, an untracked file, git
missing or slow, or no git identity set: the file counts as yours, as before.
"""
from __future__ import annotations

import os


def _me(cwd: str) -> tuple[set[str], set[str]]:
    from .guard_checks import _git
    # your global identity only: a repo's own config could claim its author is you (outside review 12-22)
    return ({e.lower() for e in _git(cwd, "config", "--global", "user.email", own=True)},
            set(_git(cwd, "config", "--global", "user.name", own=True)))


def others_wrote(paths: list[str], cwd: str) -> bool:
    """Someone other than you wrote (part of) one of these project files; [cwd] means the whole repo."""
    from .guard_checks import _git, _repo_runs_programs
    from .guard_scan import native
    emails, names = _me(cwd)
    if not cwd or not (emails or names):
        return False
    if _repo_runs_programs(cwd):              # git is not asked there, so nobody can say the files are yours
        return True
    for p in paths or [cwd]:
        full = os.path.join(cwd, native(p))
        where = [] if os.path.normcase(os.path.abspath(full)) == os.path.normcase(os.path.abspath(cwd)) else ["--", full]
        for line in _git(cwd, "log", "-n", "200", "--format=%ae%x09%an", *where):
            email, _, name = line.partition("\t")
            if email.lower() not in emails and name not in names:
                return True
    return False
