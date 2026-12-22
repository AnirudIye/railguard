"""make approve, with a uv that prints its arguments instead of running them."""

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
    env = os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}", "MODEL": "from_the_env"}
    return lambda *args: subprocess.run(
        ["make", "-s", "-C", str(ROOT), *args], env=env, capture_output=True, text=True, check=False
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
