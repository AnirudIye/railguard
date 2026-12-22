from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import (
    AuditLog,
    Deployment,
    DeploymentMode,
    Finding,
    FindingSource,
    FindingStatus,
    LifecycleEvent,
    Model,
    ModelVersion,
    Severity,
    ShadowComparison,
    Status,
)
from rg_wb.actions import ActionError, current_deployment, promote, retire

Cli = Callable[..., Result]
VALIDATOR = "anirud.validator"
SHADOW, CHAMPION = DeploymentMode.SHADOW, DeploymentMode.CHAMPION


def audits(session: Session) -> list[AuditLog]:
    return list(session.scalars(select(AuditLog).order_by(AuditLog.id)))


def outbox(session: Session) -> list[LifecycleEvent]:
    return list(session.scalars(select(LifecycleEvent).order_by(LifecycleEvent.id)))


def actions_of(session: Session) -> list[str]:
    return [e.event["action"] for e in outbox(session)]


def status_of(session: Session, number: int) -> Status:
    session.expire_all()
    return session.scalars(select(ModelVersion).where(ModelVersion.version == number)).one().status


def champion_version(session: Session) -> int | None:
    dep = session.scalars(
        select(Deployment).where(Deployment.mode == CHAMPION, Deployment.ended_at.is_(None))
    ).one_or_none()
    return session.get_one(ModelVersion, dep.version_id).version if dep else None


def add_comparison(
    session: Session, *, version: int, sim_days: int, against: int | None = 1
) -> None:
    """against=None is a comparison with the scorer's rules-only decisions."""
    ids = {v.version: v.id for v in session.scalars(select(ModelVersion))}
    session.add(
        ShadowComparison(
            version_id=ids[version],
            champion_version_id=against and ids[against],
            sim_days=sim_days,
            metrics={},
            report_uri="s3://railguard/x",
            report_sha256="0" * 64,
            created_by="x.val",
        )
    )
    session.flush()


def go(session: Session, version: int, mode: DeploymentMode, actor: str = VALIDATOR) -> Deployment:
    return promote(session, name="fraud_gbm", version=version, actor=actor, mode=mode)


def test_first_champion_is_exempt_and_says_so(session: Session, approved: ModelVersion) -> None:
    d = go(session, 1, CHAMPION)
    assert d.mode is CHAMPION and approved.status is Status.DEPLOYED
    assert "promotion.first_model_exemption" in [a.action for a in audits(session)]
    assert actions_of(session) == ["PROMOTED_CHAMPION"]


def test_champion_needs_shadow_days_from_a_comparison(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    go(session, 2, SHADOW)
    with pytest.raises(ActionError, match="shadow comparison"):
        go(session, 2, CHAMPION)
    add_comparison(session, version=2, sim_days=2)
    with pytest.raises(ActionError, match="2 of 3 sim-days"):
        go(session, 2, CHAMPION)
    add_comparison(session, version=2, sim_days=3)
    go(session, 2, CHAMPION)
    assert status_of(session, 1) is Status.RETIRED and champion_version(session) == 2
    assert actions_of(session)[-3:] == ["SHADOW_ENDED", "PROMOTED_CHAMPION", "RETIRED"]
    model = session.get_one(Model, approved_v2.model_id)
    assert current_deployment(session, model, SHADOW) is None


def test_comparison_against_another_version_does_not_count(
    session: Session,
    champion_v1: ModelVersion,
    approved_v2: ModelVersion,
    add_version: Callable[..., ModelVersion],
) -> None:
    add_version(3, Status.APPROVED)
    go(session, 2, SHADOW)
    add_comparison(session, version=2, sim_days=5, against=3)
    with pytest.raises(ActionError, match="shadow comparison"):
        go(session, 2, CHAMPION)


def test_second_shadow_is_refused(
    session: Session,
    champion_v1: ModelVersion,
    approved_v2: ModelVersion,
    add_version: Callable[..., ModelVersion],
) -> None:
    add_version(3, Status.APPROVED)
    go(session, 2, SHADOW)
    with pytest.raises(ActionError, match=r"fraud_gbm v2 is already the shadow"):
        go(session, 3, SHADOW)
    retire(session, name="fraud_gbm", version=2, actor=VALIDATOR)
    go(session, 3, SHADOW)


def test_no_second_exemption_after_retiring_the_champion(
    session: Session, approved: ModelVersion, add_version: Callable[..., ModelVersion]
) -> None:
    go(session, 1, CHAMPION)
    retire(session, name="fraud_gbm", version=1, actor=VALIDATOR)
    add_version(2, Status.APPROVED)
    with pytest.raises(ActionError, match="no second exemption"):
        go(session, 2, CHAMPION)


def test_champion_must_be_the_shadow_or_the_first_model(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    with pytest.raises(ActionError, match="it is not the current shadow|no second exemption"):
        go(session, 2, CHAMPION)
    with pytest.raises(ActionError, match="not APPROVED"):
        go(session, 1, SHADOW)


def test_open_high_finding_blocks_promotion(
    session: Session, approved_v2_with_open_high: ModelVersion
) -> None:
    with pytest.raises(ActionError, match="open HIGH findings #"):
        go(session, 2, SHADOW)
    assert session.scalars(select(Finding)).one().version_id == approved_v2_with_open_high.id


def test_developer_cannot_promote_or_retire(session: Session, approved: ModelVersion) -> None:
    with pytest.raises(Exception, match=r"spec 10\.1"):
        go(session, 1, CHAMPION, actor="anirud.dev")
    with pytest.raises(Exception, match=r"spec 10\.1"):
        retire(session, name="fraud_gbm", version=1, actor="anirud.dev")


def test_retiring_the_champion_leaves_no_champion(
    session: Session, champion_v1: ModelVersion
) -> None:
    retire(session, name="fraud_gbm", version=1, actor=VALIDATOR)
    assert actions_of(session) == ["RETIRED"]
    assert champion_version(session) is None and status_of(session, 1) is Status.RETIRED


def test_retire_refuses_other_statuses(
    session: Session, add_version: Callable[..., ModelVersion]
) -> None:
    add_version(1, Status.VALIDATED_PASS)
    with pytest.raises(ActionError, match="not APPROVED or DEPLOYED"):
        retire(session, name="fraud_gbm", version=1, actor=VALIDATOR)


def test_refused_promotion_writes_no_event(
    cli: Cli, session: Session, approved_v2_with_open_high: ModelVersion
) -> None:
    r = cli("--as", VALIDATOR, "promote", "fraud_gbm", "2", "--mode", "shadow")
    assert r.exit_code == 1 and "open HIGH findings" in r.stderr
    assert len(outbox(session)) == 0
    assert session.scalar(select(func.count()).select_from(Deployment)) == 1  # champion_v1 only


def test_cli_promotes_and_retires(cli: Cli, session: Session, approved: ModelVersion) -> None:
    r = cli("--as", VALIDATOR, "promote", "fraud_gbm", "1", "--mode", "champion")
    assert r.exit_code == 0, r.output
    assert "CHAMPION since" in cli("version", "show", "fraud_gbm", "1").output
    assert cli("--as", VALIDATOR, "retire", "fraud_gbm", "1").exit_code == 0
    assert actions_of(session) == ["PROMOTED_CHAMPION", "RETIRED"]


def set_tier(session: Session, tier: int) -> None:
    session.scalars(select(Model)).one().risk_tier = tier
    session.flush()


def test_champion_retired_while_shadowing_promotes_on_a_rules_only_comparison(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    go(session, 2, SHADOW)
    retire(session, name="fraud_gbm", version=1, actor=VALIDATOR)
    add_comparison(session, version=2, sim_days=2, against=None)
    with pytest.raises(ActionError, match="2 of 3 sim-days"):
        go(session, 2, CHAMPION)
    add_comparison(session, version=2, sim_days=3, against=None)
    go(session, 2, CHAMPION)
    assert champion_version(session) == 2


def test_first_model_shadowed_first_promotes_on_a_rules_only_comparison(
    session: Session, approved: ModelVersion
) -> None:
    go(session, 1, SHADOW)
    with pytest.raises(ActionError, match="rules-only"):
        go(session, 1, CHAMPION)
    add_comparison(session, version=1, sim_days=3, against=None)
    go(session, 1, CHAMPION)
    assert champion_version(session) == 1


def test_rules_only_comparison_does_not_count_while_a_champion_exists(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    go(session, 2, SHADOW)
    add_comparison(session, version=2, sim_days=5, against=None)
    with pytest.raises(ActionError, match="shadow comparison"):
        go(session, 2, CHAMPION)


def test_tier_3_needs_no_shadow_or_comparison(session: Session, approved: ModelVersion) -> None:
    set_tier(session, 3)
    go(session, 1, CHAMPION)
    assert champion_version(session) == 1
    row = next(a for a in audits(session) if a.action == "promotion.no_shadow_required")
    assert row.payload == {"tier": 3}


def test_tier_3_replaces_the_champion_from_approved_and_from_shadow(
    session: Session,
    champion_v1: ModelVersion,
    approved_v2: ModelVersion,
    add_version: Callable[..., ModelVersion],
) -> None:
    set_tier(session, 3)
    add_version(3, Status.APPROVED)
    go(session, 2, SHADOW)
    with pytest.raises(ActionError, match="fraud_gbm v2 is the shadow"):
        go(session, 3, CHAMPION)
    go(session, 2, CHAMPION)
    assert status_of(session, 1) is Status.RETIRED and champion_version(session) == 2
    assert "SHADOW_ENDED" in actions_of(session)


def test_tier_3_still_refuses_an_open_high_finding(
    session: Session, approved_v2_with_open_high: ModelVersion
) -> None:
    set_tier(session, 3)
    with pytest.raises(ActionError, match="open HIGH findings"):
        go(session, 2, CHAMPION)


def test_tier_2_needs_one_sim_day(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    set_tier(session, 2)
    go(session, 2, SHADOW)
    add_comparison(session, version=2, sim_days=0)
    with pytest.raises(ActionError, match="0 of 1 sim-days"):
        go(session, 2, CHAMPION)
    add_comparison(session, version=2, sim_days=1)
    go(session, 2, CHAMPION)


def test_the_champion_cannot_be_promoted_again(session: Session, champion_v1: ModelVersion) -> None:
    for mode in (SHADOW, CHAMPION):
        with pytest.raises(ActionError, match="DEPLOYED"):
            go(session, 1, mode)


def test_submitted_and_retired_versions_cannot_be_promoted(
    session: Session, add_version: Callable[..., ModelVersion]
) -> None:
    add_version(1, Status.SUBMITTED)
    add_version(2, Status.RETIRED)
    for n in (1, 2):
        for mode in (SHADOW, CHAMPION):
            with pytest.raises(ActionError, match="cannot promote"):
                go(session, n, mode)


def test_retiring_the_shadow_frees_the_slot(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    go(session, 2, SHADOW)
    retire(session, name="fraud_gbm", version=2, actor=VALIDATOR)
    assert actions_of(session)[-1] == "RETIRED" and champion_version(session) == 1
    model = session.get_one(Model, approved_v2.model_id)
    assert current_deployment(session, model, SHADOW) is None


def test_a_shadow_row_on_a_version_that_is_not_deployed_cannot_be_promoted(
    session: Session, champion_v1: ModelVersion, add_version: Callable[..., ModelVersion]
) -> None:
    # What a write that bypassed retire() would leave: an open shadow row on a RETIRED version.
    v2 = add_version(2, Status.RETIRED)
    session.add(
        Deployment(model_id=v2.model_id, version_id=v2.id, mode=SHADOW, promoted_by="x.val")
    )
    session.commit()
    with pytest.raises(ActionError, match=r"status is RETIRED"):
        go(session, 2, CHAMPION)


def add_finding(
    session: Session, version: ModelVersion, source: FindingSource,
    severity: Severity = Severity.HIGH,
) -> Finding:  # fmt: skip
    f = Finding(
        model_id=version.model_id, version_id=version.id, source=source, severity=severity,
        title="t", detail="d", metric="score_psi" if source is FindingSource.MONITORING else None,
    )  # fmt: skip
    session.add(f)
    session.flush()
    return f


def test_champion_promotion_closes_monitoring_findings(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    found = add_finding(session, champion_v1, FindingSource.MONITORING)
    go(session, 2, SHADOW)
    add_comparison(session, version=2, sim_days=3)
    dep = go(session, 2, CHAMPION)
    assert found.status is FindingStatus.CLOSED and found.closed_at is not None
    assert found.closed_by == VALIDATOR and found.closed_by_deployment_id == dep.id
    assert found.resolution == f"replaced by v2 (deployment {dep.id})"
    close = [a for a in audits(session) if a.action == "finding.close"]
    assert [(a.entity, a.entity_id, a.actor) for a in close] == [("finding", found.id, VALIDATOR)]


def test_promotion_leaves_validation_findings_alone(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion
) -> None:
    validation = add_finding(session, champion_v1, FindingSource.VALIDATION)
    shadows_own = add_finding(session, approved_v2, FindingSource.MONITORING, Severity.MEDIUM)
    go(session, 2, SHADOW)
    add_comparison(session, version=2, sim_days=3)
    go(session, 2, CHAMPION)
    assert validation.status is FindingStatus.OPEN and shadows_own.status is FindingStatus.OPEN
    assert "finding.close" not in [a.action for a in audits(session)]


def test_two_shadow_promotions_at_once_take_turns(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion,
    add_version: Callable[..., ModelVersion], race: Callable[..., Any],
) -> None:  # fmt: skip
    add_version(3, Status.APPROVED)
    go(session, 2, SHADOW)
    with pytest.raises(ActionError, match="v2 is already the shadow"):
        race(lambda other: go(other, 3, SHADOW))


def test_a_retirement_at_the_same_time_as_a_promotion_ends_its_deployment(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion,
    race: Callable[..., Any],
) -> None:  # fmt: skip
    go(session, 2, SHADOW)
    race(lambda other: retire(other, name="fraud_gbm", version=2, actor=VALIDATOR))
    assert status_of(session, 2) is Status.RETIRED
    model = session.get_one(Model, approved_v2.model_id)
    assert current_deployment(session, model, SHADOW) is None


def test_a_failure_part_way_through_a_promotion_leaves_nothing(
    session: Session, champion_v1: ModelVersion, approved_v2: ModelVersion,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    go(session, 2, SHADOW)
    add_comparison(session, version=2, sim_days=3)
    session.commit()
    before = (len(audits(session)), len(outbox(session)))

    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("planted")

    monkeypatch.setattr("rg_wb.actions.transition", fail)  # after the deployments changed
    with pytest.raises(RuntimeError, match="planted"):
        go(session, 2, CHAMPION)
    session.rollback()
    assert champion_version(session) == 1 and status_of(session, 1) is Status.DEPLOYED
    assert (len(audits(session)), len(outbox(session))) == before
