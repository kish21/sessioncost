"""A wide search that would print a key from a .env file nobody named: grep -r SECRET ., rg --hidden, a Grep over the
project, docker compose config (outside review 2026-12-25, issue #55 item 63).

Agents search whole projects all day, so the search is tried on the files first: it counts only when one of its lines
would show a key's value. A search that skips the file (--include, ignored by git), or only lists names, passes."""
from __future__ import annotations

import os
from . import lazy_re as re
from fnmatch import fnmatch
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages", "dist", "build", ".tox", ".mypy_cache", ".next", "target"}
_SAMPLE = re.compile(r"\b(?:example|sample|template|dist|defaults?)\b", re.I)
_LINE = re.compile(r"\s*(?:export\s+)?([A-Za-z_][\w.-]*)\s*[=:]\s*(.*?)\s*$")
_KEYISH = re.compile(r"key|secret|token|pass|pwd|auth|cred|dsn|private|salt|webhook", re.I)
_LOGIN = re.compile(r"://[^\s:/@]+:[^\s@/]+@")
_GREP = re.compile(r"(?:.*[\\/])?(grep|egrep|fgrep|rg|ag|findstr)(?:\.exe)?$", re.I)
_VALUE = {"-f", "-m", "-A", "-B", "-C", "-t", "-T", "-j", "-M", "-d", "-D", "-r", "--max-count", "--after-context", "--before-context", "--context",
          "--type", "--type-not", "--threads", "--max-depth", "--color", "--colour", "--sort", "--replace", "--file", "--max-filesize"}
_NAMES_ONLY = re.compile(r"-(?!-)[A-Za-z]*[lLcq][A-Za-z]*|--(?:files(?:-with(?:out)?-match(?:es)?)?|count(?:-matches)?|quiet|silent)")
_THEN_SAFE = re.compile(r"^\s*(?:wc\b|grep\s+(?:-\w+\s+)*-\w*v\w*\s+\S*env|cut\s+-d\s*['\"]?:['\"]?\s+-f\s*1(?:\s|$))", re.I)
_COMPOSE = re.compile(r"\bdocker(?:-compose|\s+compose)\b(?:\s+-\S+(?:\s+[^\s-]\S*)?)*\s+(?:config|convert)\b([^\n;&|]*)", re.I)
_COMPOSE_NAMES = re.compile(r"\s(?:-q|--(?:quiet|services|images|volumes|profiles|networks|hash|variables|environment=false|no-interpolate))\b")
_GCI = re.compile(r"\b(?:Get-ChildItem|gci|dir|ls)\b([^\n;|]*-Recurse[^\n;|]*)\|(?:[^\n;|]*\|)*?\s*(?:Select-String|sls)\b([^\n;|]*)", re.I)
_FIND = re.compile(r"\bfind\s+([^\n;|]*?)(?:-exec(?:dir)?\s+|\|\s*xargs\s+(?:-\S+\s+)*)((?:e|f)?grep\b[^\n;|]*)", re.I)


# every file found is printed: find . -type f -exec cat {} +, fd -H -x cat, find . | xargs cat
_FIND_CAT = re.compile(r"\b(find|fd|fdfind)\s+([^\n;|]*?)(?:(?:-exec(?:dir)?|-x|-X|--exec(?:-batch)?)\s+|\|\s*xargs\s+(?:-\S+\s+)*)(?:cat|head|tail|bat|less|more|type|strings)\b", re.I)
_ACK = re.compile(r"(^|[;&|(]\s*)(?:ack|git\s+grep(?=[^\n;&|]*\s--(?:no-index|no-exclude-standard)\b))(?=\s)", re.M)


class Search(NamedTuple):
    patterns: list
    paths: list
    only: list                 # file patterns it is limited to
    skip: list                 # file and folder patterns it leaves out
    ignored: bool = True       # it reads files git ignores
    only_match: bool = False
    invert: bool = False


@lru_cache(maxsize=16)
def key_files(folder: str) -> tuple[str, ...]:
    """The .env files in a folder and three levels below it."""
    out, root = [], Path(folder)
    if root.is_file():
        return (str(root),) if root.name.startswith(".env") else ()
    seen = 0
    for here, dirs, names in os.walk(root):
        seen += 1
        deep = len(Path(here).relative_to(root).parts)
        dirs[:] = [] if deep >= 3 or seen > 400 else [d for d in dirs if d not in _SKIP]
        out += [os.path.join(here, n) for n in names if (n == ".env" or n.startswith(".env.")) and not _SAMPLE.search(n)]
        if seen > 400:
            break
    return tuple(out[:20])


@lru_cache(maxsize=32)
def _key_lines(path: str) -> tuple[tuple[str, int], ...]:
    """(line, where its value starts) for each line that holds a key's value."""
    from .risk_patterns import _SAMPLE_KEY, real_key
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace") if os.path.getsize(path) < 200_000 else ""
    except OSError:
        return ()
    out = []
    for ln in text.splitlines():
        m = _LINE.match(ln)
        v = m.group(2).strip("'\"") if m else ""
        if len(v) >= 6 and not v.startswith("$") and not _SAMPLE_KEY.search(v) and (_KEYISH.search(m.group(1)) or _LOGIN.search(v) or real_key(v)):
            out.append((ln[:500], m.start(2)))
    return tuple(out)


def _ignored(path: str) -> bool:
    """Left out by a .gitignore next to the file or above it, up to the repository."""
    p, verdict = Path(path), None
    for d in p.parents:
        try:
            lines = (d / ".gitignore").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for ln in reversed(lines) if verdict is None else ():
            pat = ln.strip()
            if pat and pat[0] != "#" and fnmatch(p.name, pat.lstrip("!").strip("/").rsplit("/", 1)[-1]):
                verdict = not pat.startswith("!")
                break
        if verdict is not None or (d / ".git").exists():
            break
    return bool(verdict)


def _globs(text: str) -> list[str]:
    """The patterns in a search's glob: "*.py .env*" and "{*.d.ts,.env*}" are two each."""
    from .risk_bypass import _BRACES
    todo, out = re.findall(r"(?:\{[^{}]*\}|[^\s,{}])+", text) or [text], []
    while todo and len(out) < 64:
        g = todo.pop()
        if b := _BRACES.search(g):
            todo += [g[:b.start()] + x + g[b.end():] for x in b.group(1).split(",")]
        else:
            out.append(g)
    return out


def _fits(glob: str, name: str, *rels: str) -> bool:
    """A file fits a glob: by its name, or by its path when the glob names a folder (src/** is not the .env next to src)."""
    pat = glob.replace("\\", "/").removeprefix("./").replace("**/", "*").lstrip("/")
    return fnmatch(name, pat) if "/" not in pat else any(fnmatch(os.path.normpath(r).replace("\\", "/"), pat) for r in rels)


def _shows(s: Search, here: str) -> bool:
    for path in s.paths or ["."]:
        folder = os.path.normpath(os.path.join(here or ".", os.path.expanduser(path)))
        for f in key_files(folder):
            rel = os.path.relpath(f, folder).replace("\\", "/")
            parts, name = rel.split("/"), os.path.basename(f)
            if s.only and not any(_fits(o, name, rel, os.path.join(path, rel)) for o in s.only):
                continue
            if any(fnmatch(x, k.strip("/").rsplit("/", 1)[-1]) for k in s.skip for x in parts) or (not s.ignored and _ignored(f)):
                continue
            for ln, at in _key_lines(f):
                hits = [m for p in s.patterns for m in p.finditer(ln)]
                if (not hits) if s.invert else any(not s.only_match or m.end() > at for m in hits):
                    return True
    return False


def _pattern(text: str, flags: int, basic: bool = False, fixed: bool = False) -> re.Pattern:
    if basic and not fixed:                   # grep without -E: \| \( \+ are the operators, the plain ones are letters
        text = re.sub(r"\\([|(){}+?])|([|(){}+?])", lambda m: m.group(1) or "\\" + m.group(2), text)
    try:
        return re.compile(re.escape(text) if fixed else text, flags)
    except re.error:
        return re.compile(re.escape(text), flags)


def _grep(verb: str, words: list[str]) -> Search | None:
    """The search one grep, rg or findstr makes, or None when it reads no .env file of its own accord."""
    kind = _GREP.match(verb).group(1).lower()
    words = [w.strip("'\"") if not re.match(r"-", w) else w.replace('"', "").replace("'", "") for w in words]
    if kind == "findstr":
        flags = {w.lower() for w in words if w.startswith("/")}
        rest = [w for w in words if not w.startswith("/")]
        if "/s" not in flags or "/m" in flags or not rest:
            return None
        return Search([_pattern(p, re.I if "/i" in flags else 0) for p in rest[0].split()], ["."], rest[1:], [])
    rg = kind in ("rg", "ag")
    short, patterns, plain, only, skip, i = "", [], [], [], [], 0
    longs, named = set(), False
    while i < len(words):
        w = words[i]
        name, _, given = w.partition("=")
        i += 1
        if w == "--":
            plain += words[i:]
            break
        if not w.startswith("-") or w == "-":
            if not re.match(r"\d?>|<", w):
                plain.append(w)
            continue
        if name in ("-e", "--regexp", "--include", "--exclude", "--exclude-dir", "-g", "--glob", "--iglob"):
            value = given or (words[i] if i < len(words) else "")
            i += 0 if given else 1
            value = value.strip("'\"")
            if name in ("-e", "--regexp"):
                patterns.append(value)
            elif name.startswith("--exclude") or value.startswith("!"):
                skip.append(value.lstrip("!"))
            else:
                only += _globs(value)
                named = named or name in ("-g", "--glob", "--iglob")
            continue
        if name in _VALUE and not (name == "-r" and not rg) and not given:
            if name in ("-t", "--type"):
                only.append("*." + (words[i] if i < len(words) else ""))
            if name in ("-d", "--directories") and words[i:i + 1] == ["recurse"]:
                short += "r"
            i += 1
        if w.startswith("--"):
            longs.add(name)
        else:
            short += re.sub(r"[ABCmtTjM]\d*$", "", w[1:])
        if _NAMES_ONLY.fullmatch(w):
            return None
    if not patterns and plain:
        patterns.append(plain.pop(0))
    if not patterns:
        return None
    if rg:
        loose = short.count("u") + (2 if "--unrestricted" in longs else 0)
        named = named and kind == "rg"        # rg -g ".env*" reads the files that fit, also hidden ones and those git ignores
        if not (named or {"--hidden"} & longs or "." in short or loose >= (1 if kind == "ag" else 2)):
            return None                       # ripgrep leaves dot files out
        ignored = named or bool(loose or {"--no-ignore", "--no-ignore-vcs"} & longs)
    else:
        if not (re.search(r"[rR]", short) or {"--recursive", "--dereference-recursive"} & longs or "--directories=recurse" in words):
            return None
        ignored = True
    flags = re.I if "i" in short or "--ignore-case" in longs or (rg and "S" in short) else 0
    basic = kind == "grep" and not re.search(r"[EP]", short) and not {"--extended-regexp", "--perl-regexp"} & longs
    fixed = kind == "fgrep" or "F" in short or "--fixed-strings" in longs
    return Search([_pattern(p, flags, basic, fixed) for p in patterns], plain, only, skip, ignored,
                  "o" in short or "--only-matching" in longs, "v" in short or "--invert-match" in longs)


def _command(cmd: str, cwd: str) -> bool:
    from .risk_wipe import _WORD, _steps
    cmd = _ACK.sub(r"\1grep -r", cmd)         # both read every file under the folder, .env too
    for m in _FIND_CAT.finditer(cmd):
        kind, given = m.group(1).lower(), m.group(2)
        if kind != "find" and not re.search(r"(?:^|\s)(?:-\w*[Hu]\w*|--hidden|--unrestricted)(?=\s|$)", given):
            continue                          # fd leaves dot files out
        only = re.findall(r"-i?name\s+['\"]?([^\s'\"]+)", given) + ["*." + e for e in re.findall(r"(?:\s|^)-e\s+(\w+)", given)]
        start = given.split() if kind == "find" else []
        if _shows(Search([re.compile("")], [start[0]] if start and start[0][0] not in "-(!\\" else ["."], only, [], kind == "find" or "I" in given or "u" in given), cwd):
            return True
    for m in _COMPOSE.finditer(cmd):
        if not _COMPOSE_NAMES.search(m.group(1) + " ") and any(_key_lines(f) for f in key_files(cwd or ".")):
            return True                       # it prints the compose file with every value filled in
    for verb, words, then, here, _lead in _steps(cmd, cwd):
        if _GREP.match(verb) and not _THEN_SAFE.match(then) and (s := _grep(verb, words)) and _shows(s, here):
            return True
    for m in _GCI.finditer(cmd):              # PowerShell lists dot files too
        words = [w.strip("'\"") for w in _WORD.findall(m.group(2)) if not re.fullmatch(r"-(?:Pattern|SimpleMatch|CaseSensitive|AllMatches)", w, re.I)]
        only = re.findall(r"-(?:Include|Filter)\s+['\"]?([^\s'\",]+)", m.group(1), re.I)
        if words and not re.search(r"\s-(?:List|Quiet)\b", m.group(2), re.I) and _shows(Search([_pattern(words[0], re.I)], ["."], only, []), cwd):
            return True
    for m in _FIND.finditer(cmd):
        verb, *words = _WORD.findall(m.group(2))
        only = re.findall(r"-i?name\s+['\"]?([^\s'\"]+)", m.group(1))
        start = m.group(1).split()
        s = _grep(verb, ["-r", *(w for w in words if w not in ("{}", "+", "\\;", "\\"))])
        if s and _shows(s._replace(paths=[start[0]] if start and not start[0].startswith("-") else ["."], only=only), cwd):
            return True
    return False


def shows_key(a, cwd: str) -> bool:
    """This search or command would print a key's value from a .env file it does not name."""
    if a.kind == "command":
        if not re.search(r"grep|\brg\b|\bag\b|\back\b|\bfind\b|\bfd(?:find)?\b|findstr|Select-String|\bsls\b|docker", a.target or "", re.I):
            return False
        from .risk_patterns import _inner_cmds
        from .risk_shell import _shell_part
        shell = _shell_part(a.target or "")
        return any(_command(c, cwd) for c in [shell, *_inner_cmds(shell)])
    args = getattr(a, "args", None) or {}
    if (a.tool or "").lower() not in ("grep", "grep_search") or args.get("output_mode") != "content" or not args.get("pattern"):
        return False
    globs = _globs(str(args["glob"])) if args.get("glob") else []
    named = [g for g in globs if not g.startswith("!")]                  # the tool reads these also when git ignores them
    s = Search([_pattern(str(args["pattern"]), re.I if args.get("-i") else 0)], str(args.get("path") or ".").splitlines(),
               named or ([f"*.{args['type']}"] if args.get("type") else []), [g[1:] for g in globs if g.startswith("!")], bool(named), bool(args.get("-o")))
    return _shows(s, cwd)
