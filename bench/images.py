"""Building task images, and checking nothing secret got baked into them."""

from __future__ import annotations

from dataclasses import dataclass

from . import dockerlib
from .config import TaskConfig
from .paths import AGENT_DOCKERFILE, AGENT_IMAGE, IMAGES_DIR


@dataclass
class LeakReport:
    """Paths from the task folder that were found inside the agent's image."""

    found: list[str]

    @property
    def clean(self) -> bool:
        return not self.found


def ensure_agent_image(*, rebuild: bool = False) -> None:
    if rebuild or not dockerlib.image_exists(AGENT_IMAGE):
        dockerlib.build(
            tag=AGENT_IMAGE,
            dockerfile=AGENT_DOCKERFILE,
            context=IMAGES_DIR,
        )


def build_task_image(cfg: TaskConfig, *, rebuild: bool = False) -> str:
    """Build the image the agent sees. Returns the tag."""
    dockerfile = cfg.dir / "Dockerfile"
    if not dockerfile.is_file():
        raise FileNotFoundError(f"no Dockerfile at {dockerfile}")

    ensure_agent_image()
    if rebuild or not dockerlib.image_exists(cfg.image_tag):
        dockerlib.build(
            tag=cfg.image_tag,
            dockerfile=dockerfile,
            context=cfg.dir,
            build_args={
                "SOURCE_REPO": cfg.source_repo,
                "SOURCE_COMMIT": cfg.source_commit,
                "AGENT_IMAGE": AGENT_IMAGE,
                "WORKDIR": cfg.workdir,
            },
        )
    return cfg.image_tag


def check_for_leaks(cfg: TaskConfig) -> LeakReport:
    """Confirm the solution and grader are not reachable from inside the image.

    A .dockerignore is easy to get wrong and the failure is silent, so this
    looks in the built image rather than trusting the file.
    """
    names = sorted({p.strip("/").split("/")[0] for p in cfg.secret_paths if p.strip()})
    if not names:
        return LeakReport(found=[])

    expr = []
    for name in names:
        if expr:
            expr.append("-o")
        expr += ["-name", name]
    command = [
        "find",
        "/",
        "-xdev",
        "(",
        *expr,
        ")",
        "-not",
        "-path",
        "/proc/*",
        "-print",
    ]

    result = dockerlib.run_once(
        image=cfg.image_tag,
        command=command,
        user=cfg.user,
        check=False,
    )
    found = [line for line in result.stdout.splitlines() if line.strip()]
    return LeakReport(found=found)
