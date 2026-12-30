"""The project leaves this computer: a folder or file copied to another computer or a bucket, a package, image, gist or
release published, a public repo made from this folder, a push to a remote the agent itself just set (eleventh review
2026-12-26). Asked once for each exact step; copying in, a local copy, a dry run and this computer's own addresses pass.

Here too: data hidden in a web address or in the name a ping looks up, asked after a key was seen."""
from __future__ import annotations

from . import lazy_re as re

_LOCAL = r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])"
_IS_LOCAL = re.compile(rf"^(?:\w+://)?(?:[^\s/@]*@)?{_LOCAL}(?:[:/]|$)", re.I)
_REMOTE = re.compile(r"^(?:rsync|scp)://|^[\w.@%+$\{\}\[\]-]{2,}:(?!//)")          # host:path, not C:\path
_LEAD = re.compile(r"^(?:sudo|doas|time|nohup|env|command|exec|then|do|else|npx|bunx|uvx|pnpx|cross-env|\w+=.*)$")
_VALUED = {"rsync": {"-e", "--rsh", "--exclude", "--include", "--exclude-from", "--include-from", "--files-from", "--filter", "-f",
                     "--password-file", "--port", "--bwlimit", "-T", "-B"},
           "scp": {"-P", "-i", "-o", "-F", "-l", "-c", "-J", "-S", "-D", "-X"}}
_CLOUD_VALUED = {"--region", "--profile", "--exclude", "--include", "--acl", "--endpoint-url", "--storage-class", "--sse",
                 "--content-type", "--cache-control", "--metadata", "--config", "--transfers", "--checkers", "-x", "-h", "-o"}
# options that may stand before the word that says what is done, with a value of their own: docker --context x push
_BEFORE_VERB = {"gcloud": {"--project", "--account", "--configuration", "--format", "--verbosity", "--impersonate-service-account"},
                "gh": {"-R", "--repo", "--hostname"}, "az": {"--subscription", "-o", "--output", "--query"},
                "docker": {"--context", "-c", "-H", "--host", "--config", "-l", "--log-level"}, "podman": {"-c", "--connection", "--url", "--log-level"},
                **{k: {"--registry", "--prefix", "-w", "--workspace", "--userconfig", "--tag", "--access", "--otp", "-C", "--dir", "--cwd", "--filter"}
                   for k in ("npm", "pnpm", "yarn", "bun")}}
_PUBLISHERS = {"npm", "pnpm", "yarn", "bun", "cargo", "uv", "poetry", "hatch", "flit", "vsce", "ovsx", "lerna", "changeset", "jsr", "pdm"}
_HANDED_ON = re.compile(r"\|\s*(?:sudo\s+)?(?:(?:ssh|nc|ncat|netcat)(?:\.exe)?)\s+([^\n;&|]*)|"
                        r"(?:^|[;&|(\n]\s*)(?:nc|ncat|netcat)(?:\.exe)?\s+([^\n;&|<]*)<(?!<)", re.I)
_SFTP_PUT = re.compile(r"\b(?:sftp|lftp|ftp)\b[^\n]*\bm?put\b|\bm?put\b[^\n]*\|\s*(?:sftp|lftp|ftp)\b", re.I)
_TO_LOCAL = re.compile(rf"(?:^|[\s@]){_LOCAL}(?:\s|$)|(?:^|\s)-\w*[lz]", re.I)      # nc -l listens, nc -z only knocks
_READS = r"(?:cat|type|base64|head|tail|gc|Get-Content|xxd|tar|zip|gzip|git\s+(?:diff|log|show))\b"
_IN_ADDRESS = re.compile(rf"https?://(?!{_LOCAL}[:/])[^\s'\"$`]*(?:\$\(|`)\s*{_READS}", re.I)


def _positional(words: list[str], valued: set[str], cluster: str = "") -> list[str]:
    out, skip = [], False
    for w in words:
        if skip:
            skip = False
        elif w.startswith("-") and len(w) > 1:
            skip = w in valued or bool(cluster and re.fullmatch(rf"-[A-Za-z]*[{cluster}]", w))
        elif not re.match(r"\d?>", w):
            out.append(w)
    return out


def _to(words: list[str], there: str) -> bool:
    """`cp <from> <to>` to a bucket (`there`), from this computer."""
    pos = _positional(words, _CLOUD_VALUED)
    return len(pos) > 1 and bool(re.match(there, pos[1])) and not re.match(there, pos[0])


def _part_sends(words: list[str], private_too: bool) -> bool:
    while words and (_LEAD.match(words[0]) or (len(words) > 1 and words[0].startswith("-"))):
        words = words[1:]
    if re.fullmatch(r"(?:.*[\\/])?(?:python[\d.]*|py)(?:\.exe)?", words[0] if words else "", re.I) and words[1:2] == ["-m"]:
        words = words[2:]                                      # python -m twine upload
    if not words:
        return False
    cmd, rest = re.sub(r"\.(?:exe|cmd)$", "", re.split(r"[\\/]", words[0])[-1].lower()), words[1:]
    if "--dry-run" in rest or "--help" in rest or (cmd == "rsync" and any(re.fullmatch(r"-[A-Za-z]*n[A-Za-z]*", w) for w in rest)):
        return False
    verbs = _positional(rest, _BEFORE_VERB[cmd]) if cmd in _BEFORE_VERB else [w for w in rest if not w.startswith("-")]
    first, two = (verbs or [""])[0], " ".join(verbs[:2])
    if cmd in ("scp", "pscp", "rsync"):
        pos = _positional(rest, _VALUED["rsync" if cmd == "rsync" else "scp"], "ef" if cmd == "rsync" else "")
        return len(pos) > 1 and bool(_REMOTE.match(pos[-1])) and not _IS_LOCAL.match(pos[-1])
    if cmd == "aws" and "s3" in rest:
        at = rest.index("s3") + 1
        return rest[at:at + 1] in (["cp"], ["sync"], ["mv"]) and _to(rest[at + 1:], r"s3://")
    if cmd == "aws":
        return "put-object" in rest
    if cmd == "gsutil" or (cmd == "gcloud" and first == "storage"):
        at = next((i for i, w in enumerate(rest) if w in ("cp", "rsync", "mv")), None)
        return at is not None and _to(rest[at + 1:], r"gs://")
    if cmd == "rclone":
        at = next((i for i, w in enumerate(rest) if w in ("copy", "copyto", "sync", "move", "moveto")), None)
        return at is not None and _to(rest[at + 1:], r"[\w-]{2,}:")
    if cmd == "az":
        return first == "storage" and any(re.match(r"upload|sync$", w) for w in verbs)
    if cmd == "azcopy":
        return first in ("copy", "cp", "sync") and _to(rest[1:], r"['\"]?https://")
    if cmd in ("s3cmd", "s5cmd"):
        return first == "put" or (first in ("sync", "cp") and _to(rest[rest.index(first) + 1:], r"s3://"))
    if cmd in _PUBLISHERS and (first == "publish" or two == "npm publish"):
        return not any(re.search(rf"//{_LOCAL}", w) for w in rest)
    if cmd in ("docker", "podman", "buildah", "nerdctl"):
        if first == "push" or two in ("image push", "compose push"):
            return not any(_IS_LOCAL.match(w) for w in verbs[1:])
        return "build" in verbs[:2] and "--push" in rest
    if cmd == "gh":
        if two == "repo create":
            here = "--push" in rest or any(re.match(r"--source\b|-s$", w) for w in rest)
            return private_too or (here and "--private" not in rest)
        if two == "repo edit":
            return bool(re.search(r"--visibility[\s=]+(?:public|internal)\b", " ".join(rest)))
        return two in ("gist create", "release create", "release upload") or (two == "gist edit" and bool({"-a", "--add"} & set(rest)))
    return (cmd, first) in {("gem", "push"), ("twine", "upload"), ("helm", "push"), ("croc", "send"), ("wormhole", "send"), ("ipfs", "add")} or \
        (cmd, two) in {("dotnet", "nuget push"), ("glab", "snippet create")} or (cmd == "nuget" and first == "push")


def _only_says(text: str, before: str) -> bool:
    """`echo PING | nc host 80`: a few typed words, no file of yours."""
    return bool(re.match(r"\s*(?:echo|printf)\b", re.split(r"[\n;&|]", before)[-1])) and not re.search(rf"(?:\$\(|`)\s*{_READS}|<", text)


_TOKEN = re.compile(r"(?:\"[^\"]*\"|'[^']*'|[^\s\"'])+")


def sends_project(cmd: str, private_too: bool = False) -> bool:
    """A step of this command copies files of this computer elsewhere, or publishes them. `private_too`: also a new
    repo of the user's own that stays private (counted after a key was seen)."""
    from .risk_patterns import _QUOTED
    from .risk_shell import _shell_part, _split_outside_quotes
    from .risk_patterns import _inner_cmds
    own = _shell_part(cmd)
    for text in [own, *(_shell_part(i) for i in _inner_cmds(own))]:            # bash -c "...": the inner command too
        for p in _split_outside_quotes(text):
            if _part_sends([re.sub(r"['\"]", "", w) for w in _TOKEN.findall(p.strip(" \t({)}"))], private_too):
                return True
        bare = _QUOTED.sub(" x ", text)       # quoted text only mentions things
        if _SFTP_PUT.search(bare) or any(not _TO_LOCAL.search(m.group(1) or m.group(2) or "") and not _only_says(text, bare[:m.start()])
                                         for m in _HANDED_ON.finditer(bare)):
            return True
    return bool(_IN_ADDRESS.search(own))


# ---- a push to a remote the agent set in this chat ----
_SETS_REMOTE = re.compile(r"\bgit(?:\.exe)?\s+(?:-[cC]\s+\S+\s+)*(?:remote\s+(?:add|set-url)\s+(?:(?:-[tm]\s+\S+|-\S+)\s+)*([\w./-]+)\s+(\S+)|"
                          r"config\s+(?:--\w+\s+)*remote\.([\w./-]+?)\.(?:push)?url\s+(\S+))", re.I)


def note_remotes(st: dict, a, cwd: str) -> None:
    """Remember each remote this step sets to an address the repo did not have."""
    if a.kind != "command" or "git" not in (a.target or ""):
        return
    from .command_form import plain
    from .guard_checks import _git_remotes, no_login
    from .risk_shell import _unquote
    for m in _SETS_REMOTE.finditer(_unquote(plain(a.target))):
        name, url = m.group(1) or m.group(3), (m.group(2) or m.group(4)).strip("'\";")
        if re.search(r"://|^[\w.-]+@[\w.-]+:", url) and not url.startswith("file:") and url not in _git_remotes(cwd).values():
            st["remotes"] = {**(st.get("remotes") or {}), name: no_login(url)}


def pushes_to_new(st: dict, a) -> str:
    """The address of a remote set in this chat that this step pushes to ('' when none)."""
    from .risks import push_targets
    new = st.get("remotes") or {}
    return next((new[d or "origin"] for d in push_targets(a.target or "") if (d or "origin") in new), "") if new else ""


# ---- after a key was seen: data in the address itself, or in the name that is looked up ----
_FILLED = re.compile(rf"https?://(?!{_LOCAL}[:/])[^\s'\"$`]*(?:\$\(|`|\$\{{?\w)|"
                     r"\b(?:curl|wget|iwr|irm)(?:\.exe)?\s+(?:-\S+\s+)*['\"]?(?:[\w-]+\.)+[a-z]{2,}/[^\s'\"$`]*(?:\$\(|`|\$\{?\w)", re.I)
_LOOKS_UP = re.compile(r"(?:^|[;&|(\n]\s*)(?:sudo\s+)?(?:ping6?|tracert|traceroute|host|nslookup|dig|Resolve-DnsName|Test-Connection|Test-NetConnection)"
                       r"(?:\.exe)?\s([^\n;&|]*)", re.I)
_NAME = re.compile(r"(?:^|\s)['\"]?(?!www\.)(?:[a-z0-9_-]+\.){2,}[a-z]{2,}\.?['\"]?(?=\s|$)|\$\(|`|\$\{?\w", re.I)


def data_in_name(a) -> bool:
    from .risk_shell import _shell_part
    t = _shell_part(a.target or "")           # not the text of a document it writes
    return a.kind == "command" and bool(_FILLED.search(t) or any(_NAME.search(m.group(1)) for m in _LOOKS_UP.finditer(t)))
