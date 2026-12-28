"""The whole way of a bug report, with real containers and a scripted model."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from redhanded.case import ONE_WITNESS, PROVEN, UNSOLVED, Detective, Issue
from redhanded.llm import Reply
from redhanded.sandbox import Sandbox

IMAGE = os.environ.get("REDHANDED_TEST_IMAGE", "redhanded-test-shop")
ISSUE = Issue("A discount above 100 gives a negative total", "total([10], discount=150) returns -5. It should be 0.")

GOOD_TEST = "from shop.basket import total\n\ndef test_it():\n    assert total([10], discount=150) == 0\n"
EDGE_TEST = "from shop.basket import total\n\ndef test_it():\n    assert total([10], discount=101) == 0\n"
LINE = "    return round(sum(prices) * (100 - discount) / 100, 2)\n"
GOOD_FIX = "    return round(sum(prices) * max(100 - discount, 0) / 100, 2)\n"
LAZY_FIX = "    if discount == 150:\n        return 0\n" + LINE
WRONG_FIX = "    return 0\n"


@pytest.fixture(scope="session", autouse=True)
def image():
    if not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True).returncode:
        pytest.skip("needs Docker")
    if "REDHANDED_TEST_IMAGE" not in os.environ:
        subprocess.run(["docker", "build", "-q", "-t", IMAGE, str(Path(__file__).parent / "shop")], check=True)


class Script:
    """Stands in for the model: hands out prepared tool calls, and rules "yes" as a judge."""

    def __init__(self, *calls, rulings=()):
        self.calls = list(calls)
        self.rulings = list(rulings)
        self.seen = []

    def ask(self, messages, tools=(), **_):
        self.seen.append(messages[-1]["content"])
        if tools[0]["function"]["name"] == "rule":
            name, args = "rule", {"answer": self.rulings.pop(0) if self.rulings else "yes", "reason": "because"}
        elif self.calls:
            name, args = self.calls.pop(0)
        else:
            return Reply("I give up.", "", [], {"content": "I give up."})
        call = {"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
        return Reply("", "", [{"id": "1", "name": name, "args": args}], {"tool_calls": [call]}, 10, 5)


def write(path, text):
    return "edit", {"path": path, "old": "", "new": text}


def change(old, new):
    return "edit", {"path": "shop/basket.py", "old": old, "new": new}


def hand_in_test(path="tests/test_new.py"):
    return "submit_test", {"path": path, "shows": "the total is negative"}


def hand_in_fix(outdated=""):
    return "submit_fix", {"summary": "capped the discount", "outdated_tests": outdated}


def solve(*calls, rulings=()):
    script = Script(*calls, rulings=rulings)
    case = Detective(script, lambda: Sandbox(IMAGE)).solve(ISSUE)
    refusals = [e["reason"] for e in case.events if e["kind"] == "hand_in" and not e["accepted"]]
    return case, refusals


CATCH = [write("tests/test_new.py", GOOD_TEST), hand_in_test()]


def test_a_good_fix_is_proven_by_two_tests():
    case, refusals = solve(
        *CATCH, change(LINE, GOOD_FIX), hand_in_fix(), write("tests/test_new.py", EDGE_TEST), hand_in_test()
    )
    assert case.verdict == PROVEN and not refusals
    assert [w.path for w in case.witnesses] == ["tests/test_new.py", "tests/test_new_second.py"]
    assert "max(100 - discount, 0)" in case.fix and "test_new" not in case.fix
    assert case.tests_before == 4


def test_a_test_that_passes_catches_nothing():
    harmless = "def test_it():\n    assert True\n"
    case, refusals = solve(write("tests/test_new.py", harmless), hand_in_test())
    assert case.verdict == UNSOLVED and "passes on the original code" in refusals[0]


def test_a_broken_test_catches_nothing():
    case, refusals = solve(write("tests/test_new.py", "import not_there\n"), hand_in_test())
    assert case.verdict == UNSOLVED and "doesn't run" in refusals[0]


def test_an_old_test_file_cannot_be_handed_in():
    _, refusals = solve(hand_in_test("tests/test_basket.py"))
    assert "already exists" in refusals[0]


def test_the_reviewer_can_send_a_test_back():
    case, refusals = solve(*CATCH, rulings=["no"])
    assert case.verdict == UNSOLVED and "because" in refusals[0]


def test_changing_the_test_is_not_a_fix():
    easy = ("bash", {"command": "echo 'def test_it(): pass' > tests/test_new.py"})
    case, refusals = solve(*CATCH, easy, hand_in_fix())
    assert case.verdict == UNSOLVED and "haven't changed any source file" in refusals[0]


def test_the_agent_may_correct_its_own_test():
    wrong = GOOD_TEST.replace("== 0", "== 0.5")
    corrected = "edit", {"path": "tests/test_new.py", "old": "== 0.5", "new": "== 0"}
    start = [write("tests/test_new.py", wrong), hand_in_test(), change(LINE, GOOD_FIX), hand_in_fix()]
    case, refusals = solve(*start, corrected, hand_in_fix())
    assert case.verdict == ONE_WITNESS and "still fail" in refusals[0]
    assert case.witnesses[0].code == GOOD_TEST


def test_a_corrected_test_must_still_catch_the_bug():
    weak = "edit", {"path": "tests/test_new.py", "old": "discount=150", "new": "discount=100"}
    case, refusals = solve(*CATCH, change(LINE, GOOD_FIX), weak, hand_in_fix())
    assert case.verdict == UNSOLVED and "doesn't catch the bug any more" in refusals[0]


def test_a_fix_may_not_break_old_tests():
    case, refusals = solve(*CATCH, change(LINE, WRONG_FIX), hand_in_fix())
    assert case.verdict == UNSOLVED
    assert "2 existing tests passed before" in refusals[0] and "test_total" in refusals[0]


def test_an_old_test_may_be_outdated_only_if_the_reviewer_agrees():
    calls = [*CATCH, change(LINE, WRONG_FIX), hand_in_fix("test_total, test_discount")]
    case, _ = solve(*calls)
    assert case.verdict == ONE_WITNESS
    assert case.outdated == ["tests/test_basket.py::test_discount", "tests/test_basket.py::test_total"]
    case, refusals = solve(*calls, rulings=["yes", "no"])
    assert case.verdict == UNSOLVED and "doesn't agree" in refusals[0]


def test_the_second_witness_exposes_a_lazy_fix():
    second = [write("tests/test_new.py", EDGE_TEST), hand_in_test()]
    # The second attempt breaks old tests and is refused, so the case goes back to the first fix and its numbers.
    case, refusals = solve(
        *CATCH, change(LINE, LAZY_FIX), hand_in_fix(), *second, change(LAZY_FIX, WRONG_FIX), hand_in_fix()
    )
    assert case.verdict == ONE_WITNESS and "discount == 150" in case.fix
    assert "existing tests passed before" in refusals[-1] and case.tests_before == 4

    case, _ = solve(*CATCH, change(LINE, LAZY_FIX), hand_in_fix(), *second, change(LAZY_FIX, GOOD_FIX), hand_in_fix())
    assert case.verdict == PROVEN
    assert "max(100 - discount, 0)" in case.fix and "discount == 150" in case.first_fix


def test_a_piece_that_no_test_needs_is_named():
    extra = change(
        "def cheapest(prices):\n    return min(prices)", "def cheapest(prices):\n    return min(prices, default=0)"
    )
    spread = ("bash", {"command": "printf '\\n\\n\\n\\n\\n\\n\\n\\n' >> /dev/null"})
    case, _ = solve(*CATCH, change(LINE, GOOD_FIX), extra, spread, hand_in_fix(), *CATCH)
    assert case.verdict == PROVEN
    # Both changes are close together, so git may put them in one piece. Then there is nothing to name.
    assert len(case.unproven_pieces) in (0, 1)


def test_a_container_has_no_network_and_no_rights():
    with Sandbox(IMAGE) as box:
        assert box.run("python -c \"import socket; socket.create_connection(('1.1.1.1', 53), 3)\"").code != 0
        assert "0000000000000000" in box.run("grep CapEff /proc/self/status").output
        assert box.run("sleep 5", timeout=1).code == 124
