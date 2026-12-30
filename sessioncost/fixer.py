"""sessioncost fix: the token-waste to-do list for this project's newest chat, and the change that fixes each item.

Token waste only: safety belongs to the guard (/liveguard), so nothing here writes a safety rule or a permission.
SessionCost calls no AI: the detectors in fixes/ find the waste, rules.py has the rule texts, and the user's own
agent writes any words (the handover). The loop is fix -> verify -> remember.

Everything kept on this computer lives under one folder, base() (~/.sessioncost, or $SESSIONCOST_DIR):
  fixes/<project>.json        what was applied here, when, which files; the chats seen since (verify)
  fixes/live/<project>.json   the newest chat's to-do list, written after each answer while `fix auto` is on
  fixes/chats/<chat>.json     what one chat was already shown (each item once per chat)
  backups/<project>/          the files as they were before each fix, for `sessioncost fix --undo`
  handover/<project>.md       the handover the agent writes when a chat has grown too long
The `fix auto` switch sits in the guard's config.json, next to the `auto` reports switch.
"""
from __future__ import annotations

import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import practices
from .fix_files import back, edited, put
from .fixer_plan import UNUSED_IDS, Plan, count_once, plan
from .fixer_store import (ASKED_FIX, BIG_TIP_TOKENS, CHAT_KEEP_S, HANDOVER_END, HANDOVER_NAME, HEAD, KEEP_SEEN, MIN_TIP_TOKENS,
                          NOTE_MAX_AGE_S, TIP_QUIET_S, RULE_OF, SAY_FIX, SETTINGS, _load, _norm, _now, _save, _sha, _size, _tok, _ts, _usd,
                          asks_handover, asks_to_write_handover, auto_on, backups_dir, base, chat_file, find_handover, fixes_file, handover_file,
                          live_file, newest_lines, project_key, project_path, start_folder)
# Names other modules and tests use as fixer.<name>; they live in fixer_store.py and fixer_plan.py.
from . import tip_text
from .fixer_plan import for_report, render  # noqa: F401
from .fixer_store import HANDOVER_AT, LONG_CHAT, auto_text, handover_hint_once, budget_text, budget_usd, learn, learned, long_chat, set_auto, set_budget, set_long_chat  # noqa: F401

# a user may keep their own notes in the handover file: the newest handover goes first, nothing is lost (owner, 2026-11-17)
ON_TOP = ("keep everything already in the file below it, and end the new handover with this line, as written, so a "
          f"new chat reads only the newest one: {HANDOVER_END}")


def write_changes(p: Plan, ids: list[str]) -> tuple[str, str]:
    """Back up, then write every file of the plan. (the backup's id, "" when there is nothing to write; what went wrong)."""
    paths = sorted(p.finals)
    for path in paths:
        now = Path(path).read_bytes() if Path(path).exists() else None
        if now != p.originals.get(path):
            return "", f"{path} changed while SessionCost was working; nothing was applied. Run `sessioncost fix` again."
    if not paths:                              # the handover writes nothing here
        return "", ""
    bid = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    folder = backups_dir(p.project) / bid
    folder.mkdir(parents=True, exist_ok=True)
    entries, data = [], {}
    for n, path in enumerate(paths):
        raw = p.originals.get(path)
        bom = b"\xef\xbb\xbf" if raw and raw.startswith(b"\xef\xbb\xbf") else b""
        data[path] = bom + p.finals[path].encode("utf-8")
        made, d = [], Path(path).parent
        while not d.exists() and d != d.parent:          # folders the fix makes: undo takes them out again
            made.append(str(d))
            d = d.parent
        e = {"path": path, "existed": raw is not None, "backup": "", "written_sha256": _sha(data[path]),
             "made_dirs": made}
        if raw is not None:
            e["backup"] = f"{n}-{Path(path).name}"
            (folder / e["backup"]).write_bytes(raw)
        entries.append(e)
    mf = backups_dir(p.project) / "manifest.json"
    before, note = _load(mf, []), {"id": bid, "at": _now(), "chat": p.chat, "items": ids, "entries": entries}
    _save(mf, before + [{**note, "pending": True}])      # the backup is on disk before any file changes
    try:
        for path in paths:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            put(Path(path), data[path])
    except OSError as err:                 # one file failed: all go back, so a fix is there in full or not at all
        stuck = []
        for e in entries:
            try:
                back(e, folder, only=e["written_sha256"])
            except OSError:
                stuck.append(Path(e["path"]).name)
        why = f"{Path(path).name} could not be written ({err.strerror or err})"
        if stuck:                          # kept as pending: undo can still put them back
            return "", f"{why}, and {', '.join(stuck)} could not be put back. Run `sessioncost fix --undo` to try that again."
        _save(mf, before)
        shutil.rmtree(folder, ignore_errors=True)
        return "", f"{why}, so nothing was changed. Close the program that uses it, then run `sessioncost fix` again."
    _save(mf, before + [note])
    return bid, ""


def apply(p: Plan) -> tuple[int, str]:
    """Back up, then write every change of the plan. (exit code, what happened)."""
    todo = [i for i in p.items if i.can_apply]
    out: list[str] = []
    bid, problem = write_changes(p, [i.id for i in todo])
    if problem:
        return 1, problem
    if todo:
        mem = _load(fixes_file(p.project), {})
        mem["project"] = str(p.project)
        mem["applied"] = [r for r in mem.get("applied", []) if r.get("id") not in {i.id for i in todo}] + [
            {"id": i.id, "title": i.title, "at": _now(), "chat": p.chat,
             "files": [str(c.path) for c in [i.change, *i.also]],
             "before_tokens": i.tokens, "before_usd": i.usd, "before_calls": p.calls, "backup": bid} for i in todo]
        _save(fixes_file(p.project), mem)
        _drop_from_note(p.project, {i.id for i in todo})
        _tell_addon("applied", p.project, p.chat, p.agent, [i.id for i in todo], bid)
        out.append(f"Applied {len(todo)} fix{'es' if len(todo) != 1 else ''} (backup kept; `sessioncost fix --undo` "
                   "puts it back):")
        for i in todo:
            where, blocked = [], ""
            for c in [i.change, *i.also]:      # a rule goes into every agent's file in the project
                if i.kind == "rule" and c.path.suffix == ".json":
                    blocked = f"; Claude Code's file tools are kept out in {SETTINGS.as_posix()}"
                    continue
                try:
                    where.append(c.path.relative_to(p.project).as_posix())
                except ValueError:
                    where.append(c.path.as_posix())
            out.append(f"  - {i.title}: {'a rule added to' if i.kind == 'rule' else 'set in'} {', '.join(where)}{blocked}")
        if p.saving_tokens:                    # rules added before any waste was measured cut nothing in this chat
            out.append(f"In this chat they would have cut {_size(p.saving_tokens, p.saving_usd)}. The next reports "
                       "show what they save from now on.")
    for i in p.items:
        if i.problem:
            out.append(f"Not changed: {i.title}: {i.problem}")
    for i in p.items:
        if i.kind == "manual" or (i.kind == "setting" and i.steps):
            out.append(f"{'You do the rest' if i.change else 'You do this one'}: {i.title}\n"
                       + "\n".join("  " + x for x in i.steps.splitlines()))
    if any(i.kind == "handover" for i in p.items):
        from .handover_steps import steps
        out.append(steps(p.agent, p.project))
    if not out:
        out.append("Nothing to apply: no change is needed for what was found.")
    return 0, "\n".join(out)


def undo(project) -> tuple[int, str]:
    """Put back this project's newest fix, but no file that changed since SessionCost wrote it. A fix of which every file
    changed does not block the one before it."""
    project = project_path(project)
    mf = backups_dir(project) / "manifest.json"
    man = _load(mf, [])
    if not man:
        return 0, "Nothing to undo in this project: no fix was applied here (or every fix was undone)."
    skipped: list[str] = []
    for at in range(len(man) - 1, -1, -1):
        last = man[at]
        folder, pending = backups_dir(project) / str(last.get("id")), bool(last.get("pending"))
        keep = [e for e in last.get("entries", []) if edited(e, folder, pending)]
        changed = [Path(e["path"]).name for e in keep]
        if not keep or len(keep) < len(last["entries"]):
            break
        skipped += [n for n in changed if n not in skipped]
    else:
        return 1, (f"Not undone: {', '.join(skipped)} changed after SessionCost's fix, and undoing would lose that. "
                   f"Take the SessionCost lines out by hand (they are under \"{HEAD}\" or in {SETTINGS.as_posix()}).")
    done = []
    for e in last.get("entries", []):
        if e not in keep and (said := back(e, folder, only=e["written_sha256"])):      # one you changed since stays as you left it
            done.append(said)
    if skipped:
        done.append(f"A newer fix stays: you changed {', '.join(skipped)} after it. Take its lines out by hand if you want them gone.")
    mem = _load(fixes_file(project), {})
    was = [r for r in mem.get("applied", []) if r.get("backup") == last.get("id")]
    if keep:                                  # only part of it: the rest stays, and a later undo can try it again
        kept = {_norm(e["path"]) for e in keep}
        _save(mf, [*man[:at], {**last, "entries": keep}, *man[at + 1:]])
        mem["applied"] = [r for r in mem.get("applied", []) if r.get("backup") != last.get("id")
                          or any(_norm(f) in kept for f in r.get("files") or [])]
        _save(fixes_file(project), mem)
        _tell_addon("undone", project, last.get("chat"), "", [r.get("id") for r in was if r not in mem["applied"]], last.get("id"))
        return 0, ("Undone:\n" + "\n".join(done) + f"\nNot undone: {', '.join(changed)} changed after SessionCost's "
                   "fix, so it stays as it is now. Take the SessionCost lines out of it by hand if you want them gone "
                   f"(they are under \"{HEAD}\" or in {SETTINGS.as_posix()}).")
    _save(mf, man[:at] + man[at + 1:])
    shutil.rmtree(folder, ignore_errors=True)
    mem["applied"] = [r for r in mem.get("applied", []) if r.get("backup") != last.get("id")]
    _save(fixes_file(project), mem)
    _tell_addon("undone", project, last.get("chat"), "", [r.get("id") for r in was] or last.get("items") or [], last.get("id"))
    return 0, "Undone:\n" + "\n".join(done)


def _tell_addon(action: str, project, chat, agent, ids: list, key) -> None:
    """Hands an applied or undone fix (its ids and where, never file content) to an add-on, if one is installed."""
    if ids:
        from .guard_store import ext
        ext("fix_done", action, str(project), str(chat or ""), str(agent or ""), [str(i) for i in ids], str(key or ""))


# ---- verify and remember ----
def record_seen(a: dict, project) -> None:
    """After a chat: note its waste and unused-tool targets, for verify and the 5-chat unused-tool check."""
    p = fixes_file(project_path(project))
    mem = _load(p, {})
    meta = a.get("meta") or {}
    seen = mem.setdefault("seen", {})
    # all fixes found, not only the top ones shown: a card left out still names what the chat did not use
    found = a.get("fixes_found")
    if found is None:
        found = {f["id"]: f for f in a.get("fixes") or []}
    sizes = {**{i: f for i, f in found.items() if "saving_tokens" in f}, **{f["id"]: f for f in a.get("fixes") or []}}
    seen[str(meta.get("session_id") or "")] = {
        "started": meta.get("started"), "calls": int((a.get("totals") or {}).get("calls") or 0),
        "waste": {i: int(f.get("saving_tokens") or 0) for i, f in sizes.items()},
        "waste_usd": {i: float(f.get("saving_usd") or 0.0) for i, f in sizes.items()},
        "unused_targets": {i: list(f.get("targets") or []) for i, f in found.items() if i in UNUSED_IDS},
        # a Claude Code chat recorded since unused skills are checked: no "unused-skills" entry means it used them all
        "skills_known": meta.get("agent") == "claude-code",
        # tokens of each skill the skill-cost card found (the card's per-skill line over the recent chats)
        "skill_tokens": dict((found.get("skill-cost") or {}).get("per_target") or {})}
    if len(seen) > KEEP_SEEN:
        mem["seen"] = dict(sorted(seen.items(), key=lambda x: -_ts(x[1].get("started")))[:KEEP_SEEN])
    _save(p, mem)


def earlier_chats(a: dict, project) -> list[dict]:
    """The project's remembered chats, newest first, without this one (for the report's unused-tools card)."""
    me = str((a.get("meta") or {}).get("session_id") or "")
    seen = _load(fixes_file(project_path(project)), {}).get("seen") or {}
    return [s for c, s in sorted(seen.items(), key=lambda x: -_ts(x[1].get("started"))) if c != me]


def verify(project) -> list[dict]:
    mem = _load(fixes_file(project_path(project)), {})
    out = []
    for r in {r.get("id"): r for r in mem.get("applied", [])}.values():
        at, day = _ts(r.get("at")), str(r.get("at"))[:10]
        later = [s for c, s in (mem.get("seen") or {}).items() if c != r.get("chat") and _ts(s.get("started")) > at]
        base_ = {"id": r.get("id"), "title": r.get("title"), "at": r.get("at")}
        if str(r.get("id")).startswith("learned-"):
            out.append({**base_, "status": "not measured", "tokens": 0,
                        "line": f"{r.get('title')} (fixed {day}, found by your agent): no check measures it yet."})
            continue
        if not later:
            out.append({**base_, "status": "waiting", "tokens": 0,
                        "line": f"{r.get('title')} (fixed {day}): no new chat since the fix yet."})
            continue
        newest = max(later, key=lambda s: _ts(s.get("started")))
        back = int((newest.get("waste") or {}).get(r.get("id"), 0))
        back_usd = float((newest.get("waste_usd") or {}).get(r.get("id"), 0.0))
        if back:
            out.append({**base_, "status": "came back", "tokens": back,
                        "line": f"{r.get('title')} (fixed {day}): it came back, {_size(back, back_usd)} of it in your "
                                "newest chat."})
            continue
        chats = f"{len(later)} chat{'s' if len(later) != 1 else ''} since"
        if r.get("id") in RULE_OF:
            # a rule prevents waste that might never have happened in those chats: say what is known, no number
            out.append({**base_, "status": "saved", "tokens": 0,
                        "line": f"{r.get('title')} (fixed {day}): no waste of this kind in {chats}."})
            continue
        rate = int(r.get("before_tokens") or 0) / max(1, int(r.get("before_calls") or 0))
        saved = sum(max(0, round(rate * int(s.get("calls") or 0)) - int((s.get("waste") or {}).get(r.get("id"), 0)))
                    for s in later)
        # the same money per token as before the fix (an older record has none: tokens only)
        per_tok = float(r.get("before_usd") or 0.0) / max(1, int(r.get("before_tokens") or 0))
        money = f" (~{_usd(saved * per_tok)})" if saved * per_tok >= 0.005 else ""
        out.append({**base_, "status": "saved", "tokens": saved, "usd": saved * per_tok,
                    "line": f"{r.get('title')} (fixed {day}): ~{_tok(saved)} fewer tokens{money} sent in {chats}, mostly "
                            "cheap cache re-reads (what it sent with each call before the fix, times the calls since)."})
    return out


def verify_lines(project) -> list[str]:
    return [v["line"] for v in verify(project)]


# ---- live: the to-do list after each answer, shown as the last line of the next reply ----
def write_note(a: dict, project, home: Path | None = None) -> dict:
    p = plan(a, project, home=home)
    note = {"chat": p.chat, "agent": p.agent, "at": time.time(), "context": p.context,
            "items": [{"id": i.id, "kind": "learned" if i.id.startswith("learned-") else i.kind, "title": i.title,
                       "line": i.line, "tokens": i.tokens, "shared": i.shared} for i in p.items if (i.can_apply or i.kind == "handover")]}
    _save(live_file(p.project), note)
    now = time.time()
    for f in (base() / "fixes" / "chats").glob("*.json"):
        try:
            if now - f.stat().st_mtime > CHAT_KEEP_S:
                f.unlink()
        except OSError:
            pass
    return note


def _drop_from_note(project, ids: set[str]) -> None:
    """A fix just applied leaves the live list at once: a new chat started before the next answer must not offer it."""
    note = _load(live_file(project), {})
    if note.get("items"):
        _save(live_file(project), {**note, "items": [i for i in note["items"] if i.get("id") not in ids]})


def mark_shown(p: Plan) -> None:
    """`sessioncost fix` showed this chat's list: the live tip leaves those items out in that chat."""
    if not p.chat or not p.items:
        return
    st = _load(chat_file(p.chat), {})
    _seen(st, [i.id for i in p.items], p.context)
    _save(chat_file(p.chat), st)


def _seen(st: dict, ids: list[str], context) -> None:
    """These items were shown in this chat; the long-chat tip also keeps the size it was shown at (see _quiet)."""
    st["shown_at"] = {**_shown_at(st), **{i: time.time() for i in ids}}
    st.pop("shown", None)
    if "long-chat" in ids and context:
        st["long_at"] = int(context)


def _shown_at(st: dict) -> dict:
    """{item id: when this chat last showed it}. SessionCost 1.2.11 and older kept only the ids: shown at the last tip."""
    old = float((st.get("last_tip") or {}).get("at") or 0)
    return {**{i: old for i in st.get("shown") or []}, **(st.get("shown_at") or {})}


def _q(s: str) -> str:
    return f'"{s}"' if re.search(r"\s", s) else s


def run_cmd() -> str:
    """This copy of SessionCost, as a command the agent can run (python.exe, never pythonw.exe: it prints nothing)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        exe = exe.with_name("python.exe")
    from .names import starter
    return f"{_q(exe.as_posix())} {_q(starter().as_posix())}"


def _quiet(note: dict, chat: str, st: dict) -> list[dict]:
    """The items worth a line in the chat now (see MIN_TIP_TOKENS and the rest above)."""
    same = note.get("chat") == chat
    shown, now = _shown_at(st), time.time()
    today = now - float((st.get("last_tip") or {}).get("at") or 0) < TIP_QUIET_S
    out = []
    for i in note.get("items", []):
        iid, tok, kind = str(i.get("id")), int(i.get("tokens") or 0), i.get("kind")
        # a long chat: said again each time it doubled since it was last said (owner, 2026-11-15)
        doubled = iid == "long-chat" and int(note.get("context") or 0) >= 2 * int(st.get("long_at") or long_chat())
        if iid == "long-chat" and (not same or (iid in shown and not doubled)):
            continue                               # a long chat only in that chat
        if iid != "long-chat" and now - float(shown.get(iid) or 0) < TIP_QUIET_S:
            continue                               # shown in this chat today; a new chat has its own list
        if kind not in ("handover", "learned") and tok < MIN_TIP_TOKENS:
            continue                               # small: `sessioncost fix` lists it
        if today and iid != "long-chat" and tok < BIG_TIP_TOKENS:
            continue                               # one list a day in a chat, unless something big turned up
        out.append(i)
    if not any(i.get("kind") not in ("learned", "handover") for i in out):
        out = [i for i in out if i.get("kind") != "learned"]   # a learned rule rides along with measured waste only
    return out


def _one_line(items: list[dict], same: bool, hint: str = "") -> str:
    waste = [i for i in items if i.get("id") != "long-chat" and i.get("kind") != "learned"]
    learnt = [i for i in items if i.get("kind") == "learned"]
    long = next((i for i in items if i.get("id") == "long-chat"), None)
    # a new chat hears of the previous one: its total is over all its messages, which read as this chat's size and
    # "wrong" in a fresh 199k chat (owner, 2026-12-21)
    where = "this chat used" if same else "your previous chat here used, over all its messages,"
    parts = []
    if waste:
        # the size first, then the biggest cause and why; the rest as a count ("what are these?" lists them all)
        top = max(waste, key=lambda i: i["tokens"])
        bp, more = practices.get(str(top.get("id"))), len(waste) - 1
        total = count_once([(str(i["id"]), int(i["tokens"]), i.get("shared") or {}) for i in waste])
        parts.append(f"{where} about {_tok(total)} tokens it did not need"
                     f"{', most of all' if more else ''}: {top.get('title') or top['id']}{f' ({bp.short})' if bp else ''}"
                     + (f", and {more} more" if more else ""))
    if len(learnt) == 1 and same:
        parts.append(f"a rule your agent found in an earlier chat: {learnt[0].get('title') or learnt[0]['id']}")
    elif learnt:                 # a count: eight rules in full made the line a paragraph (28 December)
        parts.append(f"{len(learnt)} rules your agent found in earlier chats" if len(learnt) > 1 else
                     "a rule your agent found in an earlier chat")
    # its own words, never "Shall I ...?": the agent may have asked its own question higher up the reply, and a bare
    # "yes" would answer either (owner, 2026-11-11). No command to type (owner, 2026-12-20: users are not technical).
    # "fix it" in bold: the words to say stand out (owner, 2026-12-21). A fix already made has left the list.
    if same:
        line = f'💡 SessionCost: {". Also ".join(parts)}. Say **"{SAY_FIX}"** and I will fix it.' if parts else ""
    else:                        # a new chat: one sentence that ends with what to say (owner, 2026-12-28)
        line = (f'💡 SessionCost: {", plus ".join(parts)}; to stop that in this chat, say **"{SAY_FIX}"**.' if parts else "")
    if not long:
        return line
    # the agent writes the handover in the same reply, unasked (owner, 2026-11-17): the line says where it goes. It
    # says what the agent does, not that the file is there: a blocked write made "is in" untrue (a Codex chat, 2026-11-18)
    return ((line + " " if line else "💡 SessionCost: ") + long.get("line", "") + hint
            + f' Your agent writes a handover to {HANDOVER_NAME}: once it is there, start a fresh chat and say '
              '"continue from handover".')


def _same_agent(hook_agent: str, note_agent: str) -> bool:
    """The hooks' name (claude, codex, cursor, copilot, antigravity) and the reader's (claude-code, copilot-vscode, ...)."""
    return not hook_agent or not note_agent or note_agent.split("-")[0] == hook_agent


def tip(chat: str, cwd: str, prompt: str = "", start: bool = False, turn: str | None = None, agent: str = "") -> str:
    """What the agent is told at the start of a reply: the to-do list not shown yet in this chat (fix auto on), which
    it says as the last line of that reply (at the top it scrolled away while the agent worked: owner, 2026-11-11),
    and the handover when the user asks to continue from it. `turn`: a key that changes with each user message, for
    agents whose hook runs before every model call (Antigravity), so the list comes only at the start of a turn."""
    out: list[str] = []
    st = _load(chat_file(chat), {})
    dirty = False
    if turn is not None:
        if st.get("turn") == turn:
            return ""
        st["turn"], dirty = turn, True
    if more := tip_text.asked(st, prompt or ""):   # an answer to the line shown earlier: now the command
        out.append(more)
    h =find_handover(cwd) if cwd else None
    asks = bool(h and prompt and asks_handover(prompt))
    if h and (asks or start) and h == handover_file(cwd):   # older handovers go to the archive (owner, 2026-12-22)
        from .handover_archive import move_old
        move_old(cwd)
    if asks:
        n = newest_lines(h)          # the newest handover only: older ones below it would cost tokens for nothing
        what = (f"read only lines 1-{n} of {h.as_posix()} (the newest handover; do not read the older notes below "
                "it unless the user asks)" if n else f"read {h.as_posix()} first")
        out.append(f"The user wants to continue from the handover of an earlier chat: {what}, then carry on from its "
                   "\"what is next\".")
    elif h and start and time.time() - h.stat().st_mtime < CHAT_KEEP_S:
        out.append(f"A handover from an earlier chat in this project is at {h.as_posix()}. Read it "
                   "only if the user asks to continue from it.")
    at_start = start and agent in tip_text.START_ONLY    # they hear nothing later
    write = bool(cwd) and (at_start or asks_to_write_handover(prompt))
    if cwd and auto_on():
        note = _load(live_file(cwd), {})
        # another agent's chat in this project (a colleague in Antigravity, say): its fixes go into that agent's file
        if note and not _same_agent(agent, str(note.get("agent") or "")):
            note = {}
        if note and time.time() - float(note.get("at") or 0) < NOTE_MAX_AGE_S:
            items = _quiet(note, chat, st)
            if items and ASKED_FIX.search(prompt or ""):
                # the user asked for the list or the report themselves: it shows the same, so no second list now
                _seen(st, [i["id"] for i in items], note.get("context"))
                items, dirty = [], True
            if items:
                where = _q(Path(cwd).as_posix())
                of = f"{_q(str(note['chat']))} " if note.get("chat") else ""   # the chat the list came from
                long = any(i["id"] == "long-chat" for i in items)
                one = _one_line(items, note.get("chat") == chat, handover_hint_once() if long else "")
                ids =",".join(i["id"] for i in items if i["id"] != "long-chat")
                cmd = f"{run_cmd()} fix -y {of}--only {ids} --project {where}" if ids else ""
                say = tip_text.show(one, start)
                if long:
                    write = False             # the long chat's own words bring the same steps
                    say += tip_text.handover(f"{run_cmd()} fix {of}--only long-chat --project {where}",
                                             handover_file(cwd).as_posix(), ON_TOP) + " "
                if cmd:
                    say += tip_text.no_yes(agent, cmd)
                out.append(say.strip())
                _seen(st, [i["id"] for i in items], note.get("context"))
                st["last_tip"] = {"at": time.time(), "line": one}   # status.py
                st["pending"], st["pending_at"] = cmd, time.time()
                st["offer"] = {"chat": note.get("chat"), "project": str(cwd), "ids": [x for x in ids.split(",") if x],
                               "long": long, "at": time.time()}   # guard_fix.py: "fix it" with no model run
                dirty = True
    if write:
        who = "claude-code" if agent in ("claude", "") else agent
        out.append(tip_text.write_handover(f"{run_cmd()} fix write-handover --agent {who} --project {_q(Path(cwd).as_posix())}",
                                           handover_file(cwd).as_posix(), ON_TOP, at_start))
    if dirty:
        _save(chat_file(chat), st)
    return "\n".join(out)
