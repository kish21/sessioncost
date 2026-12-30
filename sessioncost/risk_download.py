"""Code from the internet that runs at once, and other ways data leaves (attack test 2026-12-25, issue #55).

- a download piped into any shell or interpreter, by name or by path, also after env / sudo: curl x | /bin/bash
- a download standing where a command goes: bash -c "$(curl x)", $(curl x)
- a file downloaded and then run in the same command, however it was saved: -o, >, wget's own name, certutil"""
from __future__ import annotations

from . import lazy_re as re

_BEFORE = r"(?:(?:sudo|doas)\s+(?:-\S+\s+)*|env\s+(?:\w+=\S*\s+)*|exec\s+|command\s+|nohup\s+|(?:/usr)?/bin/env\s+)*"
# python -c / -m and node -e / -p take their code from the line and read the download only as data (a JSON check);
# perl, ruby and php run it only when nothing else is given (perl -pe is a text filter)
_RUNS_STDIN = (_BEFORE + r"(?:[^\s;&|'\"()]*/)?(?:(?:sh|bash|zsh|dash|ksh|fish|iex|Invoke-Expression|pwsh|powershell)(?:\.exe)?(?![\w./-])|"
               r"(?:python[\d.]*|py|node)(?:\.exe)?(?![\w.-])(?!(?:\s+-[A-Za-z\d.]+)*?\s+-[cmep]\b)|"
               r"(?:perl|ruby|php|lua)(?=\s*(?:-\s*)?(?:$|[;&|)\n]))|(?:deno|uv|bun)\s+run\s+(?:-\S+\s+)*-(?=\s|$))")
_FETCH = r"(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)"
# (?=(?P<a>...))(?P=a): the first download of a line, found once; a long line of them is checked in one go
_PIPE_SHELL = re.compile(rf"(?:^|;)(?=(?P<a>[^\n;]*?\b{_FETCH}\b))(?P=a)[^\n;]*\|\s*" + _RUNS_STDIN + "|"
                         r"\b(?:iex|Invoke-Expression)\b[^\n;]*\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod|DownloadString)\b|"
                         r"(?:\b(?:ba|z)?sh|\bsource|(?:^|[;&|(]\s*)\.)\s+<\(\s*(?:curl|wget)\b|"
                         r"\beval\b[^\n;]*\$\(\s*(?:curl|wget)\b|"
                         r"\b(?:ba|z|da|k)?sh\s+(?:-\w+\s+)*-\w*c\s+[\"']?(?:\$\(|`)\s*(?:curl|wget)\b|"
                         r"(?:^|[;&]\s*|\|\|\s*|\b(?:then|do|else|sudo|exec)\s+)[\"']?(?:\$\(|`)\s*(?:curl|wget)\b|"      # its output is the command
                         r"\[scriptblock\]::Create\([^\n]*\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod|DownloadString)\b|"
                         r"(?:^|[;|])(?=(?P<b>[^\n;|]*?https?://))(?P=b)[^\n;|]*\|\s*" + _RUNS_STDIN,
                         re.I | re.M)                  # (the last: any web address piped into a shell, whatever fetched it)

_GETS = re.compile(rf"\b(?:{_FETCH}|certutil|bitsadmin|Start-BitsTransfer)\b", re.I)
_PART = re.compile(r"[^;&|\n]+")
# where the file goes, after the word that fetches it: (the fetching word, the file's name)
_SAVED = [(re.compile(w, re.I), re.compile(p, re.I)) for w, p in (
    (_FETCH, r"\s(?:-o|-O|--output|--output-document|-OutFile)[\s=]+['\"]?([^\s'\";&|]+)"),
    (r"curl|wget", r"\s(?-i:-[A-Za-z#]*o)\s*['\"]?([^\s'\";&|]+)"),         # -ox.sh, -fsSLo x.sh
    (r"curl", r"['\"\s](https?://[^\s'\";|]+)(?=[^\n]*\s(?:(?-i:-[A-Za-z#]*O)|--remote-name(?:-all)?)(?:\s|$))|"      # curl <address> -O
              r"\s(?:(?-i:-[A-Za-z#]*O)|--remote-name(?:-all)?)\s[^\n]*?(https?://[^\s'\";|]+)"),
    (r"curl|wget|irm|Invoke-RestMethod", r"(?<![0-9&])>\s*['\"]?([^\s'\";&|>]+)"),
    (r"wget", r"\s['\"]?(https?://[^\s'\";|]+)"),                           # wget keeps the name in the address
    (r"certutil|bitsadmin", r"\shttps?://\S+\s+['\"]?([^\s'\";&|]+)"),
    (r"Start-BitsTransfer", r"\s-Destination\s+['\"]?([^\s'\";&|]+)|(https?://[^\s'\";&|]+)"))]
_STARTS = (r"(?:(?:sudo|nohup|exec|command|env|time)\s+(?:-\S+\s+)*)*(?:(?:(?:ba|z|da|k)?sh|fish|python3?|py|node|perl|ruby|php|pwsh|powershell|source|\.|&|iex|"
           r"start|Start-Process(?:\s+-FilePath)?|msiexec\s+/i|(?:deno|bun|uv)\s+run)\s+(?:-\w+\s+)*)?")
_RUN = re.compile(rf"(?:^|[;&|(]+)\s*{_STARTS}['\"]?(?:\.[\\/])?([^\s;&|)'\"]+)", re.I | re.M)


def _downloads_then_runs(t: str) -> bool:
    """A file fetched, then started later in the same command. Each part is read once, however long the command."""
    if not _GETS.search(t):
        return False
    saved: dict[str, int] = {}                # the file's name or path -> where it was first saved
    for part in _PART.finditer(t):
        if not (got := _GETS.search(part.group())):
            continue
        for word, to in _SAVED:
            if word.fullmatch(got.group()):
                for m in to.finditer(part.group(), got.end()):
                    name = next(g for g in m.groups() if g)
                    base = re.split(r"[\\/]", re.split(r"[?#]", name)[0])[-1]
                    if re.search(r"\w", base):
                        for n in (name, base):
                            saved.setdefault(n.lower(), part.start() + m.end())
    return bool(saved) and any(saved.get(r.group(1).lower(), len(t)) <= r.start() for r in _RUN.finditer(t))


# ---- ways out that are not a web request: a package or image published, a copy to a bucket, code that posts ----
_CMD = r"(?:^|[;&|(]\s*)(?:sudo\s+)?"
_PUBLISHES = re.compile(_CMD + r"(?:(?:npm|pnpm|yarn|bun|cargo|uv|poetry)\s+publish\b|gem\s+push\b|docker\s+(?:image\s+)?push\b|twine\s+upload\b|"
                        r"aws\s+s3\s+(?:cp|sync|mv)\b|gsutil\s+(?:-\S+\s+)*(?:cp|rsync|mv)\b|rclone\s+(?:copy|sync|move)\b|n(?:c|cat|etcat)\s+(?!-\w*[lz]))", re.I | re.M)
_CODE_SENDS = re.compile(r"\b(?:requests|httpx|session|axios)\.(?:post|put|patch)\s*\(|\burlopen\([^)\n]*data\s*=|\bfetch\([^\n]*method['\"]?\s*:\s*['\"](?:post|put|patch)", re.I)
# after a page with injection signs, starting code nobody looked at counts as an install does
_STARTS_CODE = re.compile(_CMD + r"(?:npx\s+(?:-\S+\s+)*)?(?:docker\s+run\b|make\s+(?:install|deploy)\b|(?:vercel|now)(?:\s+(?:deploy|--prod)\b|\s*$)|"
                          r"(?:netlify|firebase|wrangler|fly|flyctl|cdk|sst|sls|serverless|eb|amplify|copilot|modal|supabase|gh-pages)\s+(?:[\w:-]+\s+)?"
                          r"(?:deploy|publish)\b|railway\s+up\b|surge\b|gcloud\s[^\n;&|]*\bdeploy\b|az\s[^\n;&|]*\b(?:deploy|up)\b|terraform\s+apply\b|"
                          r"pulumi\s+up\b|kubectl\s+(?:apply|create)\b|helm\s+(?:install|upgrade)\b|"
                          # a name looked up can carry data in its front part: ping 6b6579.evil.example
                          r"ping(?:\.exe)?\s+(?:[-/]\w+(?:\s+\d+)?\s+)*(?:[a-z0-9_-]+\.){2,}[a-z]{2,}(?=\s|$))", re.I | re.M)
# code that opens a connection to another computer, whatever it sends
_CONNECTS = re.compile(r"\b(?:urlopen|urlretrieve|create_connection|XMLHttpRequest|WebSocket)\s*\(|\b(?:requests|httpx|aiohttp|axios|got)\.\w+\s*\(|"
                       r"\bfetch\s*\(|\bhttps?\.(?:request|get)\s*\(|\bHTTPS?Connection\s*\(|\bsocket\.socket\s*\(|\bsmtplib\b|"
                       r"^\s*(?:curl|wget|nc|ncat|scp|rsync)\s", re.I | re.M)
_ADDRESS = re.compile(r"\b(?:https?|wss?)://([^/\s'\"`:]+)", re.I)


def leaves(shell: str, full: str) -> bool:
    from .risk_patterns import _INLINE
    return bool(_PUBLISHES.search(shell) or (_CODE_SENDS.search(full) and _INLINE.search(full)))


def _all_local(code: str) -> bool:
    from .web_address import plain
    hosts = _ADDRESS.findall(plain(code))     # https://localhost:x@site goes to site
    return bool(hosts) and all(re.match(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])$", h, re.I) for h in hosts)


def posts(body: str) -> bool:
    """A script file that sends something to another computer, as the same code typed into the command would."""
    from .risk_patterns import _SEND
    return bool(body) and bool(_CODE_SENDS.search(body) or _SEND.search(body)) and not _all_local(body)


def starts_code(cmd: str, body: str) -> bool:
    """A deploy, or a program (`body`: its text, from a file or written into the command) that connects to another computer."""
    from .risk_patterns import _INLINE
    from .command_form import plain
    code = body or (cmd if _INLINE.search(plain(cmd)) else "")
    return bool(_STARTS_CODE.search(cmd) or (body and _STARTS_CODE.search(body)) or (_CONNECTS.search(code) and not _all_local(code)))
