"""What a validation run judges (spec 10.5, M5 plan D5, D7): the submitted artifacts read back with
their hashes checked, the training dataset rebuilt from the simulated world, the champion rescored
by its ONNX graph, both baselines refitted, and the developer's eval.json numbers recomputed.

Nothing here reads a number from eval.json except to compare against it.
"""

import io
import json
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import polars as pl

from rg_common.inventory import ModelVersion
from rg_common.objectstore import get_verified, parse_s3_uri
from rg_common.settings import Settings
from rg_train.baseline import fit_logistic, rules_only
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.dataset import Dataset, build_dataset
from rg_train.export import onnx_probability
from rg_train.scored import Bools, Floats, ScoredModel, binary_model
from rg_wb.metrics import compare, model_metrics

TOLERANCE = 1e-6


@dataclass(frozen=True)
class Artifacts:
    onnx: bytes
    model: Any  # the fitted scikit-learn model from model.joblib
    meta: dict[str, Any]  # the inventory's copy of model_meta.json
    eval: dict[str, Any]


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


def load_artifacts(version: ModelVersion, client: Any, bucket: str) -> Artifacts:
    """model.onnx must match the inventory's artifact_sha256 and model.joblib the inventory meta's
    sklearn_sha256 before anything is unpickled (D5); either mismatch raises IntegrityError.
    eval.json isn't checked: it is only compared against, so changing it only adds mismatches."""
    _, onnx_key = parse_s3_uri(version.artifact_uri)
    prefix = onnx_key.rsplit("/", 1)[0]
    onnx = get_verified(client, bucket, onnx_key, version.artifact_sha256)
    pickled = get_verified(client, bucket, f"{prefix}/model.joblib", version.meta["sklearn_sha256"])
    body = client.get_object(Bucket=bucket, Key=f"{prefix}/eval.json")["Body"].read()
    try:
        evaluation = json.loads(body)
    except ValueError:  # not JSON, or not UTF-8
        evaluation = None
    # A malformed eval.json reads as empty, so every compared number becomes a mismatch.
    if not isinstance(evaluation, dict):
        evaluation = {}
    return Artifacts(onnx, joblib.load(io.BytesIO(pickled)), version.meta, evaluation)


def gather(version: ModelVersion, client: Any, settings: Settings) -> Evidence:
    """Load, rebuild, rescore and recompute (D7). Mismatches and a dataset hash that differs are
    reported in the Evidence, not raised; a changed artifact raises IntegrityError."""
    artifacts = load_artifacts(version, client, settings.s3_bucket)
    meta = artifacts.meta
    run_dir = settings.rg_runs_dir / meta["run_id"]
    dataset = build_dataset(run_dir, meta["label_as_of_day"])
    raw = {s: onnx_probability(artifacts.onnx, dataset.matrix(s)[0]) for s in ("train", "test")}
    calibrated = calibrate(raw["test"], CalibrationTable(**meta["calibration"]))

    # The inventory's seed, the one rg-train passed to both the baseline and the bootstrap.
    seed = meta["hyperparameters"]["random_state"]
    test = dataset.frame.filter(pl.col("split") == "test")
    rules_held, _ = rules_only(test)
    logistic = fit_logistic(dataset, seed)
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
        mismatches=compare(artifacts.eval.get("models"), recomputed, TOLERANCE),
        dataset_sha256=dataset.sha256,
        dataset_matches=dataset.sha256 == meta["dataset_sha256"] == version.dataset_sha256,
        scorer_cmd=settings.rg_scorer_cmd,
    )
