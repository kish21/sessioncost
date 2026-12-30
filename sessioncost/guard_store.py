"""The guard's files: its folder, each chat's state, and the audit log (one JSON line per decision, chained by
SHA-256 so a changed or removed line shows)."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl
if sys.stderr is None:       # pythonw.exe with no error channel: a line about an error may not stop the answer (2026-12-29)
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

def _default_home() -> Path:
    """SESSIONCOST_GUARD_DIR (tests, tools) only when it is a full path outside the folder the hook runs in: a project
    could set it to a folder of its own and switch the guard off from there (outside review 12-22)."""
    mine = Path.home() / ".sessioncost" / "guard"
    env = os.environ.get("SESSIONCOST_GUARD_DIR") or ""
    if not env or not os.path.isabs(env):
        return mine
    try:
        here, there = os.path.normcase(os.path.realpath(os.getcwd())), os.path.normcase(os.path.realpath(env))
    except (OSError, ValueError):
        return mine
    return mine if there == here or there.startswith(here.rstrip("\\/") + os.sep) else Path(env)


def home() -> Path:
    """The guard's folder, looked up on guard.py at each call: tools/guard_check.py points guard.home at a folder of
    its own, and every guard module must follow it there."""
    from . import guard
    return guard.home()


_VIEW = threading.local()    # guard_late.py: a hook without the lock works on its own copy of the chat's state
BUSY = (0.01, 0.02, 0.04, 0.08, 0.15, 0.2)      # Windows: a file another program has open, tried again after these seconds


def _again(do):
    """do(), again a few times when Windows says the file is in use at this moment."""
    for s in BUSY:
        try:
            return do()
        except PermissionError:
            time.sleep(s)
    return do()


def _read(p: Path, default):
    if getattr(_VIEW, "path", None) == p:
        return default if _VIEW.now is None else copy.deepcopy(_VIEW.now)
    try:
        return json.loads(_again(lambda: p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return default


def guard_on(cfg: dict) -> bool:
    """The guard is on for every chat unless you turned it off."""
    return cfg.get("on", True) is not False


def offline_on(cfg: dict | None = None) -> bool:
    """True when strict offline mode is on (SESSIONCOST_OFFLINE=1 or config.json "offline": true).
    Guarantees zero outbound network calls across the guard, price updates and self-updates."""
    env = (os.environ.get("SESSIONCOST_OFFLINE") or "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    if cfg is None:
        cfg = _read(home() / "config.json", {})
    return bool(cfg.get("offline"))


def fix_auto_on(cfg: dict) -> bool:
    """The to-do list after each answer is on unless you turned it off."""
    return cfg.get("fix_auto", True) is not False


def _write(p: Path, data) -> None:
    if getattr(_VIEW, "path", None) == p:
        _VIEW.now = copy.deepcopy(data)
        return
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # yours only (0o600), through a temp name of its own (outside review 12-22: default modes, one fixed .tmp name)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data))
        _again(lambda: os.replace(tmp, p))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _safe_id(sid: str) -> str:
    return re.sub(r"[^\w.-]", "_", str(sid or "unknown"))[:80]


def state_path(sid: str) -> Path:
    return home() / f"{_safe_id(sid)}.state.json"


def chat_state(sid: str) -> dict | None:
    """What the guard knows of a chat; None when it is off. "Turn the guard off" removes these files, but a step being
    checked at that moment writes its own back: the switch decides, not the file (seen live 2026-12-27)."""
    return _read(state_path(sid), None) if guard_on(_read(home() / "config.json", {})) else None


STALE_S = 2 * 24 * 3600    # a chat's state left behind (its end hook can be cancelled when Claude Code exits fast)
KEPT_S = 90 * 24 * 3600     # what a chat that may be resumed still has to know
_KEPT = ("key_seen", "untrusted", "outside", "poisoned", "await_yes", "phrase_for")    # the last two: a step waiting for you


def drop_state(p: Path) -> None:
    """Remove a chat's state. What came into the chat stays in it when it is resumed, so that much is kept."""
    try:
        st = _read(p, None)
        if left := {k: st[k] for k in _KEPT if st.get(k)} if isinstance(st, dict) else {}:
            _write(p.with_name(p.name.replace(".state.json", ".kept.json")), left)
        elif isinstance(st, dict):            # an older note may still name a step you have answered since
            p.with_name(p.name.replace(".state.json", ".kept.json")).unlink(missing_ok=True)
        p.unlink()
    except OSError:
        pass


def kept(sid: str) -> dict:
    """What an ended chat still knows, for when it is resumed."""
    left = _read(home() / f"{_safe_id(sid)}.kept.json", {})
    return {k: left[k] for k in _KEPT if left.get(k)} if isinstance(left, dict) else {}


def clear_stale() -> None:
    now = time.time()
    # a lock: once its own file is old or gone
    for pat in ("*.state.json", "*.waste.json", "*.break.json", "*.kept.json", "*.state.json.lock", "*.jsonl.lock", "late/*.json"):
        for p in home().glob(pat):
            try:
                own = p.with_suffix("") if pat.endswith(".lock") else p
                if now - max(p.stat().st_mtime, own.stat().st_mtime if own.exists() else 0) > (KEPT_S if pat == "*.kept.json" else STALE_S):
                    drop_state(p) if pat == "*.state.json" else p.unlink()
            except OSError:
                pass


def log_path(sid: str) -> Path:
    return home() / f"{_safe_id(sid)}.jsonl"


def project_allow_path(cwd: str) -> Path:
    raw = os.path.normcase(os.path.normpath(str(cwd or ".")))
    name = re.sub(r"[^\w.-]", "_", Path(str(cwd or ".")).name or "root")[:40]
    return home() / "projects" / f"{name}-{hashlib.sha1(raw.encode()).hexdigest()[:8]}.json"



def terminal_project(cwd: str) -> str:
    """The project a terminal command is about: the nearest folder from here up that has allow rules, else the
    repository's main folder, else here. The home folder and what is above it are never a project."""
    here = Path(cwd or ".").resolve()
    for d in [here, *here.parents]:
        if d == Path.home().resolve() or d == d.parent:
            break
        if (d / ".sessioncost-allow").is_file() or project_allow_path(str(d)).is_file() or (d / ".git").exists():
            return str(d)
    return cwd


def _same_dir(a: str, b: str) -> bool:
    n = lambda p: os.path.normcase(os.path.normpath(str(p or "")))
    return bool(a and b) and n(a) == n(b)


# ---- the audit log: one JSON line per decision, each carrying the hash of the line before ----
def _last_line(fh) -> bytes:
    """The file's last line, however long, with its line break if it has one."""
    pos = fh.seek(0, 2)
    tail = b""
    while pos > 0 and b"\n" not in tail[:-1]:
        step = min(65536, pos)
        pos -= step
        fh.seek(pos)
        tail = fh.read(step) + tail
    return tail[tail.rfind(b"\n", 0, max(0, len(tail) - 1)) + 1:]


def _prev_hash(p: Path) -> tuple[str, bool]:
    """(the last entry's hash, whether the file ends with a line break). The zero hash for a new or empty log;
    "broken" when the last line is not a whole entry, so the next one never claims to continue a good chain."""
    try:
        with open(p, "rb") as fh:
            last = _last_line(fh)
    except FileNotFoundError:
        return "0" * 64, True
    except OSError:
        return "broken", True
    if not last.strip():
        return "0" * 64, True
    try:
        h = json.loads(last).get("h")
    except (ValueError, AttributeError):
        h = None
    return (h if isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h) else "broken"), last.endswith(b"\n")


LOCK_WAIT = 2.0                                 # seconds one hook waits for another hook of the same chat
STATE_WAIT = 5.0                                # ... for the chat's state: hooks time out at 10 s


@contextlib.contextmanager
def _locked(p: Path, wait: float | None = None):
    """Hold <p>.lock while it is read and written, so two hooks of one chat at once cannot fork the log's chain or
    overwrite each other's state; other chats have their own lock. Yields False when the lock could not be had in
    time (`wait` seconds, default LOCK_WAIT). The system lets go of the lock when a process dies holding it."""
    try:
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(str(p) + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        yield False
        return
    got, end = False, time.monotonic() + (LOCK_WAIT if wait is None else wait)
    try:
        while True:
            try:
                if os.name == "nt":
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                got = True
                break
            except OSError:
                if time.monotonic() > end:
                    break
                time.sleep(0.01)
        yield got
    finally:
        if got:
            try:
                if os.name == "nt":
                    os.lseek(fd, 0, 0)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def append_log(sid: str, entry: dict) -> dict:
    p = log_path(sid)
    with _locked(p) as got:
        prev, whole = _prev_hash(p)
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry, "prev": prev, **({} if got else {"unlocked": True})}
        entry["h"] = hashlib.sha256((prev + json.dumps(entry, sort_keys=True)).encode("utf-8")).hexdigest()
        with os.fdopen(os.open(str(p), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8") as fh:
            fh.write(("" if whole else "\n") + json.dumps(entry) + "\n")   # a cut-off last line stays on its own
    return entry


_EXT: list = []


def ext(name: str, *args, default=None):
    """The hand-off to an add-on, only where one is installed (sessioncost/private; this tool ships none). Absent or
    broken, it changes nothing, sends nothing and never stops a step."""
    if not _EXT:
        try:
            from .private import hooks
        except ImportError:
            hooks = None
        _EXT.append(hooks)
    if _EXT[0] is None:
        return default
    try:
        return getattr(_EXT[0], name)(*args)
    except Exception as e:                    # an add-on must never break the guard
        import sys
        sys.stderr.write(f"SessionCost guard: add-on: {type(e).__name__}: {e}\n")
        return default


def verify_status(p: Path) -> dict:
    """{"status", "entries", "error"}. status: intact (every line's hash matches its content and the line before it),
    empty, missing, unreadable, corrupted (a line edited, removed or not an entry) or incomplete (a write was cut off:
    the last line, or a line the guard's next entry marks as "broken"). error names the first bad line, never its
    content."""
    try:
        text = Path(p).read_bytes().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return {"status": "missing", "entries": [], "error": None}
    except OSError as e:
        return {"status": "unreadable", "entries": [], "error": type(e).__name__}
    if not text.strip():
        return {"status": "empty", "entries": [], "error": None}
    lines = text.splitlines()
    entries, prev, status, error = [], "0" * 64, "intact", None
    for i, line in enumerate(lines, 1):
        try:
            e = json.loads(line)
            if not isinstance(e, dict):
                raise ValueError
        except ValueError:
            if status == "intact":
                cut = (i == len(lines) and not text.endswith("\n")) or (i < len(lines) and '"prev": "broken"' in lines[i])
                status, error = ("incomplete", f"line {i} was cut off") if cut else ("corrupted", f"line {i} is not an entry")
            prev = "broken"                           # what the guard's next entry says it follows
            continue
        h = e.pop("h", "")
        h = h if isinstance(h, str) else ""           # a damaged entry: named below, never a crash
        if e.get("prev") != prev or hashlib.sha256((prev + json.dumps(e, sort_keys=True)).encode("utf-8")).hexdigest() != h:
            if status == "intact":
                status, error = "corrupted", f"line {i} was changed, or a line before it removed"
        prev = h
        entries.append(e)
    return {"status": status, "entries": entries, "error": error}


def verify_log(p: Path) -> tuple[bool, list[dict]]:
    """(intact, entries): intact only when the log was read and every line checks out (an empty log has nothing
    edited); a missing, unreadable, corrupted or cut-off log is not. verify_status says which."""
    v = verify_status(p)
    return v["status"] in ("intact", "empty"), v["entries"]
