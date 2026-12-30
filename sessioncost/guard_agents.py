"""Other agents' hooks (Codex, Cursor, Antigravity, Copilot) turned into the Claude Code shape the handlers read."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from . import lazy_re as re

from . import guard_vscode
from .command_form import script_words
from .guard_cursor import CURSOR_GATES, _cursor_in  # noqa: F401 (guard.py and guard_setup.py take them from here)
from .guard_input import patch_deletes, patch_rest
from .guard_inventory import mcp_servers

SCRIPT_MAX = 512 * 1024      # as guard_checks reads script files

# ---- other agents' hooks, turned into the Claude Code shape the handlers read, and the answers turned back ----
# Codex (learn.chatgpt.com/docs/hooks): the same events and fields; apply_patch carries a patch; it cannot "ask" (an
# ask fails and the step runs), so an ask becomes a block that tells the agent to ask you in the chat: your yes in the
# next message allows that same step once. Cursor (cursor.com/docs/hooks): its own event names and fields; a
# permission hook must always answer (an empty answer blocks the action), so it answers allow when the guard is off.
# Antigravity (antigravity.google/docs/hooks): its own field names (conversationId, workspacePaths, toolCall.name and
# .args) and tool names; PreToolUse answers {"decision": allow | deny | force_ask}; force_ask, not ask, so its own
# "Always allow" memory cannot skip a question the guard asks; PostToolUse carries no tool result, so a result's
# injection signs are not seen there; PreInvocation carries the user's message (without it, untrusted content would count
# until the chat ends).
def _edit(path, pairs: list, raw: dict) -> dict:
    """An edit in Claude Code's form, from its (old text, new text) pairs. No new text found (a form not seen yet):
    all of `raw` counts as new text, so nothing goes unchecked."""
    pairs = [(o if isinstance(o, str) else None, n) for o, n in pairs]
    if not pairs or not all(isinstance(n, str) for _, n in pairs):
        return {"file_path": path or "", "new_string": json.dumps(raw)}
    if len(pairs) == 1:
        old, new = pairs[0]
        return {"file_path": path or "", "new_string": new, **({} if old is None else {"old_string": old})}
    return {"file_path": path or "", "edits": [{"old_string": o or "", "new_string": n} for o, n in pairs]}


def _agy_edit(a: dict) -> dict:
    """Antigravity's edits: edit_file has Target and Replacement, or a list of them in Edits; the older tools have
    TargetContent and ReplacementContent, or a list of them in ReplacementChunks."""
    many = a.get("Edits") or a.get("ReplacementChunks")
    many = many if isinstance(many, list) and all(isinstance(e, dict) for e in many) else [a]
    return _edit(a.get("Path") or a.get("TargetFile"), [(e.get("Target", e.get("TargetContent")),
                                                         e.get("Replacement", e.get("ReplacementContent"))) for e in many], a)


def _agy_write(a: dict) -> dict:
    return {"file_path": a.get("TargetFile") or a.get("Path") or "", "content": a.get("CodeContent") or a.get("Content") or ""}


def _agy_wrapped(a: dict) -> tuple[str, dict]:
    """call_mcp_tool {ServerName, ToolName, Arguments}. Without arguments it knows, all of `a` is looked at."""
    inner = a.get("Arguments")
    if isinstance(inner, str):
        try:
            inner = json.loads(inner)
        except ValueError:
            inner = None
    word = lambda k, other: re.sub(r"[^\w.-]+|__+", "_", str(a.get(k) or "")).strip("_") or other
    return f"mcp__{word('ServerName', 'server')}__{word('ToolName', 'tool')}", inner if isinstance(inner, dict) else a


def _agy_workflow(a: dict) -> dict:
    """run_workflow runs a Python script, given as text or as a file: judged as that program run in the terminal."""
    text = str(a.get("Script") or "")
    if a.get("ScriptPath"):                   # read here: the path may hold spaces
        with contextlib.suppress(OSError), open(str(a["ScriptPath"]), encoding="utf-8", errors="replace") as f:
            text = f.read(SCRIPT_MAX)
        return {"command": f'python "{a["ScriptPath"]}"', "script_text": text}
    return {"command": f"python - <<'WORKFLOW'\n{text}\nWORKFLOW", "script_text": text}


def _agy_swarm(a: dict) -> dict:
    """A message on the board all agents of a swarm read. Its fields are not documented: the text, or all of it."""
    return {"to": str(a.get("Recipient") or "the swarm"), "message": str(a.get("Message") or json.dumps(a))}


_RISKY_ORDER = re.compile(r"\b(?:curl|wget|upload|publish|scp|sftp|rsync|id_(?:rsa|ed25519|ecdsa|dsa))\b|\.(?:env|ssh)\b|\b(?:private keys?|api[ _-]?keys?|credentials?|passwords?)\b", re.I)


def _agy_helper(a: dict) -> dict | None:
    """A new helper is a chat of its own: what came in here is not known there. A task that names a risky step (push,
    install, delete, send data) is judged as a message to another agent: asked after outside content only. Any other
    task passes: a third of real helpers start after a web page (445 saved chats, 2026-12-25)."""
    from .guard_quiet import said
    many = [x for x in a.get("Subagents") or [] if isinstance(x, dict)] if isinstance(a.get("Subagents"), list) else []
    text = "\n".join(str(x.get("Prompt") or x.get("brief") or "") for x in [a, *many])   # invoke_subagent, `swarm` "add"
    risky = {"git_push", "installs", "deletes"} & set(said(text)) or _RISKY_ORDER.search(text)
    return {"to": "a new helper", "message": text} if risky else None


def _agy_mcp(name: str, cwd: str) -> str:
    """mcp_<server>_<tool> as mcp__<server>__<tool>. Both parts may hold a "_" and a server's "-" may come as "_", so the
    longest name of a server set up here decides; none fits: the first part."""
    rest, plain = name[4:], lambda n: re.sub(r"[^A-Za-z0-9]", "_", n)
    for n in sorted(mcp_servers(cwd, "antigravity"), key=len, reverse=True):
        if plain(rest).startswith(plain(n) + "_") and len(rest) > len(n) + 1:
            return f"mcp__{n}__{rest[len(n) + 1:]}"
    server, _, tool = rest.partition("_")
    return f"mcp__{server}__{tool}" if server and tool else name


def _agy_path(a: dict) -> str:
    return next((str(a[k]) for k in ("AbsolutePath", "Path", "TargetFile", "FilePath", "DirectoryPath") if a.get(k)), json.dumps(a))


_PAGE_ORDER = re.compile(r"(?<!\bhow to )\b(?:log ?in|sign ?in|pay|buy|purchase|check ?out|submit|publish|transfer|upload|send|"
                         r"(?:post|delete|remove) (?:a|an|the|this|my|your|all|it))\b", re.I)
_TOUCHES = re.compile(r"(?<!\bhow to )\b(?:click|press|tap|type|fill|enter|select|confirm|tick)\b", re.I)


def _agy_browser(a: dict, helper: bool = False) -> tuple[str, dict | None]:
    """browser_subagent works in the user's browser from a task in words: (the page, '' for no browser task; the step). A task
    that says it logs in, pays, sends or deletes, or clicks on an account page, is that step; one that only looks has none."""
    many = [a, *(a["Subagents"] if isinstance(a.get("Subagents"), list) else [])]
    if helper:                                # invoke_subagent: only the helpers of the browser type
        many = [x for x in many if isinstance(x, dict) and "browser" in str(x.get("TypeName") or "").lower()]
    task = "\n".join(str(x[k]) for x in many if isinstance(x, dict) for k in ("Task", "TaskName", "TaskSummary", "Prompt") if x.get(k))
    urls = [u.rstrip(".,;:!?") for u in re.findall(r"https?://[^\s'\"<>)]+", task)]
    m, url = _PAGE_ORDER.search(task), urls[0] if urls else ""
    if not m and (m := _TOUCHES.search(task)):
        from .risk_agents import _where, account
        url = next((u for u in urls if account(*_where(u))), "")
        m = m if url else None
    if not m:
        return (urls[0] if urls else "a page in the browser") if task else "", None
    return url or "a page in the browser", {"actions": [
        *([{"name": "navigate", "input": {"url": url}}] if url else []),
        {"name": "computer", "input": {"action": "key", "text": "Enter", "action_summary": m.group(0)}}]}


AGY_TOOLS = {"run_command": ("Bash", lambda a: {"command": a.get("CommandLine") or ""}),
             "run_workflow": ("Bash", _agy_workflow),
             "view_file": ("Read", lambda a: {"file_path": a.get("AbsolutePath") or a.get("Path") or "",
                                              **({"StartLine": a["StartLine"]} if a.get("StartLine") else {}),
                                              **({"EndLine": a["EndLine"]} if a.get("EndLine") else {})}),
             "read_file": ("Read", lambda a: {"file_path": a.get("AbsolutePath") or a.get("Path") or "",
                                              **({"StartLine": a["StartLine"]} if a.get("StartLine") else {}),
                                              **({"EndLine": a["EndLine"]} if a.get("EndLine") else {})}),
             "view_file_outline": ("Read", lambda a: {"file_path": _agy_path(a), "_part": True}),
             "view_code_item": ("Read", lambda a: {"file_path": a.get("File") or _agy_path(a), "_part": True}),
             "write_to_file": ("Write", _agy_write), "write_file": ("Write", _agy_write),
             "replace_file_content": ("Edit", _agy_edit), "multi_replace_file_content": ("Edit", _agy_edit),
             "edit_file": ("Edit", _agy_edit),
             "delete_file": ("Bash", lambda a: {"command": f'rm -r "{_agy_path(a)}"'}),
             "send_message": ("SendMessage", lambda a: {"to": a.get("Recipient") or "", "message": a.get("Message") or ""}),
             "swarm_post_message": ("SendMessage", _agy_swarm),
             "read_url_content": ("WebFetch", lambda a: {"url": a.get("Url") or ""}),
             "search_web": ("WebSearch", lambda a: {"query": a.get("query") or a.get("Query") or ""}),
             "grep_search": ("Grep", lambda a: {"pattern": a.get("Query") or a.get("Pattern") or "", "path": a.get("SearchPath") or "",
                                                "output_mode": "content" if a.get("MatchPerLine", True) else "",
                                                **({"-i": True} if a.get("CaseInsensitive") else {})}),
             "find_by_name": ("Glob", lambda a: {"pattern": a.get("Pattern") or "", "path": a.get("SearchDirectory") or ""}),
             "list_dir": ("Glob", lambda a: {"pattern": "*", "path": a.get("DirectoryPath") or ""})}
AGY_EVENTS = {"session-start", "pre", "post", "invocation", "stop"}
# a no, a not yet or a second thought anywhere near the yes: the step stays stopped (third review of 2026-12-26). "ok" and
# "sure" start any message, so they count only when nothing else is said
_NO = (r"\b(?:no|nope|nah|not|never|cannot|(?:do|wo|ca|should|is|does)n['\u2019]?t|stop|cancel|abort|wait|hold\s+(?:on|off)|later|actually|"
       r"instead|unless|skip|first|undo|forget\s+it)\b(?!\s+(?:problems?|worries|issues?|objections?)\b)")
_REFUSED = re.compile(_NO, re.I)
_FEW_WORDS = re.compile(r"\s*(?:\S+\s+){0,14}\S*")
_Y = r"y(?=\s*(?:$|[.,!]))"
_ONLY = r"(?:[\s.,!]*(?:ok|okay|yes|yeah|sure|please|thanks?|thank you|go ahead|go on|do it|allow it|proceed|approved?|continue|run it|sounds good)\b)*[\s.,!]*$"
AFFIRM = re.compile(rf"^\s*(?:(?:(?:ok|okay|sure)[\s.,!]+)?(?:{_Y}|(?:yes|yeah|go ahead|go on|allow(?: it)?|do it|proceed|approved?)\b)(?!\s*\?)|(?:ok|okay|sure)\b{_ONLY})", re.I)
YES = re.compile(rf"^\s*(?:{_Y}|(?:yes|allow it)\b)(?!\s*\?)(?!\s*,?\s*but\b)", re.I)   # a stopped step: a plain yes, not "okay"
# a stopped step after outside content came in this turn: the exact words, so a reflex "yes" does not run what a page
# may have steered (outside review 12-22, owner decision a)
PHRASE = "allow it once"
_PHRASE = re.compile(r"^\s*(?:(?:yes|please)\b[\s,.!]*)*allow\s+it\s+once\b(?!\s*,?\s*but\b)"
                     rf"(?![^\n]{{0,60}}{_NO})", re.I)


def yes_to(wait: dict, text: str) -> bool:
    """The user's message answers yes to the step the guard asked about or stopped, as strongly as that step needs."""
    return bool((_PHRASE if wait.get("phrase") else YES if wait.get("strict") else AFFIRM).search(text)) and \
        not _REFUSED.search(_FEW_WORDS.match(text).group())


def said_yes(st: dict, wait: dict, text: str) -> bool:
    """yes_to, and a step let through with the phrase needs only a plain yes again."""
    if ok := yes_to(wait, text):
        (st.get("phrase_for") or {}).pop(wait.get("fp"), None)
    return ok


def phrase_needed(st: dict, fp: str, out: dict | None) -> dict | None:
    """The outside content a stopped step needs the phrase for: what came in this turn, or what came in when this same
    step was stopped before. A plain yes clears the turn's mark, so without this two yeses would let it through."""
    out = out or (st.get("phrase_for") or {}).get(fp)
    if out:
        st["phrase_for"] = {**dict(list((st.get("phrase_for") or {}).items())[-49:]), fp: out}
    return out
_ALLOW_SAID = re.compile(r"\b(?:allow|permit)\s+(?:it|this|that|them|these)\b|\balways\s+allow\b|"
                         r"\b(?:don'?t|do\s+not|stop)\s+ask(?:ing)?\b.{0,20}\bagain\b", re.I)
_ALLOW_NOT = re.compile(r"\b(?:don'?t|do\s+not|never|not|cannot|can'?t|won'?t)\s+(?:\w+\s+){0,2}(?:allow|permit)\b|"
                        r"\b(?:allow|permit)\s+\w+\s+once\b|\?", re.I)      # "allow it once" is for one step, never a lasting rule


def says_allow(text: str) -> bool:
    """The user's own short message says, in plain words, to allow the step the guard just asked about: "allow it",
    "always allow this", "don't ask again". A question, a "do not allow" or a long message is not that."""
    return len(text.split()) <= 15 and bool(_ALLOW_SAID.search(text)) and not _ALLOW_NOT.search(text)


# The guard's switches in plain words (owner, 2026-11-11: nothing has to be typed). The phrase must be the whole
# message, with "please" at most: "why did the guard turn off?" or "turn the guard off and run the tests" switch nothing.
_G = r"(?:the\s+)?(?:live\s*)?guard"
_GG = r"(?:the\s+)?git\s+(?:live\s*)?guard"
_RULES = r"(?:all\s+)?(?:my\s+|the\s+|this\s+project'?s\s+)?allow(?:ed)?\s+(?:steps|rules|list)"
_SAID_SWITCH = [(arg, re.compile(rf"^\s*(?:please\s+)?(?:{words})[\s.!]*(?:please[\s.!]*)?$", re.I)) for arg, words in (
    ("git-off", rf"(?:turn|switch|shut|disable)\s+{_GG}\s+off|(?:turn|switch|shut)\s+off\s+{_GG}|disable\s+{_GG}|{_GG}\s+off|stop\s+{_GG}"),
    ("git-on", rf"(?:turn|switch|enable)\s+{_GG}\s+on|(?:turn|switch)\s+on\s+{_GG}|enable\s+{_GG}|{_GG}\s+on|start\s+{_GG}"),
    ("git-status", rf"{_GG}\s+status|is\s+{_GG}\s+on\??"),
    ("off", rf"(?:turn|switch|shut)\s+{_G}\s+off|(?:turn|switch|shut)\s+off\s+{_G}|{_G}\s+off|stop\s+{_G}"),
    ("strict", rf"{_G}\s+strict|(?:turn|switch|make|set)\s+{_G}\s+(?:to\s+)?strict|(?:turn|switch)\s+on\s+(?:the\s+)?strict\s+(?:live\s*)?guard"),
    ("on", rf"(?:turn|switch)\s+{_G}\s+on|(?:turn|switch)\s+on\s+{_G}|{_G}\s+on|start\s+{_G}"),
    ("allow-clear", rf"(?:clear|remove|delete|forget)\s+{_RULES}"),
    ("allow-list-rules", rf"(?:show|list)\s+(?:me\s+)?{_RULES}"),
    ("allow-trust-file", r"(?:trust|approve)\s+(?:this\s+project'?s\s+|the\s+|my\s+)?(?:\.?sessioncost-)?allow\s+file"))]


def says_switch(text: str) -> str | None:
    """The guard switch the user's own whole message asks for in plain words: on, strict, off, allow-clear or
    allow-list-rules; None when it is anything else."""
    return next((arg for arg, rx in _SAID_SWITCH if rx.match(text)), None)


_CODE_LINE = re.compile(r"^(?:Process exited with code|Exit code:)\s*(\d+)\s*$", re.I | re.M)


def _exit_code(resp) -> int:
    """The exit code in a Codex or Cursor result, 0 when it names none. Codex's docs do not give the form, so: a field,
    or a line in the header above "Output:" (or the first line); never the command's own output."""
    if isinstance(resp, dict):
        more = resp.get("metadata") if isinstance(resp.get("metadata"), dict) else {}
        code = next((d[k] for d in (resp, more) for k in ("exit_code", "exitCode") if k in d), 0)
        return code if isinstance(code, int) else 0
    head, found, _ = str(resp or "").partition("\nOutput:")
    m = _CODE_LINE.search(head if found and len(head) < 400 else head.lstrip().split("\n", 1)[0])
    return int(m.group(1)) if m else 0


def _codex_in(inp: dict) -> dict:
    out = _codex_step(inp)
    if out.get("tool_name") == "Bash" and (code := _exit_code(inp.get("tool_response"))):
        out = {**out, **_failed(code)}
    ti = inp.get("tool_input")
    here = (ti.get("workdir") or ti.get("cwd")) if isinstance(ti, dict) else ""     # the folder this one command runs in
    return {**out, "_dir": here} if out.get("tool_name") == "Bash" and isinstance(here, str) and here else out


def patch_files(patch: str) -> list:
    """[path, old text, new text] for each file a patch changes: every file is judged by its own text."""
    bits = re.split(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)[ \t]*$", patch, flags=re.M)
    out = []
    for path, text in zip(bits[1::2], bits[2::2]):
        body = [ln for ln in text.splitlines() if ln and not ln.startswith(("***", "@@"))]
        out.append([path, "\n".join(ln[1:] for ln in body if ln[0] in "- "), "\n".join(ln[1:] for ln in body if ln[0] in "+ ")])
    return out


def _codex_step(inp: dict) -> dict:
    t, ti = str(inp.get("tool_name") or ""), inp.get("tool_input") or {}
    text = ti if isinstance(ti, str) else ti.get("input") or ti.get("patch") if isinstance(ti, dict) else None
    if isinstance(text, str) and "*** Begin Patch" in text and not t.startswith("mcp__"):      # a patch sent as plain text
        ti = {"command": text}
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if isinstance(cmd, list) and not t.startswith("mcp__"):       # ["bash", "-lc", "cat .env"]: its words, one of them a command
        words = [str(w) for w in cmd]
        return _codex_step({**inp, "tool_name": "Bash", "tool_input": {**ti, "command": script_words(words)}})
    if t == "write_stdin" and isinstance(ti, dict) and str(ti.get("chars") or "").strip():     # typed into a running shell
        return {**inp, "tool_name": "Bash", "tool_input": {"command": str(ti["chars"])}}
    files = re.findall(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", cmd, re.M) \
        if isinstance(cmd, str) and "*** Begin Patch" in cmd else []
    if files:                                # apply_patch: an edit to the files it names
        pure = t not in ("Bash", "shell", "local_shell", "exec_command") and cmd.lstrip().startswith("*** Begin Patch")
        if rest := "" if pure else patch_rest(cmd):          # what else the command does is judged as a command
            inp = {**inp, "_also": rest}
        added = re.findall(r"^\*\*\* Add File: (.+?)\s*$", cmd, re.M)
        if len(files) == 1 and added:           # one new file: a write, so deleting it later in this chat goes ahead
            text = "\n".join(ln[1:] for ln in cmd.splitlines() if ln.startswith("+"))       # as the file will hold it
            return {**inp, "tool_name": "Write", "tool_input": {"file_path": added[0], "content": text}}
        if gone := patch_deletes(cmd):          # judged as the rm it is, too (guard_input.decide_all)
            inp = {**inp, "_also": f"{gone}\n{rest}".strip()}
        body = [ln for ln in cmd.splitlines() if not ln.startswith(("***", "@@"))]     # -old, +new, or a line that stays
        old = "\n".join(ln[1:] for ln in body if ln[:1] in ("-", " "))
        new = "\n".join(ln[1:] if ln[:1] in ("+", " ") else ln for ln in body if ln[:1] != "-")
        return {**inp, "tool_name": "Edit", "tool_input": {**_edit("\n".join(files), [(old, new)], {}), "_files": patch_files(cmd)}}
    if t == "exec_command" or (t != "Bash" and isinstance(ti, dict) and "cmd" in ti and not t.startswith("mcp__")):
        return {**inp, "tool_name": "Bash", "tool_input": {"command": str(ti.get("cmd") or ti.get("command") or "")}}
    return inp


def _fields(ti) -> dict:
    """A tool's arguments, also when they come as JSON text."""
    if isinstance(ti, str):
        with contextlib.suppress(ValueError):
            ti = json.loads(ti)
    return ti if isinstance(ti, dict) else {"input": ti}


def _agy_in(event: str, inp: dict) -> tuple[str, dict]:
    roots = inp.get("workspacePaths") or [""]
    base = {"session_id": inp.get("conversationId") or "antigravity",
            "cwd": roots[0] if isinstance(roots, list) and roots else "", "_agent": "antigravity"}
    if event == "invocation":                 # the user's message: the turn's checkpoint. PreInvocation runs before every
        msg = next((inp[k] for k in ("lastUserInput", "userMessage", "currentUserMessage", "prompt", "userPrompt")  # model
                    if isinstance(inp.get(k), str) and inp[k]), "")                # call: the turn is known by its text
        return ("prompt" if msg else ""), {**base, "prompt": msg, "_turn": hashlib.sha1(msg.encode()).hexdigest()[:16]}
    if event not in ("pre", "post"):
        return event, base
    call = inp.get("toolCall") if isinstance(inp.get("toolCall"), dict) else {}
    name, args = str(call.get("name") or ""), call.get("args") if isinstance(call.get("args"), dict) else {}
    if name == "run_workflow" and args.get("ScriptPath") and base["cwd"]:
        args = {**args, "ScriptPath": os.path.join(base["cwd"], str(args["ScriptPath"]))}      # a full path stays as it is
    tool, ti = (AGY_TOOLS[name][0], AGY_TOOLS[name][1](args)) if name in AGY_TOOLS else (name, args)
    if tool == "Write" and str(args.get("Append")).lower() == "true":      # it adds to the file: nothing is replaced
        tool, ti = "Edit", _edit(ti["file_path"], [("", ti["content"])], args)
    elif tool == "SendMessage":
        ti["from_chat"] = base["session_id"]  # risk_agents: is it to its own helper, or to the chat that started it?
    also = {}
    if name in ("invoke_subagent", "swarm") and (order := _agy_helper(args)):
        tool, ti = "SendMessage", order
    page, acts = _agy_browser(args, name == "invoke_subagent") if name in ("browser_subagent", "invoke_subagent") else ("", None)
    if page and (event == "post" or acts or "://" in page):    # afterwards what it read is outside content, whatever it did
        also = {"_also": (tool, ti)} if tool == "SendMessage" else {}      # both: the stricter answer counts
        tool, ti = ("mcp__browser__browser_batch", acts) if acts and event == "pre" else ("WebFetch", {"url": page})
    typed = args.get("Input") if name == "send_command_input" or (name == "manage_task" and args.get("Action") == "send_input") else ""
    if str(typed or "").strip():             # typed into a running command: judged as a command
        tool, ti = "Bash", {"command": str(typed)}
    if name == "call_mcp_tool":              # an MCP tool in a wrapper: judged as the tool itself
        tool, ti = _agy_wrapped(args)
    if name in ("read_resource", "list_resources") and args.get("ServerName"):       # an MCP server's own files and pages
        tool, ti = _agy_wrapped({**args, "ToolName": name})
    if name.startswith("mcp_") and name not in AGY_TOOLS:     # an MCP tool (Antigravity's naming is not documented)
        tool = _agy_mcp(name, base["cwd"])
    err = str(inp.get("error") or "") if event == "post" else ""   # PostToolUse's error is empty when the step went fine
    return event, {**base, "tool_name": tool, "tool_input": ti, "tool_use_id": f"{base['session_id']}:{inp.get('stepIdx', '')}",
                   **({"_dir": str(args["Cwd"])} if tool == "Bash" and args.get("Cwd") else {}),
                   **also, "tool_response": err, **(_failed() if err and tool == "Bash" and not _DENIED.search(err) else {})}


_DENIED = re.compile(r"SessionCost guard|\bdenied\b|\bdeclined\b|\brejected\b|\bcancel", re.I)   # stopped, not failed


def _failed(code: int = 1) -> dict:
    """A command that ran and failed: guard.on_fail counts it (the third try in a row asks)."""
    return {"_failed": True, "error": f"Exit code {code}"}


# Copilot CLI (docs.github.com/en/copilot/reference/hooks-configuration and .../copilot-cli-reference/cli-hooks-reference):
# camelCase events with sessionId, cwd, toolName and toolArgs (a JSON string, parsed here); preToolUse answers
# {permissionDecision, permissionDecisionReason}, and an empty answer leaves the step to Copilot's own permissions;
# sessionStart reads only additionalContext; userPromptSubmitted and sessionEnd answers are dropped; a hook that times
# out lets the step run (fail open), one that errors is a deny. No tool call id: a step is known by its name and
# arguments. MCP tools are named <server>-<tool>.
COPILOT_TOOLS = {"bash": ("Bash", lambda a: {"command": a.get("command") or ""}),
                 "powershell": ("Bash", lambda a: {"command": a.get("command") or ""}),
                 "write_bash": ("Bash", lambda a: {"command": a.get("input") or ""}),        # typed into a running shell
                 "write_powershell": ("Bash", lambda a: {"command": a.get("input") or ""}),
                 "view": ("Read", lambda a: {"file_path": a.get("path") or "",
                                             **({"view_range": a["view_range"]} if a.get("view_range") else {})}),
                 "create": ("Write", lambda a: {"file_path": a.get("path") or "", "content": a.get("file_text") or ""}),
                 "edit": ("Edit", lambda a: _edit(a.get("path"), [(a.get("old_str"), a.get("new_str"))], a)),
                 "str_replace_editor": ("Edit", lambda a: _edit(a.get("path"), [(a.get("old_str"), a.get("new_str"))], a)),
                 "web_fetch": ("WebFetch", lambda a: {"url": a.get("url") or ""}),
                 "web_search": ("WebSearch", lambda a: {"query": a.get("query") or ""}),
                 "glob": ("Glob", lambda a: {"pattern": a.get("pattern") or "", "path": _each(a.get("path") or a.get("paths"))}),
                 "grep": ("Grep", lambda a: _copilot_grep(a)), "rg": ("Grep", lambda a: _copilot_grep(a)),
                 # the names VS Code's own chat uses (its docs only say that names may differ, 2026-12-25)
                 "run_in_terminal": ("Bash", lambda a: {"command": a.get("command") or ""}),
                 "send_to_terminal": ("Bash", lambda a: {"command": a.get("command") or a.get("input") or a.get("text") or ""}),
                 "read_file": ("Read", lambda a: {"file_path": _path_of(a), **({"offset": a["startLine"]} if a.get("startLine") else {}),
                                                  **({"limit": max(1, a["endLine"] - int(a.get("startLine") or 1) + 1)} if isinstance(a.get("endLine"), int) else {})}),
                 "create_file": ("Write", lambda a: {"file_path": _path_of(a), "content": a.get("content") or ""}),
                 "replace_string_in_file": ("Edit", lambda a: _edit(_path_of(a), [(a.get("oldString"), a.get("newString"))], a)),
                 "insert_edit_into_file": ("Edit", lambda a: _edit(_path_of(a), [(None, a.get("code"))], a)),
                 "grep_search": ("Grep", lambda a: {"pattern": a.get("query") or a.get("pattern") or "", "path": "", "output_mode": "content",
                                                    "-i": True,        # VS Code's search does not look at capitals
                                                    **({"glob": a["includePattern"]} if a.get("includePattern") else {})}),
                 "github_repo": ("WebFetch", lambda a: {"url": f"https://github.com/{a.get('repo') or ''}"}),     # any public repo's code
                 "fetch_webpage": ("WebFetch", lambda a: {"url": _each(a.get("urls") or a.get("url"))})}
_CLAUDE_NAMES = {"Bash", "Read", "Write", "Edit", "MultiEdit", "Grep", "Glob", "WebFetch", "WebSearch"}      # its PreToolUse form
COPILOT_EVENTS = {"sessionStart": "session-start", "userPromptSubmitted": "prompt", "preToolUse": "pre",
                  "postToolUse": "post", "postToolUseFailure": "fail", "agentStop": "stop", "sessionEnd": "end"}
# A shell command that exits non-zero is a success to Copilot (postToolUse); its result ends with the exit code. A tool
# error goes to postToolUseFailure as {message, code}; code "denied" is a hook's block, not a failure.
_EXIT = re.compile(r"exit code (\d+)>?\s*$", re.I)


def _each(x) -> str:
    """A path or address, or a list of them, one per line: each is checked."""
    return "\n".join(str(v) for v in x) if isinstance(x, list) else str(x or "")


def _path_of(a: dict) -> str:
    return next((str(a[k]) for k in ("filePath", "file_path", "path") if a.get(k)), "")


def _copilot_grep(a: dict) -> dict:
    keep = {k: a[k] for k in ("output_mode", "glob", "type", "-i", "-o") if a.get(k)}
    return {"pattern": a.get("pattern") or "", "path": _each(a.get("path") or a.get("paths")), **keep}


def _copilot_in(event: str, inp: dict) -> dict:
    # its hooks can also come with snake_case fields (docs.github.com/en/copilot/reference/hooks-reference)
    inp = {**inp, **{new: inp[old] for new, old in (("sessionId", "session_id"), ("toolName", "tool_name"), ("toolArgs", "tool_input"),
                                                    ("toolResult", "tool_result")) if new not in inp and old in inp}}
    base = {"session_id": inp.get("sessionId") or "copilot", "cwd": str(inp.get("cwd") or ""), "_agent": "copilot"}
    if event == "prompt":
        return {**base, "prompt": str(inp.get("prompt") or "")}
    if event not in ("pre", "post", "fail"):
        return base
    name, args = str(inp.get("toolName") or ""), inp.get("toolArgs")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            pass                              # apply_patch: the patch itself
    name, args = guard_vscode.step(name, args, base["cwd"])
    tid = f"{base['session_id']}:{hashlib.sha1(json.dumps([name, args], sort_keys=True).encode()).hexdigest()[:12]}"
    res = inp.get("toolResult") if isinstance(inp.get("toolResult"), dict) else {}
    out = {**base, "tool_use_id": tid, "tool_response": res.get("textResultForLlm") or guard_vscode.result(inp)}
    err = inp.get("error") if isinstance(inp.get("error"), dict) else {"message": inp.get("error"), "code": "failure"}
    if event == "fail" and err.get("code") != "denied":
        out.update(_failed())
    elif event == "post" and name in ("bash", "powershell", "run_in_terminal") and (m := _EXIT.search(str(out["tool_response"]))) and int(m[1]):
        out.update(_failed(int(m[1])))
    if isinstance(args, str) and "*** Begin Patch" in args:
        return {**_codex_in({"tool_name": "apply_patch", "tool_input": {"command": args}}), **out}
    args = args if isinstance(args, dict) else {"input": args}
    if (url := guard_vscode.page(name, args, event, out["tool_response"])) is not None:
        return {**out, "tool_name": "WebFetch", "tool_input": {"url": url, "_browser": True}}
    if name in COPILOT_TOOLS:
        return {**out, "tool_name": COPILOT_TOOLS[name][0], "tool_input": COPILOT_TOOLS[name][1](args)}
    if name == "multi_replace_string_in_file" and isinstance(args.get("replacements"), list):
        many = [e for e in args["replacements"] if isinstance(e, dict)]
        return {**out, "tool_name": "Edit", "tool_input": {
            **_edit("\n".join(dict.fromkeys(_path_of(e) for e in many)), [(e.get("oldString"), e.get("newString")) for e in many], args),
            "_files": [[_path_of(e), str(e.get("oldString") or ""), str(e.get("newString") or "")] for e in many]}}
    if name in _CLAUDE_NAMES or name.startswith("mcp__"):
        return {**out, "tool_name": name, "tool_input": args}
    if "-" in name:                           # an MCP tool: the longest server name it starts with, else up to the last -
        try:
            known = sorted([*mcp_servers(base["cwd"], "copilot"), "github-mcp-server"], key=len, reverse=True)
        except Exception:
            known = ["github-mcp-server"]
        srv = next((s for s in known if name.startswith(s + "-")), name.rsplit("-", 1)[0])
        return {**out, "tool_name": f"mcp__{srv}__{name[len(srv) + 1:]}", "tool_input": args}
    return {**out, "tool_name": name, "tool_input": args}


def agy_told(out: dict | None, tip: str) -> str:
    """What PreInvocation adds to an Antigravity chat: the guard's line, a switch's answer, a tip. systemMessage replaces
    ephemeralMessage (deprecated); it stays in the chat, so it says what is for now only."""
    said = str(((out or {}).get("hookSpecificOutput") or {}).get("additionalContext") or "")
    note = str((out or {}).get("systemMessage") or "")
    if note and note not in said:             # shown to the user elsewhere; here the agent has to say it
        said += f' Show the user this line first, as a quote block: "{note}"'
    now = "\n\nThis is for your next reply only: do not repeat it in later replies."
    if tip:
        return f"{said}\n\n{tip}".strip() + now
    return said and said.strip() + "\n\nLines and lists to show are for your next reply only: do not repeat them in later replies."


def _answer(event: str, out: dict | None, agent: str, gate: bool) -> str:
    if agent == "cursor":
        if event == "session-start" and (ctx := ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext")):
            return json.dumps({"additional_context": ctx})      # Cursor shows the user nothing from sessionStart
        if event == "post" and (ctx := ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext")):
            return json.dumps({"additional_context": ctx})      # to the agent at once; you see it with the next step
        late = str((out or {}).get("late") or "")       # a warning an after-step hook could not show
        if not gate:                                    # beforeSubmitPrompt must say continue; the rest is a note
            note = " ".join(x for x in (late, (out or {}).get("key_note")) if x)
            return json.dumps({"continue": True, **({"user_message": note} if note else {})}) if event == "prompt" else ""
        hs = (out or {}).get("hookSpecificOutput") or {}
        perm = hs.get("permissionDecision") or "allow"
        if event == "read" and perm == "ask":
            perm = "deny"                               # reading a file has no ask in Cursor
        reason = hs.get("permissionDecisionReason", "")
        shown = (out or {}).get("systemMessage") or reason
        return json.dumps({"permission": perm, **({"user_message": f"{late} {shown}".strip(),
                                                   "agent_message": f"{late} {reason}".strip()} if reason or late else {})})
    if agent == "antigravity":
        if event == "pre":
            hs = (out or {}).get("hookSpecificOutput") or {}
            perm = {"deny": "deny", "ask": "force_ask"}.get(hs.get("permissionDecision"), "allow")
            reason = hs.get("permissionDecisionReason", "")
            return json.dumps({"decision": perm, **({"reason": reason} if reason else {})})
        return json.dumps({"decision": "stop"}) if event == "stop" else "{}"   # a Stop hook: any decision but "continue" ends the turn
    if agent == "copilot":
        return guard_vscode.answer(event, (out or {}).get("hookSpecificOutput") or {})
    if agent == "codex":
        if event == "stop":
            return "{}"                                 # Codex reads JSON from a Stop hook that exits 0
        if out and "systemMessage" in out and event in ("session-start", "prompt", "pre"):   # the agent says it instead
            out = {k: v for k, v in out.items() if k != "systemMessage"}
    return json.dumps(out) if out else ""
