"""Is another package registry than the public one set in a config file (.npmrc, pip.conf, uv.toml, pyproject.toml ...)?
Then a package's name may be a private one, and guard_fresh.py must not send it to the public registry.

Only the lines that name a registry are looked at; a login token beside them is never kept. A file that is there but can't be
read counts as naming one: when in doubt, no name is sent."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import lazy_re as re

MAX_BYTES = 1024 * 1024
_PROJECT = {"js": (".npmrc", ".yarnrc", ".yarnrc.yml", "bunfig.toml"),
            "py": ("uv.toml", "pyproject.toml", "pip.conf", "pip.ini", ".venv/pip.conf", ".venv/pip.ini",
                   "venv/pip.conf", "venv/pip.ini")}
_NPM_LINE = re.compile(r"^\s*registry\s*=\s*(\S.*)$", re.I)                   # not @scope:registry: scoped names are never sent
_YARN_LINE = re.compile(r"^(?:registry\s+|npmRegistryServer\s*:\s*)(\S.*)$")
_PIP_LINE = re.compile(r"^\s*(?:(?:extra[-_])?index[-_]url|(find[-_]links))\s*[=:]\s*(.*)$", re.I)
_PIP_NONE = re.compile(r"^\s*no[-_]index\s*[=:]\s*(?:1|true|yes|on)\s*$", re.I)
_TOML_TABLE = re.compile(r"^\s*\[\[?\s*([^\[\]]+?)\s*\]\]?\s*(?:#.*)?$")
_TOML_LINE = re.compile(r"^\s*([\w.\"'-]+)\s*=\s*(.*)$")
# the full name of a key that sets a registry; group 1: a folder or page of packages, never the public registry
_TOML_KEY = {
    "uv.toml": re.compile(r"(?:pip\.)?(?:(?:extra-)?index-url|(find-links))|index(?:\.url)?"),
    "pyproject.toml": re.compile(r"tool\.uv\.(?:(?:pip\.)?(?:(?:extra-)?index-url|(find-links))|index(?:\.url)?)|"
                                 r"tool\.poetry\.source(?:\.url)?"),
    "bunfig.toml": re.compile(r"install\.registry(?:\.url)?"),
}
_STRING = re.compile(r"\"([^\"]*)\"|'([^']*)'")
_URL_FIELD = re.compile(r"\burl\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


def user_files(eco: str) -> list[Path]:
    """The config files of this user and this computer that npm, yarn, pnpm and bun, or pip and uv, read."""
    env, home = os.environ.get, Path.home()
    config = Path(env("XDG_CONFIG_HOME") or home / ".config")
    roaming, shared = env("APPDATA"), env("PROGRAMDATA")
    if eco == "js":
        out = [env("NPM_CONFIG_USERCONFIG") or env("npm_config_userconfig") or home / ".npmrc",
               env("NPM_CONFIG_GLOBALCONFIG") or env("npm_config_globalconfig"),
               *(Path(p, "etc", "npmrc") for p in (env("NPM_CONFIG_PREFIX"), env("npm_config_prefix"), roaming and Path(roaming, "npm"),
                                                   "/usr/local", "/opt/homebrew", "/usr") if p),
               home / ".yarnrc", home / ".yarnrc.yml", home / ".bunfig.toml", config / ".bunfig.toml", config / "pnpm" / "rc",
               home / "Library" / "Preferences" / "pnpm" / "rc",
               env("LOCALAPPDATA") and Path(env("LOCALAPPDATA"), "pnpm", "config", "rc")]
    else:
        name = "pip.ini" if os.name == "nt" else "pip.conf"
        out = [env("PIP_CONFIG_FILE"), env("UV_CONFIG_FILE"), config / "pip" / name, home / ".pip" / "pip.conf", home / "pip" / "pip.ini",
               home / "Library" / "Application Support" / "pip" / "pip.conf", "/Library/Application Support/pip/pip.conf",
               "/etc/pip.conf", "/etc/xdg/pip/pip.conf", config / "uv" / "uv.toml", "/etc/uv/uv.toml", "/etc/xdg/uv/uv.toml",
               *(Path(p, "pip", "pip.ini") for p in (roaming, shared) if p), *(Path(p, "uv", "uv.toml") for p in (roaming, shared) if p),
               *(Path(p, name) for p in (env("VIRTUAL_ENV"), env("CONDA_PREFIX"), sys.prefix) if p)]
    return [Path(p) for p in out if p and str(p) != os.devnull]


def _project_files(eco: str, folder: str) -> list[Path]:
    """The config files in the folder and those above it, up to your home folder (that one's are in user_files)."""
    if os.name == "nt":                       # Git Bash: cd /c/work/app
        folder = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:/", folder)
    here, home = Path(os.path.abspath(folder)), Path.home()
    above = []
    for p in here.parents:
        if p == home:
            break
        above.append(p)
    return [p / name for p in (here, *above) for name in _PROJECT[eco]]


def _lines(p: Path) -> list[str] | None:
    """The file's lines; [] when there is no such file, None when it is there but can't be read."""
    try:
        with open(p, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except (FileNotFoundError, NotADirectoryError):
        return []
    except (OSError, ValueError):
        return None if os.path.isfile(p) else []
    if len(data) > MAX_BYTES:
        return None
    code = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"       # PowerShell 5's > writes UTF-16
    return data.decode(code, "replace").splitlines()


def _toml(lines: list[str], keys) -> list[str]:
    """The registry addresses in a TOML file ('' for a folder of packages). Line by line: Python 3.10 has no TOML reader."""
    out, table, depth, folder = [], "", 0, False
    for line in lines:
        if depth <= 0:
            if m := _TOML_TABLE.match(line):
                table = re.sub(r"[\"'\s]", "", m.group(1)) + "."
                continue
            m = _TOML_LINE.match(line)
            known = m and keys.fullmatch(table + re.sub(r"[\"']", "", m.group(1)))
            if not known:
                continue
            folder, line, depth = bool(known.lastindex), m.group(2), 0
        elif line.lstrip().startswith("#"):
            continue
        bare = _STRING.sub("", line).split("#")[0]
        depth += bare.count("[") + bare.count("{") - bare.count("]") - bare.count("}")
        found = _URL_FIELD.findall(line) if re.search(r"\w\s*=", bare) else _STRING.findall(line)
        out += ["" if folder else a or b for a, b in found]
    return out


def _addresses(p: Path, lines: list[str]) -> list[str]:
    """The registries the file names ('' for one that is never public: a folder of packages, or no registry at all)."""
    if p.name.endswith(".toml"):
        return _toml(lines, _TOML_KEY.get(p.name.lstrip("."), _TOML_KEY["uv.toml"]))       # UV_CONFIG_FILE may have any name
    if p.name.startswith(".yarnrc"):
        return [m.group(1).strip("\"' ") for x in lines if (m := _YARN_LINE.match(x))]
    out, more, folder = [], False, False
    for x in lines:
        if m := _NPM_LINE.match(x):
            out.append(m.group(1).strip("\"' "))
        elif m := _PIP_LINE.match(x):
            more, folder = True, bool(m.group(1))
            out += ["" if folder else w for w in m.group(2).split()]
        elif _PIP_NONE.match(x):
            out.append("")
        elif more and x[:1] in (" ", "\t") and x.strip():             # pip: the next addresses, one on each line
            if not x.lstrip().startswith(("#", ";")):
                out += ["" if folder else w for w in x.split()]
        elif x.strip():
            more = False
    return out


def private(eco: str, folders: list[str], is_public) -> bool:
    """True when a config file for these folders, this user or this computer names a registry that is not the public one."""
    files = [p for f in folders if f for p in _project_files(eco, f)] + user_files(eco)
    for p in dict.fromkeys(files):
        lines = _lines(p)
        if lines is None or any(not is_public(eco, a) for a in _addresses(p, lines)):
            return True
    return False
