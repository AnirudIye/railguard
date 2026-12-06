import re
from collections.abc import Callable

import pytest
from typer.testing import Result

from rg_common.inventory import ModelVersion

Cli = Callable[..., Result]
REGISTER = ("model", "register", "--name", "fraud_gbm", "--purpose", "p",
            "--materiality", "HIGH", "--complexity", "HIGH")  # fmt: skip


def open_finding_via_cli(cli: Cli, severity: str = "MEDIUM") -> str:
    r = cli("--as", "anirud.validator", "finding", "open", "--model", "fraud_gbm", "--version", "1",
            "--severity", severity, "--title", "t", "--detail", "d")  # fmt: skip
    assert r.exit_code == 0, r.stderr
    match = re.search(r"finding (\d+)", r.stdout)
    assert match
    return match.group(1)


def test_register_sets_tier_and_audits(cli: Cli) -> None:
    r = cli("--as", "anirud.dev", *REGISTER)
    assert r.exit_code == 0 and "Tier 1" in r.stdout
    assert "model.register" in cli("audit", "tail").stdout


def test_register_twice_is_refused(cli: Cli) -> None:
    assert cli("--as", "anirud.dev", *REGISTER).exit_code == 0
    r = cli("--as", "anirud.dev", *REGISTER)
    assert r.exit_code == 1 and "already registered" in r.stderr


def test_finding_close_needs_a_resolution_and_an_independent_closer(
    cli: Cli, submitted: ModelVersion
) -> None:
    fid = open_finding_via_cli(cli, severity="MEDIUM")
    r = cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "")
    assert r.exit_code == 1 and "resolution" in r.stderr
    r = cli("--as", "anirud.dev", "finding", "close", fid, "--resolution", "fixed")
    assert r.exit_code == 1 and "spec 10.1" in r.stderr
    r = cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "fixed")
    assert r.exit_code == 0
    assert "CLOSED" in cli("finding", "list", "--status", "CLOSED").stdout


def test_version_list_and_show(cli: Cli, submitted: ModelVersion) -> None:
    assert "SUBMITTED" in cli("version", "list", "fraud_gbm").stdout
    open_finding_via_cli(cli, severity="HIGH")
    shown = cli("version", "show", "fraud_gbm", "1").stdout
    assert submitted.artifact_sha256[:12] in shown and "HIGH" in shown


@pytest.mark.parametrize("name", ["../x", "a/b", "Fraud_GBM", "1model", ""])
def test_register_refuses_a_name_unfit_for_paths(cli: Cli, name: str) -> None:
    r = cli("--as", "anirud.dev", *REGISTER[:3], name, *REGISTER[4:])
    assert r.exit_code == 1 and "model name" in r.stderr


def test_unknown_identity_exits_1(cli: Cli) -> None:
    r = cli("--as", "mallory", *REGISTER)
    assert r.exit_code == 1 and "unknown identity" in r.stderr
    assert cli(*REGISTER).exit_code == 1  # no --as and no RG_IDENTITY


def test_audit_tail_refuses_a_count_below_1(cli: Cli) -> None:
    r = cli("audit", "tail", "-n", "-1")
    assert r.exit_code == 2 and "greater than or equal to 1" in r.stderr, r.output


def test_unknown_model_exits_1(cli: Cli) -> None:
    r = cli("version", "list", "nope")
    assert r.exit_code == 1 and "no model" in r.stderr
