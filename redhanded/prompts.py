"""Everything the agent is told."""

from .agent import tool

SYSTEM = """You are a careful Python developer who works on a bug report in a project you don't know yet.
You are in the project folder. The project is installed and its tests run with `python -m pytest`.
Look at code before you change it. Read only the parts you need, and keep commands short."""

CATCH = """<report>
{issue}
</report>

First catch the bug. The fix comes later.

1. Find the code that the report is about.
2. Write a new test file next to the project's other tests, named test_*.py, that shows the bug. Use the public
   functions the way the reporter does. Check the behaviour the report asks for, and nothing that you made up.
   If the report describes several cases, test each of them.
3. Run it. It must fail now, because of the bug, and it must pass once the bug is fixed.

Don't try out fixes. As soon as your test fails for the right reason, call `submit_test`."""

HUNT = """Nobody has reported a bug yet. Find one in {where}.

Read the code and compare what it does with what its documentation, its names and its sister functions promise.
Think of the inputs that people forget: empty, zero, negative, very long, one item, two at the same time.
Try your suspicions out with small scripts. A real bug gives a wrong result or a crash for a normal user.
Don't hand in questions of taste, and don't fix anything yet.

When you have one, write a new test file next to the project's other tests, named test_*.py, that fails because of
it and would pass if the code were right. Then call `submit_bug`."""

FIX = """The bug is caught. Now fix it.

Find the cause and repair it there, not only for the values in your test: think of the other inputs and places
that have the same problem. Keep the change small and in the style of the code around it. Don't change tests.
Run your test and the project's tests for the code you touched. Then call `submit_fix`."""

CROSS = """Another developer read the same report, without seeing your work, and wrote this test in {path}.
It fails with your fix:

<test>
{code}
</test>

<output>
{output}
</output>

Your fix is probably incomplete. Find out what it misses, and improve it so that both tests pass.
The file is in the project folder now. Then call `submit_fix` again.
If this test is wrong and no correct fix could pass it, leave your fix as it is and stop calling tools."""

PLAIN = """<report>
{issue}
</report>

Fix this bug.

1. Find the code that the report is about.
2. Write a script or a test that shows the bug.
3. Find the cause and repair it there, not only for one input: think of the other inputs and places that have the
   same problem. Keep the change small and in the style of the code around it.
4. Run your script again, and the project's tests for the code you touched.

When you are sure that the bug is fixed, call `done`."""

SUBMIT_TEST = tool(
    "submit_test",
    "Hand in the test that catches the bug. It is run on a clean copy of the project, where it has to fail.",
    path="The new test file",
    shows="One sentence: what the test shows",
)
SUBMIT_BUG = tool(
    "submit_bug",
    "Report a bug that you found, with a test that catches it. The test is run on a clean copy of the project.",
    title="A short title, as for a GitHub issue",
    report="What goes wrong, a small example, and what should happen instead, with the reason",
    path="The new test file",
    shows="One sentence: what the test shows",
)
SUBMIT_FIX = tool(
    "submit_fix",
    "Hand in the fix. It is checked on a clean copy of the project with your test and the project's own tests.",
    summary="What was wrong and what you changed, in two or three plain sentences",
    outdated_tests="Existing tests that demand the wrong behaviour from the report, separated by commas. Normally empty.",
)
DONE = tool("done", "Say that the bug is fixed.", summary="What was wrong and what you changed")
