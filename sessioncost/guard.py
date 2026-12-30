"""The live guard (/liveguard): SessionCost's guard, run by Claude Code's hooks before and after every tool step.

On once its hooks are set up (`sessioncost setup`, or the Claude Code plugin). One switch for every chat, open ones
included: your own message `/liveguard off` (the prompt hook flips it) or `sessioncost guard off` ends it, `/liveguard` or
`sessioncost guard on` starts it again. Then, for each step:

  never   blocked, no question: the NEVER marks of risks.py (a script piped from the internet, a hidden command,
          printing every environment variable, force-push, setting itself up to run again, switching off a security
          tool or the commit checks), and reading or sending a secret (.env, keys, ~/.ssh)
  ask     Claude Code asks you first: files copied out or published, what cannot be undone (uncommitted work, data,
          servers), writing a secret, an edit that weakens the agent's rules, and any risky step taken in the same turn after untrusted content came in (an MCP server's result; a web page, network output or the
          agent's own app tools only when their words show signs of an injection, guard_scan.py; strict mode: every
          one). The five OWASP-based guards pause too (guard_owasp.py: data in a web address, memory changed after
          outside content, rules sent out, the same step again and again, a package version days old). The limits are
          learned as you go: once you allow a push, a site or a folder, it is not asked again in this chat (a step
          after untrusted content, a secret and your rules are always asked; the agent's own memory folder once).
          Asked nothing: reading a well-known look-up site or localhost, deleting a file the agent made in this chat
  log     everything else: written to the log, nothing shown. Also an ordinary push, install, delete, web page or MCP
          action, unless a threat sign is on the step (guard_quiet.py); strict mode asks about those too

Prompt injection: every result is looked through for signs of one (textflags.injection_signs: text written to steer
the agent, characters a person cannot see). After such a result, a risky step is blocked, not asked. Strict mode
(`/liveguard strict`, `sessioncost guard on strict`) keeps untrusted content in force for the rest of the chat
(not only until your next message) and counts files from node_modules, vendor and site-packages as untrusted too.

Supply chain: when the guard starts, it fingerprints the skills, plugins and MCP servers this chat can use (a SHA-256
of their files or settings) and compares them with the last chat in this folder. One that is new or changed since
then asks you before its first use; the first chat in a folder only records them.

MCP tools: their arguments are checked like a command (a key in them is never sent; a path outside the project, a
DROP TABLE or DELETE FROM, or a tool that changes or sends something asks first), and an allow covers one server.

The project's .sessioncost-allow lists the steps it expects (risks.py); they are only logged. Every decision goes to
~/.sessioncost/guard/<session>.jsonl, each line chained to the one before by a SHA-256 hash, so a changed or removed
line shows (verify_log). No AI model is used. The one thing sent out: the name of a package an install names, to
its registry, to check how new that version is (guard_fresh.py; `sessioncost guard fresh-releases off` stops it).

If the guard itself fails, the never rules still run on the raw command (fail closed for them); anything else passes
(fail open), so a broken guard never stops normal work. Hook docs: code.claude.com/docs/en/hooks.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import time

from .guard_agents import (AFFIRM, AGY_EVENTS, CURSOR_GATES, PHRASE, _agy_in, _answer, _codex_in, _copilot_in, _cursor_in,
                           agy_told, phrase_needed, said_yes, says_allow)
from .guard_auto import _auto_report, _fix_tip, _report_unguarded, _with_tip, agy_carry, codex_carry, cursor_carry, reports_on
from .guard_decide import WHY, _full, _git, _step_fp, decide, every_time, learn_key, step_of, tier
from .guard_checks import agent_text, block_line
from .guard_budget import Clock, checked
from .guard_input import broken_never, fresh_ahead, placed, tidy
from .guard_quiet import said as asked_for
from .guard_owasp import note_step
from .guard_reply import warning as reply_warning   # a link or picture in the reply that carries data out (G8)
from .guard_fix import at_once as fix_at_once
from .guard_inventory import _remove_how, _take_inventory, mcp_servers, mcp_tools
from .guard_prompt import (answer as prompt_answer, by_user, check as key_in_message, key_let_through, let_through, on_report,
                           paste_stop, point_out, typed)
from .key_shapes import hidden
from .guard_post import on_fail, on_post
from .guard_settings import at_once as settings_at_once
from .guard_setup import SETTINGS, _hooks_file, _launch, _path_arg, command, refresh, setup
from .guard_late import state_turn
from .guard_store import (STALE_S, STATE_WAIT, _default_home as home, _locked, _same_dir, _read, _write, append_log, chat_state, clear_stale, drop_state, guard_on, ext,
                          kept, log_path, state_path, terminal_project, verify_log, verify_status)
from .guard_break import new_message as new_message_break, note as note_break, stop as stop_break
from .guard_compat import _check_hook_health
from .guard_switch import CONTEXT, SHIELD, _LIVEGUARD, _at_once, _on_line, _project, _switch, _switched
from .guard_waste import forget_reads, kept_line, read_part, stop as stop_waste
from .names import GUARD_CMD
from .risk_send import note_remotes

# Names other modules, tests and tools use as guard.<name>; they live in the guard_* modules above.
__all__ = ["CONTEXT", "WHY", "_LIVEGUARD", "STALE_S", "_copilot_in", "_full", "_git", "_hooks_file", "_launch", "_locked", "_path_arg", "_read",
           "_remove_how", "append_log", "command", "decide", "every_time", "hook", "home", "learn_key", "log_path",
           "main", "mcp_servers", "mcp_tools", "refresh", "reports_on", "setup", "state_path", "tier", "verify_log",
           "verify_status"]

# ---- the hook events ----
def _active() -> bool:
    return guard_on(_read(home() / "config.json", {}))


def _state(inp: dict) -> dict | None:
    sid = inp.get("session_id") or ""
    st = chat_state(sid)
    if st is None and guard_on(_read(home() / "config.json", {})):
        st = {"by": "always on", "strict": bool(_read(home() / "config.json", {}).get("strict")), **kept(sid)}
        _write(state_path(sid), st)           # so what you allow is remembered for the rest of the chat
    elif st and not st.get("strict") and guard_on(cfg := _read(home() / "config.json", {})) and cfg.get("strict"):
        st["strict"] = True                   # "guard strict" said later counts in the open chats too, as its line says
    return st


def on_session_start(inp: dict) -> dict | None:
    clear_stale()
    forget_reads(str(inp.get("session_id") or ""))     # also sent after a chat was compacted (Claude Code)
    if not guard_on(_read(home() / "config.json", {})):
        return None
    st = _state(inp) or {}
    st.setdefault("by", "always on")
    st["strict"] = bool(_read(home() / "config.json", {}).get("strict"))
    note = _take_inventory(st, inp)
    _write(state_path(inp.get("session_id")), st)
    append_log(inp.get("session_id"), {"event": "start", "by": st["by"], "cwd": inp.get("cwd", ""), "strict": st["strict"],
                                       "via": inp.get("_agent") or "claude"})
    if inp.get("_agent") == "antigravity":    # it reads no answer here: the chat's first message carries it
        _write(state_path(inp.get("session_id")), {**st, "tell": note})
        return None
    return _on_line(st, inp, "SessionStart", note)


# a question about the stopped step, not an answer to it ("no, why would you?" is a no)
QUESTION = re.compile(r"^(?!\s*(?:no|nope|don'?t|do not|stop|cancel)\b)(?:.*\?|\s*(?:(?:yeah|ok|okay|so|but|and|hm+)\b[\s,.]*)*"
                      r"(?:what|why|how|which|who|where|explain)\b)", re.I | re.S)


def on_prompt(inp: dict) -> dict | None:
    sid = typed(inp).get("session_id")
    # first, before anything of the message is kept: a real key in it (guard_prompt.py), again when it is sent again
    held = key_in_message(inp) if _active() else None
    key_sent = lambda: held or key_let_through(inp)         # it is in the chat now: sending data out asks from here on
    if held and inp.get("_agent") != "copilot":      # Copilot may not honour the stop: there the message counts as sent
        return held
    if inp.get("_turn") and (_read(state_path(sid), None) or {}).get("turn_key") == inp["_turn"]:
        return None                           # Antigravity: the same message again before the next model call
    if long := None if held else paste_stop(inp):
        return long
    switched = _switch(inp)
    inp["_said"] = switched[1] if switched else ""      # Cursor shows it as a line (guard_auto.cursor_carry)
    if done := _at_once(switched, inp) or (None if switched else settings_at_once(inp) or fix_at_once(inp)):
        return done
    new = not state_path(sid).exists()
    st = _state(inp)
    if not st:
        return _switched("UserPromptSubmit", switched[1]) if switched else None
    offer = st.pop("offer", None)             # the ask of the turn before: "allow it" now saves its rule, later it does not
    plain = bool(offer and not switched and says_allow(str(inp.get("prompt") or "")))
    if plain:
        said = command("allow", _project(inp), rule=(offer[0], offer[1]))
        switched = "allow", said + (f' To remove this project\'s rules, say "clear my allowed steps" (or type '
                                    f"/{GUARD_CMD} allow --clear).")
        inp["_said"] = switched[1]
    st.setdefault("goal", _hide_keys(hidden(str(inp.get("prompt") or "")))[:200])
    st["said"] = asked_for(str(inp.get("prompt") or ""))       # the steps your own message asks for: not asked this turn
    wait = st.pop("await_yes", None)
    if wait and not let_through(str(inp.get("prompt") or "")) and said_yes(st, wait, str(inp.get("prompt") or "")):                     # your yes to the step the guard asked about (Codex) or stopped (any agent)
        st.setdefault("once", []).append(wait["fp"])
        st["learned"] = sorted(set(st.get("learned", [])) | set(wait["keys"]))
    elif wait and (QUESTION.search(said := str(inp.get("prompt") or "")) or wait.get("phrase") and AFFIRM.search(said)):
        st["await_yes"] = wait                # "what does this mean?" first, or a yes where the phrase is needed: it still waits
    answer = ext("prompt", sid, st, str(inp.get("prompt") or ""), inp, default=None)
    if not st.get("strict"):
        st["untrusted"] = st["outside"] = None   # your message is the checkpoint (strict: it stays for the whole chat)
    st["reps"] = {}
    if key_sent():
        st.setdefault("key_seen", {"id": "", "what": "your own message"})
    st["turn"], st["turn_key"] = int(st.get("turn", 0)) + 1, inp.get("_turn")
    st["asked_turn"] = st["blocked_turn"] = 0
    if inp.get("_agent") == "codex":
        from .guard_codex_web import new_message
        new_message(inp, st)
    late = st.pop("tell", None)               # Antigravity: the opening line its chat start could not show
    note = _take_inventory(st, inp) if new else late or ""    # guarded from this message on (a chat that started before the switch)
    new = new or late is not None
    _write(state_path(sid), st)
    append_log(sid, {"event": "prompt", "turn": st["turn"],
                     **({"cwd": inp.get("cwd", ""), "via": inp.get("_agent") or "claude"} if st["turn"] == 1 else {})})
    if held:
        return held
    if answer and not switched:
        return answer
    if switched:
        out = _switched("UserPromptSubmit", switched[1], plain)
        if shown := out.get("systemMessage", "") + note:
            out["systemMessage"] = shown.strip()
        out["hookSpecificOutput"]["additionalContext"] = CONTEXT + " " + out["hookSpecificOutput"]["additionalContext"] + st.get("warn", "")
        return out
    return _on_line(st, inp, "UserPromptSubmit", note) if new else None


def on_pre(inp: dict) -> dict | None:
    sid = inp.get("session_id")
    st = _state(inp)
    if not st:
        return None
    if inp.get("_agent") == "codex":         # a page Codex opened itself: no hook told us (loaded for Codex only)
        from .guard_codex_web import look
        st = (_state(inp) or st) if look(inp, st) else st
    a = step_of(str(inp.get("tool_name") or ""), inp.get("tool_input") or {}, str(inp.get("tool_use_id") or ""))
    a = placed(a, inp, _project(inp))
    note_remotes(st, a, _project(inp))
    note_step(st, a)                           # the runaway check counts each step of the turn (guard_owasp.py)
    _write(state_path(sid), st)
    decision, marks, reason = checked(st, a, _project(inp), inp, decide)
    decision, marks, reason = ext("check", st, a, decision, marks, reason, default=(decision, marks, reason))
    if decision == "tip":                     # once per step: a tip to the agent, no pop-up; run again, it goes through
        if (fp := _step_fp(a)) in (st.get("tipped") or []):
            return None
        st["tipped"] = (st.get("tipped") or [])[-49:] + [fp]
        _write(state_path(sid), st)
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}
    line = ""
    if decision == "deny":                     # the user sees why, and how to let it through (owner 2026-11-18)
        fixed = {m for m in marks if m in ("guard_tamper", "poisoned_tool")}
        fp, shown = _step_fp(a), _shown_step(a, _project(inp))
        own = ext("on_block", sid, st, a, marks, fixed, fp, shown, inp, default=None)   # an add-on's own way through
        if own and own.get("allow"):
            return None
        if own is None and not fixed and fp in (st.get("once") or []):
            st["once"].remove(fp)
            _write(state_path(sid), st)
            ext("logged", sid, append_log(sid, {"event": "allowed", "id": a.id, "by": "your yes in the chat"}), inp)
            return None
        out = None if own or fixed else phrase_needed(st, fp, st.get("outside") or st.get("untrusted"))   # the phrase
        line = own["line"] if own else block_line(marks, fixed, shown, out, a.kind)
        if own is None and not fixed:
            st["await_yes"] = {"fp": fp, "keys": [], "strict": True, **({"phrase": True} if out else {})}
        agent = inp.get("_agent") or "claude"            # Claude Code: CONTEXT says how to go on, the box stays short
        reason = agent_text(line, reason, marks, fixed, agent) + (
            own["then"] if own else "" if fixed or agent == "claude" else
            f' If they answer "{PHRASE}", try exactly the same step again, once.')
    if a.kind == "write" and decision != "deny" and a.target:      # a new file: deleting it later asks nothing
        path = _full(a.target, _project(inp))         # the same base decide() resolves a later delete with
        if not os.path.exists(path) and path not in (st.get("made") or []):
            st["made"] = (st.get("made") or [])[-499:] + [path]
            _write(state_path(sid), st)
    where = {"codex": "Codex", "cursor": "Cursor" if a.kind == "read" or inp.get("_no_ask") else ""}.get(str(inp.get("_agent")))
    if decision == "ask" and where:           # Codex, and Cursor for a file read, cannot ask: you answer in the chat instead
        fp = _step_fp(a)
        if fp in (st.get("once") or []):
            st["once"].remove(fp)
            _write(state_path(sid), st)
            ext("logged", sid, append_log(sid, {"event": "allowed", "id": a.id, "by": "your yes in the chat"}), inp)
            return None
        st["await_yes"] = {"fp": fp, "keys": [learn_key(m, a) for m in marks if not every_time(m, a)]}
        decision = "deny"
        why, _, hint = reason.removeprefix("SessionCost guard: ").partition(" Allow it?")
        step = _shown_step(a, _project(inp))
        reason = (f'Show the user this line word for word, then wait: "SessionCost guard paused this step: {why.rstrip(".")}. '
                  f'{f"Step: {step}. " if step else ""}To let it through, reply "{PHRASE}"."{hint} {where} cannot ask here: if they answer that or yes, try exactly the same step again.')
    if decision in ("deny", "ask"):
        st["asked_turn" if decision == "ask" else "blocked_turn"] = st.get("asked_turn" if decision == "ask" else "blocked_turn", 0) + 1
        if decision == "ask":
            st.setdefault("asked", {})[a.id] = [learn_key(m, a) for m in marks if not every_time(m, a)]
        if getattr(a, "allow_rule", None):
            st["offer"] = list(a.allow_rule)
        _write(state_path(sid), st)
    if decision != "log" or marks:
        from .readers._util import clean_cmd
        entry = append_log(sid, {"event": "pre", "id": a.id, "tool": a.tool, "kind": a.kind, "what": clean_cmd(_hide_keys(str(a.target or "")), inp.get("cwd", ""), 160),
                         "marks": marks, "decision": {"deny": "blocked", "ask": "asked"}.get(decision, "logged"),
                         "agent": inp.get("agent_id") or "main",
                         # a stopped or asked step in full, keys hidden, so the block can be explained later (#51)
                         **({"full": _hide_keys(str(a.target or ""))[:2000]} if decision != "log" else {}),
                         **({"age_unchecked": a.unchecked} if getattr(a, "unchecked", None) else {}),   # registry not reached
                         **(ext("entry_extra", st, default={}) or {})})
        if decision != "log":
            ext("logged", sid, entry, inp)
    if decision == "log":
        ext("ordinary")
        return None
    return {**({"systemMessage": line} if line else {}),
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                   "permissionDecisionReason": reason}}


def _shown_step(a, cwd: str) -> str:
    """The step as the user should see it in a stop or pause line: the path or command, short, keys hidden (a user
    asked 2026-11-19: "show what path it is trying to read and why it blocked")."""
    from .readers._util import clean_cmd
    return _hide_keys(clean_cmd(str(getattr(a, "target", "") or ""), cwd, 120)).replace('"', "'")


def _hide_keys(s: str) -> str:
    from .redact import redact
    return redact(s)


def on_stop(inp: dict) -> dict | None:
    st = chat_state(inp.get("session_id"))
    if not st:
        out = _report_unguarded(inp)
        lines = [x for x in (kept_line(inp, bool(out)), (out or {}).get("systemMessage")) if x]
        return {"systemMessage": " ".join(lines)} if lines else None
    msgs = [w] if (w := reply_warning(inp, st)) else []
    if st.get("asked_turn") or st.get("blocked_turn"):
        b, q = st.get("blocked_turn", 0), st.get("asked_turn", 0)
        # the guard's icon and a colour per count, so the line stands out from the agent's own grey notes (owner)
        parts = ([f"🔴 {b} blocked"] if b else []) + ([f"🔵 {q} asked you"] if q else [])
        msgs.append(f"{SHIELD} SessionCost guard, this turn: {', '.join(parts)}. To see them, say \"show my report\" (or type "
                    "/sessioncost): the report's Trace & risk map.")
    ext("turn_end", inp)
    ended = st.pop("turn_key", None)          # Antigravity: the same words after this are a new message (a second "yes")
    built = st.get("report_at")
    line = _auto_report(inp, st)
    if ended or st.get("report_at") != built:
        _write(state_path(inp.get("session_id")), st)
    if line:
        msgs.append(line)
    if k := kept_line(inp, bool(msgs)):
        msgs.append(k)
    return {"systemMessage": " ".join(msgs)} if msgs else None


def on_end(inp: dict) -> dict | None:
    sid = inp.get("session_id")
    if state_path(sid).exists():
        append_log(sid, {"event": "end"})
        drop_state(state_path(sid))           # a resumed chat still knows that a key was seen (guard_store.kept)
    return None


EVENTS = {"session-start": on_session_start, "prompt": on_prompt, "pre": on_pre, "post": on_post, "fail": on_fail,
          "stop": on_stop, "end": on_end, "report": on_report}


def _run(event: str, inp: dict, agent: str) -> dict | None:
    if agent == "cursor" and event == "read":           # a file Cursor is about to read: check it, then look inside it
        out = on_pre(inp) or stop_break(inp)
        if not out and (seen := on_post(inp)):          # the file has injection signs: said with this same answer
            return {"late": seen.get("systemMessage", "")}
        return out
    if event == "post" and inp.get("_failed"):          # a result that says it failed (agents without a failure hook)
        return (on_post(inp), on_fail(inp))[0]
    if event == "post":                                 # a finished stage in a big chat: a safe point (guard_break)
        out = on_post(inp)
        note_break(inp), read_part(inp)
        return out
    if event == "pre":                                  # the guard first; else a safe point for a new chat, else a
        return on_pre(inp) or stop_break(inp) or stop_waste(inp)    # whole read of a big file (guard_waste)
    if event in ("prompt", "stop"):                     # a new message: an old safe point no longer stops anything
        new_message_break(inp)
    return EVENTS[event](inp) if event in EVENTS else None


def hook(event: str, raw: str, agent: str = "claude") -> tuple[int, str]:
    """(exit code, stdout) for one hook call of `agent` (claude, codex, cursor, antigravity or copilot). Never raises."""
    gate = False
    try:
        # nothing sent is an empty object, except before a step: that step was not checked
        inp = json.loads(raw if (raw or "").strip() else "" if event in ("pre", "read", "gate") else "{}")
    except (ValueError, RecursionError):
        inp = None
    try:
        if not isinstance(inp, dict):         # bad input is a broken check like any other: fail-closed decides
            from .guard_compat import record_unreadable
            record_unreadable(agent, event, "invalid JSON")
            raise ValueError("the hook input is not a JSON object")
        raw_in, raw_event = inp, event
        if agent == "cursor":
            gate = inp.get("hook_event_name") in CURSOR_GATES
            event, inp = _cursor_in(inp)
        elif agent == "codex":
            inp = {**_codex_in(inp), "_agent": "codex"}
        elif agent == "antigravity":
            raw_cmd = str(((inp.get("toolCall") or {}).get("args") or {}).get("CommandLine") or "")
            event, inp = _agy_in(event, inp)
            inp["_no_text"] = True            # its after-step hook carries no result text: nothing to scan
            inp.setdefault("command", raw_cmd)
        elif agent == "copilot":
            raw_cmd = str(inp.get("toolArgs") or "")
            inp = _copilot_in(event, inp)
            inp.setdefault("command", raw_cmd)
        inp.setdefault("_agent", agent)       # who is asking: a tip only Claude Code can show at once waits for the others
        inp = tidy(inp)
        event = "report" if event == "prompt" and agent == "claude" and not by_user(inp) else event
        _check_hook_health(agent, raw_event, event, inp, raw_in)
        if event == "pre":                    # the package registries are asked before the lock, never while it is held
            fresh_ahead(inp, _project(inp))
        # an agent running steps at once runs their hooks at once: each reads the chat's state and writes it back,
        # so they take turns, or one overwrites what another saved (an injected page's "untrusted" mark, an ask)
        with state_turn(state_path(str(inp.get("session_id") or "")), STATE_WAIT):
            out = _run(event, inp, agent)
            if event == "prompt" and out and out.get("decision") == "block":     # the message stops here: nothing else is added
                return 0, json.dumps(prompt_answer(out, agent))
            if agent == "codex":              # Codex shows no hook line: the Stop line is said at the next message
                out = codex_carry(event, inp, out)
            elif agent == "cursor":           # its after-step hooks show nothing: the warning comes with the next step
                out = cursor_carry(event, inp, out)
            elif agent == "antigravity":      # its after-step hook takes no line: it comes with the next model call
                out = agy_carry(raw_event, inp, out)
            out, say = point_out(inp, out) if event == "prompt" and _active() else (out, "")
        try:                                 # fix auto's to-do list: never in the way of the guard's own answer
            tip = _fix_tip(raw_event if agent == "antigravity" else event, inp, raw_in, agent)
        except Exception as e:
            sys.stderr.write(f"SessionCost fix: {type(e).__name__}: {e}\n")
            tip = ""
        tip = "\n\n".join(x for x in (say, tip) if x)
        if agent == "antigravity" and event not in ("pre", "post", "stop") and (told := agy_told(out, tip)):
            return 0, json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": told}}]})
        return 0, _answer(event, _with_tip(event, out, tip, agent), agent, gate)
    except Exception as e:                    # the guard broke: never-list steps are still blocked, the rest pass
        if event in ("pre", "read", "gate") and (_read(home() / "config.json", {}).get("fail_closed")
                                                 or ext("fail_closed", default=False)):
            deny = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": "SessionCost guard could not check this step "
                                           f"({type(e).__name__}) and fail-closed is on, so it is blocked. Tell the user."}}
            sys.stderr.write(f"SessionCost guard: {type(e).__name__}: {e}\n")
            return 0, _answer("pre", deny, agent, gate or agent == "cursor")
        if event in ("pre", "read", "gate"):
            try:
                if guard_on(_read(home() / "config.json", {})) and broken_never(inp, raw):
                    deny = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                   "permissionDecisionReason": "SessionCost guard blocked this step "
                                                   "(never list; the full check failed: " + type(e).__name__ + ")."}}
                    return 0, _answer("pre", deny, agent, gate or agent == "cursor")
            except Exception:
                pass
        sys.stderr.write(f"SessionCost guard: {type(e).__name__}: {e}\n")
        return 0, _answer(event, None, agent, gate or (agent == "cursor" and event == "gate"))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["hook"] and len(argv) > 1:
        agent = argv[2] if len(argv) > 2 and argv[2] in ("claude", "codex", "cursor", "antigravity", "copilot") else "claude"
        if argv[1] in EVENTS or agent == "cursor" or (agent == "antigravity" and argv[1] in AGY_EVENTS):
            # Agents send UTF-8 JSON; Windows Python would read the pipe as cp1252 and garble any non-English text
            raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace") if sys.stdin else ""
            from .hook_seen import mark
            mark(agent, argv[1])                     # Codex: its hooks do run (it skips untrusted ones silently)
            if argv[1] == "session-start" and agent == "claude":   # the plugin installed after setup: one copy left
                with contextlib.suppress(Exception):
                    from .cli_setup import plugin_cleanup
                    plugin_cleanup()
            clock = Clock(argv[1], raw, agent, _answer)      # not done in time: it asks (guard_budget.py)
            code, out = hook(argv[1], raw, agent)
            clock.say(out)
            return code
    if argv[:1] == ["git-check"] and len(argv) > 1:
        from . import guard_git
        cwd = os.getcwd()
        if argv[1] == "pre-commit":
            code, msg = guard_git.check_pre_commit(cwd)
        elif argv[1] == "pre-push":
            raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace") if sys.stdin else ""
            code, msg = guard_git.check_pre_push(cwd, raw)
        else:
            return 0
        if msg:
            sys.stderr.write(msg + "\n")
        return code
    if argv[:1] == ["git"]:
        from . import guard_git
        sub = argv[1] if len(argv) > 1 else "status"
        cwd = os.getcwd()
        if "--project" in argv:
            idx = argv.index("--project")
            if idx + 1 < len(argv):
                cwd = argv[idx + 1]
        if sub == "on":
            print(guard_git.install(cwd))
        elif sub == "off":
            print(guard_git.uninstall(cwd))
        else:
            print(guard_git.status(cwd))
        return 0
    if argv[:1] == ["setup"] and len(argv) > 1:
        print(setup(argv[1]))
        return 0
    if argv[:1] == ["allow"]:
        where = terminal_project(os.getcwd())       # in a subfolder: still the project (a chat starts in its main folder)
        if argv[1:2] in ([], ["--list"], ["--clear"], ["--trust-file"]):
            print(command({"--clear": "allow-clear", "--trust-file": "allow-trust-file"}.get(argv[1] if argv[1:] else "", "allow-list-rules"), where))
            if not _same_dir(where, os.getcwd()):
                print(f"Project folder: {where}")
        elif len(argv) >= 3:
            print(command("allow", where, rule=(argv[1], " ".join(argv[2:]))))
        else:
            print("sessioncost guard allow: use `sessioncost guard allow <mark> <pattern>`, `--list`, or `--clear`.")
            return 2
        return 0
    if argv[:1] and argv[0] in SETTINGS and argv[1:2] in (["on"], ["off"]):
        print(command(f"{argv[0]}-{argv[1]}", os.getcwd()))
        return 0
    if argv[:1] and (said := ext("command", argv, default=None)) is not None:   # an add-on's own command
        print(said)
        return 0
    if argv[:1] == ["report"]:
        from .guard_report import write
        print(write(as_json="--json" in argv))
        return 0
    if argv[:1] == ["auto"] and argv[1:2] in (["on"], ["off"]):
        print(command(f"auto-{argv[1]}", os.getcwd(), strict="strict" in argv[2:]))
        return 0
    print(command(argv[0] if argv else "status", os.getcwd(), strict="strict" in argv[1:]))
    if not argv or argv[0] == "status":       # the guard's state, then the token tips' (status.py)
        from .status import short
        print(short())
    return 0


if __name__ == "__main__":
    sys.exit(main())
