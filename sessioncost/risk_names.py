"""Steps that name a secrets file and show nothing of its values (end-to-end test 2026-12-27): the search tool when it can
return key names only, and .env written as a line of a .gitignore or another ignore file."""
from __future__ import annotations

import os
from . import lazy_re as re

# ---- the search tool: Grep(pattern="^[A-Z_]+=", path=".env", -o) ----
# From the start of the line, a name (letters, digits, _ . -) or "anything but =", then at most the "=" itself: no piece
# of a value fits. -o shows only what matched; any option not listed (lines around it, multiline) keeps the stop.
_CLASS = r"\[(?:A-Z|a-z|0-9|\\w|[A-Za-z0-9_.]|-(?=\]))+\]"
_PIECE = rf"(?:[A-Za-z0-9_]|\\w|{_CLASS})[*+]?"
_NOT_EQUAL = r"\[\^=(?:\\s)?\][*+]"
_NAMES = re.compile(rf"\^(?:\\s[*+])?(?:\((?:\?:)?export(?:\\s[*+]| )\)\?)?(?:(?:{_PIECE})+|\((?:{_PIECE})+\)|{_NOT_EQUAL}|\({_NOT_EQUAL}\))"
                    r"(?:\\s\*)?(?:=|\(\?=(?:\\s\*)?=\))?")
_OPTIONS = {"pattern", "path", "output_mode", "-o", "-n", "-i", "head_limit", "offset"}
_ENTRY = re.compile(r"\s*(?:#\s*)?(?:export\s+)?[\w.-]+\s*=")
_OPEN_QUOTE = re.compile(r"[^#=]*=\s*(['\"])(?!.*\1)")
MAX = 200_000


def searches_names(a, cwd: str) -> bool:
    """This search of a .env file can show key names only. The file is looked at too: in a value of several lines (a
    private key) a line starts inside the value."""
    args = getattr(a, "args", None) or {}
    pattern, paths = str(args.get("pattern") or ""), str(args.get("path") or "").splitlines()
    if args.get("output_mode") != "content" or args.get("-o") is not True or set(args) - _OPTIONS or not paths or \
            not _NAMES.fullmatch(pattern):
        return False
    return all(entries_only(path, cwd, "[^=" not in pattern) for path in paths)


def entries_only(path: str, cwd: str, comments: bool = True, bare: bool = False) -> bool:
    """Every line of this .env file is NAME=value (or a comment, when `comments`; `bare`: one without "="), and no value opens a quote that its line
    does not close: no line starts inside a value."""
    from .risk_patterns import _norm
    name = re.split(r"[\\/]", path.strip())[-1]
    full = os.path.join(cwd or "", _norm(path.strip()))
    try:
        if not name.startswith(".env") or not os.path.isfile(full) or os.path.getsize(full) > MAX:
            return False
        with open(full, encoding="utf-8", errors="replace") as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        return False
    return not any(_OPEN_QUOTE.match(ln) for ln in lines) and all(_ENTRY.match(ln) or ((comments or (bare and "=" not in ln)) and ln.lstrip().startswith("#"))
                                                                      for ln in lines)


_MOVES = re.compile(r"(?<![\w.-])(?:cd|chdir|pushd|popd|Set-Location|sl)(?![\w.-])", re.I)


def grep_names(files: str, cmd: str, cwd: str) -> bool:
    """grep -o '^[A-Z_]*' .env, without the "=": it shows names only when no line of the file starts inside a value, so
    each file is looked at. Not known which file it is (the command changes folder, no folder given): False."""
    return bool(cwd) and not _MOVES.search(cmd) and all(entries_only(f.strip("'\""), cwd) for f in files.split())


# ---- PowerShell: gc .env | ? { $_ -match '^([^=]+)=' } | % { $Matches[1] }, or the same with an if in the loop ----
# The one group is the name, from the start of the line up to the first "="; only that group is shown. Nothing may follow
# the "=" in the pattern: $Matches[0] stays behind and would hold it.
_NOT_EQ = r"\[\^(?=[^\]]*=)(?:#|=|\\s)+\](?:[*+]\??)?"
_PS_RX = (rf"'\^(?:\\s\*)?(?:\(\?:export(?:\\s[*+]| )\)\?)?\((?P<ps_name>(?:{_NOT_EQ})+|(?:(?:\\w|{_CLASS})[*+]?\??)+)\)(?:\\s\*)?='")
_PS_COND = rf"\$_\s+-c?match\s+{_PS_RX}"
_PS_SHOW = r"\{\s*\$Matches\[1\](?:\.Trim\(\))?\s*\}"
_PS_VAR = r"(?!(?:_|matches|input|args|ofs|this)\b)[A-Za-z_]\w*"
# after a loop its variables still hold the file: the rest of the command may not reach any variable
_PS_REACHES = re.compile(r"[$`\[]|variable|psdrive|psprovider|(?<![\w.-])(?:gv|iex|sal|nal|filter|Invoke-\w+)(?![\w.-])", re.I)


def ps_names(env_path: str) -> str:
    """The rule for those forms and for a foreach loop over the lines (risk_shell._NAME_PIECE has the file's own rule)."""
    both = _PS_COND.replace("ps_name", "ps_where"), _PS_COND.replace("ps_name", "ps_if")
    read = rf"(?:Get-Content|gc|cat)\s+(?:-(?:Literal)?Path\s+)?(?P<ps_{{}}>{env_path.replace('{', '{{').replace('}', '}}')})"
    each = _PS_COND.replace("ps_name", "ps_each").replace(r"\$_", r"\$(?P=ps_line)", 1)
    return (rf"(?<![\w$./\\-])(?:\$(?P<ps_all>{_PS_VAR})\s*=\s*{read.format('kept')}\s*[;\n]\s*)?foreach\s*\(\s*\$(?P<ps_line>{_PS_VAR})\s+in\s+"
            rf"(?(ps_all)\$(?P=ps_all)|\(?\s*{read.format('read')}\s*\)?)\s*\)\s*\{{\s*if\s*\(\s*{each}\s*\)\s*{_PS_SHOW}\s*\}}(?=\s*(?:$|[;}}\n]))|"
            rf"(?<![\w./\\-])(?:Get-Content|gc|cat)\s+(?:-(?:Literal)?Path\s+)?(?P<ps_file>{env_path})\s*\|\s*(?:"
            rf"(?:Where-Object|\?)\s*\{{\s*{both[0]}\s*\}}\s*\|\s*(?:ForEach-Object|%)\s*{_PS_SHOW}|"
            rf"(?:ForEach-Object|%)\s*\{{\s*if\s*\(\s*{both[1]}\s*\)\s*{_PS_SHOW}\s*\}})(?=\s*(?:$|[;&|)}}\n]))")


def ps_shows_names(m, cmd: str, cwd: str) -> bool:
    """The file of this match holds no line that starts inside a value, and no comment the pattern could show."""
    name = m.group("ps_where") or m.group("ps_if") or m.group("ps_each")
    if m.group("ps_line") and _PS_REACHES.search(cmd[:m.start()] + cmd[m.end():]):
        return False
    first = name[:name.find("]") + 1] if name.startswith("[^") else "#"
    return bool(cwd) and not _MOVES.search(cmd) and entries_only((m.group("ps_file") or m.group("ps_kept") or m.group("ps_read")).strip("'\""), cwd, "#" in first, bare=True)


# ---- .env as a line of an ignore file, in PowerShell (echo and printf: risk_keys.shows_nothing) ----
_TEXT = r"(?:'[^'\n]*'|\"(?:[^\"$`\n]|`[nrt0])*\")"               # nothing in it is filled in or run
_WORD = rf"(?:{_TEXT}|\.[\w.-]+|[\w.-]+/)"                         # a plain word: .env, build/
_LIST = rf"(?:@\(\s*)?{_WORD}(?:\s*,\s*{_WORD})*(?:\s*\))?"
_FILE = r"(?:\$(?!env\b)\w+|[\w.~:-]+)?(?:[\\/][\w.-]+)*?[\\/]?\.(?:git|docker|npm|cursor|codeium|gemini|copilot|eslint|prettier|vercel|gcloud)ignore"
_IGNORE = (rf"(?:['\"]{_FILE}['\"]|{_FILE}|\(\s*Join-Path\s+(?:-Path\s+)?['\"]?(?:\$(?!env\b)\w+|[\w.~:\\/-]+)['\"]?\s+(?:-ChildPath\s+)?"
           r"['\"]?\.\w+ignore['\"]?\s*\))")
_OPTION = r"(?:\s+-(?:Force|NoNewline|Append|Encoding\s+[\w-]+))*"
_INTO = rf"(?:Set-Content|Add-Content|Out-File){_OPTION}\s+(?:-(?:LiteralPath|Path|FilePath)\s+)?{_IGNORE}{_OPTION}"
_END = r"(?=\s*(?:$|[;&)}\n]))"
_IGNORE_LINE = re.compile(rf"\b{_INTO}\s+(?:-Value\s+)?{_LIST}{_OPTION}{_END}|"
                          rf"(?:(?<=[;\n{{])|^)[ \t]*{_LIST}\s*\|\s*{_INTO}{_END}|"
                          rf"\[(?:System\.)?IO\.File\]::(?:Write|Append)AllText\(\s*{_IGNORE}\s*,\s*{_TEXT}\s*\)", re.I)


def ignore_lines_out(cmd: str) -> str:
    """The command without the steps that only write fixed text into an ignore file."""
    return _IGNORE_LINE.sub(" true ", cmd) if "ignore" in cmd else cmd
