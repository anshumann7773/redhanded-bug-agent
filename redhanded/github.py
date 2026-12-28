"""Reads issues from GitHub and opens pull requests there."""

import os
import subprocess
import tempfile
from pathlib import Path

import httpx

from .case import PROVEN, Case, Issue

API = "https://api.github.com"


class GitHub:
    def __init__(self, token: str | None = None):
        self.token = token or os.environ.get("GITHUB_TOKEN", "")

    def issue(self, repo: str, number: int) -> Issue:
        return _as_issue(repo, self._call("GET", f"/repos/{repo}/issues/{number}"))

    def open_issues(self, repo: str, label: str) -> dict[int, Issue]:
        found = self._call("GET", f"/repos/{repo}/issues", params={"labels": label, "state": "open", "per_page": 50})
        return {data["number"]: _as_issue(repo, data) for data in found if "pull_request" not in data}

    def open_pull_request(self, repo: str, case: Case, number: int | None = None) -> str:
        """Puts the fix and its tests on a new branch and opens a draft. Nobody but a person merges it."""
        if case.verdict != PROVEN:
            raise ValueError("Only a proven fix becomes a pull request.")
        branch = f"redhanded/{f'issue-{number}' if number else case.witnesses[0].path.rsplit('/', 1)[-1][:-3]}"
        target = self._call("GET", f"/repos/{repo}")["default_branch"]
        with tempfile.TemporaryDirectory() as folder:
            self._git(folder, "clone", "-q", "--depth", "1", f"https://github.com/{repo}.git", ".")
            self._git(folder, "switch", "-q", "-c", branch)
            self._git(folder, "apply", "--whitespace=nowarn", "-", stdin=case.fix)
            for witness in case.witnesses:
                path = Path(folder, witness.path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(witness.code)
            self._git(folder, "add", "-A")
            self._git(folder, "commit", "-q", "-m", f"Fix: {case.issue.title}")
            self._git(folder, "push", "-q", "origin", branch)
        data = {
            "title": f"Fix: {case.issue.title}",
            "head": branch,
            "base": target,
            "draft": True,
            "body": describe(case, number),
        }
        return self._call("POST", f"/repos/{repo}/pulls", json=data)["html_url"]

    def _call(self, method: str, path: str, **more):
        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            answer = httpx.request(method, API + path, headers=headers, timeout=30, **more)
        except httpx.HTTPError as error:
            raise RuntimeError(f"GitHub can't be reached: {error}") from error
        if answer.is_error:
            raise RuntimeError(f"GitHub answered {answer.status_code} for {path}: {answer.json().get('message', '')}")
        return answer.json()

    def _git(self, folder: str, *args: str, stdin: str | None = None):
        # The token goes to git through the environment, so that it never shows up in a list of processes.
        environment = os.environ | {"GIT_TERMINAL_PROMPT": "0", "REDHANDED_TOKEN": self.token}
        helper = '!f() { echo username=x-access-token; echo "password=$REDHANDED_TOKEN"; }; f'
        login = ["-c", "credential.helper=", "-c", f"credential.helper={helper}"] if self.token else []
        done = subprocess.run(
            ["git", *login, *args], cwd=folder, env=environment, input=stdin, capture_output=True, text=True
        )
        if done.returncode:
            raise RuntimeError(f"git {args[0]} failed: {done.stderr.strip()}")


def describe(case: Case, number: int | None = None) -> str:
    """The text of a pull request: what was wrong, and the proof."""
    parts = [case.summary, f"Fixes #{number}." if number else "", "## Proof", case.reason]
    for title, witness in zip(
        ("First test", "Second test, by an agent that never saw the fix"), case.witnesses, strict=False
    ):
        parts.append(
            f"**{title}:** `{witness.path}`. {witness.shows}\n\nBefore the fix:\n\n```\n{witness.failure}\n```"
        )
    parts.append(f"{case.tests_before} existing tests near the changed code passed before and still pass.")
    if case.outdated:
        parts.append(
            "## Please check\n\nThese existing tests fail now, because they expect the behaviour that the report calls "
            "wrong:\n\n" + "\n".join(f"- `{name}`" for name in case.outdated)
        )
    if case.unproven_pieces:
        parts.append(
            "## Not proven\n\nThe tests also pass without these pieces of the change:\n\n"
            + "\n".join(f"```diff\n{piece.rstrip()}\n```" for piece in case.unproven_pieces)
        )
    return "\n\n".join(part for part in parts if part)


def _as_issue(repo: str, data: dict) -> Issue:
    return Issue(data["title"], data["body"] or "", repo, data["html_url"])
