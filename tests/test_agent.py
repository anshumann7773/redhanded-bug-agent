import copy
import json

import httpx
import pytest

from redhanded.agent import Agent, Stage, edit, tool
from redhanded.case import PROVEN, Case, Issue, Witness
from redhanded.github import GitHub, describe
from redhanded.llm import Model
from redhanded.sandbox import Result


class Folder:
    """A sandbox that only holds files."""

    def __init__(self, **files):
        self.files = files

    def read(self, path):
        return self.files.get(path)

    def write(self, path, content):
        self.files[path] = content
        return Result(0, "")

    def run(self, command):
        return Result(3, "output of " + command)


def test_an_edit_needs_one_exact_place():
    box = Folder(a="one\ntwo\ntwo\n")
    assert "occurs 0 times" in edit(box, "a", "three", "x")
    assert "occurs 2 times" in edit(box, "a", "two", "x")
    assert "Changed a" in edit(box, "a", "one", "1")
    assert box.files["a"] == "1\ntwo\ntwo\n"


def test_an_edit_creates_but_never_replaces_a_file():
    box = Folder(a="x")
    assert edit(box, "b", "", "new") == "Created b."
    assert "already exists" in edit(box, "a", "", "new") and box.files["a"] == "x"


def answers(monkeypatch, *replies):
    """Lets the language model answer with prepared HTTP responses."""
    asked, left = [], list(replies)

    def post(url, json, **_):
        asked.append(copy.deepcopy(json))
        status, data = left.pop(0)
        return httpx.Response(status, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return asked


def says(text="", name=None, arguments="{}"):
    calls = [{"id": "7", "type": "function", "function": {"name": name, "arguments": arguments}}] if name else []
    message = {"role": "assistant", "content": text, "tool_calls": calls}
    return 200, {"choices": [{"message": message}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}


def work(check=lambda args: None, turns=5):
    agent = Agent(Model(url="http://model/v1"), Folder(), "system", lambda kind, **data: None)
    return agent, agent.run(Stage("s", "go", tool("done", "Finish", word="A word"), check, turns))


def test_the_loop_runs_tools_until_the_work_is_accepted(monkeypatch):
    asked = answers(
        monkeypatch, says(name="bash", arguments='{"command": "ls"}'), says(name="done", arguments='{"word": "a"}')
    )
    agent, ok = work()
    assert ok and agent.new_tokens == 4
    assert asked[1]["messages"][-1] == {"role": "tool", "tool_call_id": "7", "content": "output of ls\n(exit code 3)"}


def test_a_refusal_goes_back_to_the_model(monkeypatch):
    done = says(name="done", arguments='{"word": "a"}')
    asked = answers(monkeypatch, done, done)
    reasons = ["Not good enough.", None]
    _, ok = work(check=lambda args: reasons.pop(0))
    assert ok and asked[1]["messages"][-1]["content"].startswith("Not accepted. Not good enough.")


def test_the_loop_survives_bad_calls(monkeypatch):
    asked = answers(
        monkeypatch,
        says(name="bash", arguments="{oops"),
        says(name="bash"),
        says(name="fly"),
        says("hm"),
        says("hm"),
        says("hm"),
    )
    _, ok = work(turns=9)
    assert not ok
    replies = [m["content"] for m in asked[-1]["messages"] if m["role"] == "tool"]
    assert (
        "not valid JSON" in replies[0] and "'command' is missing" in replies[1] and "no tool called fly" in replies[2]
    )


def test_near_the_end_only_handing_in_is_left(monkeypatch):
    asked = answers(monkeypatch, *[says(name="bash", arguments='{"command": "ls"}')] * 6)
    agent = Agent(Model(url="http://model/v1"), Folder(), "system", lambda kind, **data: None)
    finish = tool("done", "Finish", word="A word")
    assert not agent.run(Stage("s", "go", finish, lambda args: None, 6, last_call=True))
    assert [len(request["tools"]) for request in asked] == [3, 1, 3, 3, 3, 1]


def test_a_reply_with_only_thoughts_can_be_sent_back(monkeypatch):
    thought = {"role": "assistant", "content": None, "reasoning_content": "hm"}
    answers(monkeypatch, (200, {"choices": [{"message": thought}]}))
    assert Model().ask([]).message == {"role": "assistant", "content": "", "reasoning_content": "hm"}


def test_a_busy_model_is_asked_again(monkeypatch):
    answers(monkeypatch, (503, {}), (429, {}), says("hello"))
    assert Model(url="http://model/v1").ask([]).text == "hello"
    answers(monkeypatch, (400, {"error": "bad"}))
    with pytest.raises(RuntimeError, match="refused"):
        Model(url="http://model/v1").ask([])


CASE = Case(
    Issue("Negative total", "..."),
    verdict=PROVEN,
    reason="Two tests agree.",
    summary="Capped the discount.",
    witnesses=[
        Witness("tests/test_a.py", "code", "assert -5 == 0", "It shows it."),
        Witness("tests/test_b.py", "c", "f", "Too."),
    ],
    outdated=["tests/test_old.py::test_x"],
    unproven_pieces=["a.py\n@@ -1 +1 @@\n-a\n+b\n"],
    tests_before=12,
)


def test_a_pull_request_shows_the_proof_and_the_doubts():
    text = describe(CASE, 12)
    for part in ("Fixes #12.", "assert -5 == 0", "tests/test_b.py", "12 existing tests", "test_old.py::test_x", "+b"):
        assert part in text


def test_only_a_proven_fix_becomes_a_pull_request():
    with pytest.raises(ValueError):
        GitHub("token").open_pull_request("a/b", Case(Issue("t", "b")), 1)


def test_pull_requests_are_not_taken_for_issues(monkeypatch):
    found = [
        {"number": 1, "title": "Bug", "body": None, "html_url": "u"},
        {"number": 2, "title": "PR", "body": "", "html_url": "u", "pull_request": {}},
    ]
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(200, json=found))
    assert GitHub("t").open_issues("a/b", "bug") == {1: Issue("Bug", "", "a/b", "u")}


def test_a_case_can_be_saved(tmp_path):
    CASE.save(tmp_path / "case.json")
    assert json.loads((tmp_path / "case.json").read_text())["witnesses"][1]["path"] == "tests/test_b.py"


def test_a_conversation_that_got_too_long_is_cut_and_goes_on(monkeypatch):
    full = 400, {"error": {"message": "request (56092 tokens) exceeds the available context size (56064 tokens)"}}
    asked = answers(monkeypatch, full, says(name="done"))
    agent = Agent(Model(url="http://model/v1"), Folder(), "system", lambda kind, **data: None)
    agent.messages += [{"role": "tool", "tool_call_id": str(n), "content": "x" * 5000} for n in range(4)]
    stage = Stage("s", "go", tool("done", "Finish"), lambda args: None, 5)
    assert agent.run(stage)
    sizes = [len(m["content"]) for m in asked[1]["messages"] if m["role"] == "tool"]
    assert max(sizes[:2]) < 400 and sizes[2:] == [5000, 5000]

    answers(monkeypatch, full, full)
    assert not agent.run(stage)


def test_a_command_that_was_cut_off_counts_as_too_long(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    cut_off = 500, {"error": {"message": "Failed to parse tool call arguments as JSON: missing closing quote"}}
    answers(monkeypatch, *[cut_off] * 4, says(name="done"))
    agent = Agent(Model(url="http://model/v1"), Folder(), "system", lambda kind, **data: None)
    assert agent.run(Stage("s", "go", tool("done", "Finish"), lambda args: None, 5))
