"""The agent to compare with: same model, same tools, same number of turns, but nobody checks its "done"."""

import time

from redhanded import patch, prompts
from redhanded.agent import Agent, Stage


def solve(model, new_box, issue, turns: int, on_event) -> dict:
    started, events = time.time(), []

    def log(kind, **data):
        event = {"at": round(time.time()), "who": "plain", "kind": kind, **data}
        events.append(event)
        on_event(event)

    with new_box() as box:
        agent = Agent(model, box, prompts.SYSTEM, log)
        stage = Stage("fix", prompts.PLAIN.format(issue=issue.text), prompts.DONE, lambda args: None, turns)
        says_done = agent.run(stage)
        fix = patch.source_only(box.diff())
    return {
        "says_fixed": says_done and bool(fix),
        "fix": fix,
        "tokens": agent.new_tokens,
        "turns": agent.turns,
        "seconds": round(time.time() - started),
        "events": events,
    }
