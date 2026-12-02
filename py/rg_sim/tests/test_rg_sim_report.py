"""The synthetic data report and its configured-vs-observed checks (spec 7.9, 14 M2)."""

import shutil
from pathlib import Path

import polars as pl
import pytest
import yaml
from typer.testing import CliRunner

from rg_common.contracts import CONTRACTS_DIR
from rg_sim.cli import sim_app
from rg_sim.config import SimConfig
from rg_sim.report import build_report, render
from rg_sim.world import build


def rates_config() -> SimConfig:
    """Big enough that every check has hundreds of cases, small enough to build in seconds."""
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"seed": 77, "days": 180})
    raw["accounts"].update({"retail": 2700, "business": 300, "new_accounts_per_day": 30})
    raw["fraud"].update({"ato_monthly_prob": 0.05, "app_scam_monthly_prob": 0.05})
    raw["drift"].update({"enabled": True, "start_day": 120})
    return SimConfig.model_validate(raw)


@pytest.fixture(scope="module")
def rates_world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("runs") / "rates"
    build(rates_config(), out)
    return out


def test_report_checks_pass_on_a_world_built_to_hit_the_rates(rates_world: Path) -> None:
    report = build_report(rates_world, rates_config())
    names = {c["name"] for c in report["checks"]}
    assert {"ATO incidents", "APP_SCAM incidents", "mule rings"} <= names
    assert any(n.startswith("reported share STRUCTURING") for n in names)
    failing = [c for c in report["checks"] if not c["within_20pct"]]
    assert failing == []


def test_report_flags_a_rate_off_by_more_than_20pct(rates_world: Path, tmp_path: Path) -> None:
    thinned = tmp_path / "thinned"
    shutil.copytree(rates_world, thinned)
    labels = pl.read_parquet(thinned / "labels.parquet")
    ato = labels.filter(pl.col("fraud_type") == "ATO")
    keep = pl.concat([labels.filter(pl.col("fraud_type") != "ATO"), ato.head(ato.height // 2)])
    keep.sort("labelled_at", "uetr").write_parquet(thinned / "labels.parquet")
    report = build_report(thinned, rates_config())
    flagged = {c["name"] for c in report["checks"] if not c["within_20pct"]}
    assert "reported share ATO" in flagged


def test_report_html_says_synthetic_data_and_embeds_all_charts(
    rates_world: Path, tmp_path: Path
) -> None:
    report = build_report(rates_world, rates_config())
    render(report, tmp_path)
    html = (tmp_path / "report.html").read_text()
    assert "<title>Synthetic data report" in html
    assert "Synthetic data. Portfolio project. Not real bank data." in html
    assert html.count('src="data:image/png;base64,') == 8
    assert (tmp_path / "report.json").exists()


def test_report_fails_when_drift_starts_inside_the_run_but_never_happens(tmp_path: Path) -> None:
    raw = yaml.safe_load((CONTRACTS_DIR.parent / "sim" / "configs" / "dev.yaml").read_text())
    raw.update({"seed": 5, "days": 3})
    raw["accounts"].update({"retail": 300, "business": 30, "new_accounts_per_day": 3})
    raw["drift"].update({"enabled": True, "start_day": 1})  # nothing opens before day 1 to recruit
    cfg = SimConfig.model_validate(raw)
    build(cfg, tmp_path / "run")
    report = build_report(tmp_path / "run", cfg)
    drift = [c for c in report["checks"] if c["name"].startswith("STRUCTURING payments")]
    assert len(drift) == 1 and drift[0]["observed"] == 0 and not drift[0]["within_20pct"]


def test_report_has_no_drift_check_when_drift_starts_after_the_run(rates_world: Path) -> None:
    cfg = rates_config().model_copy(
        update={"drift": rates_config().drift.model_copy(update={"start_day": 999})}
    )
    names = {c["name"] for c in build_report(rates_world, cfg)["checks"]}
    assert not any(n.startswith("STRUCTURING payments") for n in names)


def test_report_strict_exits_0_when_every_check_passes(rates_world: Path) -> None:
    result = CliRunner().invoke(sim_app, ["report", "--run", str(rates_world), "--strict"])
    assert result.exit_code == 0, result.output
    assert "FAIL" not in result.output
