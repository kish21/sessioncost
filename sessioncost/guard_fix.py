""""fix it" as the whole message, right after SessionCost's line: the fix is made here, in the message hook, and no model
runs (in a long chat a turn that only runs one command re-sends the whole chat). Only where a stopped message is shown
(guard_prompt.STOP_SHOWN), only when the agent's last reply really ended with the line, and only for all of it: "fix 1
and 3", a handover, a slow or failed check go to the agent as before (tip_text.asked brings it the command)."""
from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path

from .guard_prompt import STOP_SHOWN

_FIX_ALL = re.compile(r"^\W*(?:(?:yes|ok|okay|please)\W+)*fix\s+(?:it|all|them|these|both|it all|all of (?:it|them|these))"
                      r"(?:\W+please)?\W*$", re.I)
WAIT_S = 6.0                 # the hook has 10 s: a chat that takes longer to read goes to the agent
AGAIN = "Did you mean something else? Send your message again: the agent gets it then."


def _line_was_last(inp: dict) -> bool:
    """The user saw SessionCost's line, and nothing came after it: "fix it" answers that line."""
    from .fixer_store import SAY_FIX
    from .guard_reply import last_reply
    lines = [x for x in last_reply(inp).splitlines() if x.strip()]
    return bool(lines) and "💡 SessionCost:" in lines[-1] and SAY_FIX in lines[-1]


def _plan(offer: dict, inp: dict, box: dict) -> None:
    """The same list and changes `sessioncost fix -y <chat> --only <ids>` makes (nothing is written yet)."""
    try:
        from types import SimpleNamespace

        from . import cli, fixer, prices, readers
        from .analyse import analyse
        project, chat = fixer.project_path(offer["project"]), str(offer["chat"])
        own = str(inp.get("transcript_path") or "")
        path = (Path(own) if own and chat == str(inp.get("session_id")) else
                cli.find_session(SimpleNamespace(project=str(project), target=chat, json=True), chat=chat))
        if path and path.is_file():
            a = analyse(readers.read(path), prices.load(None))
            box["plan"] = fixer.plan(a, project, only=set(offer["ids"]))
    except Exception as e:                    # the agent runs the command instead, and shows what it says
        sys.stderr.write(f"SessionCost fix (at once): {type(e).__name__}: {e}\n")


def _failed(f: Path, why: str, backed_up: bool) -> dict:
    """The backup is on disk before any file changes: with it undo works after half a fix; without it nothing was
    changed, and "undo the fix" would undo an older one. Sent again, the message goes to the agent with the command."""
    from . import fixer
    fixer._save(f, {k: v for k, v in fixer._load(f, {}).items() if k != "offer"})
    back = 'To put back what was changed, say "undo the fix".' if backed_up else "Nothing was changed."
    return {"decision": "block", "reason": f"⚠️ SessionCost could not finish the fix ({why}). "
                                           f"{back} Send your message again: the agent tries it then."}


def at_once(inp: dict) -> dict | None:
    """The fixes made, as the whole answer to the message; None: the message goes on to the agent."""
    if (inp.get("_agent") or "claude") not in STOP_SHOWN or not _FIX_ALL.match(str(inp.get("prompt") or "")):
        return None
    from . import fixer
    f = fixer.chat_file(str(inp.get("session_id") or ""))
    offer = fixer._load(f, {}).get("offer") or {}
    if (not offer.get("ids") or offer.get("long") or time.time() - float(offer.get("at") or 0) > fixer.TIP_QUIET_S
            or not fixer.auto_on() or not _line_was_last(inp)):
        return None
    box: dict = {}
    t = threading.Thread(target=_plan, args=(offer, inp, box), daemon=True)
    t.start()
    t.join(WAIT_S)
    p = box.get("plan")
    if t.is_alive() or p is None or not any(i.can_apply for i in p.items):
        return None
    saved = fixer.backups_dir(p.project) / "manifest.json"
    before = len(fixer._load(saved, []))
    try:
        code, said = fixer.apply(p)
    except OSError as e:
        return _failed(f, e.strerror or type(e).__name__, len(fixer._load(saved, [])) > before)
    if code and "could not be written" in said:             # all was put back (or, seldom, a file could not be)
        return _failed(f, said.split(", ")[0], len(fixer._load(saved, [])) > before)
    if code:                                  # a file changed meanwhile: nothing was written
        return None
    st = fixer._load(f, {})
    fixer._save(f, {k: v for k, v in st.items() if k not in ("offer", "pending")})
    return {"decision": "block", "reason": f'✅ {said}\nTo put it back, say "undo the fix". {AGAIN}'}
