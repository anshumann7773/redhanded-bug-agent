"""A throwaway Docker container in which the agent works.

The agent runs commands that a language model wrote, so a container gets no
network, no extra rights, limited memory and nothing from the host.
"""

import subprocess
import uuid
from dataclasses import dataclass


@dataclass
class Result:
    code: int
    output: str


class Sandbox:
    def __init__(self, image: str, workdir: str = "/testbed", memory: str = "4g", cpus: float = 2):
        self.workdir = workdir
        self.name = f"redhanded-{uuid.uuid4().hex[:12]}"
        _docker(
            "run", "-d", "--rm", "--init", "--name", self.name,
            "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "512", "--memory", memory, "--cpus", str(cpus),
            "-w", workdir, "--entrypoint", "sleep", image, "infinity",
        )  # fmt: skip
        self.run("git config --global --add safe.directory '*'")
        self.base = self.run("git rev-parse HEAD").output.strip()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)

    def run(self, command: str, timeout: int = 120, stdin: str | None = None) -> Result:
        # `timeout` runs inside the container, so a hanging command dies there too.
        full = ["docker", "exec", "-i", "-w", self.workdir, self.name]
        full += ["timeout", "-k", "5", str(timeout), "bash", "-lc", command]
        try:
            done = subprocess.run(full, input=(stdin or "").encode(), capture_output=True, timeout=timeout + 30)
        except subprocess.TimeoutExpired:
            return Result(124, f"(stopped after {timeout} seconds)")
        output = (done.stdout + done.stderr).decode(errors="replace")
        if done.returncode in (124, 137):
            output += f"\n(stopped after {timeout} seconds)"
        return Result(done.returncode, output)

    def read(self, path: str) -> str | None:
        done = subprocess.run(["docker", "exec", "-w", self.workdir, self.name, "cat", "--", path], capture_output=True)
        return done.stdout.decode(errors="replace") if done.returncode == 0 else None

    def write(self, path: str, content: str) -> Result:
        return self.run(f'mkdir -p -- "$(dirname -- {quote(path)})" && cat > {quote(path)}', stdin=content)

    def diff(self) -> str:
        """Everything that changed since the start, new files included."""
        return self.run(
            f"git add -A -N . && git -c core.quotepath=off diff --no-color --no-ext-diff --ignore-submodules=dirty {self.base}"
        ).output

    def apply(self, patch: str) -> bool:
        if not patch.strip():
            return True
        return self.run("git apply --whitespace=nowarn -", stdin=patch).code == 0


def quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def _docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"docker {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()
