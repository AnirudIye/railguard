"""The credit default model in the workbench (ADR-016), on generated loans."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from rg_common.inventory import Level, Model, ModelVersion
from rg_common.settings import Settings
from rg_train.submit import submit
from rg_wb.evidence import Evidence, gather, submitted_sha256
from rg_wb.suite import load_thresholds

SubmitCredit = Callable[..., ModelVersion]


@pytest.fixture
def credit_settings(settings: Settings, credit_run: Path) -> Settings:
    return settings.model_copy(update={"rg_runs_dir": credit_run.parent})


@pytest.fixture
def submit_credit(
    session: Session, s3: Any, credit_artifacts: dict[str, Path], tmp_path: Path
) -> SubmitCredit:
    """Registers credit_default at Tier 2 and submits one kind, optionally with an edited eval."""

    def _submit(kind: str, edit_eval: Callable[[dict[str, Any]], None] | None = None) -> Any:
        if not session.query(Model).filter_by(name="credit_default").first():
            session.add(Model(name="credit_default", purpose="test", owner="anirud.dev",
                              materiality=Level.MEDIUM, complexity=Level.MEDIUM,
                              risk_tier=2))  # fmt: skip
        folder = shutil.copytree(credit_artifacts[kind], tmp_path / kind)
        if edit_eval:
            body = json.loads((folder / "eval.json").read_text())
            edit_eval(body)
            (folder / "eval.json").write_text(json.dumps(body))
        version = submit(folder, session, s3, "railguard", developer="anirud.dev")
        session.commit()
        return version

    return _submit


def gathered(version: ModelVersion, session: Session, s3: Any, settings: Settings) -> Evidence:
    return gather(
        version, s3, settings, eval_sha256=submitted_sha256(session, version)["eval.json"],
        tolerance=load_thresholds()["recompute_tolerance"],
    )  # fmt: skip


@pytest.mark.parametrize("kind", ["scorecard", "gbm"])
def test_gather_recomputes_credit_numbers(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit, kind: str
) -> None:
    ev = gathered(submit_credit(kind), session, s3, credit_settings)
    assert ev.domain == "credit"
    assert ev.dataset_matches and ev.mismatches == []
    assert set(ev.recomputed) == {"champion", "logistic_regression", "rules_only"}


def test_an_edited_eval_is_a_mismatch(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit
) -> None:
    def edit(body: dict[str, Any]) -> None:
        body["models"]["champion"]["pr_auc"] += 0.01

    ev = gathered(submit_credit("scorecard", edit), session, s3, credit_settings)
    assert [m.split(":")[0] for m in ev.mismatches] == ["champion.pr_auc"]


def test_an_unknown_domain_raises(
    session: Session, s3: Any, credit_settings: Settings, submit_credit: SubmitCredit
) -> None:
    version = submit_credit("scorecard")
    version.meta = version.meta | {"domain": "weather"}
    session.commit()
    with pytest.raises(ValueError, match="weather"):
        gathered(version, session, s3, credit_settings)


def test_gather_without_domain_is_payments(small_evidence: Evidence) -> None:
    assert "domain" not in small_evidence.artifacts.meta
    assert small_evidence.domain == "payments"
    assert small_evidence.dataset_matches and small_evidence.mismatches == []
