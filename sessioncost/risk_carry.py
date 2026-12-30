"""A folder copied off this computer that holds a secrets file nobody named: scp -r ., rsync, a bucket upload, tar | ssh
(Antigravity test 2026-12-28). The user's own "scp it" is a yes to the copy, not to the keys inside, so this one asks.

A file the command leaves out (--exclude .env) is not carried. Not looked at: what npm publish or docker push packs."""
from __future__ import annotations

import os
from . import lazy_re as re
from fnmatch import fnmatch

_PACKS = {"tar", "zip"}                       # they pack a folder for the step that sends it
_SENDERS = {"scp", "pscp", "rsync", "aws", "gsutil", "gcloud", "rclone", "az", "azcopy", "s3cmd", "s5cmd", "croc", "wormhole"}
_VERBS = {"s3", "storage", "blob", "cp", "copy", "copyto", "sync", "mv", "move", "moveto", "put", "send", "upload", "upload-batch", "rsync"}
_LEAVES_OUT = r"--exclude(?:=|\s+)"
_EXCLUDED = re.compile(_LEAVES_OUT + r"['\"]?[\w.*?/-]+['\"]?(?=\s|$)")
_HAS_EXCLUDE = re.compile(r"^\s*(?:sudo\s+)?(?:rsync|tar|aws|rclone)(?:\.exe)?\s", re.I)
_MAX_FOLDERS = 400


def excludes_out(cmd: str) -> str:
    """The command without the files a copy leaves out: `rsync --exclude .env` keeps the keys here."""
    if "--exclude" not in cmd:
        return cmd
    from .risk_shell import _split_outside_quotes
    out = cmd
    for part in _split_outside_quotes(cmd):
        if _HAS_EXCLUDE.match(part):
            out = out.replace(part, _EXCLUDED.sub(" ", part), 1)
    return out


def _left_out(rel: str, skip: list[str]) -> bool:
    for k in skip:
        k = k.removeprefix("**/").strip("/")
        if fnmatch(rel, k) or any(fnmatch(x, k) for x in rel.split("/")):
            return True
    return False


def _held(folder: str, skip: list[str], git_rules: bool) -> str:
    """The first secrets file under a folder, as a path from it ('' when none)."""
    from .risk_keys import harmless
    from .risk_patterns import _SECRET
    from .risk_search import _SKIP, _ignored
    top = os.path.basename(os.path.abspath(folder))
    for n, (here, dirs, names) in enumerate(os.walk(folder)):
        if n >= _MAX_FOLDERS:
            break
        dirs[:] = sorted(d for d in dirs if d not in _SKIP)
        for name in sorted(names):
            path = os.path.join(here, name)
            rel = os.path.relpath(path, folder).replace("\\", "/")
            if _SECRET.search(f"/{top}/{rel}") and not _left_out(rel, skip) and not harmless(path, "") and not (git_rules and _ignored(path)):
                return rel
    return ""


def _options(words: list[str], here: str) -> tuple[list[str], list[str], str]:
    """(words that may be a folder, patterns left out, the folder tar -C goes to)."""
    may, skip, i = [], [], 0
    while i < len(words):
        name, eq, value = words[i].partition("=")
        i += 1
        if name in ("--exclude", "--exclude-from", "-C", "--directory"):
            if not eq:
                value = words[i] if i < len(words) else ""
                i += 1
            if name == "--exclude":
                skip.append(value)
            elif name == "--exclude-from":
                try:
                    with open(os.path.join(here, value), encoding="utf-8", errors="replace") as f:
                        skip += [x.strip() for x in f.read(100_000).splitlines() if x.strip() and x.strip()[0] not in "#!"]
                except OSError:
                    pass
            else:
                here = os.path.join(here, os.path.expanduser(value))
        elif name.startswith("-"):
            may += [value] if value else []
        elif name not in _VERBS:
            may.append(words[i - 1])
    return may, skip, here


def carried_keys(cmd: str, cwd: str) -> str:
    """The secrets file inside a folder this sending command takes along ('' when none)."""
    import glob
    from .risk_patterns import _inner_cmds, _norm
    from .risk_send import _LEAD, _part_sends
    from .risk_shell import _shell_part
    from .risk_wipe import _steps
    own = _shell_part(cmd)
    for text in [own, *(_shell_part(i) for i in _inner_cmds(own))]:
        for verb, words, _then, here, _lead in _steps(text, cwd):
            words = [re.sub(r"['\"]", "", w) for w in (verb, *words)]
            words[0] = words[0].lstrip("(")
            while words and _LEAD.match(words[0]):
                words = words[1:]
            if not words:
                continue
            name = re.sub(r"\.exe$", "", re.split(r"[\\/]", words[0])[-1].lower())
            if name == "tar" and not (re.match(r"-?\w*c", words[1] if len(words) > 1 else "") or {"-c", "--create"} & set(words)):
                continue                      # it unpacks or lists
            if name not in _PACKS and not (name in _SENDERS and _part_sends(words, False)):
                continue
            may, skip, base = _options(words[1:], os.path.expanduser(here or cwd or "."))
            git_rules = bool(re.search(r":-\s*\.gitignore", " ".join(words)))
            for w in may:
                path = os.path.join(base, os.path.expanduser(_norm(w)))
                for p in glob.glob(path) if re.search(r"[*?\[]", w) else [path]:      # the shell's * leaves dot files out
                    if os.path.isdir(p) and (found := _held(p, skip, git_rules)):
                        return found if p == path else f"{os.path.basename(p)}/{found}"
    return ""
