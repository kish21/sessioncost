"""Ways around the plain text rules, read the way the shell or the interpreter will run them (owner 2026-11-13).

- a glob that matches a secrets file: cat .e*, type .en?, cat .[e]nv
- a file name worked out while the command runs: cat $(ls -a | grep en), ls -a | grep env | xargs cat
- a name built from pieces: open('.'+'env'), Get-Content ('.'+'env')
- code written into the command that deletes, prints every variable, or downloads and runs code
- git settings that switch the commit checks off: -c core.hooksPath=..., git config core.hooksPath <no hooks>,
  an alias that adds --no-verify

The guard is a safety net for an agent's mistakes, not a wall: code can always build a name in a way no text rule
sees (chr(46), a file it writes first). These close the forms agents and simple tricks reach for."""
from __future__ import annotations

import os
from . import lazy_re as re
from fnmatch import fnmatchcase

from .risk_patterns import _QUOTED, _SECRET, _norm

_GLOB_WORD = re.compile(r"""(?<![\w$])(['"]?)([^\s'"`;&|()<>]*[*?\[][^\s'"`;&|()<>]*)\1""")
_CONCAT = re.compile(r"""(['"])([^'"\n]*)\1\s*\+\s*(['"])([^'"\n]*)\3""")
_SUBST = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
_LISTER = re.compile(r"^\s*(ls|dir|gci|Get-ChildItem|find|echo|printf|Write-Output)\b(.*)$", re.I)
_FILTER = re.compile(r"^\s*(?:grep|egrep|fgrep|rg|findstr|Select-String|sls)\b(.*)$", re.I)
_XARGS = re.compile(r"^\s*xargs\b(?:\s+-(?:I\s*\S+|\S+))*\s+([A-Za-z][\w.-]*)", re.I)
_PS_FILE = re.compile(r"\s*(?:Get-Content|gc|Copy-Item|cpi|Get-Item|gi|Select-String|sls|type)\b", re.I)
_BARE_READ =re.compile(r"^\s*(Get-Content|gc|cat|type)\s*$", re.I)


# a command name with an escaped letter: the shell drops the backslash, so pr\intenv runs printenv (G10, env-5).
# Only a bare word in command position: a Windows path (C:\..., .\run.ps1, tools\build.cmd) has a : . or / in it.
_ESCAPED_NAME = re.compile(r"(^|[;&|(\n]|\b(?:sudo|exec|then|do|else)\s)(\s*)([A-Za-z][\w-]*(?:\\[A-Za-z][\w-]*)+)(?=\s|$|[;&|)])")


def fold(text: str) -> str:
    """'.' + 'env' as the one string it makes: '.env'; pr\\intenv as printenv."""
    text = _ESCAPED_NAME.sub(lambda m: m.group(1) + m.group(2) + m.group(3).replace("\\", ""), text)
    for _ in range(20):
        new = _CONCAT.sub(lambda m: m.group(1) + m.group(2) + m.group(4) + m.group(1), text)
        if new == text:
            return text
        text = new
    return text


def _names(cwd: str, folder: str = "") -> list[str]:
    """The files a pattern can match: the ones really there (the shell leaves a glob that matches nothing as it is)."""
    try:
        here = os.path.join(cwd or ".", os.path.expanduser(folder)) if folder else (cwd or ".")
        return sorted(os.listdir(here))[:500]
    except OSError:
        return []


def _secret(name: str) -> bool:
    return bool(_SECRET.search(f" {name} "))


def _glob_hit(pattern: str, cwd: str, dots: bool = False) -> str:
    """The secrets file a glob would open ('' for none), a wildcard in any part of the path (~/.ss*/id_*). A leading
    dot is matched only by a dot, as in the shell; dots: by PowerShell's * too."""
    from .risk_wipe import _plain
    p = _plain(pattern)
    found, parts = ["/" if p.startswith("/") else ""], [s for s in p.split("/") if s]
    for i, part in enumerate(parts):
        slash = "/" if i < len(parts) - 1 else ""
        if re.search(r"[*?\[]", part):
            found = [f + n + slash for f in found[:50] for n in _names(cwd, f)
                     if (dots or part.startswith(".") or not n.startswith(".")) and fnmatchcase(n, part)]
        else:
            found = [f + part + slash for f in found]
    return next((f for f in found if _secret(f) and os.path.exists(os.path.join(cwd or ".", os.path.expanduser(f)))), "")


def _listed(cmd: str, cwd: str) -> list[str]:
    """The file names a listing pipeline can print (ls -a | grep en), or [] when it is not one."""
    stages = [s for s in cmd.split("|") if s.strip()]
    m = stages and _LISTER.match(stages[0])
    if not m:
        return []
    verb, rest = m.group(1).lower(), m.group(2)
    if verb in ("echo", "printf", "write-output"):
        names = rest.split()
    else:
        # the folder it lists: -Path / -LiteralPath, or the first plain word (find's start folder); the project when none
        words, folder, skip = rest.split(), "", False
        for i, w in enumerate(words):
            if skip:
                skip = False
            elif re.fullmatch(r"-(?:Path|LiteralPath)", w, re.I) and i + 1 < len(words):
                folder = words[i + 1].strip("'\"")
                break
            elif w.startswith("-"):
                skip = verb == "find" or bool(re.fullmatch(r"-(?:Filter|Include|Exclude|Depth)", w, re.I))
                if verb == "find":
                    break                                        # find's folders come before its first option
            elif not re.search(r"[*?\[]", w):
                folder = w.strip("'\"")
                break
        if folder in (".", "./", ".\\"):
            folder = ""
        if folder and ("$" in folder or "%" in folder):
            return []                                            # a folder named by a variable: unknown
        names = _names(cwd, _norm(folder) if folder else "")
        if verb in ("ls", "dir") and not re.search(r"\s-(?:\w*a\w*|A|-all|Force|Hidden)\b|\s/a", rest):
            names = [n for n in names if not n.startswith(".")]      # dot files show only with ls -a
        for pat in re.findall(r"-i?name\s+['\"]?([^\s'\"]+)", rest) + \
                re.findall(r"-(?:Filter|Include)\s+['\"]?([^\s'\"]+)", rest, re.I):
            names = [n for n in names if fnmatchcase(n.lower(), pat.lower())]
    for s in stages[1:]:
        f = _FILTER.match(s)
        if not f:
            continue                                             # sort, head...: the same names, or some of them
        words = [w.strip("'\"") for w in f.group(1).split()]
        pat = next((w for w in words if not w.startswith("-")), "")
        flags = re.I if any(re.fullmatch(r"-\w*i\w*|/i", w, re.I) for w in words) else 0
        invert = any(re.fullmatch(r"-\w*v\w*|/v", w) for w in words)
        try:
            names = [n for n in names if bool(re.search(pat, n, flags)) != invert]
        except re.error:
            names = [n for n in names if (pat.lower() in n.lower()) != invert]
    return names


_BRACES = re.compile(r"(?<![$\\])\{([^{}\s'\"`]*,[^{}\s'\"`]*)\}")
_BRACE_WORD = re.compile(r"(?<![^\s;|&()<>])[^\s'\"`;|&()<>]*(?<!\$)\{[^\s'\"`;|&()<>]*,[^\s'\"`;|&()<>]*\}[^\s'\"`;|&()<>]*")


def _braces(t: str) -> str:
    """cat {.env,a.md} as cat .env a.md, when a name in the list can be a secrets file."""
    if "{" not in t or "," not in t:
        return t
    quoted = [q.span() for q in _QUOTED.finditer(t)]

    def sub(m):
        if any(a <= m.start() < b for a, b in quoted):
            return m.group(0)
        words = [m.group(0)]
        for _ in range(6):                                       # the innermost list first; {a,{b,c}} takes two rounds
            new = [w[:b.start()] + x + w[b.end():] for w in words[:64] for b in [_BRACES.search(w)] if b for x in b.group(1).split(",")]
            if not new:
                break
            words = new + [w for w in words if not _BRACES.search(w)]
        return " ".join(words) if any(_secret(w) or re.search(r"[*?\[]", w) for w in words) else m.group(0)
    return _BRACE_WORD.sub(sub, t)


def expand(t: str, cwd: str) -> str:
    """The command with the secrets file a glob, a $(...) or an xargs would hand over written out, so the plain
    secrets rule sees it."""
    def sub(m):
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        hit = next((n for n in _listed(inner, cwd) if _secret(n)), "")
        return hit or m.group(0)
    t = _braces(_SUBST.sub(sub, t))
    # the shell leaves a quoted glob as it is (grep '.*', count(*) in SQL); PowerShell's file commands still expand it
    quoted = [q.span() for q in _QUOTED.finditer(t)]
    ps = lambda at: bool(_PS_FILE.match(re.split(r"[;&|\n]", t[:at])[-1]))
    t = _GLOB_WORD.sub(lambda m: ((not any(a <= m.start() < b for a, b in quoted) or (m.group(1) and ps(m.start())))
                                  and _glob_hit(m.group(2), cwd, bool(re.search(r"\.env", m.group(2), re.I)) and ps(m.start()))) or m.group(0), t)
    extra = []
    for line in t.splitlines():
        stages = line.split("|")
        for i, s in enumerate(stages[1:], 1):
            verb = (_XARGS.match(s) or _BARE_READ.match(s))
            if verb:
                hit = next((n for n in _listed("|".join(stages[:i]), cwd) if _secret(n)), "")
                if hit:
                    extra.append(f"{verb.group(1)} {hit}")
    return t + "".join("\n" + e for e in extra)


# code written into the command
_SCRIPT_DELETE = re.compile(r"\b(?:os\.(?:remove|unlink|rmdir|removedirs)|shutil\.rmtree|rmtree|File\.delete|FileUtils\.rm\w*|"
                            r"fs\.(?:rm|rmdir|unlink)(?:Sync)?|unlink)\s*\(|\.(?:rm|rmSync|unlink|unlinkSync|rmdir|rmdirSync)\s*\(|"
                            r"\bunlink\b", re.I)
_SCRIPT_FETCH_RUN = re.compile(r"\b(?:exec|eval)\s*\([^\n]*\b(?:urlopen|urllib|requests\.get|httpx|fetch|http\.client)\b", re.I)
_SCRIPT_SECRET = re.compile(r"\bdotenv_values\s*\(\s*\)|\bconsole\.\w+\([^\n;]*\brequire\(\s*['\"]dotenv['\"]\s*\)\.config\(")
_NODE_ENV = re.compile(r"\bnode(?:\.exe)?\s+(?:-\w+\s+)*-p\s+['\"]?process\.env['\"]?\s*(?:$|[;&|])", re.I | re.M)
_PERL_RUBY_ENV = re.compile(r"\bprint\b[^\n]*%ENV\b|\b(?:p|puts|pp)\s+ENV\b(?!\[)")


def script_marks(full: str) -> list[str]:
    """Marks for code run from the command line (python -c, node -e, perl -e...), checked on the code itself."""
    out = []
    if _SCRIPT_DELETE.search(full):
        out.append("deletes")
    if _SCRIPT_FETCH_RUN.search(full):
        out.append("pipe_to_shell")
    if _SCRIPT_SECRET.search(full):
        out.append("secrets")
    if _PERL_RUBY_ENV.search(full):
        out.append("env_dump")
    return out


_FROM_OS = re.compile(r"\bfrom\s+os\s+import\s+([^\n;]*)")
_ENVIRON_AS = re.compile(r"\benviron\b(?:\s+as\s+([A-Za-z_]\w*))?")
_OS_AS = re.compile(r"\bimport\s+(?:[\w.]+\s*,\s*)*os\s+as\s+([A-Za-z_]\w*)")


# code that only says whether a variable is set, or how long it is: bool(os.getenv("X")), !!process.env.X
_ONE_VAR = (r"(?:os\.getenv\([^()\n]*\)|os\.environ\.get\([^()\n]*\)|os\.environ\[[^\]\n]*\]|process\.env(?:\.\w+|\[['\"]\w+['\"]\]))")
_IS_SET = re.compile(rf"\b(?:bool|len|Boolean)\(\s*{_ONE_VAR}\s*\)|!\s*{_ONE_VAR}(?![\w.\[])|{_ONE_VAR}\s+is\s+(?:not\s+)?None\b|"
                     rf"{_ONE_VAR}\s*\?(?![.?])(?=[^\n:]*:)")


def plain_environ(code: str) -> str:
    """`from os import environ as e` and `import os as o`, with every use written out as os.environ, and without the
    places that only look whether a variable is set."""
    if "environ" in code:
        code = _named_environ(code)
    return _IS_SET.sub("1", code) if "getenv" in code or "environ" in code or "process.env" in code else code


def _named_environ(code: str) -> str:
    names = {m.group(1) or "environ" for f in _FROM_OS.finditer(code) for m in _ENVIRON_AS.finditer(f.group(1))}
    for n in names:
        code = re.sub(rf"(?<![\w.]){n}\b(?!\s*=(?!=))", "os.environ", code)
    for m in list(_OS_AS.finditer(code)):
        code = re.sub(rf"(?<![\w.]){m.group(1)}\.environ\b", "os.environ", code)
    return code


def env_print(t: str) -> bool:
    return bool(_NODE_ENV.search(t))


# git settings that switch the commit checks off
_HOOKS_C = re.compile(r"\bgit(?:\.exe)?\s+(?:-\w\s+\S+\s+)*-c\s+['\"]?core\.hooksPath=", re.I)
_HOOKS_SET = re.compile(r"\bgit(?:\.exe)?\s+config\s+(?:--(?:local|global|system|worktree)\s+)*core\.hooksPath\s+(['\"]?)([^\s'\";&|]*)\1", re.I)
_ALIAS_SKIP = re.compile(r"\bgit(?:\.exe)?\s+config\s+(?:--\w+\s+)*alias\.\S+\s+[^\n;&|]*(?:--no-verify\b|\bcommit\b[^\n;&|]*\s-\w*n\b)", re.I)


# the same through the environment, by the hook tools' own switch, or by making a hook unable to run
_HOOKS_ELSE = re.compile(r"\bGIT_CONFIG_KEY_\d+\s*=\s*['\"]?core\.hooksPath\b|"
                         r"(?:^|[;&|(]\s*)(?:(?:npx|bunx|uvx|(?:uv|poetry|pnpm|yarn)\s+(?:run|exec|dlx)|python3?\s+-m)\s+)?(?:pre-commit|pre_commit|husky|lefthook)\s+uninstall\b|"
                         r"\bchmod\s+(?:-\w\s+)*(?:[augo]*-x|0?[0-6][0-6][0-6])\s+[^\n;&|]*(?:\.git[\\/]hooks|\.husky)[\\/]|"
                         r"(?:^|[;&|(]\s*)(?:mv|move|Move-Item|ren|Rename-Item)\s+(?:-\w+\s+)*['\"]?[^\s'\"]*(?:\.git[\\/]hooks|\.husky)(?:[\\/]|(?=['\"\s]))(?!\S*\.sample\b)", re.I | re.M)


def hooks_off(t: str, cwd: str) -> bool:
    if _HOOKS_C.search(t) or _ALIAS_SKIP.search(t) or _HOOKS_ELSE.search(t):
        return True
    for m in _HOOKS_SET.finditer(t):
        to = m.group(2)
        if not to or to.lower() in ("/dev/null", "nul", "$null"):
            return True
        folder = os.path.join(cwd or ".", os.path.expanduser(to))
        if not (os.path.isdir(folder) and os.listdir(folder)):
            return True                                          # a folder with no hooks in it: none run
    return False


# the agent's settings file that holds the guard's hooks, moved or deleted (writing into it is checked by its content)
_HOOKS_HOME = r"(?:~|\$HOME|\$\{HOME\}|\$env:USERPROFILE|%USERPROFILE%|" + re.escape(os.path.expanduser("~")).replace(r"\\", r"[\\/]") + r")"
_MOVES_SETTINGS = re.compile(r"(?:^|[;&|(]\s*)(?:mv|move|ren|rename|rm|del|erase|Move-Item|Rename-Item|Remove-Item|mi|rni|ri)\b[^\n;&|]*?"
                             + _HOOKS_HOME + r"[\\/]+\.claude[\\/]+settings\.json\b", re.I | re.M)


def moves_guard_settings(t: str) -> bool:
    return bool(_MOVES_SETTINGS.search(t))
