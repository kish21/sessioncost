"""sessioncost setup: the /sessioncost and /liveguard skills put into every agent found on this computer, and
how each agent is found."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from . import __version__
from .hook_starter import NAME as STARTER
from .names import GUARD_CMD, OLD_GUARD_CMDS, agent_dir, claude_dir, our_hook, starter

SKILL = Path(__file__).parent / "skill" / "SKILL.md"
LIVE_SKILL = Path(__file__).parent / "skill" / f"{GUARD_CMD}.md"
SKILL_HOMES = [   # (agent, its folder, where its personal skills live inside it, its name for `guard setup`)
    ("Claude Code", ".claude", "skills", "claude"),
    ("Codex", ".codex", "skills", "codex"),
    ("Antigravity", ".gemini", "config/skills", "antigravity"),
    ("Cursor", ".cursor", "skills", "cursor"),
    ("Copilot", ".copilot", "skills", "copilot"),     # VS Code's Copilot Chat and Copilot CLI both read ~/.copilot/skills
]


def _vscode_copilot(home: Path) -> bool:
    return any(any((home / ext / "extensions").glob("github.copilot*")) for ext in (".vscode", ".vscode-insiders"))


def _folders(folder: str, home: Path) -> list[Path]:
    """Where this agent's skills go: its folder, moved or not. COPILOT_HOME is Copilot CLI's: VS Code's Copilot Chat
    still looks in ~/.copilot, so with both on this computer the skill goes in both."""
    also = [home / folder] if folder == ".copilot" and _vscode_copilot(home) else []
    return list(dict.fromkeys([agent_dir(folder, home), *also]))


def agent_installed(folder: str, home: Path) -> bool:
    """The agent is on this computer. Copilot Chat in VS Code makes no ~/.copilot folder of its own, so its extension
    counts too (owner 2026-11-02: a laptop with only VS Code and Copilot got nothing from setup)."""
    return agent_dir(folder, home).is_dir() or (folder == ".copilot" and _vscode_copilot(home))


def claude_plugin_installed(home: Path) -> bool:
    """True when Claude Code has the SessionCost plugin for every folder, which brings its own /sessioncost. A plugin
    installed for one folder only (scope "local" or "project": owner 2026-11-02, from Manage Plugins) or switched off
    in ~/.claude/settings.json leaves every other chat without it."""
    try:
        plugins = json.loads((claude_dir(home) / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    try:
        enabled = json.loads((claude_dir(home) / "settings.json").read_text(encoding="utf-8")).get("enabledPlugins") or {}
    except (OSError, ValueError, AttributeError):
        enabled = {}
    return any(k.startswith("sessioncost@") and enabled.get(k) is not False
               and any((e or {}).get("scope", "user") == "user" for e in (v if isinstance(v, list) else [v]))
               for k, v in (plugins.get("plugins") or {}).items())


def plugin_installed(folder: str, home: Path) -> bool:
    """True when this agent has the SessionCost plugin, which brings its own /sessioncost (2026-10-16: Cursor and Codex
    showed two /sessioncost, the plugin's and a copy setup had written)."""
    if folder == ".claude":
        return claude_plugin_installed(home)
    plugins = agent_dir(folder, home) / "plugins"
    if folder == ".codex":
        return (plugins / "cache").is_dir() and any((plugins / "cache").glob("*/sessioncost"))
    if folder == ".cursor":
        return plugins.is_dir() and any(p.is_dir() for p in plugins.glob("**/sessioncost"))
    return False


def _has_skill(home: Path, folder: str, sub: str) -> bool:
    """True when this agent already has a SessionCost skill (/sessioncost, /liveguard, or an older guard name)."""
    for p in [d / sub / name / "SKILL.md" for d in _folders(folder, home) for name in ("sessioncost", GUARD_CMD, *OLD_GUARD_CMDS)]:
        try:
            if f"name: {p.parent.name}" in p.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            pass
    return False


NOT_WRITTEN: dict[str, str] = {}      # agents whose skill files setup could not write in this run, and what it said


def setup(home: Path | None = None, only_existing: bool = False) -> list[tuple[str, Path | None]]:
    """Add the /sessioncost and /liveguard skills to every agent installed for this user (/liveguard runs that
    agent's `guard setup`). When only_existing is True, only refresh agents that already have a SessionCost skill.
    Returns (agent, the /sessioncost skill file written), with None for an agent whose SessionCost plugin already
    provides both. One file that cannot be written stops nothing else (NOT_WRITTEN names it)."""
    home = home or Path.home()
    NOT_WRITTEN.clear()
    # The skills name this exact Python, so they run even when no 'python' or 'sessioncost' is on the PATH.
    exe = Path(sys.executable).as_posix()
    run = " ".join(f'"{p}"' if " " in p else p for p in (exe, starter().as_posix()))
    fill = lambda f: f.read_text(encoding="utf-8").replace("{{RUN}}", run).replace("{{VERSION}}", __version__)
    text, live = fill(SKILL), fill(LIVE_SKILL)
    if " " in exe:
        text = text.replace("   If that fails because", "   In PowerShell, put `& ` in front of the quoted path. If that fails because")
        live = live.replace("     Add ` strict`", "     In PowerShell, put `& ` in front of the quoted path. Add ` strict`")
    done = []
    for agent, folder, sub, guard_name in SKILL_HOMES:
        if not agent_installed(folder, home):
            continue
        if only_existing and not _has_skill(home, folder, sub):
            continue
        skills = {"sessioncost": text}
        if guard_name:
            skills[GUARD_CMD] = live.replace("{{AGENT}}", agent).replace("{{SETUP}}", guard_name)
        places, plugin = [d / sub for d in _folders(folder, home)], plugin_installed(folder, home)
        # an earlier name of the guard command (/livesession until 2026-11-09): the copy an earlier setup wrote goes.
        # With the plugin, ours go too and none is added: two /sessioncost in one agent confuse people
        for old in [d / name / "SKILL.md" for d in places for name in (*OLD_GUARD_CMDS, *(skills if plugin else ()))]:
            try:
                if old.is_file() and f"name: {old.parent.name}" in old.read_text(encoding="utf-8", errors="replace"):
                    old.unlink()
                    if not any(old.parent.iterdir()):
                        old.parent.rmdir()
            except OSError as e:
                NOT_WRITTEN[agent] = f"an old copy, {old}, cannot be removed ({type(e).__name__}). {_READ_ONLY}"
        if plugin:
            done.append((agent, None))
            continue
        for d in places:
            for name, body in skills.items():
                dest = d / name / "SKILL.md"
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(body, encoding="utf-8")
                except OSError as e:
                    NOT_WRITTEN[agent] = f"/{name} NOT added. {dest} cannot be written ({type(e).__name__}). {_READ_ONLY}"
        done.append((agent, places[0] / "sessioncost" / "SKILL.md"))
    return done


def plugin_cleanup(home: Path | None = None) -> list[str]:
    """Claude Code with the SessionCost plugin: take out what an earlier setup wrote (its hooks in settings.json, its
    /sessioncost and /liveguard copies), so a plugin installed after setup leaves no second copy (owner, 2026-12-21).
    Runs at each Claude Code chat start; cheap when there is nothing to do."""
    home = home or Path.home()
    if not claude_plugin_installed(home):
        return []
    out = []
    skills = claude_dir(home) / "skills"
    for name in ("sessioncost", GUARD_CMD, *OLD_GUARD_CMDS):
        p = skills / name / "SKILL.md"
        try:
            if f"name: {name}" not in p.read_text(encoding="utf-8", errors="replace"):
                continue
            p.unlink()
            if not any(p.parent.iterdir()):
                p.parent.rmdir()
            out.append(f"/{name} copy")
        except OSError:
            pass
    if _has_hooks("claude", home):
        from . import guard_setup
        guard_setup.setup("claude")              # with the plugin in, it only takes its own hooks out
        if "claude" not in guard_setup.FAILED:
            out.append("settings.json hooks")
    return out


def _trust_hint(name: str) -> str:
    """Codex: when setup really changed its hooks, how to trust them (it skips them silently until then)."""
    from .guard_setup import CHANGED, CODEX_TRUST
    return f". {CODEX_TRUST}" if name == "codex" and "codex" in CHANGED else ""


_READ_ONLY = "Is it read-only? Change that, then run `sessioncost setup` again."


def _unfinished() -> list[str]:
    """The agents for which this run could not write something, by name."""
    from .guard_setup import FAILED
    return [a for a, _, _, g in SKILL_HOMES if a in NOT_WRITTEN or g in FAILED]


def cmd_setup(offline: bool = False, refresh_only: bool = False) -> int:
    from .guard_setup import CHANGED, FAILED
    CHANGED.clear()                         # "trust them" only for what this run changed
    FAILED.clear()
    if refresh_only:
        from . import guard
        done = setup(only_existing=True)
        for agent, dest in done:
            if agent in NOT_WRITTEN:
                print(f"{agent:12} {NOT_WRITTEN[agent]}")
            elif not dest:
                print(f"{agent:12} /sessioncost comes from the SessionCost plugin; removed duplicate copy")
            else:
                print(f"{agent:12} /sessioncost and /{GUARD_CMD} refreshed to {__version__} ({dest.parent.parent})")
        refreshed = guard.refresh()
        for name in refreshed:
            print(f"{name.capitalize():12} live guard hooks brought up to date" + _trust_hint(name))
        for name, said in FAILED.items():
            print(f"{name.capitalize():12} {said}")
        if bad := _unfinished():
            print(f"Not finished for {', '.join(bad)}: see above.")
            return 1
        if not done and not refreshed:
            print("No existing SessionCost agent skills or hooks to refresh.")
        return 0
    done = setup()
    if not done:
        print("No Claude Code, Codex, Antigravity, Cursor or GitHub Copilot found for this user; nothing to set up. "
              "Install your agent, then run setup again.")
        return 1
    for agent, dest in done:
        if agent in NOT_WRITTEN:
            print(f"{agent:12} {NOT_WRITTEN[agent]}")
        elif not dest:
            print(f"{agent:12} /sessioncost comes from the SessionCost plugin; nothing added")
        else:
            print(f"{agent:12} /sessioncost and /{GUARD_CMD} added ({dest.parent.parent})")
    # The guard goes into every agent now, not at its first /liveguard: the switch is one for all agents, so turning
    # it on in one guards them all (owner 2026-11-02). Off, the hooks only look at the switch and let each step pass.
    from . import guard
    names = {a: g for a, _, _, g in SKILL_HOMES}
    # an agent's plugin brings the commands; only Claude Code's brings the guard's hooks too
    ready = [(a, names[a]) for a, dest in done if dest or a != "Claude Code"]
    from .guard_store import _read, guard_on, home as guard_home
    on = guard_on(_read(guard_home() / "config.json", {}))              # setup never changes the user's own switch
    how = f"on in every chat; /{GUARD_CMD} off turns it off" if on else f"now off, as you set it; /{GUARD_CMD} turns it on"
    for agent, name in ready:
        said = guard.setup(name)
        if name in FAILED:
            print(f"{agent:12} {said}")
            continue
        print(f"{agent:12} live guard ready ({how})" + _trust_hint(name))
    for name in guard.refresh():            # hooks an older version wrote get this version's commands
        if name not in {n for _, n in ready}:
            print(f"{name.capitalize():12} live guard hooks brought up to date" + _trust_hint(name))
    if offline:
        guard.command("offline-on", "")
        print("Offline mode on: zero outbound network calls (package release lookups, price updates and self-updates disabled).")
    from .guard_compat import compat_warnings
    for warn in compat_warnings():
        print(f"Note: {warn}")
    if bad := _unfinished():
        off = [a for a, _, _, g in SKILL_HOMES if g in FAILED]
        print(f"\nSetup is NOT finished for {', '.join(bad)}: see the lines above. " +
              (f"The live guard does not check anything new in {', '.join(off)} until that is put right. " if off else "") +
              "What is not named there is done; restart those agents if they are open.")
        return 1
    print("\nRestart the agent if it is open, then type /sessioncost in a chat. " + (
        f'The live guard is already on: to turn it off, say "turn the guard off" (or type /{GUARD_CMD} off).' if on else
        f'The live guard is off, as you set it: to turn it on, say "turn the guard on" (or type /{GUARD_CMD}).'))
    return 0


def fix_hooks(home: Path | None = None) -> list[str]:
    """`fix auto on` needs the hooks `sessioncost setup` puts into each agent (they read the switch); the guard itself
    stays as it was. Adds them where they are missing."""
    from . import guard
    from .guard_setup import FAILED
    from .guard_store import _read, guard_on
    home = home or Path.home()
    out = []
    for agent, folder, _, name in SKILL_HOMES:
        if not agent_installed(folder, home):
            continue
        if name == "claude" and claude_plugin_installed(home):
            out.append(f"{agent:12} the SessionCost plugin brings the hooks (update it if it is older than this copy)")
            continue
        if _has_hooks(name) and not dead_hook_paths(_hook_text(name)):
            out.append(f"{agent:12} hooks in place")
            continue
        said = guard.setup(name)
        if name in FAILED:
            out.append(f"{agent:12} {said}")
            continue
        state = ("the guard is on too: to stop it, say \"turn the guard off\"" if guard_on(_read(guard.home() / "config.json", {}))
                 else "the guard stays off unless you turn it on")
        from .guard_setup import CODEX_TRUST
        trust = f"; then trust them, or no tip can show. {CODEX_TRUST}" if name == "codex" else ""
        out.append(f"{agent:12} hooks added ({state}); restart {agent}{trust}")
    return out


_SKILL_VER_RE = re.compile(r"\(SessionCost ([^)]+)\)")


def _skill_version(path: Path, name: str) -> str | None:
    """Version from a SessionCost SKILL.md, '' if it exists without a version tag, or None if missing."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if f"name: {name}" not in text:
        return None
    m = _SKILL_VER_RE.search(text)
    return m.group(1).strip() if m else ""


def _hook_texts(agent_key: str, home: Path | None = None) -> list[str]:
    from . import guard_setup

    def text(f: Path) -> str:
        try:
            return f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    return [text(f) for f in guard_setup._hooks_files(agent_key, home)]


def _hook_text(agent_key: str, home: Path | None = None) -> str:
    """The agent's hooks file; of two (Copilot), the one with a dead hook, if any."""
    texts = _hook_texts(agent_key, home)
    return next((t for t in texts if dead_hook_paths(t)), texts[0])


def _has_hooks(agent_key: str, home: Path | None = None) -> bool:
    """True when every hooks file of this agent holds SessionCost guard hooks."""
    return all(our_hook(t) for t in _hook_texts(agent_key, home))


# `<python> -S <guard script> hook ...`, each path quoted or not, PowerShell's `& ` before it or not
_HOOK_RUN_RE = re.compile(r'(?:"([^"]+)"|([^\s"&]+))\s+(?:-E\s+)?-S\s+(?:"([^"]+)"|(\S+))\s+hook\b')


def _strings(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    items = list(node.values()) if isinstance(node, dict) else node if isinstance(node, list) else []
    return [s for x in items for s in _strings(x)]


def dead_hook_paths(text: str) -> list[str]:
    """The Python or guard script SessionCost's hook commands in one hooks file start, when it is gone (the Python it
    was installed with was removed): every guarded step then fails, and most agents say nothing about it."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    gone: list[str] = []
    for cmd in _strings(data):
        if not our_hook(cmd):
            continue
        for m in _HOOK_RUN_RE.finditer(cmd):
            for p in (m.group(1) or m.group(2), m.group(3) or m.group(4)):
                if p and os.path.basename(p) == STARTER and os.path.lexists(p):
                    p = os.path.join(os.path.dirname(p), "hook.py")       # the starter stays when the package is removed
                # lexists: Windows Store Python's app links cannot be opened for stat but are there
                if p and p not in gone and not os.path.lexists(p):
                    gone.append(p)
    return gone


def dead_hook_warnings(home: Path | None = None) -> list[str]:
    """One line per agent whose guard hooks start a program that is gone (shown by setup, status, guard and MCP)."""
    h = home or Path.home()
    out = []
    for agent, folder, _, guard_name in SKILL_HOMES:
        if not guard_name or not agent_installed(folder, h):
            continue
        gone = dead_hook_paths(_hook_text(guard_name, home))
        if gone:
            out.append(f"{agent}: the guard's hooks start {gone[0]}, which is no longer there, so the guard and token "
                       "tips do not run there. Run `sessioncost setup` to point them at this copy.")
    return out


def setup_status(home: Path | None = None) -> dict:
    """Report which detected agents are missing SessionCost skills/hooks or have outdated skill versions."""
    h = home or Path.home()
    detected: list[str] = []
    missing: list[str] = []
    outdated: list[str] = []
    broken: list[str] = []  # hooks there, but the Python they start is gone
    skipped: list[str] = []  # hooks there, but the agent does not run them (Codex: not trusted)
    for agent, folder, sub, guard_name in SKILL_HOMES:
        if not agent_installed(folder, h):
            continue
        detected.append(agent)
        has_plugin = plugin_installed(folder, h)
        skills_missing = False
        skills_outdated = False
        if not has_plugin:
            skill_names = ("sessioncost", GUARD_CMD) if guard_name else ("sessioncost",)
            for d, name in [(d, name) for d in _folders(folder, h) for name in skill_names]:
                ver = _skill_version(d / sub / name / "SKILL.md", name)
                if ver is None:
                    skills_missing = True
                elif ver != __version__:
                    skills_outdated = True
        hooks_missing = hooks_dead = False
        if guard_name and not (guard_name == "claude" and claude_plugin_installed(h)):
            hooks_missing = not _has_hooks(guard_name, home)
            hooks_dead = not hooks_missing and bool(dead_hook_paths(_hook_text(guard_name, home)))
        if skills_missing or hooks_missing:
            missing.append(agent)
        elif hooks_dead:
            broken.append(agent)
        elif skills_outdated:
            outdated.append(agent)
        if guard_name == "codex" and not hooks_missing and not hooks_dead:
            from .hook_seen import codex_skipped
            if codex_skipped(home):
                skipped.append(agent)
    return {"ok": not missing and not outdated and not broken and not skipped, "detected": detected,
            "missing": missing, "outdated": outdated, "broken": broken, "skipped": skipped}
