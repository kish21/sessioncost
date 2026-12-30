"""sessioncost fix, the to-do list: one item per kind of waste found, the change that fixes each, and how it is shown."""
from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import fixes as fixmod
from .fixes.unused_skills import HIDE as SKILL_HIDE, off_steps as skill_steps, plain as plain_skill
from . import fixer_deny, practices, rules
from .rule_text import add_rule
from .fixer_store import (BUILTIN_SETTING, HANDOVER_NAME, LONG_CHAT, RULE_OF, SETTINGS, _first, _load, _size, _tok, _ts, _usd,
                          budget_usd, fixes_file, learned, learned_here, long_chat, project_path)

# every agent's own instruction file at a project's top: a rule goes into each one that is there (two developers on
# two agents in one project both get it), never into a new file for an agent the project does not use
AGENT_FILES = ("CLAUDE.md", "GEMINI.md", "AGENTS.md", ".cursor/rules/sessioncost.mdc", ".github/copilot-instructions.md")



# ---- the to-do list and the change for each item ----
def count_once(items: list[tuple[str, int, dict]]) -> int:
    """The tokens of these (id, tokens, shared) together: what two fixes both point at counts once (fixes/overlap.py
    shared); never less than the largest alone."""
    ids = {i for i, _, _ in items}
    twice = sum(int(n) for _, _, shared in items for o, n in (shared or {}).items() if o in ids) // 2
    return max(sum(t for _, t, _ in items) - twice, max((t for _, t, _ in items), default=0))


@dataclass
class Change:
    path: Path
    before: str | None          # None: the file does not exist yet
    after: str

    def diff(self, project: Path) -> str:
        try:
            name = self.path.relative_to(project).as_posix()
        except ValueError:
            name = self.path.as_posix()
        a = [x if x.endswith("\n") else x + "\n" for x in (self.before or "").replace("\r\n", "\n").splitlines(True)]
        b = [x if x.endswith("\n") else x + "\n" for x in self.after.replace("\r\n", "\n").splitlines(True)]
        return "".join(difflib.unified_diff(a, b, "/dev/null" if self.before is None else f"a/{name}", f"b/{name}", n=1))


@dataclass
class Item:
    id: str
    title: str
    why: str
    tokens: int                 # the waste measured in this chat
    kind: str                   # rule | setting | manual | handover | came-back | not-followed
    usd: float = 0.0            # what those tokens cost in this chat
    line: str = ""              # the to-do line the agent shows
    change: Change | None = None
    also: list[Change] = field(default_factory=list)   # the same rule in the other agents' files of the project
    steps: str = ""             # what the user does by hand (no setting SessionCost can change)
    problem: str = ""           # why it cannot be applied
    shared: dict[str, int] = field(default_factory=dict)  # fix id -> tokens both this and that fix point at

    @property
    def can_apply(self) -> bool:
        return self.kind in ("rule", "setting") and self.change is not None and not self.problem


@dataclass
class Plan:
    project: Path
    agent: str
    chat: str
    title: str
    calls: int
    context: int
    usd: float = 0.0
    subscription: bool = False  # a plan not billed per token: the money is what the tokens would cost at API prices
    items: list[Item] = field(default_factory=list)
    originals: dict[str, bytes | None] = field(default_factory=dict)
    finals: dict[str, str] = field(default_factory=dict)

    @property
    def saving_tokens(self) -> int:
        """Only what applying would fix: never manual steps, the handover or waste that came back."""
        return count_once([(i.id, i.tokens, i.shared) for i in self.items if i.can_apply])

    @property
    def saving_usd(self) -> float:
        """The money of saving_tokens: the fixes' own money, less the share of it that shared tokens counted twice."""
        can = [i for i in self.items if i.can_apply]
        tok = sum(i.tokens for i in can)
        return sum(i.usd for i in can) * (self.saving_tokens / tok if tok else 1.0)


def rules_file(agent: str, project: Path) -> Path:
    if agent == "claude-code":
        return project / "CLAUDE.md"
    if agent == "antigravity":
        only_agents = (project / "AGENTS.md").is_file() and not (project / "GEMINI.md").is_file()
        return project / ("AGENTS.md" if only_agents else "GEMINI.md")
    if agent == "cursor":
        return project / ".cursor" / "rules" / "sessioncost.mdc"
    if agent in ("copilot", "copilot-vscode"):
        return project / ".github" / "copilot-instructions.md"
    return project / "AGENTS.md"


def _read(path: Path) -> tuple[str | None, bytes | None, str]:
    """(text, bytes as they are, problem). A file that is not UTF-8 text is never touched."""
    if not path.exists():
        return None, None, ""
    try:
        raw = path.read_bytes()
    except OSError as e:
        return None, None, f"could not read {path.name} ({e.strerror or e}), so it was not changed"
    try:
        return raw.decode("utf-8-sig"), raw, ""
    except UnicodeDecodeError:
        return None, raw, f"{path.name} is not UTF-8 text, so it was not changed"


UNUSED_IDS = ("unused-tools", "unused-builtin", "unused-skills")   # kept only if recent chats did not use them either
# report only, never in `fix`: the user's own agent proposes these changes and waits for a yes (skills, helper files)
REPORT_ONLY = ("long-chat", "skill-cost", "hook-output", "large-files", "notes-file")
# in `fix` as a step the user takes, never in the live tip: they save money, and the tip speaks of tokens only
CHEAPER_MODEL = ("model-choice", "helper-model", "cache-break")


def _settings(text: str | None, updates: dict) -> tuple[str | None, str]:
    """(new text, problem). A settings file that does not parse is never overwritten."""
    data: dict = {}
    if text and text.strip():
        try:
            data = json.loads(text)
        except ValueError:
            return None, "is not valid JSON, so SessionCost did not change it: fix it by hand, then run this again"
        if not isinstance(data, dict):
            return None, "is not a JSON object, so SessionCost did not change it"
    new, changed = dict(data), False
    for k, v in updates.items():
        if isinstance(v, dict):               # e.g. skillOverrides: a value the user set stays as they set it
            have = new.get(k) if isinstance(new.get(k), dict) else {}
            add = {x: y for x, y in v.items() if x not in have}
            if add:
                new[k], changed = {**have, **add}, True
        elif isinstance(v, list):
            have = new.get(k) if isinstance(new.get(k), list) else []
            add = [x for x in v if x not in have]
            if add:
                new[k], changed = have + add, True
        elif new.get(k) != v:
            new[k], changed = v, True
    if not changed:
        return text, ""
    nl = "\r\n" if text and "\r\n" in text else "\n"           # the file's own line endings and its own letters
    return json.dumps(new, indent=2, ensure_ascii=False).replace("\n", nl) + nl, ""


def _narrow_builtin(it, targets: list[str], per: dict, was: int) -> None:
    """The built-in tools item after a recent chat of this project used some of them: its title, reason and saving
    name only the tools still switched off (the setting change already holds only those)."""
    s = "s" if len(targets) > 1 else ""
    names = " and ".join(targets)
    it.title = f"Switch off Claude Code's own {names} tool{s} (not used in this project's recent chats)"
    it.why = (f"Claude Code's own {names} tool{s} went out with every call and no recent chat of this project used "
              f"{'them' if s else 'it'}; the other built-in tools are kept, because a recent chat used them.")
    whole = it.tokens
    it.tokens = sum(int(per.get(t) or 0) for t in targets) if per else round(whole * len(targets) / max(1, was))
    it.usd = it.usd * it.tokens / whole if whole else 0.0   # the same share of the money


def _narrow(it, f: dict, targets: list[str], agent: str) -> None:
    """The item after recent chats used some of its targets, where SessionCost has no setting to change: its tokens,
    money, title and steps are about the rest only."""
    per, whole, every = f.get("per_target") or {}, it.tokens, f.get("targets") or []
    it.tokens = sum(int(per.get(t) or 0) for t in targets) if per else round(whole * len(targets) / max(1, len(every)))
    it.usd = it.usd * it.tokens / whole if whole else 0.0
    it.title = f"{', '.join(targets)}: not used in this project's recent chats"
    it.why = "Sent with every call, and no recent chat of this project used it; the others are kept, because one did."
    if it.id == "unused-tools":
        it.steps = fixmod.turn_off_steps(agent, targets)


def split_servers(project: Path, targets: list[str]) -> tuple[list[str], list[str]]:
    """(servers of this project's .mcp.json, which SessionCost can switch off in Claude Code; the rest)."""
    mcp = _load(Path(project) / ".mcp.json", {}).get("mcpServers") or {}
    return [t for t in targets if t in mcp], [t for t in targets if t not in mcp]


def not_followed(rule: dict, started: float) -> bool:
    """The rule was in the agent's file before this chat began, and the waste happened anyway."""
    return bool(rule.get("in_file")) and bool(started) and 0 < _ts(rule.get("file_changed")) < started


def for_report(a: dict, project) -> None:
    """Tell the report which settings `sessioncost fix` changes by itself (Claude Code), so the card does not say
    "the agent cannot change it", and leaves the user's own steps only for the rest."""
    if (a.get("meta") or {}).get("agent") != "claude-code" or not project:
        return
    for f in a.get("fixes") or []:
        if f.get("id") == "unused-builtin":
            f["sc_can"] = [t for t in f.get("targets") or [] if t in BUILTIN_SETTING]
            if f["sc_can"]:
                f["how"] = ""
        elif f.get("id") == "unused-tools":
            idle, rest = split_servers(Path(project), f.get("targets") or [])
            if idle:
                f["sc_can"] = idle
                f["how"] = fixmod.turn_off_steps("claude-code", rest) if rest else ""
        elif f.get("id") == "unused-skills":
            mine = [t for t in f.get("targets") or [] if plain_skill(t, project)]
            if mine:
                f["sc_can"] = mine
                rest = [t for t in f.get("targets") or [] if not plain_skill(t, project)]
                f["how"] = skill_steps(rest, project) if rest else ""


def plan(a: dict, project, only: set[str] | None = None, home: Path | None = None) -> Plan:
    """Each waste found in this chat, ranked by tokens, with the exact change that fixes it (nothing is written)."""
    project = project_path(project)
    meta = a.get("meta") or {}
    agent = meta.get("agent") or "claude-code"
    main = [c for c in a.get("calls") or [] if c.get("agent", "main") == "main"]
    p = Plan(project=project, agent=agent, chat=str(meta.get("session_id") or ""), title=str(meta.get("title") or ""),
             calls=int((a.get("totals") or {}).get("calls") or len(main)),
             context=int(main[-1].get("context") or 0) if main else 0,
             usd=float((a.get("totals") or {}).get("usd") or 0.0),
             subscription=bool((a.get("money") or {}).get("subscription")))
    started = _ts(meta.get("started"))
    mem_file = _load(fixes_file(project), {})
    applied = {r.get("id"): r for r in mem_file.get("applied", []) if isinstance(r, dict)}
    seen_chats = mem_file.get("seen") or {}
    recent_seen = [s for cid, s in sorted(seen_chats.items(), key=lambda x: -_ts(x[1].get("started")))
                   if cid != p.chat and isinstance(s, dict) and "unused_targets" in s][:4]
    checked = {r["text"]: r for r in rules.check(agent, str(project), home)["rules"]}
    in_file = {t: r["in_file"] for t, r in checked.items()}
    texts: dict[Path, str | None] = {}
    problems: dict[Path, str] = {}

    def current(path: Path) -> tuple[str | None, str]:
        if path not in texts:
            text, raw, prob = _read(path)
            texts[path], problems[path], p.originals[str(path)] = text, prob, raw
        return texts[path], problems[path]

    def add_everywhere(it: Item, rule: str) -> None:
        """The rule into this agent's file (the item's change), then into every other agent's file already here."""
        main = rules_file(agent, project)
        before, prob = current(main)
        if prob:
            it.problem = prob
            return
        it.change = Change(main, before, add_rule(before, rule, main))
        texts[main] = it.change.after
        for path in (project / n for n in AGENT_FILES):
            if path == main or not path.is_file():
                continue
            before, prob = current(path)
            if prob or rules._plain(rule) in rules._plain(before or ""):
                continue
            it.also.append(Change(path, before, add_rule(before, rule, path)))
            texts[path] = it.also[-1].after

    def block_reads(it: Item, folders: list[str]) -> None:
        """Claude Code: its file tools are kept out of the installed folders too (fixer_deny.py)."""
        path = project / SETTINGS
        before, prob = current(path)
        after, prob = (None, prob) if prob else fixer_deny.add(before, folders)
        if prob:
            it.why += f" (Only the rule is added: {prob}.)"
        elif after:
            it.also.append(Change(path, before, after))
            texts[path] = after

    def came_back(fid: str) -> dict | None:
        rec = applied.get(fid)
        return rec if rec and rec.get("chat") != p.chat and started > _ts(rec.get("at")) else None

    for f in a.get("fixes") or []:
        fid = str(f.get("id") or "")
        if fid in REPORT_ONLY or (only is not None and fid not in only):
            continue
        targets = list(f.get("targets") or [])
        recent = [s for s in recent_seen if fid != "unused-skills" or s.get("skills_known")]
        if fid in UNUSED_IDS and targets and recent:
            targets = [t for t in targets if all(t in (s.get("unused_targets") or {}).get(fid, []) for s in recent)]
            if not targets:
                continue
        it = Item(id=fid, title=str(f.get("title") or fid), why=_first(f.get("why", "")),
                  tokens=int(f.get("saving_tokens") or 0), usd=float(f.get("saving_usd") or 0.0), kind="manual",
                  steps=str(f.get("how") or ""), shared=dict(f.get("shared") or {}))
        rule, updates, rest = RULE_OF.get(fid), {}, []
        if fid == "helper-model":             # where each helper's model is set, then the trade-off
            it.steps = "\n".join([*(f.get("items") or [])[:3], it.steps.replace(" (below)", "")])
        if fid == "unused-builtin" and agent == "claude-code":
            updates = dict(BUILTIN_SETTING[t] for t in targets if t in BUILTIN_SETTING)
            if len(targets) < len(f.get("targets") or []):    # a recent chat used one: name and count only the rest
                _narrow_builtin(it, targets, f.get("per_target") or {}, len(f.get("targets") or []))
        elif fid == "unused-tools" and agent == "claude-code":
            idle, rest = split_servers(project, targets)
            if idle:
                updates = {"disabledMcpjsonServers": idle}
                per = f.get("per_target") or {}
                whole = it.tokens
                it.tokens = (sum(int(per.get(t) or 0) for t in idle) if per else
                             round(it.tokens * len(idle) / max(1, len(idle) + len(rest))))
                it.usd = it.usd * it.tokens / whole if whole else 0.0   # the same share of the money
        elif fid == "unused-skills" and agent == "claude-code":
            idle = [t for t in targets if plain_skill(t, project, home)]
            rest = [t for t in targets if not plain_skill(t, project, home)]
            if idle:
                updates = {"skillOverrides": {t: SKILL_HIDE for t in idle}}
            per, whole, every = f.get("per_target") or {}, it.tokens, f.get("targets") or []
            count = idle or targets           # plugin / claude.ai skills the setting cannot hide: not counted
            if len(count) < len(every):       # a recent chat used some, or some cannot be hidden: count only these
                it.tokens = (sum(int(per.get(t) or 0) for t in count) if per else
                             round(whole * len(count) / max(1, len(every))))
                it.usd = it.usd * it.tokens / whole if whole else 0.0
                it.title = f"Hide {', '.join(count)} (not used in this project's recent chats)"
        if fid in UNUSED_IDS and not updates and it.tokens == int(f.get("saving_tokens") or 0) and \
                len(targets) < len(f.get("targets") or []):       # every other agent, and servers Claude Code's settings miss
            _narrow(it, f, targets, agent)
        if rule:
            it.kind, it.steps = "rule", ""    # the rule is the change itself: nothing for the user to do by hand
            if in_file.get(rule):
                if came_back(fid):
                    it.change = None
                elif not_followed(checked[rule], started):
                    it.kind, it.problem = "not-followed", ""
                    it.line = (f"{it.title}: the rule is in {in_file[rule]}, but the agent did not follow it in this "
                               f"chat ({_size(it.tokens, it.usd)})")
                    p.items.append(it)
                    continue
                else:
                    continue                  # already fixed (in a file the agent reads): not shown again
            else:
                add_everywhere(it, rule)
                if fid == "ignore-folders" and agent == "claude-code" and it.change:
                    block_reads(it, targets)
        elif updates:
            it.kind, path = "setting", project / SETTINGS
            before, prob = current(path)
            after, prob2 = (None, prob) if prob else _settings(before, updates)
            if prob2:
                it.problem = f"{SETTINGS.as_posix()} {prob2}" if not prob else prob
            elif after == before:
                if not came_back(fid):
                    continue
                it.change = None
            else:
                it.change = Change(path, before, after)
                texts[path] = after
            if fid == "unused-skills":
                it.steps = (f"SessionCost leaves these to you: {', '.join(rest)}.\n"
                            + skill_steps(rest, project, home)) if rest else ""
            else:
                it.steps = (f"Not in this project's .mcp.json, so SessionCost cannot switch these off: "
                            f"{', '.join(rest)}.\n" + fixmod.turn_off_steps(agent, rest)) if rest else ""
        elif not it.steps:
            continue
        if (it.kind in ("rule", "setting")) and not it.change and not it.problem:
            rec = came_back(fid)
            it.kind = "came-back"
            it.line = (f"{it.title}: it came back after the fix of {str(rec.get('at'))[:10]} "
                       f"({_size(it.tokens, it.usd)} in this chat)")
        else:
            size = _usd(it.usd) if fid in CHEAPER_MODEL else _size(it.tokens, it.usd)
            it.line = f"{it.title} ({size} wasted in this chat)"
        p.items.append(it)

    # rules the developer's own agent found in earlier chats: offered until they are in its files, in the project where
    # they were found (every project once found in two)
    have = " ".join(rules._plain(f.read_text(encoding="utf-8", errors="replace"))
                    for _, f in rules.files(agent, str(project), home))
    for x in learned():
        if (only is not None and x["id"] not in only) or rules._plain(x["rule"]) in have or not learned_here(x, project):
            continue
        it = Item(id=x["id"], title=x["what"], kind="rule", tokens=0,
                  why=f"Found by your agent in an earlier chat ({int(x.get('times') or 1)}x). SessionCost has no check "
                      "that measures it, so no tokens are counted for it.",
                  line=f"{x['what']} (found by your agent)")
        add_everywhere(it, x["rule"])
        p.items.append(it)

    lc = next((f for f in a.get("fixes") or [] if f.get("id") == "long-chat"), None)
    limit, busd = long_chat(), budget_usd()
    over_tok = p.context >= limit or (lc and limit <= LONG_CHAT)
    over_usd = busd is not None and p.usd >= busd
    if (only is None or "long-chat" in only) and (over_tok or over_usd):
        k = max(p.context, LONG_CHAT if lc else 0) // 1000
        if over_usd and not over_tok:
            why = f"This chat has reached ${p.usd:.2f} (your ${busd:.2f} budget; {k}k tokens in context): every message re-sends all of it."
            line = (f"This chat has reached ${p.usd:.2f} (your ${busd:.2f} budget; {k}k tokens): every message re-sends "
                    "all of it.")
        else:
            extra = f" (${p.usd:.2f}, past your ${busd:.2f} budget)" if over_usd else ""
            why = f"This chat is at {k}k tokens{extra}: every message re-sends all of it."
            line = f"This chat is at {k}k tokens{extra}: every message re-sends all of it."   # fixer._one_line asks
        ho = Item(id="long-chat", title="Start a fresh chat with a handover", kind="handover",
                  why=why, tokens=int(lc.get("saving_tokens") or 0) if lc else 0,
                  usd=float(lc.get("saving_usd") or 0.0) if lc else 0.0, line=line)
        p.items.append(ho)
    p.items.sort(key=lambda i: -i.tokens)
    for path, text in texts.items():
        raw = p.originals.get(str(path))
        old = raw.decode("utf-8-sig") if raw is not None and not problems.get(path) else None
        if text is not None and text != old:
            p.finals[str(path)] = text
    return p


def handover_unignored(project) -> bool:
    """A git project whose .gitignore does not list the handover file yet. SessionCost does not write that line
    itself: auto mode refused a program that edits .gitignore (owner, 2026-11-23); the agent adds it."""
    from .handover_archive import unignored
    project, lines = Path(project), []
    top = next((d for d in (project, *project.parents) if (d / ".git").exists()), None)     # a package in a monorepo too
    for d in (project, *project.parents) if top else ():
        text, _raw, prob = _read(d / ".gitignore")
        if prob:
            return False
        here = "" if d == project else project.relative_to(d).as_posix() + "/"
        for x in (text or "").splitlines():
            x = x.strip().removeprefix("**/")
            if "/" not in x:                   # a name alone counts in every folder below; a path from its own folder
                lines.append(x)
            elif x.lstrip("/").startswith(here):
                lines.append(x.lstrip("/")[len(here):])
        if d == top:
            break
    return bool(top) and unignored(lines)


def render(p: Plan, verify: list[str] | None = None, newest: bool = True) -> str:
    """newest: the chat is the project's newest (`fix` with no chat id); a named chat may be an older one."""
    out = []
    if verify:
        out += ["Earlier fixes in this project:"] + [f"  - {v}" for v in verify] + [""]
    if not p.items:
        out.append("SessionCost fix: no token waste to fix in " +
                   ("the newest chat of this project." if newest else f"\"{p.title[:60]}\"."))
        return "\n".join(out)
    out.append(f"SessionCost fix: {len(p.items)} thing{'s' if len(p.items) != 1 else ''} wasting tokens in "
               f"\"{p.title[:60]}\"{' (the newest chat of this project)' if newest else ''}, most tokens first:")
    if p.subscription:
        out.append("(Money: what these tokens would cost at API prices; your plan is not billed per token.)")
    for n, it in enumerate(p.items, 1):
        size = f"~{_usd(it.usd)} in this chat (money, not tokens)" if it.id in CHEAPER_MODEL else \
            f"{_size(it.tokens, it.usd)} in this chat" if it.tokens or not it.id.startswith("learned-") else \
            "found by your agent, not measured"
        out.append(f"\n{n}. [{it.id}] {it.title} · {size}")
        out.append(f"   {it.why}")
        bp = practices.get(it.id)
        if bp:
            out += [f"   Why it costs: {bp.why}", f"   Best practice: {bp.do}"]
        if it.problem:
            out.append(f"   Not changed: {it.problem}")
        elif it.kind == "came-back":
            out.append(f"   {it.line}. The fix is in place; nothing more to change.")
        elif it.kind == "not-followed":
            out.append(f"   {it.line}. Nothing to apply: remind the agent of the rule in the chat, or reword it more "
                       "plainly in that file.")
        elif it.kind == "handover":
            out.append(f"   The fix: your agent writes a handover in {HANDOVER_NAME} in this project (goal, what is "
                       "done, files changed, tests run, what is next) and you start a fresh chat."
                       + (" So it is not committed, your agent will add NEXT-SESSION*.md (the handover and its "
                          "archive) to .gitignore."
                          if handover_unignored(p.project) else ""))
        elif it.change:
            out.append("   The change:")
            for c in [it.change, *it.also]:    # the agent's own file first, then every other agent's file here
                out += ["     " + x for x in c.diff(p.project).rstrip("\n").splitlines()]
        if it.steps:
            out.append("   You do the rest yourself:" if it.change else
                       "   You do this one (SessionCost has no setting to change it):")
            out += ["     " + x for x in it.steps.splitlines()]
    can = [n for n, it in enumerate(p.items, 1) if it.can_apply]
    if can:
        whole = f" (the whole chat cost {_usd(p.usd)})" if p.usd > 0 else ""
        out.append(f"\nApplying {', '.join(map(str, can))} would have cut {_size(p.saving_tokens, p.saving_usd)} from this "
                   f"chat{whole}. A backup is kept: to put it back, say \"undo the fix\" (or type `sessioncost fix --undo`).")
    return "\n".join(out)
