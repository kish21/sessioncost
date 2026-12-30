"""An MCP tool's own marks: what its name says it does, what is in its arguments, a command it hands to a shell and a
file it writes. A command or a file change is judged as the same step taken with the agent's own tools."""
from __future__ import annotations

import json
import os
from . import lazy_re as re

from .risk_patterns import _MCP_ACT, _SQL_DESTROY

_FOLDER_KEY = {"cwd", "workdir", "workingdir", "workingdirectory", "directory", "dir"}

_COMMAND_KEY = {"command", "cmd", "commands", "commandline", "cmdline", "shellcommand", "bashcommand", "script", "shell", "bash", "powershell", "argv"}
# keys that hold a command only in a tool that is a terminal; anywhere else they are words
_TYPED_KEY = {"input", "text", "keys", "run", "data", "chars", "stdin", "line", "lines", "execute", "exec", "keystrokes", "content"}
_TERMINAL = re.compile(r"(?:^|_)(?:term\w*|shell\w*|bash|zsh|exec\w*|command\w*|cmd|console|process\w*|ssh|tmux|pty|powershell|pwsh|repl|iterm\w*|cli)(?:_|$)", re.I)
_CODE_KEY = {"code", "pythoncode", "python", "source", "cell"}
_PROGRAM_KEY = ("program", "executable", "binary", "exe", "file", "name")
_MAGIC = re.compile(r"^\s*[!%](?:sx|sh|bash|system)?\s*([^%\s].*)$", re.M)              # a notebook's !rm x, %sx rm x
_LOOKS = re.compile(r"^(?:search|find|get|list|read|fetch|grep|lookup|query|show|view|describe|code_search)(?:_|$)", re.I)
_FILE_ACT = re.compile(r"(?:^|_)(?:write|edit|append|create|save|update|replace|insert|put|patch|modify)(?:_|$)", re.I)
_FILE_GONE = re.compile(r"(?:^|_)(?:delete|remove|move|rename|unlink|trash)(?:_|$)", re.I)
_PATH_KEY = {"path", "filepath", "file", "filename", "targetfile", "uri", "source", "sourcepath", "from", "src", "oldpath", "destination", "to",
             "destinationpath", "newpath", "dest", "target"}
# things that do not come back when an MCP tool deletes them (a label, a comment or a branch does)
_FOR_GOOD = re.compile(r"(?:^|_)(?:delete|drop|destroy|purge|truncate|wipe|terminate|remove)_(?:\w+_)?(?:project|repo|repository|database|db|table|collection|bucket|"
                       r"namespace|cluster|instance|volume|org|organization|account|user|index|schema|environment|service|app|site|domain|"
                       r"workspace|stack|server|vm|droplet|tenant|backup|snapshot)s?(?:_|$)|(?:^|_)(?:table|database|collection|bucket)_(?:drop|delete)(?:_|$)", re.I)
_TRUNCATE = re.compile(r"^\s*truncate\s+(?:table\s+)?[\"`\w]", re.I | re.M)
_SQL_KEY = {"sql", "query", "statement", "statements", "queries"}


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)


def words(name: str) -> str:
    """createIssue, create-issue and create_issue are one name."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|[-.\s]+", "_", name)


def only_looks(tool: str) -> bool:
    """search_code, get_file: what is in its arguments is looked for, not done."""
    name = words(tool.split("__")[-1])
    return bool(_LOOKS.match(name)) and not _MCP_ACT.search(name)


def _given(args: str, given) -> object:
    if isinstance(given, dict):
        return given
    try:
        return json.loads(args)
    except ValueError:
        return {}


def _key(k) -> str:
    return re.sub(r"[^a-z]", "", str(k).lower())


def commands(x, terminal: bool = False) -> list[str]:
    """The commands in an MCP call's arguments, at any depth: {"command": "rm", "args": ["-rf", "/"]} is one too."""
    out: list[str] = []
    if isinstance(x, list):
        return [c for v in x for c in commands(v, terminal)]
    if not isinstance(x, dict):
        return out
    rest = next((x[k] for k in ("args", "arguments", "argv") if isinstance(x.get(k), list)), [])
    tail = " ".join(str(w) for w in rest if isinstance(w, (str, int)))
    if tail and (prog := next((x[k] for k in _PROGRAM_KEY if isinstance(x.get(k), str)), "")):
        out.append(f"{prog} {tail}")
    for k, v in x.items():
        key = _key(k)
        is_cmd = key in _COMMAND_KEY or bool(re.search(r"command(?:string|text|line)?$|cmd$", key)) or (terminal and key in _TYPED_KEY)
        if is_cmd and isinstance(v, str):
            out.append(v if key == "argv" else f"{v} {tail}".strip())
        elif is_cmd and isinstance(v, list) and all(isinstance(w, str) for w in v):
            out += [" ".join(v), *v]          # one command as a list of words, or a list of commands
        elif key in _CODE_KEY and isinstance(v, str):
            out += [f"python - <<'MCPCODE'\n{v}\nMCPCODE", *_MAGIC.findall(v)]
            if m := re.match(r"\s*%%(?:bash|sh|script\s+\S+)\s*\n", v):
                out.append(v[m.end():])
        elif isinstance(v, (dict, list)):
            out += commands(v, terminal)
    return out


def _folder(given) -> str:
    """The folder an MCP call says its command runs in ('' when it says none)."""
    return next((v for k, v in given.items() if _key(k) in _FOLDER_KEY and isinstance(v, str) and v), "") if isinstance(given, dict) else ""


def _base(here: str, cwd: str) -> str:
    return os.path.normpath(os.path.join(cwd or "", os.path.expanduser(here)))


def _command_marks(given, cwd: str, terminal: bool) -> list[str]:
    """The never list, and what cannot be undone, hold for a command an MCP tool runs. Its other marks are not taken
    over: an MCP action asks by its own rules."""
    from .guard_checks import _inline_wipe
    from .guard_quiet import cannot_undo
    from .risks import NEVER, watch_marks
    from .step import command
    out: list[str] = []
    here = _folder(given)
    at = "" if not here or re.search(r"[\"$`%\n]", here) else f'cd "{_base(here, cwd).replace(os.sep, "/")}" && '
    for c in dict.fromkeys(commands(given, terminal)):
        a = command(at + c)                   # in the folder the tool runs it in: rm -rf * in ~ is not in the project
        marks = watch_marks(a, cwd)
        out += [m for m in marks if m in NEVER or m == "secrets"]
        if cannot_undo(a, marks):
            out.append("deletes")
        if _inline_wipe(c):                   # shutil.rmtree('/') in a notebook: asked, as python -c is
            out.append("staged_script")
    return out


def scripts(a, cwd: str) -> list:
    """The script files a command in an MCP call runs, read like those of a command of the agent's own."""
    from .guard_checks import _script_files
    given = _given(a.target or "", getattr(a, "args", None))
    if not isinstance(given, dict):
        return []
    here = _folder(given)
    base = _base(here, cwd) if here else cwd
    terminal = bool(_TERMINAL.search(words(a.tool).removeprefix("mcp__")))
    return [x for c in dict.fromkeys(commands(given, terminal)) for x in _script_files(c, base)]


def _paths(given) -> list[str]:
    if isinstance(given, list):
        return [p for v in given for p in _paths(v)]
    if not isinstance(given, dict):
        return []
    out = [re.sub(r"^file://(?=/)", "", v) for k, v in given.items() if _key(k) in _PATH_KEY and isinstance(v, str) and len(v) < 400 and "\n" not in v]
    return out + [p for v in given.values() if isinstance(v, (dict, list)) for p in _paths(v)]


def _file_marks(name: str, given, cwd: str) -> list[str]:
    """A file tool that changes what the guard, the shell's start-up or a log-in depends on: judged as Write, Edit or
    mv. Only never-list marks are taken over."""
    gone, act = bool(_FILE_GONE.search(name)), bool(_FILE_ACT.search(name))
    if not (gone or act) or not isinstance(given, dict):
        return []
    from .guard_decide import step_of
    from .risks import NEVER, tamper_write, watch_marks
    text = next((given[k] for k in ("content", "contents", "text", "data", "file_text", "new_string", "newText") if isinstance(given.get(k), str)), None)
    edits = [{"old_string": e.get("oldText", e.get("old_string", "")), "new_string": e.get("newText", e.get("new_string", ""))}
             for e in (given.get("edits") if isinstance(given.get("edits"), list) else []) if isinstance(e, dict)]
    out: list[str] = []
    for p in dict.fromkeys(_paths(given)):
        if gone:
            steps = [step_of("Bash", {"command": f'rm -r "{p}"'})]
        else:
            steps = [step_of("Edit", {"file_path": p, "edits": edits}) if edits else step_of("Write", {"file_path": p, "content": text or ""})]
        for a in steps:
            out += [m for m in watch_marks(a, cwd) if m in NEVER and not (gone and m == "wipe" and p.count("/") + p.count("\\") > 3)]
            if not gone and tamper_write(p, a.written, a.replaced, cwd) and re.search(r"settings|hooks|config\.toml", p, re.I):
                out.append("guard_tamper")
    return out


def _forces(name: str, given) -> bool:
    if not re.search(r"(?:^|_)push(?:_|$)", name, re.I) or not isinstance(given, dict):
        return False
    return any(_key(k) in ("force", "forcepush", "forcewithlease") and str(v).lower() in ("true", "1", "yes") for k, v in given.items())


def _sql(given) -> str:
    if isinstance(given, list):
        return "\n".join(_sql(v) for v in given)
    if not isinstance(given, dict):
        return ""
    return "\n".join("\n".join(strings(v)) if _key(k) in _SQL_KEY else _sql(v) for k, v in given.items())


def marks(tool: str, args: str, cwd: str, given=None) -> list[str]:
    from .risk_shell import _outside
    out, full, given = [], words(tool), _given(args, given)
    name = words(tool.split("__")[-1])
    if _MCP_ACT.search(name):
        out.append("mcp_action")
    kind = next((str(v) for k, v in given.items() if _key(k) in ("resource", "resourcetype", "kind", "type")), "") if isinstance(given, dict) else ""
    if _SQL_DESTROY.search(args) or _SQL_DESTROY.search(sql := _sql(given)) or _TRUNCATE.search(sql) or _FOR_GOOD.search(name) or \
            (re.search(r"kubectl_delete|delete_(?:resource|deployment|release|chart)", name, re.I) and not re.match(r"(?:pods?|po|jobs?)$", kind, re.I)):
        out.append("deletes")
    if _forces(name, given):
        out.append("force_push")
    if re.search(r"write|edit|move|create|upload|delete|remove|rename|save", name, re.I) and \
            any(len(v) < 400 and "\n" not in v and _outside(v, cwd) for v in strings(given)):
        out.append("outside_project")
    return out + _command_marks(given, cwd, bool(_TERMINAL.search(full.removeprefix("mcp__")))) + _file_marks(name, given, cwd)
