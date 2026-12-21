from collections.abc import Callable

from sqlalchemy.orm import Session
from typer.testing import Result

from rg_common.inventory import (
    Approval,
    ApprovalDecision,
    DeploymentMode,
    ModelVersion,
    MonitoringRun,
    Status,
)

Cli = Callable[..., Result]


def approve_until(session: Session, version: ModelVersion, day: int) -> None:
    session.add(Approval(version_id=version.id, approver="anirud.validator",
                         decision=ApprovalDecision.APPROVE, revalidate_by_sim_day=day))  # fmt: skip
    session.commit()


def monitor_reached(session: Session, version: ModelVersion, day: int) -> None:
    session.add(MonitoringRun(version_id=version.id, sim_day=day, mode=DeploymentMode.CHAMPION,
                              metrics={}, breaches=[]))  # fmt: skip
    session.commit()


def test_lists_overdue_and_due_versions_from_the_monitor_day(
    cli: Cli, session: Session, add_version: Callable[..., ModelVersion]
) -> None:
    v1 = add_version(1, Status.DEPLOYED)
    v2 = add_version(2, Status.APPROVED)
    v3 = add_version(3, Status.APPROVED)
    v4 = add_version(4, Status.RETIRED)
    approve_until(session, v1, 95)
    approve_until(session, v2, 100)
    approve_until(session, v3, 101)  # due after the monitor's day: not listed
    approve_until(session, v4, 50)  # retired: never due
    monitor_reached(session, v1, 99)
    monitor_reached(session, v1, 100)

    r = cli("due")
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    assert lines[0] == "as of sim-day 100 (the monitor's latest closed day)"
    assert lines[1:] == [
        "fraud_gbm v1  DEPLOYED  Tier 1  due sim-day 95  5 days overdue",
        "fraud_gbm v2  APPROVED  Tier 1  due sim-day 100  0 days overdue",
    ]


def test_as_of_day_overrides_the_monitor(
    cli: Cli, session: Session, add_version: Callable[..., ModelVersion]
) -> None:
    v1 = add_version(1, Status.APPROVED)
    approve_until(session, v1, 95)
    monitor_reached(session, v1, 100)
    r = cli("due", "--as-of-day", "90")
    assert r.exit_code == 0, r.output
    assert r.output.splitlines() == ["as of sim-day 90", "nothing due"]


def test_without_a_monitor_day_as_of_day_is_required(
    cli: Cli, session: Session, add_version: Callable[..., ModelVersion]
) -> None:
    approve_until(session, add_version(1, Status.APPROVED), 95)
    r = cli("due")
    assert r.exit_code == 1
    assert "--as-of-day" in r.output


def test_only_the_latest_approval_counts(
    cli: Cli, session: Session, add_version: Callable[..., ModelVersion]
) -> None:
    v1 = add_version(1, Status.DEPLOYED)
    approve_until(session, v1, 95)
    approve_until(session, v1, 120)  # revalidated: the old day no longer applies
    v2 = add_version(2, Status.APPROVED)
    no_day = Approval(version_id=v2.id, approver="anirud.validator",
                      decision=ApprovalDecision.APPROVE, revalidate_by_sim_day=None)  # fmt: skip
    session.add(no_day)
    session.commit()
    r = cli("due", "--as-of-day", "100")
    assert r.exit_code == 0, r.output
    assert r.output.splitlines() == ["as of sim-day 100", "nothing due"]
