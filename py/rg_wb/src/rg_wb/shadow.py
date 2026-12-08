"""Compare a shadow model with what was decided over one replay run (spec 11.4)."""

import json
import time
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from confluent_kafka import Consumer
from sqlalchemy.orm import Session

from rg_common.inventory import DeploymentMode, ModelVersion, ShadowComparison, audit
from rg_common.objectstore import put_bytes, s3_uri
from rg_common.settings import Settings
from rg_train.evaluate import BANNER
from rg_wb.actions import ActionError, _find, current_deployment
from rg_wb.identity import refuse_developer
from rg_wb.suite.stab import psi

SHADOW_TOPIC = "payments.shadow.v1"
DECISIONS_TOPIC = "payments.decisions.v1"
UNHELD = "ALLOW"
Rec = Mapping[str, Any]  # a JSON record


def _rate(decisions: list[str]) -> float | None:
    return sum(d != UNHELD for d in decisions) / len(decisions) if decisions else None


def summarise(shadow: Sequence[Rec], decisions: Mapping[str, Rec]) -> dict[str, Any]:
    """Shadow records that have a champion decision, compared with it.

    Rules-only decisions carry no score: score_psi is null and disagreements rank by the
    challenger's score instead of the score gap.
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
    return {
        "payments": len(pairs),
        "sim_days": len(
            {
                r["event_time"][:10]  # UTC date: event_time ends in Z
                for r, _ in pairs
            }
        ),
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
        "early_recall": {"value": None, "reason": "waits for M8's label log"},
    }


def _idle_over(last: float | None, *, now: float, idle_s: float) -> bool:
    """Idle time counts from the first record; before it only the overall timeout applies."""
    return last is not None and now - last >= idle_s


def read_shadow(
    bootstrap: str, run_id: str, name: str, version: int, idle_s: float, timeout_s: float
) -> tuple[list[Rec], dict[str, Rec]]:
    """The shadow records of this run for model `name` version `version`, and its decisions by UETR.

    Reads both topics from the start, like rg_sim.collect, until idle_s passes with no record
    of the run (counted from the first one) or timeout_s runs out.
    """
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": f"rg-shadow-{uuid.uuid4()}",
            "auto.offset.reset": "earliest",
            "isolation.level": "read_committed",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([SHADOW_TOPIC, DECISIONS_TOPIC])
    records: list[Rec] = []
    decisions: dict[str, Rec] = {}
    deadline = time.monotonic() + timeout_s
    last: float | None = None
    try:
        while time.monotonic() < deadline:
            message = consumer.poll(0.5)
            if message is None or message.error():
                if _idle_over(last, now=time.monotonic(), idle_s=idle_s):
                    break
                continue
            raw = message.headers()
            pairs = raw.items() if isinstance(raw, dict) else (raw or [])
            headers = {k: v.decode() if isinstance(v, bytes) else v for k, v in pairs}
            body = message.value()
            if headers.get("rg-run-id") != run_id or body is None:
                continue
            last = time.monotonic()
            value = json.loads(body)
            if message.topic() == DECISIONS_TOPIC:
                decisions[value["uetr"]] = value
            elif value["model_name"] == name and value["model_version"] == version:
                records.append(value)
    finally:
        consumer.close()
    return records, decisions


def compare_shadow(
    session: Session, client: Any, settings: Settings, *,
    name: str, version: int, actor: str, run_id: str,
    idle_s: float = 15.0, timeout_s: float = 600.0,
) -> ShadowComparison:  # fmt: skip
    """Compare the shadow with the model's champion (or its rules-only decisions) over one run."""
    model, mv = _find(session, name, version)
    refuse_developer(actor, mv.developer, "compare a shadow", what="comparison")
    shadow = current_deployment(session, model, DeploymentMode.SHADOW)
    if shadow is None or shadow.version_id != mv.id:
        raise ActionError(f"cannot compare {name} v{version}: it is not the current shadow")
    champion = current_deployment(session, model, DeploymentMode.CHAMPION)
    champion_number = (
        None if champion is None else session.get_one(ModelVersion, champion.version_id).version
    )
    records, decisions = read_shadow(
        settings.rg_kafka_bootstrap, run_id, name, version, idle_s, timeout_s
    )
    # days scored under a different champion, or by another model, are never mixed in
    records = [
        r for r in records
        if r["champion_version"] == champion_number
        and r["model_name"] == name and r["model_version"] == version
    ]  # fmt: skip
    summary = summarise(records, decisions)
    if summary["payments"] == 0:
        raise ActionError(f"no shadow records for {name} v{version} in run {run_id}")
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
        "run_id": run_id, "summary": summary,
    }  # fmt: skip
    key = f"reports/{name}/{version}/shadow-{row.id}.json"
    row.report_sha256 = put_bytes(
        client, settings.s3_bucket, key, json.dumps(report, indent=2).encode()
    )
    row.report_uri = s3_uri(settings.s3_bucket, key)
    audit(session, actor=actor, action="shadow.compare", entity="shadow_comparison",
          entity_id=row.id, payload={"model": name, "version": version, "run_id": run_id,
                                     "sim_days": row.sim_days})  # fmt: skip
    session.flush()
    return row
