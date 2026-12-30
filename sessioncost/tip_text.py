"""The words the live tip gives the agent (fixer.tip): every one of them is paid for, so they are few.

Where a hook sees each message (Claude Code, Codex, Antigravity) the tip carries only the line to show; the command
comes with the message that asks for it. Cursor and Copilot hear SessionCost only when a chat starts, so there the
command comes with the line."""
from __future__ import annotations

import re
import time

from .fixer_store import SAY_FIX, TIP_QUIET_S

START_ONLY = ("cursor", "copilot")
# a message that may answer the line: "fix it", "fix 1 and 3", "fix the first one", "what are these?", "apply them"
_ASKS = re.compile(r"\bfix(?:es)?\s+(?:it|this|that|these|those|them|all|both|everything|only|just|the|number|#?\d)\b|"
                   r"\b(?:apply|undo)\s+(?:it|these|those|them|all|the|both)\b|\bthe fix(?:es)?\b|\bsession\s?cost\b|"
                   r"\bwhat\s+(?:is|are|was|were|do|does)\s+(?:it|this|that|these|those|they)\b|\btoken waste\b", re.I)
ASK_CHARS = 200              # an answer to the line is short; a longer message is a task of its own
REFUSED = "If it is refused, do not try another way: tell the user to type /sessioncost fix and answer yes there."


def show(line: str, start: bool) -> str:
    """The line, and where it goes. Chat-start text stays for the whole chat: there it is said once (owner, 2026-11-12)."""
    where = ("only at the end of your first reply in this chat, put this one line (never repeat it in a later reply)"
             if start else "end your reply with this one line")
    return (f"SessionCost found token waste. Do the user's task first; then {where}, as written, as a quote block "
            f"(\"> \"), as the very last thing:\n{line}\n")


def handover(cmd: str, file: str, on_top: str) -> str:
    """A long chat: the handover is written at once, no yes needed (owner, 2026-11-17)."""
    return (f"This chat is long: before that line, without waiting for the user's yes, run `{cmd}` (it only prints the "
            f"steps) and do what it prints. {_yourself(file, on_top)} If it could not be written, end that line with \"The handover could not be written: \" and why, "
            "instead of its sentence about the handover.")


def _yourself(file: str, on_top: str) -> str:
    return (f"If it is refused, write the handover yourself at the top of {file} ({on_top}): the goal, what is done, files "
            "changed, tests run, what is next. Write it with your own file-edit tool, not a script.")


def write_handover(cmd: str, file: str, on_top: str, start: bool) -> str:
    """The user asks for a handover. Not left to the skill: Codex did not open it, and no file was made (2026-12-29)."""
    if start:                                 # Cursor and Copilot: said in every chat, so as short as can be
        return f"If asked to write a handover, run `{cmd}`, follow it."
    return (f"If the user wants a handover of this chat now (not only talks about one): a file, not only an answer. Run `{cmd}` (it only prints the steps) and do "
            f"what it prints. {_yourself(file, on_top)}")


def no_yes(agent: str, cmd: str) -> str:
    """Nothing changes without the user's yes; with the command where no later message can bring it."""
    safe = ("Do not end that reply with a question of your own. Never apply these fixes without the user's yes: a bare "
            "\"yes\" answers your own question, not this line.")
    if agent in START_ONLY or not agent:
        return f"{safe} {_commands(cmd)}"
    return safe + " If they ask for the fixes, the command comes with their message."


def _commands(cmd: str) -> str:
    look = cmd.replace(" fix -y ", " fix --preview ", 1)
    return (f"Only if the user says \"{SAY_FIX}\" (or picks some), run `{cmd}` (keep only the ids they chose) and show "
            f"what it prints. If they ask what these are, run `{look}` instead. {REFUSED}")


def asked(st: dict, prompt: str) -> str:
    """The command, with a message that may ask for it ('' for any other message)."""
    cmd = str(st.get("pending") or "")
    if not cmd or time.time() - float(st.get("pending_at") or 0) > TIP_QUIET_S:
        return ""
    if len(prompt) > ASK_CHARS or not _ASKS.search(prompt):
        return ""
    return f"If this message is about the SessionCost line, not about your own work: {_commands(cmd)}"
