"""Grades a fix with the maintainers' own tests, which no agent ever sees."""

import re
from collections.abc import Callable

from redhanded.sandbox import Sandbox


def grade(task: dict, fix: str, new_box: Callable[[], Sandbox]) -> dict:
    with new_box() as box:
        if not box.apply(fix):
            return {"right": False, "why": "the fix can't be applied"}
        paths = re.findall(r"(?m)^diff --git a/\S+ b/(\S+)$", task["their_tests"])
        for path in paths:  # their version of the test files wins
            box.run(f"git checkout -q HEAD -- '{path}' 2>/dev/null || rm -f '{path}'")
        if not box.apply(task["their_tests"]):
            return {"right": False, "why": "the hidden tests can't be applied"}
        result = box.run(task["test_command"], timeout=900)
    passed, failed = set(), set()
    for line in result.output.splitlines():
        status, _, rest = line.partition(" ")
        # The dataset cuts test names at the first space, so this does the same.
        if status in ("PASSED", "XFAIL"):
            passed.add(rest.split(" ", 1)[0])
        elif status in ("FAILED", "ERROR"):
            failed.add(rest.split(" ", 1)[0])
    passed -= failed
    red = [t for t in task["must_turn_green"] if t not in passed]
    broken = [t for t in task["must_stay_green"] if t not in passed]
    return {"right": not red and not broken, "still_red": red[:10], "broken": broken[:10], "why": ""}
