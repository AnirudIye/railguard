import json
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from rg_common.inventory import AuditLog, DeploymentMode, ModelVersion, ShadowComparison
from rg_common.objectstore import get_verified, parse_s3_uri
from rg_common.settings import Settings
from rg_wb import shadow as shadow_module
from rg_wb.actions import ActionError, promote
from rg_wb.identity import IdentityError
from rg_wb.shadow import _idle_over, compare_shadow, summarise

VALIDATOR = "anirud.validator"


def rec(
    uetr: str, at: str, score: float, would: str, champion: int | None, decided: str
) -> dict[str, Any]:
    return {
        "uetr": uetr, "event_time": at, "model_name": "fraud_gbm", "model_version": 2,
        "score": score, "would_decide": would, "champion_version": champion,
        "champion_decision": decided,
    }  # fmt: skip


def dec(score: float | None, decision: str) -> dict[str, Any]:
    return {"score": score, "decision": decision}


def test_summary_on_known_records() -> None:
    shadow = [
        rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", 1, "HOLD"),
        rec("u2", "2027-01-08T10:00:00Z", 0.1, "ALLOW", 1, "HOLD"),
        rec("u3", "2027-01-09T10:00:00Z", 0.2, "ALLOW", 1, "ALLOW"),
    ]
    decisions = {"u1": dec(0.8, "HOLD"), "u2": dec(0.7, "HOLD"), "u3": dec(0.2, "ALLOW")}
    s = summarise(shadow, decisions)
    assert s["payments"] == 3 and s["sim_days"] == 3 and s["agreement"] == pytest.approx(2 / 3)
    assert s["hold_rate"] == {"champion": pytest.approx(2 / 3), "challenger": pytest.approx(1 / 3)}
    assert [d["uetr"] for d in s["top_disagreements"]] == ["u2"]
    assert s["top_disagreements"][0] == {
        "uetr": "u2", "champion_score": 0.7, "challenger_score": 0.1,
        "champion_decision": "HOLD", "challenger_decision": "ALLOW",
    }  # fmt: skip
    assert isinstance(s["score_psi"]["value"], float) and s["score_psi"]["reason"] is None
    assert s["early_recall"] == {"value": None, "reason": "waits for M8's label log"}


def test_top_disagreements_are_the_20_largest_gaps() -> None:
    shadow = [rec(f"u{i}", "2027-01-07T10:00:00Z", 0.0, "ALLOW", 1, "HOLD") for i in range(25)]
    decisions = {f"u{i}": dec(i / 100, "HOLD") for i in range(25)}
    top = summarise(shadow, decisions)["top_disagreements"]
    assert len(top) == 20 and top[0]["uetr"] == "u24" and top[-1]["uetr"] == "u5"


def test_shadow_records_without_a_champion_decision_are_left_out() -> None:
    shadow = [
        rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", 1, "HOLD"),
        rec("u2", "2027-01-08T10:00:00Z", 0.9, "HOLD", 1, "HOLD"),
    ]
    s = summarise(shadow, {"u1": dec(0.8, "HOLD")})
    assert s["payments"] == 1 and s["sim_days"] == 1


def test_no_records_gives_zero_days_and_null_rates() -> None:
    s = summarise([], {})
    assert s["payments"] == 0 and s["sim_days"] == 0
    assert s["agreement"] is None and s["hold_rate"] == {"champion": None, "challenger": None}
    assert s["score_psi"]["value"] is None and s["score_psi"]["reason"]
    assert s["top_disagreements"] == []


def test_rules_only_decisions_have_no_psi_and_rank_by_the_challenger_score() -> None:
    shadow = [
        rec("u1", "2027-01-07T10:00:00Z", 0.4, "HOLD", None, "ALLOW"),
        rec("u2", "2027-01-07T11:00:00Z", 0.9, "BLOCK", None, "ALLOW"),
        rec("u3", "2027-01-08T10:00:00Z", 0.1, "ALLOW", None, "ALLOW"),
    ]
    decisions = {u: dec(None, "ALLOW") for u in ("u1", "u2", "u3")}
    s = summarise(shadow, decisions)
    assert s["payments"] == 3 and s["sim_days"] == 2 and s["agreement"] == pytest.approx(1 / 3)
    assert s["hold_rate"] == {"champion": 0.0, "challenger": pytest.approx(2 / 3)}
    assert s["score_psi"]["value"] is None and "rules-only" in s["score_psi"]["reason"]
    assert [d["uetr"] for d in s["top_disagreements"]] == ["u2", "u1"]
    assert s["top_disagreements"][0]["champion_score"] is None


@pytest.fixture
def shadow_v2(session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion) -> int:
    promote(session, name="fraud_gbm", version=2, actor=VALIDATOR, mode=DeploymentMode.SHADOW)
    session.commit()
    return 2


def stub_read(
    monkeypatch: pytest.MonkeyPatch, records: list[dict[str, Any]], champion: int | None
) -> None:
    def read(*_: Any, **__: Any) -> tuple[list[Any], dict[str, Any]]:
        score = None if champion is None else 0.5
        return records, {r["uetr"]: dec(score, "ALLOW") for r in records}

    monkeypatch.setattr(shadow_module, "read_shadow", read)


def run(session: Session, s3: Any, settings: Settings, actor: str = VALIDATOR) -> ShadowComparison:
    return compare_shadow(
        session, s3, settings, name="fraud_gbm", version=2, actor=actor, run_id="r1"
    )


def test_compare_shadow_refuses_a_version_that_is_not_the_shadow(
    session: Session, s3: Any, settings: Settings, champion_v1: ModelVersion,
    approved_v2: ModelVersion,
) -> None:  # fmt: skip
    with pytest.raises(ActionError, match="not the current shadow"):
        run(session, s3, settings)


def test_compare_shadow_refuses_the_developer(
    session: Session, s3: Any, settings: Settings, shadow_v2: int
) -> None:
    with pytest.raises(IdentityError, match="spec 10.1"):
        run(session, s3, settings, actor="anirud.dev")


def test_compare_shadow_stores_its_report_and_row(
    session: Session, s3: Any, settings: Settings, shadow_v2: int,
    champion_v1: ModelVersion, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    records = [
        rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", 1, "ALLOW"),
        rec("u2", "2027-01-08T10:00:00Z", 0.1, "ALLOW", 1, "ALLOW"),
        rec("u3", "2027-01-09T10:00:00Z", 0.9, "HOLD", 7, "ALLOW"),  # another champion's day
    ]
    stub_read(monkeypatch, records, champion=1)
    row = run(session, s3, settings)
    assert row.champion_version_id == champion_v1.id and row.sim_days == 2
    assert row.metrics["payments"] == 2 and row.created_by == VALIDATOR
    bucket, key = parse_s3_uri(row.report_uri)
    assert key == f"reports/fraud_gbm/2/shadow-{row.id}.json"
    report = json.loads(get_verified(s3, bucket, key, row.report_sha256))
    assert report["banner"] == "Synthetic data. Portfolio project. Not a real bank model."
    assert report["summary"] == row.metrics
    assert "shadow.compare" in [a.action for a in session.scalars(select(AuditLog))]


def test_compare_shadow_without_a_champion_stores_a_null_champion(
    session: Session, s3: Any, settings: Settings, approved: ModelVersion,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    promote(session, name="fraud_gbm", version=1, actor=VALIDATOR, mode=DeploymentMode.SHADOW)
    records = [
        rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", None, "ALLOW") | {"model_version": 1},
        rec("u2", "2027-01-08T10:00:00Z", 0.1, "ALLOW", 3, "ALLOW") | {"model_version": 1},
    ]  # u2 was scored under a champion
    stub_read(monkeypatch, records, champion=None)
    row = compare_shadow(
        session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR, run_id="r1"
    )
    assert row.champion_version_id is None and row.sim_days == 1
    assert row.metrics["score_psi"]["value"] is None
    assert row.metrics["top_disagreements"][0]["uetr"] == "u1"


def test_no_shadow_records_refuses_and_stores_nothing(
    session: Session, s3: Any, settings: Settings, shadow_v2: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_read(monkeypatch, [], champion=1)
    with pytest.raises(ActionError, match=r"no shadow records for fraud_gbm v2 in run r1"):
        run(session, s3, settings)
    assert session.scalars(select(ShadowComparison)).all() == []
    assert "Contents" not in s3.list_objects_v2(Bucket="railguard")


def test_another_models_records_are_left_out(
    session: Session, s3: Any, settings: Settings, shadow_v2: int,
    champion_v1: ModelVersion, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    mine = rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", 1, "ALLOW")
    other = rec("u2", "2027-01-08T10:00:00Z", 0.9, "HOLD", 1, "ALLOW") | {"model_name": "other"}
    stub_read(monkeypatch, [mine, other], champion=1)
    row = run(session, s3, settings)
    assert row.metrics["payments"] == 1 and row.sim_days == 1


def test_idle_counts_from_the_first_record() -> None:
    assert not _idle_over(None, now=1000.0, idle_s=15)  # nothing yet: the timeout bounds it
    assert not _idle_over(990.0, now=1000.0, idle_s=15)
    assert _idle_over(980.0, now=1000.0, idle_s=15)


def test_mixed_scores_pair_rows_for_psi_and_ranking() -> None:
    shadow = [
        rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", 1, "ALLOW"),
        rec("u2", "2027-01-07T11:00:00Z", 0.95, "HOLD", 1, "ALLOW"),  # champion has no score
        rec("u3", "2027-01-07T12:00:00Z", 0.5, "HOLD", 1, "ALLOW"),
        rec("u4", "2027-01-07T13:00:00Z", 0.2, "ALLOW", 1, "ALLOW"),
    ]
    decisions = {
        "u1": dec(0.1, "ALLOW"), "u2": dec(None, "ALLOW"),
        "u3": dec(0.4, "ALLOW"), "u4": dec(0.2, "ALLOW"),
    }  # fmt: skip
    s = summarise(shadow, decisions)
    assert [d["uetr"] for d in s["top_disagreements"]] == ["u1", "u3"]
    assert isinstance(s["score_psi"]["value"], float)
