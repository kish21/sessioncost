"""Is this week better than last week? Judged by the share of what was sent, not by the sum: a week with four times the
chats has more waste in total and can still be the better week (review 2026-12-25, issue #55)."""
from __future__ import annotations

STEP_PP = 1.0        # the whole week: a change under one point of the tokens sent is "about the same"
STEP_REL = 0.10      # one kind of waste: a change under a tenth is "the same"


def share(tokens: float, sent: float) -> float:
    return round(min(100.0, 100.0 * tokens / sent), 1) if sent > 0 else 0.0


def pct(x: float) -> str:
    return "under 0.1%" if 0 < x < 0.1 else f"{x:.1f}%" if x < 10 else f"{x:.0f}%"


def rates(cur: dict | None, prev: dict | None, this_b: dict, prev_b: dict) -> tuple[float, float, str]:
    """(this week, last week, of what) for one kind of waste: its share of the tokens sent, or of the money for a
    waste that costs money only (a big model for a small step)."""
    in_tokens = any(w and w["saving_tokens"] > 0 for w in (cur, prev))
    part, whole, unit = ("saving_tokens", "sent", "tokens sent") if in_tokens else ("saving_usd", "usd", "spend")

    def one(w: dict | None, b: dict) -> float:
        return 100.0 * w[part] / b[whole] if w and b[whole] > 0 else 0.0
    return one(cur, this_b), one(prev, prev_b), unit


def direction(cur: float, prev: float) -> str:
    if cur < prev * (1 - STEP_REL):
        return "down"
    return "up" if cur > prev * (1 + STEP_REL) else "same"


def verdict(this: dict, last: dict, tok) -> tuple[str, str]:
    """(tone, sentence) for the two finished weeks; `tok` writes a number of tokens."""
    if not this["chats"] and not last["chats"]:
        return "neutral", "No chats recorded in the last two weeks."
    if not this["chats"]:
        return "neutral", f"No chats recorded this week (last week: {last['chats']} chats, {tok(last['sent'])} tokens sent)."
    if not last["chats"]:
        return "neutral", (f"No chats last week to compare with (this week: {this['chats']} chat{'s' if this['chats'] != 1 else ''}, "
                           f"{pct(this['waste_token_pct'])} of the tokens sent were waste).")
    if not any(b[k] for b in (this, last) for k in ("waste_tokens", "waste_usd")):
        return "ok", "Clean week: no built-in waste checks fired this week or last week."
    now, before = this["waste_token_pct"], last["waste_token_pct"]
    chats = f" ({this['chats']} chats this week, {last['chats']} last week)"
    if now <= before - STEP_PP:
        return "ok", f"Waste dropped from {pct(before)} to {pct(now)} of the tokens you sent{chats}."
    if now >= before + STEP_PP:
        return "warn", f"Waste rose from {pct(before)} to {pct(now)} of the tokens you sent{chats}."
    return "neutral", f"Waste stayed about the same: {pct(now)} of the tokens you sent, {pct(before)} last week{chats}."


def impact(cur: dict | None, prev: dict | None, this_b: dict, prev_b: dict) -> tuple[str, str]:
    """(helped | holding | still_happening | unknown, note) for a rule or fix that is in place."""
    now, before, unit = rates(cur, prev, this_b, prev_b)
    n = int(cur["chats"]) if cur else 0
    if not this_b["chats"]:
        return "holding", "No chats this week, so nothing to compare."
    if prev and not cur:
        return "helped", f"Gone this week (was {pct(before)} of {unit} last week)."
    if not prev and not cur:
        return "holding", "No waste of this kind this week."
    if not prev:
        return "still_happening", f"Still fired in {n} chat{'s' if n != 1 else ''} ({pct(now)} of {unit}) even with the rule in place."
    if direction(now, before) == "down":
        return "helped", f"Down from {pct(before)} to {pct(now)} of {unit}."
    return "still_happening", f"Did not drop: {pct(before)} of {unit} last week, {pct(now)} this week, with the rule in place."
