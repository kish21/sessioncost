"""Reading a command the way the shell will run it: its parts, quoted text, written-in code, and paths inside or
outside the project."""
from __future__ import annotations

import os
from . import lazy_re as re

from .command_form import OPTIONS
from .risk_heredoc import blocks
from .risk_links import real_path
from .risk_patterns import _MOVE, _QUOTED, _SECRET, _norm


# the written-in code is run (piped or fed to an interpreter, or python -c): its text counts, not only the shell's
_RUNS_BODY = re.compile(r"(?:^|[|;&(]\s*)(?:&\s*)?(?:['\"]?[\w.~:\\/ -]*[\\/])?(?:python3?|py|node|ruby|perl|php|bash|sh|zsh|pwsh|powershell)(?:\.exe)?\b"
                        r"(?=[^|;&\n]*(?:\s-(?:\s|$|c\b|e\b|Command\b)|<<))|\|\s*(?:python3?|py|node|ruby|perl|php|bash|sh|zsh|pwsh|powershell)(?:\.exe)?\b",
                        re.I | re.M)
# in a script's text, a secret counts when it is the file a read call opens (open('.env'), Get-Content .env), not
# when it is only named (a regex that lists .env among file kinds reads nothing). load_dotenv is not a read: it
# loads the keys the way the app itself does when it starts
_READ_CALL = re.compile(r"\b(?:open|read_text|read_bytes|readFileSync|readFile|createReadStream|Get-Content|gc|cat|type|"
                        r"dotenv_values|ReadAllText|ReadAllLines|File\.read|IO\.read|fopen|file_get_contents)"
                        r"(?:\s*\(\s*|\s+(?:-\w+\s+)*)['\"]?[\w./\\~:-]*['\"/\\\s]?$", re.I)


# Listing only the NAMES in a .env file (not one value) is how an agent finds out which keys a project expects without
# reading them: these whole commands go ahead. Anything more in the command (another part, a pipe on) does not.
_ENV_NAME = r"(?:\./|\.\\)?\.env(?:\.[\w.-]+)?"
_PS_FIRST = r"\{\s*\(\s*\$_\s+-split\s+['\"]=['\"](?:\s*,\s*2)?\s*\)\[0\](?:\.Trim\(\))?\s*\}"      # { ($_ -split '=',2)[0].Trim() }
_NAMES_ONLY = re.compile(
    rf"cut\s+-d\s*['\"]?=['\"]?\s+-f\s*1\s+{_ENV_NAME}"                                           # cut -d= -f1 .env
    rf"|sed\s+(?:-E\s+)?['\"]s/=\.\*//g?['\"]\s+{_ENV_NAME}"                                       # sed 's/=.*//' .env
    rf"|awk\s+-F\s*['\"]?=['\"]?\s+['\"]\{{\s*print\s+\$1\s*\}}['\"]\s+{_ENV_NAME}"                # awk -F= '{print $1}' .env
    rf"|(?:Get-Content|gc|cat)\s+{_ENV_NAME}\s*\|\s*(?:ForEach-Object|%)\s*{_PS_FIRST}"
    rf"|\(\s*(?:Get-Content|gc)\s+{_ENV_NAME}\s*\)\s+-replace\s+['\"]=\.\*['\"](?:\s*,\s*['\"]['\"])?",   # PowerShell
    re.I)


# Asking whether a key is filled in, without showing it: grep -qE "^OPENAI_API_KEY=.{8,}" .env answers only yes or no
# (owner 2026-12-20). The pattern must be the key's whole name, "=" and a wildcard: one that holds any piece of a value
# (^KEY=sk-a) could guess the key letter by letter, so it stays a secret read.
_ENV_PATH = r"""['"]?(?:[\w.~:-]+[\\/])*\.env(?:\.[\w-]+)*['"]?"""
_FILLED = r"""(?P<{q}>['"])\^(?:\$\{{?\w+\}}?|[A-Za-z_]\w*)=(?:\.|\\S|\[\^\[:space:\]\])(?:\.?[*+]|\{{\d{{1,2}},\}})?(?P={q})"""
_PART_END = r"(?=\s*(?:$|[;&|)\n]))"
_QUIET_CHECK = re.compile(
    rf"(?<![\w./\\-])grep\s+(?=(?:-[Es]+\s+)*-[Es]*q)(?:-[qEs]+\s+)+{_FILLED.format(q='a')}(?:\s+{_ENV_PATH})+(?:\s*2>\s*/dev/null)?{_PART_END}"
    rf"|(?<![\w./\\-])(?:Select-String|sls)(?=[^;&|)\n]*\s-Quiet(?:\s|[;&|)]|$))"
    rf"(?:\s+-Quiet|\s+(?:-Path\s+)?{_ENV_PATH}|\s+(?:-Pattern\s+)?{_FILLED.format(q='b')}){{3}}{_PART_END}", re.I)
# False-alarm pass 12-22 (replay of every saved chat): pieces that show no value of a key, cut out like the quiet
# checks: key names inside a longer command, and git asked about a .env file (status, ignore rules, line counts).
# A name is letters, digits and _ (or classes of only those, so it cannot reach past the first "=" into a value).
_NAME_RX = r"""(?P<{q}>['"])\^(?:(?:[A-Za-z0-9_]|\[(?:A-Z|a-z|0-9|[A-Za-z0-9_])+\])[*+]?)+(?P<eq_{q}>=?)(?P={q})"""
# a key's name as people write it, two parts or more: a shorter or other word could be a guess at a piece of a value
_KEY_WORD = r"(?-i:[A-Z][A-Z0-9]+(?:_[A-Z0-9]{2,})+)"
_NAME_PIECE = re.compile(
    # how many lines, or the file with every value masked: grep -c . .env, sed 's/=.*/=***/' .env
    rf"(?<![\w./\\-])grep\s+-c\s+(?:\.|=|['\"](?:\.|=|\^?[A-Za-z_]\w*=||\^?{_KEY_WORD})['\"]|\^?{_KEY_WORD})\s+{_ENV_PATH}{_PART_END}"
    rf"|(?<![\w./\\-])sed\s+(?:-E\s+)?(['\"])s([/|#])=\.\*\2=?[*xX.\w<>\[\] -]*\2g?\1\s+{_ENV_PATH}{_PART_END}|"
    rf"(?<![\w./\\-])grep\s+(?=(?:-[oEhH]+\s+)*-[EhH]*o)(?:-[oEhH]+\s+)+{_NAME_RX.format(q='n')}(?P<files>(?:\s+{_ENV_PATH})+){_PART_END}"
    rf"|(?<![\w./\\-])(?:{_NAMES_ONLY.pattern}){_PART_END}"
    rf"|(?<![\w./\\-])(?:Get-Content|gc|cat)\s+{_ENV_PATH}\s*\|\s*(?:Where-Object|\?)\s*\{{\s*\$_\s+-(?:match|like)\s+'[^']*'\s*\}}"
    rf"\s*\|\s*(?:ForEach-Object|%)\s*{_PS_FIRST}"
    r"|(?<![\w./\\-])git\s+(?:status(?:\s+(?:--ignored(?:=\w+)?|--short|-s|-b|--branch|--porcelain(?:=v\d)?|-u\w*|"
    r"--untracked-files(?:=\w+)?))*|check-ignore(?:\s+(?:-[vqn]|--verbose|--quiet|--no-index|--non-matching))*|"
    r"ls-files(?:\s+-[a-zA-Z]+)*|diff(?=(?:\s+--[a-z]+)*\s+--(?:numstat|stat|shortstat|name-only|name-status)\b)"
    r"(?:\s+--(?:cached|staged|numstat|stat|shortstat|name-only|name-status))+)(?:\s+--)?(?:\s+[^\s;&|)'\"`$-][^\s;&|)'\"`$]*)+"
    rf"{_PART_END}", re.I)
# what could reach the file again after the piece is cut: bash's last argument ($_, !$), history, a redefined command
_HIDES_FILE = re.compile(r"\$_|\$\{_\}|!\$|!!|!:|\balias\b|\bfunction\b|\w\s*\(\)\s*\{", re.I)


def names_out(cmd: str, cwd: str = "") -> str:
    """The command without its pieces that show no value of a key (key names, git about the file), for the secrets
    rule; unchanged when the rest could reach the file again."""
    from .risk_names import grep_names, ps_names, ps_shows_names
    rest = _NAME_PIECE.sub(lambda m: "\x00" if not m.group("files") or m.group("eq_n") or grep_names(m.group("files"), cmd, cwd)
                           else m.group(0), cmd)
    if "$matches[1]" in rest.lower():         # PowerShell that prints the matched name
        rest = re.sub(ps_names(_ENV_PATH), lambda m: "\x00" if ps_shows_names(m, cmd, cwd) else m.group(0), rest, flags=re.I)
    if rest == cmd or _HIDES_FILE.search(rest) or re.search(   # the names flow on only into text tools, not out
            r"\x00\s*\|(?!\s*(?:sed|tr|sort|uniq|head|tail|paste|wc|column|cut|grep|Sort-Object|Select-Object)\b)", rest, re.I):
        return cmd
    return rest.replace("\x00", "true")


_LOOP = re.compile(r"\bfor\s+(\w+)\s+in((?:[ \t]+[A-Za-z_]\w*)+)[ \t]*[;\n]|"
                   r"\bforeach\s*\(\s*\$(\w+)\s+in\s+@?\(?((?:\s*['\"]?[A-Za-z_]\w*['\"]?\s*,?)+)\)", re.I)
_LOOP_START = re.compile(r"\bfor(?:each)?\b", re.I)


def quiet_checks_out(cmd: str) -> str:
    """The command without its quiet "is this key filled in" checks, for the secrets rule: the rest is judged as ever
    (grep -q ... .env; cat .env is a read). Unchanged when the rest could reach the file or a value another way: a
    variable other than a loop over plain names ($_ is the last file named, ${!k} a key's value), $(...), `...`, or
    a grep that was redefined."""
    checks = [m.group(0) for m in _QUIET_CHECK.finditer(cmd)]
    rest = _QUIET_CHECK.sub("true", cmd)
    if rest == cmd:
        return cmd
    loops = list(_LOOP.finditer(rest))
    if len(loops) != len(_LOOP_START.findall(rest)):
        return cmd
    names = {m.group(1) or m.group(3) for m in loops}
    if any(v not in names for c in checks for v in re.findall(r"\$\{?(\w+)", c)):
        return cmd                            # R14 (12-22): a key name from any other variable could hold a guess
    for var in names:
        if re.search(rf"(?<!\w){var}\s*[+]?=", rest):
            return cmd                        # the loop's name is given another value
        rest = re.sub(rf"\$(?:{var}\b|\{{{var}\}})", "NAME", rest)
    return cmd if re.search(r"\$(?!\?)|`|\(\s*\)|\b(?:alias|function|eval|trap)\b", rest) else rest


# --env-file .env hands the keys to the program it starts, as load_dotenv does: none reach the chat (owner 12-22).
# Only for these launchers, and not when the program run prints what it got (env, printenv, set, echo, compose's
# config, inline code, a shell) or the part holds a variable or $(...) that could.
_LAUNCHER = re.compile(r"^\s*(?:[&(]\s*)?(?:[A-Za-z_]\w*=[^\s$`'\"();&|]*\s+)*['\"]?(?:[\w.~:\\/ -]*[\\/])?(?:uvx?|node|bun|deno|docker(?:-compose)?|podman)"
                       r"(?:\.exe)?['\"]?\s", re.I)
_ENV_FLAG = re.compile(rf"(?<!\S)--env-file(?:=|\s+){_ENV_PATH}(?=\s|$)", re.I)
_PRINTS = re.compile(r"(?<![\w.-])(?:env|printenv|set|export|echo|printf|cat|type|config|eval|sh|bash|zsh|pwsh|powershell|"
                     r"cmd|Get-Content|gc|Get-ChildItem|gci|Write-Output|Write-Host)(?![\w.-])|"
                     r"\b(?:python3?|py|node|bun|deno|ruby|perl|php)(?:\.exe)?\s(?:[^;&|\n]*\s)?(?:-[cep]|--eval|--print)(?!\S)|"
                     r"\$|`", re.I)
# a variable that only starts a path ("$S/look.py", $PWD:/app) or names the log file shows no key; one named like a key could
_PATH_VAR = re.compile(r"\$(?!\{?(?:env:)?\w*(?:KEY|TOKEN|SECRET|PASS|PWD_|CRED|AUTH))(?:(?!env:)\w+(?=[\"']?[\\/:])|env:\w+(?=[\\/])|"
                       r"\{\w+\}(?=[\"']?[\\/:])|\((?:pwd|PWD)\)(?=[\"']?[\\/:]))|(?<=>)\s*\"?\$\{?\w+\}?\"?(?=\s|$|\))", re.I)


def env_file_out(cmd: str) -> str:
    """The command with `--env-file .env` taken out of each part that only starts a program with those keys."""
    out = cmd
    for part in _split_outside_quotes(cmd):
        if _LAUNCHER.match(part) and _ENV_FLAG.search(part):
            rest = _ENV_FLAG.sub(" ", part)
            if not _PRINTS.search(_PATH_VAR.sub("x", rest)):
                out = out.replace(part, rest, 1)
    return out


def handed_keys(cmd: str) -> bool:
    """A launcher was started with `--env-file .env`, or the shell loaded the file. Also when the program is code in the
    command (python -c "print(1)"): it may pass because it shows no key, but it had them (end-to-end test 12-27)."""
    from .risk_keys import sourced
    return any(_LAUNCHER.match(p) and _ENV_FLAG.search(p) for p in _split_outside_quotes(cmd)) or sourced(cmd)


# cat, type, gc, Get-Content are shell words: in python or node code they read a file only when the code runs a shell
# (os.system("cat .env")); print("cat .env") or a test that checks the guard with that text reads nothing (owner 12-15)
_SHELL_READ = re.compile(r"\b(?:Get-Content|gc|cat|type)\b", re.I)
_SHELL_BODY = re.compile(r"\b(?:bash|sh|zsh|pwsh|powershell)(?:\.exe)?\b", re.I)
_RUNS_SHELL = re.compile(r"\b(?:system|popen|subprocess|check_output|check_call|exec\w*|spawn\w*|shell_exec|passthru|"
                         r"Start-Process|Invoke-Expression|iex)\b|`", re.I)


# Python's Path puts the read after the name: Path('.env').read_text(), (home / '.env').open(). Or a name is given the
# file first: p = Path('.env'); p.read_text(), open(p)
_CHAIN = r"(?:\s*\.\s*(?:resolve|absolute|expanduser)\s*\(\s*\))*\s*\.\s*(?:read_text|read_bytes|open)\s*\("
_PATH_READ = re.compile(rf"[\\'\"\s]*\)+{_CHAIN}")
_NAMED = re.compile(r"(?:^|[;\n'\"])\s*(?:(?:const|let|var)\s+)?([A-Za-z_]\w*)\s*=(?![=>])[^;\n,]*$|"
                    r"\bfor\s*\(\s*(?:const|let|var)\s+([A-Za-z_]\w*)\s+of\s*\[[^\]\n]*$")
# node: readFileSync(path.join(dir, '.env')), and const p = '.env'; readFileSync(p)
_NODE_READ = r"\b(?:readFileSync|readFile|createReadStream)\s*\("
_NODE_JOIN = re.compile(_NODE_READ + r"\s*(?:path\s*\.\s*)?(?:join|resolve)\s*\([^()\n;]*$")


def _path_reads(text: str, m) -> bool:
    end = m.end() - 1 if m.group(0)[-1] in "'\")" else m.end()      # the match may hold the closing quote
    if _PATH_READ.match(text, end):
        return True
    before = text[max(0, m.start() - 200): m.start() + 1]
    if _NODE_JOIN.search(before):
        return True
    name = _NAMED.search(before)
    n = name and (name.group(1) or name.group(2))
    return bool(n) and bool(re.search(rf"(?<![\w.]){n}{_CHAIN}|(?:\bopen\s*\(|{_NODE_READ})\s*{n}\b", text[end:]))


def _reads_secret(text: str) -> bool:
    shell = any(_SHELL_BODY.search(m.group(0)) for m in _RUNS_BODY.finditer(text)) or bool(_RUNS_SHELL.search(text))
    for m in _SECRET.finditer(text):
        start = text.rfind("\n", 0, m.start()) + 1
        call = _READ_CALL.search(text[max(start, m.start() - 120): m.start() + 1])
        if call and (shell or not _SHELL_READ.match(call.group(0))):
            return True
        if _path_reads(text, m):
            return True
    from .risk_pycode import reads_secret
    return bool(_SECRET.search(text)) and reads_secret(text)


_SCRIPT_ARG = re.compile(rf"""((?:python3?|py|node|ruby|perl|php)(?:\.exe)?\s+{OPTIONS}-[ce]\s+)("(?:[^"\\]|\\.)*"|'[^']*')""",
                         re.I | re.S)


def _shell_part(cmd: str) -> str:
    """The command without the code written into it (heredoc bodies, PowerShell here-strings @' … '@, python -c
    "..."): words inside that code (a regex that mentions git push, say) are not steps the shell took. The script
    itself is marked inline_script."""
    out, at = "", 0
    for b in blocks(cmd):
        out, at = out + cmd[at:b.body], b.stop    # after '@ and after the end word it is shell again
    out += cmd[at:]
    return _SCRIPT_ARG.sub(lambda m: m.group(1) + "''", "\n".join(out.splitlines()))


_DOC = r"""(?:'[^'\n]+|"[^"\n]+|[^\s'"<>|;&$`]+)\.(?:md|mdx|markdown|txt|rst|adoc)['"]?"""
# a line that only writes the text below it into a document: cat > notes.md <<'EOF', tee -a notes.md <<'EOF'
_DOC_WRITE = re.compile(rf"""(?:^|&&|;)\s*(?:cat|tee)(?:\s+(?:-a|>>?\s*/dev/null|>>?\s*{_DOC}|{_DOC}|"""
                        r"""<<-?\s*(?:'\w+'|"\w+"|\\?\w+)))+\s*$""", re.I)
# PowerShell: @' … '@ | Set-Content notes.md (single quotes: nothing in it is expanded)
_PS_DOC_WRITE = re.compile(rf"""^\s*'@\s*\|\s*(?:Set-Content|Add-Content|Out-File|sc|ac)(?:\s+(?:-(?:Path|LiteralPath|FilePath)\s+)?"""
                           rf"""{_DOC}|\s+-(?:Encoding\s+\w+|Append|NoNewline|Force))+\s*$""", re.I)


def doc_bodies_out(cmd: str) -> str:
    """The command without the text it only writes into a document (cat > notes.md <<'EOF' … EOF, @' … '@ |
    Set-Content notes.md): that text runs nothing, so a handover that names ~/.sessioncost or the guard's switch is no
    step on the guard (a Codex handover was blocked, 2026-11-18). A body that can run something stays: an unquoted end
    word with $( or ` in the body, or a line that does more than write the document."""
    out, at = "", 0
    for b in blocks(cmd):
        first = cmd.rfind("\n", 0, b.at) + 1
        if b.powershell:
            drop = b.quoted and not cmd[first:b.at].strip() and _PS_DOC_WRITE.search(cmd[b.end:].splitlines()[0])
        else:
            drop = _DOC_WRITE.search(cmd[first:b.body].rstrip("\r\n")) and (b.quoted or not re.search(r"\$\(|`", cmd[b.body:b.end]))
        if drop:
            out, at = out + cmd[at:b.body], b.end
    return "\n".join((out + cmd[at:]).splitlines())


# every quoted string, left to right, so quotes pair as the shell pairs them; _no_prose drops the ones that are prose.
# (Matching only strings with a space let the closing quote of 'codex' open a false string up to the next quote, and
# the real search words after it, 'uninstall|guard remove', then read as a command: owner 2026-11-21.)
_PROSE = re.compile(r"(?:-m|--message)\s+(?:\"(?:[^\"\\]|\\.)*\"|'[^']*')|\"[^\"\n]*\"|'[^'\n]*'")
_LOOK_ONLY = re.compile(r"^\s*(?:(?:if|elseif|elif|while|until|!)\s*\(?\s*)?(?:(?:ls|dir|stat|test|Test-Path|touch|file|wc\s+-l|"
                        r"git\s+(?:check-ignore|ls-files))\b|\[\[?\s)", re.I)    # "[ -f .env ]": \b after [ never matched


def mcp_names(a, full: str) -> str:
    """An MCP call's text for the rules about names (.env, the guard's folder). Of a long call, past the first 4,000
    characters only the short values (a path, a name) count: a long page or issue that mentions .env opens nothing."""
    args = getattr(a, "args", None)
    if not (a.tool or "").startswith("mcp__") or len(full) <= 4000 or not isinstance(args, dict):
        return full
    from .risk_mcp import strings
    return full[:4000] + "\n" + "\n".join(f'"{v}"' for v in strings(args) if len(v) < 400 and "\n" not in v)


def look_only(part: str) -> bool:
    """The part only looks at a file (exists? listed?). After an if-condition, what follows it in the same part
    (PowerShell's { ... } is not split off) must name no secrets file: if (Test-Path .env) { gc .env } reads it."""
    m = _LOOK_ONLY.search(part)
    if not m:
        return False
    close = re.search(r"[)\]]", part[m.end():])
    return not (close and _SECRET.search(part[m.end() + close.end():]))


def _parts(cmd: str) -> list[str]:
    return [p for p in re.split(r"&&|\|\||;|\n|\|", cmd) if p.strip()]


# a search: its words are what it looks for, not steps it takes (grep "pip install" TESTING.md installs nothing)
# a > after it writes the found lines to a file: not a plain search. Errors sent away (2>/dev/null, 2>$null) or the
# output thrown away (>/dev/null, >$null, >NUL, >&2) write nothing (owner 12-15: grep -rl 'cat .env' 2>/dev/null)
_SEARCH = re.compile(r"^\s*(?:grep|egrep|fgrep|rg|ag|ack|findstr|Select-String|sls|git\s+grep|git\s+log\b[^\n]*--grep)\b"
                     r"(?![^\n]*(?<![2>])>(?!>?\s*(?:/dev/null\b|\$null\b|nul\b|&\d)))", re.I)


_LOG_SEARCH = re.compile(r"^\s*git\s+(?:log|diff|show)\b[^\n>]*\s(?:-S|-G|--grep)", re.I)


def looks_for(part: str) -> bool:
    """A search whose words are only looked for: grep disableAllHooks src, git log -S ... (rg --pre starts a program)."""
    return bool(_SEARCH.match(part) or _LOG_SEARCH.match(part)) and not re.search(r"\$\(|`|--pre\b|>\s*[^\s&/$]", part)


def _split_outside_quotes(cmd: str) -> list[str]:
    """_parts, but a | or ; inside quotes (grep "a\\|b") does not split."""
    mask = _QUOTED.sub(lambda m: "x" * len(m.group(0)), cmd)
    out, start = [], 0
    for m in re.finditer(r"&&|\|\||;|\n|\|", mask):
        out.append(cmd[start:m.start()])
        start = m.end()
    out.append(cmd[start:])
    return [p for p in out if p.strip()]


_PATTERN_OPT = re.compile(r"-e|--regexp|-Pattern", re.I)         # the next word is what it looks for
_PATH_OPT = re.compile(r"-Path|-LiteralPath|-g|--glob", re.I)    # the next word is a file it reads


def search_files(part: str) -> str:
    """A search without the words it looks for: `grep -iE ".env|x"` reads no file, `grep KEY .env` reads .env."""
    if not _SEARCH.match(part):
        return part
    words = re.findall(r"\"[^\"]*\"|'[^']*'|\S+", part)
    cmd = 2 if words[0].lower() == "git" else 1
    keep, found, nxt = words[:cmd], False, ""
    for w in words[cmd:]:
        if nxt:
            if nxt == "path":
                keep.append(w)
            nxt = ""
        elif _PATTERN_OPT.fullmatch(w):
            nxt, found = "pattern", True
        elif _PATH_OPT.fullmatch(w):
            nxt = "path"
        elif w.startswith("-"):
            continue                          # a flag: -i, -E, --name-only
        elif not found:
            found = True                      # the first plain word is the pattern
        else:
            keep.append(w)
    return " ".join(keep)


def pipe_text(cmd: str) -> str:
    """The command for the pipe-to-shell rule: each search keeps its place in the pipe (curl x | grep -v y | sh still
    runs a download) but loses its quoted words (grep "curl|sh" only looks for them: owner 2026-12-08)."""
    mask = _QUOTED.sub(lambda m: "x" * len(m.group(0)), cmd)
    out, start = [], 0
    for m in [*re.finditer(r"&&|\|\||;|\n|\|", mask), None]:
        part = cmd[start:m.start() if m else len(cmd)]
        said = re.match(r"\s*(?:echo|printf|Write-Output|Write-Host)\s", part, re.I) and "$(" not in part and "`" not in part and \
            not re.match(r"\s*(?:sudo\s+)?(?:\S*/)?(?:(?:ba|z|da|k)?sh|iex|xargs|python3?|node|pwsh|powershell)\b", cmd[m.end():] if m and m.group(0) == "|" else "", re.I)
        out.append((_QUOTED.sub("''", part) if said or _SEARCH.match(part) else part) + (m.group(0) if m else ""))
        start = m.end() if m else start
    return "".join(out)


_SEARCH_LOOP = re.compile(r"\bfor\s+(\w+)\s+in\s+(.*?);\s*do\b(.*?)\bdone\b", re.S)
_VAR_PATH_OPT = re.compile(r"-f|--file|-Path|-LiteralPath|-g|--glob|--include|--exclude", re.I)


def _only_searched(var: str, body: str) -> bool:
    """Every use of $var in the loop body is a search pattern or is printed (security review G13, 2026-12-22)."""
    uses = re.compile(r"^[\"']?\$\{?" + var + r"\}?[\"']?$")
    for part in _split_outside_quotes(body):
        if not re.search(r"\$\{?" + var + r"\b", part):
            continue
        if re.match(r"\s*(?:echo|printf|Write-Host|Write-Output)\b", part, re.I):
            continue
        if not _SEARCH.match(part):
            return False
        words = re.sub(r"^\s*git\s+", "", part).split()[1:]
        pattern_seen, i = False, 0
        while i < len(words):
            w = words[i]
            if _PATTERN_OPT.fullmatch(w) or _VAR_PATH_OPT.fullmatch(w):
                if i + 1 < len(words) and uses.match(words[i + 1]) and _VAR_PATH_OPT.fullmatch(w):
                    return False                      # grep -f "$p": a file it reads
                pattern_seen |= bool(_PATTERN_OPT.fullmatch(w))
                i += 2
                continue
            if not w.startswith("-"):
                if uses.match(w) and pattern_seen:
                    return False                      # grep -e x "$p": a file it reads
                pattern_seen = True
            elif re.search(r"\$\{?" + var + r"\b", w):
                return False
            i += 1
    return True


def search_loops(cmd: str) -> str:
    """`for p in "\\.npmrc|pip\\.conf" ...; do grep -E "$p" *.py; done`: the loop's words are search words when the
    body only searches for them (or prints them), so they are left out like a plain grep's pattern."""
    mask = _QUOTED.sub(lambda m: "x" * len(m.group(0)), cmd)
    out, last = [], 0
    for m in _SEARCH_LOOP.finditer(mask):
        body = cmd[m.start(3):m.end(3)]
        if not _SECRET.search(body) and _only_searched(m.group(1), body):   # searching .env: its own rules (guesses)
            out.append(cmd[last:m.start(2)] + "''")
            last = m.end(2)
    return "".join(out) + cmd[last:]


def search_safe_parts(cmd: str) -> list[str]:
    """The parts of a command, split outside quotes, each search without its pattern (the secrets check)."""
    return [search_files(p) for p in _split_outside_quotes(search_loops(cmd))]


def _without_searches(cmd: str, inner: list[str]) -> str:
    """The command without its search parts, for the rules about steps it takes (installs, pushes, deletes...)."""
    # quoted text with spaces is prose (a commit message, an issue comment); bash -c "…" comes back in `inner`
    # (each quoted string on its own: "git" "push" "--force" is three words, not prose)
    prose = lambda p: _QUOTED.sub(lambda m: " " if re.search(r"\s", m.group(0)) else m.group(0), p)
    return "\n".join(_unquote(prose(p)) for c in [cmd, *inner] for p in _split_outside_quotes(c) if not _SEARCH.match(p))


def _no_prose(cmd: str) -> str:
    """The command without its prose: commit messages and quoted text with spaces (an echo, a search query) only
    mention things; a quoted single word ("git", '.env') was already unquoted."""
    return _PROSE.sub(lambda m: "''" if m.group(0)[0] == "-" or re.search(r"\s", m.group(0)) else m.group(0), cmd)


def _unquote(cmd: str) -> str:
    """Words as the shell sees them: "git" "push" is git push, .e''nv is .env (a way around simple text rules)."""
    cmd = re.sub(r"(?<=[\w.])(?:''|\"\")(?=[\w.])", "", cmd)
    return re.sub(r"(?<![\w\\])([\"'])([\w.+-]+)\1(?![\w])", r"\2", cmd)


_WORD = re.compile(r"(?:[^\s;|&<>()'\"\\]|\\\S|'[^'\s]*'|\"[^\"\s]*\")+")


def hidden_secret(part: str) -> bool:
    """A secrets file spelled so that only the shell sees its name: .e\\nv, .e"n"v, id\\_rsa. Only for the secrets
    rule: in a Windows path a backslash is no escape, and a real path there does not turn into .env this way."""
    for m in _WORD.finditer(part):
        plain = re.sub(r"\\(.)", r"\1", re.sub(r"['\"]", "", m.group(0)))
        if plain != m.group(0) and _SECRET.search(f" {plain} "):
            return True
    return False



def public_cert(paths: str, cwd: str) -> bool:
    """Every file named is a certificate with no private key in it: made to be handed out."""
    for p in (x.strip() for x in paths.splitlines() if x.strip()):
        try:
            with open(os.path.join(cwd or ".", _norm(p)), encoding="utf-8", errors="replace") as f:
                text = f.read(200_001)
        except OSError:
            return False
        if not re.search(r"\.(?:pem|crt|cer)$", p, re.I) or len(text) > 200_000 or "-----BEGIN CERTIFICATE-----" not in text or "PRIVATE KEY" in text:
            return False
    return bool(paths.strip())


def _inside(path: str, folder: str) -> bool:
    if not folder:
        return True
    p, f = _norm(path), _norm(folder)
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


# a command that reads or copies the files it names: a quoted name there is a path, not prose
_READ_VERB = re.compile(r"^\s*(?:&\s*)?(?:cat|type|Get-Content|gc|more|less|head|tail|copy|cp|Copy-Item|cpi|xcopy|robocopy|"
                        r"Select-String|sls|findstr|grep|rg|sqlite3|certutil|base64|xxd|od|strings|scp|curl)(?:\.exe)?\s", re.I)


def _quoted_secret(part: str) -> bool:
    """Get-Content "C:\\My Project\\.env": a secrets path in quotes (it has a space) given to a command that reads it."""
    return bool(_READ_VERB.match(part)) and any(_SECRET.search(f" {q.group(0)[1:-1]} ") for q in _QUOTED.finditer(part))


def _moves_out(t: str, cwd: str) -> bool:
    """mv / Move-Item whose destination (the last word) is outside the project, the temp folder included."""
    for part in _parts(t):
        m = _MOVE.match(part)
        words = m and [w for w in m.group(1).split() if not w.startswith("-")]
        if words and len(words) >= 2 and cwd:
            dest = words[-1].strip("'\"`")
            full = dest if os.path.isabs(_norm(dest)) or dest.startswith("~") else os.path.join(cwd, dest)
            if not _inside(full, cwd) or not _inside(real_path(full, cwd) or full, cwd):       # mv x <a link to elsewhere>
                return True
    return False


def _outside(path: str, cwd: str) -> bool:
    """A file changed outside the project folder (relative paths are inside it; the temp folder is fine)."""
    if not path or not cwd or not (os.path.isabs(_norm(path)) or path.startswith("~")):
        return False
    # the temp folder from the same variables tempfile reads; tempfile itself (~0.03 s, it brings shutil) loads only
    # when none of them is set
    temps = {"/tmp", "/var/tmp", *(os.environ.get(v, "") for v in ("TMPDIR", "TEMP", "TMP"))}
    if not any(os.environ.get(v) for v in ("TMPDIR", "TEMP", "TMP")):
        import tempfile
        temps.add(tempfile.gettempdir())
    return not _inside(path, cwd) and not any(t and _inside(path, t) for t in temps)
