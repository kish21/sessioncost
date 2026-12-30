---
name: sessioncost
description: '(SessionCost 1.2.12) See where this chat''s tokens went and fix the waste, in plain words. Use for any question about tokens or what a chat cost, /sessioncost (fix|week|insights|totals), or: "show my report", "fix it", "fix my token waste", "add all the rules", "do I need all of these rules?", "undo the fix", "write a handover", "continue from handover", "turn token tips on/off", "warn me at 150k tokens", "how was my week?", "show my insights", "compare my agents", "show my totals", or anything else about SessionCost (budget, prices, MCP, status, version, help, uninstall).'
---

# SessionCost: where did this session's tokens go?

Run SessionCost, which came with this plugin, on the current session. It reads the session's log on this machine and
writes an HTML report. It uses no AI model and sends nothing anywhere (only `prices update`, when the user asks for
it, fetches SessionCost's price list).

## Steps

1. Run this from the project folder of the current session (one command, nothing else):

   ```
   <run> last --brief
   ```

   `<run>` is SessionCost's starter in this plugin's root folder: two folders above this SKILL.md (in Claude Code
   `${CLAUDE_PLUGIN_ROOT}`; in Codex or Cursor use the full path of that folder). Windows: `run.cmd`, run as
   `& "<folder>\run.cmd"` in PowerShell or `"<folder>/run.cmd"` in bash. Mac or Linux: `sh "<folder>/run.sh"`. Use
   `<run>` for every command in this skill. It finds Python by itself and fetches one through uv when there is none:
   never look for Python, `py` or uv yourself.

   Every SessionCost command writes to `~/.sessioncost` in the user's home folder. If your commands run in a sandbox
   that cannot write there (Codex does), ask for permission to run outside it on the FIRST try of each command: a
   try inside the sandbox only fails.

   Run each command once. It finishes in seconds but can take up to a minute: if it is still running, wait for it and
   read its output; never start it again, and never run it a second time to check. If it says SessionCost needs
   Python, or that it could not write to its folder (`~/.sessioncost`), your sandbox stopped it: ask the user once
   for permission and run the same command again with it. If it fails again, or it lists what the user can install,
   show the user the lines it printed and stop. Do not try other ways or other folders.

   Only `week`, `insights` and `totals` can take minutes the first time (they read every chat). Give them the longest
   time limit you have. If one was stopped, run it again: it goes on from where it was.

2. It prints a short "What SessionCost is doing:" block, a `Top fix:` line, then `Report: <path>`. Reply with only: that
   block and the `Top fix:` line exactly as printed, in a code block; then "The full report: <path>" (the path as a clickable link, on its own
   line), then "(if it did not open by itself, click the path)". Add no other summary: the report has every number, and
   text in this chat is re-sent with every later message. Do not say it is open (some agents, Cursor for example,
   cannot open a browser) and do not offer to open it. Only if the user says it did not open, open the file with the
   system's default opener (`start "" <path>` on Windows, `open <path>` on macOS, `xdg-open <path>` on Linux).

   Only if the user asks for the numbers in the chat, run it again without `--brief` and show the printed summary
   exactly as printed, in a code block.

## Fix it for me

Every command below also comes in plain words (shown first): the user never has to type it. When you tell the user
how to do one of these, give the words to say first and the command in brackets.

- Only when the user asks to fix the waste ("fix my token waste", or "/sessioncost fix"), run
  `<run> fix --preview` and show its output as printed, then end with: Say "fix it"
  (or "fix 1 and 3") to apply these. Only after they say so, run `<run> fix -y` (add
  `--only <ids>` when they chose some of them) and show what it prints. Never run `fix -y` without it.
- If it says a file was not changed (it does not parse, for example), tell the user and stop there: never edit that
  file yourself, not even to repair it, unless the user asks you to in their own words.
- "/sessioncost fix learn" with nothing after it: write both lines yourself from this chat (what wasted tokens, one
  line; one rule that prevents it, one line), show them, and ask one question: "Record this rule?". Only after their
  yes, run `<run> fix learn "<what happened>" --rule "<the rule>"`. Never ask the
  user to write the lines.
- If what it prints asks you to write a handover, write it yourself in the file it names: the goal, what is done,
  files changed, tests run, what is next, and the "Other token waste" section it asks for (run the `fix learn` line
  it gives for each new one). Show it in your reply, then tell the user to start a new chat and say "continue from
  handover" there.
- "add all the rules" (or "/sessioncost fix rules"): run `<run> fix rules --preview --agent <agent>` (`claude-code`,
  `codex`, `cursor`, `antigravity` or `copilot`: the one you are), show its output as printed, then end with: Say
  "yes, add the rules". Only after they say so, run the same command with `-y` in place of `--preview`
  and show what it prints.
- "do I need all of these rules?": run the same preview and answer in two or three plain sentences: which ones would
  have helped in their recent chats (the output says so), that the rest are cheap prevention, and your advice for this
  project. To add only some, use `--only <ids>`; add nothing without their yes.
- "clean up my rules" (or "/sessioncost fix rules --trim"): run `<run> fix rules --trim --preview`, show its output as
  printed and, if lines can go, end with: Say "yes, clean them up". Only after they say so, run it with `-y` in place
  of `--preview`. It touches only SessionCost's own lines that are there twice.
- "undo the fix" (or "/sessioncost fix --undo"): run `<run> fix --undo` and show
  the lines it prints.
- "turn token tips on", "... off" or "are token tips on?" (or "/sessioncost fix auto on", "... off" or "... auto"
  alone): run `<run> fix auto on`,
  `... fix auto off` or `... fix auto` and show the line it prints. While it is on, a SessionCost to-do list can
  arrive with the user's message: follow the instructions that come with it. If a line says hooks were added, tell
  the user in plain words to restart that agent (in Codex: and to trust SessionCost's hooks once: in the app, Settings > Hooks, then Trust; in a terminal, `/hooks`),
  because no tip can show before that. Right after turning it on, ask once:
  "A handover is offered when a chat passes 200k tokens. Keep 200k, or another number, like 1m?" If they give a number, run
  `<run> fix long-chat <number>` (for example 1m) and show the line it prints.
- "warn me at 150k tokens" (or "/sessioncost fix long-chat <number>"): run
  `<run> fix long-chat <number>` and show the line it prints.
- "open the fresh chat for me", "stop opening the fresh chat" or "is the fresh chat on?" (or "/sessioncost fix
  fresh-chat on", "... off" or "... fresh-chat" alone): run `<run> fix fresh-chat on`, `... off` or `... fresh-chat`
  and show the line it prints.
- "set my budget to $5", "clear my budget" or "what is my budget?" (or "/sessioncost fix budget 5", "... off" or
  "... budget" alone): run `<run> fix budget 5`, `... fix budget off` or
  `... fix budget` and show the line it prints.
- "fix it" after a SessionCost 💡 line: follow the instructions that came with that line.
- "write a handover", in a chat of any length: run `<run> fix write-handover --agent <agent>` (the one you are, as
  above) and do what it prints. The file belongs in the project, where it says, never in a temporary folder.
- When the user says "continue from handover": run `<run> fix --handover`. It prints
  the handover file's path; read that file and carry on from its "what is next". Older handovers are in
  NEXT-SESSION-archive.md next to it: read that only if the user asks.
- "delete old handovers" (or "/sessioncost fix handover-archive --delete"): run `<run> fix handover-archive` and
  show the line it prints, then ask: "Delete these older handovers? The newest one stays." Only after their yes, run
  `<run> fix handover-archive --delete` and show what it prints.

## Weekly summary

- "show my weekly summary", "how was my week?" (or "/sessioncost week"): run `<run> week` and show its printed
  summary as printed, in a code block, plus the report path as a clickable link. Add `--project .`, `--week YYYY-Www`,
  `--days N`, or `--open` when the user asks for this project, a specific week, a custom window, or to open it.

## What a new chat costs before you say a word

- "check my startup tokens", "what does a new chat cost here?" (or "/sessioncost startup"): run
  `<run> startup --project . --agent claude-code` and show what it prints, as printed, in a code block
  (`--agent <name>` for another agent).

## Insights across all sessions and agents

- "show my insights", "open my insights", "compare my agents", "insights across all sessions" (or "/sessioncost insights"):
  run `<run> insights` (add `--days N`, `--project .`, `--agent <name>`, `--all`, or `--open` when asked
  for a window like 7 days, this project, one agent, all time, or to open it) to build `~/.sessioncost/reports/insights.html`.
  Show the clickable path and write a concise narrative (headline spend/waste, top saving, safety status, trend)
  strictly from the tool's output — never read raw session logs. SessionCost uses no AI model and sends nothing anywhere.

## Totals, project budgets & CSV

- "show my totals", "spend by project", "how much did I spend this month?" (or "/sessioncost totals"): run `<run> totals`
  (add `--project .`, `--team <name>`, `--days N`, `--open`, or `--csv <file>` / `--csv-group project` when asked to
  filter, open, or export CSV) and show the printed summary and clickable report path.
- "set a $50 monthly budget for <project>", "show my project budgets": run `<run> totals budget <project> 50` (add
  `--team <name>` when given) or `<run> totals budget` alone.

## Prices

- "show my prices" (or "/sessioncost prices"): run `<run> prices` and show its output as printed, in a code
  block.
- When the user asks for cloud provider, tier, or region pricing (e.g. "use batch pricing", "price with Bedrock US",
  "Vertex regional pricing"), add `--provider direct|bedrock|vertex|azure`, `--tier standard|batch|priority|flex|fast`,
  and/or `--region global|us|eu|regional` to `<run> last` or `<run> fix`.
- When the user gives their own prices in their words (for example "Opus: 4 input, 20 output"), run
  `<run> prices set <model> --input 4 --output 20` (add `--cache-read R` and
  `--cache-write W` only when they gave those) and show the lines it prints. Use the model name as the report or
  `prices` shows it. Prices are US dollars per million tokens: if they gave another unit, ask before converting.
- "/sessioncost prices import <file>": run `<run> prices import <file>` (a .csv with
  the columns model, input, output, cache_read, cache_write, or a .json) and show what it prints.
- "/sessioncost prices team <file>" or "... team off": run `<run> prices team <file>`
  (or `team off`) and show what it prints.
- Only when the user asks to update the prices ("update the prices", or "/sessioncost prices update"), run
  `<run> prices update` and show what it prints. It goes online for the
  list; never run it by yourself.

## Old reports, updates

- An "Old reports: ..." line: show it as printed and ask nothing. Only when the user asks to delete or clean old
  reports ("delete my old reports", or "/sessioncost clean"), run `<run> clean` and show the line it
  prints.
- Only when the user asks to update SessionCost ("update SessionCost", or "/sessioncost update"), run
  `<run> update`, show its output as printed, then tell the user to restart the agent. Never re-run the `irm | iex`
  or `curl | sh` installer to update (LiveGuard blocks piped shell scripts). If updating via `pip install -U sessioncost`
  right after a new release while LiveGuard is on, LiveGuard may pause once for a fresh release (`fresh_release`) — that
  is expected; the user can confirm it or run the command in their own terminal.
- When the user asks to remove or uninstall SessionCost: never run it yourself (it asks a question only a person can
  answer in a terminal). Tell them to type this in a terminal (PowerShell, Terminal), not in the chat, with the real
  folder: Windows `& "<folder>\run.cmd" uninstall`, Mac or Linux `sh "<folder>/run.sh" uninstall`. It removes
  SessionCost and LiveGuard cleanly in one go (hooks, skills, plugins, editor extensions, package, and old backups;
  add `--backup` to keep a copy first).
- "set up MCP", "show MCP config" (or "/sessioncost mcp config"): run `<run> mcp config` and show the JSON snippet.
- "sessioncost status", "what is SessionCost doing?": run `<run> status` and show its output as printed.
- Only when the user asks which version they have ("which version do I have?", or "/sessioncost version"), run
  `<run> version` and show its output as printed, adding no advice of your own (add
  `--all` only when they ask for every copy).
- Only when the user asks to turn the report after each answer on or off ("turn the report after each answer off",
  or "/sessioncost auto off"), run
  `<run> auto on` or `... auto off` and show the line it prints. It is on by default.
- All of these take the same fallbacks as step 1.

## Help

- When the user asks for SessionCost's help ("show me the SessionCost help", "what can SessionCost do?", or
  "/sessioncost help"), run `<run> help` and show its output as printed, as a quote
  block. If the guard already put that list in this chat for this message, show it from there and run nothing.
- When the user asks how to do something with SessionCost ("how do I stop the pop-ups?", "how do I see my
  tokens?"), answer in one to three lines: what to say in the chat (or the command to type), from this skill or that
  list. If you are not sure, say so and point to the guide, https://kish21.github.io/sessioncost-help/ . Never
  make up a command.

## Never

- Never read the session log or the HTML report into the conversation. Both are large; reading them would cost more
  tokens than the session you are measuring.
- Never run `--json` unless the user asks for the raw numbers, and then show only the part they asked about.
- Never estimate costs yourself. The tool's numbers are the answer.
- Never delete reports unless the user asked for it.
- If the user says they are on a subscription plan (Claude Pro or Max, a ChatGPT plan), add `--subscription` so money
  is labelled API-equivalent.
