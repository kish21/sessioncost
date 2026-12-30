"""Keys that would land in the chat without a .env file being read, and .env steps that show no key (attack test
2026-12-25, issue #55).

- a command line tool that prints a stored login or secret: kubectl get secret -o yaml, vault kv get, op read. Only when
  it lands on the screen: TOKEN=$(...), "Bearer $(...)" and `| docker login --password-stdin` hand it on, which is right
- the environment printed another way: docker exec web env, jq -n env, awk's ENVIRON
- setting a project up shows nothing: cp .env.example .env, echo ".env" >> .gitignore, chmod 600 .env, source .env"""
from __future__ import annotations

import os
from . import lazy_re as re

_LOGIN = re.compile(r"^\s*(?:sudo\s+)?(?:"
    r"(?:kubectl|oc)\s+get\s+secrets?\b[^\n]*\s(?:-o|--output)[\s=]*['\"]?(?!name\b|wide\b)\w|vault\s+(?:kv\s+get|read|print\s+token|token\s+create)\b|"
    r"aws\s+secretsmanager\s+(?:batch-)?get-secret-value\b|aws\s+ssm\s+get-parameter\S*\s[^\n]*--with-decryption\b|"
    r"aws\s+configure\s+(?:get\s+\S*(?:secret|token)|export-credentials)|aws\s+sts\s+(?:get-session-token|assume-role)\b|aws\s+ecr\s+get-login-password\b|"
    r"gcloud\s+auth\s+(?:application-default\s+)?print-(?:access|identity)-token\b|gcloud\s+secrets\s+versions\s+access\b|"
    r"az\s+account\s+get-access-token\b|az\s+keyvault\s+secret\s+show\b|az\s+\S[^\n]*\skeys\s+list\b|op\s+(?:read|document\s+get)\b|op\s+item\s+get\b[^\n]*--reveal|"
    r"heroku\s+config(?::get)?(?=\s|$)|terraform\s+state\s+pull\b|gh\s+auth\s+status\b[^\n]*\s(?:-t|--show-token)\b|doppler\s+secrets(?=\s*$|\s+(?:get|download|-))|"
    r"bw\s+(?:get|list)\s|pass\s+show\s|gpg\s[^\n]*--export-secret|railway\s+variables\b|netlify\s+env:(?:list|get)\b|firebase\s+functions:config:get\b|"
    r"chamber\s+(?:read|export|env)\b|sops\s+(?:-d|--decrypt|decrypt)\b|ansible-vault\s+view\b|infisical\s+(?:secrets|export)\b|"
    r"(?:python3?\s+-m\s+)?dotenvx?\s+(?:-\S+\s+\S+\s+)*(?:get|list)\b"
    r")", re.I)
_CONTAINER = r"docker\s+(?:compose\s+)?(?:exec|run)\b[^\n]*?|kubectl\s+exec\b[^\n]*?"
_ENV_ELSEWHERE = re.compile(rf"^\s*(?:sudo\s+)?(?:(?:{_CONTAINER})\s(?:printenv|env)\s*$|docker\s+(?:container\s+)?inspect\b(?![^\n]*\s(?:-f|--format)[\s=]*(?![^\n]*Env))(?!\s+--type\s+(?:image|network|volume))|"
    r"env\s+(?:-0|--null)\s*$|jq\s+(?:-\w+\s+)*['\"]?(?:env|\$ENV)['\"]?\s*$)", re.I)
_CODE_ENV = re.compile(r"\bprint_r\(\s*(?:getenv\(\)|\$_(?:ENV|SERVER))|\bvar_dump\(\s*(?:getenv\(\)|\$_ENV)|\bin\s+ENVIRON\b[^\n]*\bprint", re.I)
_SAFE_NEXT = re.compile(r"--password-stdin|^\s*(?:pbcopy|clip(?:\.exe)?|wc|sha\d*sum|xclip)\b|^\s*jq\s[^|]*\b(?:keys|length)\b", re.I)


def _lines(text: str) -> list[tuple[str, str]]:
    """(one stage, the next one in its pipe) of each step, what $( ) and ` ` hand on left out."""
    from .risk_patterns import _QUOTED
    for _ in range(4):                        # from the inside out: $(a $(b))
        new = re.sub(r"\$\([^()]*\)|`[^`]*`", "HANDED", text)
        if new == text:
            break
        text = new
    mask = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text)
    out, start, stages = [], 0, []
    for m in [*re.finditer(r"&&|\|\||;|\n|\||(?<![<>&\d])&(?![&>\d])", mask), None]:
        stages.append(text[start:m.start() if m else len(text)])
        start = m.end() if m else start
        if m is None or m.group(0) != "|":
            out += list(zip(stages, [*stages[1:], ""]))
            stages = []
    return out


_TO_FILE = re.compile(r"(?<![\d&])>\s*(?!&|\s*/dev/(?:stdout|stderr|tty))")


def _on_screen(rx: re.Pattern, texts: list[str]) -> bool:
    from .risk_patterns import _QUOTED
    return any(rx.search(part) and not _SAFE_NEXT.search(then) and not _TO_FILE.search(_QUOTED.sub("''", part + then))
               for t in texts for part, then in _lines(t))


def prints_login(texts: list[str]) -> bool:
    return _on_screen(_LOGIN, texts)


_NAMED = r"['\"]?\w*(?:api_?key|access_?key|secret|token|passw(?:or)?d|credential|private_?key|_key)s?(?![a-z])\w*['\"]?"
_ONE_KEY = re.compile(rf"^\s*(?:sudo\s+)?(?:(?:{_CONTAINER})\s)?printenv\s+(?:-\S+\s+)*(?:\w+\s+)*{_NAMED}(?=\s|$)|^\s*declare\s+-p\s+{_NAMED}(?=\s|$)|"
    rf"\bnode(?:\.exe)?\s+(?:-\S+\s+)*(?:-p|-pe|--print)\s+['\"]?process\.env(?:\.{_NAMED}|\[{_NAMED}\])\s*(?:(?:\|\||\?\?)[^\n]*)?['\"]?\s*$|"
    rf"^\s*jq\s[^\n]*(?:\benv|\$ENV)\.{_NAMED}|\bruby\s[^\n]*\b(?:p|puts|print)\s*\(?\s*ENV(?:\[|\.fetch\(){_NAMED}|"
    rf"\bphp\s[^\n]*\b(?:echo|print|var_dump\()\s*\(?\s*(?:getenv\(|\$_(?:ENV|SERVER)\[){_NAMED}|\bperl\s[^\n]*\b(?:print|say)\b[^\n]*\$ENV\{{{_NAMED}\}}|"
    rf"\bg?awk\s[^\n]*\bprint\b[^\n]*\bENVIRON\[{_NAMED}\]", re.I)


def prints_one(texts: list[str]) -> bool:
    """One key printed by its name: printenv OPENAI_API_KEY, node -p process.env.OPENAI_API_KEY."""
    return _on_screen(_ONE_KEY, texts)


def prints_env(texts: list[str], full: str) -> bool:
    return _on_screen(_ENV_ELSEWHERE, texts) or bool(re.search(r"\b(?:php|awk|gawk)\b", full) and _CODE_ENV.search(full))


def code_prints(full: str) -> bool:
    """Python code in the command that prints a key under another name (its parser is loaded only then)."""
    if not re.search(r"\b(?:environ|getenv)\b", full or ""):
        return False
    from .risk_pycode import prints_held_key
    return prints_held_key(full)


# ---- a file named like a secret that holds none, and steps on a secrets file that show nothing of it ----
_BY_CONTENT = re.compile(r"(?:\.tfvars|\.envrc|\.key|\.pem|\.crt|\.cer)$", re.I)
_NO_KEY_NAME = re.compile(r"\.pub$|(?:^|[\\/])(?:known_hosts|authorized_keys)$|\.env\.d\.[cm]?ts$", re.I)


def harmless(path: str, cwd: str) -> bool:
    """A public key, a type file, a certificate, or a settings file whose own text holds no key."""
    from .risk_patterns import _norm
    path = path.strip().strip("'\"`,;()")
    if _NO_KEY_NAME.search(path):
        return True
    if not _BY_CONTENT.search(path):
        return False
    from .risk_search import _key_lines
    p = os.path.join(cwd or ".", _norm(path))
    try:
        with open(p, encoding="utf-8", errors="strict") as f:
            text = f.read(200_001)
    except (OSError, ValueError):
        return False
    if len(text) > 200_000 or "PRIVATE KEY" in text or _key_lines(p):
        return False
    return "-----BEGIN CERTIFICATE-----" in text or not re.search(r"^\s*\S{20,}\s*$", text, re.M)     # a bare key on a line of its own


_GIVES_CA = re.compile(r"\s(?:--cacert|--capath|-CAfile|-CApath|--ca-certificate)[\s=]+(?:'[^']*'|\"[^\"]*\"|\S+)", re.I)
# taking a file out of the next commit shows nothing of it either: git restore --staged, git reset HEAD (what our own stop
# of a commit advises), unless the same step also changes the file or shows it piece by piece (-p)
_CHANGES_RIGHTS = re.compile(r"^\s*(?:sudo\s+)?(?:chmod|chown|icacls|attrib|git\s+rm\s+(?:-\w+\s+)*--cached|"
                             r"git\s+restore(?=[^\n]*\s(?:--staged|(?-i:-S))\s)(?![^\n]*\s(?:--worktree|--patch|-\w*(?-i:[Wp])))|"
                             r"git\s+reset(?![^\n]*\s(?:--hard|--merge|--keep|--patch|-\w*p)))\s", re.I)
_COPY = re.compile(r"^\s*(?:cp|copy|cpi|Copy-Item)(?:\.exe)?\s+(.+)$", re.I)
_SAYS = re.compile(r"^\s*(?:echo|printf|Write-Output|Write-Host)\s", re.I)
_SOURCED = re.compile(r"^\s*(?:source|\.)\s+['\"]?[\w./~-]*\.env[\w.-]*['\"]?\s*$")


def shows_nothing(part: str, cwd: str) -> bool:
    """This part of a command names a secrets file, but nothing of what the file holds comes out."""
    from .risk_patterns import _SECRET, _norm
    names = lambda s: bool(_SECRET.search(f" {s} "))
    part = _GIVES_CA.sub(" ", part)
    if not names(part) or _SOURCED.match(part):          # loaded for a program, as dotenv does
        return True
    if re.search(r"\$\(|`|<", part):
        return False
    if _CHANGES_RIGHTS.match(part) or re.match(r"^\s*openssl\s+(?:x509|verify)\b(?![^\n]*\s-(?:signkey|key|CAkey)\b)", part, re.I):
        return True
    if _SAYS.match(part):                     # the name is only said; writing into the secrets file itself still counts
        return not any(names(w) for w in re.findall(r">>?\s*['\"]?([^\s'\"]+)", part))
    if m := _COPY.match(part):
        words = [w.strip("'\"") for w in m.group(1).split() if not re.match(r"-[\w-]+$", w)]
        if len(words) == 2 and not names(words[0]):      # a sample copied in; over a filled-in file it still counts
            to = os.path.join(cwd or ".", _norm(words[1]))
            return not (os.path.isfile(to) and os.path.getsize(to))
    hit = [w for w in re.split(r"[\s;|&<>=]+", part) if names(w)]
    return bool(hit) and all(harmless(w, cwd) for w in hit)


def sourced(cmd: str) -> bool:
    """`source .env`: the keys are in the shell now, as with --env-file."""
    return any(_SOURCED.match(p) for p in re.split(r"&&|\|\||;|\n", cmd))
