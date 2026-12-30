"""Cursor chats: one SQLite file for all of them, <Cursor user dir>/globalStorage/state.vscdb, table cursorDiskKV
(Windows: %APPDATA%/Cursor/User; macOS: ~/Library/Application Support/Cursor/User; Linux: ~/.config/Cursor/User;
or set CURSOR_STATE_DB to the file).

What it holds (checked on the 2026 builds):
- `composerData:<chat id>`: the chat: name, workspace folder, model, the ordered list of its messages
  (`fullConversationHeadersOnly`), helper chats (`subagentComposerIds`), the setup split with Cursor's own token
  estimates (`promptTokenBreakdown`: system prompt, tool definitions, rules, skills, MCP) and the context size of the
  last call (`contextTokensUsed`);
- `bubbleId:<chat id>:<message id>`: one message. type 1 = you, type 2 = the agent: text, thinking, or one tool call
  (`toolFormerData`: name, params, result, `modelCallId` shared by every tool asked for in one model reply).

Cursor does not keep token counts on this machine (every `tokenCount` is 0), so tokens are ESTIMATED: each call is
rebuilt from the messages, its size from the text it carried (characters / 4), scaled so the last call matches
the context size Cursor recorded. File reads usually keep only `{"totalLinesInFile": N}`, so a repeat of the same
file, the same part and the same length is only a likely repeat. Cache hits are not in this file: an estimate
shows none, and exact numbers come from Cursor's usage export (a CSV from the dashboard), which `apply_usage_csv`
spreads over the turns it covers. A user message can also carry attached rules, files and folders; their size is
counted and their text is not kept.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from ..textflags import fingerprint, text_flags
from ..model import Action, Call, Event, Helper, Session, Setup, SetupPart, Turn, Usage, said_kind
from .claude import short, ts
from .codex import _name
from .cursor_steps import _ms, _params, _reply_id, describe
# Names other modules and tests use as cursor.<name>; they live in cursor_usage.py.
from .cursor_usage import apply_usage_csv, is_usage_csv, read_usage_csv  # noqa: F401

USER, AGENT = 1, 2
SETUP_IDS = {"system_prompt", "tools", "rules", "skills", "mcp", "subagents"}


def state_db() -> Path:
    if os.environ.get("CURSOR_STATE_DB"):
        return Path(os.environ["CURSOR_STATE_DB"]).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "Cursor" / "User" / "globalStorage" / "state.vscdb"


@dataclass(frozen=True)
class CursorChat:
    """One Cursor chat inside the shared database; stands in for a session file."""
    db: Path
    id: str

    @property
    def stem(self) -> str:
        return self.id

    @property
    def name(self) -> str:
        return f"cursor-{self.id}"

    def is_file(self) -> bool:
        return self.db.is_file()

    def __str__(self) -> str:
        return f"{self.db}#{self.id}"


def connect(db: Path) -> sqlite3.Connection:
    import urllib.parse
    return sqlite3.connect(f"file:{urllib.parse.quote(Path(db).as_posix(), safe='/:')}?mode=ro", uri=True)


def _value(con: sqlite3.Connection, key: str) -> dict:
    row = con.execute("select value from cursorDiskKV where key = ?", (key,)).fetchone()
    try:
        v = json.loads(row[0]) if row and row[0] else {}
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def with_prefix(con: sqlite3.Connection, prefix: str, cols: str = "value"):
    """Rows whose key starts with `prefix`, through the key's index. `key like 'x%'` reads the whole store instead
    (Cursor's is often hundreds of MB): seconds on a cold disk."""
    end = prefix[:-1] + chr(ord(prefix[-1]) + 1)
    return con.execute(f"select {cols} from cursorDiskKV where key >= ? and key < ?", (prefix, end))


def chats(con: sqlite3.Connection) -> list[dict]:
    out = []
    for (v,) in with_prefix(con, "composerData:"):
        try:
            d = json.loads(v) if v else None
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("composerId"):
            out.append(d)
    return out


def helper_ids(all_chats: list[dict]) -> set[str]:
    return {x for d in all_chats for k in ("subagentComposerIds", "subComposerIds") for x in d.get(k) or []}


def workspace(d: dict) -> str:
    uri = (d.get("workspaceIdentifier") or {}).get("uri") or {}
    return str(uri.get("fsPath") or "") if isinstance(uri, dict) else ""


class _Builder:
    """Rebuilds model calls from Cursor messages, with sizes in characters (turned into tokens afterwards)."""

    def __init__(self, agent: str, model: str):
        self.agent = agent
        self.model = model
        self.calls: list[Call] = []
        self.sizes: list[dict] = []          # per call: chars that came in before it, chars it wrote
        self.history = 0                     # characters of conversation so far
        self.cur: Call | None = None
        self.cur_group = None
        self.last_was_tool = False

    def _new(self, when) -> Call:
        n = len(self.calls) + 1
        c = Call(n=n, msg_id=f"{self.agent}#{n}", agent=self.agent, model=self.model, usage=Usage(),
                 ts_first=when, ts_last=when)
        self.calls.append(c)
        self.sizes.append({"in": self.history, "out": 0})
        self.cur, self.last_was_tool = c, False
        return c

    def user(self, text: str) -> None:
        self.history += len(text)
        self.cur, self.cur_group, self.last_was_tool = None, None, False

    def agent_msg(self, b: dict, when) -> Call:
        t = b.get("toolFormerData") if isinstance(b.get("toolFormerData"), dict) else None
        group = _reply_id(t) if t else None
        # A reply is its thinking and text, then the tools it asked for (all with one reply id). Anything after
        # those tools, or a tool from another reply, is the next model call.
        if self.cur is None or (self.last_was_tool and (t is None or group != self.cur_group)) or \
                (t is not None and self.cur_group is not None and group and group != self.cur_group):
            self._new(when)
            self.cur_group = None
        c = self.cur
        c.ts_last = when or c.ts_last
        think = b.get("thinking")
        if isinstance(think, str):
            try:
                think = json.loads(think)
            except ValueError:
                think = {"text": think}
        think_text = str(think.get("text") or "") if isinstance(think, dict) else ""
        text = str(b.get("text") or "")
        c.thinking_chars += len(think_text)
        c.text_chars += len(text)
        if text.strip() and not c.first_text:
            c.first_text = short(text, 120)
        if text.strip():
            c.last_text = text.strip()[-300:]
        out = len(text) + len(think_text)
        if t is not None:
            name = str(t.get("name") or "?")
            p = _params(t)
            kind, label, target = describe(name, p)
            raw = str(t.get("params") or t.get("rawArgs") or "")
            result = str(t.get("result") or "")
            fp, guessed, size = (fingerprint(result) if result else ""), False, len(result)
            lines = re.fullmatch(r'\{"totalLinesInFile":\s*(\d+)\}', result.strip()) if kind == "read" else None
            if lines:   # Cursor keeps only the line count: same file, same part, same length = likely the same text
                part = {k: p.get(k) for k in ("offset", "limit", "startLine", "endLine", "charsLimit") if p.get(k) is not None}
                total = int(lines[1])
                shown = min(int(part.get("limit") or total), max(0, total - int(part.get("offset") or 0)))
                fp, guessed, size = fingerprint(f"{target}|{json.dumps(part, sort_keys=True)}|{total}"), True,                     shown * 35          # the lines this part covers, about 35 characters a line
            written = sum(len(str(p.get(k) or "")) for k in ("streamingContent", "contents", "code_edit", "newString"))
            c.actions.append(Action(id=str(t.get("toolCallId") or ""), tool=name, kind=kind, label=label,
                                    target=target, args_chars=len(raw), written_chars=written,
                                    result_chars=size, is_error=t.get("status") == "error", ts=when,
                                    result_hash=fp, result_guessed=guessed, result_flags=text_flags(result)))
            out += len(raw)
            self.history += size                  # a read of which only the line count is kept was sent in full
            self.cur_group = group or self.cur_group
            self.last_was_tool = True
        self.sizes[-1]["out"] += out
        self.history += out
        return c


def _scales(conv: list[float], setup_tokens: int, points: dict[int, int]) -> list[float]:
    """Per call, how much to scale its conversation part so the calls where Cursor recorded the context size match
    it exactly; between two such calls the scale moves in a straight line, before the first and after the last it
    stays. No usable point: 1 (text alone)."""
    known = sorted((i, (tok - setup_tokens) / conv[i]) for i, tok in points.items()
                   if 0 <= i < len(conv) and conv[i] > 0 and tok > setup_tokens)
    if not known:
        return [1.0] * len(conv)
    out = []
    for i in range(len(conv)):
        before = [p for p in known if p[0] <= i]
        after = [p for p in known if p[0] >= i]
        if not before or not after:
            out.append((after or before)[0 if not before else -1][1])
            continue
        (i0, r0), (i1, r1) = before[-1], after[0]
        out.append(r0 if i1 == i0 else r0 + (r1 - r0) * (i - i0) / (i1 - i0))
    return out


def _estimate(calls: list[Call], sizes: list[dict], setup_tokens: int, last_context: int | None,
              summary_tokens: int = 0, recent_tokens: int = 0,
              at_message: dict[int, int] | None = None) -> tuple[int, int | None]:
    """Fill each call's usage from character sizes. Returns (how many recorded context sizes the estimate is pinned
    to, the call where Cursor summarised the history, if it did).

    No summary: the conversation part is scaled so each call where Cursor recorded the context size matches it: the
    first call after a message of yours (`at_message`: call index -> Cursor's size when you sent it) and the last call
    (file reads keep only a short note here, so text alone undercounts). With a summary: Cursor recorded how big the
    summary is and how much came after it, so the summary goes where the remaining messages add up to that recent part."""
    if not calls:
        return 0, None
    conv = [s["in"] / 4 for s in sizes]
    scales, cut, points = [1.0] * len(conv), None, {}
    if summary_tokens and recent_tokens and last_context and setup_tokens + conv[-1] > last_context:
        cut = next((i for i, cv in enumerate(conv) if conv[-1] - cv <= recent_tokens), len(conv) - 1)
        cut = cut if cut > 0 else None
    else:
        points = {len(conv) - 1: last_context} if last_context else {}
        points.update(at_message or {})       # the size when you sent a message is that call's own input
        scales = _scales(conv, setup_tokens, points)
    pinned = sum(1 for i, tok in points.items() if 0 <= i < len(conv) and conv[i] > 0 and tok > setup_tokens)
    for i, (c, s, cv) in enumerate(zip(calls, sizes, conv)):
        part = summary_tokens + (cv - conv[cut]) if cut is not None and i >= cut else cv * scales[i]
        ctx = int(setup_tokens + part)
        # Cursor does not record cache hits in state.vscdb. A 5-minute gap is Claude's cache, not Cursor's,
        # so an estimate shows no re-read. A usage export fills the real cache numbers in later.
        out = max(1, s["out"] // 4)
        think = c.thinking_chars // 4
        c.usage = Usage(fresh_input=ctx, cache_read=0, output=out, thinking=min(think, out))
    return pinned, cut


def _path_of(item) -> str:
    if isinstance(item, str):
        return item
    if not isinstance(item, dict):
        return ""
    uri = item.get("uri")
    if isinstance(uri, dict):
        return str(uri.get("fsPath") or uri.get("path") or "")
    return str(item.get("path") or item.get("relativeWorkspacePath") or uri or "")


def _pills(b: dict) -> tuple[int, list[tuple[str, str, int]]]:
    """Context Cursor attached to one user message: (extra characters, events).

    Each event is (label, short text, characters). Rule and file bodies are counted for the
    size estimate and are not kept.
    """
    events: list[tuple[str, str, int]] = []
    rules = [r for r in b.get("cursorRules") or [] if isinstance(r, dict)]
    if rules:
        chars = sum(len(str(r.get("body") or "")) for r in rules)
        globbed = sum(1 for r in rules if r.get("isFromGlob"))
        always = len(rules) - globbed
        bits = []
        if always:
            bits.append(f"{always} always on")
        if globbed:
            bits.append(f"{globbed} only for matching files")
        names = ", ".join(short(str(r.get("name") or "a rule"), 40) for r in rules[:4])
        events.append((f"Cursor attached rules ({', '.join(bits)})", names, chars))
    ctx = b.get("context") if isinstance(b.get("context"), dict) else {}
    files = list(ctx.get("fileSelections") or []) + list(b.get("attachedCodeChunks") or [])
    if files:
        names, chars = [], 0
        for item in files:
            path = _path_of(item)
            names.append(_name(path) or "a file")
            body = ""
            if isinstance(item, dict):
                body = str(item.get("content") or item.get("text") or "")
            chars += len(body or path)
        events.append((f"you attached {len(files)} file" + ("s" if len(files) != 1 else ""),
                       ", ".join(names[:4]), chars))
    folders = list(ctx.get("folderSelections") or []) + list(b.get("attachedFolders") or [])
    if folders:
        names, chars = [], 0
        for item in folders:
            path = _path_of(item)
            names.append(_name(path) or "a folder")
            chars += len(path)
        events.append((f"you attached {len(folders)} folder" + ("s" if len(folders) != 1 else ""),
                       ", ".join(names[:4]), chars))
    return sum(chars for _, _, chars in events), events


class CursorReader:
    name = "cursor"

    def can_read(self, path) -> bool:
        return isinstance(path, CursorChat)

    def read(self, chat: CursorChat) -> Session:
        con = connect(chat.db)
        try:
            d = _value(con, f"composerData:{chat.id}")
            if not d:
                raise ValueError(f"no Cursor chat {chat.id} in {chat.db}")
            d, borrowed = _with_setup(con, d)
            s, b = self._chat(con, d, "main")
            s.source = str(chat)              # the database it was read from, which may not be this computer's own
            if borrowed:
                s.notes.append("Cursor had not yet saved how big this chat's setup (Step 0) is, so Step 0 is taken "
                               f"from your latest Cursor chat that has it (“{short(borrowed, 60)}”). "
                               "Run SessionCost again after the chat to get its own.")
            # helpers, and the helpers they started in turn (each read once; `parent` is who started it)
            queue = [(hid, "") for key in ("subagentComposerIds", "subComposerIds") for hid in d.get(key) or []]
            seen = {d.get("composerId")}
            while queue:
                hid, parent = queue.pop(0)
                if not hid or hid in seen:
                    continue
                seen.add(hid)
                hd = _value(con, f"composerData:{hid}")
                if not hd:
                    continue
                hd, _ = _with_setup(con, hd)
                hs, hb = self._chat(con, hd, "helper:" + hid[:12])
                name = short(hd.get("name") or "helper", 90)
                if hb.calls:
                    s.helpers.append(Helper(id=hid, description=name, agent_type="helper", calls=hb.calls,
                                            parent=parent))
                queue += [(x, name) for key in ("subagentComposerIds", "subComposerIds") for x in hd.get(key) or []]
        finally:
            con.close()
        from .claude import _turn_at
        for h in s.helpers:
            h.turn = _turn_at(s.turns, h.calls[0].ts_first if h.calls else None)
            for c in h.calls:
                c.turn = _turn_at(s.turns, c.ts_first) if c.ts_first else h.turn   # a helper can run across turns
        return s

    def _chat(self, con: sqlite3.Connection, d: dict, agent: str) -> tuple[Session, _Builder]:
        cid = str(d["composerId"])
        model = str((d.get("modelConfig") or {}).get("modelName") or "")
        s = Session(agent=self.name, session_id=cid, source=f"{state_db()}#{cid}", cwd=workspace(d),
                    title=str(d.get("name") or ""), tokens_exact=False)
        bubbles = {}
        for k, v in with_prefix(con, f"bubbleId:{cid}:", "key, value"):
            try:
                bubbles[k.removeprefix(f"bubbleId:{cid}:")] = json.loads(v)   # ids can hold ':' (".../s:0", ".../t:call-...")
            except (ValueError, TypeError):
                continue
        order = [h.get("bubbleId") for h in d.get("fullConversationHeadersOnly") or [] if isinstance(h, dict)]
        msgs = [bubbles[i] for i in order if i in bubbles] or [x for x in d.get("conversation") or []
                                                                if isinstance(x, dict)]
        builder = _Builder(agent, model)
        turns: list[Turn] = []
        last_agent = None
        at_message: dict[int, int] = {}
        for b in msgs:
            when = ts(b.get("createdAt")) or _ms(b.get("startedAtMs"))
            if b.get("type") == USER:
                text = str(b.get("text") or "").strip()
                info = b.get("modelInfo") if isinstance(b.get("modelInfo"), dict) else {}
                if info.get("modelName"):
                    builder.model = str(info["modelName"])
                builder.user(text)
                cw = b.get("contextWindowStatusAtCreation")
                used = cw.get("tokensUsed") if isinstance(cw, dict) else None
                if isinstance(used, int) and used > 0:   # Cursor's own count when you sent it: pins the next call
                    at_message[len(builder.calls)] = used
                if b.get("isSimulatedMsg"):        # written by Cursor itself, e.g. "a background task finished"
                    if not turns:
                        turns.append(Turn(n=0, kind="start", text="(before your first message)"))
                    turns[-1].events.append(Event("injected", "a notification from Cursor (not typed by you)",
                                                  short(text, 80), len(text), when))
                    continue
                waited = (when - last_agent).total_seconds() if when and last_agent and when > last_agent else 0.0
                t = Turn(n=len([x for x in turns if x.n > 0]) + 1, kind=said_kind(text), text=short(text, 300) or "(no text)", ts=when,
                         waited_s=waited if turns else 0.0)
                t.events.append(Event(t.kind, "you ran a command" if t.kind == "command" else "you typed", short(text, 300), len(text), when))
                extra, pills = _pills(b)
                builder.history += extra
                for label, shown, chars in pills:
                    t.events.append(Event("instructions", label, shown, chars, when))
                for _ in list(b.get("images") or []) + list((b.get("context") or {}).get("images") or []):
                    t.events.append(Event("image", "image attached", "image", 6_000, when))
                    builder.history += 6_000
                turns.append(t)
            elif b.get("type") == AGENT:
                c = builder.agent_msg(b, when)
                if not turns:
                    turns.append(Turn(n=0, kind="start", text="(before your first message)"))
                if c not in turns[-1].calls:
                    c.turn = turns[-1].n
                    turns[-1].calls.append(c)
                last_agent = when or last_agent
        s.setup = _setup(d)
        setup_tokens = sum(int(c.get("estimatedTokens") or 0) for c in _categories(d) if c.get("id") in SETUP_IDS)
        last_ctx = d.get("contextTokensUsed")
        cats = {c.get("id"): int(c.get("estimatedTokens") or 0) for c in _categories(d)}
        pinned, cut = _estimate(builder.calls, builder.sizes, setup_tokens,
                                last_ctx if isinstance(last_ctx, int) else None,
                                cats.get("summarized_conversation", 0), cats.get("conversation", 0), at_message)
        if cut is not None:
            c = builder.calls[cut]
            t = next((t for t in turns if c in t.calls), None)
            if t is not None:
                t.events.append(Event("injected", "Cursor summarised the earlier conversation (place estimated)", "",
                                      cats.get("summarized_conversation", 0) * 4, c.ts_first))
        s.turns = [t for t in turns if t.calls or t.n > 0]
        s.title = s.title or next((t.text for t in s.turns if t.n > 0), "(no message from you)")
        stamps = [x for c in builder.calls for x in (c.ts_first, c.ts_last) if x] + [t.ts for t in s.turns if t.ts]
        s.started, s.ended = (min(stamps), max(stamps)) if stamps else (None, None)
        s.model = model or (builder.calls[-1].model if builder.calls else "")
        s.notes.append("Cursor does not keep token counts on this computer, so every token figure here is an "
                       "estimate from the size of the text"
                       + (f" (matched to the context size Cursor recorded at {pinned} point"
                          f"{'s' if pinned != 1 else ''} in this chat)" if pinned else "")
                       + ". Cache re-reads are not in this log, so none are shown. "
                       "Add Cursor's usage export (--cursor-usage <file.csv>) for exact numbers.")
        return s, builder


def _with_setup(con: sqlite3.Connection, d: dict) -> tuple[dict, str | None]:
    """A chat read while it is still running may not have Cursor's setup breakdown yet (Step 0 would be ~0). Borrow
    the setup parts of the newest chat that has them, from the same project if there is one, keeping
    this chat's own conversation numbers. Returns (the chat, the name of the chat borrowed from, or None)."""
    if any(c.get("id") in SETUP_IDS and c.get("estimatedTokens") for c in _categories(d)):
        return d, None
    best, here = None, workspace(d)
    for o in chats(con):
        if o.get("composerId") == d.get("composerId"):
            continue
        cats = [c for c in _categories(o) if c.get("id") in SETUP_IDS and c.get("estimatedTokens")]
        rank = (workspace(o) == here, o.get("lastUpdatedAt") or 0)    # the same project first: its rules and skills
        if cats and (best is None or rank > best[2]):
            best = (o, cats, rank)
    if best is None:
        return d, None
    b = dict(d.get("promptTokenBreakdown") or {})
    b["categories"] = best[1] + [c for c in _categories(d) if c.get("id") not in SETUP_IDS]
    return {**d, "promptTokenBreakdown": b}, str(best[0].get("name") or "a recent chat")


def _categories(d: dict) -> list[dict]:
    b = d.get("promptTokenBreakdown") if isinstance(d.get("promptTokenBreakdown"), dict) else {}
    return [c for c in b.get("categories") or [] if isinstance(c, dict)]


def _setup(d: dict) -> Setup:
    st = Setup()
    for c in _categories(d):
        if c.get("id") in SETUP_IDS and c.get("estimatedTokens"):
            st.parts.append(SetupPart(str(c.get("label") or c.get("id")).lower(), int(c["estimatedTokens"]) * 4))
    st.known = bool(st.parts)
    return st
