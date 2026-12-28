"""Turns a repository into a Docker image in which its tests can run."""

import hashlib
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

WORKDIR = "/testbed"
DOCKERFILE = """FROM python:{python}
WORKDIR {workdir}
COPY . .
RUN {install}
RUN pip install -q pytest
RUN git config --global --add safe.directory '*' && git reset -q --hard && git clean -fdq
"""
# Projects name their test packages differently. An unknown extra is only a warning for pip.
INSTALL = "pip install -q -e '.[test,tests,testing,dev]' || pip install -q -e . || true"


@dataclass
class Project:
    name: str
    image: str
    pytest: str = "python -m pytest"


def prepare(source: str) -> Project:
    """`source` is a folder or `owner/name` on GitHub. Only committed files count."""
    local = Path(source).expanduser()
    url = str(local.resolve()) if local.is_dir() else f"https://github.com/{source}.git"
    name = local.resolve().name if local.is_dir() else source
    with tempfile.TemporaryDirectory() as folder:
        _run("git", "clone", "-q", "--depth", "1", f"file://{url}" if local.is_dir() else url, folder)
        config_file = Path(folder, ".redhanded.toml")
        config = tomllib.loads(config_file.read_text()) if config_file.exists() else {}
        text = DOCKERFILE.format(
            python=config.get("python", "3.12"), workdir=WORKDIR, install=config.get("install", INSTALL)
        )
        dockerfile = Path(folder, ".git", "redhanded.Dockerfile")
        dockerfile.write_text(text)
        image = "redhanded-" + hashlib.sha256(url.encode()).hexdigest()[:12]
        _run("docker", "build", "-q", "-t", image, "-f", str(dockerfile), folder)
    return Project(name, image, config.get("pytest", "python -m pytest"))


def _run(*command: str):
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"{' '.join(command[:2])} failed:\n{done.stderr.strip()[-3000:]}")
