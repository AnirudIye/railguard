"""Fixtures shared by every package's tests: the dev world, built once (synthetic data)."""

from pathlib import Path

import pytest

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.config import load_config
from rg_sim.world import build


@pytest.fixture(scope="session")
def dev_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("runs") / "dev"
    build(load_config(CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml"), out)
    return out
