"""Turning the guard on and off, and putting its hooks into Claude Code, Codex, Cursor, Antigravity and Copilot."""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path

from .guard_agents import COPILOT_EVENTS, CURSOR_GATES
from .guard_cursor import AFTER, BEFORE
from .guard_auto import reports_on
from .guard_store import _read, _write, drop_state, guard_on, home, offline_on, project_allow_path
from .names import GUARD_CMD, agent_dir, claude_dir, our_hook, without_ours

# ---- turning it on and off ----
SETTINGS = {"fail-closed": ("fail_closed", "If the guard itself breaks, every step is blocked until it is fixed.",
                            "If the guard itself breaks, never-list steps are still blocked and the rest pass."),
            "allow-list": ("allow_list", "Every step that changes something (a command that is not look-only, an edit, a "
                           "write, the web, an MCP tool) asks you unless the project's .sessioncost-allow lists it "
                           "(a line like `step  pytest *`); reads and searches pass. What you allow is remembered for "
                           "that exact step in this chat.",
                           "Only risky steps ask you."),
            # on by default (owner 2026-11-19): config.json has "fresh_check": false only when you switch it off
            "fresh-releases": ("fresh_check", "Installing a package version released in the last few days pauses first. "
                               "To check, the guard sends public package names to their registry (pypi.org, "
                               "registry.npmjs.org), nothing else. Private registries and scoped npm packages are skipped.",
                               "Package versions are not looked up: nothing is sent anywhere."),
            "offline": ("offline", "Strict offline mode: zero outbound network calls (package release lookups, price "
                        "updates and self-updates are disabled).",
                        "Strict offline mode off. (Set SESSIONCOST_OFFLINE=1 to enforce offline mode via environment variable.)")}
from .guard_allowfile import NO_PROJECT_ALLOW  # noqa: E402 (never allowed by a project rule: keys stay out of the chat)
def command(arg: str, cwd: str, strict: bool = False, rule: tuple[str, str] | None = None) -> str:
    cfg = home() / "config.json"
    keep = {k: v for k, v in _read(cfg, {}).items() if k in ("auto", "fix_auto", "long_chat", "long_chat_hint", "help_shown", "fresh_chat", "budget_usd",
                                                                  "fresh_check", "fresh_days", "offline", "fail_closed", "allow_list")}   # your choices stay; strict ends
    if arg == "allow" and rule:
        from .risks import NEVER, SEVERITY
        mark, pat = rule[0].strip(), rule[1].strip()
        if (mark not in SEVERITY and mark != "step") or mark in NEVER or mark in NO_PROJECT_ALLOW or not pat:
            return (f"SessionCost guard: cannot allow '{mark}' for a project (never-list marks, secrets and unknown "
                    "marks cannot be added).")
        p = project_allow_path(cwd)
        data = _read(p, {"project": cwd, "rules": []})
        rules = [r for r in (data.get("rules") or []) if isinstance(r, list) and len(r) == 2]
        if [mark, pat] not in rules:
            rules.append([mark, pat])
        _write(p, {**data, "project": cwd, "rules": rules})    # keeps the allow file's approval
        return f"SessionCost guard: allowed for this project: {mark}  {pat} (saved in {p})."
    if arg == "allow-trust-file":
        from .guard_allowfile import approve
        return approve(cwd)
    if arg == "allow-list-rules":
        from .guard_allowfile import note
        from .risks import read_allow
        rules, unapproved = read_allow(cwd), note(cwd).strip()
        if not rules:
            return "SessionCost guard: no project allow rules set here." + (f" {unapproved}" if unapproved else "")
        return ("SessionCost guard allow rules for this project:\n" + "\n".join(f"  {m}  {pt}" for m, pt in rules)
                + (f"\n{unapproved}" if unapproved else ""))
    if arg == "allow-clear":
        p = project_allow_path(cwd)
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass
        return "SessionCost guard: cleared saved allow rules for this project."
    if arg in ("on", "start"):                # one switch: every chat, open ones from their next step, until off
        have = _read(cfg, {})
        strict = strict or bool(guard_on(have) and have.get("strict"))     # turning it on again never lowers strict
        _write(cfg, {**have, "on": True, "strict": strict})
        return (f"SessionCost guard: on{' (strict)' if strict else ''} for every chat, this one included, until you say "
                f'"turn the guard off" (or type /{GUARD_CMD} off; in a terminal `sessioncost guard off`). Every agent '
                "`sessioncost setup` gave the guard.")
    if arg == "off":
        strict = bool(_read(cfg, {}).get("strict"))
        _write(cfg, {**keep, "on": False})
        for p in home().glob("*.state.json"):
            drop_state(p)
        return (f'SessionCost guard: off for every chat.{" Strict mode ended too." if strict else ""} To turn it on again, say "turn the guard on" (or type '
                f"/{GUARD_CMD}). The logs stay in " + str(home()))
    if arg.rsplit("-", 1)[0] in SETTINGS and arg.endswith(("-on", "-off")):
        name, on = arg.rsplit("-", 1)[0], arg.endswith("-on")
        _write(cfg, {**_read(cfg, {}), SETTINGS[name][0]: on})
        return f"SessionCost guard: {name} {'on' if on else 'off'}. {SETTINGS[name][1 if on else 2]}"
    if arg in ("auto-on", "auto-off"):        # auto: the guard on for every chat, and a report after each answer
        on = arg == "auto-on"
        have = _read(cfg, {})
        _write(cfg, {**have, "on": True if on else guard_on(have), "auto": on, "strict": strict or have.get("strict", False)})
        return ("SessionCost auto: on. Every new chat is guarded, and its report is built after each answer in "
                f"{Path.home() / '.sessioncost' / 'reports'} (nothing to type). `sessioncost guard auto off` stops the reports."
                if on else "SessionCost auto: off. No more reports after each answer; the guard stays as it was "
                "(`sessioncost guard off` turns it off).")
    if arg in ("reports-on", "reports-off"):  # `sessioncost auto on|off`: only the reports, the guard as it was (#14)
        on = arg == "reports-on"
        _write(cfg, {**_read(cfg, {}), "auto": on})
        return (f"SessionCost auto: on. Each chat's report is rebuilt after each answer in {Path.home() / '.sessioncost' / 'reports'} "
                "(at most once a minute; press F5 on the open report). `sessioncost auto off` stops it." if on else
                "SessionCost auto: off. Reports are built only when you run /sessioncost. `sessioncost auto on` starts it again.")
    c = _read(cfg, {})
    live = len(list(home().glob("*.state.json"))) if home().exists() else 0
    off = offline_on(c)
    active_settings = [n for n, (k, *_) in SETTINGS.items()
                       if (off if k == "offline" else (False if k == "fresh_check" and off else c.get(k, k == "fresh_check")))]
    extra = "".join(f", {n}" for n in active_settings) + (", reports after each answer" if reports_on() else "")
    return f"SessionCost guard: {'on for every chat' if guard_on(c) else 'off'}{extra}; {live} chat(s) guarded now. Logs: {home()}"



# ---- putting the guard into Claude Code, Codex, Cursor, Antigravity and Copilot CLI ----
# Claude Code: the plugin brings the hooks; without it (npm or Python install) `guard setup claude` writes them into
# ~/.claude/settings.json, so every way of installing gives both /sessioncost and /liveguard.
def _path_arg(p: str) -> str:
    """A path for a hook command, quoted only when it must be: Antigravity hands the command to cmd.exe with every `"`
    escaped as `\\"`, which cmd cannot read. A Windows path with spaces gets its short (8.3) form when there is one."""
    if not re.search(r'[\s"&()^|<>]', p):
        return p
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(32768)
            if ctypes.windll.kernel32.GetShortPathNameW(p, buf, len(buf)) and not re.search(r'[\s"&()^|<>]', buf.value):
                return buf.value
        except (OSError, AttributeError):
            pass
    return f'"{p}"'


def _quiet_python() -> Path:
    """python.exe flashes a console window on Windows at every hook; pythonw.exe opens none and still reads and answers
    through the pipes (Claude Code's bash and Antigravity's cmd.exe both, checked 2026-11-10)."""
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")
    return quiet if os.name == "nt" and exe.name.lower() == "python.exe" and quiet.is_file() else exe


def _guard_script() -> Path:
    root = Path(__file__).resolve().parent.parent
    g = root / "guard.py"
    # From the repo or a plugin: its own guard.py; installed as a package: the package's hook.py, which puts the
    # package on the path itself.
    return g if g.is_file() else Path(__file__).resolve().parent / "hook.py"


def _hook_script() -> Path:
    """What the agents' hooks start: installed as a package, a starter that outlives `pip uninstall` (hook_starter.py)."""
    from .hook_starter import starter
    script = _guard_script()
    return starter(script) if script.name == "hook.py" else script


def _launch_bash(event: str, agent: str) -> str:
    return f'"{_quiet_python().as_posix()}" -E -S "{_hook_script().as_posix()}" hook {event} {agent}'


def _launch(event: str, agent: str, heard: bool = True) -> str:
    # -S always: the guard needs only Python's own library, and add-ons that load at every Python start are skipped
    # (2 s per step seen 2026-11-14; 1.4 s per check, twice a step, 2026-11-22). -E: a PYTHONPATH, from a project's
    # settings or the user's own, cannot put another json.py in front of Python's (review 2026-12-29).
    if agent == "claude":       # Claude Code runs hooks in bash, also on Windows: forward slashes, always quoted
        return _launch_bash(event, "claude")
    run = "-E -S " + _path_arg(str(_hook_script()))
    # every agent: python.exe flashes a console window at each step (Copilot's VS Code panel, owner 2026-11-12);
    # bash, cmd.exe and PowerShell (`& exe`) all pass pythonw.exe's input and answer on (checked 2026-11-13)
    quiet = _quiet_python()
    exe = str(quiet) if quiet.name.lower() == "pythonw.exe" else sys.executable
    if agent == "cursor" and heard:
        # except Cursor: it gets nothing pythonw.exe prints (its hooks log said "produced no output" for every tip
        # and notice), and python.exe flashes no window there in a chat; only at sessionEnd, while Cursor closes, it
        # flashed, and that answer is never read: there pythonw.exe stays (heard=False) (owner, 2026-12-21)
        loud = Path(sys.executable).with_name("python.exe")
        exe = str(loud) if os.name == "nt" and loud.is_file() else sys.executable
    return f'{_path_arg(exe)} {run} hook {event} {agent}'


def _backup(p: Path) -> None:
    """Keep the user's file as it was before the first setup: a later setup (/liveguard runs it again) keeps that copy."""
    old = p.with_name(p.name + ".before-sessioncost")
    if p.exists() and not old.exists():
        old.write_bytes(p.read_bytes())


# Codex skips a new or changed hook, without a word, until the user trusts it; the app has no /hooks command
CODEX_TRUST = ("Codex runs them only after you trust them: in the Codex app open Settings > Hooks (or Review hooks) "
               "and click Trust; in Codex in a terminal, type /hooks")
class Unreadable(Exception):
    """A settings file that is there but cannot be read as JSON."""


def _user_file(p: Path, named: bool = False) -> dict:
    """The user's own settings or hooks file. One that is there and cannot be read is never taken for an empty one:
    setup used to write over it, and the user's settings were gone (outside review 2026-12-25, #55 item 57)."""
    try:
        text = p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise Unreadable(type(e).__name__) from e
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError as e:
        raise Unreadable(str(e)) from e
    hooks = data.get("hooks", {}) if isinstance(data, dict) else None
    if not isinstance(hooks, dict) or (not named and any(not isinstance(v, list) for v in hooks.values())):
        raise Unreadable("not the form a hooks file has")
    return data


def _save(p: Path, data: dict) -> None:
    """Into the file itself when the path is a link to it (dotfiles kept in another folder)."""
    _write(p.resolve() if p.is_symlink() else p, data)


FAILED: dict[str, str] = {}      # agents whose file setup left alone in this run, and what it said
CHANGED: set[str] = set()   # agents whose hooks file setup really changed in this run (Codex then asks for trust)


def setup(agent: str) -> str:
    """Add the guard's hooks to the agent's hooks file, keeping every other hook (a backup is kept). A file that cannot
    be read is left as it is."""
    FAILED.pop(agent, None)
    try:
        return _setup(agent)
    except Unreadable as e:
        FAILED[agent] = (f"SessionCost guard: NOT added. {_hooks_file(agent)} cannot be read ({e}), so it was left as it is. "
                         f"Correct the file, then run `sessioncost setup` again.")
        return FAILED[agent]
    except OSError as e:
        FAILED[agent] = (f"SessionCost guard: NOT added. {_hooks_file(agent)} cannot be written ({type(e).__name__}), so it was left as it is. "
                         f"Is it read-only? Change that, then run `sessioncost setup` again.")
        return FAILED[agent]


def _setup(agent: str) -> str:
    mine = lambda entry: our_hook(json.dumps(entry))
    if agent == "claude":
        from .cli import claude_plugin_installed
        p = claude_dir() / "settings.json"
        plugin = claude_plugin_installed(Path.home())     # its hooks already run: ours too would check each step twice
        ours = {} if plugin else {
            ev: [{"hooks": [{"type": "command", "command": _launch(e, "claude"), "timeout": 10}]}]
            for ev, e in (("SessionStart", "session-start"), ("UserPromptSubmit", "prompt"), ("PreToolUse", "pre"),
                          ("PostToolUse", "post"), ("PostToolUseFailure", "fail"), ("Stop", "stop"), ("SessionEnd", "end"))}
        if plugin:
            old = _user_file(p)      # only its hooks: the plugin's own line names sessioncost too
            if not mine(old.get("hooks") if isinstance(old, dict) else None):
                return "SessionCost guard: Claude Code has the SessionCost plugin, which brings the guard; nothing added."
            ours = {ev: [] for ev in ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
                                      "PostToolUseFailure", "Stop", "SessionEnd")}
    elif agent == "codex":
        p = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "hooks.json"
        ours = {ev: [{**({"matcher": ".*"} if ev in ("PreToolUse", "PostToolUse") else {}),
                      "hooks": [{"type": "command", "command": _launch(e, "codex"), "timeout": 10}]}]
                for ev, e in (("SessionStart", "session-start"), ("UserPromptSubmit", "prompt"), ("PreToolUse", "pre"),
                              ("PostToolUse", "post"), ("Stop", "stop"))}
    elif agent == "cursor":
        p = Path.home() / ".cursor" / "hooks.json"
        ours = {ev: [{**({"matcher": {"preToolUse": BEFORE, "postToolUse": AFTER}[ev]} if ev in ("preToolUse", "postToolUse") else {}),
                      "command": _launch("gate" if ev in CURSOR_GATES else "note", "cursor", ev != "sessionEnd"), "timeout": 10}]
                for ev in ("sessionStart", "beforeSubmitPrompt", "beforeShellExecution", "afterShellExecution", "beforeMCPExecution",
                           "afterMCPExecution", "beforeReadFile", "preToolUse", "postToolUse", "stop", "sessionEnd")}
    elif agent == "antigravity":              # one named hook of its own; every other named hook is kept
        p = Path.home() / ".gemini" / "config" / "hooks.json"
        run = lambda e: [{"type": "command", "command": _launch(e, "antigravity"), "timeout": 10}]
        have = _user_file(p, named=True)        # a hook of the user's may be named "hooks"
        _backup(p)
        have["sessioncost-guard"] = {"enabled": True, "SessionStart": run("session-start"), "PreInvocation": run("invocation"),
                                     "PreToolUse": [{"matcher": "*", "hooks": run("pre")}],
                                     "PostToolUse": [{"matcher": "*", "hooks": run("post")}], "Stop": run("stop")}
        _save(p, have)
        return (f"SessionCost guard: added to {p} (your other hooks kept; the old file is next to it). Restart Antigravity. "
                "The guard is on when `sessioncost guard on` is set; check it under Customizations > Hooks.")
    elif agent == "copilot":                  # a file of its own in ~/.copilot/hooks: every other hook file is left alone
        def run(e: str) -> dict:
            # VS Code Copilot Chat reads `windows`/`command`/`timeout`; Copilot CLI reads `powershell`/`bash`/`timeoutSec`.
            # Direct pythonw.exe invocation avoids bash on PATH, flashes no console window, and is unaffected by
            # PowerShell ExecutionPolicy (no .ps1 script is executed).
            cmd = _launch(e, "copilot")
            ps = "& " + cmd
            # VS Code starts `windows` through cmd.exe or PowerShell, by version: `& "…"` fails in the first, `"…"` in the second
            win = "cmd.exe /d /c call " + cmd if cmd.startswith('"') else cmd
            secs = 15 if e == "session-start" else 10
            return {"type": "command", "command": cmd, "windows": win,
                    "powershell": ps, "bash": _launch_bash(e, "copilot"), "timeout": secs, "timeoutSec": secs}
        for p in _hooks_files("copilot"):
            p.parent.mkdir(parents=True, exist_ok=True)
            try:
                old = _user_file(p).get("hooks") or {}       # a hook the user added to this file stays
            except Unreadable:
                old = {}
            kept = {ev: left for ev, entries in old.items() if (left := without_ours(entries))}
            _write(p, {"version": 1, "hooks": {**kept, **{ev: [*kept.get(ev, []), run(e)] for ev, e in COPILOT_EVENTS.items()}}})
        return (f"SessionCost guard: added as {' and '.join(map(str, _hooks_files('copilot')))} (your other hooks are untouched; delete that file to take it out). "
                "Restart Copilot (VS Code or Copilot CLI). The guard is on when `sessioncost guard on` is set. A check "
                "that takes longer than 10 s lets the step run (Copilot's rule), so a very slow computer weakens it.")
    else:
        return "SessionCost guard: setup is for claude, codex, cursor, antigravity or copilot."
    have = _user_file(p)
    _backup(p)
    hooks = have.get("hooks") if isinstance(have.get("hooks"), dict) else {}
    for ev, entries in ours.items():
        hooks[ev] = without_ours(hooks.get(ev) or []) + entries
        if not hooks[ev]:
            del hooks[ev]
    out = {**have, "hooks": hooks, **({"version": have.get("version", 1)} if agent == "cursor" else {})}
    # the same hooks are not written again: Codex would see nothing new, but a file that never changes is plainest
    if not p.exists() or _read(p, None) != out:
        _save(p, out)
        CHANGED.add(agent)
    if agent == "claude":
        if not ours or not any(ours.values()):
            return (f"SessionCost guard: Claude Code has the SessionCost plugin, which brings the guard; the copy in {p} "
                    "was taken out so steps are not checked twice.")
        return (f"SessionCost guard: added to {p} (your other hooks and settings kept; the old file is next to it). "
                "Restart Claude Code: the guard checks steps from the next chat on.")
    note = (f" {CODEX_TRUST}." if agent == "codex" else
            f" Restart Cursor. The guard is on until you turn it off: write /{GUARD_CMD} off in a chat, or run "
            "`sessioncost guard off`.")
    return f"SessionCost guard: added to {p} (your other hooks kept; the old file is next to it).{note}"


def _hooks_file(agent: str, home: Path | None = None) -> Path:
    h = home or Path.home()
    if agent == "claude":
        return claude_dir(home) / "settings.json"
    if agent == "codex":
        return agent_dir(".codex", home) / "hooks.json"
    if agent == "cursor":
        return h / ".cursor" / "hooks.json"
    if agent == "antigravity":
        return h / ".gemini" / "config" / "hooks.json"
    return agent_dir(".copilot", home) / "hooks" / "sessioncost-guard.json"


def _hooks_files(agent: str, home: Path | None = None) -> list[Path]:
    """Every hooks file of this agent. Copilot has two when COPILOT_HOME is set and VS Code is here: its Copilot Chat still
    looks in ~/.copilot, as for the skills (cli_setup._folders)."""
    if agent != "copilot":
        return [_hooks_file(agent, home)]
    from .cli_setup import _folders
    folders = [_hooks_file(agent, home).parent.parent, *_folders(".copilot", home or Path.home())]
    return [d / "hooks" / "sessioncost-guard.json" for d in dict.fromkeys(folders)]


def refresh() -> list[str]:
    """Write the guard's hooks again for each agent that already has them, so an update (and `sessioncost setup`)
    replaces hook commands an older version wrote. Returns the agents refreshed."""
    done = []
    for agent in ("claude", "codex", "cursor", "antigravity", "copilot"):
        text = ""
        for f in _hooks_files(agent):
            with contextlib.suppress(OSError):
                text += f.read_text(encoding="utf-8", errors="replace")
        if our_hook(text):
            setup(agent)
            if agent not in FAILED:
                done.append(agent)
    return done
