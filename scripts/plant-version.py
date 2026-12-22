"""Plants a fraud_gbm version in the inventory, as a write that skipped the workbench would.

M6 plan D10. It exists only for the gate tests (spec 13.1: the scorer refuses a tampered artifact
and an unapproved version) and demo-m6; never use it in normal flows. Synthetic data only.

In one transaction: registers fraud_gbm if missing, uploads the artifact's files under
models/fraud_gbm/<N>/ (with --corrupt-byte, one byte of model.onnx flipped after its sha256 was
taken), ends any open deployment of the same mode (so registry-api never sees two), and inserts the
version with the true sha256 and the given status, its deployment, its outbox event and the audit
row test.plant_version, so the bypass is visible.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from rg_common.inventory import (
    Deployment,
    DeploymentMode,
    Level,
    LifecycleAction,
    Model,
    ModelVersion,
    Status,
    audit,
    lifecycle_event,
    make_engine,
)
from rg_common.objectstore import put_bytes, s3_client, s3_uri
from rg_common.settings import Settings
from rg_train.submit import SUBMITTED_FILES
from rg_wb.actions import current_deployment, register_model

NAME = "fraud_gbm"
ACTOR = "plant-version"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="src", type=Path, required=True, help="an artifact folder")
    parser.add_argument("--version", type=int, required=True)
    parser.add_argument("--status", choices=[s.value for s in Status], required=True)
    parser.add_argument("--mode", choices=["shadow", "champion"], required=True)
    parser.add_argument("--corrupt-byte", action="store_true", help="flip one byte of model.onnx")
    args = parser.parse_args()
    print(
        "WARNING: plant-version skips the workbench (no validation, approval or promotion checks) "
        "and exists only for gate tests.",
        file=sys.stderr,
    )

    files = {n: (args.src / n).read_bytes() for n in SUBMITTED_FILES if (args.src / n).is_file()}
    if "model.onnx" not in files or "model_meta.json" not in files:
        sys.exit(f"{args.src} needs model.onnx and model_meta.json")
    sha256 = hashlib.sha256(files["model.onnx"]).hexdigest()
    meta = {**json.loads(files["model_meta.json"]), "model_name": NAME, "version": args.version}
    files["model_meta.json"] = (json.dumps(meta, indent=2) + "\n").encode()
    if args.corrupt_byte:
        onnx = bytearray(files["model.onnx"])
        onnx[len(onnx) // 2] ^= 0xFF
        files["model.onnx"] = bytes(onnx)
    mode = DeploymentMode(args.mode.upper())

    settings = Settings()  # type: ignore[call-arg]
    engine = make_engine(settings.database_url)
    client = s3_client(settings)
    with Session(engine) as session, session.begin():  # commits on success, else rolls back
        model = session.scalar(select(Model).where(Model.name == NAME)) or register_model(
            session,
            actor=ACTOR,
            name=NAME,
            purpose="Hold or block suspected fraud on simulated instant payments",
            materiality=Level.HIGH,
            complexity=Level.HIGH,
        )
        taken = session.scalar(
            select(ModelVersion.id).where(
                ModelVersion.model_id == model.id, ModelVersion.version == args.version
            )
        )
        if taken is not None:  # checked before the upload, which would overwrite its files
            sys.exit(f"{NAME} v{args.version} already exists; plant another version number")
        prefix = f"models/{NAME}/{args.version}"
        for name, data in files.items():
            put_bytes(client, settings.s3_bucket, f"{prefix}/{name}", data)
        ended = current_deployment(session, model, mode)
        if ended is not None:
            ended.ended_at = datetime.now(UTC)
        version = ModelVersion(
            model_id=model.id,
            version=args.version,
            status=Status(args.status),
            artifact_uri=s3_uri(settings.s3_bucket, f"{prefix}/model.onnx"),
            artifact_sha256=sha256,
            meta=meta,
            feature_spec_version=meta.get("feature_spec_version", ""),
            developer=meta.get("developer", ACTOR),
            git_commit=meta.get("git_commit", ""),
            dataset_sha256=meta.get("dataset_sha256", ""),
        )
        session.add(version)
        session.flush()
        deployment = Deployment(
            model_id=model.id, version_id=version.id, mode=mode, promoted_by=ACTOR
        )
        session.add(deployment)
        session.flush()
        action = (
            LifecycleAction.PROMOTED_CHAMPION
            if mode is DeploymentMode.CHAMPION
            else LifecycleAction.PROMOTED_SHADOW
        )
        lifecycle_event(session, version=version, action=action, actor=ACTOR)
        planted = {
            "version": args.version,
            "status": args.status,
            "mode": mode.value,
            "artifact_sha256": sha256,
            "corrupt_byte": args.corrupt_byte,
            "deployment_id": deployment.id,
            "ended_deployment_id": ended.id if ended else None,
        }
        audit(
            session,
            actor=ACTOR,
            action="test.plant_version",
            entity="model_version",
            entity_id=version.id,
            payload=planted,
        )
    engine.dispose()
    print(json.dumps({"planted": f"{NAME} v{args.version}", **planted}))


if __name__ == "__main__":
    main()
