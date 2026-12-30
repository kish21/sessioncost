"""The steps for the user's agent to write a handover, in any chat: `sessioncost fix write-handover` ("write a handover")
and the end of a fix in a long chat. SessionCost writes no file in the project itself: it says where and what."""
from __future__ import annotations

import argparse
import os

from . import fresh_chat
from .fixer import ON_TOP, _q, run_cmd
from .fixer_plan import handover_unignored
from .fixer_store import handover_file, known, project_path


def steps(agent: str, project) -> str:
    where = project.as_posix()
    out = [f"Handover: write it now at the top of {handover_file(project).as_posix()} under a heading with today's date (a new "
           f"file if there is none; {ON_TOP}): the goal, what is done, files "
           "changed, tests run, what is next. Show it in your reply, then tell the user to start a new chat "
           "and say \"continue from handover\" there." + fresh_chat.handover_words(agent, where)]
    if handover_unignored(project):      # the agent's own edit: SessionCost writes no file here (owner, 2026-11-23)
        from .handover_archive import IGNORE_LINE
        out.append(f"So the handover and its archive are not committed: with your own file-edit tool, add the line "
                   f"{IGNORE_LINE} to {(project / '.gitignore').as_posix()} (keep everything already in it; a new file if "
                   "there is none).")
    out.append("In the same handover, add a short section \"Other token waste in this chat\": what cost tokens in "
               "this chat that SessionCost does not know yet. It knows: " + "; ".join(known()) + ". Leave out "
               "anything on that list, except what you already recorded in this chat with `fix learn`: list that "
               "here too, and do not run it again. For each new one (at most three), run "
               f"`{run_cmd()} fix learn \"<what happened, one line>\" --rule \"<one rule that prevents it, one line>\" "
               f"--agent {agent} --project {_q(where)}`; SessionCost keeps it and offers the rule in "
               "every project from then on. No new waste: write \"none\" and run nothing.")
    return "\n".join(out)


def main(argv: list[str], newest_agent) -> int:
    ap = argparse.ArgumentParser(prog="sessioncost fix write-handover",
                                 description="Print the steps for your agent to write a handover of this chat, short or long.")
    ap.add_argument("--project", help="project folder (default: the current folder)")
    ap.add_argument("--agent", help="the agent that writes it (default: the agent of this project's newest chat)")
    args = ap.parse_args(argv)
    project = project_path(args.project or os.getcwd())
    print(steps(args.agent or newest_agent(project) or "claude-code", project))
    return 0
