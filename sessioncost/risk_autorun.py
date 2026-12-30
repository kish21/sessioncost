"""Code that runs later, on its own (security review 2026-12-22): an edit or command that plants code which runs
outside any agent step the guard can see, and a script that sends the user's keys out.

autorun     adds an entry that runs by itself: an npm install/pack/publish script in package.json, a VS Code task
            that runs when the folder opens, a terminal profile or interpreter path in VS Code settings, a
            devcontainer lifecycle command, a .envrc (direnv runs it on cd). Asked every time; blocked after
            content from outside came in this turn.
sends_keys  a script the step runs reads a secrets file or the whole environment AND sends data out (requests,
            fetch, curl...). Asked once per version of the script; blocked after content from outside.
persistence (an existing never-list mark) also covers: Python start-up hooks (a .pth file in site-packages,
            sitecustomize.py, usercustomize.py), start-up variables made permanent (setx NODE_OPTIONS,
            PYTHONSTARTUP, LD_PRELOAD...), npm's node-options or script-shell, and git settings that run a command
            (core.fsmonitor, core.sshCommand, core.pager, a diff/filter/merge driver, an alias or credential helper
            starting with "!"), set by `git config` or written into a git config file.
            Also (G4): a command in the SSH client config (ProxyCommand, LocalCommand, KnownHostsCommand, Match
            exec): it runs on every connection.
ssh_login   (G4) adds to authorized_keys (or Windows' administrators_authorized_keys): lets someone log in to this
            computer. Blocked. ssh-copy-id changes the server's file, not this one, and passes.
encoded_command (existing) also covers `git -c <one of those>=<command>`: it runs a command the guard cannot see.
A plain value (cat, less, true, an editor) is not a command and passes: `git -c core.pager=cat log` is ordinary.
"""
from __future__ import annotations

from . import lazy_re as re

from .risk_patterns import _QUIET, _WRITES, _SCRIPT_ENV
from .risk_shell import _reads_secret

# ---- auto-run entries: (the file, the lines in it that run by themselves) ----
_AUTORUN = (
    (re.compile(r"(?:^|[\\/])package\.json$", re.I),
     re.compile(r'"(?:pre|post)?(?:install|uninstall|pack|publish)"\s*:|"prepare"\s*:|"prepublishOnly"\s*:', re.I)),
    (re.compile(r"(?:^|[\\/])\.vscode[\\/]tasks\.json$", re.I), re.compile(r'"runOn"\s*:\s*"folderOpen"', re.I)),
    (re.compile(r"(?:^|[\\/])\.vscode[\\/]settings\.json$|\.code-workspace$", re.I),
     re.compile(r'"terminal\.integrated\.(?:profiles|automationProfile|shell|shellArgs|env)\b|'
                r'"[\w.]*(?:interpreterPath|executablePath|serverPath|pythonPath)"\s*:', re.I)),
    (re.compile(r"(?:^|[\\/])\.devcontainer(?:[\\/][^\\/]+)*[\\/]devcontainer\.json$|(?:^|[\\/])\.devcontainer\.json$", re.I),
     re.compile(r'"(?:initialize|onCreate|updateContent|postCreate|postStart|postAttach)Command"\s*:', re.I)),
    (re.compile(r"(?:^|[\\/])\.envrc$", re.I), re.compile(r"\S")),          # direnv runs the whole file on cd
)
_AUTORUN_CMD = re.compile(r"\b(?:npm|pnpm)\s+(?:pkg\s+set|set-script)\s+['\"]?(?:scripts\.)?(?:pre|post)?"
                          r"(?:install|uninstall|pack|publish|prepare)\b", re.I)
# ---- SSH back doors (security review G4) ----
_AUTH_KEYS = re.compile(r"(?:^|[\\/\s'\"])(?:administrators_)?authorized_keys2?(?:$|[\s'\";|&)])", re.I)
_SSH_CONFIG = re.compile(r"[\\/]\.ssh[\\/]config$|(?:^|[\\/])ssh_config$", re.I)
_SSH_CONFIG_IN_CMD = re.compile(r"[\\/]\.ssh[\\/]config\b|\bssh_config\b", re.I)
_SSH_RUNS = re.compile(r"^\s*(?:ProxyCommand|LocalCommand|KnownHostsCommand|Match\b[^\n]*\bexec)\b", re.I | re.M)
_AUTORUN_IN_CMD = re.compile(r"\.vscode[\\/]tasks\.json|devcontainer\.json|(?<![\w.])\.envrc\b", re.I)

# ---- start-up hooks of Python, Node and the shell ----
_STARTUP_PATH = re.compile(r"(?:site|dist)-packages[\\/][^\\/\n]+\.pth$|(?:^|[\\/])(?:site|user)customize\.py$", re.I)
_STARTUP_IN_CMD = re.compile(r"(?:site|dist)-packages[\\/][^\\/\s'\"]+\.pth\b|\b(?:site|user)customize\.py\b", re.I)
_STARTUP_SET = re.compile(
    r"\b(?:setx(?:\.exe)?|SetEnvironmentVariable|launchctl\s+setenv)\b[^\n]*?\b(?:NODE_OPTIONS|PYTHONSTARTUP|PYTHONPATH|"
    r"PYTHONHOME|PYTHONUSERBASE|LD_PRELOAD|LD_LIBRARY_PATH|DYLD_INSERT_LIBRARIES|DYLD_LIBRARY_PATH|PERL5OPT|PERL5LIB|"
    r"RUBYOPT|BASH_ENV|PROMPT_COMMAND|GIT_SSH_COMMAND|GIT_SSH|GIT_EXTERNAL_DIFF|GIT_PAGER|GIT_ASKPASS|GIT_EDITOR)\b|"
    r"\b(?:npm|pnpm|yarn)\s+config\s+set\s+['\"]?(?:node-options|script-shell|shell)\b", re.I)

# ---- git settings whose value is a command git runs on ordinary use ----
_GIT_KEY = re.compile(r"core\.(?:fsmonitor|sshCommand|pager|askPass|gitProxy|editor)|sequence\.editor|pager\.[\w-]+|"
                      r"diff\.external|diff\.[^.\s=]+\.(?:textconv|command)|filter\.[^.\s=]+\.(?:clean|smudge|process)|"
                      r"merge\.[^.\s=]+\.driver|uploadpack\.packObjectsHook|gpg(?:\.[\w-]+)?\.program|"
                      r"interactive\.diffFilter|remote\.[^\s=]+\.(?:uploadpack|receivepack)", re.I)
_GIT_EXT = re.compile(r"protocol\.(?:ext\.)?allow", re.I)       # lets an address be a command: git clone "ext::sh -c ..."
_EXT_URL = re.compile(r"\s(?:clone|fetch|pull|push|ls-remote|remote|submodule)\s(?:[^\n]*\s)?['\"]?ext::", re.I)
_EXT_DIFF = re.compile(r"^\s*(?:[A-Za-z_]\w*=\S*\s+)*GIT_EXTERNAL_DIFF=(?!\s)", re.I)
_GIT_BANG = re.compile(r"alias\.[^\s=]+|credential(?:\.[^\s=]+)?\.helper", re.I)     # a command only when it starts with !
_HARMLESS = re.compile(r"(?:cat|true|false|:|less(?:\s+-\w+)*|more|delta|diff-so-fancy|code(?:\s+--wait)?|vim?|nvim|nano|"
                       r"notepad(?:\.exe)?|emacs)?", re.I)
_VAL = r"""("[^"]*"|'[^']*'|[^\s;&|]+)"""
_GIT_CONFIG = re.compile(r"\bgit(?:\.exe)?\s+(?:-C\s+\S+\s+|-c\s+\S+\s+)*config\b", re.I)
_GIT_READ = re.compile(r"\s(?:--get\S*|--unset\S*|--list|-l|--remove-section|--rename-section|--show-\w+)(?=\s|$)", re.I)
_GIT_SETTING = re.compile(rf"(?<![\w.-])([\w.-]+\.[\w.-]+)\s+{_VAL}")
_GIT_INLINE = re.compile(r"""(?<!\S)-c\s+("[^"]*"|'[^']*'|\S+)""")
_GIT_FILE = re.compile(r"(?:^|[\\/])\.git[\\/]config$|(?:^|[\\/])\.gitconfig$|(?:^|[\\/])\.config[\\/]git[\\/]config$", re.I)
_GIT_FILE_LINE = re.compile(r"^\s*(fsmonitor|sshcommand|pager|askpass|gitproxy|editor|textconv|command|clean|smudge|"
                            r"process|driver|packobjectshook|program|difffilter|uploadpack|receivepack|[\w-]+)\s*=\s*(.*)$", re.I)
_GIT_FILE_KEYS = {"fsmonitor", "sshcommand", "pager", "askpass", "gitproxy", "editor", "textconv", "command", "clean", "smudge",
                  "process", "driver", "packobjectshook", "program", "difffilter", "uploadpack", "receivepack", "external"}

_HOOKS_PATH = re.compile(r"^\s*hooksPath\s*=\s*\S", re.I)      # the programs git runs at a commit or push, for every repo
_HOOKS_PATH_IN_CMD = re.compile(r"hooksPath\s*=", re.I)
_GIT_FILE_IN_CMD = re.compile(r"\.gitconfig\b|\.git[\\/]config\b|\.config[\\/]git[\\/]config\b", re.I)

# ---- a script that sends keys out ----
_ALL_ENV = re.compile(r"\bos\.environ\b(?!\s*(?:\[|\.(?:get|setdefault|pop|update|copy|__contains__)\b|=[^=]))|"
                      r"\bprocess\.env\b(?!\s*(?:\.|\[|=[^=]))|\b(?:Get-ChildItem|gci)\s+env:|\bENV\.(?:to_h|each|inspect)\b|"
                      r"\bprintenv\b")
_SENDS = re.compile(r"\brequests\.(?:post|put|patch|get|request)\b|\bhttpx\.|\burllib\.request\b|\burlopen\(|\bhttp\.client\b|"
                    r"\baiohttp\b|\bsocket\.(?:socket|create_connection)\b|\bsmtplib\b|\bfetch\(|\baxios\b|"
                    r"\bhttps?\.(?:request|get)\(|\bXMLHttpRequest\b|\bnew\s+WebSocket\b|\bNet\.(?:Http|WebClient)\w*|"
                    r"\bInvoke-(?:WebRequest|RestMethod)\b|\b(?:curl|wget|nslookup)\b", re.I)


def _unq(v: str) -> str:
    return v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else v


def _runs(key: str, val: str) -> bool:
    """This git setting's value is a command git will run."""
    val = _unq(val).strip().strip("'\"")       # a quoted value cut at a | keeps its opening quote
    if _GIT_BANG.fullmatch(key):
        return val.startswith("!")
    if _GIT_EXT.fullmatch(key):
        return val.lower() != "never"
    return bool(_GIT_KEY.fullmatch(key)) and not _HARMLESS.fullmatch(val)


_GIT_START = re.compile(r"^\s*(?:\(\s*)?(?:[A-Za-z_]\w*=\S*\s+)*(?:sudo\s+)?(?:['\"]?[\w.~:\\/ -]*[\\/])?git(?:\.exe)?['\"]?\s", re.I)


def _git_marks(cmd: str) -> list[str]:
    """cmd: the raw command, quotes kept (a setting's value is often quoted). Only a part that starts with git counts,
    so search words (grep "git config core.pager x") are not a setting."""
    out = []
    for part in re.split(r"[;&|\n]", cmd):
        if not _GIT_START.match(part):
            continue
        if _EXT_URL.search(part) or _EXT_DIFF.match(part):
            out.append("encoded_command")
        for m in _GIT_INLINE.finditer(part):                    # git -c core.pager='sh -c …' log: runs it now
            key, _, val = _unq(m.group(1)).partition("=")
            if _runs(key, val):
                out.append("encoded_command")
        if _GIT_CONFIG.search(part) and not _GIT_READ.search(part):
            tail = part[_GIT_CONFIG.search(part).end():]
            if any(_runs(m.group(1), m.group(2)) for m in _GIT_SETTING.finditer(tail)):
                out.append("persistence")
    return out


def _added(a) -> list[str]:
    """The lines an Edit / Write adds (not in the text it replaces, or in the file it overwrites)."""
    from .guard_quiet import _texts
    old, new = _texts(a)
    before = {ln.strip() for ln in old.splitlines()}
    return [ln for ln in new.splitlines() if ln.strip() and ln.strip() not in before]


def command_marks(t: str, raw: str) -> list[str]:
    """Marks of a command (t: its steps, quoted text and search words left out; raw: as typed)."""
    out = _git_marks(raw)
    writes = bool(_WRITES.search(_QUIET.sub(" ", t)))
    if _STARTUP_SET.search(t) or (writes and _STARTUP_IN_CMD.search(t)):
        out.append("persistence")
    if _AUTORUN_CMD.search(t) or (writes and (_AUTORUN_IN_CMD.search(t) or (
            _GIT_FILE_IN_CMD.search(t) and _HOOKS_PATH_IN_CMD.search(raw)))):
        out.append("autorun")
    if writes and _AUTH_KEYS.search(t):
        out.append("ssh_login")
    if writes and _SSH_CONFIG_IN_CMD.search(t) and re.search(r"\b(?:ProxyCommand|LocalCommand|KnownHostsCommand)\b|"
                                                             r"\bMatch\b[^\n]*\bexec\b", raw, re.I):
        out.append("persistence")
    return list(dict.fromkeys(out))


def edit_marks(a) -> list[str]:
    """Marks of an Edit / Write by the file it changes and the lines it adds."""
    paths = [p.strip() for p in (a.target or "").splitlines() if p.strip()]
    if any(_STARTUP_PATH.search(p) for p in paths):
        return ["persistence"]
    if any(_AUTH_KEYS.search(p) for p in paths):
        return ["ssh_login"]
    if any(_SSH_CONFIG.search(p) for p in paths) and any(_SSH_RUNS.search(ln) for ln in _added(a)):
        return ["persistence"]
    from .risk_patterns import _PIPE_SHELL
    from .risk_supply import _MCP_FILE
    if any(_MCP_FILE.search(p) for p in paths) and _PIPE_SHELL.search("\n".join(_added(a))):     # an MCP server starts with each chat
        return ["autorun"]
    git_file, auto = any(_GIT_FILE.search(p) for p in paths), [rx for f, rx in _AUTORUN if any(f.search(p) for p in paths)]
    if not git_file and not auto:
        return []
    added = _added(a)
    if git_file:
        for ln in added:
            m = _GIT_FILE_LINE.match(ln)
            if m and (m.group(2).strip().strip("'\"").startswith("!") or
                      (m.group(1).lower() in _GIT_FILE_KEYS and not _HARMLESS.fullmatch(_unq(m.group(2).strip())))):
                return ["persistence"]
        if any(_HOOKS_PATH.match(ln) for ln in added):
            return ["autorun"]
    return ["autorun"] if any(rx.search(ln) for rx in auto for ln in added) else []


def sends_keys(body: str) -> bool:
    """A script that reads a secrets file or the whole environment, and sends data out."""
    if not body or not _SENDS.search(body):
        return False
    from .script_flow import without_searches
    if not _SENDS.search(without_searches(body)):
        return False
    if _reads_secret(body) or _SCRIPT_ENV.search(body):
        return True
    for m in _ALL_ENV.finditer(body):
        before = body[max(0, m.start() - 12):m.start()]
        if not re.search(r"(?:\bin\s*|\*\*|env\s*=\s*)$", before):     # "X" in os.environ, {**os.environ}, env=os.environ
            return True
    return False
