"""rg-train submit (M5 plan D5, D6): upload a version's artifacts and insert it into the inventory
as SUBMITTED. The caller commits."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from rg_common.inventory import Model, ModelVersion, Status, add_unique, audit
from rg_common.objectstore import put_bytes, s3_uri

SUBMITTED_FILES = ("model.onnx", "model.joblib", "model_meta.json", "eval.json", "eval.html")
HASHED_IN_META = {"model.onnx": "onnx_sha256", "model.joblib": "sklearn_sha256"}


class SubmitError(Exception):
    """The artifact folder can't be submitted."""


def submit(
    artifact_dir: Path, session: Session, client: Any, bucket: str, *, developer: str
) -> ModelVersion:
    """developer is the configured developer identity (RG_DEVELOPER_IDENTITY). The meta's
    developer must equal it exactly, because it becomes the version's developer, which every
    independence check compares against, and the submit's audit actor (Review Focus 2)."""
    for name in SUBMITTED_FILES:
        if not (artifact_dir / name).is_file():
            raise SubmitError(f"{name} is missing from {artifact_dir}")
    files = {name: (artifact_dir / name).read_bytes() for name in SUBMITTED_FILES}
    hashes = {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}
    meta = json.loads(files["model_meta.json"])
    for name, field in HASHED_IN_META.items():
        if hashes[name] != meta.get(field):
            raise SubmitError(f"{name} does not match {field} in model_meta.json")
    number, folder = meta["version"], artifact_dir.resolve().name
    if re.fullmatch(r"v\d+", folder) and folder != f"v{number}":
        raise SubmitError(f"{folder} holds version {number}, by its model_meta.json")
    if meta.get("developer") != developer:
        raise SubmitError(
            f"model_meta.json names developer {meta.get('developer')!r}, not the configured "
            f"developer identity {developer!r}"
        )

    model = session.scalars(select(Model).where(Model.name == meta["model_name"])).first()
    if model is None:
        raise SubmitError(f"model {meta['model_name']} is not registered")
    prefix = f"models/{model.name}/{number}"
    version = ModelVersion(
        model_id=model.id,
        version=number,
        status=Status.SUBMITTED,
        artifact_uri=s3_uri(bucket, f"{prefix}/model.onnx"),
        artifact_sha256=hashes["model.onnx"],
        meta=meta,
        feature_spec_version=meta["feature_spec_version"],
        developer=developer,
        git_commit=meta["git_commit"],
        dataset_sha256=meta["dataset_sha256"],
    )
    # Before the upload: a submit that loses the number to another must not replace its files.
    if not add_unique(session, version):
        raise SubmitError(f"version {number} of {model.name} already exists")
    for name, body in files.items():
        put_bytes(client, bucket, f"{prefix}/{name}", body)
    audit(
        session,
        actor=developer,
        action="version.submit",
        entity="model_version",
        entity_id=version.id,
        payload={"version": number, "sha256": hashes},
    )
    return version
