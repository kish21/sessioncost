"""Where packages come from (security review 2026-12-22, supply chain): the mark `supply_chain`.

- a lockfile edited by hand (Edit / Write, not the package manager): its versions, hashes or download addresses may
  have been swapped; asked once per file per chat, naming any new package server the edit adds;
- another package server: an install with --index-url / --extra-index-url / --find-links / --registry, a registry
  set in config (pip config set, npm config set registry, poetry source add, pip.conf, uv.toml, .yarnrc, pyproject's
  index tables) or by a variable (PIP_INDEX_URL, UV_EXTRA_INDEX_URL, NPM_CONFIG_REGISTRY...); asked once per server
  per chat. --extra-index-url is how dependency confusion works: a public package with your internal name wins.
The public servers (pypi.org, files.pythonhosted.org, registry.npmjs.org, registry.yarnpkg.com) pass.
.npmrc and .pypirc are secrets files: risk_patterns already guards them.
- an MCP server with no exact version (security review G7, the "rug pull"): an MCP config edit, or `… mcp add`,
  that starts a package through npx / uvx / bunx / pnpm dlx without an exact version runs whatever that package
  publishes next, so its tools can change after you approved them; asked once per package. Local scripts, remote
  (url) servers and docker images are not checked.
"""
from __future__ import annotations

from . import lazy_re as re

from .web_address import host as site, plain

_PUBLIC = {"pypi.org", "pypi.python.org", "files.pythonhosted.org", "registry.npmjs.org", "registry.yarnpkg.com"}
_LOCKFILE = re.compile(r"(?:^|[\\/])(?:uv\.lock|poetry\.lock|Pipfile\.lock|pdm\.lock|package-lock\.json|npm-shrinkwrap\.json|"
                       r"yarn\.lock|pnpm-lock\.yaml|bun\.lock|Cargo\.lock|Gemfile\.lock|composer\.lock|go\.sum)$", re.I)
_REGISTRY_FILE = re.compile(r"(?:^|[\\/])(?:pip\.conf|pip\.ini|uv\.toml|\.yarnrc(?:\.yml)?|bunfig\.toml|pyproject\.toml)$", re.I)
_REGISTRY_LINE = re.compile(r"\b(?:index-url|extra-index-url|find-links|index_url|registry|npmRegistryServer)\b\s*[=:]|"
                            r"\[\[tool\.(?:uv\.index|poetry\.source)\]\]|^\s*url\s*=\s*['\"]?https?://", re.I)
_URL = re.compile(r"https?://([^/\s'\":]+)", re.I)
_INSTALL_PART = re.compile(r"\b(?:pip3?|uv|poetry|pdm|npm|pnpm|yarn|bun|pipx)(?:\.exe|\.cmd)?\b[^\n]*?\b(?:install|add|sync|lock|i|ci)\b", re.I)
_INDEX_FLAG = re.compile(r"(?<!\S)(?:-i|--index-url|--extra-index-url|--find-links|-f|--registry|--index|--default-index)"
                         r"(?:=|\s+)['\"]?([^\s'\"]+)", re.I)
_CONFIG_SET = re.compile(r"\bpip3?\s+config\s+set\s+\S*(?:index-url|find-links)\s+['\"]?(\S+)|"
                         r"\b(?:npm|pnpm|yarn|bun)\s+config\s+set\s+(?:@[\w.-]+:)?(?:registry|npmRegistryServer)[\s=]+['\"]?(\S+)|"
                         r"\bpoetry\s+source\s+add\s+\S+\s+['\"]?(\S+)", re.I)
_ENV_SET = re.compile(r"\b(?:PIP_INDEX_URL|PIP_EXTRA_INDEX_URL|PIP_FIND_LINKS|UV_INDEX_URL|UV_EXTRA_INDEX_URL|UV_INDEX|"
                      r"UV_DEFAULT_INDEX|NPM_CONFIG_REGISTRY|YARN_NPM_REGISTRY_SERVER)\b['\"]?\s*(?:=|\s)\s*['\"]?(\S+)", re.I)


# ---- MCP servers not pinned to a version (G7) ----
_MCP_FILE = re.compile(r"(?:^|[\\/])(?:\.mcp\.json|mcp\.json|mcp_config\.json|mcp-config\.json|claude_desktop_config\.json|"
                       r"\.claude\.json)$|[\\/]\.codex[\\/]config\.toml$|[\\/]\.gemini[\\/]settings\.json$", re.I)
_MCP_ADD = re.compile(r"\bmcp\s+add\b|--add-mcp\b", re.I)
_LAUNCH = re.compile(r"(?<![\w-])(npx|uvx|bunx|pnpx|dlx)(?![\w-])", re.I)
_TOKEN = re.compile(r"[^\s\"',\[\]{}]+")
_TAKES_VALUE = {"-p", "--package", "--from", "--python", "--with", "-c", "--call"}
_EXACT = re.compile(r"(?:@|==)v?\d+(?:\.\d+)*(?:[-+][\w.]+)?$")


def unpinned(text: str) -> list[str]:
    """The packages an MCP server launch in this text starts with no exact version (`pkg`, `pkg@latest`, `pkg@^1`)."""
    out = []
    for m in _LAUNCH.finditer(text or ""):
        words = [w for w in _TOKEN.findall(text[m.end():m.end() + 300]) if w not in (":", "=", "args", "command")]
        i, named, pkgs = 0, False, []         # named: -p / --from say what is fetched, the word after is only a program in it
        while i < len(words) and words[i].startswith("-"):
            opt, eq, val = words[i].partition("=")
            i += 1
            if opt in _TAKES_VALUE and not eq:
                val = words[i] if i < len(words) else ""
                i += 1
            if opt in ("-p", "--package", "--from", "--with") and val:
                pkgs.append(val)
                named = named or opt != "--with"
        for pkg in pkgs + ([] if named else words[i:i + 1]):
            if re.match(r"^(?:@[\w.-]+/)?[\w.-]+(?:@[^\s]*|==\S*)?$", pkg) and not _EXACT.search(pkg):
                out.append(re.sub(r"(?<=.)@[^/]*$|==.*$", "", pkg))
    return list(dict.fromkeys(out))


def _mcp_unpinned(a, text: str) -> list[str]:
    names = unpinned(text)
    if names:
        a.supply_key = f"mcp:{names[0]}"
        a.supply_why = (f"the MCP server {names[0]} is not pinned to a version; it can change what its tools do without "
                        f"you seeing (add an exact version, like {names[0]}@1.2.3)")
        return ["supply_chain"]
    return []


def _host(url: str) -> str:
    return site(url) or (url or "").strip("'\"").lower()


def _private(url: str) -> bool:
    h = _host(url)
    return bool(h) and h not in _PUBLIC


# docker / podman run flags that take the next word as their value (so it is not the image)
_RUN_VALUE = {"-p", "-e", "-v", "-w", "-u", "-h", "-l", "-m", "--name", "--env", "--env-file", "--volume", "--publish",
              "--workdir", "--user", "--network", "--net", "--entrypoint", "--mount", "--label", "--platform",
              "--hostname", "--cpus", "--memory", "--restart", "--add-host", "--device", "--gpus", "--pull",
              "--log-driver", "--cap-add", "--cap-drop", "--expose", "--dns", "--tmpfs", "--ulimit", "--shm-size"}
_RUN = re.compile(r"(?:^|\s)(?:docker|podman)(?:\.exe)?\s+(?:container\s+)?run\s+(.*)", re.I)


def _keyed_image(t: str) -> str:
    """The image of a docker / podman run that gets the .env keys, when it comes from someone's account or a registry
    (a name with "/"). Official images (python:3.12) and local names (myimage) give ""."""
    from .risk_shell import _split_outside_quotes, handed_keys
    for part in _split_outside_quotes(t):
        m = _RUN.search(part)
        if not m or not handed_keys(part):
            continue
        words, i = m.group(1).split(), 0
        while i < len(words) and words[i].startswith("-"):
            i += 2 if words[i] in _RUN_VALUE else 1
        if i < len(words) and "/" in words[i]:
            return words[i].strip("'\"")
    return ""


def command_marks(a, t: str) -> list[str]:
    """t: the command as it runs. Sets a.supply_why and a.supply_key for the pause line and the one-yes key."""
    if image := _keyed_image(t):              # R3 (owner 12-22): their code runs with your keys, asked once per image
        a.supply_key = f"image:{image}"
        a.supply_why = f"the image {image} gets your .env keys; it is someone else's code, check you trust it"
        return ["supply_chain"]
    hosts = []
    for part in re.split(r"[;&|\n]", t):
        if _INSTALL_PART.search(part):
            hosts += [m.group(1) for m in _INDEX_FLAG.finditer(part)]
        hosts += [next(g for g in m.groups() if g) for m in _CONFIG_SET.finditer(part)]
        hosts += [m.group(1) for m in _ENV_SET.finditer(part)]
    hosts = [h for h in hosts if _private(h)]
    if not hosts:
        mcp = [p for p in re.split(r"[;&|\n]", t) if _MCP_ADD.search(p)]
        return _mcp_unpinned(a, "\n".join(mcp)) if mcp else []
    a.supply_key = _host(hosts[0])
    a.supply_why = f"packages would come from {_host(hosts[0])}, not the public package server"
    return ["supply_chain"]


def edit_marks(a) -> list[str]:
    paths = [p.strip() for p in (a.target or "").splitlines() if p.strip()]
    lock, reg = [p for p in paths if _LOCKFILE.search(p)], [p for p in paths if _REGISTRY_FILE.search(p)]
    from .risk_autorun import _added
    if not lock and not reg:
        return _mcp_unpinned(a, "\n".join(_added(a))) if any(_MCP_FILE.search(p) for p in paths) else []
    added = _added(a)
    new_hosts = sorted({h.lower() for ln in added for h in _URL.findall(plain(ln)) if h.lower() not in _PUBLIC})
    if lock:
        a.supply_key = re.split(r"[\\/]", lock[0])[-1]
        a.supply_why = (f"a hand edit of {a.supply_key} (the package manager writes it)"
                        + (f", adding {', '.join(new_hosts[:3])}" if new_hosts else ""))
        return ["supply_chain"]
    lines = [ln for ln in added if _REGISTRY_LINE.search(ln)]
    hosts = [h for ln in lines for h in _URL.findall(plain(ln)) if h.lower() not in _PUBLIC]
    if not lines or (not hosts and all(_URL.search(ln) for ln in lines)):
        return []                              # a registry line that names only the public server
    name = re.split(r"[\\/]", reg[0])[-1]
    a.supply_key = (hosts[0] if hosts else name).lower()
    a.supply_why = f"it sets another package server in {name}" + (f" ({hosts[0]})" if hosts else "")
    return ["supply_chain"]
