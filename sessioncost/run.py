"""Starts an installed SessionCost: `python <this file> <command>`, the same commands as `sessioncost`.

`python -m sessioncost` looks in the current folder first, so a project with its own sessioncost folder, or a token.py,
supplied the code that ran (review 2026-12-29). A file started by its path never looks there."""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
if sys.path and os.path.abspath(sys.path[0] or os.curdir) == here:
    sys.path.pop(0)                    # the package's own folder: its modules must never stand in for Python's own
sys.path.insert(0, os.path.dirname(here))
import sessioncost  # noqa: E402, F401 (this copy, not another one further on)

sys.path.pop(0)                        # the other packages beside it come after Python's own again
from sessioncost.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
