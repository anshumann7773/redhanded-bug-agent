"""Runs the benchmark. Stop it at any time: finished tasks are kept and skipped the next time.

python bench/run.py plain redhanded --tasks 30
"""

import argparse
import json
import re
import subprocess
import time
import traceback
from pathlib import Path

import jail
import plain
from grade import grade

from redhanded.case import PROVEN, UNSOLVED, Detective, Issue
from redhanded.llm import Model
from redhanded.sandbox import Sandbox

HERE = Path(__file__).parent


Box = Sandbox


def fetch(image: str):
    subprocess.run(["docker", "pull", "-q", image], capture_output=True, check=True)


def remove(image: str):
    subprocess.run(["docker", "rmi", "-f", image], capture_output=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("arms", nargs="*", help="plain and/or redhanded; none only checks which tasks can be used")
    parser.add_argument("--tasks", type=int, default=1000, help="only the first N")
    parser.add_argument("--only", help="ids that contain this text")
    parser.add_argument("--share", default="0/1", help="i/n: take every n-th task, starting with i")
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--extra", type=json.loads, default={}, help="more fields for the model, as JSON")
    parser.add_argument("--jail", action="store_true", help="work without Docker, see jail.py")
    options = parser.parse_args()
    global Box, fetch, remove
    if options.jail:
        Box, fetch, remove = jail.Jail, jail.pull, jail.remove

    share, shares = map(int, options.share.split("/"))
    tasks = json.loads((HERE / "tasks.json").read_text())[: options.tasks][share::shares]
    for task in tasks:
        if options.only and options.only not in task["id"]:
            continue
        if not options.arms:
            print(task["id"], usable(task, options.out), flush=True)
        missing = [arm for arm in options.arms if not (options.out / arm / f"{task['id']}.json").exists()]
        if missing and usable(task, options.out):
            for arm in missing:
                try:
                    run(arm, task, options)
                except Exception:
                    # Not saved, so the next start tries this one again.
                    print(f"{arm} {task['id']} broke off:\n{traceback.format_exc()}", flush=True)
        remove(task["image"])


def open_box(image: str) -> Sandbox:
    box = Box(image)
    # Some images of the dataset start with conda's own Python, where the project isn't installed.
    box.run("[ -d /opt/conda/envs/testbed ] && sed -i 's/^conda activate base$/conda activate testbed/' ~/.bashrc")
    return box


def usable(task: dict, out: Path) -> bool:
    """A task counts only if the maintainers' fix passes here, no fix at all fails, and the fix can't be looked up."""
    path = out / "tasks" / f"{task['id']}.json"
    if path.exists() and not json.loads(path.read_text())["usable"]:
        return False
    try:
        fetch(task["image"])
    except Exception as error:
        print(task["id"], "no image:", str(error)[-200:], flush=True)
        return False
    if not path.exists():

        def new_box():
            return open_box(task["image"])

        theirs = grade(task, task["their_fix"], new_box)
        nothing = grade(task, "", new_box)
        with new_box() as box:
            newer = box.run("git log --all --not HEAD --oneline").output.strip()
        state = {
            "usable": theirs["right"] and not nothing["right"] and not newer,
            "theirs": theirs,
            "nothing": nothing,
            "newer_commits": newer[:500],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=1))
    return json.loads(path.read_text())["usable"]


def run(arm: str, task: dict, options):
    model = Model(extra=options.extra)
    issue = Issue(task["title"], task["body"], task["project"], link(task))
    started = time.time()

    def show(event):
        what = event.get("args") or event.get("why") or event.get("name") or event.get("text") or ""
        print(f"  {time.time() - started:5.0f}s {event['who']:9} {event['kind']:8} {str(what)[:150]!r}", flush=True)

    def new_box():
        return open_box(task["image"])

    print(f"{arm} {task['id']}", flush=True)
    if arm == "plain":
        result = plain.solve(model, new_box, issue, turns=70, on_event=show)
        result["grade"] = grade(task, result["fix"], new_box)
    else:
        case = Detective(model, new_box, on_event=show).solve(issue)
        result = vars(case) | {"says_fixed": case.verdict == PROVEN, "grade": grade(task, case.fix, new_box)}
        # What the same agent would have claimed with its own test only.
        result["first_says_fixed"] = case.verdict != UNSOLVED
        result["first_grade"] = result["grade"] if case.first_fix == case.fix else grade(task, case.first_fix, new_box)
    result["id"] = task["id"]
    path = options.out / arm / f"{task['id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, default=vars, indent=1, ensure_ascii=False))
    print(
        f"{arm} {task['id']}: says fixed: {result['says_fixed']}, right: {result['grade']['right']}, {result['seconds']} s\n",
        flush=True,
    )


def link(task: dict) -> str:
    number = re.search(r"-(\d+)(?:_interface)?$", task["id"]).group(1)
    return f"https://github.com/{task['project']}/pull/{number}"


if __name__ == "__main__":
    main()
