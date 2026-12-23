"""What a validation run judges (spec 10.5, M5 plan D5, D7): the submitted artifacts read back with
their hashes checked, the training dataset rebuilt from the simulated world, the champion rescored
by its ONNX graph, both baselines refitted, and the developer's eval.json numbers recomputed.

Nothing here reads a number from eval.json except to compare against it.
"""

import hashlib
import io
import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import polars as pl
from sqlalchemy import select
from sqlalchemy.orm import Session

from rg_common.inventory import AuditLog, ModelVersion
from rg_common.objectstore import IntegrityError, get_verified, parse_s3_uri
from rg_common.settings import Settings
from rg_credit.dataset import build_credit_dataset
from rg_credit.policy import policy_held
from rg_credit.run import credit_logistic, dataset_facts, kind_of
from rg_train.baseline import fit_logistic, rules_only
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.dataset import Dataset, build_dataset, dataset_sha256
from rg_train.export import onnx_probability
from rg_train.scored import Bools, Floats, ScoredModel, binary_model
from rg_wb.metrics import compare, model_metrics


@dataclass(frozen=True)
class Artifacts:
    onnx: bytes
    model: Any  # the fitted scikit-learn model from model.joblib
    meta: dict[str, Any]  # the inventory's copy of model_meta.json
    eval: dict[str, Any]
    eval_changed: str | None = None  # set when eval.json no longer has its submitted sha256


@dataclass(frozen=True)
class Evidence:
    artifacts: Artifacts
    dataset: Dataset
    run_dir: Path
    raw: dict[str, Floats]  # the champion's ONNX scores, "train" and "test"
    calibrated: Floats  # test
    held: Bools  # test, calibrated >= t_hold
    baselines: dict[str, ScoredModel]
    recomputed: dict[str, dict[str, Any]]  # keyed like eval["models"]
    mismatches: list[str]
    dataset_sha256: str  # the rebuilt dataset's
    dataset_matches: bool
    scorer_cmd: str  # settings.rg_scorer_cmd: how PAR-002, OPS-001 and EXPL-002 run scorer.jar
    tolerance: float  # thresholds.yaml's recompute_tolerance, which the mismatches used
    meta_mismatches: tuple[str, ...] = ()  # credit: meta fields the rebuilt dataset contradicts
    domain: str = "payments"  # the meta's; "credit" is the batch model on loan data (ADR-016)


def submitted_sha256(session: Session, version: ModelVersion) -> dict[str, str]:
    """The sha256 of each file submit uploaded, from the version's append-only version.submit
    audit row."""
    payload = session.scalars(
        select(AuditLog.payload).where(
            AuditLog.action == "version.submit",
            AuditLog.entity == "model_version",
            AuditLog.entity_id == version.id,
        )
    ).one()
    return dict(payload["sha256"])


def load_artifacts(version: ModelVersion, client: Any, submitted: Mapping[str, str]) -> Artifacts:
    """submitted: submitted_sha256's hashes. model.onnx and model.joblib must match theirs, and so
    must the inventory's own copies of the two hashes, before anything is unpickled (D5); a mismatch
    raises IntegrityError. An eval.json that was changed after submit, or is malformed, reads as
    empty, so every compared number becomes a mismatch: an edit can't hide a difference."""
    for name, sha256 in (
        ("model.onnx", version.artifact_sha256),
        ("model.joblib", version.meta["sklearn_sha256"]),
    ):
        if sha256 != submitted[name]:
            raise IntegrityError(
                f"{name}: the inventory has sha256 {sha256}, but submit recorded {submitted[name]}"
            )
    bucket, onnx_key = parse_s3_uri(version.artifact_uri)
    prefix = onnx_key.rsplit("/", 1)[0]
    onnx = get_verified(client, bucket, onnx_key, submitted["model.onnx"])
    pickled = get_verified(client, bucket, f"{prefix}/model.joblib", submitted["model.joblib"])
    # Hashed here, not by get_verified, so the finding can quote the hash it found.
    body = client.get_object(Bucket=bucket, Key=f"{prefix}/eval.json")["Body"].read()
    found = hashlib.sha256(body).hexdigest()
    changed = None
    if found != submitted["eval.json"]:
        changed = f"eval.json changed after submit: sha256 {submitted['eval.json']} vs {found}"
    try:
        # As floats: a 400-digit integer can't be subtracted from one, and becomes infinity.
        evaluation = None if changed else json.loads(body, parse_int=float)
    except (ValueError, RecursionError):  # not JSON, not UTF-8, or nested too deep
        evaluation = None
    if not isinstance(evaluation, dict):
        evaluation = {}
    return Artifacts(onnx, joblib.load(io.BytesIO(pickled)), version.meta, evaluation, changed)


def rebuilt_sha256(dataset: Dataset, recorded: str) -> str:
    """The rebuilt dataset's hash, taken the older way if that is how the recorded one was."""
    if dataset.sha256 != recorded:
        older = dataset_sha256(dataset.frame, dataset.spec.names, raw_logs=True)
        if older == recorded:
            return older
    return dataset.sha256


def gather(
    version: ModelVersion, client: Any, settings: Settings, *, submitted: Mapping[str, str],
    tolerance: float,
) -> Evidence:  # fmt: skip
    """Load, rebuild, rescore and recompute (D7). Mismatches beyond tolerance and a dataset hash
    that differs are reported in the Evidence, not raised; a changed model.onnx or model.joblib
    raises IntegrityError."""
    artifacts = load_artifacts(version, client, submitted)
    meta = artifacts.meta
    run_dir = settings.rg_runs_dir / meta["run_id"]
    # The inventory's seed, the one training passed to both the baseline and the bootstrap.
    seed = meta["hyperparameters"]["random_state"]
    domain = meta.get("domain", "payments")
    meta_mismatches: tuple[str, ...] = ()
    if domain == "credit":
        dataset = build_credit_dataset(run_dir)
        # A payments rebuild uses the meta's as-of day, so a false one changes the hash. This one
        # doesn't, so the fields are checked by name.
        meta_mismatches = tuple(
            f"{name}: {meta.get(name)!r} vs {value!r}"
            for name, value in dataset_facts(dataset, kind_of(artifacts.model)).items()
            if meta.get(name) != value
        )
        test = dataset.frame.filter(pl.col("split") == "test")
        rules_held = policy_held(test)
        logistic = credit_logistic(dataset, seed)
    elif domain == "payments":
        dataset = build_dataset(
            run_dir,
            meta["label_as_of_day"],
            feature_spec=meta.get("feature_spec_version", "v1"),
            **meta.get("training_rule", {}),
        )
        test = dataset.frame.filter(pl.col("split") == "test")
        rules_held, _ = rules_only(test)
        logistic = fit_logistic(dataset, seed)
    else:
        raise ValueError(f"model_meta.json has an unknown domain {domain!r}")
    raw = {s: onnx_probability(artifacts.onnx, dataset.matrix(s)[0]) for s in ("train", "test")}
    calibrated = calibrate(raw["test"], CalibrationTable(**meta["calibration"]))

    assert logistic.t_hold is not None  # a probability model always has one
    measure = partial(
        model_metrics,
        test["is_fraud"].to_numpy().astype(np.float64),
        test["amount_cents"].to_numpy().astype(np.float64),
        test["day"].to_numpy(),
        rules_hold_rate=float(rules_held.mean()),
        seed=seed,
    )
    recomputed = {
        "champion": measure(
            raw["test"], calibrated=calibrated, t_hold=meta["t_hold"], t_block=meta["t_block"]
        ),
        "logistic_regression": measure(
            logistic.raw,
            calibrated=logistic.calibrated,
            t_hold=logistic.t_hold,
            t_block=logistic.t_block,
        ),
        # Held when a rule fires: the rules' 0/1 score reaches 1.
        "rules_only": measure(
            rules_held.astype(np.float64), calibrated=None, t_hold=1.0, t_block=None
        ),
    }
    rebuilt = rebuilt_sha256(dataset, version.dataset_sha256)
    return Evidence(
        artifacts=artifacts,
        dataset=dataset,
        run_dir=run_dir,
        raw=raw,
        calibrated=calibrated,
        held=calibrated >= meta["t_hold"],
        baselines={
            "logistic_regression": logistic,
            "rules_only": binary_model("rules_only", rules_held),
        },
        recomputed=recomputed,
        mismatches=compare(artifacts.eval.get("models"), recomputed, tolerance),
        dataset_sha256=rebuilt,
        dataset_matches=rebuilt == meta["dataset_sha256"] == version.dataset_sha256,
        scorer_cmd=settings.rg_scorer_cmd,
        tolerance=tolerance,
        meta_mismatches=meta_mismatches,
        domain=domain,
    )
