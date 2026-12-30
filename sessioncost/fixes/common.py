"""Shared by the checks: tokens from characters, yes-turns and questions, what a call's input cost, turn lists."""
from __future__ import annotations

import re

from .. import prices as pricemod
from ..model import Call, Claim, Session

CONFIRM = {"y", "yes", "yes please", "yep", "yeah", "ok", "okay", "k", "sure", "go", "go ahead", "go on", "do it",
           "proceed", "continue", "save", "save it", "confirm", "confirmed", "approve", "approved", "lgtm",
           "sounds good", "looks good", "ship it", "fine"}


def tok(chars: int) -> int:
    return max(0, int(chars) // 4)


def changed_after_start(s: Session, paths) -> list[str]:
    """The files among `paths` last saved after the chat began: the report's numbers are from before that change."""
    from pathlib import Path
    if not s.started:
        return []
    began = s.started.timestamp()
    out = []
    for p in paths:
        try:
            if p and Path(p).is_file() and Path(p).stat().st_mtime > began and str(p) not in out:
                out.append(str(p))
        except OSError:
            continue
    return out


def before_change_note(names: list[str]) -> str:
    """One sentence for a card whose files changed after the chat began."""
    if not names:
        return ""
    return (f" You changed {' and '.join(names)} after this chat began, so these numbers are from before that "
            "change: a new chat shows the effect.")


def helper_name(s: Session, agent: str) -> str:
    """A helper as the report names it: its task ("Vision Co-Founder Reviewer"), else its id."""
    h = next((h for h in s.helpers if h.calls and h.calls[0].agent == agent), None)
    return f"“{h.description}”" if h and h.description else agent.split(":", 1)[-1]


def is_confirm(text: str, options: bool = False) -> bool:
    """A reply that only says go ahead. With `options` (the agent listed a) b) c) choices), a bare letter too."""
    t = re.sub(r"[^\w\s]", "", (text or "").lower()).strip()
    t = re.sub(r"\s+", " ", t)
    return bool(t) and len(t) <= 25 and (t in CONFIRM or (options and t in ("a", "b", "c")))


ASK_RE = re.compile(r"\b(shall i|should i|do you want|would you like|want me to|may i|can i|ok to|okay to|is that ok|"
                    r"sound good|good to go|ready (?:for me )?to|before i (?:go|continue|proceed))\b", re.I)
OPTIONS_RE = re.compile(r"(?:^|\n)\s*[*_]*[a-c][).][*_]*\s+\S")
OPTIONS_TAIL = 600       # lettered choices count when they are in the end of the message


def lettered(text: str) -> bool:
    """Did the agent's message end with lettered choices (a) ... b) ...), the way many skills ask?"""
    return bool(OPTIONS_RE.search((text or "")[-OPTIONS_TAIL:]))


def asked(text: str) -> bool:
    """Did the agent's message end by asking the user something? A finished report ("Done. All tests pass.") did
    not, so an "ok" after it is the user saying thanks, not a stop the agent made."""
    t = re.sub(r"[\s*_`>)\]]+$", "", text or "")
    tail = re.split(r"(?<=[.!?])\s+", t)[-2:]
    return t.endswith("?") or any("?" in x for x in tail) or bool(ASK_RE.search(" ".join(tail))) or lettered(text)


def sent_usd(c: Call, r: dict) -> float:
    cc = pricemod.cost(c.usage, r)
    return cc["input"] + cc["cache_write_5m"] + cc["cache_write_1h"] + cc["cache_read"]



def _where(turns) -> str:
    ts = sorted(turns)
    return ("turn " if len(ts) == 1 else "turns ") + ", ".join(str(t) for t in ts) if ts else ""


turns_where = _where


def setup_tokens(s: Session) -> int:
    if not s.setup.known or not s.calls:
        return 0
    return min(tok(s.setup.chars), min(c.usage.context for c in s.calls))


def short_target(target: str, cwd: str = "") -> str:
    t = (target or "").replace("\\", "/").strip()
    c = (cwd or "").replace("\\", "/").rstrip("/")
    if c and t.lower().startswith(c.lower() + "/"):
        t = t[len(c) + 1 :]
    if "/" in t and len(t) > 48:
        t = t.rsplit("/", 1)[-1]
    return t[:60]


def src(c: Call, a) -> tuple:
    """The name of one tool result's text, the same in every check (fixes/overlap.py counts it once)."""
    return ("result", c.agent, c.n, a.id)


def compacted(before: Call, c: Call) -> bool:
    """Was the chat compacted between these two calls? What it sends dropped by more than 60%."""
    return before.usage.context > 20_000 and c.usage.context < before.usage.context * 0.4


class Ledger:
    """A check's claims (model.Claim), call by call; its saving is their sum."""

    def __init__(self):
        self.claims: list[Claim] = []

    def add(self, source: tuple, c: Call, tokens: int, usd: float, kind: str = "carry", turn: int | None = None):
        self.claims.append(Claim(source, (c.agent, c.n), c.turn if turn is None else turn, int(tokens), usd, kind))

    def carry(self, source: tuple, tokens: int, later: list[Call], pr, first_new: bool = True, turn=None):
        """`tokens` of text sent again by each later call: as new input on the first (unless not `first_new`), from
        the cache after that. Ends where the chat was compacted: the text is no longer in it."""
        for k, lc in enumerate(later):
            if k and compacted(later[k - 1], lc):
                break
            r = pr.rates(lc)
            rate = pricemod.new_input_rate(lc.usage, r) if k == 0 and first_new else r["cache_read"]
            self.add(source, lc, tokens, tokens * rate / 1e6, turn=turn)

    @property
    def tokens(self) -> int:
        return sum(c.tokens for c in self.claims if c.kind != "price")

    @property
    def usd(self) -> float:
        return sum(c.usd for c in self.claims)

    def per_turn(self) -> dict[int, int]:
        out: dict[int, int] = {}
        for c in self.claims:
            if c.kind != "price":
                out[c.turn] = out.get(c.turn, 0) + c.tokens
        return out


def first_and_cached(tokens: int, calls: list[Call], pr) -> float:
    """What these tokens at the front of every call cost: from the cache as far as the call read from it, the rest as new
    input, and never more than the call paid for."""
    usd = 0.0
    for c in calls if tokens > 0 else []:
        r, u = pr.rates(c), c.usage
        from_cache = min(tokens, u.cache_read)
        usd += (from_cache * r["cache_read"] + min(tokens - from_cache, u.new_input) * pricemod.new_input_rate(u, r)) / 1e6
    return usd
