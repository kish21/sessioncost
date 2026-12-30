"""A second look at a long Python script, only after a line-by-line check raised an alarm (2026-12-30).

The line-by-line checks join names across a whole file: `line` holds the secrets file's text in one function and is
printed in another. Here a value is followed through its own function, and into and out of the functions it is handed
to. Not valid Python, or anything odd: the first answer stands. This can only take an alarm away, never add one."""
from __future__ import annotations

import ast
from functools import lru_cache
from . import lazy_re as re

_OPEN = {"open", "dotenv_values", "read_text", "read_bytes", "readlines", "readline", "read"}
_SHOW = {"print", "pprint"}
_URL_PARTS = {"hostname", "port", "scheme"}         # urlsplit(url): what is left without the login
_SETTING = re.compile(r"[A-Z_|]*[A-Z]{2}[A-Z_|]*")    # (DATABASE_URL|TEST_URL): only these words can come out
_URL_NAME = re.compile(r"[A-Z][A-Z0-9_]*_(?:URL|URI|DSN)=")
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_STEPS = (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.NamedExpr, ast.For, ast.AsyncFor, ast.comprehension, ast.withitem,
          ast.Return, ast.Yield, ast.YieldFrom, ast.Call)
_COMPS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


@lru_cache(maxsize=2)
def parse(text: str):
    import warnings
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _name(f) -> str:
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


class _Flow:
    """Names that stand for the file (path) or hold its text (text), per function; repeated until nothing changes."""

    def __init__(self, tree, secret):
        self.secret, self.tree, self.shown, self.grew = secret, tree, False, True
        self.scope, self.funcs, self.own, self.seen = {}, {}, {tree: set()}, {}
        self.shared: list = []                      # `global x`: not the function's own name
        self._scopes(tree, tree)
        for f, names in self.shared:
            self.own[f] -= names
        # (scope, name): every value it gets is a search for a setting's name
        given: dict = {}
        for n, s in self.scope.items():
            for t in n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.NamedExpr) else ():
                if isinstance(t, ast.Name):
                    given.setdefault((self._home(s, t.id), t.id), []).append((self._names_a_setting(n.value), self._one_address(n.value)))
        stores: dict = {}
        for n, s in self.scope.items():
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                stores[self._home(s, n.id), n.id] = stores.get((self._home(s, n.id), n.id), 0) + 1
        self.named = {k: all(a for a, _ in v) and stores.get(k) == len(v) for k, v in given.items()}
        self.addresses = {k for k, v in given.items() if all(b for _, b in v) and stores.get(k) == len(v)}      # one *_URL= line
        sizes: dict = {}                            # functions that always give back a tuple of one size
        for n, s in self.scope.items():
            if isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom)) and isinstance(s, _FUNCS[:2]):
                sizes.setdefault(s.name, set()).add(len(n.value.elts) if isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple)
                                                    and not any(isinstance(x, ast.Starred) for x in n.value.elts) else 0)
        self.parts = {k: min(v) for k, v in sizes.items() if len(v) == 1 and min(v)}

    def _scopes(self, node, scope):
        for kid in ast.iter_child_nodes(node):
            self.scope[kid] = scope
            if isinstance(kid, _COMPS):              # [line for line in x]: this `line` is its own
                self.own[kid], self.seen[kid] = set(), scope
                self._scopes(kid, kid)
                self._outer(kid.generators[0].iter, scope)
            elif isinstance(kid, _FUNCS):
                a = kid.args
                self.own[kid] = {x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg) if x}
                self.seen[kid] = scope
                if not isinstance(kid, ast.Lambda):
                    self.funcs.setdefault(kid.name, []).append(kid)
                self._scopes(kid, kid)
            else:
                if isinstance(kid, (ast.Global, ast.Nonlocal)):
                    self.shared.append((scope, set(kid.names)))
                if isinstance(kid, ast.Name) and isinstance(kid.ctx, ast.Store):
                    at = scope
                    while isinstance(node, ast.NamedExpr) and isinstance(at, _COMPS):     # (y := x) stays after the list
                        at = self.seen[at]
                    self.own[at].add(kid.id)
                self._scopes(kid, scope)

    def _outer(self, node, scope):
        """What a list is made from is read outside it."""
        inner, self.scope[node] = self.scope[node], scope
        for kid in ast.iter_child_nodes(node):
            if self.scope.get(kid) is inner:
                self._outer(kid, scope)
        if node in self.seen:
            self.seen[node] = scope

    def _home(self, scope, name):
        while scope in self.seen and name not in self.own[scope]:
            scope = self.seen[scope]
        return scope

    def _add(self, kind, scope, name):
        key = (kind, self._home(scope, name), name)
        if key not in self.marks:
            self.marks.add(key)
            self.grew = True

    def _has(self, kind, scope, name):
        return (kind, self._home(scope, name), name) in self.marks

    def path(self, e, scope) -> bool:
        """The expression names the secrets file."""
        scope = self.scope.get(e, scope)
        got = self.memo.get(("path", e))
        if got is None:
            got = self.memo["path", e] = (
                (isinstance(e, ast.Constant) and isinstance(e.value, str) and self._secret(e.value)) or
                (isinstance(e, ast.Name) and self._has("path", scope, e.id)) or
                (isinstance(e, ast.Attribute) and ("path", None, e.attr) in self.marks) or
                (isinstance(e, ast.Call) and ("path", "()", _name(e.func)) in self.marks) or
                any(self.path(x, scope) for x in ast.iter_child_nodes(e)))
        return got

    def _secret(self, word: str) -> bool:
        if word not in self.words:
            self.words[word] = self.secret(word)
        return self.words[word]

    def text(self, e, scope) -> bool:
        """The expression can hold the file's text (a length, a yes or no, the names in it, do not)."""
        scope = self.scope.get(e, scope)
        got = self.memo.get(("text", e))
        if got is None:
            got = self.memo["text", e] = self._text(e, scope)
        return got

    def _text(self, e, scope) -> bool:
        if e is None or isinstance(e, (ast.Constant, ast.Compare)):
            return False
        if isinstance(e, ast.Name):
            return self._has("text", scope, e.id)
        if isinstance(e, ast.Attribute) and ("text", None, e.attr) in self.marks:
            return True
        if isinstance(e, ast.Attribute) and e.attr in _URL_PARTS:
            return False
        if isinstance(e, ast.IfExp):
            return self.text(e.body, scope) or self.text(e.orelse, scope)
        if isinstance(e, ast.Lambda):
            return self.text(e.body, scope)
        if isinstance(e, ast.Call):
            name = _name(e.func)
            if name in ("len", "bool", "isinstance") or (name == "keys" and not e.args):
                return False
            if name in _OPEN and self.path(e, scope):
                return True
            if self._address_only(e, scope) or self._setting_name(e, scope):
                return False
            if ("text", "()", name) in self.marks:  # one of the script's own: what it gives back
                return True
            if name in self.funcs and isinstance(e.func, ast.Name):
                return False
            args = [*e.args, *(k.value for k in e.keywords if k.arg != "env")]     # env=: a program gets it, the chat does not
            return any(self.text(x, scope) for x in args) or self.text(e.func, scope)
        return any(self.text(x, scope) for x in ast.iter_child_nodes(e))

    def _address_only(self, e, scope) -> bool:
        """re.sub(r"^.*@", "", url), url being one *_URL= line: the login is cut off."""
        return (_name(e.func) == "sub" and len(e.args) == 3 and isinstance(e.args[0], ast.Constant) and
                e.args[0].value in (r"^.*@", r".*@") and isinstance(e.args[1], ast.Constant) and e.args[1].value == "" and
                isinstance(e.args[2], ast.Name) and (self._home(scope, e.args[2].id), e.args[2].id) in self.addresses)

    def _setting_name(self, e, scope) -> bool:
        """m.group(1), when m can only be a search whose group 1 is a setting's name written out."""
        if not (isinstance(e.func, ast.Attribute) and e.func.attr == "group" and isinstance(e.func.value, ast.Name) and
                len(e.args) == 1 and isinstance(e.args[0], ast.Constant) and e.args[0].value == 1):
            return False
        return self.named.get((self._home(scope, e.func.value.id), e.func.value.id), False)

    @staticmethod
    def _names_a_setting(e) -> bool:
        if not (isinstance(e, ast.Call) and _name(e.func) in ("match", "search", "fullmatch") and len(e.args) >= 2 and
                isinstance(e.args[0], ast.Constant) and isinstance(e.args[0].value, str)):
            return False
        first = re.match(r"[^()\\]*(?:\\.[^()\\]*)*\(([^()]*)\)", e.args[0].value)
        return bool(first and _SETTING.fullmatch(first.group(1)))

    def _one_address(self, e) -> bool:
        """next((ln... for ln in file if ln.startswith("X_URL=")), ""): one line, picked by an address's name."""
        if not (isinstance(e, ast.Call) and _name(e.func) == "next" and e.args and isinstance(e.args[0], ast.GeneratorExp)):
            return False
        gens = e.args[0].generators
        return len(gens) == 1 and any(isinstance(t, ast.Call) and _name(t.func) == "startswith" and len(t.args) == 1 and
                                      isinstance(t.args[0], ast.Constant) and _URL_NAME.fullmatch(str(t.args[0].value))
                                      for t in gens[0].ifs)

    def _give(self, target, value, scope):
        if isinstance(target, ast.Tuple) and not any(isinstance(x, ast.Starred) for x in target.elts):
            if isinstance(value, ast.Tuple) and len(value.elts) == len(target.elts):
                for t, v in zip(target.elts, value.elts):
                    self._give(t, v, scope)
                return
            size = self.parts.get(_name(value.func)) if isinstance(value, ast.Call) else None
            if size == len(target.elts):            # env, shown = env_for(...): each part on its own
                for i, t in enumerate(target.elts):
                    for kind in ("text", "path"):
                        for n in ast.walk(t) if (kind, i, _name(value.func)) in self.marks else ():
                            if isinstance(n, (ast.Name, ast.Attribute)):
                                self._mark(kind, n, scope)
                return
        for kind, yes in (("text", self.text(value, scope) or (isinstance(target, ast.Subscript) and self.text(target.slice, scope))), ("path", self.path(value, scope))):
            if not yes:
                continue
            for n in ast.walk(target.value if isinstance(target, ast.Subscript) else target):
                if isinstance(n, (ast.Name, ast.Attribute)):
                    self._mark(kind, n, scope)

    def _mark(self, kind, n, scope):
        if isinstance(n, ast.Name):
            self._add(kind, scope, n.id)
        else:
            self._note((kind, None, n.attr))

    def _note(self, key):
        if key not in self.marks:
            self.marks.add(key)
            self.grew = True

    def _call(self, e, scope):
        name, args = _name(e.func), [*e.args, *(k.value for k in e.keywords)]
        for f in self.funcs.get(name, ()):          # what is handed to one of the script's own functions
            names = [x.arg for x in (*f.args.posonlyargs, *f.args.args)]
            if isinstance(e.func, ast.Attribute) and names[:1] in (["self"], ["cls"]):
                names = names[1:]
            rest = [x.arg for x in (f.args.vararg, f.args.kwarg) if x]
            pairs = [(names[i:i + 1] or rest, x) for i, x in enumerate(e.args)]
            pairs += [([k.arg] if k.arg in self.own[f] else [*names, *rest], k.value) for k in e.keywords]
            for i, x in enumerate(e.args):
                if isinstance(x, ast.Starred):
                    pairs.append(([*names, *rest], x))
            for to, x in pairs:
                for kind, yes in (("text", self.text(x, scope)), ("path", self.path(x, scope))):
                    for p in to if yes else ():
                        self._add(kind, f, p)
        if not any(self.text(x, scope) for x in args):
            return
        for x in args:                              # map(show, lines), Thread(target=show, args=(text,))
            for f in self.funcs.get(x.id, ()) if isinstance(x, ast.Name) else ():
                for p in (*f.args.posonlyargs, *f.args.args):
                    self._add("text", f, p.arg)
        words = [n for x in args for n in ast.walk(x)]
        if name in _SHOW or any(isinstance(n, ast.Name) and n.id in _SHOW for n in words):
            self.shown = True
        if isinstance(e.func, ast.Attribute):
            if name in ("write", "writelines") and "stdout" in ast.dump(e.func.value):
                self.shown = True
            elif isinstance(e.func.value, ast.Name) and name in ("append", "add", "extend", "update", "insert", "write",
                                                                 "setdefault", "appendleft", "writelines", "put"):
                self._add("text", scope, e.func.value.id)

    def _words(self, step) -> set:
        """The names a step touches; None: it names the secrets file itself."""
        out, todo = set(), [step]
        while todo:
            n = todo.pop()
            if isinstance(n, ast.Name):
                out.add(n.id)
            elif isinstance(n, ast.Attribute):
                out.add(n.attr)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and self._secret(n.value):
                out.add(None)
            todo += [k for k in ast.iter_child_nodes(n) if not isinstance(k, ast.stmt)]
        return out

    def shows(self) -> bool:
        self.marks: set = set()
        self.words: dict = {}
        for f in (f for fs in self.funcs.values() for f in fs):       # def show(text=open(...).read())
            given = [*zip([*f.args.posonlyargs, *f.args.args][::-1], f.args.defaults[::-1]), *zip(f.args.kwonlyargs, f.args.kw_defaults)]
            self.memo = {}
            for a, v in given:
                if v is not None and self.text(v, self.scope[f]):
                    self._add("text", f, a.arg)
                if v is not None and self.path(v, self.scope[f]):
                    self._add("path", f, a.arg)
        steps = [(n, self._words(n)) for n in self.scope if isinstance(n, _STEPS)]
        for _ in range(60):
            self.grew, self.memo = False, {}            # an answer holds for one round
            hot = {None, *(k[2] for k in self.marks)}
            for n, words in steps:
                if hot.isdisjoint(words):           # it touches no followed name and no secrets file
                    continue
                s = self.scope[n]
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        self._give(t, n.value, s)
                elif isinstance(n, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                    self._give(n.target, n.value, s)
                elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
                    self._give(n.target, n.iter, s)
                elif isinstance(n, ast.withitem) and n.optional_vars is not None:
                    self._give(n.optional_vars, n.context_expr, s)
                elif isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom)) and n.value is not None:
                    f = s
                    for kind, yes in (("text", self.text(n.value, s)), ("path", self.path(n.value, s))):
                        if yes:
                            self._note((kind, "()", getattr(f, "name", "")))
                        for i, x in enumerate(n.value.elts if isinstance(n.value, ast.Tuple) else ()):
                            if self.text(x, s) if kind == "text" else self.path(x, s):
                                self._note((kind, i, getattr(f, "name", "")))
                elif isinstance(n, ast.Call):
                    self._call(n, s)
            if self.shown or not self.grew:
                return self.shown
        return True                                 # did not settle: the first answer stands


def still_shows(text: str, secret) -> bool:
    """The alarm "prints the secrets file" stands. `secret`: does this text name a secrets file."""
    tree = parse(text)
    if tree is None or any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("exec", "eval") for n in ast.walk(tree)):
        return True                                 # code in a string can use any name
    try:
        return _Flow(tree, secret).shows()
    except RecursionError:
        return True


_SEARCHES = {"compile", "search", "match", "fullmatch", "findall", "finditer", "sub", "subn", "split"}


def without_searches(text: str) -> str:
    """The script without the words it only searches for (re.compile("httpx|curl")) and without port checks: a
    connection to plain names, closed at once, carries nothing."""
    tree = parse(text)
    if tree is None:
        return text
    cut = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute):
            continue
        f = n.func
        if isinstance(f.value, ast.Name) and f.value.id == "re" and f.attr in _SEARCHES and n.args and \
                isinstance(n.args[0], ast.Constant):
            cut.append(n.args[0])
        elif f.attr == "close" and not n.args and isinstance(f.value, ast.Call) and _name(f.value.func) == "create_connection":
            c = f.value
            if c.args and isinstance(c.args[0], ast.Tuple) and all(isinstance(x, (ast.Name, ast.Constant)) for x in c.args[0].elts):
                cut.append(c)
    lines = text.encode("utf-8").splitlines(keepends=True) if cut else []
    starts, at = [], 0
    for ln in lines:
        starts.append(at)
        at += len(ln)
    raw = b"".join(lines)
    if cut and max(c.end_lineno for c in cut) > len(starts):
        return text
    for c in sorted(cut, key=lambda c: (c.lineno, c.col_offset), reverse=True):
        a, z = starts[c.lineno - 1] + c.col_offset, starts[c.end_lineno - 1] + c.end_col_offset
        raw = raw[:a] + b"''" + raw[z:]
    return raw.decode("utf-8", "replace") if cut else text
