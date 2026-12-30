"""A program (Python, JavaScript) that changes the guard itself: `(Path.home() / d / "hooks.json").unlink()`,
`fs.writeFileSync(path.join(home, ".codex", "hooks.json"), "{}")`, `subprocess.run(["sessioncost", "guard", "off"])`.

Typed as a command or an edit, these are stopped; a script or a workflow holding them is too. Only what a write or a
delete really lands on counts: a program that reads those files, or copies them somewhere else, passes. It follows
names inside one file, not through functions. A path that starts from a name it does not know (a test's own temporary
folder) is not taken for the real one: that is still asked (guard_checks._script_tampers_guard)."""
from __future__ import annotations

from . import lazy_re as re

_STR = r"""[rbfuRBFU]{0,2}(?P<q>'''|\"\"\"|['"`])(?P<s>(?:\\.|(?!(?P=q)).)*)(?P=q)"""
_TOKEN = re.compile(_STR + r"|(?P<n>[A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)", re.S)
_SET = re.compile(r"^\s*(?:(?:export\s+)?(?:const|let|var)\s+)?(?P<to>[A-Za-z_$][\w$.]*)\s*(?::[^=\n]+)?=(?![=>])(?P<of>.+)", re.S)
_LOOP = re.compile(r"\bfor\s*\(?\s*(?:const\s+|let\s+|var\s+)?(?P<to>[^:;=\n]+?)\s+(?:in|of)\s+(?P<of>.+)", re.S)
# the call, and which of its arguments it changes (-1: any of them)
_CALL = re.compile(r"(?<![\w.])(?:(?P<open>open|io\.open|codecs\.open)|"
                   r"(?P<first>os\.(?:remove|unlink|rmdir|truncate)|shutil\.rmtree|"
                   r"(?:fs\.|fsp\.|fs\.promises\.)?(?:writeFile|appendFile|unlink|rm|rmdir|truncate)(?:Sync)?|(?:fs\.)?createWriteStream)|"
                   r"(?P<any>os\.(?:rename|replace)|shutil\.move|(?:fs\.|fsp\.|fs\.promises\.)?rename(?:Sync)?)|"
                   r"(?P<second>shutil\.copy(?:2|file|tree)?|os\.(?:symlink|link)|(?:fs\.|fsp\.|fs\.promises\.)?(?:copyFile|cp|symlink)(?:Sync)?)|"
                   r"(?P<run>subprocess\.(?:run|call|check_call|check_output|Popen)|os\.(?:system|popen)|"
                   r"(?:child_process\.)?(?:execSync|execFileSync|execFile|spawnSync|spawn|exec)))\s*\(")
_METHOD = re.compile(r"\.\s*(?:(?P<self>write_text|write_bytes|unlink|rmdir|symlink_to)|(?P<open>open)|(?P<both>rename|replace))\s*\(")
_SETTINGS = re.compile(r"[\\/]\.claude[\\/]+settings(?:\.local)?\.json$", re.I)
_WRITE_MODE = re.compile(r"^\s*(?:mode\s*=\s*)?['\"][rbt]*[wax+]")
MAX, LONG = 200_000, 600
_ELSEWHERE = "\0"                             # what a path starts with when nobody can say from where
_FROM = {"Path", "PurePath", "expanduser", "expandvars", "homedir", "join", "resolve", "joinpath", "str", "fspath", "environ",
         "getenv", "HOME", "USERPROFILE", "normpath", "abspath", "realpath", "cwd", "getcwd", "with_name", "with_suffix", "dirname"}
_FROM_OF = {"Path.home", "pathlib.Path.home", "process.env", "os.environ.get", "environ.get"}   # not self.home, the program's own
WORK = 1_000_000                              # characters read inside calls; a program made to be slow is asked about, not read on


def _close(text: str, i: int) -> int:
    """The index of the bracket that closes the one at `i` (the end of the text when none does)."""
    depth, quote, n = 0, "", min(len(text), i + 4_000)
    while i < n:
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "'\"`":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth <= 0:
                return i
        i += 1
    return n


def _args(inner: str) -> list[str]:
    out, i, start = [], 0, 0
    while i < len(inner):
        c = inner[i]
        if c in "([{":
            i = _close(inner, i)
        elif c in "'\"`":
            end = re.compile(r"(?:\\.|[^\\" + c + "])*" + c, re.S).match(inner, i + 1)
            i = end.end() - 1 if end else len(inner)
        elif c == ",":
            out.append(inner[start:i])
            start = i + 1
        i += 1
    return out + [inner[start:]]


def _before(text: str, i: int) -> str:
    """The expression a method is called on, read backwards from the dot at `i`: `p`, `a.b`, `(home / "x")`, `Path("x")`."""
    end = i
    while i > 0:
        c = text[i - 1]
        if c in ")]":
            depth, j = 0, i - 1
            while j >= 0:
                depth += (text[j] in ")]") - (text[j] in "([")
                if not depth:
                    break
                j -= 1
            i = max(j, 0)
        elif c.isalnum() or c in "_$.":
            i -= 1
        else:
            break
    return text[i:end]


def _path(expr: str, names: dict) -> str:
    """What an expression spells as a path: its strings and the names it uses, one after the other."""
    out, last = "", 0
    for m in _TOKEN.finditer(expr):
        if m.group("n"):
            words = re.split(r"\s*\.\s*", m.group("n"))
            n = next((k for k in range(len(words), 0, -1) if ".".join(words[:k]) in names), 0)
            if not n:
                if any(w in ("with_name", "with_suffix", "dirname") for w in words):
                    out = re.split(r"[\\/][^\\/]*$", out)[0]
                elif not out and words[-1] not in _FROM and ".".join(words) not in _FROM_OF:
                    out = _ELSEWHERE
                last = m.end()
                continue
            part = names[".".join(words[:n])]
            for w in words[n:]:
                if w in ("parent", "with_name", "with_suffix"):
                    part = re.split(r"[\\/][^\\/]*$", part)[0]
        else:
            part = re.sub(r"\$?\{\s*([\w$.]+)\s*\}", lambda x: names.get(x.group(1), _ELSEWHERE), m.group("s"))
        joined = expr[last:m.start()].strip().startswith("+") if out else False
        out += part if joined or part.startswith(("/", "\\", _ELSEWHERE)) else "/" + part
        last = m.end()
    return out if len(out) <= LONG else _ELSEWHERE


_MARK = re.compile(r"""'''.*?'''|\"\"\".*?\"\"\"|`(?:\\.|[^\\`])*`|'(?:\\.|[^\\'\n])*'|"(?:\\.|[^\\"\n])*"|[()\[\]\n]""", re.S)


def _statements(text: str):
    """The program's statements, in one pass: a line, with the next ones while a round or square bracket is open."""
    start = depth = lines = 0
    for m in _MARK.finditer(text):
        c = m.group(0)
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "\n":
            lines += 1
            if depth <= 0 or lines > 40 or text[max(start, m.start() - 20):m.start()].rstrip().endswith("{"):
                yield text[start:m.start()]
                start, depth, lines = m.end(), 0, 0
    yield text[start:]


def program_tampers(text: str) -> bool:
    """The program writes, moves or deletes the guard's own files or hooks, or runs the command that switches it off."""
    from .risk_patterns import _TAMPER_PATH
    from .risk_settings import _CODE, calls_off
    if not text or len(text) > MAX or not re.search(r"sessioncost|hooks|settings|plugins|guard", text, re.I):
        return False
    text = re.sub(r"^\s*(?:#|//).*$", "", text, flags=re.M)
    names, work = {}, 0
    elsewhere = re.search(r"SESSIONCOST_GUARD_DIR|\bHOME\b|USERPROFILE", text)       # its own env can name another guard folder
    if not elsewhere and calls_off(text):
        return True
    own_env = lambda x: elsewhere and re.match(r"\s*env\s*=(?!\s*(?:None|os\.environ(?:\.copy\(\))?|dict\(os\.environ\))\s*$)", x)

    def own(expr: str) -> bool:
        p = _path(expr, names)
        if p.startswith(_ELSEWHERE):
            return False
        hit = any(m.end() == len(p) or p[m.end() - 1] in "\\/" or p[m.end()] in "\\/" and not p[:m.end()].lower().endswith(".json")
                  for m in _TAMPER_PATH.finditer(p))
        return hit or bool(_SETTINGS.search(p) or _CODE.search(p + "/"))        # Claude Code's hooks, so the guard, are switched on in it
    for s in _statements(text):
        if m := _LOOP.search(s):
            value = _path(m.group("of").split(":\n")[0], names)
            names.update({n: value for n in re.findall(r"[A-Za-z_$][\w$]*", m.group("to"))} if value else {})
        elif (m := _SET.match(s)) and not re.match(r"\s*(?:await\s+)?(?:require|import)\b", m.group("of")):   # path = require("path")
            names[m.group("to")] = _path(m.group("of"), names)
        quoted = [m.span() for m in _TOKEN.finditer(s) if m.group("s") is not None]
        calls = lambda rx: (m for m in rx.finditer(s) if not any(a < m.start() < b for a, b in quoted))   # not a call named in a text
        for m in calls(_CALL):
            inner = s[m.end():_close(s, m.end() - 1)]
            work += len(inner) + len(quoted)
            if work > WORK:
                return False
            args = _args(inner)
            if m.group("open"):
                hit = any(_WRITE_MODE.match(x) for x in args[1:]) and own(args[0])
            elif m.group("run"):
                hit = not any(own_env(x) for x in args) and _runs_off(args[0])
            elif m.group("second"):
                hit = len(args) > 1 and own(args[1])
            else:
                hit = any(own(x) for x in (args if m.group("any") else args[:1]))
            if hit:
                return True
        for m in calls(_METHOD):
            inner = s[m.end():_close(s, m.end() - 1)]
            work += len(inner) + len(quoted)
            if work > WORK:
                return False
            args = _args(inner)
            if m.group("open") and not any(_WRITE_MODE.match(x) for x in args) or m.group("both") and len(args) != 1:
                continue                      # p.open() reads; "a".replace("b", "c") changes text, not a file
            if own(_before(s, m.start())) or (m.group("both") and own(args[0])):
                return True
    return False


def _runs_off(expr: str) -> bool:
    """The command a program starts is one that would switch the guard off."""
    from .risk_shell import _shell_part, _unquote
    from .risks import _tampers
    from .step import command
    cmd = " ".join(m.group("s") for m in _TOKEN.finditer(expr) if m.group("s") is not None)
    return bool(cmd) and _tampers(command(cmd), cmd, _unquote(_shell_part(cmd)))
