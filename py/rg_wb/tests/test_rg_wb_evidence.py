import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import joblib
import pytest
from sqlalchemy.orm import Session, object_session

from rg_common.inventory import Model, ModelVersion
from rg_common.objectstore import IntegrityError
from rg_common.settings import Settings
from rg_train.dataset import dataset_sha256
from rg_train.run import run
from rg_train.submit import submit
from rg_wb.evidence import Evidence, gather, load_artifacts, submitted_sha256
from rg_wb.metrics import COMPARED, compare
from rg_wb.suite import load_thresholds

SubmitEval = Callable[..., ModelVersion]


def gathered(version: ModelVersion, s3: Any, settings: Settings) -> Evidence:
    """gather() the way validate calls it: the files checked against the hashes submit recorded,
    numbers compared to thresholds.yaml's tolerance."""
    session = object_session(version)
    assert session is not None
    return gather(
        version, s3, settings, submitted=submitted_sha256(session, version),
        tolerance=load_thresholds()["recompute_tolerance"],
    )  # fmt: skip


def every_number(ev: Evidence) -> list[str]:
    """Each compared path the workbench has a number for: the mismatches of an empty eval.json."""
    return [
        f"{name}.{path}" for name, ours in ev.recomputed.items() for path in COMPARED
        if ours[path] is not None
    ]  # fmt: skip


def test_recomputation_matches_the_developer_on_the_small_model(
    settings: Settings, session: Session, s3: Any, submitted: ModelVersion
) -> None:
    ev = gathered(submitted, s3, settings)
    assert ev.dataset_sha256 == submitted.dataset_sha256
    assert ev.mismatches == []
    assert set(ev.recomputed) == {"champion", "logistic_regression", "rules_only"}


def test_small_evidence_matches_the_developer(small_evidence: Evidence) -> None:
    assert small_evidence.dataset_matches and small_evidence.mismatches == []
    assert small_evidence.held.sum() > 0


def test_a_changed_eval_number_is_a_mismatch(
    settings: Settings, s3: Any, submit_eval: SubmitEval
) -> None:
    v = submit_eval({"models.champion.brier": lambda b: b + 1e-5})
    assert [m.split(":")[0] for m in gathered(v, s3, settings).mismatches] == ["champion.brier"]


def test_an_eval_json_changed_after_submit_is_all_mismatches(
    settings: Settings, s3: Any, submit_eval: SubmitEval, small_artifacts: Path
) -> None:
    # Submitted with a number that differs; then the object store's copy is replaced by one that
    # matches the recomputation, which must not hide the difference.
    v = submit_eval({"models.champion.brier": lambda b: b + 1e-5})
    real = (small_artifacts / "eval.json").read_bytes()
    s3.put_object(Bucket="railguard", Key="models/fraud_gbm/1/eval.json", Body=real)
    ev = gathered(v, s3, settings)
    assert [m.split(":")[0] for m in ev.mismatches] == every_number(ev)


def test_compare_handles_none() -> None:  # Review Focus 4
    dev = {"rules_only": {"brier": None, "pr_auc": 0.1}}
    assert compare(dev, {"rules_only": {"brier": None, "pr_auc": 0.1}}, 1e-6) == []
    assert compare(dev, {"rules_only": {"brier": 0.2, "pr_auc": 0.1}}, 1e-6) == [
        "rules_only.brier: None vs 0.2"
    ]
    assert compare({"m": {"brier": 0.2}}, {"m": {"brier": None}}, 1e-6) == ["m.brier: 0.2 vs None"]
    assert compare({"m": {"brier": 0.2}}, {"m": {}}, 1e-6) == ["m.brier: 0.2 vs None"]
    assert compare({"m": {"brier": True}}, {"m": {"brier": 1.0}}, 1e-6) == ["m.brier: True vs 1.0"]


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b'{"models": []}', b"[" * 100_000,
     b'{"models": {"champion": {"brier": 1%s}}}' % (b"0" * 400)],
    ids=["not json", "a list", "models is a list", "nested too deep", "a huge number"],
)  # fmt: skip
def test_a_malformed_eval_json_is_mismatches_not_a_crash(
    settings: Settings, s3: Any, submit_eval: SubmitEval, body: bytes
) -> None:
    ev = gathered(submit_eval(body), s3, settings)
    assert [m.split(":")[0] for m in ev.mismatches] == every_number(ev)


def test_a_model_entry_that_is_not_an_object_is_mismatches(
    settings: Settings, s3: Any, submit_eval: SubmitEval
) -> None:
    mismatches = gathered(submit_eval({"models.champion": lambda _: 3}), s3, settings).mismatches
    assert [m.split(":")[0] for m in mismatches] == [f"champion.{p}" for p in COMPARED]


# Review Focus 3
@pytest.mark.parametrize("name", ["model.onnx", "model.joblib"])
def test_tampered_artifact_is_never_unpickled(
    session: Session, s3: Any, submitted: ModelVersion, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    s3.put_object(Bucket="railguard", Key=f"models/fraud_gbm/1/{name}", Body=b"not the model")
    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("unpickled"))
    with pytest.raises(IntegrityError, match=name):
        load_artifacts(submitted, s3, submitted_sha256(session, submitted))


@pytest.mark.parametrize("name", ["model.onnx", "model.joblib"])
def test_a_swapped_model_is_refused_even_when_the_inventory_was_edited_to_match(
    session: Session, s3: Any, submitted: ModelVersion, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    swapped = b"another model"
    s3.put_object(Bucket="railguard", Key=f"models/fraud_gbm/1/{name}", Body=swapped)
    if name == "model.onnx":
        submitted.artifact_sha256 = hashlib.sha256(swapped).hexdigest()
    else:
        sha256 = hashlib.sha256(swapped).hexdigest()
        submitted.meta = submitted.meta | {"sklearn_sha256": sha256}
    session.commit()
    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("unpickled"))
    with pytest.raises(IntegrityError, match=f"{name}.*submit recorded"):
        load_artifacts(submitted, s3, submitted_sha256(session, submitted))


def test_artifacts_are_read_from_the_bucket_the_version_names(
    session: Session, s3: Any, submitted: ModelVersion
) -> None:
    s3.create_bucket(Bucket="archive")
    for o in s3.list_objects_v2(Bucket="railguard")["Contents"]:
        s3.copy_object(Bucket="archive", Key=o["Key"],
                       CopySource={"Bucket": "railguard", "Key": o["Key"]})  # fmt: skip
        s3.delete_object(Bucket="railguard", Key=o["Key"])
    submitted.artifact_uri = submitted.artifact_uri.replace("s3://railguard/", "s3://archive/")
    session.commit()
    assert load_artifacts(submitted, s3, submitted_sha256(session, submitted)).eval


def test_a_hash_from_before_logs_were_hashed_as_cents_still_matches(
    settings: Settings, s3: Any, submitted: ModelVersion, session: Session, small_evidence: Evidence
) -> None:
    old = dataset_sha256(small_evidence.dataset.frame, raw_logs=True)
    assert old != small_evidence.dataset_sha256
    submitted.dataset_sha256 = old
    submitted.meta = submitted.meta | {"dataset_sha256": old}
    session.commit()
    ev = gathered(submitted, s3, settings)
    assert ev.dataset_matches and ev.dataset_sha256 == old


def test_dataset_hash_mismatch_is_reported(
    settings: Settings, s3: Any, submitted: ModelVersion, session: Session
) -> None:
    # the inventory's copy, committed
    submitted.meta = submitted.meta | {"dataset_sha256": "0" * 64}
    session.commit()
    assert gathered(submitted, s3, settings).dataset_matches is False


def test_evidence_rebuilds_a_recent_negatives_dataset(
    settings: Settings, session: Session, s3: Any, registered: Model, small_run: Path,
    tmp_path: Path,
) -> None:  # fmt: skip
    out = run(small_run, 60, developer="anirud.dev", seed=5, trials=1, artifacts_dir=tmp_path,
              recent_positives=True, recent_negatives=True, recency_weight_days=14)  # fmt: skip
    version = submit(out, session, s3, "railguard", developer="anirud.dev")
    session.commit()
    ev = gathered(version, s3, settings)
    assert ev.dataset_matches is True
    assert (ev.dataset.frame["recent"] & ~ev.dataset.frame["is_fraud"]).any()


def test_evidence_rebuilds_an_old_meta_as_v1(
    settings: Settings, session: Session, s3: Any, registered: Model, small_run: Path,
    tmp_path: Path,
) -> None:  # fmt: skip
    """A meta from before features.v2 has no feature_spec_version; it rebuilds on v1 (ADR-014)."""
    out = run(small_run, 60, developer="anirud.dev", seed=5, trials=1, artifacts_dir=tmp_path,
              feature_spec="v1")  # fmt: skip
    version = submit(out, session, s3, "railguard", developer="anirud.dev")
    version.meta = {k: v for k, v in version.meta.items() if k != "feature_spec_version"}
    session.commit()
    ev = gathered(version, s3, settings)
    assert ev.dataset_matches is True
    assert ev.dataset.feature_spec == "v1"
