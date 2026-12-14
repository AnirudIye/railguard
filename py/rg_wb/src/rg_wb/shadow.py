"""Compare a shadow model with what was decided, from the monitor's logs (spec 11.4)."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from rg_common.drift import psi
from rg_common.inventory import (
    DeploymentMode,
    ModelVersion,
    MonitoringRun,
    ShadowComparison,
    audit,
)
from rg_common.objectstore import put_bytes, s3_uri
from rg_common.settings import Settings
from rg_monitor.metrics import EARLY_RECALL_WINDOW
from rg_train.evaluate import BANNER
from rg_wb.actions import ActionError, _find, current_deployment
from rg_wb.identity import refuse_developer

UNHELD = "ALLOW"
Rec = Mapping[str, Any]  # a JSON record


def _rate(decisions: list[str]) -> float | None:
    return sum(d != UNHELD for d in decisions) / len(decisions) if decisions else None


def summarise(
    shadow: Sequence[Rec], decisions: Mapping[str, Rec], closed: Sequence[int],
    fraud_labels: Mapping[str, int],
) -> dict[str, Any]:  # fmt: skip
    """Shadow records that have a champion decision, compared with it.

    `closed` are the shadow's closed sim days (R8); `fraud_labels` maps a UETR to the sim day its
    fraud label arrived. Rules-only decisions carry no score: score_psi is null and disagreements
    rank by the challenger's score instead of the score gap.
    """
    pairs = [(r, decisions[r["uetr"]]) for r in shadow if r["uetr"] in decisions]
    # rows where both scores exist: PSI and the score gap compare like with like
    both = [(r, d) for r, d in pairs if d["score"] is not None]
    if not pairs:
        psi_out: dict[str, Any] = {
            "value": None,
            "reason": "no shadow records with a champion decision",
        }
    elif not both:
        psi_out = {"value": None, "reason": "rules-only decisions carry no score"}
    else:
        value = psi(
            np.array([d["score"] for _, d in both]),
            np.array([r["score"] for r, _ in both]),
            10,
            1e-4,
        )
        psi_out = {"value": None if np.isnan(value) else value, "reason": None}

    differ = [
        (r, d) for r, d in (pairs if not both else both) if r["would_decide"] != d["decision"]
    ]
    if both:
        differ.sort(key=lambda p: abs(p[0]["score"] - p[1]["score"]), reverse=True)
    else:  # rules-only: no champion score at all, so rank by the challenger's
        differ.sort(key=lambda p: p[0]["score"], reverse=True)
    # PROGRESS Open 17: labels received by the latest closed day, for payments 7 or more days old
    latest = max(closed, default=None)
    labelled = [] if latest is None else [
        (r, d) for r, d in pairs
        if r["sim_day"] <= latest - EARLY_RECALL_WINDOW[1]
        and fraud_labels.get(r["uetr"], latest + 1) <= latest
    ]  # fmt: skip
    return {
        "payments": len(pairs),
        "sim_days": len(closed),
        "agreement": (
            sum(r["would_decide"] == d["decision"] for r, d in pairs) / len(pairs)
            if pairs
            else None
        ),
        "hold_rate": {
            "champion": _rate([d["decision"] for _, d in pairs]),
            "challenger": _rate([r["would_decide"] for r, _ in pairs]),
        },
        "score_psi": psi_out,
        "top_disagreements": [
            {
                "uetr": r["uetr"],
                "champion_score": d["score"],
                "challenger_score": r["score"],
                "champion_decision": d["decision"],
                "challenger_decision": r["would_decide"],
            }
            for r, d in differ[:20]
        ],  # fmt: skip
        "early_recall": {
            "champion": _rate([d["decision"] for _, d in labelled]),
            "challenger": _rate([r["would_decide"] for r, _ in labelled]),
            "labels": len(labelled),
        },
    }


def read_logs(
    session: Session, name: str, version: int, champion: int | None
) -> tuple[list[Rec], dict[str, Rec]]:
    """The shadow's records scored against `champion` (None: rules-only), and those payments'
    decisions by UETR, from the monitor's logs. A version is shadowed at most once (shadow
    promotion needs APPROVED), so all its records are from the current shadow deployment."""
    rows = session.execute(
        text(
            "SELECT DISTINCT ON (s.uetr) s.uetr, s.sim_day, s.score, s.would_decide, "
            "d.score AS champion_score, d.decision FROM shadow_log s "
            "JOIN decision_log d ON d.sim_day = s.sim_day AND d.uetr = s.uetr "
            "WHERE s.model_name = :n AND s.model_version = :v "
            "AND s.champion_version IS NOT DISTINCT FROM CAST(:c AS integer) "
            "ORDER BY s.uetr, s.kafka_offset, d.kafka_offset"  # a redelivered row counts once
        ),
        {"n": name, "v": version, "c": champion},
    ).mappings()
    records: list[Rec] = []
    decisions: dict[str, Rec] = {}
    for r in rows:
        records.append({k: r[k] for k in ("uetr", "sim_day", "score", "would_decide")})
        decisions[r["uetr"]] = {"score": r["champion_score"], "decision": r["decision"]}
    return records, decisions


def compare_shadow(
    session: Session, client: Any, settings: Settings, *,
    name: str, version: int, actor: str,
) -> ShadowComparison:  # fmt: skip
    """Compare the shadow with the model's champion (or its rules-only decisions) over the
    monitor's logs."""
    model, mv = _find(session, name, version)
    refuse_developer(actor, mv.developer, "compare a shadow", what="comparison")
    shadow = current_deployment(session, model, DeploymentMode.SHADOW)
    if shadow is None or shadow.version_id != mv.id:
        raise ActionError(f"cannot compare {name} v{version}: it is not the current shadow")
    champion = current_deployment(session, model, DeploymentMode.CHAMPION)
    champion_number = (
        None if champion is None else session.get_one(ModelVersion, champion.version_id).version
    )
    # days scored under a different champion, or by another model, are never mixed in
    records, decisions = read_logs(session, name, version, champion_number)
    closed = session.scalars(
        select(MonitoringRun.sim_day).where(
            MonitoringRun.version_id == mv.id, MonitoringRun.mode == DeploymentMode.SHADOW
        )
    ).all()
    fraud = session.execute(text("SELECT uetr, label_sim_day FROM label_log WHERE is_fraud"))
    summary = summarise(records, decisions, closed, {u: d for u, d in fraud})
    if summary["payments"] == 0:
        against = "rules-only decisions" if champion_number is None else f"v{champion_number}"
        raise ActionError(f"no shadow records for {name} v{version} against {against}")
    row = ShadowComparison(
        version_id=mv.id,
        champion_version_id=None if champion is None else champion.version_id,
        sim_days=summary["sim_days"], metrics=summary,
        report_uri="", report_sha256="", created_by=actor,
    )  # fmt: skip
    session.add(row)
    session.flush()  # the id names the report
    report = {
        "banner": BANNER, "model": name, "version": version, "champion_version": champion_number,
        "summary": summary,
    }  # fmt: skip
    key = f"reports/{name}/{version}/shadow-{row.id}.json"
    row.report_sha256 = put_bytes(
        client, settings.s3_bucket, key, json.dumps(report, indent=2).encode()
    )
    row.report_uri = s3_uri(settings.s3_bucket, key)
    audit(session, actor=actor, action="shadow.compare", entity="shadow_comparison",
          entity_id=row.id,
          payload={"model": name, "version": version, "sim_days": row.sim_days})  # fmt: skip
    session.flush()
    return row
