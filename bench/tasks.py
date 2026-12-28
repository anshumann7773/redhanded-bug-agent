"""Picks the bug reports for the benchmark and writes them to bench/tasks.json.

Source: SWE-rebench leaderboard (nebius/SWE-rebench-leaderboard on Hugging Face, CC BY 4.0), real GitHub issues
with the fix that the maintainers merged, their tests, and a Docker image of the project.
"""

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

from redhanded import patch

DATA = "https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard/resolve/main/data/test-00000-of-00001.parquet"
SINCE = "2026-01"
THEN = "2025-07"  # when all of those are done, the benchmark goes on with these
# I improved Redhanded after looking at these cases, so they can't show any more how good it is.
SEEN = set(Path(__file__).with_name("seen.txt").read_text().split())


def main():
    rows = pd.read_parquet(sys.argv[1] if len(sys.argv) > 1 else DATA)
    tasks = [task for row in rows.itertuples() if (task := pick(row))]
    # At most two tasks per project, so that none counts too much. The order is random but always the same.
    tasks.sort(key=lambda task: (task["created"] < SINCE, hashlib.sha256(task["id"].encode()).hexdigest()))
    per_project, chosen = Counter(), []
    for task in tasks:
        per_project[task["project"]] += 1
        if per_project[task["project"]] <= 2 and task["id"] not in SEEN:
            chosen.append(task)
    Path(__file__).with_name("tasks.json").write_text(json.dumps(chosen, indent=1, ensure_ascii=False))
    print(f"{len(rows)} reports, {len(tasks)} fit the rules, {len(chosen)} chosen")


def pick(row) -> dict | None:
    if str(row.created_at)[:7] < THEN:
        return None
    source = patch.split(patch.source_only(row.patch))
    lines = sum(len(re.findall(r"(?m)^[+-]", hunk)) for f in source for hunk in f.hunks)
    # Bugs with a small repair in Python code. New features and rebuilds are a different job.
    if not source or any(not f.path.endswith(".py") for f in source) or len(source) > 3 or lines > 60:
        return None
    if any("new file mode" in f.head for f in source) or len(row.problem_statement) < 200:
        return None
    if row.interface:  # the hidden tests use a new name that the report doesn't mention
        return None
    command = row.install_config["test_cmd"]
    if "pytest" not in command:
        return None
    if not re.search(r"\.py\b", command):
        # Older reports name no test files, which would run the whole test suite.
        files = re.findall(r"(?m)^diff --git a/\S+ b/(\S+)$", row.test_patch)
        tests = [f for f in files if re.search(r"(^|/)(test_[^/]*|[^/]*_tests?)\.py$", f)]
        if not tests:
            return None
        command = " ".join([command, *tests])
    title, _, body = row.problem_statement.strip().partition("\n")
    return {
        "id": row.instance_id,
        "project": row.repo,
        "created": str(row.created_at)[:10],
        "title": title.strip("# "),
        "body": body.strip(),
        "image": row.docker_image,
        "their_fix": row.patch,
        "their_tests": row.test_patch,
        "test_command": command,
        "must_turn_green": list(row.FAIL_TO_PASS),
        "must_stay_green": list(row.PASS_TO_PASS),
    }


if __name__ == "__main__":
    main()
