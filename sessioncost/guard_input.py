"""Hook input that needs a second look (outside review 2026-12-25, moderate points): files deleted inside a patch, and
input the full check could not read, where the never list still has to hold."""
from __future__ import annotations

import json
import os
import re

_DEL = re.compile(r"^\*\*\* Delete File: (.+?)\s*$", re.M)
_FIELDS = ("command", "cmd", "CommandLine", "input", "Input", "chars", "script_text", "Script")
_PATHS = ("file_path", "path", "AbsolutePath", "Path", "filePath", "target_file")
_IN_PATCH = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.M)
_OPENS = re.compile(r"\b(?:cat|type|less|more|head|tail|bat|gc|Get-Content|base64|xxd|od|strings|cp|copy|Copy-Item|scp|curl)"
                    r"(?:\.exe)?\s[^\n;|&]*", re.I)
_TEXT_IN = re.compile(r'"((?:[^"\\]|\\.)*)"')
_RANK ={"log": 0, "tip": 1, "ask": 2, "deny": 3}


def patch_deletes(patch: str) -> str:
    """The files a patch deletes, as the rm command that does the same ('' for none)."""
    gone = [p.replace('"', "") for p in _DEL.findall(patch)]
    return "rm " + " ".join(f'"{p}"' for p in gone) if gone else ""


# a patch as text no shell runs: in a heredoc (<<'EOF' ... EOF) or PowerShell's @' ... '@, with nothing but patch lines in it
_PATCH_LINES = r"\*\*\* Begin Patch[ \t]*\n(?:(?:\*\*\*|[-+ @])[^\n]*\n|\n)*?\*\*\* End Patch[ \t]*\n"
_PATCH_TEXT = re.compile(rf"(<<-?[ \t]*(['\"]?)(\w+)\2[^\n]*\n)({_PATCH_LINES})(?=\3[ \t]*(?:\n|$))|(@'[ \t]*\n)({_PATCH_LINES})(?='@)")


def patch_rest(cmd: str) -> str:
    """What a command that carries a patch does besides: the command without the patch. A patch in any other form stays in it."""
    def cut(m) -> str:
        # <<EOF without quotes: the shell first runs what stands in $(...) or `...`
        runs = re.findall(r"\$\([^\n]*|`[^\n]*", m.group(4)) if m.group(1) and not m.group(2) else []
        return "".join(x.strip("$(`)") + "\n" for x in runs) + (m.group(1) or m.group(5))
    return _PATCH_TEXT.sub(cut, cmd.replace("\r\n", "\n"))


def decide_all(st: dict, a, cwd: str, also: str | tuple[str, dict], decide) -> tuple[str, list[str], str]:
    """decide() for a step, and for what else it is (`also`: the deletes a patch holds, from patch_deletes, or a (tool,
    arguments) pair): the stricter answer counts, for the step as a whole, so one yes lets all of it through."""
    first = decide(st, a, cwd)
    if not also:
        return first
    from .guard_decide import step_of
    b = step_of(*(("Bash", {"command": also}) if isinstance(also, str) else also), a.id)
    second = decide(st, b, cwd)
    marks = list(dict.fromkeys([*first[1], *second[1]]))
    if _RANK.get(second[0], 0) <= _RANK.get(first[0], 0):
        return first[0], marks, first[2]
    if getattr(b, "allow_rule", None):
        a.allow_rule = b.allow_rule
    return second[0], marks, second[2]


def _elsewhere(a, inp: dict, cwd: str) -> str:
    """The folder a command runs in, when that is not the project's own ('' else)."""
    here = str(inp.get("_dir") or inp.get("cwd") or "")
    if a.kind != "command" or a.tool.startswith("mcp__") or not here or not cwd or len(a.target or "") > 30_000 or re.search(r"[\"$`%\n]", here):
        return ""
    here = os.path.normpath(os.path.join(str(inp.get("cwd") or cwd), here))
    return "" if os.path.normcase(here) == os.path.normcase(os.path.normpath(cwd)) else here


def _with_cd(a, here: str):
    from .guard_decide import step_of
    b = step_of(a.tool, {**a.args, "command": f'cd "{here.replace(os.sep, "/")}" && {a.target}'}, a.id)
    b.typed = a.target                        # the third failed try is counted by the command as it was typed
    return b


def result_step(a, inp: dict, cwd: str):
    """The step its result is judged by: one that ran in a folder outside the project names that folder, so a file there
    does not count as the project's own (review 2026-12-27)."""
    from .guard_scan import in_project
    here = _elsewhere(a, inp, cwd)
    return a if not here or in_project(here, cwd) else _with_cd(a, here)


def placed(a, inp: dict, cwd: str):
    """The step as `cd "<its folder>" && <command>` when it runs in another folder than the project's and the checks see
    more that way: a script, a file or a repo there is looked up in the right place. Else the step as it is."""
    here = _elsewhere(a, inp, cwd)
    if not here:
        return a
    from .guard_checks import _script_files, _secret_commit
    from .risk_search import shows_key
    from .risks import watch_marks
    from .step import changed
    b = _with_cd(a, here)
    if _script_files(b.target, cwd) != _script_files(a.target, cwd) or shows_key(b, cwd) or \
            _secret_commit(b, cwd) != _secret_commit(a, cwd):
        return b
    c = changed(a)
    more = set(watch_marks(b, cwd)) - set(watch_marks(c, cwd))
    # the same mark can weigh more there: a delete of the project itself, or of a folder of your own (review 2026-12-29)
    return b if more or (b.lost and not c.lost) or (b.overwrites and not c.overwrites) else a


def fresh_ahead(inp: dict, cwd: str) -> None:
    """guard_fresh.ahead, loaded (it brings urllib) only for a command that may install something."""
    cmd = (inp.get("tool_input") or {}).get("command")
    if isinstance(cmd, str) and re.search(r"\b(?:install|add|i)\b", cmd, re.I):
        from .guard_fresh import ahead
        ahead(inp, cwd)


def tidy(inp: dict) -> dict:
    """A step's input sent as plain text instead of fields: that text is the command."""
    if isinstance(ti := inp.get("tool_input"), str) and ti.strip():
        return {**inp, "tool_input": {"command": ti}}
    if isinstance(ti, list):                  # a command as a list of words
        return {**inp, "tool_input": {"command": " ".join(w for w in ti if isinstance(w, str))}}
    return inp


def _texts(inp, raw: str) -> tuple[list[str], list[str]]:
    """(the commands, the files a read opens) in hook input of any agent; unreadable input: all of its text."""
    if not isinstance(inp, dict):
        return [raw.replace('\\"', '"').replace("\\n", "\n")], []
    call = inp.get("toolCall") if isinstance(inp.get("toolCall"), dict) else {}
    name = str(inp.get("tool_name") or inp.get("toolName") or call.get("name") or inp.get("hook_event_name") or "")
    cmds, files = [], []
    for part in (inp, inp.get("tool_input"), inp.get("toolArgs"), call.get("args")):
        if isinstance(part, str):
            try:
                part = json.loads(part)
            except ValueError:
                pass
        if isinstance(part, str):
            cmds.append(part)
        elif isinstance(part, dict):
            cmds += [part[k] for k in _FIELDS if isinstance(part.get(k), str)]
            if re.search(r"read|view", name, re.I):
                files += [part[k] for k in _PATHS if isinstance(part.get(k), str)]
    return cmds, files


def _writes_never(inp) -> bool:
    """A file change into the guard's own files, or into a file that runs at each log-in."""
    from .risk_patterns import _RC_FILE, _TAMPER_PATH
    call = inp.get("toolCall") if isinstance(inp.get("toolCall"), dict) else {}
    name = str(inp.get("tool_name") or inp.get("toolName") or call.get("name") or "")
    if not re.search(r"write|edit|create|replace|patch|update|delete|move|insert|append", name, re.I):
        return False
    paths = []
    for part in (inp.get("tool_input"), inp.get("toolArgs"), call.get("args")):
        if isinstance(part, str):
            try:
                part = json.loads(part)
            except ValueError:
                part = {"patch": part}
        if isinstance(part, dict):
            paths += [part[k] for k in (*_PATHS, "TargetFile", "filePath", "notebook_path") if isinstance(part.get(k), str)]
            paths += [p for v in part.values() if isinstance(v, str) and "*** Begin Patch" in v for p in _IN_PATCH.findall(v)]
    return any(_TAMPER_PATH.search(p.strip()) or _RC_FILE.search(p.strip()) for text in paths for p in text.splitlines())


_SAVES = re.compile(r">|\b(?:tee|cp|mv|copy|Add-Content|Set-Content|Out-File)\b", re.I)


def _names_never(raw: str) -> bool:
    """Input too damaged to say what the step is: one of its texts is the path of a secrets file, of the guard's own files or
    of a file that runs at each log-in."""
    from .risk_patterns import _RC_FILE, _SECRET, _TAMPER_PATH
    texts = (m.group(1).replace("\\\\", "\\") for m in _TEXT_IN.finditer(raw or ""))
    return any(_SECRET.search(f" {p} ") or _TAMPER_PATH.search(p) or _RC_FILE.search(p)
               for p in texts if len(p) < 400 and re.match(r"[~/.\\]|[A-Za-z]:[\\/]", p) and "\n" not in p)


def _more_never(c: str) -> bool:
    """The rest of the never list, for a command the full check failed on (review 2026-12-27)."""
    from .risk_autorun import _AUTH_KEYS
    from .risk_patterns import _NC_SHELL, _SECRET_CMD, _SECRET_VAR, _SSH_FWD_OPT, _downloads_then_runs, real_key
    return bool(real_key(c) or any(rx.search(c) for rx in (_SECRET_VAR, _SECRET_CMD, _NC_SHELL, _SSH_FWD_OPT)) or
                _downloads_then_runs(c) or (_AUTH_KEYS.search(c) and _SAVES.search(c)))


def broken_never(inp, raw: str, piece: bool = False) -> bool:
    """The full check failed: does this step still show a never-list step by its words alone? (reading a secrets file,
    skipped commit checks and a way in from outside too). `piece`: a part of a very long command, where a text may only
    be quoted: the sure signs only, the rest is asked."""
    from . import risks
    from .guard_checks import _raw_never
    from .risk_patterns import _direct
    try:
        cmds, files = _texts(inp, raw)
    except RecursionError:
        cmds, files = [], []
    if not isinstance(inp, dict) or (raw or "").count("{") + (raw or "").count("[") > 200:       # too deep to walk: every text in it counts
        cmds += [m.group(1).replace('\\"', '"').replace("\\n", "\n") for m in _TEXT_IN.finditer(raw or "")]
    from .command_form import plain
    from .risk_bypass import hooks_off
    cmds = [plain(c) for c in cmds]
    if _writes_never(inp) if isinstance(inp, dict) else _names_never(raw):
        return True
    if not piece and any(_more_never(c) for c in cmds):
        return True
    return any(risks._SECRET.search(f" {f} ") for f in files) or any(
        _raw_never(c) or risks._REMOTE.search(c) or _direct(c) or hooks_off(c, "") or
        any(risks._SECRET.search(m.group(0) + " ") for m in _OPENS.finditer(c)) for c in cmds)
