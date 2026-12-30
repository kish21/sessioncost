"""The project's .sessioncost-allow counts only once the user approved it (security review 2026-12-22).

Anyone can put this file in a repo. Read as the user's own, a cloned project's `secrets .env` or `pipe_to_shell *`
would let those steps through. So its rules apply only while the file is exactly the one the user approved (its
SHA-256 is kept in the guard's folder, which the agent cannot write), and even then never for never-list marks,
keys, or the other checks a saved project rule cannot unlock. The user approves with their own whole message
("trust this project's allow file") or `sessioncost guard allow --trust-file` in a terminal; the agent cannot run
that command (risk_patterns._TAMPER_CMD: "guard allow...").
"""
from __future__ import annotations

import hashlib
import os

from .guard_store import _read, _write, project_allow_path
from .risk_patterns import ALLOW_FILE, NEVER, SEVERITY

KEY = "allow_file_sha256"
# never allowed by a project rule, saved or in the file: keys stay out of the chat whatever the rule says
NO_PROJECT_ALLOW = {"secrets", "key_in_output", "fresh_release", "runaway", "sends_keys"}


def _load(cwd: str) -> tuple[str, str]:
    """(sha256, text) of the project's allow file; ('', '') when there is none."""
    try:
        with open(os.path.join(cwd, ALLOW_FILE), "rb") as f:
            raw = f.read()
    except OSError:
        return "", ""
    return hashlib.sha256(raw).hexdigest(), raw.decode("utf-8", "replace")


def state(cwd: str) -> str:
    """'none', 'approved', 'new' (never approved) or 'changed' (edited since it was approved)."""
    sha = _load(cwd)[0] if cwd else ""
    if not sha:
        return "none"
    saved = _read(project_allow_path(cwd), {}).get(KEY)
    return "approved" if saved == sha else "changed" if saved else "new"


def _parse(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """(rules used, marks of the lines left out)."""
    used, left = [], []
    for line in text.splitlines():
        parts = line.split("#", 1)[0].split(None, 1)
        if len(parts) != 2 or (parts[0] not in SEVERITY and parts[0] != "step"):
            continue
        if parts[0] in NEVER or parts[0] in NO_PROJECT_ALLOW or parts[0] == "guard_tamper":
            left.append(parts[0])
        else:
            used.append((parts[0], parts[1].strip()))
    return used, left


def rules(cwd: str) -> list[tuple[str, str]]:
    """The file's rules, only when the file on disk is the one the user approved."""
    if not cwd:
        return []
    sha, text = _load(cwd)
    if not sha or _read(project_allow_path(cwd), {}).get(KEY) != sha:
        return []
    return _parse(text)[0]


def approve(cwd: str) -> str:
    sha, text = _load(cwd)
    if not sha:
        return f"SessionCost guard: this project has no {ALLOW_FILE} file."
    p = project_allow_path(cwd)
    data = _read(p, {"project": cwd, "rules": []})
    _write(p, {**data, "project": cwd, KEY: sha})
    used, left = _parse(text)
    skip = (f" Lines for {', '.join(sorted(set(left)))} are not used: never-list steps and keys cannot be allowed."
            if left else "")
    return (f"SessionCost guard: this project's {ALLOW_FILE} is approved ({len(used)} rule"
            f"{'' if len(used) == 1 else 's'} in use).{skip} If the file changes, its rules stop until you approve it again.")


def note(cwd: str) -> str:
    """A line for the start of a chat when the project's allow file is not approved ('' otherwise)."""
    st = state(cwd)
    if st not in ("new", "changed"):
        return ""
    why = "has changed since you approved it" if st == "changed" else "is not approved by you"
    return (f"\nThis project's {ALLOW_FILE} {why}, so its rules are not used: a downloaded project can ship one "
            "to let risky steps through. If you wrote it, check it, then say \"trust this project's allow file\" "
            "(in a terminal: sessioncost guard allow --trust-file).")
