"""Runs pytest in a sandbox and says what happened to each test."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .sandbox import Sandbox, quote

REPORT = "/tmp/redhanded-report.xml"
TEST_FILES = "'*test*.py'"


@dataclass
class TestRun:
    __test__ = False  # not a test class, whatever its name says

    tests: dict[str, str] = field(default_factory=dict)  # test name -> passed, failed, error or skipped
    messages: dict[str, str] = field(default_factory=dict)  # why a test failed
    output: str = ""

    def named(self, status: str) -> set[str]:
        return {name for name, s in self.tests.items() if s == status}

    @property
    def all_passed(self) -> bool:
        return bool(self.named("passed")) and not self.named("failed") and not self.named("error")


def run_tests(box: Sandbox, paths: list[str], timeout: int = 300, pytest: str = "python -m pytest") -> TestRun:
    files = " ".join(quote(path) for path in paths)
    done = box.run(
        f"rm -f {REPORT}; {pytest} -q --color=no --tb=short -p no:cacheprovider --junitxml={REPORT} {files}",
        timeout=timeout,
    )
    report = box.read(REPORT)
    run = read_report(report) if report else TestRun()
    run.output = done.output
    return run


def read_report(xml: str) -> TestRun:
    run = TestRun()
    try:
        root = ET.fromstring(re.sub(r"&#x[0-9A-Fa-f]+;", "?", xml))
    except ET.ParseError:
        return run
    for case in root.iter("testcase"):
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        status = "passed"
        for kind, word in (("skipped", "skipped"), ("failure", "failed"), ("error", "error")):
            found = case.find(kind)
            if found is not None:
                status = word
                if word != "skipped":
                    run.messages[name] = (found.text or found.get("message") or "").strip()
        # A test can be listed twice, once for its body and once for its clean-up. The worse one counts.
        order = ["passed", "skipped", "failed", "error"]
        run.tests[name] = max(status, run.tests.get(name, "passed"), key=order.index)
    return run


def tests_near(box: Sandbox, changed: list[str], names: list[str] = (), limit: int = 8) -> list[str]:
    """The existing test files that most likely exercise the changed files and the functions `names` in them."""
    listed = box.run(f"git ls-files {TEST_FILES}").output.splitlines()
    tests = [t for t in listed if re.search(r"(^|/)test[^/]*\.py$|_tests?\.py$", t)]
    scores = dict.fromkeys(tests, 0)
    for path in changed:
        parts = path.removesuffix(".py").removesuffix("/__init__").split("/")
        stem = parts[-1].strip("_")
        if len(stem) < 2:
            continue
        for test in tests:
            name = test.rsplit("/", 1)[-1].removesuffix(".py")
            if name.removeprefix("test").removesuffix("_test").strip("_") == stem:
                scores[test] += 10
            elif stem in name:
                scores[test] += 4
            scores[test] += 2 * (len(parts) > 1 and f"/{parts[-2]}/" in f"/{test}")
        for test, count in _mentions(box, stem).items():
            if test in scores:
                scores[test] += min(count, 5)
    for name in names[:6]:
        for test, count in _mentions(box, name).items():
            if test in scores:
                scores[test] += min(count, 8)
    best = sorted((t for t in tests if scores[t] > 0), key=lambda t: (-scores[t], t))
    return best[:limit]


def _mentions(box: Sandbox, word: str) -> dict[str, int]:
    hits = box.run(f"git grep -c -w -e {quote(word)} -- {TEST_FILES}").output
    found = {}
    for line in hits.splitlines():
        path, _, count = line.rpartition(":")
        if count.isdigit():
            found[path] = int(count)
    return found
