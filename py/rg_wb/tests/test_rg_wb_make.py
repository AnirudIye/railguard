"""make approve and the resets, with a uv and a docker that only print their arguments."""

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
Make = Callable[..., subprocess.CompletedProcess[str]]


@pytest.fixture
def make(tmp_path: Path) -> Make:
    uv = tmp_path / "uv"
    uv.write_text("#!/bin/sh\nprintf '%s|' \"$@\"\n")
    uv.chmod(0o755)
    docker = tmp_path / "docker"
    docker.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        '*" config") echo "name: \\"${COMPOSE_PROJECT_NAME:-railguard}\\"" ;;\n'
        '*) echo "docker $*" ;;\nesac\n'
    )
    docker.chmod(0o755)
    env = os.environ | {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "MODEL": "from_the_env",
        "DOCKER_HOST": "unix:///nonexistent",  # a real docker would have nothing to reach
    }
    env.pop("COMPOSE_PROJECT_NAME", None)
    return lambda *args, **extra: subprocess.run(
        ["make", "-s", "-C", str(ROOT), *args],
        env=env | extra,
        capture_output=True,
        text=True,
        check=False,
    )


def test_approve_passes_the_conditions_as_typed(make: Make) -> None:
    conditions = """say "hi" for $5, `date` and $(shell echo no), it's"""
    out = make("approve", "VERSION=6", f"CONDITIONS={conditions}")
    assert out.returncode == 0, out.stderr
    assert out.stdout.endswith(f"|approve|fraud_gbm|6|--conditions|{conditions}|")


@pytest.mark.parametrize("conditions", [[], ["CONDITIONS="], ["CONDITIONS=  "]])
def test_approve_refuses_empty_conditions(make: Make, conditions: list[str]) -> None:
    out = make("approve", "VERSION=6", *conditions)
    assert out.returncode != 0 and "set CONDITIONS" in out.stderr and not out.stdout


@pytest.mark.parametrize(
    ("target", "volumes"),
    [("inventory-reset", ("postgres-data", "objectstore-data")),
     ("kafka-reset", ("kafka-data", "scorer-state"))],
)  # fmt: skip
@pytest.mark.parametrize(
    ("args", "env", "project"),
    [((), {}, "railguard"),
     ((), {"COMPOSE_PROJECT_NAME": "lab"}, "lab"),
     (("COMPOSE_PROJECT_NAME=lab",), {}, "lab")],
    ids=["unset", "before make", "after make"],
)  # fmt: skip
def test_a_reset_deletes_only_the_named_projects_volumes(
    make: Make, target: str, volumes: tuple[str, str], args: tuple[str, ...], env: dict[str, str],
    project: str,
) -> None:  # fmt: skip
    out = make(target, *args, **env)
    assert out.returncode == 0, out.stderr
    deleted = [line for line in out.stdout.splitlines() if line.startswith("docker volume rm")]
    names = " ".join(f"{project}_{volume}" for volume in volumes)
    assert deleted == [f"docker volume rm --force {names}"]
    assert f"compose project {project}," in out.stdout
