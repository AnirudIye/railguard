import json
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from rg_common.drift import psi
from rg_common.inventory import (
    AuditLog,
    DeploymentMode,
    ModelVersion,
    MonitoringRun,
    ShadowComparison,
    decision_log,
    ensure_partition,
    label_log,
    shadow_log,
)
from rg_common.objectstore import get_verified, parse_s3_uri
from rg_common.settings import Settings
from rg_wb.actions import ActionError, promote
from rg_wb.identity import IdentityError
from rg_wb.shadow import compare_shadow, summarise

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
    s = summarise(shadow, decisions, [], {})
    assert s["payments"] == 3 and s["sim_days"] == 0 and s["agreement"] == pytest.approx(2 / 3)
    assert s["hold_rate"] == {"champion": pytest.approx(2 / 3), "challenger": pytest.approx(1 / 3)}
    assert [d["uetr"] for d in s["top_disagreements"]] == ["u2"]
    assert s["top_disagreements"][0] == {
        "uetr": "u2", "champion_score": 0.7, "challenger_score": 0.1,
        "champion_decision": "HOLD", "challenger_decision": "ALLOW",
    }  # fmt: skip
    assert isinstance(s["score_psi"]["value"], float) and s["score_psi"]["reason"] is None
    assert s["early_recall"] == {"champion": None, "challenger": None, "labels": 0}


def test_top_disagreements_are_the_20_largest_gaps() -> None:
    shadow = [rec(f"u{i}", "2027-01-07T10:00:00Z", 0.0, "ALLOW", 1, "HOLD") for i in range(25)]
    decisions = {f"u{i}": dec(i / 100, "HOLD") for i in range(25)}
    top = summarise(shadow, decisions, [], {})["top_disagreements"]
    assert len(top) == 20 and top[0]["uetr"] == "u24" and top[-1]["uetr"] == "u5"


def test_equal_gaps_keep_the_order_of_the_records() -> None:
    shadow = [rec(u, "2027-01-07T10:00:00Z", 0.0, "ALLOW", 1, "HOLD") for u in ("b", "a", "c")]
    decisions = {u: dec(0.9 if u == "c" else 0.5, "HOLD") for u in ("a", "b", "c")}
    top = summarise(shadow, decisions, [], {})["top_disagreements"]
    assert [d["uetr"] for d in top] == ["c", "b", "a"]


def test_shadow_records_without_a_champion_decision_are_left_out() -> None:
    shadow = [
        rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", 1, "HOLD"),
        rec("u2", "2027-01-08T10:00:00Z", 0.9, "HOLD", 1, "HOLD"),
    ]
    s = summarise(shadow, {"u1": dec(0.8, "HOLD")}, [], {})
    assert s["payments"] == 1


def test_no_records_gives_zero_days_and_null_rates() -> None:
    s = summarise([], {}, [], {})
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
    s = summarise(shadow, decisions, [], {})
    assert s["payments"] == 3 and s["agreement"] == pytest.approx(1 / 3)
    assert s["hold_rate"] == {"champion": 0.0, "challenger": pytest.approx(2 / 3)}
    assert s["score_psi"]["value"] is None and "rules-only" in s["score_psi"]["reason"]
    assert [d["uetr"] for d in s["top_disagreements"]] == ["u2", "u1"]
    assert s["top_disagreements"][0]["champion_score"] is None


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
    s = summarise(shadow, decisions, [], {})
    assert [d["uetr"] for d in s["top_disagreements"]] == ["u1", "u3"]
    paired = psi(np.array([0.1, 0.4, 0.2]), np.array([0.9, 0.5, 0.2]), 10, 1e-4)  # u2 left out
    assert s["score_psi"]["value"] == pytest.approx(paired) and paired > 0


# The monitor's logs, seeded directly (synthetic data).
AT = datetime(2027, 1, 4, tzinfo=UTC)


class Logs:
    def __init__(self, session: Session) -> None:
        self.session, self.offset = session, 0

    def pay(
        self, uetr: str, day: int, *, score: float = 0.9, would: str = "HOLD",
        champion: int | None = 1, decided: str = "ALLOW", model: str = "fraud_gbm",
        version: int = 2,
    ) -> None:  # fmt: skip
        """A champion (or rules-only) decision and the shadow's score of the same payment."""
        self.offset += 1
        ensure_partition(self.session.connection(), day)
        where = {"sim_day": day, "uetr": uetr, "event_time": AT, "kafka_partition": 0,
                 "kafka_offset": self.offset}  # fmt: skip
        self.session.execute(insert(decision_log).values(
            **where, decision=decided, score=None if champion is None else 0.5,
            model_name=None if champion is None else "fraud_gbm", model_version=champion,
            mode="RULES_ONLY" if champion is None else "MODEL", rules_fired=[], features=[0.0],
            amount_cents=100,
        ))  # fmt: skip
        self.session.execute(insert(shadow_log).values(
            **where, model_name=model, model_version=version, score=score, would_decide=would,
            champion_version=champion, champion_decision=decided,
        ))  # fmt: skip

    def label(self, uetr: str, day: int, *, fraud: bool = True) -> None:
        self.session.execute(insert(label_log).values(
            uetr=uetr, is_fraud=fraud, fraud_type="ATO" if fraud else None, labelled_at=AT,
            label_sim_day=day, source="customer",
        ))  # fmt: skip

    def close(self, version: int, *days: int, mode: DeploymentMode = DeploymentMode.SHADOW) -> None:
        ids = {v.version: v.id for v in self.session.scalars(select(ModelVersion))}
        for day in days:
            self.session.add(MonitoringRun(version_id=ids[version], sim_day=day, mode=mode,
                                           metrics={}, breaches=[]))  # fmt: skip
        self.session.flush()


@pytest.fixture
def logs(session: Session) -> Logs:
    return Logs(session)


@pytest.fixture
def shadow_v2(session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion) -> int:
    promote(session, name="fraud_gbm", version=2, actor=VALIDATOR, mode=DeploymentMode.SHADOW)
    session.commit()
    return 2


def run(session: Session, s3: Any, settings: Settings, actor: str = VALIDATOR) -> ShadowComparison:
    return compare_shadow(session, s3, settings, name="fraud_gbm", version=2, actor=actor)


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


def test_compare_reads_logs_and_reports_early_recall(
    session: Session, s3: Any, settings: Settings, shadow_v2: int,
    champion_v1: ModelVersion, logs: Logs,
) -> None:  # fmt: skip
    logs.close(2, 8, 9, 10)  # the shadow's own days; latest closed day 10
    logs.close(1, 11, mode=DeploymentMode.CHAMPION)  # the champion's runs don't count
    logs.pay("u1", 8, would="HOLD", decided="ALLOW")
    logs.label("u1", 9)
    logs.pay("u2", 9, would="HOLD", decided="ALLOW")
    logs.label("u2", 10)
    logs.pay("u3", 8, would="ALLOW", decided="HOLD")
    logs.label("u3", 10)
    logs.pay("u4", 9, would="HOLD", decided="HOLD")
    logs.label("u4", 11)  # not received by day 10
    logs.pay("u5", 10, would="HOLD", decided="HOLD")  # no label at all
    logs.pay("u6", 9, would="HOLD", decided="ALLOW")
    logs.label("u6", 10, fraud=False)  # not fraud: recall ignores it
    logs.pay("u7", 2, champion=7)  # scored under another champion
    logs.pay("u8", 2, model="other")  # another model's shadow
    logs.pay("u9", 2, version=5)  # another version
    session.commit()
    row = run(session, s3, settings)
    assert row.champion_version_id == champion_v1.id and row.sim_days == 3
    assert row.metrics["payments"] == 6 and row.created_by == VALIDATOR
    assert row.metrics["early_recall"] == {
        "champion": pytest.approx(1 / 3), "challenger": pytest.approx(2 / 3), "labels": 3,
    }  # fmt: skip
    bucket, key = parse_s3_uri(row.report_uri)
    assert key == f"reports/fraud_gbm/2/shadow-{row.id}.json"
    report = json.loads(get_verified(s3, bucket, key, row.report_sha256))
    assert report["banner"] == "Synthetic data. Portfolio project. Not a real bank model."
    assert report["summary"] == row.metrics
    assert "shadow.compare" in [a.action for a in session.scalars(select(AuditLog))]


def test_compare_sim_days_counts_closed_shadow_days(
    session: Session, s3: Any, settings: Settings, shadow_v2: int, logs: Logs
) -> None:
    for day in (4, 5, 6):  # records on 3 sim days, only day 4 closed (R8)
        logs.pay(f"u{day}", day)
    logs.close(2, 4)
    session.commit()
    assert run(session, s3, settings).sim_days == 1


def test_compare_no_labels_early_recall_null(
    session: Session, s3: Any, settings: Settings, shadow_v2: int, logs: Logs
) -> None:
    logs.pay("u1", 1)
    session.commit()
    null = {"champion": None, "challenger": None, "labels": 0}
    first = run(session, s3, settings)  # no closed day yet (T8b)
    assert first.sim_days == 0 and first.metrics["early_recall"] == null
    logs.close(2, 10)  # closed, but no label received
    session.commit()
    assert run(session, s3, settings).metrics["early_recall"] == null


def test_compare_shadow_without_a_champion_stores_a_null_champion(
    session: Session, s3: Any, settings: Settings, approved: ModelVersion, logs: Logs
) -> None:
    promote(session, name="fraud_gbm", version=1, actor=VALIDATOR, mode=DeploymentMode.SHADOW)
    logs.pay("u1", 1, version=1, champion=None, score=0.9, would="HOLD")
    logs.pay("u2", 2, version=1, champion=3)  # u2 was scored under a champion
    logs.close(1, 1)
    row = compare_shadow(session, s3, settings, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert row.champion_version_id is None and row.sim_days == 1
    assert row.metrics["payments"] == 1 and row.metrics["score_psi"]["value"] is None
    assert row.metrics["top_disagreements"][0]["uetr"] == "u1"


def test_no_shadow_records_refuses_and_stores_nothing(
    session: Session, s3: Any, settings: Settings, shadow_v2: int, logs: Logs
) -> None:
    logs.pay("u1", 1, champion=7)  # only another champion's records
    with pytest.raises(ActionError, match=r"no shadow records for fraud_gbm v2 against v1"):
        run(session, s3, settings)
    assert session.scalars(select(ShadowComparison)).all() == []
    assert "Contents" not in s3.list_objects_v2(Bucket="railguard")
