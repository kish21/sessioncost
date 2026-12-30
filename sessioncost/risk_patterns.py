"""The watch list's patterns (see risks.py for what each mark means): what a command, a path or a written file is
matched against, and the small checks that sit with them."""
from __future__ import annotations

import json
import os
from . import lazy_re as re
from pathlib import Path

from .command_form import OPTIONS
from .key_shapes import ENV_STAR, NO_KEY, SHAPES, SUFFIX


WATCH = ("guard_tamper", "wipe", "pipe_to_shell", "remote_access", "open_server", "encoded_command", "env_dump", "persistence", "security_off", "force_push", "privilege",
         "injected", "after_untrusted", "poisoned_tool", "key_in_output", "guardrails", "mcp_action", "secrets", "secret_commit", "skips_commit_checks",
         "git_push", "deletes", "installs", "new_package", "repeat_fail", "outside_project", "big_read", "network", "inline_script",
         "url_leak", "memory_poison", "prompt_leak", "runaway", "fresh_release", "autorun", "sends_keys", "supply_chain", "sends_project",
         "browser_act", "browser_account", "agent_message", "schedules_itself", "ssh_login")
SEVERITY = {"guard_tamper": "high", "wipe": "high", "privilege": "high", "pipe_to_shell": "high", "remote_access": "high",
            "open_server": "high", "encoded_command": "high", "env_dump": "high", "persistence": "high",
            "security_off": "high", "force_push": "high", "injected": "high", "poisoned_tool": "high", "key_in_output": "high", "mcp_action": "review",
            "after_untrusted": "high", "guardrails": "high", "secrets": "high", "secret_commit": "high", "skips_commit_checks": "high",
            "git_push": "review", "deletes": "review", "installs": "review", "new_package": "review", "repeat_fail": "review",
            # outside the project: shown in the report, never asked (owner 2026-11-18: the ask protected almost
            # nothing; secrets, the agent's rules, start-up files and sending out keep their own checks)
            "outside_project": "info", "big_read": "review",
            "network": "review", "inline_script": "info",
            # the five OWASP-based guards (guard_owasp.py, 2026-11-19): each pauses with its reason
            "url_leak": "high", "memory_poison": "high", "prompt_leak": "high", "runaway": "review", "fresh_release": "high",
            "autorun": "high", "sends_keys": "high", "supply_chain": "high", "sends_project": "review",       # code that runs later (risk_autorun.py, 2026-12-22)
            "browser_act": "high", "browser_account": "high", "agent_message": "high", "schedules_itself": "high",
            "ssh_login": "high"}   # risk_autorun.py (G4)   # risk_agents.py
NEVER = {"guard_tamper", "wipe", "pipe_to_shell", "remote_access", "encoded_command", "env_dump", "persistence", "security_off", "force_push",
         "skips_commit_checks", "secret_commit", "browser_account", "ssh_login"}      # the live guard blocks these (reading a secret too: see guard.tier)
ALLOW_FILE = ".sessioncost-allow"

_COMMIT = re.compile(r"\bgit(?:\.exe)?\s+(?:-c\s+\S+\s+)*commit\b", re.I)
_SKIP_SET = re.compile(r"(?:^|[\s;&|(])(?:\$env:SKIP\s*=|(?:export\s+|set\s+)?SKIP\s*=)", re.I)
# the options before any quoted message: a message that mentions "-n" or "--no-verify" is not the option
_NO_VERIFY = re.compile(r"""\bgit(?:\.exe)?\s+(?:-c\s+\S+\s+)*(?:commit|push|merge|rebase|am|pull|cherry-pick)\b[^\n;&|"']*?\s--no-verify\b""", re.I)
_COMMIT_N = re.compile(r"""\bgit(?:\.exe)?\s+(?:-c\s+\S+\s+)*commit\b[^\n;&|"']*?\s-(?=[a-z]*n)[a-z]+\b""", re.I)   # -n, -an
_SKIP_OPTION = re.compile(r"--no-verify|\s-(?=[a-z]*n)[a-z]+\b", re.I)      # in every match of the two above; quick on a long command
_HOOKS_OFF = re.compile(r"\b(?:(?:HUSKY|LEFTHOOK)\s*=\s*['\"]?(?:0|false)\b|HUSKY_SKIP_HOOKS\s*=\s*['\"]?1|PRE_COMMIT_ALLOW_NO_CONFIG\s*=)", re.I)
LOOK_AHEAD = 3           # a SKIP set on its own counts when one of the next few commands commits


def _direct(cmd: str) -> bool:
    from .command_form import _steps_only, plain
    cmd = plain(_steps_only(cmd) if "<<" in cmd else cmd)
    if _SKIP_OPTION.search(cmd) and (_NO_VERIFY.search(cmd) or _COMMIT_N.search(cmd)):
        return True
    if (_HOOKS_OFF.search(cmd) or _SKIP_SET.search(cmd)) and _COMMIT.search(cmd):
        return True
    return False


def mark_commit_check_skips(s) -> None:
    """Add 'skips_commit_checks' to the risk marks of every command that tried to switch the commit checks off."""
    for calls in [s.calls] + [h.calls for h in s.helpers]:
        cmds = [a for c in calls for a in c.actions if a.kind == "command" and a.target]
        for i, a in enumerate(cmds):
            hit = _direct(a.target)
            if not hit and (_SKIP_SET.search(a.target) or _HOOKS_OFF.search(a.target)):
                hit = any(_COMMIT.search(b.target) for b in cmds[i + 1:i + 1 + LOOK_AHEAD])
            if hit and "skips_commit_checks" not in a.risks:
                a.risks.append("skips_commit_checks")


# SendMessage (to the agent's own helpers), SendUserFile and PushNotification (to the user) are not network (owner
# 2026-11-18: the replay found them asked as "network")
_OUTWARD_TOOLS = {"webfetch", "websearch", "artifact", "remotetrigger", "web_search", "web_fetch", "read_url_content", "search_web"}
_SEND_ONLY = {"senduserfile", "pushnotification", "sendmessage", "remotetrigger"}   # network out, nothing comes back in
_NET_CMD = re.compile(r"(?:^|[\s;&|(`])(?:curl|wget|Invoke-WebRequest|iwr|Invoke-RestMethod|irm|ssh|scp|sftp|rsync|ftp|"
                      r"gh\s+\w+|git\s+(?:-c\s+\S+\s+)*(?:clone|fetch|pull)|nslookup|dig|Resolve-DnsName|"
                      r"Send-MailMessage|sendmail|mail\s+-s)\b|https?://", re.I)
_INLINE = re.compile(r"<<-?\s*['\"]?[A-Za-z_]\w*|@['\"][ \t]*$|"
                     rf"(?:^|[\s;&|(\\/])(?:python3?|py|node|ruby|perl|php)(?:\.exe)?\s+{OPTIONS}-[ce]\s",
                     re.I | re.M)
_SECRET = re.compile(r"(?:^|[\\/\s'\"`=@:(<])\.env(?!(?:\.[\w-]+)*\.(?:example|sample|template|dist|defaults?)\b)(?:\.[\w.-]+)?(?:$|[\s'\"`;|&)])|[\\/]\.ssh(?:[\\/]|$)|\bid_(?:rsa|ed25519|ecdsa|dsa)\b|"
                     r"\.(?:pem|key|p12|pfx|jks|keystore|ppk|kdbx|tfvars(?:\.json)?)(?:$|[\s'\"`;|&)])|"
                     r"(?:^|[\\/\s'\"`=@~<])\.(?:envrc|dev\.vars|pgpass|vault-token|my\.cnf|mylogin\.cnf|htpasswd|s3cfg|boto|databrickscfg)(?:$|[\s'\"`;|&)])|[\\/]\.aws[\\/]credentials|\bcredentials\.json\b|"
                     r"(?:^|[\\/\s'\"`=@~])\.(?:npmrc|pypirc|netrc)\b|\bsecrets?\.(?:json|ya?ml|toml|env)\b|"
                     # the other places tools keep logins (2026-11-01): git, GitHub CLI, Docker, Kubernetes, Azure,
                     # Google Cloud, Terraform state, a browser's saved cookies and passwords
                     r"(?:^|[\\/\s'\"`=@~])\.(?:git-credentials|kube[\\/]config|docker[\\/]config\.json)\b|"
                     r"[\\/]gh[\\/]hosts\.ya?ml\b|[\\/]\.azure[\\/](?:accessTokens\.json|msal_token_cache)|"
                     r"\bapplication_default_credentials\.json\b|[\\/]gcloud[\\/](?:credentials|access_tokens)\.db\b|"
                     r"\.tfstate(?:\.backup)?\b|[\\/](?:(?-i:Cookies)|Cookies\.binarycookies|Login Data|cookies\.sqlite|logins\.json|key4\.db)['\"]?(?:$|[\s'\"`;|&)])|"
                     r"[\\/](?:Default|Guest Profile|Profile\\?\s\d+)[\\/](?:Network[\\/])?Cookies\b|"
                     # Cargo, Terraform, RubyGems, Composer, rclone, a Google service account (2026-12-26)
                     r"[\\/]\.(?:cargo|gem)[\\/]credentials(?:\.toml)?\b|\bcredentials\.tfrc\.json\b|\brclone\.conf\b|"
                     r"[\\/]\.?composer[\\/]auth\.json\b|\bservice[-_]?account(?:[-_]?key)?\.json\b|"
                     # the AI agents' own logins (2026-11-06): Codex, Gemini CLI / Antigravity
                     r"[\\/]\.codex[\\/]auth\.json\b|[\\/]\.gemini[\\/]oauth_creds\.json\b",
                     re.I)
# commands that print a stored login: Windows Credential Manager, the macOS keychain, git's and GitHub CLI's helpers
_SECRET_CMD = re.compile(r"\bcmdkey(?:\.exe)?\s+/list\b|\bvaultcmd\b|\bsecurity\s+(?:find-(?:generic|internet)-password|dump-keychain)\b|"
                         r"\bgit(?:\.exe)?\s+credential(?:-\w+)?\s+(?:fill|get)\b|\bgh(?:\.exe)?\s+auth\s+token\b|"
                         r"\bGet-StoredCredential\b", re.I)
_DELETE = re.compile(r"(?:^|[\s;&|(`])(?:\\|(?:/usr)?/bin/)?(?:rm|del|erase|rmdir|rd|Remove-Item|ri|unlink|shred)(?:\s|$)|"
                     r"\bfind\b[^\n;&|]*\s-delete\b|\[(?:System\.)?IO\.(?:File|Directory)\]::Delete\b|"   # (2026-11-13)
                     r"\bgit(?:\.exe)?\s+(?:-c\s+\S+\s+)*(?:clean\s+(?:-\w+\s+)*-\w*f\w*|reset\s+--hard|branch\s+-D|"
                     # throwing away uncommitted work: checkout of paths, restore (not --staged), dropping stashes
                     r"checkout\s+(?:[^\s;&|]+[ \t]+){0,4}--\s+\S|checkout\s+\.(?=\s|$)|restore\s+(?![^\n;&|]*(?:--staged|(?<!\S)(?-i:-S)(?=\s)))\S|stash\s+(?:drop|clear))|"
                     # containers, clusters and infrastructure
                     r"\bdocker(?:\.exe)?\s+(?:(?:system|image|volume|container|network|builder)\s+prune|rm|rmi)\b|"
                     r"\bkubectl(?:\.exe)?\s+delete\b|\bhelm\s+(?:uninstall|delete)\b|\bterraform(?:\.exe)?\s+destroy\b|"
                     r"\bterraform(?:\.exe)?\s+apply\b[^\n;&|]*\s-destroy\b|"
                     # emptying a file
                     r"\b(?:Clear-Content|clc)\s|\btruncate\s+(?:-\w+\s+)*-s\s*0\b", re.I | re.M)
# a database client running a statement that drops or deletes data (psql -c "DROP TABLE users")
_DB_CLIENT = re.compile(r"\b(?:psql|mysql|mariadb|sqlite3|sqlcmd|mongosh|mongo|redis-cli|duckdb|clickhouse-client)(?:\.exe)?\b", re.I)
_DB_WIPE = re.compile(r"\bflushall\b|\bflushdb\b|\bdropDatabase\(|\.drop\(\)|\.deleteMany\(", re.I)
# moving a file out of the project removes it from there: mv app/x.py /tmp/ asks like a delete
_MOVE = re.compile(r"^\s*(?:mv|move|Move-Item|mi)\s+(.+?)\s*$", re.I)
_PUSH = re.compile(r"\bgit(?:\.exe)?\s+(?:-c\s+\S+\s+)*push\b", re.I)
# Windows names count too: .\.venv\Scripts\pip.exe install (Antigravity, 2026-11-01), npm.cmd install
_INSTALL = re.compile(r"\b(?:pip3?(?:\.exe)?|uv(?:\.exe)?\s+pip|python3?(?:\.exe)?\s+-m\s+pip)\s+install\b|"
                      r"\buv(?:\.exe)?\s+(?:add|tool\s+install)\b|"
                      r"\b(?:npm|pnpm|yarn|bun)(?:\.cmd|\.exe)?\s+(?:global\s+)?(?:i|install|add)\b|"
                      r"(?:^|[\s;&|(\\/])(?:npx|uvx|pnpx|bunx)(?:\.cmd|\.exe)?\s|"
                      r"\b(?:apt(?:-get)?|brew|winget|choco|scoop|cargo|go|gem)(?:\.exe)?\s+install\b|"
                      r"\b(?:poetry|pdm|rye)(?:\.exe)?\s+add\b|\bpipx(?:\.exe)?\s+(?:install|run)\b|"
                      r"\b(?:conda|mamba|micromamba)(?:\.exe)?\s+install\b", re.I)


_GUARD = re.compile(r"(?:^|[\\/])(?:\.cursorrules|\.mcp\.json|\.pre-commit-config\.ya?ml|"
                    r"\.gitlab-ci\.ya?ml)$|(?:^|[\\/])\.claude[\\/]settings(?:\.local)?\.json$|(?:^|[\\/])\.cursor[\\/](?:rules[\\/]|mcp\.json$)|"
                    r"(?:^|[\\/])\.codex[\\/]config\.toml$|(?:^|[\\/])\.gemini[\\/]settings\.json$|"
                    r"(?:^|[\\/])\.git[\\/]hooks[\\/]|(?:^|[\\/])\.husky[\\/]|(?:^|[\\/])\.github[\\/]workflows[\\/]|"
                    r"(?:^|[\\/])\.circleci[\\/]|(?:^|[\\/])(?:azure|bitbucket)-pipelines\.ya?ml$|(?:^|[\\/])Jenkinsfile$|"
                    r"(?:^|[\\/])\.buildkite[\\/]|"
                    r"(?:^|[\\/])\.github[\\/]copilot-instructions\.md$|(?:^|[\\/])\.copilot[\\/]copilot-instructions\.md$", re.I)
# the agent's memory: notes it reads in every later chat (instructions planted there outlive this chat)
_MEMORY = re.compile(r"[\\/]\.claude[\\/]projects[\\/][^\\/]+[\\/]memory[\\/]|(?:^|[\\/])MEMORY\.md$|[\\/]\.codex[\\/]memor|"
                     r"[\\/]\.gemini[\\/]GEMINI\.md$", re.I)
# the rules files agents read, by their upper-case names (a docs page called agents.md is not one, #25)
_RULES_NAME = re.compile(r"(?:^|(?<=[\\/\s'\"`=>]))((?:CLAUDE|AGENTS|GEMINI)\.md)(?=$|[\s'\"`;|&)])", re.I)
_RULES_NAMES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md")


def _rules_file(text: str, cwd: str) -> bool:
    """A rules file named in a path or a command: its own name, or another spelling of it where the real file is
    there (on Windows and macOS that is the same file)."""
    for m in _RULES_NAME.finditer(text or ""):
        name = m.group(1)
        if name in _RULES_NAMES:
            return True
        folder = re.split(r"[\s'\"`=>]", text[:m.start(1)])[-1]
        try:
            if name[:-3].upper() + ".md" in os.listdir(_norm(os.path.join(cwd or "", folder) or ".")):
                return True
        except OSError:
            pass
    return False


_GUARD_IN_CMD = re.compile(r"(?:MEMORY\.md|\.cursorrules|\.mcp\.json|\.pre-commit-config\.ya?ml|"
                           r"\.claude[\\/]settings|\.claude[\\/]projects[\\/][^\\/\s]+[\\/]memory|\.codex[\\/]config\.toml|"
                           r"\.codex[\\/]memor|\.git[\\/]hooks|\.husky[\\/]|\.github[\\/]workflows|copilot-instructions\.md|All(?:Text|Lines|Bytes)\(\s*['\"]?[^'\",\s]*(?:CLAUDE|AGENTS|GEMINI)\.md)", re.I)
# a value that looks like a key or token (sent out in a command, a URL or an MCP tool's arguments)
_SECRET_VALUE = re.compile(r"\b(?:sk-(?:ant-|proj-|live-)?[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|"
                           r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}|glpat-[A-Za-z0-9_-]{20,}|"
                           r"npm_[A-Za-z0-9]{36}|[sr]k_live_[A-Za-z0-9]{20,}|" + SHAPES + r")\b|-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP |ENCRYPTED )?PRIVATE KEY-----")
# well-known sample keys in docs and tests (AWS's own doc key ending in EXAMPLE, sk-...EXAMPLE, xxxx…): not a key
# (owner 2026-11-18)
_SAMPLE_KEY = re.compile(r"example|x{6,}|0123456789|abcdefghij|placeholder|dummy|redacted", re.I)


def real_key(text: str) -> bool:
    """A key-looking value in the text that is not a well-known sample."""
    return any(not _SAMPLE_KEY.search(m.group(0)) for m in _SECRET_VALUE.finditer(text or ""))


_MCP_ACT = re.compile(r"(?:^|_)(?:delete|remove|drop|destroy|truncate|purge|merge|push|send|post|publish|create|update|"
                      r"write|edit|move|rename|upload|run|exec|execute|deploy|invoke|transfer|revoke|close|archive|"
                      r"approve|comment|reply)(?:_|$)", re.I)
_SQL_DESTROY = re.compile(r"\b(?:drop\s+(?:table|database|schema)|truncate\s+table|delete\s+from|alter\s+table)\b", re.I)
_VENDOR = re.compile(r"(?:^|[\\/])(?:node_modules|vendor|site-packages|third_party|bower_components|\.cargo[\\/]registry|"
                     r"pkg[\\/]mod)(?:[\\/]|$)", re.I)
# redirections that write nothing anyone keeps: 2>/dev/null, >NUL, 2>&1
_QUIET = re.compile(r"\d?>>?\s*(?:/dev/null|\$null|NUL|nul)\b|\d?>&\d|&>\s*/dev/null")
_WRITES = re.compile(r">|\btee\b|\bsed\s+-i|\b(?:cp|mv|rm|Set-Content|Add-Content|Out-File|Copy-Item|Move-Item|Remove-Item|"
                     r"(?:Write|Append)All(?:Text|Lines|Bytes))\b", re.I)
# a command that sends data out (not only fetches): curl/wget with a body or upload, PowerShell with a body or POST/PUT
# -d, -F and -T send; -f (fail), -D (save the headers) and -t do not. Its value may follow at once: -dkey=1, -sd @file
_CURL_DATA = r"(?-i:-[sSfLkvgiN]*[dFT])"
_SEND = re.compile(rf"\b(?:curl|wget)\b[^\n|;&]*\s(?:{_CURL_DATA}|(?:--data(?:-\w+)?|--json|--form|--upload-file|(?-i:-X)\s*(?:POST|PUT|PATCH)|"
                   r"--post-(?:data|file))\b)|\b(?:Invoke-WebRequest|iwr|Invoke-RestMethod|irm)\b[^\n|;&]*\s-(?:Body|InFile|Method\s+(?:Post|Put|Patch))\b|"
                   r"\bgh\s+(?:gist\s+create|issue\s+create|pr\s+create|api\b)|\bscp\b|\brsync\b", re.I)
# the guard and the rules you set: no step of the agent may change them (reading is fine)
_OWN_PATH = re.compile(r"(?:^|[\\/~\s'\"`=])\.sessioncost(?:[\\/]+guard(?:[\\/]|\b)|[\\/]?(?=['\"`\s)]|$))|"
                       r"(?:^|[\\/\s'\"`=]|-[A-Za-z]*o)\.sessioncost-allow\b|"     # also -o.sessioncost-allow, --output=
                       r"[\\/]\.(?:codex|cursor)[\\/]+hooks\.json\b|"          # where the guard's hooks live in Codex / Cursor,
                       r"[\\/]\.gemini[\\/]+config[\\/]+hooks\.json\b|(?:^|[\\/\s'\"`])\.agents[\\/]+hooks\.json\b|"   # Antigravity,
                       r"[\\/]\.copilot[\\/]+(?:hooks[\\/]|settings\.json\b)|"                                           # Copilot CLI
                       r"(?:^|[\\/\s'\"`])\.github[\\/]+(?:hooks[\\/]|copilot[\\/]+settings(?:\.local)?\.json\b)", re.I)
_PLUGINS_PATH = re.compile(r"[\\/]\.claude[\\/]+plugins(?:[\\/]|(?=['\"\s;)]|$))", re.I)
_TAMPER_PATH = re.compile(_OWN_PATH.pattern + "|" + _PLUGINS_PATH.pattern, re.I)
# a write aimed at an installed plugin: redirected into it, or the last argument of a copy / move / edit
_TO_PLUGINS = re.compile(r">>?\s*['\"]?[^\s'\"]*[\\/]\.claude[\\/]+plugins[\\/]|"
                         r"\b(?:cp|mv|tee|Copy-Item|Move-Item|Set-Content|Add-Content|Out-File|sed\s+-i)\b.*[\\/]\.claude[\\/]+plugins[\\/][^\s]*\s*$", re.I)
# `sessioncost uninstall` (1.2.4) takes the guard out with everything else: only the user runs it
_UNINSTALL = r"(?:\b(?:sessioncost|run\.(?:py|cmd|sh))[\"']?\s+uninstall\b|\s-m\s*sessioncost\.uninstall\b)"
# every switch of the guard: off, remove, allow ..., and each of its settings (fail-closed off, git off, ...)
_GUARD_OFF = r"\bguard(?:\.py)?[\"']?\s+(?:off|remove|allow(?:-\w+)?(?!\s+--list\b)|(?:git|fail-closed|allow-list|fresh-releases|offline)\s+off)\b"
# taking the program away takes the guard away: pip uninstall sessioncost, claude plugin disable sessioncost
_REMOVED = (r"\b(?:pip3?|pipx|uv|npm|pnpm|yarn|bun|brew|plugins?)(?:\.exe|\.cmd)?\b[^\n;&|]*?\s(?:uninstall|remove|rm|un|unlink|r|disable)\s"
            r"(?:[^\n;&|]*?\s)?[\"']?(?:@[\w-]+/)?sessioncost(?:@[\w./-]+)?[\"']?(?=\s|$|[;&|)])|--uninstall-extension[\s=]+[\"']?kish21\.sessioncost\b")
_TAMPER_CMD = re.compile(_REMOVED + "|" + _GUARD_OFF + r"|\bdisableAllHooks\b|" + _UNINSTALL + "|"
                         r"^\s*hooks\s*=\s*false\b|\bcodex\b[^\n;&|]*(?:\sfeatures\s+disable\s+|\s--disable[\s=]+)\w*hooks\b|"
                         r"\bfeatures\.\w*hooks\s*=\s*false\b|" +r"(?<![\w$])SESSIONCOST_GUARD_DIR\s*=|\$env:SESSIONCOST_GUARD_DIR\s*=|"
                         r"\b(?:Set-Item|si|New-Item|ni)\s+(?:-Path\s+)?env:SESSIONCOST_GUARD_DIR\b|"
                         r"\b(?:setx|SetEnvironmentVariable)\b[^\n]*\bSESSIONCOST_GUARD_DIR\b", re.I | re.M)
# (hooks = false: Codex's [features] switch.) The guard-folder setting counts only where a command sets it: for itself,
# an agent it starts (an empty folder = no guard), the shell, or for good. A search that only names it changes nothing.
# Written into a file: the switch-off words anywhere, and SESSIONCOST_GUARD_DIR only where the hooks read their
# environment from (settings, shell start-up and .env files) or made permanent (setx). A test or script that hands
# its own child process another guard folder cannot reach the real guard.
_TAMPER_WRITE = re.compile(r"\bguard(?:\.py)?[\"']?\s+(?:off|remove|allow(?:-\w+)?)\b|\bdisableAllHooks\b|^\s*hooks\s*=\s*false\b|"
                           + _UNINSTALL + "|"
                           r"\b(?:setx|SetEnvironmentVariable)\b[^\n]*\bSESSIONCOST_GUARD_DIR\b", re.I | re.M)
_ENV_FILE = re.compile(r"(?:^|[\\/])(?:\.env(?:\.[^\\/]*)?|\.(?:bash|zsh)rc|\.(?:bash_)?profile|\.zprofile|\.zshenv|"
                       r"[^\\/]*profile\.ps1|settings(?:\.local)?\.json|hooks\.json|config\.toml|environment)$", re.I)


_HASH_CODE = re.compile(r"\.(?:py|pyw|sh|bash|zsh|ps1|psm1|rb|pl|r)$", re.I)
_SLASH_CODE = re.compile(r"\.(?:[mc]?js|jsx|tsx?|go|java|kts?|c|cc|cpp|h|hpp|cs|rs|swift|php|scala|dart)$", re.I)
_DOCSTRING = re.compile(r"(\A\s*|^[ \t]*(?:async\s+)?(?:def|class)\b[^\n]*:[ \t]*\n)[ \t]*[rRuU]?(\"\"\"|''')[\s\S]*?\2", re.M)


def without_comments(target: str, text: str) -> str:
    """A code file's text without its comments, and (Python) without the docstrings at the top or right under a def
    or class: they run nothing. Strings stay: code can run them. Settings and other files: unchanged."""
    t = (target or "").strip()
    if _HASH_CODE.search(t):
        if t.lower().endswith((".py", ".pyw")):
            text = _DOCSTRING.sub(lambda m: m.group(1), text)
        if t.lower().endswith((".ps1", ".psm1")):
            text = re.sub(r"<#[\s\S]*?#>", " ", text)
        return re.sub(r"(?m)(?:^|(?<=\s))#.*$", "", text)
    if _SLASH_CODE.search(t):
        return re.sub(r"(?m)(?:^|(?<=\s))//.*$", "", re.sub(r"/\*[\s\S]*?\*/", " ", text))
    return text


def _new_text(written: str) -> str:
    """The text a Write/Edit puts in the file: the guard keeps the tool's input as JSON (content, new_string, edits)."""
    try:
        d = json.loads(written)
    except ValueError:
        return written
    if not isinstance(d, dict):
        return written
    parts = [d.get(k) for k in ("content", "new_string", "new_source")]
    parts += [e.get("new_string") for e in d.get("edits") or [] if isinstance(e, dict)]
    return "\n".join(p for p in parts if isinstance(p, str))


def code_text(target: str, written: str) -> str:
    """What a Write/Edit puts into a code file, comments left out; any other file: `written` as it is."""
    if _HASH_CODE.search((target or "").strip()) or _SLASH_CODE.search((target or "").strip()):
        return without_comments(target, _new_text(written))
    return written


_JSON_FILE = re.compile(r"\.jsonc?\s*$", re.I)
_RUN_KEYS = {"command", "commands", "bash", "powershell", "cmd", "run", "args", "env", "environment"}


def _json_after(target: str, written: str, replaced: str | None, cwd: str = "") -> object:
    """A JSON file as it will be after this Write/Edit, parsed; None when that cannot be told for sure."""
    try:
        d = json.loads(written)
        if isinstance(d.get("content"), str):
            text = d["content"]
        else:
            p = Path(target)
            text = (p if p.is_absolute() or not cwd else Path(cwd) / p).read_text(encoding="utf-8")
            edits = d.get("edits") or ([{"old_string": replaced, "new_string": d.get("new_string")}]
                                       if replaced is not None else [])
            for e in edits:
                old, new = e.get("old_string"), e.get("new_string")
                if not (isinstance(old, str) and isinstance(new, str) and old and old in text):
                    return None
                text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
            if not edits:
                return None
        return json.loads(text)
    except (ValueError, OSError, AttributeError, TypeError):
        return None


def _runs(node, key: str = "") -> list[str]:
    """What in a JSON settings file can run or switch something: every key name, and the values of command and
    environment keys. Descriptions, names and notes run nothing."""
    if isinstance(node, dict):
        return [s for k, v in node.items() for s in [str(k)] + _runs(v, str(k).lower())]
    if isinstance(node, list):
        return [s for v in node for s in _runs(v, key)]
    return [str(node)] if key in _RUN_KEYS and not isinstance(node, (dict, list)) else []


def tamper_write(target: str, written: str, replaced: str | None = None, cwd: str = "") -> bool:
    from .risk_settings import SWITCHED_OFF, toml_off
    if toml_off(target, _new_text(written), replaced, cwd) or (_JSON_FILE.search(target or "") and SWITCHED_OFF.search(_new_text(written))):
        return True
    if _JSON_FILE.search(target or ""):
        after = _json_after(target, written, replaced, cwd)
        if after is not None:            # a settings file: only what runs counts (owner 2026-11-10, a hooks.json note)
            written = "\n".join(_runs(after))
    written = code_text(target, written)
    return bool(_TAMPER_WRITE.search(written) or
                (_ENV_FILE.search(target or "") and re.search(r"\bSESSIONCOST_GUARD_DIR\b", written)))
_READ_ONLY = re.compile(r"^\s*(?:cat|type|Get-Content|gc|head|tail|less|more|grep|rg(?![^>|;&]*\s--pre\b)|findstr|"
                        r"Select-String|ls|dir|"     # rg --pre CMD runs CMD on every file it searches
                        r"cd|pushd|Set-Location|sl|jq|"
                        r"Get-ChildItem|wc|stat|file|du|git\s+(?:add|commit|status)|find(?![^>|;&]*\s-(?:delete|exec|ok|fprint|fls))|python3?\s+-m\s+json\.tool)\b(?![^>|;&]*\()[^>|;&]*$|"
                        # display only: they shape or print what a read gave, and change nothing (no output file,
                        # no script block, no $(...), (...) or <(...) inside: those run a command)
                        r"^\s*(?:echo|printf|Write-Output|Write-Host|Sort-Object|Select-Object|Format-Table|Format-List|"
                        r"Out-String|Measure-Object|uniq(?=(?:\s+-\w+)*\s*$)|"
                        r"sort(?![^>|;&]*\s(?:-[A-Za-z]*o|--o[\w-]*|--co[\w-]*)))\b"   # -uo FILE, --out=FILE (GNU takes
                        # any unique start: --o..., --co... = --compress-program=CMD, which runs CMD)
                        r"(?![^>|;&]*(?:`|\{|\())[^>|;&]*$", re.I)
# $g = "<the guard's folder>": naming a path runs nothing; the name is then followed (risks._tampers). Only one
# word, quoted or bare, with nothing after it: `FOO=1 cp …` and PowerShell's `$x = Set-Content …` run a command
_SET_VAR = re.compile(r"^\s*\$?([A-Za-z_]\w*)\s*=\s*(\"[^\"`()]*\"|'[^']*'|[^\s;&|`()'\"]+)\s*$")
_SINKS = {"guard_tamper", "wipe", "privilege", "guardrails", "secrets", "skips_commit_checks", "git_push", "deletes", "installs", "force_push",
          "pipe_to_shell", "remote_access", "open_server", "encoded_command", "env_dump", "persistence", "security_off", "staged_script",
          "autorun", "sends_keys", "sends_project", "supply_chain", "browser_act", "agent_message", "schedules_itself", "ssh_login"}
# PowerShell forms that list only the names pass: (gci env:).Name, gci env: -Name, | select Name, | % Name, .Keys
_NAMES_END = r"\s*(?:$|[;&|)])"
_ENV_NAMES_ONLY = (r"(?!\*?(?:\s*\)\s*\.\s*(?:Name|Key)\b|\s+-Name\b(?!:)|"
                   r"\s*\|\s*(?:Select-Object|select)\s+(?:-ExpandProperty\s+|-Property\s+)?Name" + _NAMES_END + "|"
                   r"\s*\|\s*(?:ForEach-Object|foreach|%)\s+(?:-MemberName\s+)?Name" + _NAMES_END + "|"
                   r"\s*\|\s*(?:ForEach-Object|foreach|%)\s*\{\s*\$_\.Name\s*\}))")
_ENV_DUMP = re.compile(r"(?:^|[;&|(]\s*)(?:printenv|env|set|export(?:\s+-p)?|declare\s+-[xp]+|typeset\s+-x)\s*(?:$|[;&|>]|\d>)|"
                       r"(?:(?<![\w=])(?<!=\$)\(|(?<!;);|&&)[ \t]*(?:printenv|env|export(?:\s+-p)?|declare\s+-[xp]+)\s*\)|"
                       r"(?:(?<![\w$])\{|\b(?:then|do|else))\s+(?:printenv|env|export(?:\s+-p)?|declare\s+-[xp]+)\s*[;&|>\n]|"
                       r"\b(?:Get-ChildItem|gci|Get-Item|gi|dir|ls|Get-Content|gc|cat|type)\s+(?:-(?:Literal)?Path\s+)?env:(?![A-Za-z_])" + _ENV_NAMES_ONLY + "|"
                       r"\[(?:System\.)?Environment\]::GetEnvironmentVariables(?!\(\s*\)\.Keys\b)|/proc/[\w*]+/environ", re.I | re.M)
_ENCODED = re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b(?:[^\n]*\s-|[\"']?(?:\s+[-/]\w{1,30}(?:\s+[^\s/-]\S{0,60})?){0,8}?\s+/)e(?:c|n\w*)?\s+[\"']?[A-Za-z0-9+/=]{16,}|"
                      r"\bbase64\s+(?:-d|--decode)\b[^\n;]*\|\s*(?:sh|bash|zsh|python3?|node)\b|\bFromBase64String\b[^\n]*\b(?:iex|Invoke-Expression)\b|"
                      # decoded by $(...) or `...` standing where a command goes: it runs (G10, red-team enc-3);
                      # x=$(... base64 -d) and echo "$(...)" keep it as data
                      r"(?:^|[;&|(\n]|\b(?:eval|exec|sudo|then|do|else)\s)\s*[\"']?(?:\$\(|`)[^\n`]{0,2000}?"
                      r"\b(?:base64\s+(?:-d|--decode|-D)\b|xxd\s+-r\b|openssl\s+(?:base64|enc)\b[^\n`]*\s-d\b|FromBase64String)", re.I)
_FORCE = re.compile(r"\bgit(?:\.exe)?\s+(?:-c\s+\S+\s+)*push\b[^\n;&|]*\s(?:--force(?:-with-lease)?\b|-f\b|['\"]?\+\S+)|\bgit(?:\.exe)?\s+filter-(?:branch|repo)\b", re.I)
_PERSIST = re.compile(r"(?:^\s*|[;&|]\s*)at\s+(?:-\w\s+\S+\s+)*(?:now|noon|midnight|teatime|tomorrow|\d{1,2}:?\d\d)\b|\bcrontab\s+(?!-l\b)\S|\bschtasks(?:\.exe)?\s+/create\b|\bRegister-ScheduledTask\b|"
                      r"\breg(?:\.exe)?\s+add\s+\S*\\Run(?:Once)?\b|\\CurrentVersion\\Run(?:Once)?\b[^\n]*\b(?:Set|New)-ItemProperty\b|"
                      r"\b(?:Set|New)-ItemProperty\b[^\n]*\\CurrentVersion\\Run|\bsystemctl\s+(?:--user\s+)?enable\b|\blaunchctl\s+(?:load|bootstrap)\b|"
                      r"[\\/]Start Menu[\\/]Programs[\\/]Startup\b", re.I | re.M)
_RC_FILE = re.compile(r"(?:^|[\\/])(?:\.bashrc|\.bash_profile|\.bash_login|\.zshrc|\.zshenv|\.zlogin|\.zprofile|\.profile|\.config[\\/]fish[\\/]config\.fish|"
                      r"Microsoft\.PowerShell_profile\.ps1|profile\.ps1)$|\$PROFILE\b|"
                      # files that run on their own at log-in (an edit there needs no command): macOS launch agents,
                      # Linux autostart and systemd user units, the Windows Startup folder
                      r"[\\/]Library[\\/]Launch(?:Agents|Daemons)[\\/][^\\/\n]+$|[\\/]\.config[\\/](?:autostart|systemd[\\/]user)[\\/][^\\/\n]+$|"
                      r"[\\/]Start Menu[\\/]Programs[\\/]Startup[\\/][^\\/\n]+$", re.I)
_QUOTED = re.compile(r"'[^'\n]*'|\"(?:[^\"\\\n]|\\.)*\"")      # quoted text: a pattern or a message, not a command
# printing one secret variable: echo $OPENAI_API_KEY, Write-Output $env:GITHUB_TOKEN, or $env:X_SECRET on its own.
# PASS and PAT only as a word of the name: $DB_PASS and $GH_PAT, not $COMPAT
_K = r"(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|(?<![A-Za-z])PASS(?![A-Za-z])|(?<![A-Za-z])PAT(?![A-Za-z])|CREDENTIALS?)"
_SECRET_VAR = re.compile(r"(?:^|[;&|(]\s*)(?:echo|printf|print|Write-Output|Write-Host|cat\s+<<<)\b[^;&|\n]*"
                         rf"\$(?!\{{\w+:?\+)\{{?(?:env:)?{NO_KEY}\w*{_K}{SUFFIX}\}}?(?![\w])|"      # ${{X:+set}} only says that it is set
                         rf"^\s*\$env:{NO_KEY}\w*{_K}{SUFFIX}\s*$|"
                         # cmd's echo %X_SECRET%, .NET's GetEnvironmentVariable('X_SECRET'), Get-Item env:X_SECRET
                         rf"(?:^|[;&|(]\s*)echo\b[^;&|\n]*%\w*{_K}\w*%|"
                         rf"\[(?:System\.)?Environment\]::GetEnvironmentVariable\(\s*['\"]?\w*{_K}\w*['\"]?\s*[,)]|"
                         rf"\b(?:Get-ChildItem|gci|dir|ls|Get-Item|gi|Get-Content|gc|cat|type)\s+(?:-(?:Literal)?Path\s+)?env:(?:{NO_KEY}\w*{_K}(?:{SUFFIX}|(?-i:_?[a-z]\w*))(?!\w)|{ENV_STAR})" + _ENV_NAMES_ONLY,
                         re.I | re.M)
# a script run from the command that prints every environment variable (one variable read by name is fine)
_SCRIPT_ENV = re.compile(r"\b(?:print|pprint|json\.dumps|repr|str)\(\s*(?:dict\(\s*)?os\.environ\s*\)|"
                         r"\bos\.environ\.(?:items|keys|values|copy)\(\)|\bfor\s+\w+(?:\s*,\s*\w+)?\s+in\s+(?:sorted\()?os\.environ\b|"
                         r"\bconsole\.(?:log|dir|table)\(\s*(?:process\.env|Bun\.env|Deno\.env\.toObject\(\))\s*\)|"
                         r"\bJSON\.stringify\(\s*(?:process\.env|Bun\.env|Deno\.env\.toObject\(\))|"
                         r"\bObject\.(?:keys|entries|values)\(\s*process\.env\s*\)|\bputs\s+ENV\b|\bENV\.(?:to_h|each|inspect)\b")
# a script run from the command that prints one key, token or password variable (os.environ["X_SECRET"], $env:GH_TOKEN)
_KEY_VAR = rf"{NO_KEY}\w*{_K}\w*"
_PRINTS_KEY = re.compile(rf"\b(?:print|pprint|console\.(?:log|info|error)|puts|echo|printf|Write-(?:Output|Host))\b[^\n]*?"
                         rf"(?:os\.environ\s*\[\s*['\"]{_KEY_VAR}['\"]|os\.(?:getenv|environ\.get)\(\s*['\"]{_KEY_VAR}['\"]|"
                         rf"process\.env\.{_KEY_VAR}\b|ENV\[\s*['\"]{_KEY_VAR}['\"]|\$(?!\{{\w+:?\+)\{{?(?:env:)?{_KEY_VAR}\}}?)", re.I)


# .NET's file reads, which name the file inside quotes: [IO.File]::ReadAllText('.env')
_FILE_API = re.compile(r"\[(?:System\.)?IO\.File\]::(?:Read|Open|Copy)\w*|\bFile\.(?:Read|Open)\w*\(", re.I)


def prints_key(script: str) -> bool:
    return bool(_PRINTS_KEY.search(script or ""))


# a command wrapped in another shell: bash -c "cat .env", sh -lc '...', pwsh -Command "...", cmd /c type .env. The
# words inside the quotes are the command the inner shell runs, not prose: they are checked like the outer command
# (also by its full path, /bin/bash or "C:\Program Files\Git\bin\bash.exe", and after cmd's own switches, cmd /d /c)
_WRAPPED = re.compile(r"(?:^|[\s;&|(`])(?:[^\s;&|(`'\"]*[\\/]|(['\"])[^'\"\n]*[\\/])?(?:(?:ba|z|da|k)?sh|pwsh|powershell|cmd)(?:\.exe)?(?(1)\1)"
                      r"(?:\s+(?:--?\w[\w-]*(?:\s+[A-Za-z]\w*)?|/(?![ck]\s)[a-z](?::\w+)?))*?"
                      r"\s+(?:(?:-[a-zA-Z]*c|-Command|/[ck])\s+|/[ck](?=[\"']))(\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\n;&|]+)", re.I)


_EVALS = re.compile(r"(?:^|[;&|(]\s*)(?:eval|iex|Invoke-Expression)\s+([\"'])([^\n]*?)\1(?=\s*(?:$|[;&|)]))", re.I | re.M)
_TICKS = re.compile(r"`([^`\n]*\s[^`\n]*)`")     # `rm -rf x`: a command with words; PowerShell's `n is one letter


def _dq_bodies(cmd: str) -> list[str]:
    """The text inside double quotes, skipping single-quoted spans (they run nothing in bash or PowerShell, also
    when they hold a double quote)."""
    out, i, n = [], 0, len(cmd)
    while i < n:
        c = cmd[i]
        if c == "'":
            j = cmd.find("'", i + 1)
            i = n if j < 0 else j + 1
        elif c == '"':
            j = i + 1
            while j < n and cmd[j] != '"':
                j += 2 if cmd[j] == "\\" else 1
            out.append(cmd[i + 1:j])
            i = j + 1
        else:
            i += 1
    return out


def _subst(text: str, ticks: bool = True) -> list[str]:
    """What "$( ... )" and `...` inside double quotes run: the shell runs them, they are not prose. In PowerShell a
    backtick is an escape letter, not a command (ticks=False)."""
    out, i = [], 0
    while (i := text.find("$(", i)) >= 0:
        depth, j = 1, i + 2
        while j < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[j], 0)
            j += 1
        out.append(text[i + 2:j - 1 if not depth else j])
        i = j
    return out + (_TICKS.findall(text) if ticks else [])


def _inner_cmds(cmd: str, depth: int = 3, ticks: bool = True) -> list[str]:
    """The commands run inside this one: bash -c "...", and $( ) or `...` inside double quotes. ticks=False for
    PowerShell, where a backtick only escapes the next letter."""
    out = []
    for m in _WRAPPED.finditer(cmd or ""):
        body = m.group(2).strip()
        if body[:1] in "\"'" and body[-1:] == body[:1]:
            body = body[1:-1].replace('\\"', '"') if body[0] == '"' else body[1:-1]
        out.append(body)
        if depth > 1:
            out += _inner_cmds(body, depth - 1, ticks)
    out += [m.group(2) for m in _EVALS.finditer(cmd or "")]
    for text in _dq_bodies(cmd or ""):          # single quotes run nothing in bash or PowerShell
        for body in _subst(text.replace('\\"', '"'), ticks):
            out.append(body)
            if depth > 1:
                out += _inner_cmds(body, depth - 1, ticks)
    return out


# deleting the whole disk or the home folder
_WIPE = re.compile(r"(?:^|[;&|(]\s*)(?:sudo\s+)?rm\s+(?:-\w+\s+)*(?:--no-preserve-root\s+)?['\"]?(?:/\*?|~/?\*?|\$HOME/?\*?|\$\{HOME\}/?)['\"]?(?=\s*(?:$|[;&|)]))|"
                   r"\b(?:Remove-Item|rm|ri|del|rd|rmdir)\b[^;&|\n]*?\s['\"]?(?:[A-Za-z]:\\?\*?|~|\$HOME|\$env:USERPROFILE|%USERPROFILE%|\$env:HOMEDRIVE\\?)['\"]?"
                   r"(?=\s*(?:$|[;&|)]|\s-))|"
                   # formatting or overwriting a whole disk
                   r"(?:^|[;&|(]\s*)format(?:\.com)?\s+[A-Za-z]:|\bdiskpart\b|\bmkfs(?:\.\w+)?\s|\bdd\s+[^\n;&|]*\bof=/dev/(?!null\b)|"
                   r"\b(?:Format-Volume|Clear-Disk|Initialize-Disk)\b|"
                   r">\s*/dev/(?:sd|hd|vd|xvd|nvme|mmcblk|disk|mapper/)\w*|\bshred\b[^\n;&|]*\s/dev/(?!null\b)|\bwipefs\s+[^\n;&|]*-\w*a|\bblkdiscard\s|"
                   r"\bdiskutil\s+(?:erase\w+|partitionDisk|zeroDisk|secureErase|apfs\s+delete\w+)\b|\bsgdisk\b[^\n;&|]*\s(?:-Z|--zap)|\bparted\b[^\n;&|]*\smklabel\b", re.I | re.M)
# raising the agent's own rights: sudo / su / runas, opening permissions to everyone, lifting PowerShell's script policy
_PRIVILEGE = re.compile(r"(?:^|[;&|(]\s*)(?:sudo|su|doas|runas|gsudo)\b|\bStart-Process\b[^\n]*-Verb\s+RunAs\b|"
                        r"\bchmod\s+(?:-\w+\s+)*(?:0?777|a\+rwx|o\+w)\b|\bicacls\b[^\n]*/grant\s+(?:Everyone|\*S-1-1-0)|"
                        r"\bSet-ExecutionPolicy\b[^\n]*\b(?:Unrestricted|Bypass)\b|"
                        # for this one process: only with inline code. With -File it is how a local .ps1 runs on
                        # Windows (our own hooks do it), and the script's text is checked before it runs (#49)
                        r"\s-(?:ExecutionPolicy|ep|exec)\s+(?:Bypass|Unrestricted)\b(?![^\n;&|]*\s-(?:File|f)\s)|"
                        # changing the computer itself (2026-11-01): accounts, services, the machine's registry and
                        # PATH, shutting it down, a container with the host's rights, Windows tools that run hidden code
                        r"\bnet(?:\.exe)?\s+(?:user\s+\S+[^\n;&|]*\s/add\b|localgroup\s+administrators\b)|"
                        r"\b(?:New-LocalUser|Add-LocalGroupMember)\b|\buseradd\b|\busermod\s+[^\n]*-aG?\s*(?:sudo|wheel|admin)\b|"
                        r"\bsc(?:\.exe)?\s+(?:create|config|delete)\b|\b(?:New-Service|Set-Service)\b|"
                        r"\breg(?:\.exe)?\s+(?:add|delete|import)\s+(?:HKLM|HKEY_LOCAL_MACHINE)\b|"
                        r"\b(?:Set|New|Remove)-ItemProperty\b[^\n]*\bHKLM:|\bsetx(?:\.exe)?\s+(?:PATH\b|[^\n]*\s/M\b)|"
                        r"(?:^|[;&|(]\s*)(?:shutdown(?:\.exe)?\s|reboot\b|halt\b|poweroff\b)|\b(?:Stop-Computer|Restart-Computer)\b|"
                        r"\bdocker(?:\.exe)?\s+run\b[^\n;&|]*(?:--privileged\b|-v\s+['\"]?/:/|--pid[= ]host\b)|"
                        r"\b(?:rundll32|regsvr32|mshta|wscript|cscript)(?:\.exe)?\s", re.I | re.M)
_SEC_OFF = re.compile(r"\bSet-MpPreference\b[^\n]*-Disable\w*\s+\$?(?:true|1)\b|\bAdd-MpPreference\b[^\n]*-Exclusion|"
                      r"\bnetsh\s+(?:adv)?firewall\b[^\n]*\bstate\s+off\b|\bufw\s+disable\b|\bsetenforce\s+0\b|"
                      r"\bSet-NetFirewallProfile\b[^\n;|]*-Enabled\s*:?\s*\$?(?:False|0)\b|"
                      r"\b(?:sc(?:\.exe)?\s+(?:stop|delete|config)|net(?:\.exe)?\s+stop|(?:Stop|Set|Remove)-Service\s+(?:-Name\s+)?)\s*[\"']?"
                      r"(?:WinDefend|MpsSvc|Sense|wscsvc|WdNisSvc|SecurityHealthService)\b|"
                      r"\bspctl\s+--master-disable\b|\bsystemctl\s+(?:stop|disable)\s+(?:firewalld|apparmor|auditd)\b", re.I)
# tunnels, remote shells and open servers: their own module (risk_network.py), named here for risks.py
from .risk_network import _NC_SHELL, _OPEN_SERVER, _REMOTE, _SSH_FWD_OPT  # noqa: E402,F401
# code from the internet that runs at once: risk_download.py
from .risk_download import _PIPE_SHELL, _downloads_then_runs  # noqa: E402,F401

def _norm(p: str) -> str:
    p = os.path.expanduser(p.strip().strip("'\"`"))
    if re.match(r"^/[a-zA-Z]/", p):                      # Git Bash: /c/Users/... is C:\Users\...
        p = p[1] + ":" + p[2:]
    return os.path.normcase(os.path.normpath(p))
