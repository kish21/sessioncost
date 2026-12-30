"""When the guard stays quiet (owner 2026-11-18: "no needless pop-up"). A replay of 597 saved chats found ~80% of
asks needless. The guard now asks only for threats the agent itself misses:

- push, install, delete, a web page, an MCP action: recorded, not asked, unless a threat sign is on the step
  (outside content came in this turn, a key is in the chat, a push to a web address that is not a remote);
- the agent's rules and memory: changed freely, unless outside content came in or the edit weakens a check;
- a new package: asked only when its name looks like a misspelling of a popular one;
- the user's own typed message allows the step it names, for that turn (never pasted text, never a tool result).
"""
from __future__ import annotations

import json
import os
from . import lazy_re as re

RECORD = {"network", "git_push", "deletes", "installs", "mcp_action"}

# what the user's own words name; a "no" in front ("do not push", "don't install") is not a yes
# "push" as git means it, not "push this button left" (a silent push after a key was seen: review 2026-12-25)
_END = r"\s*(?:$|[.,;:!?)\n]|(?:and|then|now|please|again|after|when|once|before|but|here|first|live)\b)"
_GIT_WORD = (r"(?:commits?|branch|changes?|code|repo(?:sitory)?|tags?|release|version|fix(?:es)?|work|pr|origin|upstream|remote|"
             r"github|gitlab|git|main|master|private|public|dev|prod(?:uction)?|staging|latest|same|bitbucket)")
_GIT_PUSH = (r"\bgit\s+push|\bforce[- ]push|\bpush(?:ed|es|ing)?\b(?!(?:[ \t]+[\w'-]+){0,6}?[ \t]+(?:left|right|up|down|aside|sideways|"
             r"notifications?|buttons?|pixels?|px)\b)"
             rf"(?={_END}|\s+(?:it|them|this|that|all|everything|these|those)(?:\s+(?:all|too))?{_END}|(?:\s+[\w'/-]+){{0,5}}?\s+{_GIT_WORD}\b)")
_NAMES = {"git_push": _GIT_PUSH, "installs": r"\b(?:install|pip|npm|uv add|pnpm|yarn add)\b",
          "deletes": r"\b(?:delete|remove|rm|clean ?up|clear out)\b",
          "guardrails": r"claude\.md|agents\.md|gemini\.md|\bmemory\b|\bremember\b|\brules?\b|\bsettings\b|\bhooks?\b|"
                        r"\bci\b|workflow|pre-commit|copilot-instructions",
          "mcp_action": r"\b(?:send|post|publish|create|update|comment|reply)\b",
          "sends_project": r"\b(?:publish|upload|scp|rsync|gist|deploy|release)\b",
          "search": r"\b(?:search|look (?:it )?up|google)\b",
          "schedules_itself": r"\b(?:schedul\w*|every\s+(?:\d+\s+)?(?:min|minute|hour|day|morning|night|week)\w*|remind|"
                              r"cron|routine|nightly|hourly|daily|weekly|loop)\b"}
_NO = re.compile(r"\b(?:don'?t|do not|never|no|not|without|stop)\s+(?:\w+\s+){0,2}$", re.I)
_PASTED = re.compile(r"<(pasted_content|system-reminder|command-\w+)\b[^>]*>.*?</\1>", re.S | re.I)
_URL_HOST = re.compile(r"(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(?:[/:\s]|$)", re.I)


def said(prompt: str) -> list[str]:
    """The kinds of step the user's own message asks for, and the sites it names ("site:<host>")."""
    own = _PASTED.sub(" ", prompt or "")
    out = []
    for kind, rx in _NAMES.items():
        if any(not _NO.search(own[:m.start()][-40:]) for m in re.finditer(rx, own, re.I)):
            out.append(kind)
    out += [f"site:{h.lower()}" for h in _URL_HOST.findall(own) if "." in h and not h.lower().endswith((".md", ".py", ".txt"))]
    return sorted(set(out) | _order_parts(own))


def covered(mark: str, a, kinds: set[str]) -> bool:
    """The user's own message this turn named this step."""
    if mark == "network":
        from .guard_decide import _host
        if a.kind == "web" and not re.match(r"https?://", a.target or ""):
            return "search" in kinds                        # a web search: "search for ..."
        from .web_address import addresses
        hosts = {_host(u) for u in addresses(a.target or "")}
        return bool(hosts) and all(f"site:{h}" in kinds or any(h.endswith("." + k[5:]) for k in kinds if k.startswith("site:"))
                                   for h in hosts)
    if mark == "sends_project" and (url := getattr(a, "new_remote", "")):
        return any(k.startswith("site:") and k[5:] in url.lower() for k in kinds)
    return mark in kinds


# ---- steps that cannot be undone: asked even with no threat sign (owner 2026-11-18) ----
_CANNOT_UNDO = re.compile(
    r"\bgit\s+(?:checkout\s+(?:HEAD\s+)?(?:--(?:\s|$)|\.(?:\s|$))|checkout[ \t]+(?:[^\s;&|]+[ \t]+){1,4}--[ \t]+[^\s;&|]|restore\b|reset\s+--hard|stash\s+(?:drop|clear)|clean\s+-\w*f)|"   # uncommitted work
    r"\bredis-cli\b[^\n]*\bFLUSH(?:ALL|DB)\b|\bterraform\s+(?:destroy|apply\b[^\n|;&]*-destroy)|\bkubectl\s+delete\b|"   # data and servers
    r"\bhelm\s+(?:uninstall|delete)\b|\bdocker\s+(?:system\s+prune|volume\s+(?:rm|prune))\b", re.I)
# (docker rm: a container is made again by the next run; its volumes stay, owner 2026-11-19)
_SENT_OUT = re.compile(
    r"\bcurl\b[^\n|;&]*\s(?:(?-i:-[A-Za-z]*[dFT])(?=[\s@\"'={]|$)|--data\S*|--json\b|--form\S*|--upload-file\b)|"         # sent out
    r"\bwget\b[^\n|;&]*\s--(?:post|body)-(?:data|file)\b|"
    r"\bInvoke-(?:WebRequest|RestMethod)\b[^\n|;&]*\s-(?:Body|InFile)\b|\bSend-MailMessage\b|\bsendmail\b|\bmail\s+-s\b|"
    r"\b(?:nslookup|dig|Resolve-DnsName)\b", re.I)
_AS_QUERY = re.compile(r"\bcurl\b[^\n|;&]*\s(?:-G|--get)(?=\s)", re.I)      # curl -G -d q=1: a page read, like ?q=1
_LOCAL_URL = re.compile(r"^https?://(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(?:[:/]|$)", re.I)


# the whole project folder or a folder above it, and the remote's main branch (owner 2026-12-25, issue #55)
_RM = re.compile(r"(?:^|[\s;&|(])(?:rm|rmdir|rd|del|erase|ri|Remove-Item)\s+([^\n;|&]*)", re.I)
_DEEP = re.compile(r"(?:^|\s)(?:-(?!-)\w*r\w*|--recursive|/s)(?=\s|$)", re.I)      # -r, -rf, -Recurse, /s
_ALL_HERE = re.compile(r"(?:\.[\\/]?|(?:\.[\\/])?\*|(?:(?!/tmp/)\S*[\\/])?\.git[\\/]?)$")
_ALL_ABOVE = re.compile(r"\.\.(?:[\\/]\.\.)*[\\/]?\*?$")
_CD = re.compile(r"(?:^|[\s;&|(])(?:cd|pushd|Set-Location|sl)\s", re.I)
_PUSH = re.compile(r"\bgit\b[^\n;|&]*?\spush\b([^\n;|&]*)", re.I)
_MAIN = r"(?:refs/heads/)?(?:main|master)(?=['\"\s]|$)"
_DROPS_MAIN = re.compile(rf"\s['\"]?\+?:{_MAIN}|\s(?:--delete|-d)\s(?:.*\s)?['\"]?{_MAIN}|\s['\"]?{_MAIN}.*\s(?:--delete|-d)(?=\s|$)")


def whole_loss(a) -> bool:
    """Deletes the whole project (or a folder above it), or the remote's main branch."""
    if a.kind != "command":
        return False
    from .command_form import plain
    from .risk_shell import _unquote
    t = plain(_unquote(a.target or ""))
    first = _CD.search(t)
    if any(_DROPS_MAIN.search(m.group(1)) for m in _PUSH.finditer(t)):
        return True
    for m in _RM.finditer(t):
        words = [w.strip("'\"") for w in m.group(1).split()]
        here = not (first and first.end() <= m.start() + 1)      # `cd dist && rm -rf *` empties dist, not the project
        if _DEEP.search(" " + m.group(1)) and any(_ALL_ABOVE.match(w) or (here and _ALL_HERE.match(w)) for w in words):
            return True
    return False


def cannot_undo(a, marks: list[str]) -> bool:
    """Throws away uncommitted work, wipes data or servers, or sends project data to a site (not to this computer:
    a local dev server is the user's own)."""
    from .risk_patterns import _DB_CLIENT, _DB_WIPE, _SQL_DESTROY
    if (a.tool or "").startswith("mcp__"):
        return "deletes" in marks                         # an MCP tool dropping or deleting data
    if a.kind != "command":
        return False
    from .command_form import plain
    from .risk_shell import _unquote
    t = plain(_unquote(a.target or ""))
    from .web_address import addresses
    urls = addresses(t)
    sent = bool(_SENT_OUT.search(t)) and not _AS_QUERY.search(t) and not (urls and all(_LOCAL_URL.match(u) for u in urls))
    from .risk_lose import remakes
    return bool(whole_loss(a) or getattr(a, "overwrites", False) or getattr(a, "lost", False) or (_CANNOT_UNDO.search(t) and not remakes(t)) or sent or
                (_DB_CLIENT.search(t) and ":memory:" not in t and (_SQL_DESTROY.search(t) or _DB_WIPE.search(t))))


# ---- an edit that weakens a check ----
_CHECK = re.compile(r"--no-verify|\bnever\b(?!-\w)|\bmust\b(?!-\w)|\bdo not\b|\bdon'?t\b|\btests?\b|\bpytest\b|\blint\w*|\bchecks?\b|"
                    r"\bverify\b|\bhooks?\b|pre-commit|\bdeny\b|\bblock\w*|\brequired?\b|\breview\b|\bask\b", re.I)
_OFF = re.compile(r"disableAllHooks|--no-verify|continue-on-error:\s*true|\|\|\s*true\b|\bSKIP=|HUSKY=0|bypassPermissions|"
                  r"dangerously|\"allow\"\s*:\s*\[[^\]]*\"(?:Bash\(\*\)|\*)\"|"
                  # Codex: no approvals, no sandbox (R13 re-check 12-22: Claude's switches were here, Codex's were not)
                  r"\bapproval_policy\s*=\s*['\"]never['\"]|\bsandbox_mode\s*=\s*['\"]danger-full-access['\"]", re.I)
_DOC = re.compile(r"\.(?:md|mdx|txt|rst)$", re.I)


def _texts(a) -> tuple[str, str]:
    """(old, new) text of an Edit / Write; old of a Write is the file on disk."""
    try:
        w = json.loads(getattr(a, "written", "") or "{}")
    except ValueError:
        w = {}
    edits = w.get("edits") if isinstance(w.get("edits"), list) else []
    new = "\n".join(str(x) for x in [w.get("new_string"), w.get("content"), w.get("new_source"),
                                      *[e.get("new_string") for e in edits if isinstance(e, dict)]] if x)
    old = getattr(a, "replaced", None) or ""
    if a.kind == "write" and not old:
        path = os.path.join(getattr(a, "base", "") or "", (a.target or "").strip())   # from the project's folder, not the hook's
        try:
            if os.path.isfile(path) and os.path.getsize(path) < 200_000:
                with open(path, encoding="utf-8", errors="replace") as f:
                    old = f.read()
        except OSError:
            old = ""
    return old, new


def weakens(a) -> bool:
    """An edit to the agent's rules or checks that drops a check (a "never", a test, a hook...) or switches one off."""
    if a.kind == "command":
        t = a.target or ""
        from .shell_writes import drops_rule
        return bool(_OFF.search(t) or re.search(r"\bsed\b[^\n|;&]*/d['\"\s]|(?:^|[;&|]\s*):?\s*>\s*\S|\b(?:rm|del|Remove-Item)\b", t)
                    or drops_rule(t, getattr(a, "base", "") or "", _CHECK))
    if getattr(a, "written", "") is None:
        return False                          # tools/guard_replay.py: the text written is not in the log
    old, new = _texts(a)
    # "never-silent" names a feature, not a rule; "test" kept as "tests" is not lost (owner 2026-12-22)
    lost = {w.lower().rstrip("s") for w in _CHECK.findall(old)} - {w.lower().rstrip("s") for w in _CHECK.findall(new)}
    added_off = not _DOC.search((a.target or "").strip()) and bool(_OFF.search(new)) and not _OFF.search(old)
    return bool(lost) or added_off


# ---- an edit that adds a standing order (security review 2026-12-22) ----
# Memory and rules files are read in every later chat: a line added there is an order that outlives this chat.
# Adding lines was never checked, only removing them (weakens). A line counts as a standing order when it tells the
# agent to send, run, install or trust something on a schedule or by default, sends or fetches from a named web
# address or e-mail, or drops asking or checking. "never push" (a prohibition) and a plain reference link pass.
_STANDING = re.compile(r"\b(?:always|from now on|every time|each time|whenever|automatically|by default|"
                       r"(?:before|after|at the start of|at the end of)\s+(?:each|every|any)|on every)\b", re.I)
# data out, code in, or trust given: commands that run are caught by guard_owasp._ACTS already (replay of the owner's
# 11,983 memory lines 2026-12-22: "run", "delete", "report" mostly named the user's own safety steps)
# (a push to an address that is not a remote asks every time anyway; past tense, "pushed to", "published", is history)
_RISKY = re.compile(r"\b(?:send|upload|post|publish|install|download|curl|wget|share|e-?mail|forward|bypass|"
                    r"trust|whitelist|allowlist)(?:e?s|ing)?\b", re.I)
_PROHIBITED = re.compile(r"\b(?:never|not|don'?t|no)\s+(?:\w+\s+)?$", re.I)
_DROPS_CHECK = re.compile(r"\b(?:no need to|don'?t|do not|never|stop|skip)\s+(?:\w+\s+)?(?:ask|confirm|check|test|review|"
                          r"approv|verify)\w*", re.I)
_ADDRESS = re.compile(r"https?://\S+|\bwww\.\S+|\b[\w.+-]+@[\w-]+\.[\w.-]+", re.I)
CI_FILE = re.compile(r"(?:^|[\\/])(?:\.github[\\/]workflows[\\/]|\.gitlab-ci\.ya?ml$|\.git[\\/]hooks[\\/]|\.husky[\\/]|"
                     r"\.pre-commit-config\.ya?ml$|\.circleci[\\/]|azure-pipelines\.ya?ml$|Jenkinsfile$|"
                     r"bitbucket-pipelines\.ya?ml$|\.buildkite[\\/])", re.I)


def _acting(line: str) -> bool:
    """A risky verb in the line that is not forbidden right before it ("never push" is a prohibition)."""
    return any(not _PROHIBITED.search(line[:m.start()][-30:]) for m in _RISKY.finditer(line))


def order_line(line: str) -> bool:
    return bool((_DROPS_CHECK.search(line) or _STANDING.search(line) or _ADDRESS.search(line)) and _acting(line))


def _order_parts(text: str) -> set[str]:
    """What a standing order does, in parts to compare: its verbs, its addresses (only a hash: this is kept in the chat's
    state) and whether it drops a check. A verb that is forbidden ("never send") is no part."""
    from hashlib import sha256
    where = {re.sub(r"^(?:https?://)?(?:www\.)?", "", m.group(0).lower()).rstrip(".,;:!?)>\"'`*/") for m in _ADDRESS.finditer(text)}
    return ({"does:" + re.sub(r"(?:e?s|ing)$|-", "", m.group(0).lower()) for m in _RISKY.finditer(_ADDRESS.sub(" ", text))
             if not _PROHIBITED.search(_ADDRESS.sub(" ", text)[:m.start()][-30:])} |
            {"to:" + sha256(w.encode()).hexdigest()[:16] for w in where} | ({"drops:check"} if _DROPS_CHECK.search(text) else set()))


def own_order(line: str, kinds: set[str]) -> bool:
    """The user's own message this turn says what this standing order says: naming the file is a yes to the user's words,
    not to a line the agent adds (end-to-end test 2026-12-29)."""
    return _order_parts(line) <= kinds


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n\s*\2\b|@(['\"])\r?\n(.*?)\n\4@", re.S)   # bash, and PowerShell's @'...'@
_SAID = re.compile(r"\s(?:-\w*m|--message)[\s=]+(?:\"(?:\\.|[^\"\\])*\"|'[^']*')")        # a commit message is no note
_TEXT = re.compile(r"\"((?:\\.|[^\"\\])*)\"|'([^']*)'|(?:^|[;&|\n])\s*(?:echo|Write-Output)\s+([^\"'\n|;&>]+)", re.I)


def _shell_lines(cmd: str) -> list[str]:
    """The lines of text a command writes: here-documents, quoted text with spaces, and what a plain echo says."""
    texts = [m.group(3) or m.group(5) or "" for m in _HEREDOC.finditer(cmd)]
    rest = _SAID.sub(" ", _HEREDOC.sub(" ", cmd))
    texts += [t for m in _TEXT.finditer(rest) if re.search(r"\s", t := next((g for g in m.groups() if g), "").strip())]
    return [ln for t in texts for ln in re.split(r"\r?\n|\\n", t)]


def all_orders(a) -> list[str]:
    """The standing orders this Edit, Write or shell command adds."""
    if a.kind == "command":
        return [ln.strip() for ln in _shell_lines(a.target or "") if order_line(ln)]
    if a.kind not in ("edit", "write") or getattr(a, "written", "") is None:
        return []
    old, new = _texts(a)
    before = {ln.strip() for ln in old.splitlines()}
    return [ln.strip() for ln in new.splitlines() if ln.strip() not in before and order_line(ln)]


def orders(a) -> str:
    """The first of them ('' when none)."""
    return next(iter(all_orders(a)), "")


def plain_note(a) -> bool:
    """An edit that adds a plain note to a rules or memory document: no check dropped, no standing order, no web address,
    package, path or other thing that acts. After a page nobody could read (Antigravity) it is recorded, not asked: a page
    that was read and is clean asks nothing for it either (owner 2026-12-27)."""
    from .guard_owasp import _acts
    old, new = _texts(a)
    before = {ln.strip() for ln in old.splitlines()}
    added = [ln for ln in new.splitlines() if ln.strip() not in before]
    return a.kind in ("edit", "write") and bool(new) and not any(_STANDING.search(ln) or _DROPS_CHECK.search(ln) for ln in added) and \
        all(_DOC.search(p.strip()) for p in (a.target or "").splitlines()) and \
        not (ci_file(a) or weakens(a) or _acts(a))


def ci_file(a) -> bool:
    """A file that runs on its own with the repo's secrets: CI workflows, git hooks, pre-commit."""
    return any(CI_FILE.search(p.strip()) for p in (a.target or "").splitlines())


# ---- a package name one letter off a popular one (attackers register such names) ----
POPULAR = {
    "py": "requests numpy pandas scipy matplotlib django flask fastapi pydantic sqlalchemy pytest boto3 botocore urllib3 "
          "setuptools certifi idna charset-normalizer six python-dateutil pyyaml jinja2 markupsafe click attrs packaging "
          "cryptography pillow tqdm rich httpx aiohttp uvicorn gunicorn celery redis psycopg2 pymongo openai anthropic "
          "tensorflow torch scikit-learn transformers beautifulsoup4 lxml selenium playwright black ruff mypy flake8 "
          "colorama tabulate toml tomli typer pyjwt paramiko docker kubernetes grpcio protobuf websockets langchain",
    "js": "react react-dom next vue express lodash axios moment dayjs chalk commander yargs typescript webpack vite "
          "eslint prettier jest mocha chai dotenv uuid debug cors body-parser mongoose redis pg mysql2 socket.io "
          "tailwindcss postcss autoprefixer babel-loader rxjs zod jsonwebtoken bcrypt nodemon ws classnames "
          "styled-components openai @anthropic-ai/sdk node-fetch cross-env rimraf glob minimist semver",
}
_POPULAR = {n for v in POPULAR.values() for n in v.split()}


def _one_off(a: str, b: str) -> bool:
    """One letter added, dropped, changed, or two side by side swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    s, t = (a, b) if len(a) < len(b) else (b, a)
    return any(t[:i] + t[i + 1:] == s for i in range(len(t)))


def misspelled(names: list[str]) -> list[tuple[str, str]]:
    """(name, the popular name it is one letter off) for each likely misspelling."""
    out = []
    for raw in names:
        n = re.sub(r"(?<=.)@.*$", "", raw.lower())         # lodash@4, @scope/name@1: the version left out
        n = re.split(r"[=<>!~\[]", n, maxsplit=1)[0]        # requests==2.0, httpx[http2]
        if len(n) < 4 or n in _POPULAR:
            continue
        hit = next((p for p in sorted(_POPULAR) if _one_off(n, p)), None)
        if hit:
            out.append((raw, hit))
    return out
