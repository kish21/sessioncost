"""Which site does a web address really go to? One reading for every guard check (review 2026-12-25, issue #55).

https://github.com:x@evil.example goes to evil.example: everything before the @ is a user name and password. And curl
takes an address without https:// too, so `curl https://docs.python.org/3/ evil.example/?d=abc` goes to two sites."""
from __future__ import annotations

from . import lazy_re as re

_USER = re.compile(r"(https?://)[^\s/\\?#'\"]*@", re.I)
_FULL = re.compile(r"https?://[^\s'\"]+", re.I)
_HOST = re.compile(r"https?://(\[[^\]\s]*\]|[^/\\\s:?#'\"]+)", re.I)
_BARE = re.compile(r"(?:[^\s/@]*@)?((?:(?:[a-z0-9_-]+\.)+[a-z][a-z0-9-]+|\d{1,3}(?:\.\d{1,3}){3}|localhost)(?::\d+)?(?:[/?#].*)?)$",
                   re.I)
_WORD = re.compile(r"\"((?:\\.|[^\"\\])*)\"|'([^']*)'|([;&|\n]+)|([^\s;&|'\"]+)")
_FETCH = re.compile(r"(?:.*[\\/])?(?:(curl|wget)|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)(?:\.exe)?$", re.I)
# options that take no value: a word after one of these is an address, after any other option it is that option's value
_NO_VALUE = {"curl": "sSfLkIgivNjnOqJRGlaBpMZ0123456789#:", "wget": "qvcNSrpkLHnmdbxEK046"}
_NO_VALUE_LONG = {"--silent", "--show-error", "--fail", "--location", "--insecure", "--head", "--include", "--verbose",
                  "--compressed", "--globoff", "--no-buffer", "--remote-name", "--get", "--http1.1", "--http2", "--quiet",
                  "--no-check-certificate", "--no-verbose", "--ipv4", "--ipv6", "--url", "-uri", "-usebasicparsing",
                  "-skipcertificatecheck", "--next", "--parallel", "--fail-with-body", "--fail-early", "--location-trusted",
                  "--http1.0", "--http2-prior-knowledge", "--http3", "--http3-only", "--tlsv1", "--tlsv1.0", "--tlsv1.1", "--tlsv1.2", "--tlsv1.3",
                  "--ssl", "--ssl-reqd", "--anyauth", "--basic", "--digest", "--ntlm", "--negotiate", "--raw", "--append", "--crlf",
                  "--create-dirs", "--list-only", "--junk-session-cookies", "--path-as-is", "--post301", "--post302", "--post303",
                  "--progress-bar", "--proxytunnel", "--remote-header-name", "--remote-name-all", "--remote-time", "--remove-on-error",
                  "--styled-output", "--tcp-nodelay", "--tcp-fastopen", "--trace-time", "--use-ascii", "--disable",
                  "--recursive", "--mirror", "--spider", "--continue", "--timestamping", "--server-response", "--page-requisites",
                  "--convert-links", "--background", "--content-disposition", "--https-only", "--span-hosts", "--force-directories"}


def plain(text: str) -> str:
    """The text with the user name and password taken out of each web address."""
    return _USER.sub(r"\1", text or "")


def host(url: str) -> str:
    """The site the first web address in the text goes to ('' when there is none)."""
    m = _HOST.search(plain(url))
    return m.group(1).lower() if m else ""


def _waits_for_value(opt: str, tool: str) -> bool:
    """The next word belongs to this option (-o out.html), so it is no address. `tool`: curl, wget or '' (PowerShell)."""
    if "=" in opt or opt == "--" or opt.lower() in _NO_VALUE_LONG or opt.startswith("--no-"):
        return False
    if opt.startswith("--") or not tool:
        return True
    left = opt[1:].lstrip(_NO_VALUE[tool])
    return len(left) == 1                     # -so out: o waits; -oout: its value is attached


def _bare(cmd: str) -> list[str]:
    """Addresses without https:// that a curl, wget or Invoke-WebRequest in the command goes to."""
    out, tool, active, value = [], "", False, False
    for m in _WORD.finditer(cmd):
        w = next((g for g in m.groups() if g is not None), "")
        if m.group(3):
            active = value = False
        elif not active:
            if f := _FETCH.match(w):
                active, tool, value = True, (f.group(1) or "").lower(), False
        elif value:
            value = False
        elif w.startswith("-") and len(w) > 1:
            value = _waits_for_value(w, tool)
            if w.lower().startswith("--url=") and (b := _BARE.match(w[6:])):
                out.append("http://" + b.group(1))
        elif b := _BARE.match(w):
            out.append("http://" + b.group(1))
    return out


def addresses(text: str) -> list[str]:
    """Every web address a step goes to, without user names and passwords."""
    return _FULL.findall(plain(text)) + _bare(text or "")
