"""Thin wrappers around the docker CLI.

Shelling out keeps the toolkit dependency-free and makes every container
operation reproducible by hand from the log.
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path


class DockerError(Exception):
    """A docker command failed."""


@dataclass
class Completed:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def _run(
    args: list[str],
    *,
    check: bool = True,
    timeout: float | None = None,
    capture: bool = True,
) -> Completed:
    proc = subprocess.run(
        args,
        capture_output=capture,
        text=True,
        timeout=timeout,
    )
    result = Completed(proc.returncode, proc.stdout or "", proc.stderr or "")
    if check and not result.ok:
        raise DockerError(
            f"command failed ({result.returncode}): {shlex.join(args)}\n"
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result


def require_daemon() -> str:
    """Return the docker server version, or explain how to start it."""
    result = _run(["docker", "info", "--format", "{{.ServerVersion}}"], check=False)
    if not result.ok:
        raise DockerError(
            "the Docker daemon is not reachable. Start Docker Desktop "
            "(open -a Docker) and try again."
        )
    return result.stdout.strip()


def image_exists(tag: str) -> bool:
    return _run(["docker", "image", "inspect", tag], check=False).ok


def build(
    *,
    tag: str,
    dockerfile: Path,
    context: Path,
    build_args: dict[str, str] | None = None,
    quiet: bool = False,
) -> None:
    args = ["docker", "build", "-t", tag, "-f", str(dockerfile)]
    for key, value in (build_args or {}).items():
        args += ["--build-arg", f"{key}={value}"]
    args.append(str(context))
    # Stream build output; it is long and useful to watch.
    _run(args, capture=quiet)


def create(
    *,
    image: str,
    command: list[str],
    user: str | None = None,
    workdir: str | None = None,
    env: dict[str, str] | None = None,
    network: str | None = None,
    name: str | None = None,
) -> str:
    args = ["docker", "create", "--init"]
    if name:
        args += ["--name", name]
    if user:
        args += ["--user", user]
    if workdir:
        args += ["--workdir", workdir]
    if network:
        args += ["--network", network]
    for key, value in (env or {}).items():
        args += ["--env", f"{key}={value}"]
    args.append(image)
    args += command
    return _run(args).stdout.strip()


def start_attached(
    container: str,
    *,
    stdout_path: Path,
    stderr_path: Path,
    timeout: float | None = None,
) -> int:
    """Start a created container and stream its output to files.

    Returns the container's exit code; a timeout here is a harness failure, not
    the agent's, and is reported as such by the caller.
    """
    with stdout_path.open("wb") as out, stderr_path.open("wb") as err:
        proc = subprocess.Popen(
            ["docker", "start", "--attach", container],
            stdout=out,
            stderr=err,
        )
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill(container)
            proc.wait(timeout=30)
            raise


def exec_run(
    container: str,
    command: list[str],
    *,
    user: str | None = None,
    workdir: str | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
    timeout: float | None = None,
) -> Completed:
    args = ["docker", "exec"]
    if user:
        args += ["--user", user]
    if workdir:
        args += ["--workdir", workdir]
    for key, value in (env or {}).items():
        args += ["--env", f"{key}={value}"]
    args.append(container)
    args += command
    return _run(args, check=check, timeout=timeout)


def exec_stream(
    container: str,
    command: list[str],
    *,
    stdout_path: Path,
    stderr_path: Path,
    user: str | None = None,
    workdir: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
) -> int:
    """Run a command in a live container, streaming output to files.

    Used for the agent itself, whose transcript is too large to hold in memory
    and which we want on disk even if the run is interrupted.
    """
    args = ["docker", "exec"]
    if user:
        args += ["--user", user]
    if workdir:
        args += ["--workdir", workdir]
    for key, value in (env or {}).items():
        args += ["--env", f"{key}={value}"]
    args.append(container)
    args += command

    with stdout_path.open("wb") as out, stderr_path.open("wb") as err:
        proc = subprocess.Popen(args, stdout=out, stderr=err)
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=30)
            raise


def start(container: str) -> None:
    _run(["docker", "start", container])


def run_once(
    *,
    image: str,
    command: list[str],
    user: str | None = None,
    workdir: str | None = None,
    check: bool = True,
    timeout: float | None = None,
) -> Completed:
    args = ["docker", "run", "--rm", "--init"]
    if user:
        args += ["--user", user]
    if workdir:
        args += ["--workdir", workdir]
    args.append(image)
    args += command
    return _run(args, check=check, timeout=timeout)


def copy_in(container: str, source: Path | str, dest: str) -> None:
    # Takes str as well as Path: a trailing "/." means "the contents of this
    # directory", and pathlib silently drops that component.
    _run(["docker", "cp", str(source), f"{container}:{dest}"])


def copy_out(container: str, source: str, dest: Path) -> None:
    _run(["docker", "cp", f"{container}:{source}", str(dest)])


def kill(container: str) -> None:
    _run(["docker", "kill", container], check=False)


def remove(container: str) -> None:
    _run(["docker", "rm", "-f", container], check=False)
