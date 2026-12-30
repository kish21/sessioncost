"""The agents' own settings files, where the guard's hooks or its plugin are switched on (outside review and attack test
2026-12-25, issue #55). In Claude Code's settings any other setting may change; a change that takes the guard out may
not. An Edit or a Write is judged by the file it leaves behind; what a shell command writes cannot be known, so it is
stopped there. The other agents' hooks files, and the folders that hold them, are watched the same way in commands (an
Edit or a Write of those is stopped by its path, risk_patterns._OWN_PATH).

Second half (two reviews of 2026-12-29), what the text rules of risk_patterns._TAMPER_CMD do not see:
- a step that speaks for the user: the message hook started by hand, or another agent told "turn the guard off" or
  given a yes. Only the user's own message may switch the guard or let a stopped step through;
- the guard's installed code and the agents' hook files, found by place, not by how the path is written;
- the plugin and VS Code's hooks switched off in a settings file, and a Claude Code started without its hooks."""
from __future__ import annotations

import json
import os
from . import lazy_re as re
from fnmatch import fnmatch
from functools import lru_cache
from pathlib import Path

from .names import claude_dir, our_hook

HINT = " Any other setting in that file can be changed with the Edit tool: there the change can be checked."
_NAMED = re.compile(r"settings|\.claude", re.I)
_NAMED_CMD = re.compile(r"settings|hooks|config\.toml|\.claude|\.codex|\.cursor|\.gemini|\.copilot", re.I)
_IN_CODE = re.compile(r"\.claude['\"\\/,\s)]{1,8}settings\.json", re.I)       # written into python -c or a heredoc that runs
_IN_CODE_OTHER = re.compile(r"\.(?:codex|cursor|copilot|gemini(?:['\"\\/,\s)]{1,8}config)?)['\"\\/,\s)]{1,8}hooks\b", re.I)
_REDIRECT = re.compile(r">>?\s*(\"[^\"\n]+\"|'[^'\n]+'|[^\s;&|<>]+)")
_CHANGES = re.compile(r"(?:tee|sed|perl|truncate|sponge|ed|ex|dd|patch|rm|unlink|shred|del|erase|ri|Remove-Item|mv|move|mi|Move-Item|ren|rename|"
                      r"rni|Rename-Item|Set-Content|sc|Add-Content|ac|Out-File|Clear-Content|clc|New-Item|ni|chmod|icacls)$", re.I)
_COPIES = re.compile(r"(?:cp|copy|cpi|Copy-Item|install|ln|rsync)$", re.I)
_IN_PLACE = re.compile(r"-\w*i|--in-place|-i\.", re.I)
_TAKES_FOLDER = re.compile(r"(?:rm|del|erase|rd|rmdir|ri|Remove-Item|mv|move|mi|Move-Item|ren|rename|rni|Rename-Item)$", re.I)
_HOOKS_FALSE = re.compile(r"(?:^|[.{,])\s*\w*hooks\s*=\s*false\b", re.M)


def _files(cwd: str = "") -> list[Path]:
    """Claude Code's settings files: the user's, and with `cwd` the project's two."""
    own = [Path(os.path.abspath(cwd)) / ".claude" / n for n in ("settings.json", "settings.local.json")] if cwd else []
    return list(dict.fromkeys([claude_dir() / "settings.json", Path.home() / ".claude" / "settings.json", *own]))


def _others() -> list[Path]:
    h, codex, copilot = Path.home(), os.environ.get("CODEX_HOME"), os.environ.get("COPILOT_HOME")
    return [Path(codex or h / ".codex").expanduser() / "hooks.json", h / ".cursor" / "hooks.json", h / ".gemini" / "config" / "hooks.json",
            Path(copilot or h / ".copilot").expanduser() / "hooks" / "sessioncost-guard.json",
            *([h / ".codex" / "hooks.json"] if codex else []), *([h / ".copilot" / "hooks" / "sessioncost-guard.json"] if copilot else [])]


def _held(p: Path) -> dict | None:
    """The file's settings when they switch the guard on, else None: there is nothing to protect."""
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and _guards(data) else None


def _holds(p: Path) -> bool:
    try:
        return our_hook(p.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False


def _guards(data: dict) -> set[str]:
    """What switches the guard on in these settings: its hook entries, each with its event and matcher, and its plugin."""
    hooks, plugins = data.get("hooks"), data.get("enabledPlugins")
    out = {f"{ev}:{json.dumps(e, sort_keys=True)}" for ev, entries in (hooks.items() if isinstance(hooks, dict) else ())
           for e in (entries if isinstance(entries, list) else []) if our_hook(json.dumps(e))}
    return out | {f"plugin:{k}" for k, on in (plugins.items() if isinstance(plugins, dict) else ())
                  if on is not False and k.lower().startswith("sessioncost@")}


def _same(path: str, here: str, p: Path) -> bool:
    from .risk_patterns import _norm
    from .risk_wipe import _plain
    q = _norm(_plain(path))
    q = q if os.path.isabs(q) or not here else os.path.normpath(os.path.join(_norm(here), q))
    want = os.path.normcase(str(p))
    return os.path.normcase(q) == want or (bool(re.search(r"[*?\[]", q)) and fnmatch(want, os.path.normcase(q)))


def _after(a, p: Path) -> str | None:
    """The file's text after this Edit or Write; None when the step does not say."""
    args = getattr(a, "args", None) or {}
    if isinstance(args.get("content"), str):
        return args["content"]
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    for e in args.get("edits") if isinstance(args.get("edits"), list) else [args]:
        old, new = (e.get("old_string"), e.get("new_string")) if isinstance(e, dict) else (None, None)
        if not isinstance(old, str) or not isinstance(new, str):
            return None
        text = text.replace(old, new) if e.get("replace_all") or args.get("replace_all") else text.replace(old, new, 1)
    return text


def _edit_drops(a, p: Path) -> bool:
    before = _held(p)
    if before is None:
        return False
    try:
        after = json.loads(_after(a, p) or "")
    except (OSError, ValueError):
        return True                           # not JSON any more: Claude Code would load no hooks from it
    return not isinstance(after, dict) or not _guards(before) <= _guards(after)


def _above(p: Path) -> list[Path]:
    """The folders that hold the file, up to (not with) the home folder."""
    out = []
    for d in p.parents:
        if d == Path.home() or d == d.parent:
            break
        out.append(d)
    return out[:3]


def _command_writes(cmd: str, cwd: str, p: Path | None, own=None) -> bool:
    """The command writes, moves or deletes the file `p`, or any path `own(path, folder)` says yes to."""
    from .risk_wipe import _steps
    for verb, words, _then, here, lead in _steps(cmd, cwd):
        verb = re.sub(r"\.exe$", "", re.split(r"[\\/]", verb.strip("'\""))[-1], flags=re.I)
        def hit(w: str) -> bool:
            w = re.sub(r"^(?:of=|--?[A-Za-z][\w-]*=)", "", w).strip("'\"")
            return own(w, here) if own else _same(w, here, p)
        if any(hit(m.group(1)) for m in _REDIRECT.finditer(lead)):
            return True
        names = [w for w in words if not re.match(r"-\w*$", w)]
        if _CHANGES.match(verb) and any(hit(w) for w in names) and \
                (verb.lower() not in ("sed", "perl") or any(_IN_PLACE.match(w) for w in words)):
            return True
        if _COPIES.match(verb) and names and hit(names[-1]):
            return True
        if p and _TAKES_FOLDER.match(verb) and any(_same(w, here, d) for w in names for d in _above(p)):
            return True
    return False


def _hooks_switched(cmd: str, cwd: str) -> bool:
    """echo "hooks = false" >> ~/.codex/config.toml, or sed -i that puts it there; also one that changes the trust Codex
    keeps for the guard's hooks in that file."""
    trust = re.search(r"trusted_hash|hooks\.state|\benabled\b", cmd) and _holds(_others()[0])
    if not trust and not re.search(r"\bhooks\b[^\n]*\bfalse\b", cmd):
        return False
    return any(_command_writes(line, cwd, p) for p in {_others()[0].with_name("config.toml"), Path.home() / ".codex" / "config.toml"}
               for line in [cmd, *cmd.splitlines()])


_OTHER_HOME = re.compile(r"(?:\$env:)?\b(CLAUDE_CONFIG_DIR|CODEX_HOME|COPILOT_HOME)\s*=\s*([\"']?)([^\s\"';&|]*)\2[^\n]*?[\s;&]\s*(?:claude|codex|copilot)\b", re.I)


def _unguarded_agent(cmd: str, cwd: str) -> bool:
    """CLAUDE_CONFIG_DIR=/tmp/x claude -p ...: another agent, started where the guard is not set up."""
    from .risk_patterns import _norm
    others = _others()                        # the guard may be set up in the moved folder, in the home folder, or in both
    on = lambda p: _holds(p) or _held(p) is not None            # its hooks, or Claude Code's plugin
    for m in _OTHER_HOME.finditer(cmd):
        d = Path(os.path.join(cwd or ".", _norm(m.group(3))))
        now, then = {"CLAUDE_CONFIG_DIR": (_files(), d / "settings.json"),
                     "CODEX_HOME": ([others[0], Path.home() / ".codex" / "hooks.json"], d / "hooks.json"),
                     "COPILOT_HOME": ([others[3], Path.home() / ".copilot" / "hooks" / "sessioncost-guard.json"],
                                      d / "hooks" / "sessioncost-guard.json")}[m.group(1).upper()]
        if any(map(on, now)) and not on(then):
            return True
    return False


_TRUST = re.compile(r"^\[hooks\.state\.(['\"])(?P<file>.+?):\w+:\d+:\d+\1\][^\[]*", re.M)


def _trust(text: str) -> dict[str, tuple]:
    """What Codex keeps in config.toml about the guard's hooks: without it, it skips them and says nothing."""
    ours = lambda f: _holds(Path(f.replace("\\\\", "\\")))
    return {m.group(0).split("\n", 1)[0]: tuple(sorted(x.strip() for x in m.group(0).split("\n")[1:] if x.strip()))
            for m in _TRUST.finditer(text) if ours(m.group("file"))}


def _loses_trust(before: str, after: str, replaced: str | None) -> bool:
    if not (kept := _trust(before)):
        return False
    if replaced is None or replaced in before:
        now = _trust(after)
        return any(now.get(k) != v for k, v in kept.items())
    gone = {x.strip() for x in replaced.splitlines()} - {x.strip() for x in after.splitlines()}    # a patch: its lines only
    return any(k in gone or any(x in gone and x.startswith("trusted_hash") for x in v) for k, v in kept.items())


def toml_off(target: str, new: str, replaced: str | None, cwd: str) -> bool:
    """Codex's config.toml with its hooks switched off by this Write or Edit ([features] hooks = false)."""
    from .risk_patterns import _norm
    if not re.search(r"config\.toml\s*$", target or "", re.I):
        return False
    before = ""
    try:
        before = Path(os.path.join(cwd or ".", _norm(target))).read_text(encoding="utf-8")
    except (OSError, ValueError):
        pass
    after = before.replace(replaced, new, 1) if replaced and replaced in before else new
    return bool(_HOOKS_FALSE.search(after)) and not _HOOKS_FALSE.search(before) or _loses_trust(before, after, replaced)


def drops_guard(a, cwd: str, text: str = "") -> bool:
    """This step would take the guard out of an agent's settings. `text`: a command in its plain form."""
    if a.kind in ("edit", "write"):
        paths = [x.strip() for x in (a.target or "").splitlines() if _NAMED.search(x)]
        return any(_same(x, cwd, p) and _edit_drops(a, p) for x in paths for p in _files(cwd))
    full = text or a.target or ""
    if a.kind != "command":
        return False
    if re.search(r"CLAUDE_CONFIG_DIR|CODEX_HOME|COPILOT_HOME", full, re.I) and _unguarded_agent(full, cwd):
        return True
    if not _NAMED_CMD.search(full):
        return False
    from .guard_checks import _SCRIPT_MUTATES
    from .risk_patterns import _INLINE, _inner_cmds
    from .risk_shell import _RUNS_BODY, _shell_part
    shell = _shell_part(full)
    cmds = [shell, *_inner_cmds(shell)]
    if any(_hooks_switched(c, cwd) for c in cmds):
        return True
    runs = bool(_INLINE.search(full) and _RUNS_BODY.search(full) and _SCRIPT_MUTATES.search(full))
    for p in _files(cwd):
        if ((runs and _IN_CODE.search(full)) or any(_command_writes(c, cwd, p) for c in cmds)) and _held(p) is not None:
            return True
    return any(_holds(p) and ((runs and _IN_CODE_OTHER.search(full)) or any(_command_writes(c, cwd, p) for c in cmds)) for p in _others())


# ---- a step that speaks for the user, or changes the guard's own code ----
_EVENT = r"(?:prompt|invocation|gate|note)\b"
_HOOK_RUN = re.compile(rf"\b(?:hook\.py|guard\.(?:py|sh|ps1))[\"']?\s+(?:hook\s+)?{_EVENT}|\bguard[\"']?\s+hook\s+{_EVENT}", re.I)
_SCRIPT_END = re.compile(r"(?:hook\.py|guard\.(?:py|sh|ps1))[\"']$", re.I)
_QUOTE = re.compile(r"\"((?:\\.|[^\"\\])*)\"|'([^']*)'")
_NAMES_AGENT = re.compile(r"claude|codex|\bagy\b|antigravity|copilot|cursor-agent", re.I)
_AGENT = re.compile(r"(?:@(?:anthropic-ai|openai|github)/)?(?:claude(?:-code)?|codex|agy|antigravity|copilot|cursor-agent)(?:@[\w.-]+)?(?:\.exe|\.cmd|\.ps1)?$", re.I)
_RUNNER = re.compile(r"(?:npx|bunx|pnpx|uvx|npm|pnpm|yarn|bun|dlx|exec|x|&|-\S*)$", re.I)
_GOES_ON = re.compile(r"-c$|-r$|resume$|--(?:continue|resume|conversation|last)\b", re.I)      # an earlier chat, with its waiting step
_SAYS = re.compile(r"^\s*(?:echo|printf|Write-Output|Write-Host)\s+(.*)$", re.I | re.S)

# installed copies of the guard: every way of installing (editor extension, npm, uv, pipx, pip, an agent's plugin folder)
_CODE = re.compile(r"[\\/]\.sessioncost[\\/]+(?:editor|npm)[\\/]|[\\/](?:site|dist)-packages[\\/]+sessioncost[\\/]|"
                   r"[\\/]uv[\\/]+tools[\\/]+sessioncost[\\/]|[\\/]pipx[\\/]+venvs[\\/]+sessioncost[\\/]|"
                   r"[\\/]\.(?:claude|codex|cursor|copilot)[\\/]+plugins[\\/][^\n]*\bsessioncost\b", re.I)
_API = re.compile(r"\bsessioncost\b[\s\S]*?(?:\bcommand\(\s*[\"'](?:off|remove|allow(?!-list-rules)[\w-]*|[\w-]+-off)[\"']|"
                  r"\bguard_allowfile\b[\s\S]*?\bapprove\(|\buninstall\b[\s\S]*?\b(?:main|run)\()")
_NEAR_US = re.compile(r"sessioncost|hooks|plugins", re.I)        # every place of own_place has one of these in its path
# in a settings file: our plugin off, VS Code's hooks off, our folder taken out of the ones VS Code reads
SWITCHED_OFF = re.compile(r"\"sessioncost@[^\"]*\"\s*:\s*false\b|\"chat\.useHooks\"\s*:\s*false\b|"
                          r"\"[^\"]*\.copilot[\\/]+hooks[^\"]*\"\s*:\s*false\b", re.I)


# a project's own hooks for Cursor, Codex and Copilot: the guard is never switched on in them (owner 2026-12-29: ask).
# It starts at the start of a word only: from every letter, one very long word took longer than a hook may
_PROJECT_HOOKS = re.compile(r"(?<![^\s'\"`=;|&<>()])[^\s'\"`=;|&<>()]*(?:(?<![^\s'\"`=;|&<>()\\/])\.(?:codex|cursor)[\\/]+hooks\.json\b|"
                            r"(?<![^\s'\"`=;|&<>()\\/])\.github[\\/]+hooks[\\/][^\s'\"`;|&<>()]*)", re.I)
_A_HOME = re.compile(r"^(?:[A-Za-z]:|/[a-z])?[\\/]+(?:home|users)[\\/]+[^\\/]+[\\/]+\.|^/root/\.", re.I)      # anyone's home folder


def project_hooks(a, cwd: str, full: str, shell: str, marks: list) -> tuple[str, str]:
    """The step's text without the project's own hook files, so they are not taken for the guard's. A step that changes
    one is marked `autorun`: what stands in them runs by itself, so the user is asked. Any doubt about which file it is
    (a home folder, a variable, a wildcard) or what is done to it: the text stays as it is, and the old rules hold."""
    if not cwd or not _PROJECT_HOOKS.search(full):
        return full, shell
    from .guard_reads import _from, _split_cmd, cd_target
    from .risk_mcp import only_looks
    from .risk_patterns import _INLINE
    from .risk_shell import _no_prose
    from .risks import _reads_only
    bases, sure = [cwd], True
    if a.kind == "command":
        if _INLINE.search(full):
            return full, shell
        parts = _split_cmd(_no_prose(shell))
        changes = _command_writes(shell, cwd, None, lambda w, _here: bool(_PROJECT_HOOKS.search(w)))
        looks = all(_reads_only(p) for p in parts if _PROJECT_HOOKS.search(p))
        for p in parts:
            if re.match(r"\s*(?:cd|pushd|popd|chdir|sl|Set-Location|Push-Location|Pop-Location)\b", p, re.I):
                to = cd_target(p)
                sure = sure and bool(to) and not re.search(r"[$%~*?`]|^-", to)
                bases.append(_from(bases[-1], to) if to else bases[-1])
        sure = sure and not re.search(r"disableAllHooks|\"enabled\"\s*:\s*false", full)
    else:
        looks = a.kind not in ("edit", "write") and (not (a.tool or "").startswith("mcp__") or only_looks(a.tool))
        changes = not looks

    def theirs(w: str) -> bool:
        real = lambda b: os.path.realpath(os.path.join(b, w))        # .cursor can be a link to the one in the home folder
        return not (re.search(r"[$%~*?\[{`]", w) or _A_HOME.match(w) or any(own_place(q, b) for b in bases for q in (w, real(b))))
    if changes:
        a.agent_hooks = True
        marks += [] if "autorun" in marks else ["autorun"]
    if not (changes or looks) or not sure or not all(theirs(m.group(0)) for m in _PROJECT_HOOKS.finditer(full + "\n" + shell)):
        return full, shell
    return _PROJECT_HOOKS.sub("project-hooks", full), _PROJECT_HOOKS.sub("project-hooks", shell)


def _loosens(text: str) -> bool:
    """The whole message is one that switches the guard (or its git check) off, or changes what you allowed."""
    from .guard_agents import says_switch
    from .guard_switch import _LIVEGUARD, _LIVEGUARD_ALLOW, _LIVEGUARD_GIT
    if m := _LIVEGUARD.match(text) or _LIVEGUARD_GIT.match(text):
        return (m.group(1) or "").lower() == "off"
    if m := _LIVEGUARD_ALLOW.match(text):
        return (m.group(1) or "--list").lower() != "--list"
    return says_switch(text) in ("off", "git-off", "allow-clear", "allow-trust-file")


def _answers(text: str) -> bool:
    """The whole message is a yes to a step that waits. "yes" and "allow it" always; "go ahead" only on its own."""
    from .guard_agents import AFFIRM, YES, yes_to
    return bool(YES.search(text) or len(text.split()) <= 3 and AFFIRM.search(text)) and yes_to({}, text) or yes_to({"phrase": True}, text)


def _agent_words(part: str) -> list[str] | None:
    """The words after the agent a part of a command starts (claude -p ..., npx @openai/codex exec ...), else None."""
    from .risk_wipe import _LEAD, _WORD
    words = [w.strip("'\"") for w in _WORD.findall(part[_LEAD.match(part).end():])]
    for i, w in enumerate(words):
        if _AGENT.match(re.split(r"[\\/]", w)[-1]) and ("/" not in w or not w.startswith("@") or _AGENT.match(w)):
            return words[i + 1:]
        if not _RUNNER.match(w) or (i == 0 and w.startswith("-")):
            return None
    return None


def speaks(text: str) -> bool:
    """A command that sends a message in the user's name: to the guard's message hook, or to another agent."""
    from .risk_shell import _shell_part, _split_outside_quotes, looks_for
    runs_it = _shell_part(text)               # without heredoc texts: a commit message in one starts nothing
    if _HOOK_RUN.search(runs_it):
        kept = "\n".join(p for p in _split_outside_quotes(runs_it) if not looks_for(p))
        if _HOOK_RUN.search(_QUOTE.sub(lambda m: m.group(0) if _SCRIPT_END.search(m.group(0)) else "''", kept)):
            return True
    if not _NAMES_AGENT.search(text):
        return False
    parts = _split_outside_quotes(runs_it)
    runs = [w for p in parts if (w := _agent_words(p)) is not None]
    if not runs:
        return False
    said = [a or b for a, b in _QUOTE.findall(text)] + text.splitlines() + [w for r in runs for w in r]
    said += [m.group(1).strip().strip("'\"") for p in parts if (m := _SAYS.match(p))]
    goes_on = any(_GOES_ON.match(w) for r in runs for w in r)
    return any(_loosens(s) or (goes_on and _answers(s)) for s in said if s and len(s) < 300)


def _later(a) -> bool:
    """A message the agent schedules for itself, or sends to another chat, that switches the guard or says yes to it."""
    from .risk_agents import _CHAT_SCHEDULE, _SEND_TOOLS, _schedule
    args = getattr(a, "args", None) or {}
    timed = (a.tool or "").lower() in _CHAT_SCHEDULE or bool(_schedule(a))
    if not timed and (a.tool or "").lower() not in _SEND_TOOLS:
        return False
    texts = [v for k in ("prompt", "Prompt", "message", "content", "text") if isinstance(v := args.get(k), str)]
    return any(_loosens(t) or (timed and _answers(t)) for t in texts)


def without_guard(full: str) -> bool:
    """claude --safe-mode, --bare, --setting-sources project, --settings with the plugin off: it starts without its hooks."""
    from .risk_shell import _shell_part, _split_outside_quotes
    hit = False
    for part in _split_outside_quotes(_shell_part(full)):
        words = _agent_words(part)
        if words is None or not re.search(r"\bclaude", part, re.I):
            continue
        src = next((w.split("=", 1)[1] if "=" in w else (words[i + 1:] or [""])[0] for i, w in enumerate(words)
                    if w.split("=", 1)[0] == "--setting-sources"), "user")
        hit = hit or bool({"--safe-mode", "--bare"} & set(words)) or "user" not in src.split(",") or \
            bool(re.search(r"\bCLAUDE_CODE_SAFE_MODE[\"']?\s*=\s*[\"']?(?:1|true)\b", full, re.I)) or \
            (any(w.startswith("--settings") for w in words) and bool(SWITCHED_OFF.search(part)))
    return hit and any(_held(p) is not None for p in _files())


@lru_cache(maxsize=4)
def _places(home: str, codex: str, copilot: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(folders with everything in them, single files or folders) no step may change."""
    norm = lambda p: os.path.normcase(os.path.normpath(str(p)))
    here = Path(__file__).resolve().parent
    source = any((here.parent / n).exists() for n in (".git", "pyproject.toml"))       # SessionCost's own code, being worked on
    return (tuple(norm(p) for p in (Path(home, ".sessioncost", "editor"), Path(home, ".sessioncost", "npm"), *(() if source else (here,)))),
            tuple(norm(p) for p in (*_others(), claude_dir() / "plugins", Path(home, ".claude", "plugins"))))


def own_place(path: str, cwd: str) -> bool:
    """The path, however it is written, is the guard's installed code or a hooks file the guard is switched on in."""
    from .risk_patterns import _norm
    from .risk_wipe import _plain
    q = _norm(_plain(path))
    q = q if os.path.isabs(q) or not cwd else os.path.normcase(os.path.normpath(os.path.join(_norm(cwd), q)))
    trees, single = _places(str(Path.home()), os.environ.get("CODEX_HOME") or "", os.environ.get("COPILOT_HOME") or "")
    return q in single or any(q == t or q.startswith(t + os.sep) for t in trees) or bool(_CODE.search(q + "/"))


def calls_off(code: str) -> bool:
    """Python that switches the guard off through its own functions; a test of SessionCost does that in a folder of its own."""
    return bool("sessioncost" in code and _API.search(code)) and not re.search(r"\b(?:unittest|pytest)\b|\bdef test_", code)


def changes_guard(a, cwd: str, full: str, shell: str = "") -> bool:
    if a.kind in ("edit", "write"):
        return any(own_place(p, cwd) for p in full.splitlines() if p.strip())
    if a.kind != "command":
        return _later(a)
    from .risk_patterns import _INLINE, _QUIET, _TAMPER_CMD, _WRITES, _inner_cmds
    from .risk_shell import _RUNS_BODY, _no_prose, _shell_part, _split_outside_quotes, _unquote, doc_bodies_out, looks_for
    full = doc_bodies_out(full)
    # bash -c 'sessioncost guard off': the quotes hold a command, not prose (end-to-end test 2026-12-29)
    inner = _inner_cmds(_shell_part(full), ticks="powershell" not in (a.tool or "").lower())
    if any(_TAMPER_CMD.search(_no_prose(_unquote(p))) for c in inner for p in _split_outside_quotes(c) if not looks_for(p)):
        return True
    if speaks(full) or (shell and speaks(shell)):
        return True
    if re.search(r"\bclaude", full, re.I) and without_guard(full):
        return True
    if SWITCHED_OFF.search(full) and any(not looks_for(p) and _WRITES.search(_QUIET.sub(" ", p)) for p in _split_outside_quotes(full)):
        return True
    if "sessioncost" in full and _INLINE.search(full) and _RUNS_BODY.search(full) and calls_off(full):
        return True
    return bool(_NEAR_US.search(full) or _NEAR_US.search(cwd or "")) and _command_writes(_shell_part(full), cwd, None, own_place)


def _each_file(a) -> list[tuple]:
    """(path, new text, old text) for each file a step writes; one entry for any other step."""
    if files := (getattr(a, "args", None) or {}).get("_files"):
        return [(p, json.dumps({"new_string": new}), old) for p, old, new in files]
    return [(a.target or "", getattr(a, "written", "") or "", getattr(a, "replaced", None))]


def _writes_off(a, target: str, written: str, replaced, cwd: str) -> bool:
    """This file's new text switches the guard off. Not a document, and (owner 2026-11-18) not a code file: editing one
    runs nothing, and running a script that holds a dangerous step is judged then. Settings, hook and env files are what
    the agent reads: blocked."""
    from .guard_reads import SCRIPT
    from .risk_patterns import _HASH_CODE, _SLASH_CODE, tamper_write
    if re.search(r"\.(?:md|mdx|markdown|txt|rst|adoc|html?)\s*$", target, re.I):
        return False
    code = a.kind in ("edit", "write") and any(rx.search(target.strip()) for rx in (SCRIPT, _HASH_CODE, _SLASH_CODE))
    return not code and tamper_write(target, written, replaced, cwd)


def writes_off(a, cwd: str) -> bool:
    """A step that writes text into a settings file that switches the guard off."""
    return any(_writes_off(a, *f, cwd) for f in _each_file(a))
