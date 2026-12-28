"""The questions that code can't answer, asked to the model in a fresh conversation.

`is_fair_test` and `is_real_bug` can only make things stricter: the test has already failed, as it must. `is_outdated`
can allow something: that a fix breaks old tests which demand the bug. Those tests are always listed in the result.
No ruling counts as no.
"""

from .agent import tool
from .llm import Model

RULE = tool("rule", "Give your ruling.", reason="One or two sentences", answer="yes or no")

FAIR = """A bug report, and a test that somebody wrote to show the bug. The test fails on the current code.

<report>
{issue}
</report>

<test>
{code}
</test>

<failure>
{failure}
</failure>

Does the test fail because of the reported bug, and would it pass once the bug is fixed the way the report asks?
Answer no if it fails for another reason (a mistake in the test, a missing package, no network), or if it demands
something the report doesn't ask for, such as a name, a message or a format that somebody made up.
Call `rule`."""

REAL = """Somebody read the code of a project, claims to have found a bug, and wrote a test for it that fails.

<claim>
{issue}
</claim>

<test>
{code}
</test>

<failure>
{failure}
</failure>

Would the maintainers agree that this is a bug? It has to go against the project's own documentation, the names in
the code, or what similar code in the project does, and it has to matter to a normal user. Answer no if it is a
question of taste, a missing feature, a misuse of the code, or if the test is wrong. Call `rule`."""

OUTDATED = """A bug report, a fix for it, and existing tests that passed before the fix and fail with it.

<report>
{issue}
</report>

<fix>
{fix}
</fix>

<broken>
{broken}
</broken>

Do these tests demand exactly the behaviour that the report calls wrong, so that any correct fix has to break them?
Answer no if a better fix could keep them passing. Call `rule`."""


class Judge:
    def __init__(self, model: Model):
        self.model = model
        self.new_tokens = 0

    def is_fair_test(self, issue: str, code: str, failure: str) -> tuple[bool, str]:
        return self._rule(FAIR.format(issue=issue, code=code, failure=failure))

    def is_real_bug(self, issue: str, code: str, failure: str) -> tuple[bool, str]:
        return self._rule(REAL.format(issue=issue, code=code, failure=failure))

    def is_outdated(self, issue: str, fix: str, broken: str) -> tuple[bool, str]:
        return self._rule(OUTDATED.format(issue=issue, fix=fix, broken=broken))

    def _rule(self, question: str) -> tuple[bool, str]:
        for _ in range(3):
            reply = self.model.ask([{"role": "user", "content": question}], [RULE])
            self.new_tokens += reply.new_tokens
            for call in reply.calls:
                answer = str((call["args"] or {}).get("answer", "")).strip().lower()
                if answer.startswith(("yes", "no")):
                    return answer.startswith("yes"), str(call["args"].get("reason", ""))
        return False, "The reviewer gave no ruling."
