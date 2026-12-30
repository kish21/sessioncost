"""`sessioncost fix rules` ("add all the rules" in the chat): every recommended rule this project's agent files do not
have yet, added in one go, with the same backup and undo as `sessioncost fix`. For a user who does not want to pick."""
from __future__ import annotations

import argparse
import os

from . import rules
from .fixer_plan import AGENT_FILES, Change, Item, Plan, _read, add_rule, rules_file
from .fixer_store import _load, _tok, fixes_file, project_path

AGENTS = ("claude-code", "codex", "cursor", "antigravity", "copilot", "copilot-vscode")


def plan_rules(agent: str, project, only: set[str] | None = None, home=None) -> Plan:
    """One item per rule that is missing, with the change in each agent file (nothing is written)."""
    project = project_path(project)
    p = Plan(project=project, agent=agent, chat="", title="", calls=0, context=0)
    main = rules_file(agent, project)
    texts: dict = {}
    for path in [main, *(project / n for n in AGENT_FILES if project / n != main and (project / n).is_file())]:
        text, raw, problem = _read(path)
        p.originals[str(path)] = raw
        if problem and path != main:
            continue                          # another agent's file that cannot be read: left as it is
        texts[path] = (text, problem)
    for r in rules.check(agent, str(project), home)["rules"]:
        fid = r["ids"][0]
        if r["in_file"] or (only is not None and not only & set(r["ids"])):
            continue
        it = Item(id=fid, title=r["text"], why="", tokens=0, kind="rule", problem=texts[main][1])
        for path, (before, problem) in list(texts.items()):
            if problem or rules._plain(r["text"]) in rules._plain(before or ""):
                continue
            change = Change(path, before, add_rule(before, r["text"], path))
            texts[path] = (change.after, "")
            p.finals[str(path)] = change.after
            if path == main:
                it.change = change
            else:
                it.also.append(change)
        p.items.append(it)
    return p


def render(p: Plan) -> str:
    where = rules_file(p.agent, p.project).relative_to(p.project).as_posix()
    if not p.items:
        return f"SessionCost rules: nothing to add; {where} or your personal file already has them."
    seen = list((_load(fixes_file(p.project), {}).get("seen") or {}).values())
    size = sum(len(i.title) + 3 for i in p.items) // 4
    n = len(p.items)
    out = [f"SessionCost rules: {n} rule{'' if n == 1 else 's'} to add to {where}. Your agent reads them in every "
           f"chat (~{_tok(size)} tokens with each call):"]
    ids_of = {text: ids for text, ids, _ in rules.RULES}
    for k, it in enumerate(p.items, 1):
        hit = sum(any((s.get("waste") or {}).get(x) for x in ids_of.get(it.title, [it.id])) for s in seen)
        need = f"would have helped in {hit} of your last {len(seen)} chats here" if hit else "prevents waste not seen here yet"
        out.append(f"{k}. [{it.id}] {it.title} ({need})")
    others = sorted({c.path.relative_to(p.project).as_posix() for i in p.items for c in i.also})
    if others:
        out.append(f"Also added to: {', '.join(others)}")
    return "\n".join(out)


def main(argv: list[str], newest_agent) -> int:
    from . import fixer
    ap = argparse.ArgumentParser(prog="sessioncost fix rules",
                                 description="Add every recommended rule your agent's file does not have yet (backup "
                                             "kept; `sessioncost fix --undo` puts it back).")
    ap.add_argument("--project", help="project folder (default: the current folder)")
    ap.add_argument("--agent", help=f"{', '.join(AGENTS)} (default: the agent of this project's newest chat)")
    ap.add_argument("--only", help="only these rules (their ids, comma-separated)")
    ap.add_argument("--trim", action="store_true", help="the other way: take out SessionCost's rules that are there twice")
    ap.add_argument("--preview", action="store_true", help="show the rules only")
    ap.add_argument("-y", "--yes", action="store_true", help="add without asking (for your agent, after you said yes)")
    args = ap.parse_args(argv)
    project = project_path(args.project or os.getcwd())
    if args.trim:
        from . import fixer_trim
        return fixer_trim.run(project, args.preview, args.yes)
    agent = args.agent or newest_agent(project) or "claude-code"
    agent = "claude-code" if agent == "claude" else agent
    if agent not in AGENTS:
        print(f"sessioncost fix rules: --agent is one of {', '.join(AGENTS)}.")
        return 2
    p = plan_rules(agent, project, {x.strip() for x in args.only.split(",") if x.strip()} if args.only else None)
    print(render(p))
    if not p.items or args.preview:
        return 0
    if not args.yes:
        try:
            yes = input("\nAdd these? [y/N] ").strip().lower() in ("y", "yes")
        except (KeyboardInterrupt, EOFError):
            yes = False
        if not yes:
            print("Nothing added. (An agent runs this with -y, and only after you said yes in the chat.)")
            return 0
    code, msg = fixer.apply(p)
    print("\n" + msg)
    return code
