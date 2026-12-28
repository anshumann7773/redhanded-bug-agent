"""A stand-in for Docker on machines that can't run it, such as Google Colab.

Fetches an image from Docker Hub and gives every box its own copy of the project and its own user without any rights.
The rest of the image is shared through hard links, which that user can't write to. launch.py starts the commands and
refuses them the network. Colab allows no mounts either, so there is no /proc in a box. Needs root. It is weaker than
Docker, so use it only on a machine that you throw away.
"""

import itertools
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from redhanded.sandbox import Result, Sandbox, quote

IMAGES = Path("/content/images")
BOXES = Path("/content/boxes")
LAUNCH = Path(__file__).with_name("launch.py")
OWN = ("testbed", "root", "tmp", "var/tmp")  # what a box may change
TYPES = ", ".join(
    f"application/vnd.{kind}+json"
    for kind in (
        "docker.distribution.manifest.v2",
        "docker.distribution.manifest.list.v2",
        "oci.image.manifest.v1",
        "oci.image.index.v1",
    )
)


class Jail(Sandbox):
    count = itertools.count()

    def __init__(self, image: str, workdir: str = "/testbed"):
        self.workdir = workdir
        # Two workers must never get the same user.
        self.user = 100_000 + (os.getpid() % 100_000) * 1000 + next(self.count) % 1000
        self.root = BOXES / str(self.user)
        lower = folder_of(image)
        shutil.rmtree(self.root, ignore_errors=True)
        BOXES.mkdir(parents=True, exist_ok=True)
        _run("cp", "-al", str(lower / "root"), str(self.root))
        for part in OWN:
            # A hard link would let the box change the image itself, so these are real copies.
            shutil.rmtree(self.root / part, ignore_errors=True)
            if (lower / "root" / part).is_dir():
                _run("cp", "-a", str(lower / "root" / part), str(self.root / part))
            else:
                (self.root / part).mkdir(parents=True)
            _run("chown", "-R", "-h", f"{self.user}:{self.user}", str(self.root / part))
        self.env = json.loads((lower / "config.json").read_text()).get("Env") or []
        # This plugin opens a socket when pytest starts, even if it isn't used, and that is forbidden here.
        self.env += ["PYTEST_ADDOPTS=-p no:rerunfailures"]
        self.run("git config --global --add safe.directory '*'")
        self.base = self.run("git rev-parse HEAD").output.strip()

    def _command(self, command: str, timeout: int) -> list[str]:
        full = [sys.executable, str(LAUNCH), str(self.root), str(self.user), "/usr/bin/env", "-i"]
        full += [*self.env, "HOME=/root", "timeout", "-k", "5", str(timeout)]
        return [*full, "bash", "-lc", f"cd {quote(self.workdir)} && {{ {command}\n}}"]

    def run(self, command: str, timeout: int = 120, stdin: str | None = None) -> Result:
        try:
            done = subprocess.run(
                self._command(command, timeout), input=(stdin or "").encode(), capture_output=True, timeout=timeout + 30
            )
        except subprocess.TimeoutExpired:
            return Result(124, f"(stopped after {timeout} seconds)")
        output = (done.stdout + done.stderr).decode(errors="replace")
        if done.returncode in (124, 137):
            output += f"\n(stopped after {timeout} seconds)"
        return Result(done.returncode, output)

    def read(self, path: str) -> str | None:
        done = subprocess.run(self._command(f"cat -- {quote(path)}", 60), capture_output=True)
        return done.stdout.decode(errors="replace") if done.returncode == 0 else None

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


def folder_of(image: str) -> Path:
    return IMAGES / image.replace("/", "_").replace(":", "_")


def pull(image: str):
    """Downloads an image from Docker Hub and unpacks its layers on top of each other."""
    folder = folder_of(image)
    if (folder / "config.json").exists():
        return
    shutil.rmtree(folder, ignore_errors=True)
    root = folder / "root"
    root.mkdir(parents=True)
    name, _, tag = image.removeprefix("docker.io/").partition(":")
    login = f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{name}:pull"
    token = httpx.get(login, timeout=60).raise_for_status().json()["token"]
    web = httpx.Client(
        headers={"Authorization": f"Bearer {token}", "Accept": TYPES}, follow_redirects=True, timeout=600
    )
    address = f"https://registry-1.docker.io/v2/{name}"
    manifest = web.get(f"{address}/manifests/{tag or 'latest'}").raise_for_status().json()
    if "manifests" in manifest:
        digest = next(m["digest"] for m in manifest["manifests"] if m["platform"]["architecture"] == "amd64")
        manifest = web.get(f"{address}/manifests/{digest}").raise_for_status().json()
    config = web.get(f"{address}/blobs/{manifest['config']['digest']}").raise_for_status().json()

    def fetch(digest: str) -> Path:
        file = folder / digest.replace(":", "_")
        with web.stream("GET", f"{address}/blobs/{digest}") as answer, file.open("wb") as out:
            answer.raise_for_status()
            for block in answer.iter_bytes(1 << 20):
                out.write(block)
        return file

    # The same layer can be listed twice (an empty one often is), and must be unpacked in order.
    digests = [layer["digest"] for layer in manifest["layers"]]
    with ThreadPoolExecutor(6) as pool:
        files = dict(zip(dict.fromkeys(digests), pool.map(fetch, dict.fromkeys(digests)), strict=True))
    for file in map(files.get, digests):
        _delete_what_the_layer_deletes(root, file)
        _unpack(file, root)
    for file in files.values():
        file.unlink()
    _run("chmod", "-R", "o-w", str(root))
    _add_devices(root)
    (folder / "config.json").write_text(json.dumps(config.get("config", {})))
    _forget_later_commits(image)


def _forget_later_commits(image: str):
    """Some images hold branches and tags from after the bug. The fix could be looked up there, so they go."""
    with Jail(image) as box:
        if not box.run("git log --all --not HEAD --oneline -1").output.strip():
            return
        box.run(
            "git for-each-ref --no-merged HEAD --format='delete %(refname)' | git update-ref --no-deref --stdin && "
            "rm -f .git/FETCH_HEAD .git/ORIG_HEAD && git reflog expire --expire=now --all && "
            "git gc -q --prune=now",
            timeout=600,
        )
        # Whatever is left over is found by the check in run.py.
        ours = folder_of(image) / "root" / "testbed" / ".git"
        shutil.rmtree(ours)
        _run("cp", "-a", str(box.root / "testbed" / ".git"), str(ours))
        _run("chown", "-R", "-h", "root:root", str(ours))


def remove(image: str):
    shutil.rmtree(folder_of(image), ignore_errors=True)


def _add_devices(root: Path):
    for part in ("proc", "dev/shm"):
        (root / part).mkdir(parents=True, exist_ok=True)
    (root / "dev" / "shm").chmod(0o1777)
    for name, minor in {"null": 3, "zero": 5, "full": 7, "random": 8, "urandom": 9}.items():
        path = root / "dev" / name
        path.unlink(missing_ok=True)
        os.mknod(path, stat.S_IFCHR, os.makedev(1, minor))
        path.chmod(0o666)
    for name in ("cpuinfo", "meminfo"):
        shutil.copyfile(f"/proc/{name}", root / "proc" / name)


def _unpack(file: Path, root: Path):
    command = ["tar", "-xf", str(file), "-C", str(root), "--exclude=.wh.*", "--exclude=*/.wh.*"]
    # Only the system's /dev. Projects have folders of that name too.
    command += ["--anchored", "--exclude=dev/*", "--exclude=./dev/*"]
    done = subprocess.run(command, capture_output=True, text=True, env=os.environ | {"LC_ALL": "C"})
    if done.returncode == 0:
        return
    # On an overlay file system, tar can lose track of a folder that an earlier layer made. The files in it are
    # there, only the folder's own rights are not set.
    lost = "Directory renamed before its status could be extracted"
    lines = [line for line in done.stderr.splitlines() if "Exiting with failure status" not in line]
    if not lines or not all(line.endswith(lost) for line in lines):
        raise RuntimeError(f"tar failed: {done.stderr.strip()[-500:]}")
    for line in lines:
        (root / line.removeprefix("tar: ").removesuffix(f": {lost}")).chmod(0o755)


def _delete_what_the_layer_deletes(root: Path, file: Path):
    with tarfile.open(file) as layer:
        for entry in layer:
            path = Path(entry.name)
            if not path.name.startswith(".wh."):
                continue
            folder = root / path.parent
            gone = (
                list(folder.iterdir()) if path.name == ".wh..wh..opq" and folder.is_dir() else [folder / path.name[4:]]
            )
            for old in gone:
                if old.is_dir() and not old.is_symlink():
                    shutil.rmtree(old)
                else:
                    old.unlink(missing_ok=True)


def _run(*command: str):
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"{command[0]} failed: {done.stderr.strip()}")
