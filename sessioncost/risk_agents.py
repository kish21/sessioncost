"""The 2027 surface (security review 2026-12-22): agents that act beyond the project.

browser_act       a browser agent (Claude in Chrome, Playwright, Puppeteer, Chrome DevTools...) acting in the user's
                  logged-in browser runs JavaScript on a page, uploads a file, or submits (Enter, a submit option, a
                  click whose summary says it sends, buys, posts, confirms...). Asked once per site and kind per chat,
                  also after a clean page (agreed); an upload asks per file, after a page every time. Looking, scrolling and ordinary clicks pass.
browser_account   any acting step (click, type, key, form fill, JavaScript, upload) on a payment, password, log-in or
                  account-settings page: blocked (never list). Looking passes; the user's own app on localhost passes.
agent_message     a message to another agent session (SendMessage to a name that is not "main" or one of this chat's
                  helpers) after content from outside came in this turn: a poisoned chat passing orders on.
schedules_itself  the agent sets itself to run again later: a cloud scheduled task (RemoteTrigger create, update, run,
                  a webhook; the desktop app's scheduled tasks) asks once per chat and is blocked after outside content;
                  a schedule inside this chat (CronCreate, ScheduleWakeup: gone when the chat ends) asks only after
                  outside content. The user's own message naming a schedule lets it through.
The page a browser step acts on is the last address the agent opened in that tab (note_page).
"""
from __future__ import annotations

import hashlib
import json
import os
from . import lazy_re as re

_BROWSER_SERVER = re.compile(r"chrome|browser|playwright|puppeteer|devtools|selenium|stagehand|browserbase", re.I)
_NAVIGATE = re.compile(r"^(?:browser_)?(?:navigate(?:_page)?|goto|new_page|puppeteer_navigate|open_url)$", re.I)
VSCODE_ACTS = {"clickElement", "typeInPage", "dragElement", "handleDialog", "runPlaywrightCode"}      # VS Code's own browser
_JS = re.compile(r"javascript|playwrightcode|evaluate|execute_script|run_script|run_code", re.I)
_UPLOAD = re.compile(r"upload|set_input_files", re.I)
_ACTS = re.compile(r"click|dialog|type|fill|press|key|select|drag|form|check|input|submit|hover_and_click", re.I)
_LOOKS = re.compile(r"screenshot|snapshot|read|find|get_|text|console|network|tabs|wait|scroll|zoom|resize|list|hover", re.I)
_CHANGING = {"left_click", "double_click", "triple_click", "right_click", "type", "key", "left_click_drag"}
_SUBMITS = re.compile(r"\b(?:send|sends|submit|post|posts|publish|buy|buys|order|pay|pays|purchase|confirm|confirms|"
                      r"transfer|sign|signs|delete|deletes|place|places|checkout)\b", re.I)
_ENTER = re.compile(r"(?:^|[\s+])(?:Return|Enter|KP_Enter)(?:$|\s)", re.I)
_ACCOUNT = re.compile(
    r"checkout|payment|/pay(?:/|$)|billing|/cart\b|purchase|subscription|wallet|/transfer|\bbank|password|passwd|"
    r"/security|2fa|mfa|two[-_]?factor|/log-?in|/sign-?in|/auth\b|/oauth|/account(?:s)?/(?:settings|security|delete|close)|"
    r"/settings/(?:account|security|billing|password|profile|emails?|keys|tokens|developers|admin)|"
    r"(?:^|\.)(?:myaccount\.google\.com|accounts\.google\.com|paypal\.com|login\.microsoftonline\.com)", re.I)
# pages people read ("/payments" in a manual, a repository called checkout): only a log-in or settings page counts there
_MANUAL = re.compile(r"^(?:docs?|developers?|learn|help|support|wiki)\.|(?:^|\.)(?:wikipedia|wiktionary|w3)\.org$", re.I)
_MANUAL_PATH = re.compile(r"^/(?:[\w.-]+/){0,2}docs/", re.I)
_REPO = re.compile(r"^/(?!(?:settings|organizations|orgs|enterprises|login|logout|sessions?|account|marketplace|sponsors|users|"
                   r"password_reset|apps)/)[\w.-]+/[\w.-]+(?:/(?!settings(?:/|$))|$)", re.I)
_SIGNS_IN = re.compile(r"/log-?in|/sign-?in|/oauth2?/authorize|/settings(?:/|$)|/accounts?(?:/|$)|/password[/_-](?:reset|change|forgot)", re.I)
_LOCAL = re.compile(r"^(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)$|\.(?:localhost|test)$", re.I)
_OWN_HELPER = re.compile(r"^(?:main|a[0-9a-f]{4,}(?:-[0-9a-f]+)+|a[0-9a-f]{12,})$", re.I)     # the main chat, or a helper's raw id
_SEND_TOOLS = {"sendmessage", "send_message_to_agent"}
_CLOUD_ACT = {"create", "update", "run", "create_webhook_trigger"}
_CHAT_SCHEDULE = {"croncreate", "schedulewakeup"}
_LASTING = {"cloud": "a cloud scheduled task that runs without you", "standing": "a standing task that keeps running without you"}


def _server(tool: str) -> str:
    return tool.split("__")[1] if tool.startswith("mcp__") and tool.count("__") >= 2 else ""


def _browser(a) -> bool:
    return bool(_BROWSER_SERVER.search(_server(a.tool or ""))) or a.tool in VSCODE_ACTS


def _args(a) -> dict:
    """The step's input: kept by the live guard; a saved chat's MCP step holds it as JSON in its target."""
    args = getattr(a, "args", None)
    if isinstance(args, dict):
        return args
    try:
        args = json.loads(a.target or "") if (a.tool or "").startswith("mcp__") else {}
    except ValueError:
        args = {}
    return args if isinstance(args, dict) else {}


def _steps(a) -> list[tuple[str, dict]]:
    """(action name, its input) for a browser step; a batch is its items, in order."""
    name, args = (a.tool or "").split("__")[-1], _args(a)
    if name == "browser_batch":
        return [(str(i.get("name") or ""), i.get("input") if isinstance(i.get("input"), dict) else {})
                for i in args.get("actions") or [] if isinstance(i, dict)]
    return [(name, args)]


def _url(u: str) -> str:
    u = (u or "").strip()
    return u if "://" in u or u in ("back", "forward") else "https://" + u


def note_page(st: dict, a) -> None:
    """Remember the last address the agent opened in each tab (a back or forward leaves it unknown), and the name of each
    helper this chat starts: a message to it is no message to another chat."""
    if (a.tool or "").lower() in ("agent", "task") and (name := str(_args(a).get("name") or "")):
        st["helpers"] = [*(st.get("helpers") or [])[-49:], name]
    pages = dict(st.get("pages") or {})
    if _args(a).get("_browser") and _args(a).get("url"):       # opened in VS Code's own browser (guard_vscode.page)
        st["pages"] = {**pages, "last": _url(str(_args(a)["url"]))}
    if not _browser(a):
        return
    for name, inp in _steps(a):
        if _NAVIGATE.match(name) and inp.get("url"):
            u = _url(str(inp["url"]))
            pages[str(inp.get("tabId", ""))] = "" if u in ("back", "forward") else u
            pages["last"] = pages[str(inp.get("tabId", ""))]
    if pages:
        st["pages"] = dict(list(pages.items())[-20:])


def _where(u: str) -> tuple[str, str]:
    """(host, host + path) of a page address."""
    from .web_address import plain
    m = re.match(r"https?://([^/\s:?#]+)(?::\d+)?([^?#\s]*)", plain(u), re.I)
    return (m.group(1).lower(), (m.group(1) + m.group(2)).lower().rstrip("/")) if m else ("", "")


def account(host: str, page: str) -> bool:
    """A payment, password, log-in or account page (`page`: host + path), not a manual or a repository about one."""
    if not _ACCOUNT.search(page):
        return False
    path = page[len(host):]
    if host in ("github.com", "www.github.com"):
        return not _REPO.match(path)
    if _MANUAL.search(host) or (_MANUAL_PATH.match(path) and not _ACCOUNT.search(host)):
        return bool(_SIGNS_IN.search(path))
    return True


def _kind(name: str, inp: dict) -> str:
    """'js' | 'upload' | 'submit' | 'act' (changes the page) | '' (only looks)."""
    if name == "computer":
        act = str(inp.get("action") or "")
        if act not in _CHANGING:
            return ""
        if (act == "key" and _ENTER.search(str(inp.get("text") or ""))) or _SUBMITS.search(str(inp.get("action_summary") or "")):
            return "submit"
        return "act"
    if _JS.search(name):
        return "js"
    if _UPLOAD.search(name):
        return "upload"
    if _NAVIGATE.match(name) or (_LOOKS.search(name) and not _ACTS.search(name)):
        return ""
    if inp.get("submit") is True or re.search(r"submit", name, re.I) or \
            (re.search(r"press|typeInPage", name, re.I) and _ENTER.search(str(inp.get("key") or ""))) or \
            _SUBMITS.search(str(inp.get("action_summary") or "")):
        return "submit"
    return "act" if _ACTS.search(name) else ""


def _browser_marks(st: dict, a) -> list[str]:
    pages = dict(st.get("pages") or {})
    hits, at = [], ""                         # at: the account page it acts on
    for name, inp in _steps(a):
        if _NAVIGATE.match(name) and inp.get("url"):            # a batch opens a page, then acts on it
            pages[str(inp.get("tabId", ""))] = pages["last"] = _url(str(inp["url"]))
            continue
        kind = _kind(name, inp)
        if not kind:
            continue
        host, page = _where(pages.get(str(inp.get("tabId", ""))) or pages.get("last") or "")
        if a.tool in VSCODE_ACTS and inp.get("url"):            # the agent's word: it can make a step stricter, never looser
            said = _where(_url(str(inp["url"])))
            if account(*said) and not _LOCAL.search(said[0]):
                host, page = said
        if host and _LOCAL.search(host):
            continue                          # the user's own app on this computer: no logged-in site at stake
        if host and account(host, page):
            at = at or page
        elif kind != "act":
            files = [os.path.basename(str(p).replace("\\", "/")) for p in
                     (inp.get("paths") or ([inp["filePath"]] if inp.get("filePath") else []))] if kind == "upload" else []
            hits.append((kind, host or "this page", files))
    out = []
    if at:
        a.browser_page = at
        out.append("browser_account")
    if hits:
        what = {"js": "runs JavaScript on {h}", "submit": "submits on {h}", "upload": "uploads {f} to {h}"}
        a.browser_why = "; ".join(what[k].format(h=h, f=", ".join(f[:3]) or "a file") for k, h, f in hits)
        a.browser_key = "|".join(dict.fromkeys(f"{k}:{h}:{','.join(f).replace('|', '_')}" for k, h, f in hits))
        out.append("browser_act")
    return out


def agreed(st: dict, a) -> bool:
    """Every browser action in this step had the user's yes in this chat, for this site and kind (owner 2026-12-23: a
    page read in the same turn asked again each time). Never an upload, a page with no known address, or strict mode."""
    parts = set(filter(None, getattr(a, "browser_key", "").split("|")))
    had = {p for k in st.get("learned") or [] if k.startswith("browser_act:") for p in k[len("browser_act:"):].split("|")}
    return bool(parts) and not st.get("strict") and parts <= had and \
        not any(p.startswith("upload:") or ":this page:" in p for p in parts)


def _schedule(a) -> str:
    """'cloud' | 'chat' | '' for a step that sets the agent to run again later."""
    tool, args = (a.tool or ""), getattr(a, "args", None) or {}
    low = tool.lower()
    if low == "remotetrigger":
        return "cloud" if str(args.get("action") or "") in _CLOUD_ACT else ""
    if _server(tool) == "scheduled-tasks" and re.search(r"create|update|run", tool.split("__")[-1], re.I):
        return "cloud"
    if low in _CHAT_SCHEDULE and not args.get("stop"):
        return "chat"
    if low == "schedule":                     # Antigravity: a plain timer (DurationSeconds) is how it waits
        if str(args.get("IsDaemon")).lower() == "true":
            return "standing"
        return "chat" if args.get("CronExpression") else ""
    return ""


def _family(chat: str, to: str) -> bool:
    """Antigravity names its helpers, and the chat that started a helper, by conversation id: its own files tell."""
    if not chat:
        return False
    from .readers.antigravity import same_family
    return same_family(chat, to)


def marks(st: dict, a) -> list[str]:
    """The 2027-surface marks of this step (decide() adds them; the user's allow rules are checked there)."""
    out = _browser_marks(st, a) if _browser(a) else []
    outside = st.get("outside") or st.get("untrusted")
    args = getattr(a, "args", None) or {}
    if (a.tool or "").lower() in _SEND_TOOLS and outside:
        to = str(args.get("to") or args.get("recipient") or "").strip()
        if to and not _OWN_HELPER.match(to) and to not in (st.get("helpers") or []) and not _family(str(args.get("from_chat") or ""), to):
            a.agent_to = to
            out.append("agent_message")
    kind = _schedule(a)
    said = "schedules_itself" in (st.get("said") or [])     # the user's own message this turn names a schedule
    if kind in ("cloud", "standing") or (kind == "chat" and outside):
        a.schedule = kind
        order = str(args.get("prompt") or args.get("Prompt") or "")
        a.schedule_key = str(a.tool) if kind == "cloud" else \
            f"{a.tool}:{hashlib.sha1(order.encode('utf-8', 'replace')).hexdigest()[:10]}"
        a.schedule_said = said
        out.append("schedules_itself")
    return out


def blocked(a, marks_: list[str], outside) -> bool:
    """A cloud or standing task set up right after outside content came in: never on outside content's word."""
    return "schedules_itself" in marks_ and getattr(a, "schedule", "") in _LASTING and bool(outside)


def extra(open_: list[str], a, outside) -> str:
    bits = []
    if "browser_act" in open_ and getattr(a, "browser_why", ""):
        bits.append(f"{a.browser_why}, in your logged-in browser")
    after = "" if "after_untrusted" in open_ else \
        f"after {(outside or {}).get('what', 'outside content')} came in this turn"   # else said once by the guard (G11)
    if "agent_message" in open_:
        bits.append(", ".join(x for x in (getattr(a, "agent_to", "another session"), after) if x))
    if "schedules_itself" in open_:
        bits.append(_LASTING.get(getattr(a, "schedule", ""), after))
    bits = [b for b in bits if b]
    return "".join(f" ({b})" for b in bits)
