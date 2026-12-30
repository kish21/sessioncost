"""A forked chat (or one Claude Code went on with in a new file) starts with a copy of the first chat's log, its model calls
included. Added up over all chats, each call counts once: in the chat that ended first. The other keeps its own work only.

Known by the call's own id, so for Claude Code. Codex keeps only the new calls in a fork's file (seen in a real one,
2026-12-29); the logs of the other agents hold no id that is the same in two chats."""
from __future__ import annotations

COPIES = ("claude-code",)
FIELDS = ("sent", "output", "usd", "tools", "commits")


def rows(s, calls: list[dict], count) -> list[list]:
    """What a saved summary keeps of each call: [id, model, turn, helper?, sent, output, usd, tools, commits]."""
    if getattr(s, "agent", "") not in COPIES:
        return []
    main = len(s.calls)
    return [[c.msg_id, d["model"], c.turn, i >= main, d["sent"]["tokens"], d["written"]["tokens"], round(d["usd"], 8), *count([c])]
            for i, (c, d) in enumerate(zip(s.all_calls, calls)) if c.msg_id]


def count_once(chats: list[tuple]) -> list[tuple]:
    """[(stamp, path, summary)] in the same order, each call left in one chat only. The saved summaries are not changed."""
    order = sorted(range(len(chats)), key=lambda i: (str(chats[i][2]["meta"].get("ended") or "~"), str(chats[i][1])))
    seen: set = set()
    out = list(chats)
    for i in order:
        stamp, path, a = chats[i]
        ids = a.get("ids") or []
        copied = [r for r in ids if r[0] in seen]
        seen.update(r[0] for r in ids)
        if copied:
            out[i] = (stamp, path, _without(a, copied, [r for r in ids if r not in copied]))
    return out


def _without(a: dict, copied: list[list], own: list[list]) -> dict:
    gone = dict(zip(FIELDS, (sum(r[4 + k] for r in copied) for k in range(len(FIELDS)))))
    tot = dict(a["totals"])
    share = len(own) / (len(own) + len(copied))
    helpers = sum(1 for r in copied if r[3])
    turns = {r[2] for r in copied if r[2]} - {r[2] for r in own}
    tot.update(usd=round(max(0.0, tot["usd"] - gone["usd"]), 8), sent=max(0, tot["sent"] - gone["sent"]),
               output=max(0, tot["output"] - gone["output"]), helper_calls=max(0, tot["helper_calls"] - helpers),
               calls=max(0, tot["calls"] - (len(copied) - helpers)), turns=max(0, tot["turns"] - len(turns)),
               working_min=tot["working_min"] * share, waiting_min=tot["waiting_min"] * share)       # not kept per call: by share
    models = {m["model"]: dict(m) for m in a.get("by_model") or []}
    for r in copied:
        m = models.get(str(r[1] or a["meta"]["model"]))
        if m:
            m.update(calls=m["calls"] - 1, sent=m["sent"] - r[4], output=m["output"] - r[5], usd=round(max(0.0, m["usd"] - r[6]), 8))
    new = {**a, "totals": tot, "by_model": [m for m in models.values() if m["calls"] > 0]}
    for k in ("tools", "commits"):
        if k in a:
            new[k] = max(0, a[k] - gone[k])
    # what a fix would have saved is worked out per chat, an estimate: the part of the tokens that are the chat's own
    part = tot["sent"] / a["totals"]["sent"] if a["totals"]["sent"] else 0.0
    if "saving" in a:
        new["saving"] = {"usd": round(a["saving"]["usd"] * part, 8), "tokens": round(a["saving"]["tokens"] * part)}
    if "fixes" in a:
        new["fixes"] = [{**f, "saving_tokens": round(f["saving_tokens"] * part), "saving_usd": round(f["saving_usd"] * part, 8)}
                        for f in a["fixes"]] if own else []
    return new
