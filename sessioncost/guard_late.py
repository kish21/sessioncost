"""A hook that did not get its turn with the chat's state (2026-12-26, issue #55).

An agent that runs many steps at once starts as many hooks; they take turns with a lock. One that waits too long goes on
without it, and used to write the whole state back over what the others had saved: an ask was lost, or an injected page's
mark. Now it works on a copy of its own and leaves only what it changed in <guard folder>/late/. The hook that holds the
lock adds that when it starts and when it ends; the late one adds it itself if the lock is free by then."""
from __future__ import annotations

import contextlib
import copy
import json
import os
from pathlib import Path

from . import guard_store
from .guard_store import _VIEW, _locked, _read, _write

LAST_TRY = 0.5               # seconds the late hook waits for the lock once more, to add its changes itself
_MAPS = {"asked", "reps", "fails", "pages", "phrase_for"}                     # joined name by name
_LISTS = {"once", "learned", "tipped", "made", "fresh", "bad_servers"}        # joined item by item
_COUNTS = {"asked_turn", "blocked_turn"}                                      # added up
# everything else is one value: the new one, and an emptied one only when nobody else set it since


def _changes(old: dict, new: dict) -> dict:
    """What one hook changed, by the state's names."""
    out = {}
    for k in old.keys() | new.keys():
        was, now = old.get(k), new.get(k)
        if was == now:
            continue
        if k in _MAPS:
            was, now = was or {}, now or {}
            out[k] = {"add": {n: v for n, v in now.items() if n not in was or was[n] != v}, "out": [n for n in was if n not in now]}
        elif k in _LISTS:
            was, now = was or [], now or []
            out[k] = {"add": [x for x in now if x not in was], "out": [x for x in was if x not in now]}
        elif k in _COUNTS:
            out[k] = {"more": int(now or 0) - int(was or 0)}
        else:
            out[k] = {"new": now, "was": was}
    return out


def _signs(v) -> bool:
    return isinstance(v, dict) and bool(v.get("signs"))


def _add(st: dict, changes: dict) -> None:
    for k, c in changes.items():
        cur = st.get(k)
        if k in _MAPS:
            st[k] = {n: v for n, v in {**(cur or {}), **c["add"]}.items() if n not in c["out"]}
        elif k in _LISTS:
            kept = [x for x in cur or [] if x not in c["out"]]
            st[k] = kept + [x for x in c["add"] if x not in kept]
        elif k in _COUNTS:
            st[k] = max(0, int(cur or 0) + c["more"])
        elif cur == c["was"] or (c["new"] and not (_signs(cur) and not _signs(c["new"]))):
            if c["new"] is None:
                st.pop(k, None)
            else:
                st[k] = c["new"]


def _folder() -> Path:
    return guard_store.home() / "late"


def _left(p: Path) -> list[Path]:
    """The changes late hooks of this chat left, the oldest first."""
    head = p.name.removesuffix(".state.json") + "."
    try:
        found = [e.path for e in os.scandir(_folder()) if e.name.startswith(head) and e.name.count(".") == head.count(".") + 1
                 and e.name.endswith(".json")]
        return sorted(map(Path, found), key=lambda f: f.stat().st_mtime_ns)
    except OSError:
        return []


def _with_left(p: Path, st: dict | None) -> tuple[dict | None, list[Path]]:
    files = _left(p)
    if not files:
        return st, []
    st = copy.deepcopy(st) if isinstance(st, dict) else {}
    for f in files:
        try:
            _add(st, _read(f, {}))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue                          # damaged: the others still count
    return st, files


def add_left(p: Path) -> None:
    """With the lock held: what late hooks left goes into the chat's state."""
    st, files = _with_left(p, _read(p, None))
    if files and st:
        _write(p, st)
    for f in files:
        with contextlib.suppress(OSError):
            f.unlink()


@contextlib.contextmanager
def state_turn(p: Path, wait: float):
    """One hook's turn with the chat's state. Yields False when the lock was not free in `wait` seconds."""
    with _locked(p, wait) as got:
        if got:
            add_left(p)
            try:
                yield True
            finally:
                add_left(p)
            return
    before = _with_left(p, _read(p, None))[0]
    _VIEW.path, _VIEW.now = p, copy.deepcopy(before)
    try:
        yield False
    finally:
        now, _VIEW.path = _VIEW.now, None
        if isinstance(now, dict) and (changed := _changes(before or {}, now)):
            _write(_folder() / f"{p.name.removesuffix('.state.json')}.{os.urandom(6).hex()}.json", json.loads(json.dumps(changed)))
            with _locked(p, LAST_TRY) as got:
                if got:
                    add_left(p)
