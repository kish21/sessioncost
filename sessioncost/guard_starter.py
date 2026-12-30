"""SessionCost's own starters, run.cmd and run.sh. They read the offline switch in the guard's folder before there is a
Python to ask, so read as a script they looked like a change to the guard, and every /sessioncost step was stopped
(end-to-end test 2026-12-27). A starter whose text is exactly one we shipped is known; what it starts, the run.py beside
it, is read in its place. A starter with any other text is read like every script."""
from __future__ import annotations

import hashlib
from pathlib import Path

# sha256 of the text with \n line ends. When a starter changes: add its sum, keep the older ones (an agent's plugin may
# be a version behind the guard). tests/test_e2e_27_december.py says when one is missing.
SHIPPED = {
    "592c80d8bb6ceb1292b22fe7a3b5219e62edf4ae1d9f20bcac4e21f05e04c19d",     # run.cmd 1.2.12
    "8922af54f4b53b3658a7838b06b64ce14065d89826b30c7d2de3331a03d70620",     # run.sh 1.2.12
    "50a12db6171cf993ea2f199cf8f9a195b8aae8347c04394a60ea7d33d3a1bd03",     # run.cmd 1.2.12, test builds up to 29 December
    "9cd737e0e9501ca610e525052bc07292114c21c27954fc5171135d482052f6b2",     # run.sh 1.2.12, test builds up to 29 December
    "85846f2060b507afc61b833e29ceb78c260614ea3694915b849993100a0c6f9a",     # run.cmd 1.2.5 to 1.2.11
    "058eb72dbef61be4a5f25be58e9efe79587de437228c5888eea6fed6449bd387",     # run.sh 1.2.5 to 1.2.11
    "620150c52ad4209ef0f930e96c6426c2d56b59354892bbe0ecadfd117e8a595d",     # run.cmd 1.2.4
    "95d4ffe775535fad4f39c21e4639ce38979d7d0ffee6dcf1caef190065ebca38",     # run.sh 1.2.4
}


def started(scripts: list[tuple[Path, str]]) -> list[tuple[Path, str]]:
    """The scripts a command runs, with a starter of ours replaced by the program it starts."""
    out = []
    for path, text in scripts:
        if path.name.lower() in ("run.cmd", "run.sh") and \
                hashlib.sha256("\n".join(text.splitlines()).encode("utf-8", "replace")).hexdigest() in SHIPPED:
            path = path.with_name("run.py")
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue                      # no program beside it: it starts nothing
        out.append((path, text))
    return out
