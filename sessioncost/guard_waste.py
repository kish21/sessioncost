"""Stop token waste before it happens: an agent about to read a whole big file (Read tool, or cat / type /
Get-Content without head or tail) is turned back once, with a smaller way to get what it needs. So is one about to
read a whole file it already read in this chat and that has not changed since, when the step does nothing else: a command
with anything new in it runs. Reading the same file again goes
through, so an agent that really needs all of it is never stuck.

Runs when the guard is on (for every chat, or this chat by /liveguard) or token tips are on. It is a token tip, not a
guard block: nothing is asked of the user and the guard's counts are not touched.
What was turned back and not read after all is counted (kept): an estimate, by file size, and never more than one read or
command puts into a chat (READ_MOST, SHOWN_MOST).
A chat that was compacted starts anew (forget_reads); a helper agent has its own list where the agent names it.
Left out: command output and web pages (their size is known only after they ran: the report covers them), and
Cursor's file-read hook (it says nothing about a line range, and it also runs for files the user attaches)."""
from __future__ import annotations

import json
import os
import re
import struct
from pathlib import Path
from typing import NamedTuple

from .guard_checks import _BUILD_SUFFIXES, _LOCK_NAMES, _cmd_read_paths
from .guard_store import _read, _safe_id, _write, fix_auto_on, guard_on, home

BIG_BYTES = 40_000        # about 10k tokens: the size the big-results check calls huge (fixes/big_results.py)
REREAD_TOKENS = 2_000     # a smaller file read again costs less than the extra step a tip takes
LOCK_BYTES = 12_000       # about 3k tokens: a lockfile or build bundle (fixes/big_results.py LOCKFILE_TOKENS)
# the most one step brings in: Claude Code's Read stops at 25,000 tokens and its shell output at 30,000 characters. The other
# agents' limits differ and are not all documented, so the same numbers count there: rather too little saved than too much
READ_MOST = 25_000
SHOWN_MOST = 7_500
_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_IMG_FALLBACK_TOKENS = 1_600
_IMG_MAX_TOKENS = 4_784   # a larger picture is scaled down before the model sees it (Claude's vision docs, 2026-12-25)
_SOF_MARKERS = frozenset({0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})


def _image_size(p: Path) -> tuple[int, int] | None:
    """(width, height) in pixels from an image header (PNG, JPEG, GIF, WebP, BMP), else None."""
    try:
        with p.open("rb") as f:
            buf = f.read(65_536)
    except OSError:
        return None
    n = len(buf)
    if n >= 24 and buf[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", buf[16:24])
    if n >= 10 and buf[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", buf[6:10])
    if n >= 26 and buf[:2] == b"BM":
        w, h = struct.unpack("<ii", buf[18:26])
        return (w, abs(h)) if w > 0 and h != 0 else None
    if n >= 30 and buf[:4] == b"RIFF" and buf[8:12] == b"WEBP":
        chunk = buf[12:16]
        if chunk == b"VP8X":
            w = 1 + int.from_bytes(buf[24:27], "little")
            h = 1 + int.from_bytes(buf[27:30], "little")
            return (w, h)
        if chunk == b"VP8L":
            bits = struct.unpack("<I", buf[21:25])[0]
            return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
        if chunk == b"VP8 " and buf[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", buf[26:30])
            return (w & 0x3FFF, h & 0x3FFF)
        return None
    if n >= 4 and buf[:2] == b"\xff\xd8":
        i = 2
        while i + 1 < n:
            if buf[i] != 0xFF:
                return None
            while i < n and buf[i] == 0xFF:
                i += 1
            if i >= n:
                return None
            marker = buf[i]
            i += 1
            if marker in (0xD8, 0xD9, 0xDA) or 0xD0 <= marker <= 0xD7:
                if marker in (0xD9, 0xDA):
                    return None
                continue
            if i + 2 > n:
                return None
            seg = struct.unpack(">H", buf[i:i + 2])[0]
            if seg < 2 or i + seg > n:
                return None
            if marker in _SOF_MARKERS and seg >= 7:
                h, w = struct.unpack(">HH", buf[i + 3:i + 7])
                return (w, h)
            i += seg
    return None


def _image_tokens(p: Path) -> int:
    """One token for each 28 x 28 pixels, up to the most one picture can cost; no size found: a typical screenshot."""
    dims = _image_size(p)
    if dims and dims[0] > 0 and dims[1] > 0:
        return min(_IMG_MAX_TOKENS, -(-dims[0] // 28) * -(-dims[1] // 28))
    return _IMG_FALLBACK_TOKENS


# folders of made or downloaded files: nobody reads those whole
_MADE = re.compile(r"/(?:dist|build|node_modules|\.?venv|\.next|site-packages|__pycache__|coverage)/")


def waste_path(sid: str) -> Path:
    return home() / f"{_safe_id(sid)}.waste.json"


def _on(sid: str) -> bool:
    cfg = _read(home() / "config.json", {})
    return guard_on(cfg) or fix_auto_on(cfg)


class _File(NamedTuple):
    path: str
    tokens: int
    big: bool                 # too big to read whole
    version: list             # [time changed, size]: the same as at the last read = unchanged


def _file(raw: str, cwd: str, *, as_image: bool = True) -> _File | None:
    """What reading this file whole would add, or None when it is no file."""
    raw = (raw or "").strip()
    if not raw:
        return None
    p = Path(os.path.expanduser(raw))
    p = Path(os.path.normpath(p if p.is_absolute() or not cwd else Path(cwd) / p))     # a/../b.py is b.py
    try:
        s = p.stat() if p.is_file() else None
    except OSError:
        s = None
    if s is None:
        return None
    t, version = str(p).replace("\\", "/").lower(), [s.st_mtime_ns, s.st_size]
    if as_image and t.endswith(_IMG_EXTS):
        toks = _image_tokens(p)
        return _File(str(p), toks, False, version)      # never too big: the most one costs is half a big file
    lock = t.rsplit("/", 1)[-1] in _LOCK_NAMES or t.endswith(_BUILD_SUFFIXES) or bool(_MADE.search(t))
    return _File(str(p), max(1, round(s.st_size / 4)), s.st_size >= (LOCK_BYTES if lock else BIG_BYTES), version)


def _whole_reads(a, cwd: str) -> list[_File]:
    if a.kind == "read" and not getattr(a, "ranged", False):
        found = [_file(raw, cwd) for raw in (a.target or "").splitlines()]
    elif a.kind == "command":
        from .guard_reads import _from, cd_target
        found, here = [], ""
        for part in re.split(r"&&|\|\||;|\n", a.target or ""):               # cd sub && cat big.json: the file is in sub
            if (to := cd_target(part)) is None:
                break
            if to:
                here = _from(here, to)
            else:
                found += [_file(_from(here, raw), cwd, as_image=False) for raw in _cmd_read_paths(part)[1]]
    else:
        return []
    return [f for f in found if f]


# parts of a command that add nothing new: a label, and a pipe that passes on all it gets
_NOTHING_NEW = re.compile(r"^\s*(?:echo\b[^$`<>&()]*|(?:cat|less|more|sort|nl|tac|Out-String|Out-Host|Sort-Object)\s*)$", re.I)
_NO_ERRORS = re.compile(r"\s2>\s*(?:/dev/null|\$null|&1)(?=\s|$)", re.I)


def _nothing_else(a, cwd: str) -> list[_File]:
    """The files of a step that only reads whole files; [] when any part of it does or shows something else."""
    if a.kind == "read":
        found = [_file(raw, cwd) for raw in (a.target or "").splitlines() if raw.strip()]
        return found if all(found) else []
    from .guard_reads import _CD_UNSURE, _from, _pipeline_read_paths, _split_cmd, cd_target
    cmd, found, here = _NO_ERRORS.sub("", a.target or ""), [], ""
    if _CD_UNSURE.search(cmd):
        return []
    for part in _split_cmd(cmd):
        if not part.strip() or _NOTHING_NEW.match(part):
            continue
        if (to := cd_target(part)) is None:
            return []
        if to:
            here = _from(here, to)
            continue
        files = [_file(_from(here, raw), cwd, as_image=False) for raw in _pipeline_read_paths(part)]
        if not files or not all(files):       # another program, or a word that is no file (`>`, `$(...)`, `&`)
            return []
        found += files
    return found


def _tip(turned: list[_File], repeat: bool, most: int) -> str:
    if repeat:                                # the user sees this line too: first what it means for them
        names = ", ".join(f"`{os.path.basename(f.path)}`" for f in turned)
        saved = max(1, round(sum(min(f.tokens, most) for f in turned) / 1000))
        return (f"SessionCost skipped a repeat read of {names} (~{saved}k tokens saved). Nothing for you to do. "
                "For the agent: it was read in this chat and has not changed since, so use what you have. If it is no "
                "longer in your context, read it again: it will go through.")
    names = ", ".join(f"`{os.path.basename(f.path)}` (~{max(1, round(f.tokens / 1000))}k tokens)" for f in turned)
    advice = ("Search it first, or read only the lines you need (a line range, or head / tail). "
              "If you really need the whole file, read it again: it will go through.")
    return f"SessionCost token tip: this reads all of {names}, and every later message sends it again. {advice}"


def stop(inp: dict) -> dict | None:
    """The pre-step answer that turns back a whole read, else None: a big file the first time in this chat, or a file
    already read whole and unchanged since (once for each version of it)."""
    from .guard_decide import step_of
    sid, cwd = str(inp.get("session_id") or ""), str(inp.get("cwd") or "")
    if inp.get("_agent") == "cursor" and inp.get("tool_name") == "Read":
        return None
    a = step_of(str(inp.get("tool_name") or ""), inp.get("tool_input") or {}, str(inp.get("tool_use_id") or ""))
    if a.kind not in ("read", "command") or not _on(sid):
        return None
    files = [f for f in _whole_reads(a, cwd) if f.big or f.tokens >= REREAD_TOKENS]
    if not files:
        return None
    st = _read(waste_path(sid), {})
    seen, reads, saved = st.get("files") or [], st.get("reads") or {}, st.get("saved") or {}
    key = lambda f: f"{inp.get('agent_id') or ''}|{os.path.normcase(f.path)}"      # a helper agent's reads are its own
    new = [f for f in files if f.big and key(f) not in seen]
    again = [f for f in files if f not in new and reads.get(key(f)) == f.version]   # told once: a third item is added
    if again and not new:                     # a command that also does something new runs (owner, 2026-12-27)
        whole, same = _nothing_else(a, cwd), {key(f) for f in again}
        again = again if whole and all(key(f) in same for f in whole) else []
    turned, most = new or again, READ_MOST if a.kind == "read" else SHOWN_MOST
    if turned:                                # the project expects this read: `big_read <file>` in .sessioncost-allow
        from . import risks
        from .guard_switch import _project
        turned = [] if risks._allowed(a, "big_read", risks.read_allow(_project(inp)), _project(inp)) else turned
    if turned:
        seen = seen + [key(f) for f in new]
        reads.update({} if new else {key(f): [*f.version, "told"] for f in again})
        saved.update({key(f): min(f.tokens, most) for f in turned})
    else:                                     # it is read now
        reads.update({key(f): f.version for f in files if (reads.get(key(f)) or [])[:2] != f.version})
        saved = {k: v for k, v in saved.items() if k not in {key(f) for f in files}}
    _write(waste_path(sid), {**st, "files": seen[-200:], "reads": dict(list(reads.items())[-200:]), "saved": saved})
    if not turned:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": _tip(turned, not new, most)}}


def forget_reads(sid: str) -> None:
    """The chat was compacted or opened again: what was read before may no longer be in the agent's context."""
    if st := _read(waste_path(sid), {}):
        _write(waste_path(sid), {**st, "reads": {}})


def _asked_lines(path: str, ti: dict) -> int | None:
    """About how many tokens the asked line range of a file holds; None when the step names no range."""
    first, last = ti.get("StartLine"), ti.get("EndLine")
    try:
        first, last = int(first or 1), int(last) if last else None
        if not (ti.get("StartLine") or last):
            return None
        with open(path, "rb") as f:
            return sum(len(ln) for n, ln in zip(range(1, (last or 10**9) + 1), f) if n >= first) // 4
    except (OSError, TypeError, ValueError):
        return None


def read_part(inp: dict) -> None:
    """After a step that showed part of a file turned back before (a line range, head, a search in it): that part is in the
    chat after all, so it no longer counts as kept out."""
    from .guard_decide import step_of
    sid = str(inp.get("session_id") or "")
    st = _read(waste_path(sid), {})
    saved = st.get("saved") or {}
    a = step_of(str(inp.get("tool_name") or ""), inp.get("tool_input") or {}, "") if saved else None
    if not a or a.kind not in ("read", "command", "search"):
        return
    resp, said = inp.get("tool_response"), f"{a.target or ''}\n{getattr(a, 'paths', '') or ''}".replace("\\", "/").lower()
    shown = len(resp if isinstance(resp, str) else json.dumps(resp, ensure_ascii=False) if resp is not None else "") // 4
    mine = {k: k.split("|", 1)[-1].replace("\\", "/").lower() for k in saved if k.split("|", 1)[0] == str(inp.get("agent_id") or "")}
    root = str(inp.get("cwd") or "").replace("\\", "/").lower().rstrip("/") + "/"
    named = lambda name: re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", said)
    # by its path, whole or from the project's folder; by its name alone only when one file here has that name
    hits = [k for k, p in mine.items() if named(p) or (p.startswith(root) and "/" in p[len(root):] and named(p[len(root):]))] or \
        [k for k, p in mine.items() if named(os.path.basename(p))]
    if inp.get("_no_text") and not resp and len(hits) == 1:    # Antigravity says nothing of what a step showed: the lines it
        lines = _asked_lines(hits[0].split("|", 1)[-1], inp.get("tool_input") or {}) if a.kind == "read" else None    # asked for,
        shown = int(saved[hits[0]] or 0) if lines is None else lines                 # else as if all of it was shown
    if shown and len(hits) == 1:
        _write(waste_path(sid), {**st, "saved": {**saved, hits[0]: max(0, int(saved[hits[0]] or 0) - shown)}})


def kept(sid: str) -> int:
    """About how many tokens the tips kept out of this chat: files turned back and not read whole after all."""
    return sum(int(v or 0) for v in (_read(waste_path(sid), {}).get("saved") or {}).values())


def kept_line(inp: dict, others: bool) -> str:
    """After an answer: what the tips kept out of the chat, when it grew. Claude Code shows it. Codex pays tokens to
    say it, so there it only goes along with another line. The other agents drop the line: the report has it."""
    agent, sid = str(inp.get("_agent") or "claude"), str(inp.get("session_id") or "")
    if agent != "claude" and not (agent == "codex" and others):
        return ""
    st, total = _read(waste_path(sid), {}), kept(sid)
    if total == int(st.get("shown") or 0):
        return ""
    _write(waste_path(sid), {**st, "shown": total})
    if total < max(1_000, int(st.get("shown") or 0)):
        return ""
    return f"SessionCost: about {round(total / 1000)}k tokens kept out of this chat so far."
