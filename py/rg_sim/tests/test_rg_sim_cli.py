"""rg-sim generate and report, run the way a person runs them (spec 7.1, 7.9)."""

import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.cli import sim_app

runner = CliRunner()


def tiny_config(tmp_path: Path, drift_start_day: int) -> Path:
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"days": 3})
    raw["accounts"].update({"retail": 300, "business": 30, "new_accounts_per_day": 3})
    raw["drift"].update({"enabled": True, "start_day": drift_start_day})
    path = tmp_path / "tiny.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


def generate(tmp_path: Path, drift_start_day: int, *extra: str) -> Path:
    out = tmp_path / "run"
    config = tiny_config(tmp_path, drift_start_day)
    result = runner.invoke(
        sim_app, ["generate", "--config", str(config), "--out", str(out), *extra]
    )
    assert result.exit_code == 0, result.output
    return out


def test_generate_prints_run_id_and_counts_and_applies_the_seed(tmp_path: Path) -> None:
    config = tiny_config(tmp_path, drift_start_day=100)
    out = tmp_path / "run"
    args = ["generate", "--config", str(config), "--out", str(out), "--seed", "9"]
    result = runner.invoke(sim_app, args)
    assert result.exit_code == 0, result.output
    manifest = json.loads((out / "manifest.json").read_text())
    assert json.loads(result.output) == {"run_id": manifest["run_id"], "counts": manifest["counts"]}
    assert json.loads((out / "config.json").read_text())["seed"] == 9


def test_report_strict_exits_1_when_a_check_fails(tmp_path: Path) -> None:
    out = generate(tmp_path, drift_start_day=1)  # drift that can't recruit anyone
    loose = runner.invoke(sim_app, ["report", "--run", str(out)])
    assert loose.exit_code == 0, loose.output
    assert "FAIL STRUCTURING payments from the drift start day" in loose.output
    assert (out / "report.html").exists() and (out / "report.json").exists()
    strict = runner.invoke(sim_app, ["report", "--run", str(out), "--strict"])
    assert strict.exit_code == 1
