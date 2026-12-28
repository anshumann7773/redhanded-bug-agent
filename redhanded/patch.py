"""Takes a git diff apart, so that every piece of a fix can be checked alone."""

import re
from dataclasses import dataclass


@dataclass
class FileDiff:
    path: str
    head: str
    hunks: list[str]

    @property
    def text(self) -> str:
        return self.head + "".join(self.hunks)


def split(diff: str) -> list[FileDiff]:
    files = []
    for block in re.split(r"(?m)^(?=diff --git )", diff):
        if not block.startswith("diff --git "):
            continue
        head, *hunks = re.split(r"(?m)^(?=@@ )", block)
        first = head.splitlines()[0]
        path = first.rsplit(" b/", 1)[-1].strip('"')
        files.append(FileDiff(path, head, hunks))
    return files


def join(files: list[FileDiff]) -> str:
    return "".join(f.text for f in files)


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    folders = path.split("/")[:-1]
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
        or any(folder in ("test", "tests", "testing") for folder in folders)
    )


def source_only(diff: str) -> str:
    """The part of a diff that changes the program, without tests and leftovers."""
    keep = (".py", ".pyi", ".pyx", ".c", ".h", ".cpp", ".js", ".ts", ".toml", ".cfg", ".json", ".yaml", ".yml")
    return join([f for f in split(diff) if not is_test(f.path) and _keeps(f, keep)])


def _keeps(file: FileDiff, endings: tuple[str, ...]) -> bool:
    is_new = "\nnew file mode" in file.head
    # A new file in the top folder is nearly always a scratch script of the agent.
    return not (is_new and "/" not in file.path) and (not is_new or file.path.endswith(endings))


def without_hunk(files: list[FileDiff], file: int, hunk: int) -> str:
    """The same diff with one hunk left out."""
    kept = []
    for i, f in enumerate(files):
        hunks = [h for j, h in enumerate(f.hunks) if (i, j) != (file, hunk)]
        if hunks:
            kept.append(FileDiff(f.path, f.head, hunks))
    return join(kept)


def names_touched(files: list[FileDiff]) -> list[str]:
    """The functions and classes that a diff changes, as far as git names them."""
    names = []
    for hunk in (h for f in files for h in f.hunks):
        for name in re.findall(r"(?m)^(?:@@.*@@|[ +-])\s*(?:async )?(?:def|class) (\w+)", hunk):
            if len(name) > 3 and not name.startswith("__") and name not in names:
                names.append(name)
    return names
