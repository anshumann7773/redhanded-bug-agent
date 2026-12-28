"""The command line.

redhanded fix owner/name#12          fix an issue on GitHub
redhanded fix . --report bug.md      fix a bug in a local project
redhanded hunt . --where src/parser  look for a bug that nobody reported
redhanded watch owner/name           wait for new issues with the label "bug" and fix them
"""

import argparse
import os
import re
import sys
import time
from pathlib import Path

from .case import PROVEN, UNSOLVED, Case, Detective, Issue
from .github import GitHub, describe
from .llm import Model
from .project import prepare
from .sandbox import Sandbox

COLOURS = {"red": 31, "green": 32, "yellow": 33, "grey": 90, "bold": 1}


def main():
    parser = argparse.ArgumentParser(
        prog="redhanded", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    fix = commands.add_parser("fix", help="fix a reported bug")
    fix.add_argument("target", help="owner/name#number, or a folder together with --report")
    fix.add_argument("--report", type=Path, help="a text file with the bug report; its first line is the title")
    hunt = commands.add_parser("hunt", help="look for a bug that nobody reported")
    hunt.add_argument("target", help="owner/name or a folder")
    hunt.add_argument("--where", default="the project's main code", help="the file or folder to look at")
    watch = commands.add_parser("watch", help="fix new issues as they come in")
    watch.add_argument("target", help="owner/name")
    watch.add_argument("--label", default="bug")
    watch.add_argument("--every", type=int, default=300, help="seconds between two looks")
    for command in (fix, hunt, watch):
        command.add_argument("--pull-request", action="store_true", help="open a draft pull request for a proven fix")
        command.add_argument("--save", type=Path, default=Path("cases"), help="folder for the case files")
    options = parser.parse_args()
    on_github = re.fullmatch(r"\w[\w.-]*/[\w.-]+(#\d+)?", options.target) and not Path(options.target).is_dir()
    if options.pull_request and not on_github:
        parser.error("--pull-request needs a repository on GitHub, written as owner/name")
    if options.pull_request and not os.environ.get("GITHUB_TOKEN"):
        parser.error("--pull-request needs a GITHUB_TOKEN")
    try:
        {"fix": run_fix, "hunt": run_hunt, "watch": run_watch}[options.command](options)
    except (RuntimeError, OSError) as error:
        sys.exit(paint("red", str(error)))
    except KeyboardInterrupt:
        sys.exit(130)


def run_fix(options):
    on_github = re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)", options.target)
    if on_github:
        repo, number = on_github[1], int(on_github[2])
        issue = GitHub().issue(repo, number)
        work(repo, options, issue, number)
    elif options.report:
        title, _, body = options.report.read_text().strip().partition("\n")
        work(options.target, options, Issue(title.strip("# "), body.strip(), options.target))
    else:
        sys.exit("Give an issue as owner/name#number, or a folder and --report file.")


def run_hunt(options):
    work(options.target, options)


def run_watch(options):
    github = GitHub()
    done = set(github.open_issues(options.target, options.label))
    print(f"Watching {options.target} for new issues labelled {options.label!r}. {len(done)} old ones are left alone.")
    while True:
        time.sleep(options.every)
        try:
            issues = github.open_issues(options.target, options.label)
        except RuntimeError as error:  # GitHub may be back at the next look
            print(paint("red", str(error)))
            continue
        for number, issue in issues.items():
            if number not in done:
                done.add(number)
                try:
                    work(options.target, options, issue, number)
                except RuntimeError as error:  # one bad case must not end the watch
                    print(paint("red", str(error)))


def work(source: str, options, issue: Issue | None = None, number: int | None = None):
    print(paint("bold", issue.title if issue else f"Looking for a bug in {options.where}"))
    print(paint("grey", "Preparing the project ..."))
    project = prepare(source)
    detective = Detective(Model(), lambda: Sandbox(project.image), project.pytest, on_event=show)
    case = detective.solve(issue) if issue else detective.hunt(project.name, options.where)
    options.save.mkdir(parents=True, exist_ok=True)
    path = options.save / f"{re.sub(r'[^a-z0-9]+', '-', case.issue.title.lower()).strip('-')[:60] or 'case'}.json"
    case.save(path)
    report(case)
    print(paint("grey", f"Case file: {path}"))
    if options.pull_request and case.verdict == PROVEN:
        print("Pull request:", GitHub().open_pull_request(source, case, number))


def show(event: dict):
    """One line for each step."""
    kind = event["kind"]
    if kind == "stage":
        print(paint("bold", f"\n{'Second agent: ' if event['who'] == 'second' else ''}{event['name'].capitalize()}"))
    elif kind == "tool":
        args = event["args"]
        what = args.get("command") or f"edit {args.get('path')}"
        print(paint("grey", "  " + what.strip().splitlines()[0][:110]))
    elif kind == "hand_in":
        print(
            paint("green", "  accepted") if event["accepted"] else paint("red", "  " + event["reason"].splitlines()[0])
        )
    elif kind == "judge" and not event["answer"]:
        print(paint("yellow", f"  reviewer: {event['why']}"))
    elif kind == "cross":
        print(
            paint("green", "  The fix passes the second test.")
            if event["passed"]
            else paint("red", "  The second test still fails.")
        )


def report(case: Case):
    colour = {PROVEN: "green", UNSOLVED: "red"}.get(case.verdict, "yellow")
    print("\n" + paint(colour, case.verdict.upper()) + "  " + case.reason)
    if case.fix:
        print("\n" + case.fix)
        print(describe(case))


def paint(colour: str, text: str) -> str:
    return f"\033[{COLOURS[colour]}m{text}\033[0m" if sys.stdout.isatty() else text


if __name__ == "__main__":
    main()
