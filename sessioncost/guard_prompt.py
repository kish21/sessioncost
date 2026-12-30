"""A real key in your own message: the message is stopped (guard on only; owner 2026-12-24).

Stops on: a key in a known format (risk_patterns._SECRET_VALUE), a private key with its body, a database address with a
real password. Passes: samples and placeholders, a database on this computer or a plain service name (db, postgres),
a value in no known format. A message that starts with "allow it once" goes through.
Points out, without stopping (point_out): a value that is probably a key, by the word next to it (key_shapes.probable).
Only the type of key is logged, never the key. If the check breaks, the message passes.
Not covered: pictures, attached files, Copilot CLI (it ignores what a prompt hook answers), and the agent's own files,
where a stopped message may still be kept. Claude Code sends a chat's first message to a small model to name the chat
at the same moment, which no hook can stop (measured 2026-12-24): there the line says to replace the key.

Also here: a very long pasted text is held back once (paste_stop), with the advice to give a file's path instead.
"""
from __future__ import annotations

import contextlib
import hashlib
import re
import sys

from . import key_shapes
from .guard_agents import PHRASE, _PHRASE
from .risk_patterns import _SAMPLE_KEY, _SECRET_VALUE

# agents seen, live, to show the user a stopped message's line and to leave the message out of the chat (2026-12-24).
# Codex, Cursor and Antigravity join once a live test shows the same there.
STOP_SHOWN = ("claude",)
_BROWSER_GUIDE = re.compile(r"\A\s*<browser_instruction>.*?</browser_instruction>\s*", re.S)


def typed(inp: dict) -> dict:
    """The message without the browser guide Claude Code puts in front of it: "allow it once" has to come first."""
    if isinstance(inp.get("prompt"), str):
        inp["prompt"] = _BROWSER_GUIDE.sub("", inp["prompt"], count=1)
    return inp


# Claude Code also calls the message hook for turns it starts itself: a helper that reports back, another session's message
_NOT_YOURS = re.compile(r"\A\s*(?:<system-reminder\b[^>]*>\s*)?(?:Another Claude session sent a message\b|"
                        r"<(?:task-notification|agent-message|cross-session-message|teammate-message)\b)", re.I)


def by_user(inp: dict) -> bool:
    """You typed this message. A report is not your word: it allows nothing, asks for nothing and ends no stop (review
    2026-12-29). A scheduled message has no mark, so it still counts as yours."""
    return not _NOT_YOURS.match(str(typed(inp).get("prompt") or ""))


def on_report(inp: dict) -> None:
    """A report came in: only the count of repeated steps starts again."""
    from .guard_store import _write, chat_state, state_path
    if (st := chat_state(inp.get("session_id"))) and st.get("reps"):
        _write(state_path(inp.get("session_id")), {**st, "reps": {}})


PASTE_CHARS = 40_000          # about 10k tokens: the size at which a whole file read is turned back (guard_waste.BIG_BYTES)

_PRIVATE = re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY(?: BLOCK)?-----(?:\s|\\[rn])*"
                      r"(?:[\w-]+: [^\n]*\n\s*)*([A-Za-z0-9+/]{40,})")
_DATABASE = re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb|rediss?|amqps?|mssql|sqlserver|clickhouse|cockroachdb)"
                       r"(?:\+\w+)?://([^\s:/@'\"]*):([^\s@/'\"]+(?:@[^\s@/?#'\",]+)*)@(\[[^\]\s]+\]|[^\s:/?'\"@,]+)", re.I)
_SAMPLE_PASSWORD = re.compile(r"^(?:.{0,5}|\W+|x+|(?:my|your|the|db|some)?[-_]?(?:super)?[-_]?(?:pass(?:word|wd)?|pwd|secret|postgres|"
                              r"mysql|mongo(?:db)?|redis|admin|root|user|guest|test(?:ing)?|change[-_]?(?:me|it|this)|"
                              r"hunter2)[-_]?\d{0,4}|your.*|\[.*\]|.*(?:[<>{}$%]|\*{3}|\.{3}).*)$", re.I)
_LOCAL_HOST = re.compile(r"^(?:127\.[\d.]+|0\.0\.0\.0|\[.*\]|[^.]+|.*\.(?:local|localhost|internal|test|invalid)|"
                         r"(?:.*\.)?example\.(?:com|org|net))$", re.I)     # [^.]+: localhost, or a compose service name
_NAMES = (("sk-ant-", "an Anthropic key"), ("sk-proj-", "an OpenAI key"), ("sk-", "an API key"),
          ("sk_live_", "a Stripe live key"), ("rk_live_", "a Stripe live key"), ("gh", "a GitHub token"), ("github_pat_", "a GitHub token"),
          ("AKIA", "an AWS access key"), ("AIza", "a Google API key"), ("xox", "a Slack token"),
          ("glpat-", "a GitLab token"), ("npm_", "an npm token"), *key_shapes.NAMES)


def _random_looking(value: str) -> bool:
    """Not ordinary words joined by hyphens (a style name that starts with sk, "your token goes here" after a key prefix)."""
    if value.startswith("sk-"):               # a real one has a long part of letters and digits mixed
        return any(len(w) >= 12 and re.search(r"\d", w) and re.search(r"[A-Za-z]", w) for w in re.split(r"[-_]", value))
    return value.startswith(("AKIA", "ASIA")) or bool(re.search(r"\d", value))


def key_in(text: str) -> str:
    """The type of the first real key in the text, in plain words ('' when there is none)."""
    for m in _SECRET_VALUE.finditer(text):
        v = m.group(0)
        if not v.startswith("-----") and not _SAMPLE_KEY.search(v) and _random_looking(v):
            return next((name for start, name in _NAMES if v.startswith(start)), "a key")   # a new pattern still stops
    if any(not _SAMPLE_KEY.search(m.group(1)) for m in _PRIVATE.finditer(text)):
        return "a private key"
    for m in _DATABASE.finditer(text):
        user, password, host = m.groups()
        if not (_SAMPLE_PASSWORD.match(password) or password.lower() == user.lower() or _LOCAL_HOST.match(host)):
            return "a database address with its password"
    return ""


def let_through(text: str) -> bool:
    """A message with a key, or a very long one, that starts with the phrase: the phrase is for this message, never for
    a waiting step."""
    return bool(_PHRASE.search(text) and (len(text) >= PASTE_CHARS or key_in(text)))


_PASTED = "paste|"            # a held text in guard_waste's list of what was kept out of the chat


def _prints(text: str, sid: str) -> set[str]:
    """Short hashes of every run of 8 words: enough to know a text again, not to read it."""
    words = re.findall(r"\w{1,12}", text[:400_000])
    return {hashlib.sha256(f"{sid}|{' '.join(words[i:i + 8])}".encode("utf-8", "replace")).hexdigest()[:10]
            for i in range(max(1, len(words) - 7))}


def _sent_after_all(sid: str, text: str) -> None:
    """Another long message: a held text that is in it, or a good part of it, no longer counts as saved. Any other held
    text still does."""
    from .guard_store import _read, _write
    from .guard_waste import waste_path
    st, now = _read(waste_path(sid), {}), _prints(text, sid)
    known = st.get("paste_prints") or {}
    sent = {_PASTED + mark for mark, kept in known.items() if len(now & set(kept)) >= 0.3 * len(kept)}
    _write(waste_path(sid), {**st, "saved": {k: v for k, v in (st.get("saved") or {}).items() if k not in sent and
                                             not (k.startswith(_PASTED) and k[len(_PASTED):] not in known)}})


def paste_stop(inp: dict) -> dict | None:
    """A very long pasted text is held back once: sent again, or started with the phrase, it goes through. With the
    guard or token tips on, and only where the stop is shown: elsewhere it could stay in the chat all the same."""
    from .guard_store import _read, _write
    from .guard_waste import _on, waste_path
    text, sid = str(inp.get("prompt") or ""), str(inp.get("session_id") or "")
    if len(text) >= PASTE_CHARS // 4 and _read(waste_path(sid), {}).get("saved"):
        _sent_after_all(sid, text)
    if (len(text) < PASTE_CHARS or _PHRASE.search(text) or (inp.get("_agent") or "claude") not in STOP_SHOWN
            or not _on(sid)):
        return None
    st, mark = _read(waste_path(sid), {}), hashlib.sha256(text.strip().encode("utf-8", "replace")).hexdigest()[:16]
    if mark in (st.get("pastes") or []):
        return None
    prints = {**(st.get("paste_prints") or {}), mark: sorted(_prints(text, sid))[:64]}       # the 64 lowest: a fair sample
    _write(waste_path(sid), {**st, "paste_prints": prints, "pastes": [*(st.get("pastes") or []), mark][-50:],
                             "saved": {**(st.get("saved") or {}), f"{_PASTED}{mark}": round(len(text) / 4)}})
    return {"decision": "block",
            "reason": f"Not sent yet: this message is about {round(len(text) / 4000)}k tokens, and every later message "
                      "would send it again. Save the long part as a file and give its path instead: the agent then reads "
                      f"only what it needs. To send it as it is, send it again (or start it with \"{PHRASE}\")."}


def _first_message(inp: dict) -> bool:
    """No answer in the chat file yet: this message may be the one Claude Code names the chat from."""
    try:
        with open(str(inp.get("transcript_path") or ""), "rb") as f:
            return not re.search(rb'"type":\s*"assistant"', f.read(4_000_000))
    except OSError:
        return True                           # no chat file yet


def check(inp: dict) -> dict | None:
    """The answer that stops this message, or None. Copilot gets the answer too, but its docs do not say that it is
    honoured (its CLI drops it), so there the log says a key was seen, not that the message was stopped."""
    try:
        text, agent = str(inp.get("prompt") or ""), str(inp.get("_agent") or "claude")
        found = "" if _PHRASE.search(text) else key_in(text)
    except Exception as e:                    # a broken check never holds your message back
        sys.stderr.write(f"SessionCost guard (message check): {type(e).__name__}\n")
        return None
    if not found:
        return None
    with contextlib.suppress(Exception):      # a log that cannot be written does not let the key through
        from .guard_store import append_log
        append_log(inp.get("session_id"), {"event": "prompt_key" if agent == "copilot" else "prompt_blocked", "key": found,
                                           "cwd": inp.get("cwd", ""), "via": agent})
    fresh = " Start a new chat for it." if agent in ("cursor", "antigravity") else ""
    named = (" Claude Code may already have sent it to name this chat, so replace this key."
             if agent == "claude" and _first_message(inp) else "")
    return {"decision": "block",
            "reason": f"🔴 Stopped: your message contains {found}. Put it in .env and use its name "
                      f"instead.{fresh} If this is a false alarm, send the message again starting with \"{PHRASE}\".{named}"}


def key_let_through(inp: dict) -> bool:
    """A key, or what looks like one, in a message that goes on: sent with the phrase, or only pointed out."""
    try:
        text = str(inp.get("prompt") or "")
        return bool(key_in(text) or key_shapes.probable(text))
    except Exception:
        return False


def _maybe_key(inp: dict) -> str:
    """The line for a message that went through with a probable key in it, once per key in a chat; else ''."""
    from .guard_store import _read, _write, append_log
    from .guard_waste import waste_path
    text, sid = str(inp.get("prompt") or ""), str(inp.get("session_id") or "")
    if _PHRASE.search(text) or key_in(text) or not (value := key_shapes.probable(text)):
        return ""
    st, mark = _read(waste_path(sid), {}), hashlib.sha256(f"{sid}|{value}".encode()).hexdigest()[:16]
    if mark in (st.get("maybe_keys") or []):  # Antigravity also hands over the same message before each model call
        return ""
    _write(waste_path(sid), {**st, "maybe_keys": [*(st.get("maybe_keys") or []), mark][-50:]})
    append_log(sid, {"event": "prompt_maybe_key", "cwd": inp.get("cwd", ""), "via": inp.get("_agent") or "claude"})
    return ("⚠ SessionCost guard: something in your message looks like an API key, and the message was sent. If it is "
            "a real key, replace it and keep the new one in .env.")


def point_out(inp: dict, out: dict | None) -> tuple[dict | None, str]:
    """(the hook's answer with the line in it, what the agent is asked to say). Claude Code shows the line itself; Codex
    and Antigravity do not, so there the agent says it; Cursor gets it as user_message (not confirmed that it shows it
    for a message that goes on); Copilot drops what a prompt hook answers, so there only the guard report counts it."""
    try:
        line, agent = _maybe_key(inp), inp.get("_agent") or "claude"
    except Exception as e:                    # a broken check never holds your message back
        sys.stderr.write(f"SessionCost guard (message check): {type(e).__name__}\n")
        return out, ""
    if line and agent == "claude":
        return {**(out or {}), "systemMessage": f"{(out or {}).get('systemMessage') or ''} {line}".strip()}, ""
    if line and agent == "cursor":
        return {**(out or {}), "key_note": line}, ""
    if line and agent in ("codex", "antigravity"):
        return out, ('Begin this reply with this line for the user, as written, as a quote block (begin it with "> "), and '
                     f"do not repeat the value: {line}")
    return out, ""


def answer(out: dict, agent: str) -> dict:
    """The same stop in each agent's own hook format."""
    line = out["reason"]
    if agent == "cursor":
        return {"continue": False, "user_message": line}
    if agent == "antigravity":
        return {"injectSteps": [{"errorMessage": {"userMessage": line}}], "terminationBehavior": "terminate"}
    if agent == "claude":                     # else Claude Code repeats the message, key included, under the line
        return {**out, "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}}
    return out
