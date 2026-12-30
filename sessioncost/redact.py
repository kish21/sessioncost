"""Secrets out of a step's text before the guard writes it to its log (a log line is hash-chained, so it can't be
cleaned later). Errs on hiding: a hidden word costs a
little detail, a leaked key costs a key."""
from __future__ import annotations

from . import lazy_re as re

from .key_shapes import hidden
from .risk_patterns import _KEY_VAR, _SECRET_VALUE

HIDDEN = "[hidden]"
_WORDS = r"(?:password|passwd|pwd|token|secret|api-?key|access-?key|private-?key|credentials?|auth|sig|signature)"
# a value in quotes ("$NAME" only names one): also \"x\" inside JSON text, and one whose end was cut off
_IN_QUOTES = r"(?:\\\"[^\"\\\n]+\\\"|\"(?!\$)[^\"\n]+\"|'[^'\n]+'|\\?\"(?!\$)[^\s\"\\;&|]+|'[^\s';&|]+)"
# a private key with its body, to its END line (or the end of a cut text)
_PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]+-----|\Z)", re.S)
# between a header's name and its value: as typed, in JSON or a Python dict, and in JSON inside JSON; {"Cookie": {...}} and null hold none
_COLON = r"\s*:\s*|\\?['\"]\s*:\s*(?![\[{]|null\b|true\b|false\b)\\?['\"]?"
_RULES = [
    # a JSON Web Token: three dot-joined parts, the first two start with eyJ ({" in base64)
    (re.compile(r"\beyJ[\w-]{5,}\.eyJ[\w-]{5,}\.[\w-]{5,}"), HIDDEN),
    # Cookie: a=1; session=x - every cookie, up to the end of the header (outside review 12-22: only the first was hidden)
    (re.compile(rf"\b((?:Set-)?Cookie)({_COLON})[^'\"\r\n]+", re.I), lambda m: m[1] + m[2] + HIDDEN),
    # Authorization: Bearer x, X-Api-Key: x, {"Authorization": "Basic x"}
    (re.compile(rf"\b((?:Proxy-)?Authorization|X-Api-Key|Api-Key|X-Auth-Token)({_COLON})"
                r"(?:(Bearer|Basic|Token|Digest)\s+)?[^\s'\"]+", re.I),
     lambda m: m[1] + m[2] + (m[3] + " " if m[3] else "") + HIDDEN),
    (re.compile(r"\b(Bearer)\s+[\w.~+/=-]{8,}", re.I), r"\1 " + HIDDEN),
    # a password inside an address: https://user:pass@host, https://:pass@host
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://[^/\s:@'\"]*):[^@\s/'\"]+(?:@[^\s@/?#'\",]+)*@", re.I), r"\1:" + HIDDEN + "@"),
    # (how far a rule looks ahead is bounded: a long command that repeats a word must not take seconds)
    # curl -b "session=x", curl --cookie session=x (-b cookies.txt names a file)
    (re.compile(r"(\bcurl\b(?:\\\r?\n|[^\n|]){0,300}?\s-b\s*|(?:^|\s)--cookie(?:\s+|=))(['\"]?)(?=[\w.%-]+=)(?:(?<=['\"])[^'\"\n]+|[^\s'\";&|]+)"), r"\1\2" + HIDDEN),
    # mysql -pPass: the password is joined to the flag (mysql -p db asks for it)
    (re.compile(rf"(\b(?:mysql|mariadb)\w*(?:\.exe)?['\"]?\s(?:[^\n;&|]{{0,200}}?\s)?(?-i:-p))(?:{_IN_QUOTES}|(?!\$)[^\s'\";&|]+)", re.I), r"\1" + HIDDEN),
    # curl -u user:pass, curl -u "user:my pass"
    (re.compile(r"((?:^|\s)(?:-u|--user)(?:\s+|=)(['\"])[^:'\"\n]+):[^\n]*?(?=\2)"), r"\1:" + HIDDEN),
    (re.compile(r"((?:^|\s)(?:-u|--user)(?:\s+|=)[^\s:'\"]+):[^\s'\"]+"), r"\1:" + HIDDEN),
    # ?access_token=x&sig=x
    (re.compile(rf"([?&][\w.-]*{_WORDS}[\w.-]*=)[^&\s'\"#]+", re.I), r"\1" + HIDDEN),
    # --password x, --api-key=x
    (re.compile(rf"((?:^|\s)--?[\w-]*{_WORDS}[\w-]*)(=|\s+)(?:{_IN_QUOTES}|(?!-)[^\s'\"]+)", re.I), r"\1\2" + HIDDEN),
    # DB_PASSWORD=x, token:x, DB_PASSWORD="my pass", {{"api_key": "x"}}
    (re.compile(rf"\b({_KEY_VAR})(\\?['\"]?\s*[=:]\s*)(?:{_IN_QUOTES}|(?!\$)[^\s\"';&|]+)", re.I), r"\1\2" + HIDDEN),
]
# a long random-looking word (upper case, lower case and digits, 32 or more characters, not part of a path)
_RANDOM = re.compile(r"(?<![\w/\\.-])[A-Za-z0-9_+=-]{32,}(?![\w/\\.-])")


# the value is "[secret hidden]" already (a rule that stops at a space sees its first word)
_DONE = re.compile(r"[\s=:'\"]\[secret\Z")
# a number of tokens is no secret: --max-tokens 500, "sent tokens: 1,200"
_COUNT = re.compile(r"\s*[\w-]*tokens\w*[\\'\"]*\s*[=:\s]\s*~?\d[\d,._]*[km]?[).,:]*", re.I)
# the start of a known key whose end was cut off with "…"
_CUT_KEY = re.compile(r"\b(?:sk-|gh[pousr]_|github_pat_|AKIA|ASIA|AIza|xox[abprs]-|glpat-|npm_|[sr]k_live_|hf_|pypi-|eyJ)[\w.-]{4,}…")


def _random(m: re.Match) -> str:
    w = m[0]
    mixed = any(c.isupper() for c in w) and any(c.islower() for c in w) and any(c.isdigit() for c in w)
    return HIDDEN if mixed else w


def redact(text: str) -> str:
    """The text with keys, tokens and passwords replaced; everything else unchanged."""
    s = _PRIVATE_KEY.sub("[secret hidden]", str(text or ""))
    s = _SECRET_VALUE.sub("[secret hidden]", s)     # the words the reports use too
    for rx, to in _RULES:
        s = rx.sub(lambda m, to=to: m[0] if _DONE.search(m[0]) or _COUNT.fullmatch(m[0]) else to(m) if callable(to) else m.expand(to), s)
    return _RANDOM.sub(_random, s)


def shown(text: str) -> str:
    """The text as a report or a saved summary shows it: also without a key that is only probably one ("my api key is
    x"), and without the start of a key whose end was cut off."""
    return redact(hidden(_CUT_KEY.sub("[secret hidden]", str(text or ""))))
