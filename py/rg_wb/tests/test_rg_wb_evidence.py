import json
from collections.abc import Callable
from typing import Any

import joblib
import pytest
from sqlalchemy.orm import Session

from rg_common.inventory import ModelVersion
from rg_common.objectstore import IntegrityError, parse_s3_uri
from rg_common.settings import Settings
from rg_wb.evidence import Evidence, gather, load_artifacts
from rg_wb.metrics import COMPARED, compare


def tamper_eval(s3: Any, version: ModelVersion, path: list[str], fn: Callable[[Any], Any]) -> None:
    """Rewrite one number in the version's uploaded eval.json."""
    bucket, onnx_key = parse_s3_uri(version.artifact_uri)
    key = onnx_key.replace("model.onnx", "eval.json")
    body = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    node = body
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = fn(node[path[-1]])
    s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(body).encode())


def test_recomputation_matches_the_developer_on_the_small_model(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion
) -> None:
    ev = gather(submitted, s3, settings)
    assert ev.dataset_sha256 == submitted.dataset_sha256
    assert ev.mismatches == []
    assert set(ev.recomputed) == {"champion", "logistic_regression", "rules_only"}


def test_small_evidence_matches_the_developer(small_evidence: Evidence) -> None:
    assert small_evidence.dataset_matches and small_evidence.mismatches == []
    assert small_evidence.held.sum() > 0


def test_a_changed_eval_number_is_a_mismatch(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion
) -> None:
    tamper_eval(s3, submitted, ["models", "champion", "brier"], lambda b: b + 1e-5)
    assert [m.split(":")[0] for m in gather(submitted, s3, settings).mismatches] == [
        "champion.brier"
    ]


def test_compare_handles_none() -> None:  # Review Focus 4
    dev = {"rules_only": {"brier": None, "pr_auc": 0.1}}
    assert compare(dev, {"rules_only": {"brier": None, "pr_auc": 0.1}}, 1e-6) == []
    assert compare(dev, {"rules_only": {"brier": 0.2, "pr_auc": 0.1}}, 1e-6) == [
        "rules_only.brier: None vs 0.2"
    ]
    assert compare({"m": {"brier": 0.2}}, {"m": {"brier": None}}, 1e-6) == ["m.brier: 0.2 vs None"]
    assert compare({"m": {"brier": 0.2}}, {"m": {}}, 1e-6) == ["m.brier: 0.2 vs None"]


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"models": []}'])
def test_a_malformed_eval_json_is_mismatches_not_a_crash(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion, body: bytes
) -> None:
    s3.put_object(Bucket="railguard", Key="models/fraud_gbm/1/eval.json", Body=body)
    ev = gather(submitted, s3, settings)
    every_number = [
        f"{name}.{path}" for name, ours in ev.recomputed.items() for path in COMPARED
        if ours[path] is not None
    ]  # fmt: skip
    assert [m.split(":")[0] for m in ev.mismatches] == every_number


def test_a_model_entry_that_is_not_an_object_is_mismatches(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion
) -> None:
    tamper_eval(s3, submitted, ["models", "champion"], lambda _: 3)
    mismatches = gather(submitted, s3, settings).mismatches
    assert [m.split(":")[0] for m in mismatches] == [f"champion.{p}" for p in COMPARED]


# Review Focus 3
@pytest.mark.parametrize("name", ["model.onnx", "model.joblib"])
def test_tampered_artifact_is_never_unpickled(
    settings: Settings, s3: Any, submitted: ModelVersion, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    s3.put_object(Bucket="railguard", Key=f"models/fraud_gbm/1/{name}", Body=b"not the model")
    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("unpickled"))
    with pytest.raises(IntegrityError, match=name):
        load_artifacts(submitted, s3, "railguard")


def test_dataset_hash_mismatch_is_reported(
    settings: Settings, s3: Any, submitted: ModelVersion, session: Session
) -> None:
    # the inventory's copy, committed
    submitted.meta = submitted.meta | {"dataset_sha256": "0" * 64}
    session.commit()
    assert gather(submitted, s3, settings).dataset_matches is False
