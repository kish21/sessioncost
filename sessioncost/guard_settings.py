"""SessionCost's own settings and facts (token tips, the handover size, the budget, status, version), asked for as the
whole message: answered here, in the message hook, and no model runs. Only where a stopped message is shown
(guard_prompt.STOP_SHOWN); in any other words, or with anything more in the message, the agent does it as before.
"turn token tips on" stays with the agent: it also sets up the other agents' hooks and asks about the number."""
from __future__ import annotations

import re
import sys
import threading
from pathlib import Path

from .guard_prompt import STOP_SHOWN

WAIT_S = 6.0                 # status reads the chat; the hook has 10 s: a chat that takes longer goes to the agent
_CMD = r"[/$](?:sessioncost:)?sessioncost\s+"
_AMOUNT = r"(\$?\s?\d+(?:\.\d+)?\s?(?:\$|usd|dollars?|[km])?)"      # 150k: the token limit (fixer_store.set_budget)
_ASKED = [(what, re.compile(rf"^\s*(?:please\s+)?(?:{words})[\s.!?]*(?:please[\s.!]*)?$", re.I)) for what, words in (
    ("tips-off", rf"turn\s+(?:the\s+)?token\s+tips\s+off|turn\s+off\s+(?:the\s+)?token\s+tips|{_CMD}fix\s+auto\s+off"),
    ("tips", rf"are\s+(?:the\s+)?token\s+tips\s+on|{_CMD}fix\s+auto"),
    ("long-chat", rf"warn\s+me\s+at\s+(\d+(?:\.\d+)?\s?[km]?)(?:\s+tokens)?|{_CMD}fix\s+long-chat\s+(\d+(?:\.\d+)?[km]?)"),
    ("budget-off", rf"clear\s+my\s+budget|{_CMD}fix\s+budget\s+off"),
    ("budget-set", rf"set\s+my\s+budget\s+to\s+{_AMOUNT}|{_CMD}fix\s+budget\s+{_AMOUNT}"),
    ("budget", rf"(?:what\s+is|what's|show)\s+my\s+budget|{_CMD}fix\s+budget"),
    ("status", rf"(?:show\s+(?:me\s+)?(?:the\s+)?)?sessioncost\s+status|what\s+is\s+sessioncost\s+doing|{_CMD}status"),
    ("version", rf"sessioncost\s+version|(?:which|what)\s+version\s+of\s+sessioncost\s+(?:do\s+i\s+have|is\s+this)|{_CMD}version"))]


def _status(inp: dict, box: dict) -> None:
    """The block `sessioncost status` prints, for this chat."""
    try:
        path = Path(str(inp.get("transcript_path") or ""))
        if path.is_file():
            from . import prices, readers, status
            from .analyse import analyse
            from .guard_switch import _project
            box["said"] = status.block(analyse(readers.read(path), prices.load(None)), _project(inp))
    except Exception as e:                    # the agent runs the command instead
        sys.stderr.write(f"SessionCost status (at once): {type(e).__name__}: {e}\n")


def _answer(what: str, value: str, inp: dict) -> tuple[int, str]:
    """(0 when it is done, the line to show); an empty line: the agent does it."""
    from . import fixer_store as fs
    if what == "tips-off":
        return 0, fs.set_auto(False)
    if what == "tips":
        return 0, fs.auto_text()
    if what == "long-chat":
        return fs.set_long_chat(value)
    if what == "budget-off":
        return fs.set_budget("off")
    if what == "budget-set":
        return fs.set_budget(value)
    if what == "budget":
        return 0, fs.budget_text()
    if what == "version":
        from . import __version__
        return 0, f"SessionCost {__version__}. Every copy on this computer: sessioncost version --all"
    box: dict = {}
    t = threading.Thread(target=_status, args=(inp, box), daemon=True)
    t.start()
    t.join(WAIT_S)
    return 0, box.get("said") or ""


def at_once(inp: dict) -> dict | None:
    """The answer in place of the agent's; None: the message goes on to the agent."""
    text = str(inp.get("prompt") or "")
    if len(text) > 100 or (inp.get("_agent") or "claude") not in STOP_SHOWN:
        return None
    what, m = next(((w, m) for w, rx in _ASKED if (m := rx.match(text))), ("", None))
    if not m:
        return None
    code, said = _answer(what, next((g for g in m.groups() if g), ""), inp)
    if not said:
        return None
    from .guard_switch import AT_ONCE
    return {"decision": "block", "reason": f"⚠️ {said}" if code else f"{AT_ONCE}\n{said}"}
