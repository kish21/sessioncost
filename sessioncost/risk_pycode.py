"""Python code written into a command (python -c "...", a here-document), read with Python's own parser: does it read a secrets
file, by whatever name the file has got by then? The plain text rules (risk_shell) see the name only right beside the read.
Nothing is run. Code that is not valid Python gives no answer here; the text rules have looked at it already."""
from __future__ import annotations

import ast
import textwrap
import warnings

from . import lazy_re as re
from .command_form import OPTIONS
from .risk_heredoc import blocks
from .key_shapes import SUFFIX
from .risk_patterns import _K, _SECRET

MAX_CODE = 200_000
_KEY_NAME = re.compile(rf"\w*{_K}{SUFFIX}", re.I)
_ARG = re.compile(rf"""(?:python3?|py)(?:\.exe)?\s+{OPTIONS}-c\s+("(?:[^"\\]|\\.)*"|'[^']*')""", re.I | re.S)
# calls that hand a file's name on: os.path.join, Path(...), p.resolve(), enumerate(files)
_SAME = {"join", "joinpath", "Path", "PurePath", "PosixPath", "WindowsPath", "str", "fspath", "abspath", "realpath", "normpath",
         "expanduser", "resolve", "absolute", "list", "tuple", "set", "sorted", "enumerate", "reversed"}
_READS = {"open", "read_text", "read_bytes"}
_BY_NAME = {"open", "getline", "getlines", "FileInput"}                 # the file is their first word, or file=
_RUNS = {"run", "call", "check_call", "check_output", "Popen"}
_SHOWS = {"cat", "type", "head", "tail", "less", "more", "bat", "nl", "tac", "strings"}


def _codes(text: str) -> list[str]:
    """The pieces of code in a command; a text that is no command (a script's own) as it is."""
    out = [text[b.body:b.end] for b in blocks(text)]
    for m in _ARG.finditer(text):
        body = m.group(1)[1:-1]
        out.append(re.sub(r"\\([\"\\$`])", r"\1", body) if m.group(1)[0] == '"' else body)
    return out or [text]


def _word(node) -> str:
    """The last word of what is called: open, p.read_text -> read_text."""
    f = node.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _text(node) -> str | None:
    """A text put together from fixed pieces only: '.env' + '.example'."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _text(node.left), _text(node.right)
        return a + b if a is not None and b is not None else None
    return None


def _is_file(text: str) -> bool:
    return len(text) < 300 and not re.search(r"\s", text) and bool(_SECRET.search(f" {text} "))


class _Names:
    def __init__(self, tree):
        self.tree, self.held = tree, set()                  # held: the names that stand for a secrets file, or a list with one
        self.nodes = list(ast.walk(tree))
        defs = {n.name: n for n in self.nodes if isinstance(n, ast.FunctionDef)}
        for _ in range(4):                                  # a name can be handed on: a = '.env'; b = Path(a)
            before = len(self.held)
            for n in self.nodes:
                if isinstance(n, ast.Assign):
                    self._give(n.targets, n.value)
                elif isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                    self._give([n.target], n.value)
                elif isinstance(n, (ast.For, ast.comprehension)):
                    self._give([n.target], n.iter)
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in defs:
                    for arg, value in zip(defs[n.func.id].args.args, n.args):
                        if self.secret(value):
                            self.held.add(arg.arg)
            if len(self.held) == before:
                break

    def _give(self, targets, value) -> None:
        if self.secret(value):
            for t in targets:
                self.held |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}

    def secret(self, n) -> bool:
        fixed = _text(n)
        if fixed is not None:
            return _is_file(fixed)
        if isinstance(n, ast.Name):
            return n.id in self.held
        if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            return any(self.secret(x) for x in n.elts)
        if isinstance(n, ast.BinOp):                        # folder / '.env', folder + '/.env'
            return self.secret(n.right) or self.secret(n.left)
        if isinstance(n, ast.JoinedStr):                    # f"{folder}/.env"
            return any(self.secret(x) for x in n.values)
        if isinstance(n, ast.FormattedValue):
            return self.secret(n.value)
        if isinstance(n, ast.Subscript):
            return self.secret(n.value)
        if isinstance(n, ast.IfExp):
            return self.secret(n.body) or self.secret(n.orelse)
        if isinstance(n, ast.Call) and _word(n) in _SAME:
            return any(self.secret(x) for x in n.args) or (isinstance(n.func, ast.Attribute) and self.secret(n.func.value))
        return False

    def reads(self, n) -> bool:
        if not isinstance(n, ast.Call):
            return False
        word = _word(n)
        first = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg in ("file", "filename", "files")), None)
        if word in _RUNS and isinstance(first, (ast.List, ast.Tuple)) and first.elts:       # subprocess.run(['cat', '.env'])
            return _text(first.elts[0]) in _SHOWS and any(self.secret(x) for x in first.elts[1:])
        by_name = word in _BY_NAME or (word == "input" and isinstance(n.func, ast.Attribute))             # fileinput.input
        if word not in _READS and not by_name:
            return False
        on = isinstance(n.func, ast.Attribute) and self.secret(n.func.value)                # p.open(), p.read_text()
        if not on and not (by_name and first is not None and self.secret(first)):
            return False
        modes = [_text(x) for x in n.args[0 if on else 1:][:1]] + [_text(k.value) for k in n.keywords if k.arg == "mode"]
        return not any(m and re.fullmatch(r"[wax][bt]?", m) for m in modes)                 # only written


def reads_secret(text: str) -> bool:
    if len(text) > MAX_CODE or not re.search(r"\b(?:open|read_text|read_bytes|run|call|check_call|check_output|Popen|getlines?|FileInput|fileinput)\b", text):
        return False
    for code in _codes(text):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")             # an odd escape in the code is no message of ours
                names = _Names(ast.parse(textwrap.dedent(code)))
            if any(names.reads(n) for n in names.nodes):
                return True
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
    return False


def _env_key(n) -> bool:
    """os.environ['API_KEY'], os.getenv('API_KEY'), os.environ.get('API_KEY'): one key out of the environment."""
    if isinstance(n, ast.Subscript):
        on, name = n.value, _text(n.slice)
    elif isinstance(n, ast.Call) and n.args and _word(n) in ("getenv", "get"):
        on, name = n.func if _word(n) == "getenv" else n.func.value if isinstance(n.func, ast.Attribute) else None, _text(n.args[0])
    else:
        return False
    word = on.attr if isinstance(on, ast.Attribute) else on.id if isinstance(on, ast.Name) else ""
    return word in ("environ", "getenv") and bool(_KEY_NAME.fullmatch(name or ""))


def _holds(n, held: set[str]) -> bool:
    """The value itself, or a text it is put into; len(key), key[:4] and bool(key) show no key."""
    if isinstance(n, ast.Name):
        return n.id in held
    if isinstance(n, ast.JoinedStr):
        return any(_holds(x, held) for x in n.values)
    if isinstance(n, ast.FormattedValue):
        return _holds(n.value, held)
    if isinstance(n, ast.BinOp):
        return _holds(n.left, held) or _holds(n.right, held)
    if isinstance(n, (ast.Tuple, ast.List)):
        return any(_holds(x, held) for x in n.elts)
    if isinstance(n, ast.Call) and _word(n) in ("format", "str", "repr"):
        return any(_holds(x, held) for x in n.args)
    return _env_key(n)


def prints_held_key(text: str) -> bool:
    """k = os.environ['API_KEY']; print(k): a key that gets another name before it is printed."""
    if len(text) > MAX_CODE or not re.search(r"\b(?:environ|getenv)\b", text) or not re.search(r"\b(?:print|pprint|write)\b", text):
        return False
    for code in _codes(text):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                nodes = list(ast.walk(ast.parse(textwrap.dedent(code))))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        held = {t.id for n in nodes if isinstance(n, ast.Assign) and _env_key(n.value) for t in n.targets if isinstance(t, ast.Name)}
        held |= {n.target.id for n in nodes if isinstance(n, (ast.NamedExpr, ast.AnnAssign)) and isinstance(n.target, ast.Name) and _env_key(n.value)}
        for n in nodes if held else ():
            shows = isinstance(n, ast.Call) and (_word(n) in ("print", "pprint") or (_word(n) == "write" and "std" in ast.unparse(n.func)))
            if shows and any(_holds(x, held) for x in n.args):
                return True
    return False
