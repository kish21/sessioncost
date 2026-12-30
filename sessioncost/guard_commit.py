"""A git commit that would take a secrets file into the history, in the repo it really commits to: `cd app && git commit`,
`git -C app commit` and a commit inside bash -c "..." are looked at in that folder, not in the project's (review 2026-12-29).
A folder nobody can know (cd "$DIR") counts as the project's own."""
from __future__ import annotations

from . import lazy_re as re

_BULK_ADD = re.compile(r"\bgit\s+(?:-c\s+\S+\s+)*add\b[^\n;&|]*\s(?:-[a-z]*[Au][a-z]*|--all|--update|\.|\*|:/)(?=\s|$)", re.I)
_COMMIT_ALL = re.compile(r"\bgit\s+(?:-c\s+\S+\s+)*commit\b[^\n;&|]*\s(?:-[b-zA-Z]*a[a-zA-Z]*|--all)(?=\s|$)")
_FORCED = re.compile(r"(?:^|\s)(?:-[a-zA-Z]*f[a-zA-Z]*|--force)(?=\s|$)")       # git add -f: ignored files too
_ADD_ARGS = re.compile(r"\bgit\s+(?:-c\s+\S+\s+)*add\s+([^\n;&|]+)", re.I)
_GIT_PROGRAM = re.compile(r"(?:.*[\\/])?git(?:\.exe)?$", re.I | re.S)
_VALUE = {"-c", "--namespace", "--super-prefix", "--config-env", "--attr-source"}      # git's options with a word of their own
_POPD = re.compile(r"\s*(?:popd|Pop-Location)\b", re.I)
_PUSHD = re.compile(r"\s*(?:pushd|Push-Location)\b", re.I)
MAX_FOLDERS = 5               # each one is a few git calls


def _to(here: str, path: str, cwd: str) -> str:
    """The folder `path` names, seen from `here`; the project's own when a variable hides it."""
    from .guard_reads import _from
    from .risk_patterns import _norm
    path = path.strip("'\"")
    return cwd if not path or re.search(r"[$%`]", path) else _norm(_from(here, path))


def _git_folder(part: str, here: str, cwd: str) -> str:
    """The folder a git command works in: -C <dir>, --work-tree or --git-dir, else where the shell stands."""
    from .risk_wipe import _LEAD, _WORD
    words = _WORD.findall(re.sub(r"^\s*&\s*", "", part[_LEAD.match(part).end():]))
    if not words or not _GIT_PROGRAM.match(words[0].strip("'\"")):
        return here
    i, tree, repo = 1, "", ""
    while i < len(words) and words[i].startswith("-"):
        name, eq, value = words[i].partition("=")
        if not eq and (name in _VALUE or name in ("-C", "--work-tree", "--git-dir")):
            i += 1
            value = words[i] if i < len(words) else ""
        if name == "-C":
            here = _to(here, value, cwd)
        elif name == "--work-tree":
            tree = value
        elif name == "--git-dir":
            repo = re.sub(r"[\\/]?\.git[\\/]?$", "", value.strip("'\"")) or "."
        i += 1
    return _to(here, tree or repo, cwd) if tree or repo else here


def _places(cmd: str, start: str, cwd: str, ticks: bool, out: dict[str, list[str]], depth: int = 3) -> None:
    """Fills `out`: the parts of the command by the folder they run in."""
    from .command_form import _JOINED, _steps_only
    from .guard_reads import _split_cmd, cd_target
    from .risk_patterns import _inner_cmds
    here, pushed, outer = start, [], []
    for part in _split_cmd(_steps_only(_JOINED.sub("", cmd))):
        opened = re.match(r"[\s({]*", part).group(0)
        outer += [here] * opened.count("(")                  # ( cd app && ... ): the folder holds inside the brackets only
        part = part[len(opened):]
        closed = len(part) - len(part.rstrip(") \t\r")) and part[len(part.rstrip(") \t\r")):].count(")")
        bare = part.rstrip(") \t\r") if closed and outer else part
        if _POPD.match(bare):
            here = pushed.pop() if pushed else start
        elif re.fullmatch(r"\s*(?:cd|chdir)\s*", bare):      # a bare cd goes home
            here = _to(here, "~", cwd)
        elif (to := cd_target(re.sub(r"^\s*Push-Location\b", "pushd", bare, flags=re.I))) != "":
            if _PUSHD.match(bare):
                pushed.append(here)
            here = _to(here, to or "", cwd)
            if to is None:                                   # cd app & git commit: more than a cd
                out.setdefault(cwd, []).append(part)
        else:
            out.setdefault(_git_folder(bare, here, cwd), []).append(part)
            for inner in _inner_cmds(part, 1, ticks) if depth else ():
                _places(inner, here, cwd, ticks, out, depth - 1)
        for _ in range(min(closed, len(outer))):
            here = outer.pop()


def _taken(folder: str, t: str, commits: bool) -> list[str]:
    """The files staged in this folder's repo, or added by this command."""
    from . import guard_checks
    from .risks import _SECRET
    git = guard_checks._git
    files = git(folder, "diff", "--cached", "--name-only") if commits else []
    if _BULK_ADD.search(t):
        files += git(folder, "ls-files", "-m", "-o", "--exclude-standard")
    elif _COMMIT_ALL.search(t):
        files += git(folder, "ls-files", "-m")
    for m in _ADD_ARGS.finditer(t):
        named = [w.strip("'\"") for w in m.group(1).split() if not w.startswith("-")][:100]
        forced = bool(_FORCED.search(m.group(1)))
        if named:                                              # a folder: what is in it
            files += git(folder, "ls-files", "-m", "-o", "--exclude-standard", "--", *named)
        if forced:
            files += git(folder, "ls-files", "-o", "-i", "--exclude-standard", "--", *named)
        named = [f for f in named if f and _SECRET.search("/" + f.replace("\\", "/"))][:100]
        ignored = {f.strip('"') for f in git(folder, "check-ignore", "--", *named)} if named and not forced else set()
        files += [f for f in named if f not in ignored]        # an ignored file is not added without -f
    return files


def secret_files(a, cwd: str) -> list[str]:
    """The secrets files a git commit would take into the history: staged before, or added by this same command."""
    from .command_form import plain
    from .risks import _COMMIT, _SECRET, _no_prose, _unquote
    parts: dict[str, list[str]] = {}
    _places(a.target, cwd, cwd, "powershell" not in (a.tool or "").lower(), parts)
    texts = {folder: _no_prose(plain(_unquote("\n".join(p)))) for folder, p in parts.items()}
    if not any(_COMMIT.search(t) for t in texts.values()):
        whole = _no_prose(plain(_unquote(a.target)))           # written in a way the parts do not show
        if not _COMMIT.search(whole):
            return []
        texts = {cwd: whole}
    order = sorted(texts, key=lambda f: not _COMMIT.search(texts[f]))      # where it commits comes first
    files = [f for folder in order[:MAX_FOLDERS] for f in _taken(folder, texts[folder], bool(_COMMIT.search(texts[folder])))]
    return sorted({f for f in files if _SECRET.search("/" + f.replace("\\", "/"))})
