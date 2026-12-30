"""Python's `re`, with compile() put off until the pattern is first used. A hook is a fresh Python at every tool step and
the guard has several hundred patterns; preparing them all took about half of its loading time, and a step uses few.

    from . import lazy_re as re

Everything else is `re` itself. Only a module's own fixed patterns wait: one made inside a function may hold text from a
command, and the caller needs the error for a bad one at once (risk_search._pattern). A fixed pattern that is not valid fails at
its first use, so tests/test_hook_speed.py prepares every one of them."""
from __future__ import annotations

import re as _re
import sys as _sys
from re import *  # noqa: F401,F403
from re import DOTALL, IGNORECASE, MULTILINE, Match, Pattern, VERBOSE  # noqa: F401 (names the modules use)


class Lazy:
    """Stands for a compiled pattern. After the first use its methods are the real pattern's own."""

    def __init__(self, pattern: str, flags: int = 0):
        self.pattern, self._given = pattern, flags

    def __getattr__(self, name: str):          # only for what is not set yet: search, match, sub, flags ...
        if name.startswith("__"):
            raise AttributeError(name)
        real = _re.compile(self.pattern, self._given)
        self.__dict__.update({k: getattr(real, k) for k in ("search", "match", "fullmatch", "sub", "subn", "split", "findall",
                                                            "finditer", "flags", "groups", "groupindex")})
        return getattr(real, name)

    def __repr__(self) -> str:
        return f"Lazy({self.pattern!r})"


def compile(pattern, flags=0):  # noqa: A001
    if isinstance(pattern, str) and _sys._getframe(1).f_code.co_name == "<module>":
        return Lazy(pattern, int(flags))
    return _re.compile(pattern, flags)
