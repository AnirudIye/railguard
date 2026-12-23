"""rg-train saves the fitted model; submit uploads a version and inserts it as SUBMITTED
(M5 plan D5, D6)."""

import hashlib
import io
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import CliRunner, Result

from rg_common.inventory import AuditLog, Model, ModelVersion, Status
from rg_train.cli import app
from rg_train.submit import SUBMITTED_FILES, SubmitError, submit


def last_audit(session: Session) -> AuditLog:
    return session.scalars(select(AuditLog).order_by(AuditLog.id.desc())).first()  # type: ignore[return-value]


def test_run_saves_the_fitted_model(small_artifacts: Path) -> None:
    meta = json.loads((small_artifacts / "model_meta.json").read_text())
    blob = (small_artifacts / "model.joblib").read_bytes()
    assert hashlib.sha256(blob).hexdigest() == meta["sklearn_sha256"]
    model = joblib.load(io.BytesIO(blob))
    x = np.asarray([g["features"] for g in meta["golden_vectors"]], dtype=np.float32)
    raw = [g["raw"] for g in meta["golden_vectors"]]
    assert np.max(np.abs(model.predict_proba(x)[:, 1] - raw)) <= 1e-5


def test_submit_uploads_and_inserts(
    session: Session, s3: Any, registered: Model, small_artifacts: Path
) -> None:
    v = submit(small_artifacts, session, s3, "railguard", developer="anirud.dev")
    meta = json.loads((small_artifacts / "model_meta.json").read_text())
    assert v.status is Status.SUBMITTED and v.version == 1 and v.developer == "anirud.dev"
    assert v.artifact_uri == "s3://railguard/models/fraud_gbm/1/model.onnx"
    assert v.artifact_sha256 == meta["onnx_sha256"] and v.meta == meta
    assert v.git_commit == meta["git_commit"] and v.dataset_sha256 == meta["dataset_sha256"]
    assert v.feature_spec_version == meta["feature_spec_version"]
    keys = {o["Key"] for o in s3.list_objects_v2(Bucket="railguard")["Contents"]}
    assert {f"models/fraud_gbm/1/{n}" for n in SUBMITTED_FILES} == keys
    entry = last_audit(session)
    assert entry.action == "version.submit" and entry.entity_id == v.id
    assert entry.payload["version"] == 1 and set(entry.payload["sha256"]) == set(SUBMITTED_FILES)


def test_submit_refuses_a_second_copy(
    session: Session, s3: Any, registered: Model, small_artifacts: Path
) -> None:
    submit(small_artifacts, session, s3, "railguard", developer="anirud.dev")
    with pytest.raises(SubmitError, match="version 1 .* exists"):
        submit(small_artifacts, session, s3, "railguard", developer="anirud.dev")


def test_two_submits_of_a_version_at_once_keep_the_first_ones_files(
    session: Session, s3: Any, registered: Model, small_artifacts: Path, tmp_path: Path,
    race: Callable[..., Any],
) -> None:  # fmt: skip
    session.commit()
    second = shutil.copytree(small_artifacts, tmp_path / "v1")
    (second / "eval.json").write_text("{}")
    submit(small_artifacts, session, s3, "railguard", developer="anirud.dev")
    with pytest.raises(SubmitError, match="version 1 .* exists"):
        race(lambda other: submit(second, other, s3, "railguard", developer="anirud.dev"))
    stored = s3.get_object(Bucket="railguard", Key="models/fraud_gbm/1/eval.json")["Body"].read()
    assert stored == (small_artifacts / "eval.json").read_bytes()


def test_submit_refuses_a_folder_named_for_another_version(
    session: Session, s3: Any, registered: Model, small_artifacts: Path, tmp_path: Path
) -> None:
    renamed = shutil.copytree(small_artifacts, tmp_path / "v2")
    with pytest.raises(SubmitError, match="v2 holds version 1"):
        submit(renamed, session, s3, "railguard", developer="anirud.dev")
    assert "Contents" not in s3.list_objects_v2(Bucket="railguard")


def test_submit_refuses_an_unregistered_model(
    session: Session, s3: Any, small_artifacts: Path
) -> None:
    with pytest.raises(SubmitError, match="fraud_gbm is not registered"):
        submit(small_artifacts, session, s3, "railguard", developer="anirud.dev")
    assert "Contents" not in s3.list_objects_v2(Bucket="railguard")


def test_submit_refuses_a_folder_without_model_joblib(
    session: Session, s3: Any, registered: Model, small_artifacts: Path, tmp_path: Path
) -> None:
    old = tmp_path / "v1"
    shutil.copytree(small_artifacts, old)
    (old / "model.joblib").unlink()
    with pytest.raises(SubmitError, match="model.joblib is missing"):
        submit(old, session, s3, "railguard", developer="anirud.dev")


@pytest.mark.parametrize(
    ("name", "field"), [("model.onnx", "onnx_sha256"), ("model.joblib", "sklearn_sha256")]
)
def test_submit_refuses_a_changed_model(
    session: Session, s3: Any, registered: Model, small_artifacts: Path, tmp_path: Path,
    name: str, field: str,
) -> None:  # fmt: skip
    changed = tmp_path / "v1"
    shutil.copytree(small_artifacts, changed)
    with (changed / name).open("ab") as f:
        f.write(b"x")
    with pytest.raises(SubmitError, match=f"{name} does not match {field}"):
        submit(changed, session, s3, "railguard", developer="anirud.dev")
    assert "Contents" not in s3.list_objects_v2(Bucket="railguard")
    assert session.scalars(select(ModelVersion)).first() is None


def invoke_submit(settings: Any, monkeypatch: pytest.MonkeyPatch, folder: Path) -> Result:
    for key, value in settings.model_dump().items():
        monkeypatch.setenv(key.upper(), str(value))
    monkeypatch.setenv("S3_ENDPOINT", "https://s3.amazonaws.com")  # an endpoint moto intercepts
    return CliRunner().invoke(app, ["submit", str(folder)])


def test_submit_command_prints_the_version_and_prefix(
    settings: Any, s3: Any, registered: Model, session: Session, small_artifacts: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    session.commit()
    result = invoke_submit(settings, monkeypatch, small_artifacts)
    assert result.exit_code == 0, result.output
    assert "fraud_gbm v1" in result.output and "s3://railguard/models/fraud_gbm/1/" in result.output


def test_submit_command_refuses_a_developer_other_than_the_configured_one(  # Review Focus 2
    settings: Any, s3: Any, registered: Model, session: Session, small_artifacts: Path,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    session.commit()
    folder = tmp_path / "v1"
    shutil.copytree(small_artifacts, folder)
    meta = json.loads((folder / "model_meta.json").read_text())
    (folder / "model_meta.json").write_text(json.dumps(meta | {"developer": "Anirud.Dev"}))
    result = invoke_submit(settings, monkeypatch, folder)
    assert result.exit_code == 1 and "'Anirud.Dev'" in result.output, result.output
    assert "Contents" not in s3.list_objects_v2(Bucket="railguard")
    assert session.scalars(select(ModelVersion)).first() is None
