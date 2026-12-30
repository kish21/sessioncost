"""`sessioncost fix rules --trim` ("clean up my rules"): takes out SessionCost's own rule lines that say nothing new, with
the same backup and undo as `sessioncost fix`.

Only a line SessionCost wrote, word for word, under its own heading, and only when the same line stands elsewhere: in the
same file, or in your personal file (the last one not in a git project, where others do not have your personal file).
A rule that found no waste lately is kept: that is what a rule that works looks like. Your own lines are never touched."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import rules
from .fixer_plan import AGENT_FILES, Plan, _read
from .fixer_store import HEAD, _tok, learned, project_path

BIG_SECTION = 600            # tokens (proposed): from here on the section is worth reading through once
PERSONAL = {"CLAUDE.md": "claude-code", "GEMINI.md": "antigravity"}   # AGENTS.md is read by agents without yours


@dataclass
class Trim:
    path: Path
    name: str
    gone: list[tuple[str, str]] = field(default_factory=list)      # (rule, where it also stands)
    shared: list[str] = field(default_factory=list)                # also in your personal file, kept for the others
    left: int = 0                                                  # tokens of the section afterwards


def _section(lines: list[str]) -> tuple[int, int]:
    """(first line after SessionCost's heading, end); (0, 0) when the file has none."""
    at = next((i for i, x in enumerate(lines) if x.strip() == HEAD), None)
    if at is None:
        return 0, 0
    return at + 1, next((j for j in range(at + 1, len(lines)) if lines[j].startswith("#")), len(lines))


def _ours() -> set[str]:
    return {rules._plain(t) for t, _, _ in rules.RULES} | {rules._plain(x["rule"]) for x in learned()}


def _personal(name: str, project: Path, home) -> tuple[str, set[str]]:
    for shown, path in rules.files(PERSONAL[name], str(project), home) if name in PERSONAL else []:
        if shown.startswith("~/"):
            return shown.split(" (")[0], {rules._plain(x) for x in (_read(path)[0] or "").splitlines()}
    return "", set()


def section_tokens(project) -> dict[str, int]:
    """Tokens of SessionCost's section in each agent file of the project that has one."""
    out = {}
    for name in AGENT_FILES:
        lines = (_read(Path(project) / name)[0] or "").splitlines(keepends=True)
        start, end = _section(lines)
        if start:
            out[name] = round(len("".join(lines[start - 1:end])) / 4)
    return out


def plan_trim(project, home=None) -> tuple[Plan, list[Trim]]:
    """What goes, per file (nothing is written)."""
    project = project_path(project)
    p, out, ours = Plan(project=project, agent="", chat="", title="", calls=0, context=0), [], _ours()
    in_git = any((d / ".git").exists() for d in (project, *project.parents))     # a package in a monorepo too
    for name in AGENT_FILES:
        path = project / name
        text, raw, problem = _read(path)
        if problem or not text:
            continue
        lines = text.splitlines(keepends=True)
        start, end = _section(lines)
        if not start:
            continue
        shown, mine = _personal(name, project, home)
        seen = {rules._plain(x) for i, x in enumerate(lines) if not start <= i < end}
        t, drop = Trim(path, name), set()
        for i in range(start, end):
            plain = rules._plain(lines[i])
            more = i + 1 < end and lines[i + 1][:1] in (" ", "\t") and lines[i + 1].strip()
            if not lines[i].startswith("- ") or plain not in ours or more:
                continue                      # not a line SessionCost wrote, or you added to it
            if plain in seen:
                t.gone.append((lines[i][2:].strip(), "it is in this file twice"))
                drop.add(i)
            elif plain in mine and in_git:
                t.shared.append(lines[i][2:].strip())
            elif plain in mine:
                t.gone.append((lines[i][2:].strip(), f"it is in {shown} too"))
                drop.add(i)
            seen.add(plain)
        if drop and not any(x.strip() for i, x in enumerate(lines) if start <= i < end and i not in drop):
            drop |= set(range(start - 1, end))        # nothing left under the heading: the heading goes too
        kept = "".join(x for i, x in enumerate(lines) if i not in drop)
        t.left = round(len("".join(x for i, x in enumerate(lines) if start - 1 <= i < end and i not in drop)) / 4)
        if drop:
            p.originals[str(path)], p.finals[str(path)] = raw, kept
        out.append(t)
    return p, out


def render(trims: list[Trim]) -> str:
    gone = [(t, r, why) for t in trims for r, why in t.gone]
    if gone:
        n = len(gone)
        size = sum(len(r) + 3 for _, r, _ in gone) // 4
        out = [f"SessionCost rules: {n} line{'' if n == 1 else 's'} can go (~{_tok(size)} tokens less with each call):"]
        out += [f"  - {t.name}: {r} ({why})" for t, r, why in gone]
    else:
        out = ["SessionCost rules: nothing to clean up; no rule of SessionCost's stands there twice."]
    for t in trims:
        if t.shared:
            n = len(t.shared)
            out.append(f"{t.name}: {n} rule{' is' if n == 1 else 's are'} in your personal file too. Kept, because others "
                       "who work on this project do not have that file.")
        if t.left > BIG_SECTION:
            out.append(f"{t.name}: SessionCost's section is ~{_tok(t.left)} tokens, sent with every call. Ask your agent: "
                       f"\"Suggest which lines under '{HEAD.lstrip('# ')}' to merge or drop, and wait for my yes.\"")
    return "\n".join(out)


def run(project, preview: bool, yes: bool) -> int:
    from . import fixer
    p, trims = plan_trim(project)
    print(render(trims))
    if not p.finals or preview:
        return 0
    if not yes:
        try:
            yes = input("\nTake these out? [y/N] ").strip().lower() in ("y", "yes")
        except (KeyboardInterrupt, EOFError):
            yes = False
        if not yes:
            print("Nothing changed. (An agent runs this with -y, and only after you said yes in the chat.)")
            return 0
    _, problem = fixer.write_changes(p, ["trim-rules"])
    if problem:
        print("\n" + problem)
        return 1
    print("\nDone. To put them back, say \"undo the fix\" (or type `sessioncost fix --undo`).")
    return 0
