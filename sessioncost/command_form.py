"""One plain form of a command, made before any rule reads it (outside review 2026-12-25, issue #55 item 55).

Each rule used to allow for the spellings somebody had thought of, so `git --no-pager push --force` passed them all.
Here the same step gets the same words, however it is written: options before the subcommand are left out, a program
named by its path is its name, a line split with \\ is one line, and git's dangerous options come right after the
subcommand. For matching only: the user sees, and the allow rules match, the command as it was written."""
from __future__ import annotations

from . import lazy_re as re
from functools import lru_cache

_TOK = r"(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|\"'()])+"
# options that take the next word as their value; every other option before the subcommand stands alone
_GIT_VALUE = r"-[Cc]|--(?:git-dir|work-tree|namespace|super-prefix|config-env|attr-source|exec-path)"
_VALUE = {"docker|podman": r"-H|-c|-l|--(?:host|context|config|log-level|tlscacert|tlscert|tlskey|connection|url|root)",
          "kubectl|oc": r"-[ns]|--(?:namespace|context|cluster|kubeconfig|user|server|token|as|as-group|request-timeout|cache-dir)",
          "helm": r"-n|--(?:namespace|kube-context|kubeconfig|kube-apiserver|kube-token|registry-config)",
          "terraform|tofu": r"-chdir"}


def _options(value: str, alone: str) -> str:
    return rf"(?:[ \t]+(?:(?:{value})(?:=|[ \t]+){_TOK}|{alone}))+"


# put together outside the f-strings: a backslash inside their {} is a syntax error before Python 3.12
_LONG = r"--(?!env-file)[a-z][\w-]*(?:=" + _TOK + ")?"
_GIT_OPTIONS = _options(_GIT_VALUE, r"-[pP](?![\w-])|" + _LONG)
_ANY_OPTION = r"-(?!-)[\w-]+(?:=" + _TOK + ")?|" + _LONG
_GIT = re.compile(rf"\bgit(?:\.exe)?({_GIT_OPTIONS})(?=[ \t]+[A-Za-z])")
_OTHERS = [re.compile(rf"\b({tool})(?:\.exe)?{_options(val, _ANY_OPTION)}(?=[ \t]+[a-z])")
           for tool, val in _VALUE.items()]
_GIT_SET = re.compile(rf"(?<!\S)-c[ \t]+({_TOK})")
_GIT_ALIAS = re.compile(r"^[\"']?alias\.[^=\s]+=[\"']?(.*?)[\"']?$", re.I | re.S)
_BY_PATH = re.compile(r"(['\"])(?:[^'\"\n]*[\\/])?(git|docker|kubectl|helm|terraform)(?:\.exe)?\1(?=[ \t]+[\w-])", re.I)
_JOINED = re.compile(r"(?<!\\)\\\r?\n[ \t]*|`\r?\n[ \t]*")          # bash's \ and PowerShell's ` at the end of a line
_IFS = re.compile(r"\$IFS(?:\$\d)?(?!\w)|\$\{IFS[^}]*\}")
# (commit stands here so that "git push -n" in its message is not read as a step)
_GIT_SUB = re.compile(r"\b(git(?:\.exe)?[ \t]+)(push|commit|clean|reset|branch)\b([^\n;&|]*)", re.I)
_QUOTE = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'")
# a commit up to its end: a message in quotes can hold line ends, ; and &
_GIT_COMMIT = re.compile(r"\b(git(?:\.exe)?[ \t]+commit\b)((?:\"(?:[^\"\\]|\\.){0,8000}\"|'[^']{0,8000}'|[^\n;&|\"'])*)", re.I)
_TAKES_NEXT = re.compile(r"-[aeiopqsvz]*[mFCct]|--(?:message|file|author|date|reuse-message|reedit-message|template|fixup|squash|cleanup|trailer)")


def _git_options(m: re.Match) -> str:
    """git's dangerous options in the one spelling the rules know, right after the subcommand."""
    head, sub, rest = m.groups()
    words = _QUOTE.sub(lambda q: re.sub(r"\s", "_", q.group(0)[1:-1]), rest).split()
    short = lambda c: any(re.fullmatch(rf"-(?!-)[A-Za-z46]*{c}[A-Za-z46]*", w) for w in words)
    add, low = "", sub.lower()
    if low in ("push", "clean") and (short("n") or "--dry-run" in words):
        return head + sub + " --dry-run"      # it only says what it would do
    if low == "push" and (short("f") or "--mirror" in words):
        add = " --force"
    elif low == "clean" and (short("f") or "--force" in words) and not (short("n") or "--dry-run" in words):
        add = " -f"
    elif low == "reset" and any(w in ("--hard", "--har", "--ha") for w in words):
        add = " --hard"
    elif low == "branch" and (short("d") or "--delete" in words) and (short("f") or "--force" in words):
        add = " -D"
    if low == "push" and any(re.fullmatch(r"--no-verif?", w) for w in words):
        add += " --no-verify"                 # git takes any clear start of an option
    return head + sub + add + rest


def _commit_options(m: re.Match) -> str:
    """git commit with --no-verify or -n behind its message, whatever the message holds; a message about them is none."""
    value = False
    for w in _QUOTE.sub(lambda q: re.sub(r"\s", "_", q.group(0)[1:-1]), m.group(2)).split():
        if value:
            value = False
        elif w == "--":
            break
        elif re.fullmatch(r"--no-verif?y?|-[aeiopqsvz]*n[A-Za-z]*", w):
            return m.group(1) + " --no-verify" + m.group(2)
        else:
            value = bool(_TAKES_NEXT.fullmatch(w))
    return m.group(0)


def _spelled(cmd: str) -> str:
    out = _IFS.sub(" ", _JOINED.sub("", cmd))
    out = _BY_PATH.sub(lambda m: m.group(2), out)
    kept: list[str] = []                      # -c key=value is a setting of its own: judged on a line of its own

    def git(m: re.Match) -> str:
        for value in _GIT_SET.findall(m.group(1)):
            alias = _GIT_ALIAS.match(value)
            kept.append((alias.group(1)[1:] if alias.group(1).startswith("!") else "git " + alias.group(1)) if alias
                        else f"git -c {value} status")
        return "git"
    if re.search(r"\bgit(?:\.exe)?[ \t]+-", out):
        out = _GIT.sub(git, out)
    for rx in _OTHERS:
        out = rx.sub(lambda m: m.group(1), out)
    out = _CONFIG_SET.sub(r"\1", out)
    for m in _CONFIG_ALIAS.finditer(out):     # git config alias.p "push --force": what the alias will run
        kept.append(m.group(2)[1:] if m.group(2).startswith("!") else "git " + m.group(2))
    out = _SAME_TOOL.sub(lambda m: _SAME[m.group(0).lower()], "\n".join([out, *kept]))
    return _GIT_SUB.sub(_git_options, _GIT_COMMIT.sub(_commit_options, out))


# env and its options in front of a program (`env` alone prints every variable: that stays)
ENV_FRONT = r"env(?:[ \t]+(?:-[iv0S]+|-[uC][ \t]*[^\s;&|]+|--(?:ignore-environment|(?:unset|chdir|split-string)=[^\s;&|]+)|-(?=[ \t])))*[ \t]+"
# words in front that change nothing about what runs, a program by its folder, and tools that are another one's twin
_PREFIX = re.compile(r"(^|[;&|(]\s*)(?:(?:command|builtin|nohup|time|setsid|chronic|!|unbuffer|busybox|toybox|(?:caffeinate|ionice)(?:\s+-\S+)*|"
                     r"(?:npx\s+)?cross-env(?=\s+\w+=)|(?:gn)?timeout(?:\s+-\S+)*\s+[\d.]+[smhd]?|nice(?:\s+-n\s*-?\d+)?|"
                     r"stdbuf(?:\s+-\S+)+)\s+(?=[\w./~\"'$])|" + ENV_FRONT + r"(?!\d*>)(?=[\w./~\"'$]))+", re.M)
_FOLDER = re.compile(r"(^|[;&|(]\s*|\b(?:sudo|exec|xargs)\s+)(?:/usr(?:/local)?|/opt/homebrew)?/s?bin/(?=[A-Za-z])", re.M)
_CONFIG_SET = re.compile(r"(\bgit\s+config)\s+set(?=\s)")
_CONFIG_ALIAS = re.compile(r"\bgit\s+config\s+(?:--\w+\s+)*alias\.\S+\s+([\"'])([^\"'\n]+)\1")
_SAME = {"tofu": "terraform", "terragrunt": "terraform", "podman": "docker", "docker-compose": "docker compose", "podman-compose": "docker compose"}
_SAME_TOOL = re.compile(r"(?<![\w./-])(?:tofu|terragrunt|podman-compose|podman|docker-compose)(?=\s)", re.I)


# ---- the same program or word, spelled another way (third review of 2026-12-26) ----
_VERSIONED = re.compile(r"(?<![\w.-])(?:python|pypy)[23]?(?:\.\d+)*t?(?:\.exe)?(?=\s|$)", re.I)      # python3.11 is python3
_INTERPRETER = r"(?:python3?|py|node|ruby|perl|php)(?:\.exe)?"
# the options before the code: -u, --no-warnings, --input-type=module, and those with a word of their own (-X utf8, -r dotenv)
OPTIONS = (r"(?:(?:-[XWrI]|--(?:require|import|loader|input-type|env-file|check-hash-based-pycs))\s+(?!-)\S+\s+|"
           r"-[\w-]+(?:[=:.,]\S*)?\s+)*")     # one way to read each option: with two, a long row of them takes forever
_EVAL = [(re.compile(rf"(?<![\w./-])(?:bun|node)(?:\.exe)?(\s+{OPTIONS})(?:--eval|-e)(?=[\s=])"), r"node\1-e"),
         (re.compile(rf"(?<![\w./-])(?:bun|node)(?:\.exe)?(\s+{OPTIONS})(?:--print|-p)(?=[\s=])"), r"node\1-p"),
         (re.compile(r"(?<![\w./-])deno(?:\.exe)?(\s+)eval(?:\s+-[\w-]+(?:=\S+)?)*(?=\s)"), r"node\1-e")]
# python -Ic "…" and python -c"…" are python -c "…"
_GLUED = re.compile(rf"(?<![\w.-])({_INTERPRETER}\s+{OPTIONS})(-[bBdEiIOPqsSuv]{{0,8}}c|-e)(?=[\s\"'])\s*")
# uv run python -c "…": only in front of code in the command; `uv run --directory app python x.py` keeps its folder
_RUNNER = re.compile(rf"(?:\b(?:uv|poetry|pipenv|pdm|rye|hatch)(?:\.exe)?(?:\s+-[^\s;&|]+(?:\s+(?!run\b)[^\s;&|-]\S*)?)*\s+run)"
                     rf"(?:\s+-[^\s;&|]+(?:\s+(?!{_INTERPRETER}\s)[^\s;&|<-]\S*)?)*\s+(?={_INTERPRETER}\s+{OPTIONS}(?:-[cep]?(?=\s)|<<))")
# ${F:-.env} is .env when F is not set. A name that holds a key, or is always set, stays: the rules look for it
_DEFAULT = re.compile(r"\$\{(?!(?:HOME|PWD|USER|USERPROFILE)\b|\w*(?i:key|token|secret|pass|pwd|cred|auth|dsn|_url))\w+:?[-=]([^${}\s\"'`]+)\}")
_ANSI = re.compile(r"\$'((?:[^'\\\n]|\\.)*)'")
_ANSI_CHAR = re.compile(r"\\(?:x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|([0-7]{1,3}))")


def _ansi(m: re.Match) -> str:
    """$'\\x2eenv' as the shell reads it: '.env'."""
    if not _ANSI_CHAR.search(m.group(1)):
        return m.group(0)
    said = _ANSI_CHAR.sub(lambda c: chr(int(c[1] or c[2], 16) if c[1] or c[2] else int(c[3], 8) & 255), m.group(1))
    return "'" + re.sub(r"[\x00-\x1f']", " ", said) + "'"


def _one_spelling(cmd: str) -> str:
    if "|&" in cmd:
        cmd = cmd.replace("|&", "| ")
    if "$'" in cmd:
        cmd = _ANSI.sub(_ansi, cmd)
    if "${" in cmd:
        cmd = _DEFAULT.sub(r"\1", cmd)
    if re.search(r"python|pypy", cmd, re.I):
        cmd = _VERSIONED.sub(lambda m: "python3" if re.search(r"\d|pypy", m[0]) else m[0], cmd)
    if re.search(r"\b(?:bun|node|deno)\b", cmd):
        for rx, to in _EVAL:
            cmd = rx.sub(to, cmd)
    if re.search(r"\s-[a-zA-Z]{0,8}[ce][\s\"']", cmd):
        cmd = _GLUED.sub(lambda m: f"{m[1]}-{m[2][-1]} ", cmd)
    return _RUNNER.sub("", cmd) if re.search(r"\brun\b", cmd) else cmd


# A=1 B="x y" in front of a program, also after env and inside bash -c "..."
_VALUE_SET = r"(?:\"[^\"\n]*\"|'[^'\n]*'|\$\([^()\n]*\)|`[^`\n]*`|[^\s;&|\"'()`])*"
_ASSIGNED = re.compile(rf"(^|[;&|(`]\s*|\s-\w{{0,8}}c\s+[\"'])(?:{ENV_FRONT})?(?:[A-Za-z_]\w*\+?={_VALUE_SET}[ \t]+)+(?=[\w./~\"'$\\])", re.M)


def _steps_only(cmd: str) -> str:
    """The command without the texts written into it (cat > x <<'EOF' ... EOF), but with one a shell runs (bash <<'EOF')."""
    from .risk_heredoc import blocks
    out, at = "", 0
    for b in blocks(cmd):
        if b.at >= at:
            line = "" if b.powershell else re.sub(r"^<<-?[ \t]*[^\s;&|]+", "", cmd[b.at:b.body].split("\n", 1)[0])
            runs = not b.powershell and re.search(r"\b(?:ba|z|da|k)?sh\b[^\n;&|]*$", cmd[at:b.at])
            out += cmd[at:b.at] + line + "\n" + (cmd[b.body:b.end] if runs else "")
        at = max(at, b.stop)
    return out + cmd[at:]


def _unassigned(cmd: str) -> str:
    """A=1 printenv is printenv (review 2026-12-29). The settings themselves mean something to some rules (HUSKY=0,
    LD_PRELOAD=x), so the command stays and the reading without them comes behind it."""
    if not _ASSIGNED.search(cmd):
        return cmd
    steps = _steps_only(cmd)
    bare = _ASSIGNED.sub(r"\1", steps)
    half = bare[:len(bare) // 2]
    return cmd if bare == steps or bare == f"{half}\n{half}" else f"{cmd}\n{bare}"      # the second: read this way before


@lru_cache(maxsize=32)
def plain(cmd: str) -> str:
    """The command as the rules read it; unchanged when it is written plainly."""
    cmd = (cmd or "").replace("\0", "")
    if "=" in cmd:
        cmd = _unassigned(cmd)
    if "bin/" in cmd:
        cmd = _FOLDER.sub(r"\1", cmd)
    cmd = _one_spelling(_PREFIX.sub(r"\1", cmd))
    return _spelled(cmd) if cmd and re.search(r"[\\`]\r?\n|\$\{?IFS|git|docker|podman|kubectl|\boc\b|helm|terraform|tofu|terragrunt", cmd, re.I) else cmd or ""


# ---- a backtick inside a PowerShell word, and the words handed to a script (review 2026-12-28) ----
_TICKED = re.compile(r"[^\s;|&()'\"<>=,]*`[^\s;|&()'\"<>=,]*")
_TICK = re.compile(r"`(?=[A-Za-z1-9._\\/:-])(?![abfnrtv])")            # `n, `t ... stand for a letter of their own, `$ for a plain $
_PS_WORD = re.compile(r"^(?:[A-Za-z]+-[A-Za-z]+|iex|iwr|irm|gc|cat|type|ri|rm|del|rd|gci|saps|sc|ac|curl|powershell|pwsh|cmd|reg|git)(?:\.exe)?$|"
                      r"\.(?:env|ssh|sessioncost|aws|npmrc|netrc|pem|key)\b|id_rsa|id_ed25519", re.I)


def ticks_out(cmd: str, powershell: bool) -> str:
    """Get-C`ontent .`env as PowerShell reads it. Other shells run what stands between two backticks, and most agents do not
    say which shell it is: there the command stays, and the PowerShell reading comes behind it when it names something, splits
    an option (--f`orce), or cannot be the other shells' (one backtick without its pair)."""
    if "`" not in cmd:
        return cmd
    if powershell:
        return _TICK.sub("", cmd)
    split = [w for m in _TICKED.finditer(cmd) if (w := _TICK.sub("", inside := m.group(0).strip("`"))) != inside]
    named = any(w.startswith("-") or _PS_WORD.search(w) for w in split) or (split and cmd.count("`") % 2)
    return cmd + "\n" + _TICK.sub("", cmd) if named else cmd


_HANDED = re.compile(r"\"\$(?:\{([\d@*])\}|([\d@*]))\"|\$(?:\{([\d@*])\}|([\d@*]))")
_BY_OTHER_WAY = re.compile(r"\bshift\b|\bfor\s+\w+\s*(?:;|\n|do\b)|\$\{[\d@*!]\W|\bgetopts\b")


_SHELL = re.compile(r"(?:.*[\\/])?(?:((?:ba|z|da|k)?sh)|(pwsh|powershell)|cmd)(?:\.exe)?", re.I | re.S)
_FRONT = re.compile(r"-.*|\w+=.*|[\d.]+[smhd]?|(?:.*/)?(?:env|sudo|doas|nohup|nice|time|timeout|setsid|exec|command|stdbuf)", re.S)
_PS_RUNS = re.compile(r"-c(?:o(?:m(?:m(?:a(?:nd?)?)?)?)?)?", re.I)
_PS_VALUE = re.compile(r"-(?:ex|ep|w|v|o|in|ps|cu|config|set|wd)\w*", re.I)
_PS_OTHER = re.compile(r"-(?:f(?:ile?)?|e|ec|en\w*)", re.I)             # a script file, or an encoded command: no words to fill in


def _script_at(words: list[str]) -> tuple[int, bool]:
    """(where the script stands after a shell's options, whether it is the shell's own command line: PowerShell and cmd);
    (0, False) when no script is given in the words. words[0] is the shell."""
    kind, i, given = _SHELL.fullmatch(words[0]), 1, False
    if not kind:
        return 0, False
    while i < len(words):
        w = words[i]
        if kind.group(1):                     # bash -e -o pipefail -c '...', bash -ce '...', bash -c -e '...'
            if w == "--" or not re.match(r"[-+].", w):
                i += w == "--"
                break
            if w.startswith("--"):
                i += w in ("--rcfile", "--init-file")
            else:
                given = given or (w[0] == "-" and "c" in w)
                i += "o" in w or "O" in w
        elif kind.group(2):
            if _PS_RUNS.fullmatch(w):
                return (i + 1, True) if i + 1 < len(words) else (0, False)
            if not w.startswith("-") or _PS_OTHER.fullmatch(w):
                return 0, False
            i += bool(_PS_VALUE.fullmatch(w))
        elif re.fullmatch(r"/[ck]", w, re.I):
            return (i + 1, True) if i + 1 < len(words) else (0, False)
        elif not w.startswith("/"):
            return 0, False
        i += 1
    return (i, False) if given and i < len(words) else (0, False)


def _filled(words: list[str], at: int, own: bool) -> str:
    """The script at words[at], with the words after it in the place of $1, $2 ..."""
    import shlex
    script, rest = words[at], words[at + 1:]
    if own or not rest:
        return " ".join(words[at:])           # PowerShell and cmd: every word after it belongs to the command

    def value(m: re.Match) -> str:
        n = next(g for g in m.groups() if g)
        return shlex.join(rest[1:]) if n in "@*" else shlex.quote(rest[int(n)]) if int(n) < len(rest) else ""
    said = _HANDED.sub(value, script)
    return said + "\n" + shlex.join(words) if _BY_OTHER_WAY.search(script) else said


def script_words(words: list[str]) -> str:
    """A command sent as a list of words, as one line: ["bash", "-e", "-c", "cat $1", "x", ".env"] is `cat .env`."""
    import shlex
    start = next((i for i, w in enumerate(words) if not _FRONT.fullmatch(w)), 0)
    at, own = _script_at(words[start:]) if words else (0, False)
    if not at:
        return shlex.join(words)
    said = _filled(words[start:], at, own)
    return said + "\n" + shlex.join(words) if start else said      # env A=1 bash -c ...: what stands in front counts too


_MAY_HAND = re.compile(r"\b(?:sh|bash|zsh|dash|ksh)(?:\.exe)?[\"']?\s+[-+]")
_WORD = re.compile(r"(?:\"(?:[^\"\\]|\\.)*\"|'[^']*'|\\.|[^\s;&|<>()\"'\\`])+|[ \t]+|.", re.S)


def handed(cmd: str, depth: int = 3) -> str:
    """bash -c '"$1" -rf "$2"' x rm / as typed in one line: what it runs (rm -rf /) comes behind it, for the rules to read.
    Text inside quotes is no command here."""
    if not depth or "sh" not in cmd or " -" not in cmd or not _MAY_HAND.search(cmd):      # most steps: no pattern is prepared
        return cmd
    import shlex                              # not loaded for every step
    lines, words = [], []
    for tok in [*(m.group(0) for m in _WORD.finditer(cmd)), ";"]:
        if tok.isspace() and "\n" not in tok:
            continue
        if len(tok) > 1 or re.match(r"[\w./~+-]", tok):
            words.append(tok)
            continue
        if len(words) > 2:
            try:
                plain_ = [shlex.split(w)[0] if w[0] in "\"'" or re.search(r"[\"']", w) else w for w in words]
            except (ValueError, IndexError):
                plain_ = []
            start = next((i for i, w in enumerate(plain_) if _SHELL.fullmatch(w)), -1)
            if start >= 0 and (at := _script_at(plain_[start:])[0]) and _SHELL.fullmatch(plain_[start]).group(1):
                said = _filled(plain_[start:], at, False)
                if said != plain_[start + at] or not re.fullmatch(r"-\w*c", plain_[start + at - 1]):
                    lines.append(said)        # the rules read a plain bash -c '...' themselves
                if (more := handed(said, depth - 1)) != said:
                    lines.append(more)
        words = []
    return "\n".join([cmd, *lines])
