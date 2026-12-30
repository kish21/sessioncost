# SessionCost

**See where every token of your AI coding chat went, and what to fix to send fewer.**

[![PyPI](https://img.shields.io/pypi/v/sessioncost)](https://pypi.org/project/sessioncost/) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE) ![Works with](https://img.shields.io/badge/works%20with-Claude%20Code%20%C2%B7%20Codex%20%C2%B7%20Cursor%20%C2%B7%20Antigravity%20%C2%B7%20Copilot-1f6f78) [![HOL Guard](https://img.shields.io/endpoint?url=https%3A%2F%2Fhol.org%2Fapi%2Fregistry%2Fbadges%2Fplugin%3Fslug%3Dkish21%252Fsessioncost%26metric%3Dtrust)](https://hol.org/registry/plugins/kish21%2Fsessioncost)

![Every turn of a chat on one path; tap a turn to see the calls inside it](https://github.com/kish21/sessioncost/releases/download/media/path.gif)

Every message you send makes the agent send the **whole chat again**. SessionCost shows each turn on one path,
the calls inside it, and the fixes that would have sent less, measured from your own chat.

**Tokens: exact**, from the agent's own log. **Money: an estimate** at list prices; your bill may differ (plan,
contract rates, batch, cloud provider). Cursor and Copilot Chat keep no token counts, so for them tokens are estimated
from the size of the text.

📖 **[Help and guides](https://kish21.github.io/sessioncost-help/)** · ▶ **[Take the report tour](https://kish21.github.io/sessioncost-help/report/tour/)** · **[1-minute video](https://youtu.be/TYfaJuEWr7U)** · <sub>pictures use a made-up demo chat</sub>

## Install

Adds `/sessioncost` and `/liveguard` to every agent on your computer: **Claude Code, Codex, Cursor, Antigravity and GitHub Copilot**.

### Standard package-manager install (recommended, corporate / InfoSec-friendly)

Install a pinned release directly from PyPI — no `irm | iex`, no `curl | sh`, no `ExecutionPolicy Bypass`, and no unpinned branch archives:

```sh
# With pip (any OS with Python 3.10+)
python -m pip install sessioncost==1.2.12
python -m sessioncost setup

# With uv
uv tool install sessioncost==1.2.12 --link-mode copy
sessioncost setup
```

**Zero-network / corporate environments:** pass `--offline` to `setup` (or set `SESSIONCOST_OFFLINE=1`) to guarantee **zero outbound network calls** at runtime:

```sh
python -m pip install sessioncost==1.2.12
python -m sessioncost setup --offline
```

### Quick-install script

If you prefer a one-line installer (installs the pinned PyPI release using `uv` or `python3` without `ExecutionPolicy Bypass`):

| Windows (PowerShell) | `irm https://raw.githubusercontent.com/kish21/sessioncost/v1.2.12/install.ps1 \| iex` |
|---|---|
| **Mac / Linux** | `curl -fsSL https://raw.githubusercontent.com/kish21/sessioncost/v1.2.12/install.sh \| sh` |

It ends with `/sessioncost added` for each agent it found. Then restart your agent.

Already installed? Update with **`/sessioncost update`** in a chat or **`sessioncost update`** (or `sessioncost update --to <version>`) in a terminal — do not
re-run the install line above (LiveGuard blocks `irm | iex` / `curl | sh`).

Prefer npm (`npx sessioncost`, then `npx sessioncost setup`) or your agent's plugin list
(Claude Code: `claude plugin install sessioncost --marketplace kish21/sessioncost --scope user`; `--scope user` =
every folder, not one)? Every way, step by step:
**[Install SessionCost](https://kish21.github.io/sessioncost-help/start/install/)**.

## Use it

Open any chat and type **`/sessioncost`** (or ask: "run sessioncost"). The report opens in your browser.

![/sessioncost in a Claude Code chat](https://github.com/kish21/sessioncost/releases/download/media/chat.png)

**How much was sent, and how much the fixes would cut**

![9.9M tokens sent, 5.4M with the fixes, and the three biggest fixes](https://github.com/kish21/sessioncost/releases/download/media/answer.png)

**What to fix**: each fix with its saving and the rule to paste to your agent.

![Recommended rules and fix cards](https://github.com/kish21/sessioncost/releases/download/media/fixes.png)

New to the report? **[Your first report](https://kish21.github.io/sessioncost-help/start/first-report/)** walks
through it in five minutes, and every section of the report has a **?** that opens its help page.

## Commands

You need two. Type them in a chat, in any agent (Claude Code, Codex, Cursor, Antigravity, Copilot):

| In a chat | What it does |
|---|---|
| `/sessioncost` | Builds the report of this chat, gives you its link and names the top fix. Say "fix it" and your agent fixes the waste, after your yes |
| `/liveguard off` | [The guard](https://kish21.github.io/sessioncost-help/guard/what-it-does/) is on for every chat once `sessioncost setup` has run: setup adds it to every agent it finds (the Claude Code plugin needs no setup). In Codex, trust its hooks once (Settings > Hooks, or `/hooks` in a terminal). If you used the Codex, Cursor or Antigravity plugin instead, type `/liveguard` once. It checks each step before it runs, blocks the dangerous ones and asks before the risky ones. It is a safety net for an agent's mistakes, not a wall against a determined attacker. `/liveguard off` turns it off, `/liveguard` turns it back on |

Everything else is optional. When the guard asks about a step that is normal for your project, its message gives you
the exact line to send so it stops asking; you do not need to remember it.

| Optional, in a chat | What it does |
|---|---|
| `/sessioncost fix` | Lists this project's token waste with the change for each, and applies it on your yes (with a backup; `/sessioncost fix --undo` puts it back) |
| `/sessioncost fix auto off` | On from install: after each answer, your agent lists new waste at your next message and asks before fixing. `off` stops it, `on` starts it again |
| `/sessioncost update` | Updates SessionCost, then restart your agent |
| `/sessioncost version` | Shows which SessionCost version this agent uses |
| `/sessioncost clean` | Deletes old reports, keeps the latest |

Terminal commands, report options and the guard's settings:
**[Commands](https://kish21.github.io/sessioncost-help/reference/commands/)**.

## Private

- Reads your agent's log on your computer. No AI model is called.
- Nothing is sent anywhere: the report is one file on your computer.
- **Strict offline mode (zero outbound network calls):** run `sessioncost setup --offline`, `sessioncost guard offline on`,
  or set `SESSIONCOST_OFFLINE=1`. This guarantees zero outbound network requests across the live guard, price updates,
  and self-updates.
- Without offline mode, there are two automatic outbound checks. **New version:** at most once a day, SessionCost asks
  `pypi.org` for its own newest version number, so your agent can tell you when one is out. Nothing about you or your
  chats is sent; "turn token tips off" stops it too. **Package age:** when the agent installs a public package, the guard
  checks its release age on `pypi.org` or `registry.npmjs.org`. Installs using private/custom registries
  (`--index-url`, `--registry`, `.npmrc`, `pip.conf`, `uv.toml`, `pyproject.toml`, etc.) and scoped npm packages (`@org/pkg`) are skipped automatically so internal package
  names are never sent to public registries. To disable release-age lookups alone: `sessioncost guard fresh-releases off`.

More: **[SECURITY.md](SECURITY.md)** (local file & network access summary) · **[Threat model](docs/security/THREAT-MODEL.md)** · **[Privacy and security](https://kish21.github.io/sessioncost-help/reference/privacy/)**.

## More

- [Uninstall SessionCost](https://kish21.github.io/sessioncost-help/start/uninstall/) — run `sessioncost uninstall` in a terminal to remove SessionCost and LiveGuard cleanly in one go
- [Which agents, and how exact](https://kish21.github.io/sessioncost-help/reference/agents/)
- [How the money is counted](https://kish21.github.io/sessioncost-help/reference/money/)
- [Fix a problem](https://kish21.github.io/sessioncost-help/help/fix-a-problem/), including updating

_MIT license · made by [kish21](https://github.com/kish21)_
