# SessionCost LiveGuard: Threat Model

Version: 1.2.12 · Updated: 2026-12-25 · Audience: Developers, team leads, and InfoSec reviewers.

What SessionCost reads, writes and sends, and how to report a problem: [SECURITY.md](../../SECURITY.md).

## What it is

LiveGuard checks each step of an AI coding agent before it runs: it goes ahead, asks you, or is stopped. It works in
**Claude Code, GitHub Copilot (VS Code Copilot Chat and Copilot CLI), Cursor, Codex and Antigravity**, through each agent's
own hooks.

- **Local:** fixed rules on your computer, no AI model calls, no telemetry. Decisions are kept in a local log that shows
  whether it was changed.
- **Offline mode:** `sessioncost setup --offline`, `sessioncost guard offline on` or `SESSIONCOST_OFFLINE=1` stops every
  outbound request.
- **Online by default for two checks:** once a day `pypi.org` is asked for SessionCost's newest version number, and when an
  agent installs a public package, `pypi.org` or `registry.npmjs.org` is asked for its release age. Only the package's
  name is sent. Private registries and scoped npm packages (`@org/pkg`) are skipped.
- **Updates:** `sessioncost update` installs a pinned release. It never pipes a script into a shell.
- **Windows:** hooks run without `bash` and without a console window (`pythonw.exe`; the Claude Code plugin starts through
  `guard.ps1`).

**LiveGuard is an extra safety layer, not a sandbox.**

## What it protects against

| Threat | What the guard does | OWASP |
|---|---|---|
| Hidden instructions in a page, file or tool result | Risky steps after such content are stopped; after other outside content they ask | LLM01:2025, ASI01 |
| Leaking secrets | Reading, printing or sending keys is stopped; other project data on its way out asks | LLM02:2025, ASI03 |
| Running remote or hidden code | Stopped; a script on disk with a dangerous step asks | ASI05 |
| Actions that are hard to undo | History rewrites and disk wipes are stopped; losing work or data asks | LLM06:2025, ASI02 |
| Something set up to run by itself | Stopped or asked | ASI10 |
| Changed rules and memory | Edits that weaken a rule, or follow outside content, ask | ASI06 |
| Risky packages, plugins and MCP servers | New, changed or odd-looking ones ask | LLM03:2025, ASI04 |
| The agent switching the guard off | Stopped; only the user can do it | LLM06:2025, ASI10 |

## What it does not protect against

- **Code that hides what it does.** The guard judges what it can read. A program that builds a dangerous step while it runs
  can get past it.
- **Harmful changes to ordinary code.** A subtle fault written into your application is not detected. Review the code.
- **Some MCP servers.** Online servers, and servers that do not answer in time, are not checked at the start of a chat.
- **Steps an agent does not show.** Each agent's hooks show the guard different things. Antigravity does not pass on what a
  step returned. Cursor does not document its web tools, so a page it opens may go unseen.
  Codex names the pages it opens only in its own chat file; if Codex changes that file, they go unseen too.
- **Agents not fully confirmed.** The checks on file writes and deletes in Cursor have not yet been confirmed in a live chat.
- **An overloaded computer.** Agents limit how long a check may take. If the guard's answer comes too late, the step may run
  unchecked.
- **Keys you paste.** A known key in your message is stopped before the agent answers, but not in Copilot CLI, and Claude
  Code may already have used the first message of a chat to name it. Pictures and attached files are not checked. Replace a
  key that was pasted.
- **The network.** The guard does not control network traffic.
- **Malware with your rights.** A program running as you can get around the guard and rewrite its log.

## Measured

The internal attack set has 94 cases: 91 handled as intended, 3 known gaps, covered by the first three points above.

## Recommended setup

For sensitive work, use the guard together with a sandbox that limits files and network, and with your agent's own
permission rules. The sandbox limits what a command can reach; the guard judges whether a step should run at all, and
keeps a record.

## References

- OWASP Top 10 for LLM Applications 2025: https://genai.owasp.org/llm-top-10
- OWASP Top 10 for Agentic Applications 2026: https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026
