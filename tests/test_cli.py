import httpx
import pytest

from redhanded import cli
from redhanded.judge import Judge
from redhanded.llm import Model, Reply


def run(monkeypatch, *args):
    monkeypatch.setattr("sys.argv", ["redhanded", *args])
    cli.main()


@pytest.mark.parametrize("target", [".", "./project", "tests/shop"])
def test_a_local_folder_cannot_get_a_pull_request(monkeypatch, capsys, target):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    with pytest.raises(SystemExit):
        run(monkeypatch, "fix", target, "--report", "bug.md", "--pull-request")
    assert "needs a repository on GitHub" in capsys.readouterr().err


def test_a_pull_request_needs_a_token(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        run(monkeypatch, "fix", "a/b#1", "--pull-request")
    assert "needs a GITHUB_TOKEN" in capsys.readouterr().err


def test_an_unreachable_server_is_a_message_and_no_traceback(monkeypatch):
    def refuse(*_, **__):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "request", refuse)
    with pytest.raises(SystemExit, match="GitHub can't be reached"):
        run(monkeypatch, "fix", "a/b#1")
    monkeypatch.setattr(httpx, "post", refuse)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with pytest.raises(RuntimeError, match="doesn't answer"):
        Model(url="http://model/v1").ask([])


def test_the_watch_survives_errors(monkeypatch):
    looks = [{1: "old"}, RuntimeError("GitHub is away"), {1: "old", 2: "bad", 3: "good"}, KeyboardInterrupt()]
    worked = []

    def look(*_):
        found = looks.pop(0)
        if isinstance(found, BaseException):
            raise found
        return found

    def work(target, options, issue, number):
        worked.append(number)
        if issue == "bad":
            raise RuntimeError("no model")

    monkeypatch.setattr(cli.GitHub, "open_issues", look)
    monkeypatch.setattr(cli, "work", work)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with pytest.raises(SystemExit):
        run(monkeypatch, "watch", "a/b")
    assert worked == [2, 3]


def test_no_ruling_counts_as_no():
    class Silent:
        def ask(self, *_):
            return Reply("Hm.", "", [], {})

    assert Judge(Silent()).is_outdated("issue", "fix", "tests") == (False, "The reviewer gave no ruling.")
