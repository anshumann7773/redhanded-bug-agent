"""One bug report, from the first look to the verdict.

1. Catch   The agent writes a test that fails because of the bug.
2. Fix     The same agent repairs the code until its test passes. If it finds
           out that its test was wrong, it may correct the test, which is
           then examined again like a new one.
3. Cross   A second agent, which knows nothing of the first, catches the bug
           again from the report alone. The fix must pass that test too.
4. Audit   Every piece of the fix is taken out once. If all tests still pass
           without it, the report says that nothing proves this piece.

Only a fix that passes both tests is called proven. If old tests demand the bug itself, a fix may break them, but only
when a reviewer agrees, and the case lists them. All tests run in fresh
containers, started by this file and not by the model.
"""

import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import patch, prompts
from .agent import Agent, Stage, clip
from .judge import Judge
from .llm import Model
from .pytest_runner import TestRun, run_tests, tests_near
from .sandbox import Sandbox, quote

PROVEN = "proven"  # passes both tests, and breaks no old test, except those listed in `outdated`
ONE_WITNESS = "one witness"  # passes its own test, the second agent didn't confirm it
UNSOLVED = "unsolved"


@dataclass
class Issue:
    title: str
    body: str
    project: str = ""
    link: str = ""

    @property
    def text(self) -> str:
        return clip(f"{self.title}\n\n{self.body}", 9000)


@dataclass
class Witness:
    """A test that fails on the code as it is, because of the bug."""

    path: str
    code: str
    failure: str
    shows: str


@dataclass
class Case:
    issue: Issue
    verdict: str = UNSOLVED
    reason: str = ""
    fix: str = ""
    first_fix: str = ""  # the fix before the second witness was asked
    summary: str = ""
    witnesses: list[Witness] = field(default_factory=list)
    outdated: list[str] = field(default_factory=list)  # existing tests that expect the bug
    unproven_pieces: list[str] = field(default_factory=list)
    tests_before: int = 0  # existing tests nearby that passed before, and still do
    tokens: int = 0
    turns: int = 0
    seconds: float = 0
    events: list[dict] = field(default_factory=list)

    def save(self, path: Path):
        path.write_text(json.dumps(self, default=vars, indent=1, ensure_ascii=False))


class Detective:
    def __init__(
        self,
        model: Model,
        new_box: Callable[[], Sandbox],
        pytest: str = "python -m pytest",
        on_event: Callable[[dict], None] = lambda event: None,
        turns: int = 70,
    ):
        self.model = model
        self.new_box = new_box
        self.pytest = pytest
        self.on_event = on_event
        self.turns = turns
        self.judge = Judge(model)

    def solve(self, issue: Issue) -> Case:
        """Works on a bug report."""
        return self._work(issue, lambda agent: self._catch(agent, "first"))

    def hunt(self, project: str, where: str) -> Case:
        """Looks for a bug that nobody reported, then goes on as if the agent's report had come from a user."""
        return self._work(Issue("No bug found", "", project), lambda agent: self._find(agent, where))

    def _work(self, issue: Issue, catch: Callable[[Agent], Witness | None]) -> Case:
        started = time.time()
        self.case = case = Case(issue)
        self.before: dict[str, TestRun] = {}
        with self.new_box() as box:
            agent = Agent(self.model, box, prompts.SYSTEM, self._logger("first"))
            self._solve(agent, catch(agent))
            self._count(agent)
        case.tokens += self.judge.new_tokens
        case.seconds = round(time.time() - started)
        return case

    def _solve(self, agent: Agent, first: Witness | None):
        case = self.case
        if not first:
            case.reason = "No test could be written that fails because of this bug."
            return
        case.witnesses.append(first)
        if not self._fix(agent, prompts.FIX):
            case.reason = "The bug was caught, but no fix passed the checks."
            return
        case.first_fix = case.fix
        first_fix = case.fix, case.summary, case.outdated, case.tests_before, case.witnesses[0]
        case.verdict = ONE_WITNESS

        second = self._second_witness()
        if not second:
            case.reason = "The fix passes its own test. A second agent could not catch the bug, so nothing confirms it."
        else:
            case.witnesses.append(second)
            if self._cross_examine(agent, second):
                case.verdict = PROVEN
                case.reason = "Two tests, written apart from each other, failed before the fix and pass after it."
            else:
                case.fix, case.summary, case.outdated, case.tests_before, case.witnesses[0] = first_fix
                case.reason = "The fix passes its own test, but not the test of a second agent."
        self._audit()

    # 1. Catch

    def _catch(self, agent: Agent, who: str) -> Witness | None:
        prompt = prompts.CATCH.format(issue=self.case.issue.text)
        return self._get_test(
            agent, who, prompt, prompts.SUBMIT_TEST, lambda args, code, failure: self._is_fair(code, failure)
        )

    def _is_fair(self, code: str, failure: str) -> tuple[bool, str]:
        return self.judge.is_fair_test(self.case.issue.text, code, failure)

    def _find(self, agent: Agent, where: str) -> Witness | None:
        def is_bug(args: dict, code: str, failure: str) -> tuple[bool, str]:
            title, report = args.get("title", ""), args.get("report", "")
            answer = self.judge.is_real_bug(f"{title}\n\n{report}", code, failure)
            self.case.issue = Issue(title, report, self.case.issue.project)
            return answer

        return self._get_test(agent, "first", prompts.HUNT.format(where=where), prompts.SUBMIT_BUG, is_bug)

    def _get_test(self, agent: Agent, who: str, prompt: str, finish: dict, review: Callable) -> Witness | None:
        """Lets the agent work until it hands in a test that fails on the original code, for the right reason."""
        found: list[Witness] = []

        def check(args: dict) -> str | None:
            path = args.get("path", "").removeprefix("./").removeprefix(agent.box.workdir + "/")
            if path.startswith("/") or not path.rsplit("/", 1)[-1].startswith("test_") or not path.endswith(".py"):
                return "Give the path of a test_*.py file inside the project folder."
            if agent.box.run(f"git cat-file -e {quote('HEAD:' + path)}").code == 0:
                return "This file already exists in the project. Put your test in a new file of its own."
            code = agent.box.read(path)
            if not code:
                return f"There is no file {path}."
            witness, refusal = self._examine(
                who, path, code, args.get("shows", ""), lambda code, failure: review(args, code, failure)
            )
            if witness:
                found.append(witness)
            return refusal or None

        # What is left of the turns goes to the fix.
        agent.run(Stage("catch", prompt, finish, check, self.turns * 2 // 3, last_call=True))
        return found[0] if found else None

    def _examine(self, who: str, path: str, code: str, shows: str, review: Callable) -> tuple[Witness | None, str]:
        """A test counts if it fails on untouched code, twice, for the right reason. Otherwise says why not."""
        with ThreadPoolExecutor() as pool:
            run, again = pool.map(lambda _: self._run_clean("", {path: code}, [path]), range(2))
        if not run.tests or run.named("error"):
            return None, f"The test doesn't run on the original code:\n{clip(run.output, 2500)}"
        if not run.named("failed"):
            return None, (
                "The test passes on the original code, so it doesn't catch the bug. "
                f"(It ran on a clean copy of the project.)\n{clip(run.output, 1500)}"
            )
        if run.tests != again.tests:
            return None, "The test gives different results when it runs twice. Make it reliable."
        failure = clip("\n\n".join(run.messages[name] for name in sorted(run.named("failed"))), 3000)
        fair, why = review(code, failure)
        self._log(who, "judge", question="Does this test catch the bug?", answer=fair, why=why)
        if not fair:
            return None, f"A reviewer looked at the test and its failure: {why}"
        return Witness(path, code, failure, shows), ""

    # 2. Fix

    def _fix(self, agent: Agent, prompt: str, more: Witness | None = None) -> bool:
        def check(args: dict) -> str | None:
            fix = patch.source_only(agent.box.diff())
            if not fix:
                return "You haven't changed any source file yet. Changes in tests don't count."
            own = self.case.witnesses[0]
            code = agent.box.read(own.path)
            if code and code != own.code:
                # The agent may correct its own test, but the new one has to pass the same examination.
                own, refusal = self._examine("first", own.path, code, own.shows, self._is_fair)
                if not own:
                    return f"You changed your test, and it doesn't catch the bug any more. {refusal}"
            tests = {w.path: w.code for w in (own, more) if w}
            run = self._run_clean(fix, tests, list(tests))
            if not run.all_passed:
                return (
                    "With your fix, on a clean copy of the project, the tests that catch the bug still fail:\n"
                    f"{clip(run.output, 3000)}\n\nRepair your fix. If your own test in {own.path} is wrong, correct "
                    "that file. It must still fail on the original code because of the bug."
                )
            broken = self._broken_by(fix)
            claimed = [name.strip() for name in args.get("outdated_tests", "").split(",") if name.strip()]
            open_ = {name: text for name, text in broken.items() if not any(_same_test(c, name) for c in claimed)}
            if open_:
                listing = "\n\n".join(f"{name}\n{clip(text, 900)}" for name, text in list(open_.items())[:4])
                return (
                    f"{len(open_)} existing tests passed before your change and fail now:\n\n{listing}\n\n"
                    "Repair your fix. Only if such a test demands exactly what the bug report calls wrong, "
                    "name it in `outdated_tests`."
                )
            if broken:
                listing = "\n\n".join(f"{name}\n{clip(text, 1200)}" for name, text in list(broken.items())[:4])
                fair, why = self.judge.is_outdated(self.case.issue.text, clip(fix, 3000), listing)
                self._log("first", "judge", question="Do these old tests expect the bug?", answer=fair, why=why)
                if not fair:
                    return f"A reviewer doesn't agree that these tests are outdated: {why}"
            self.case.witnesses[0] = own
            self.case.fix = fix
            self.case.summary = args.get("summary", "")
            self.case.outdated = sorted(broken)
            return None

        turns = self.turns // 3 if more else self.turns - agent.turns
        return agent.run(Stage("fix", prompt, prompts.SUBMIT_FIX, check, turns, last_call=True))

    def _broken_by(self, fix: str) -> dict[str, str]:
        """Existing tests near the changed files that passed before the fix and don't pass after it."""
        files = patch.split(fix)
        with self.new_box() as box:
            near = tests_near(box, [f.path for f in files], patch.names_touched(files))
            for path in near:
                if path not in self.before:
                    self.before[path] = run_tests(box, [path], timeout=90, pytest=self.pytest)
        # A test file that is too slow or can't run here says nothing about the fix.
        near = [path for path in near if self.before[path].named("passed")]
        if not near:
            self.case.tests_before = 0
            return {}
        with self.new_box() as box:
            box.apply(fix)
            broken, held = {}, 0
            for path in near:
                after = run_tests(box, [path], timeout=120, pytest=self.pytest)
                for name in self.before[path].named("passed"):
                    if after.tests.get(name) in ("passed", "skipped"):
                        held += 1
                    else:
                        broken[f"{path}::{name.rsplit('::', 1)[-1]}"] = after.messages.get(name) or after.output[-800:]
        self.case.tests_before = held
        return broken

    # 3. Cross-examine

    def _second_witness(self) -> Witness | None:
        with self.new_box() as box:
            agent = Agent(self.model, box, prompts.SYSTEM, self._logger("second"))
            witness = self._catch(agent, "second")
            self._count(agent)
        return witness

    def _cross_examine(self, agent: Agent, second: Witness) -> bool:
        if second.path == self.case.witnesses[0].path:
            second.path = second.path.removesuffix(".py") + "_second.py"
        run = self._run_clean(self.case.fix, {second.path: second.code}, [second.path])
        self._log("harness", "cross", passed=run.all_passed, output=clip(run.output, 3000))
        if run.all_passed:
            return True
        agent.box.write(second.path, second.code)
        prompt = prompts.CROSS.format(path=second.path, code=clip(second.code, 5000), output=clip(run.output, 3000))
        return self._fix(agent, prompt, more=second)

    # 4. Audit

    def _audit(self):
        """Finds pieces of the fix that no test needs."""
        files = patch.split(self.case.fix)
        pieces = [(i, j) for i, f in enumerate(files) for j in range(len(f.hunks))]
        if len(pieces) < 2:
            return
        tests = {w.path: w.code for w in self.case.witnesses}
        with ThreadPoolExecutor(2) as pool:
            runs = pool.map(lambda p: self._run_clean(patch.without_hunk(files, *p), tests, list(tests)), pieces[:12])
            for (i, j), run in zip(pieces, runs, strict=False):
                if run.all_passed:
                    self.case.unproven_pieces.append(f"{files[i].path}\n{files[i].hunks[j]}")
        self._log("harness", "audit", pieces=len(pieces), unproven=len(self.case.unproven_pieces))

    # Helpers

    def _run_clean(self, fix: str, tests: dict[str, str], paths: list[str]) -> TestRun:
        with self.new_box() as box:
            if not box.apply(fix):
                return TestRun(output="The change can't be applied to a clean copy of the project.")
            for path, code in tests.items():
                box.write(path, code)
            return run_tests(box, paths, timeout=120, pytest=self.pytest)

    def _count(self, agent: Agent):
        self.case.tokens += agent.new_tokens
        self.case.turns += agent.turns

    def _logger(self, who: str) -> Callable[..., None]:
        return lambda kind, **data: self._log(who, kind, **data)

    def _log(self, who: str, kind: str, **data):
        event = {"at": round(time.time()), "who": who, "kind": kind, **data}
        self.case.events.append(event)
        self.on_event(event)


def _same_test(claimed: str, name: str) -> bool:
    """`tests/test_a.py::TestB::test_c[1]`, `test_c[1]` and `test_c` all mean the same test here."""
    wanted, actual = claimed.rsplit("::", 1)[-1], name.rsplit("::", 1)[-1]
    return wanted == actual or wanted == actual.split("[", 1)[0]
