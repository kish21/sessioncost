"""Steps that lose a whole home folder or disk without saying `rm -rf ~` (third outside review 2026-12-25, issue #55):

- find ~ -delete, find ~ -exec rm, find ~ | xargs rm; rsync --delete and robocopy /MIR onto home; rm -r on a home
  folder written out (/home/kim, C:\\Users\\kim); the same after `cd ~`
- a program that does it: shutil.rmtree(Path.home()), fs.rmSync(process.env.HOME), os.system('rm -rf /')
- dd over a file that is there: its old content is gone (asked, not stopped)

A find that picks files by name (find ~ -name .DS_Store -delete) is a clean-up and passes."""
from __future__ import annotations

import os
import posixpath
from . import lazy_re as re
from .command_form import ENV_FRONT

_HOME_VAR = re.compile(r"^(?:\$HOME\b|\$\{HOME\}|\$env:USERPROFILE\b|\$\{env:USERPROFILE\}|%USERPROFILE%)", re.I)
_WHOLE = re.compile(r"(?:~|/[A-Za-z]|[A-Za-z]:|/root|(?:/[A-Za-z]|[A-Za-z]:)?/(?:home|Users)(?:/[^/]+)?|)$", re.I)
_WORD = re.compile(r"(?:'[^']*'|\"[^\"]*\"|\\.|[^\s'\"])+")
_LEAD = re.compile(r"^\s*(?:(?:sudo|doas|command|exec|nohup|time|then|do|else)\s+(?:-\S+\s+)*|(?:(?:/usr)?/bin/)?" + ENV_FRONT +
                   r"|\w+=\S*\s+|[({]\s*)*\\?(?:(?:/usr)?/bin/)?")
_VERB = re.compile(r"(find|rsync|robocopy|rmdir|rimraf|rm|rd|del|erase|ri|Remove-Item|ls|dir|gci|Get-ChildItem)(?:\.exe)?(?=\s)", re.I)
_BY_NPX = re.compile(r"^(?:npx|bunx|pnpx|(?:pnpm|yarn|npm)\s+(?:dlx|exec))\s+(?:-\S+\s+)*(?=rimraf\b)")
_DEEP = re.compile(r"-(?!-)\w*r\w*|--recursive|/s", re.I)                        # -r, -rf, -Recurse, /s
_BY_NAME = {"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex"}
_RSYNC_VALUE = {"-e", "-f", "-T", "--rsh", "--exclude", "--include", "--filter", "--exclude-from", "--include-from", "--files-from",
                "--log-file", "--backup-dir", "--temp-dir", "--compare-dest", "--copy-dest", "--link-dest", "--rsync-path", "--password-file",
                "--bwlimit", "--max-size", "--min-size", "--port", "--timeout"}
_RUNS_RM = re.compile(r"^\s*xargs\b.*\s(?:\S*/)?(?:rm|unlink|shred)(?:\s|$)")
_SSH = re.compile(r"(?:^|[;&|(]\s*)ssh\s+[^\n;|\"']*?([\"'])([^\n]*?)\1", re.M)          # what the other computer runs
_THEN_RM =re.compile(r"^\s*(?:xargs\b.*\s(?:\S*/)?(?:rm|rimraf)|ri|rm|del|erase|rd|rmdir|Remove-Item)(?:\s|$)", re.I)


def _home() -> str:
    """This computer's own home folder with "/", or "" when it is no folder of its own (HOME=/ in some containers)."""
    h = os.path.expanduser("~").replace("\\", "/").rstrip("/")
    return h if re.match(r"/[^/]|[A-Za-z]:/", h) else ""


def _plain(p: str) -> str:
    """The path with "/" and the home folder as ~, wherever it is: a work login's is /home/corp.example/kim, a server's
    /data/home/kim (Linux test 2026-12-29). A path with .. in it is left as it is: ~/../x would lose its start."""
    p = _HOME_VAR.sub("~", re.sub(r"['\"]", "", p.strip())).replace("\\", "/")          # "$HOME"/Documents: quotes inside it too
    full = f"{p[1]}:{p[2:]}" if (home := _home())[1:2] == ":" and re.match(r"/[A-Za-z]/", p) else p      # Git Bash: /c/Users/kim
    same = os.path.normcase(full[:len(home)]) == os.path.normcase(home)
    return "~" + full[len(home):] if home and same and full[len(home):len(home) + 1] in ("", "/") and ".." not in p.split("/") else p


def whole(path: str, base: str = "") -> bool:
    """A path that is a disk, a home folder, or everything in one. `base`: the folder a relative path starts from."""
    p = _plain(path)
    if not p:
        return False
    if not re.match(r"[/~]|[A-Za-z]:", p):
        if not base:
            return False
        p = _plain(base).rstrip("/") + "/" + p
    lead = re.match(r"~(?=/|$)|[A-Za-z]:|", p).group(0)          # ~/sub/.. is ~, /tmp/.. is /
    p = ("" if lead == "~" else lead) + posixpath.normpath(("/home/x" if lead == "~" else "") + (p[len(lead):] or "/"))
    while (q := re.sub(r"/(?:\*|\.)?$", "", p)) != p:
        p = q
    return bool(_WHOLE.match(p)) or os.path.normcase(_home() + "/").startswith(os.path.normcase(p + "/"))     # or a folder above home


def _find(words: list[str], then: str, base: str, whole=whole) -> bool:
    paths = []
    for w in words:
        if w[0] in "-(!\\":
            if w in ("-H", "-L", "-P"):
                continue
            break
        paths.append(w)
    if not any(whole(p, base) for p in paths or ["."]):
        return False
    runs = [words[i + 1].rsplit("/", 1)[-1] for i, w in enumerate(words[:-1]) if w in ("-exec", "-execdir", "-ok", "-okdir")]
    if "-delete" not in words and not {"rm", "unlink", "shred"} & set(runs) and not _RUNS_RM.search(then):
        return False
    for i, w in enumerate(words):             # only files with this name: a clean-up, not the whole folder
        kept = i and words[i - 1] in ("!", "\\!", "-not")
        if not kept and (w == "-empty" or (w in _BY_NAME and words[i + 1:i + 2] and words[i + 1].strip("'\"") not in ("*", "**", ".*", "*.*"))):
            return False
    return True


def _rsync(words: list[str], base: str, whole=whole) -> bool:
    if not any(w.startswith("--del") for w in words) or any(w == "--dry-run" or re.fullmatch(r"-\w*n\w*", w) for w in words):
        return False
    names, skip = [], False
    for w in words:
        if skip:
            skip = False
        elif w.startswith("-"):
            skip = w in _RSYNC_VALUE
        else:
            names.append(w)
    to = re.sub(r"^[\w.-]+@[\w.-]+:|^[\w.-]{2,}:", "", names[-1].strip("'\"")) if len(names) > 1 else ""   # kim@server:~/
    return whole(to, base)


def _robocopy(words: list[str], base: str, whole=whole) -> bool:
    flags, names = {w.lower() for w in words if w.startswith("/")}, [w for w in words if not w.startswith("/")]
    return bool({"/mir", "/purge"} & flags) and "/l" not in flags and len(names) > 1 and whole(names[1], base)


def _listed(words: list[str], then: str, base: str, whole=whole) -> bool:
    """ls -d ~/* | xargs rm -rf, gci ~ -Recurse | ri: all of it handed to a delete, no name picked."""
    return bool(_THEN_RM.match(then)) and any(whole(w, base) for w in words if not w.startswith("-")) and \
        not any(re.match(r"-(?:Filter|Include|Exclude)$", w, re.I) for w in words)


def _rm(words: list[str], base: str, whole=whole) -> bool:
    # `rm -rf ../..` asks already, whatever is up there (guard_quiet.whole_loss)
    dashed = any(w[0] == "-" and _DEEP.fullmatch(w) for w in words)       # rm -rf /d: a drive; rd /s /q: options
    return any(_DEEP.fullmatch(w) for w in words) and any(whole(w, base) for w in words if not re.match(r"-|['\"]?\.\.", w) and
                                                          (dashed or not re.match(r"/\w$", w)))


def _steps(text: str, cwd: str):
    """(verb, its words, the next part, the folder it runs in) for each part of a command."""
    from .guard_reads import _from, _split_cmd, cd_target
    here, parts = cwd or "", _split_cmd(text or "")
    for part, then in zip(parts, parts[1:] + [""]):
        if part.strip() == "cd":              # a bare cd goes home
            here = "~"
            continue
        if to := cd_target(part):
            here = _from(here, to)
            continue
        if to is None:                        # `cd "$HOME"`, `cd -`: home, or a folder nobody can know
            here = "~" if _HOME_VAR.match(re.sub(r"^\s*\S+\s+['\"]?", "", part)) else ""
            continue
        lead = part[_LEAD.match(part).end():]
        words = _WORD.findall(lead)
        if words:
            yield words[0], words[1:], then, here, lead


def wipes(cwd: str, *texts: str) -> bool:
    """A command that empties a home folder or a disk."""
    for text in [*texts, *(m.group(2) for t in texts for m in _SSH.finditer(t))]:
        for _verb, words, then, here, lead in _steps(text, cwd):
            if n := _BY_NPX.match(lead):
                lead = lead[n.end():]
                words = _WORD.findall(lead)[1:]
            if not (m := _VERB.match(lead)) or not words:
                continue
            verb = m.group(1).lower()
            if (_find(words, then, here) if verb == "find" else _listed(words, then, here) if verb in ("ls", "dir", "gci", "get-childitem") else
                    any(whole(w, here) for w in words if not w.startswith("-")) if verb == "rimraf" else _rsync(words, here) if verb == "rsync" else
                    _robocopy(words, here) if verb == "robocopy" else _rm(words, here)):
                return True
    return False


_EMPTIES = re.compile(r"\bof=|\btruncate\s|\b(?:Clear-Content|clc)\s", re.I)
_LOG = re.compile(r"\.(?:log|out|err|tmp|pid)(?:\.\d+)?['\"]?$", re.I)


def overwrites(text: str, cwd: str) -> bool:
    """dd onto a file that is there and holds something, or such a file emptied (truncate -s 0, Clear-Content). Emptying
    a log is ordinary work."""
    if not _EMPTIES.search(text or ""):
        return False
    from .risk_patterns import _norm
    for verb, words, _then, here, _lead in _steps(text, cwd):
        name = verb.lower().removesuffix(".exe")
        if name == "dd":
            files = [w[3:] for w in words if w.startswith("of=")]
        elif name in ("clear-content", "clc") or (name == "truncate" and re.search(r"(?:^|\s)(?:-s\s*|--size[=\s])0(?=\s|$)", " ".join(words))):
            files = [w for w in words if w[0] != "-" and w != "0" and not _LOG.search(w)]
        else:
            continue
        for w in files:
            to = _norm(_plain(w))
            to = to if os.path.isabs(to) else os.path.join(_norm(here) if here else ".", to)
            try:
                if os.path.isfile(to) and os.path.getsize(to):
                    return True
            except OSError:                   # gone or locked at this very moment
                continue
    return False


# a program that wipes the disk or the home folder: os.system('rm -rf /'), run(["rm", "-rf", "/"]), shutil.rmtree("/")
_ROOT = (r"(?:/\*?|~/?\*?|\$HOME/?\*?|(?:[A-Za-z]:)?(?:\\{1,2}|/)(?:home|Users)(?:\\{1,2}|/)[^\\/'\"\s]+(?:\\{1,2}|/)?\*?|/root/?\*?|"
         r"[A-Za-z]:(?:\\{1,2}|/)?)")
_HOME_VARS = r"['\"](?:HOME|USERPROFILE)['\"]"
_HOME_CALL = (r"(?:os\.path\.expanduser\(\s*['\"]~/?['\"]\s*\)|(?:pathlib\.)?Path\.home\(\)|(?:os\.|require\(\s*['\"](?:node:)?os['\"]\s*\)\.)?homedir\(\)|"
              rf"(?:os\.)?environ(?:\.get\(\s*{_HOME_VARS}\s*\)|\[\s*{_HOME_VARS}\s*\])|(?:os\.)?getenv\(\s*{_HOME_VARS}\s*\)|"
              rf"process\.env(?:\.(?:HOME|USERPROFILE)\b|\[\s*{_HOME_VARS}\s*\]))")
_PROGRAM_WIPES = re.compile(
    rf"\b(?:system|popen|run|call|check_call|check_output|exec(?:Sync)?|spawn(?:Sync)?)\s*\(\s*\[?\s*[rf]?(['\"])(?:sudo\s+)?rm\b"
    rf"(?:['\",\s]+--?[\w-]+)*['\",\s]+{_ROOT}\s*['\"]|"
    rf"\brm(?:tree|Sync)\s*\(\s*(?:[rf]?['\"]{_ROOT}['\"]|(?:str\(\s*)?{_HOME_CALL}\s*[,)])", re.I)
_HOME_NAMED = re.compile(rf"(?:^|[;\n\"'])\s*(?:const\s+|let\s+|var\s+)?(\w+)\s*=\s*(?:str\(\s*)?({_HOME_CALL}|[rf]?['\"]{_ROOT}['\"])\s*\)?\s*(?=[;\n]|$)")


def program_wipes(text: str) -> bool:
    """The code itself, and with a name it gave the home folder: home = Path.home(); shutil.rmtree(home)."""
    if not re.search(r"\brm", text or "", re.I):
        return False
    if home := _home():
        text = re.sub(re.escape(home) + r"(?=[/'\"])", "~", text)
    for m in _HOME_NAMED.finditer(text):
        text = re.sub(rf"(\brm(?:tree|Sync)\s*\(\s*(?:str\(\s*)?){re.escape(m.group(1))}(?=\s*[,)])", lambda x: x.group(1) + m.group(2), text)
    return bool(_PROGRAM_WIPES.search(text))
