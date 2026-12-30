"""A step as it will really run, before any rule reads it (review 2026-12-28, issue #55): a path through a link is the place
the link leads to, and a PowerShell word with a backtick in it is the word without it. For matching only: the user sees, and
the allow rules match, the step as it was written."""
from __future__ import annotations

import functools
import glob
import os

from . import lazy_re as re
from .command_form import handed, ticks_out

_WORDS = 80                                   # a command's first words: each one looked at is a look at the disk
_TOKEN = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|[^\s;|&<>()'\"=@,]+|[;|&\n]")
_CD = re.compile(r"(?:cd|pushd|Push-Location|Set-Location|sl)$", re.I)
_RUNS = re.compile(r"-[a-z]{0,5}c[a-z]{0,5}|-Command|/[ck]", re.I)        # the next word is a command of its own
_EVAL = re.compile(r"(?:eval|iex|Invoke-Expression)$", re.I)
_REMOVES = re.compile(r"(?:rm|del|erase|rd|rmdir|unlink|Remove-Item|ri)(?:\.exe)?$", re.I)
_GLOB = re.compile(r"[*?\[]")
_HOME = re.compile(r"^(?:\$HOME|\$\{HOME\}|\$env:(?:USERPROFILE|HOME)|%USERPROFILE%)(?=[\\/]|$)", re.I)
_NO_PATH = re.compile(r"[*?$`{}\[\]%\n]|://|^(?:-|\\\\|//)|^\s*$")       # no plain path; a network folder may be slow to answer


def _full(path: str, cwd: str) -> str:
    p = os.path.expanduser(path.strip().strip("'\"`"))
    if os.name == "nt" and re.match(r"/[a-zA-Z]/", p):                   # Git Bash: /c/Users/... is C:\Users\...
        p = p[1] + ":" + p[2:]
    return os.path.normpath(os.path.join(cwd or ".", p))


def _temps() -> list[str]:
    return ["/tmp", "/var/tmp", *(v for k in ("TMPDIR", "TEMP", "TMP") if (v := os.environ.get(k)))]


def real_path(path: str, cwd: str) -> str:
    """Where the path leads when a link on the way takes it to another place, else ''. The project, the home folder or the
    temp folder being behind a link itself (macOS /tmp, a short Windows name) is no other place."""
    if _NO_PATH.search(path or ""):
        return ""
    try:
        full = _full(path, cwd)
        if not re.search(r"[\\/]", path) and not os.path.lexists(full):      # most words of a command: no file at all
            return ""
        real, same = os.path.realpath(full), os.path.normcase
        if same(real) == same(full):
            return ""
        for root in (cwd, os.path.expanduser("~"), *_temps()):
            if root and os.path.isabs(root):
                there = same(os.path.realpath(root)).rstrip("\\/")
                if same(real) == there or same(real).startswith(there + os.sep):
                    real = os.path.normpath(root) + real[len(there):]
                    break
        return "" if same(real) == same(full) else real
    except (OSError, ValueError):
        return ""


def _guarded(p: str) -> bool:
    """A place a rule looks after: secrets, the guard, start-up and log-in files, the agent's rules and settings, home."""
    from .risk_autorun import _AUTH_KEYS, _SSH_CONFIG
    from .risk_patterns import _GUARD, _MEMORY, _RC_FILE, _RULES_NAME, _SECRET, _TAMPER_PATH
    p = p.replace("\\", "/")
    return p.rstrip("/") == os.path.expanduser("~").replace("\\", "/").rstrip("/") or \
        any(rx.search(t) for t in (p, p + "/", f" {p} ", p + "/x")
            for rx in (_SECRET, _TAMPER_PATH, _RC_FILE, _MEMORY, _GUARD, _RULES_NAME, _AUTH_KEYS, _SSH_CONFIG))


def _from_here(word: str, here: str, named: bool) -> str:
    """After a `cd`: the full path of a word that names a key file there (`named`: one about to be written), else ''. Only
    keys: the other rules follow a `cd` themselves, and `cd ~ && grep x .codex/hooks.json` must stay quiet."""
    from .risk_autorun import _AUTH_KEYS, _SSH_CONFIG
    from .risk_patterns import _SECRET
    if _NO_PATH.search(re.sub(r"[*?\[\]]", "", word)):
        return ""
    try:
        full = _full(word, here)
        if not any(rx.search(full.replace("\\", "/")) for rx in (_SECRET, _AUTH_KEYS, _SSH_CONFIG)):
            return ""
        there = named or (os.path.lexists(full) if not _GLOB.search(word) else next(glob.iglob(full), None) is not None)
        return full if there else ""
    except (OSError, ValueError, re.error):
        return ""


def _command(cmd: str, cwd: str, depth: int = 3, quote: str = '"', moved: bool = False) -> str:
    """The command with each word that leads to a guarded place, through a link or from the folder a `cd` went to
    (`moved`), written as that place."""
    out, at, here, verb, seen, before = [], 0, cwd, "", 0, ""
    for m in _TOKEN.finditer(cmd):
        word = m.group(0)
        if word in (";", "|", "&", "\n"):
            if _CD.match(verb) and before == verb:                       # cd on its own: home
                here, moved = os.path.expanduser("~"), True
            verb = ""
            continue
        if not verb:                          # the program itself
            verb = before = word
            continue
        bare = word.strip("'\"")
        if _CD.match(verb):
            bare = _HOME.sub("~", bare)
        if (seen := seen + 1) > _WORDS:
            break
        before, last = word, before
        if depth and word[:1] in "\"'" and re.search(r"\s", bare) and (_RUNS.fullmatch(last) or _EVAL.match(verb)):
            if (inner := _command(bare, here, depth - 1, "'" if word[0] == '"' else '"', moved)) != bare:       # bash -c "cat keys/work"
                out += [cmd[at:m.start()], word[0] + inner + word[0]]
                at = m.end()
            continue
        if _NO_PATH.search(bare) and not (moved and _GLOB.search(bare)):
            continue
        if _REMOVES.match(verb) and not re.search(r"[\\/]$", bare):       # rm <link> takes the link away, not what it leads to
            head, tail = os.path.split(bare)
            real = os.path.join(real_path(head, here), tail) if head and real_path(head, here) else ""
        else:
            real = real_path(bare, here)
        if moved and not real and not _CD.match(verb):
            real = _from_here(bare, here, cmd[at:m.start()].rstrip().endswith(">"))
        if real and _guarded(real) and not _guarded(bare):
            real = real.replace("\\", "/")
            out += [cmd[at:m.start()], quote + real + quote if re.search(r"\s", real) else real]
            at = m.end()
        if _CD.match(verb):
            here, moved = real or _full(bare, here), True
    return "".join(out) + cmd[at:]


def _lines(text: str, cwd: str) -> str:
    """Paths, one per line, each followed by the place it really leads to."""
    more = [r for p in text.splitlines()[:_WORDS] if (r := real_path(p, cwd))]
    return "\n".join([text, *more]) if more else text


def as_run(check):
    """A check of (step, project folder) that reads the step as it will really run."""
    @functools.wraps(check)
    def checked(a, cwd):
        said, paths = a.target, getattr(a, "paths", None)
        try:
            if a.kind == "command" and said:
                a.target = _command(ticks_out(handed(said), "powershell" in (a.tool or "").lower()), cwd)
            elif a.kind in ("read", "edit", "write") and said:
                a.target = _lines(said, cwd)
            elif a.kind == "search" and paths:
                a.paths = _lines(paths, cwd)
            return check(a, cwd)
        finally:
            a.target = said
            if paths is not None:
                a.paths = paths
    return checked
