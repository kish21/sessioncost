"""What an API key looks like, in two levels (owner 2026-12-25: any key, not only the types we know by name).

Surely a key: a shape only one service uses (KNOWN, next to the older ones in risk_patterns._SECRET_VALUE). In your own
message it is stopped (guard_prompt.py).
Probably a key: a random-looking value next to a word such as api key, token, secret or Bearer, or a login token
(JWT) anywhere (probable). It is only
pointed out. Length alone says nothing: order numbers, commit ids and file ids are as long as a key."""
from __future__ import annotations

from . import lazy_re as re

# (how it starts, the name shown, its shape)
KNOWN = (
    ("hf_", "a Hugging Face token", r"hf_[A-Za-z0-9]{30,}"),
    ("pypi-", "a PyPI token", r"pypi-[A-Za-z0-9_-]{50,}"),
    ("SG.", "a SendGrid key", r"SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{30,}"),
    ("xapp-", "a Slack token", r"xapp-\d-[A-Za-z0-9-]{20,}"),
    ("ASIA", "an AWS access key", r"ASIA[0-9A-Z]{16}"),
    ("gsk_", "a Groq key", r"gsk_[A-Za-z0-9]{40,}"),
    ("xai-", "an xAI key", r"xai-[A-Za-z0-9]{60,}"),
    ("pplx-", "a Perplexity key", r"pplx-[A-Za-z0-9]{40,}"),
    ("r8_", "a Replicate token", r"r8_[A-Za-z0-9]{30,}"),
    ("GOCSPX-", "a Google client secret", r"GOCSPX-[A-Za-z0-9_-]{24,}"),
    ("whsec_", "a Stripe webhook secret", r"whsec_[A-Za-z0-9]{24,}"),
    ("do", "a DigitalOcean token", r"do[opr]_v1_[a-f0-9]{64}"),
    ("shp", "a Shopify token", r"shp(?:at|ca|pa|ss)_[a-fA-F0-9]{32}"),
    ("dapi", "a Databricks token", r"dapi[a-f0-9]{32}"),
    ("lin_api_", "a Linear key", r"lin_api_[A-Za-z0-9]{30,}"),
    ("ntn_", "a Notion token", r"ntn_[A-Za-z0-9]{40,}"),
    ("sb_secret_", "a Supabase key", r"sb_secret_[A-Za-z0-9_-]{20,}"),
    ("sbp_", "a Supabase token", r"sbp_[a-f0-9]{40}"),
    ("dckr_pat_", "a Docker token", r"dckr_pat_[A-Za-z0-9_-]{24,}"),
)
SHAPES = "|".join(shape for _, _, shape in KNOWN)
NAMES = tuple((start, name) for start, name, _ in KNOWN)

# what may follow KEY, TOKEN, SECRET ... in the name of a variable that still holds the key: SECRET_KEY_BASE, API_KEY_PROD, TOKEN_V2.
# Not a word that says something about the key: TOKEN_COUNT, API_KEY_FILE, SECRET_NAME. Capitals only: $key_index is a script's own.
# Four short words at most: without a limit one very long name takes many seconds
SUFFIX = (r"(?-i:(?!(?:_[A-Z0-9]{1,20}){0,3}_(?:COUNT|NAME|FILE|PATH|DIR|FOLDER|ID|LEN|LENGTH|LIMIT|MAX|MIN|SIZE|TYPE|KIND|URL|URI|HOST|PORT|VERSION|EXPIRY|EXPIRES|"
          r"EXPIRATION|TTL|AGE|DATE|TIME|STATUS|STATE|SET|FOUND|OK|EXISTS|PRESENT|VALID|PREFIX|USED|USAGE|BUDGET|TOTAL|INDEX|HINT|LABEL|FIELD|HEADER|"
          r"VAR|ARN|LOCATION|PROVIDER|ISSUER|ALGORITHM|ALG|ROTATION|REGEX|PATTERN|SOURCE|PLACEHOLDER)(?![A-Z]))(?:_[A-Z0-9]{1,20}){1,4})?")

# names with KEY or TOKEN in them that hold no secret: $nextPageToken, $CACHE_KEY, $PARTITION_KEY, $PUBLIC_KEY
NO_KEY = (r"(?!(?:\w*_)?(?:(?:next|prev|previous)_?)?(?:page|continuation|cancellation|cursor)_?token(?!\w)|"
          r"(?:\w*_)?(?:cache|partition|sort|primary|foreign|group|row|object|public)_?key(?!\w))")
# PowerShell's env:OPENAI* shows the value of every name that fits; these beginnings are the system's and hold none
ENV_STAR = (r"(?!(?:NODE_|PYTHON|CONDA|VIRTUAL|PATH|PROGRAM|PROCESSOR|JAVA|TEMP|TMP|USER|HOME|LANG|LC_|TERM|COMPUTER|OS|NUMBER|SYSTEM|WIN)\w*[*?])"
            r"\w+[*?][\w*?]*(?![\w*?])")

_LABEL = (r"(?:api[ _-]?key|(?:access|secret|private|auth|account|service|license|subscription)[ _-]?(?:key|token)|"
          r"client[ _-]?secret|secret|token|password|passwd|pwd|credentials?|bearer|(?<![A-Za-z])key)")
_VALUE = r"([A-Za-z0-9][A-Za-z0-9_+/=.~-]{14,}[A-Za-z0-9=])"
# API_KEY=x, "token": "x", my api key is x, the key for the weather site: x, Authorization: Bearer x
_BEFORE = re.compile(rf"{_LABEL}s?\w{{0,12}}['\"`]?(?:[ \t]+(?:for|of|to|from|is|was|here|my|the|this|new)\b[^\n=:'\"`]{{0,30}}?)?"
                     rf"[ \t]*(?:=|:|=>|->|\bis\b)?[ \t]*['\"`<(]?(?:Bearer\s+)?{_VALUE}(?![\w/\\-]|\.\w)", re.I)
_AFTER = re.compile(rf"(?<![\w/\\.@-]){_VALUE}['\"`]?[ \t]+(?:is|as)[ \t]+(?:my|the|our|an?)[ \t]+(?:\w+[ \t]+){{0,3}}?{_LABEL}\b", re.I)
_DIGITS = re.compile(r"(?:api|secret|access|auth)[ _-]?(?:key|token)\w{0,8}['\"]?[ \t]*(?:=|:|\bis\b)[ \t]*['\"]?(\d{15,40})(?!\w)", re.I)
_CHANGE = re.compile(r"(?<=\d)(?=[A-Za-z])|(?<=[A-Za-z])(?=\d)")
_ANY_CHANGE = re.compile(_CHANGE.pattern + r"|(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[a-z])")
# a login token (JWT), with no word next to it: {"... in base64, twice. Not the well-known sample (sub 1234567890)
_JWT = re.compile(r"\beyJ[\w-]{10,}\.eyJ(?!zdWIiOiIxMjM0NTY3ODkw)[\w-]{10,}\.[\w-]{20,}")
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
_NOT = re.compile(r"^\d{8}T\d{6}Z?$|your|here|sample|test|fake|changeme|\.\.\.|\.(?:py|js|ts|tsx|json|md|html?|com|org|io|net|dev|txt|ya?ml|log|png|env)\b", re.I)


def _random(v: str) -> bool:
    """Letters and digits that keep changing: words, names, dates and paths do not. Either one unbroken run of 16 or
    more, or, for a value with - or _ in it, changes (digit, letter, capital) all the way through."""
    if _UUID.search(v) or _NOT.search(v):
        return False
    if any(len(run) >= 16 and len(_CHANGE.findall(run)) >= 2 for run in re.split(r"[^A-Za-z0-9]+", v)):
        return True
    whole = re.sub(r"[^A-Za-z0-9]", "", v)
    return len(whole) >= 14 and len(_CHANGE.findall(whole)) >= 2 and len(_ANY_CHANGE.findall(whole)) >= 0.4 * len(whole)


def probable(text: str) -> str:
    """The first value in the text that is probably a key ('' when there is none)."""
    if m := _JWT.search(text or ""):
        return m.group(0)
    for rx in (_BEFORE, _AFTER):
        for m in rx.finditer(text or ""):
            if _random(m.group(1)):
                return m.group(1)
    m = _DIGITS.search(text or "")
    return m.group(1) if m and len(set(m.group(1))) > 4 else ""


def hidden(text: str) -> str:
    """The text without its probable keys, for what the guard keeps on disk."""
    for _ in range(20):
        if not (v := probable(text)):
            return text
        text = text.replace(v, "[secret hidden]")
    return "[secret hidden]"
