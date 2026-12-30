"""The file an installed SessionCost's hooks start: start-hook.py, written next to hook.py by `sessioncost setup`.

pip removes only the files it installed itself, so this one stays after a plain `pip uninstall sessioncost`. The hooks
still name it, and it lets every step pass. Without it Python ended with 2 ("can't open file"), which agents read as
"block": Claude Code refused every message (review 2026-12-29). Only a removed package lets steps pass: with hook.py gone
and the rest still there, someone took the guard out, and the step stays stopped."""
from __future__ import annotations

from pathlib import Path

NAME = "start-hook.py"      # recognised as the guard's own wherever hook.py is (names.py, risk_settings.py)
TEXT = '''"""Written by `sessioncost setup`: starts the guard next to it. When SessionCost was removed, it lets each step pass."""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
if sys.path and os.path.abspath(sys.path[0] or os.curdir) == here:
    sys.path.pop(0)
hook = os.path.join(here, "hook.py")
if os.path.isfile(hook):
    sys.argv[0] = hook
    with open(hook, "rb") as f:
        code = compile(f.read(), hook, "exec")
    exec(code, {"__name__": "__main__", "__file__": hook})
elif os.path.exists(os.path.join(here, "__init__.py")):
    sys.stderr.write("SessionCost's guard is damaged: hook.py is missing. Install SessionCost again, then run its setup.\\n")
    sys.exit(2)
elif sys.argv[2:] == ["session-start", "claude"]:
    print('{"systemMessage": "SessionCost was removed from this computer, so its guard checks nothing any more. To take its '
          'last lines out of your settings too: install it again and run sessioncost uninstall."}')
elif sys.argv[3:] == ["antigravity"]:
    print("{}")
'''


def starter(hook: Path) -> Path:
    """start-hook.py beside this hook.py, written when it is not there yet; hook.py itself when it cannot be written."""
    f = hook.with_name(NAME)
    try:
        if not f.is_file() or f.read_text(encoding="utf-8") != TEXT:
            f.write_text(TEXT, encoding="utf-8", newline="\n")
    except (OSError, UnicodeDecodeError):
        return hook
    return f
