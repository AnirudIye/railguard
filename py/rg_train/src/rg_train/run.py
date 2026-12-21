"""rg-train run (spec 14 M3, M3 plan D7): dataset, search, calibration and thresholds, both
baselines, the out-of-time evaluation, ONNX export with PAR-001, golden vectors and the reason
reference, written as a new artifacts/v<N>/ that never overwrites an earlier version.

PAR-001 is checked right after the search, before anything is written: a model whose ONNX graph
disagrees with scikit-learn by more than 1e-5 on the test split leaves no version folder behind.
The champion is then calibrated, thresholded and evaluated on the ONNX graph's own scores.
"""

import hashlib
import io
import json
import os
import platform
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import polars as pl

from rg_common.drift import bin_edges, shares
from rg_common.features import load_feature_spec
from rg_train.baseline import fit_logistic, rules_only
from rg_train.calibration import calibrate
from rg_train.dataset import Dataset, build_dataset
from rg_train.evaluate import evaluate, render_eval
from rg_train.export import (
    PARITY_TOLERANCE,
    TARGET_OPSET,
    export_onnx,
    golden_vectors,
    missing_meta_fields,
    onnx_max_abs_diff,
    onnx_probability,
)
from rg_train.honesty import test_split_summary
from rg_train.reasons import reason_reference
from rg_train.scored import ScoredModel, binary_model, score_champion
from rg_train.train import search

MODEL_NAME = "fraud_gbm"
REFERENCE_BINS, REFERENCE_FLOOR = 10, 1e-4  # spec 11.2: 10 quantile bins fixed at validation
LIBRARIES = ("numpy", "polars", "scikit-learn", "skl2onnx", "onnx", "onnxruntime", "shap")


class ParityError(RuntimeError):
    """PAR-001 failed: the ONNX graph and scikit-learn disagree beyond the tolerance."""


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).parent,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def write_version(
    artifacts_dir: Path,
    version: int,
    *,
    onnx_bytes: bytes,
    sklearn_bytes: bytes,
    bodies: dict[str, dict[str, Any]],
    render: Callable[[Path], Any],
) -> Path:
    """Write into a hidden folder, then rename: a crash midway leaves no half-written v<N>."""
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    staging = artifacts_dir / f".v{version}-{os.getpid()}"
    staging.mkdir()
    (staging / "model.onnx").write_bytes(onnx_bytes)
    (staging / "model.joblib").write_bytes(sklearn_bytes)
    for name, body in bodies.items():
        (staging / name).write_text(json.dumps(body, indent=2) + "\n")
    render(staging)
    final = artifacts_dir / f"v{version}"
    staging.rename(final)
    return final


def next_version(artifacts_dir: Path) -> int:
    taken = [
        int(m.group(1))
        for p in (artifacts_dir.iterdir() if artifacts_dir.exists() else [])
        if (m := re.fullmatch(r"v(\d+)", p.name))
    ]
    return max(taken, default=0) + 1


def monitoring_reference(
    dataset: Dataset, onnx_bytes: bytes, champion: ScoredModel, *, flagged_test: Any
) -> dict[str, Any]:
    """R2: the validation split's score and feature bin edges with expected shares, and the test
    recall at t_hold (held or blocked by the model and the rules together, as the scorer does)."""
    valid = dataset.frame.filter(pl.col("split") == "valid")
    assert champion.calibration is not None
    scores = calibrate(
        onnx_probability(onnx_bytes, dataset.matrix("valid")[0]), champion.calibration
    )

    def binned(values: Any) -> dict[str, Any]:
        edges = bin_edges(values, REFERENCE_BINS)
        return {"edges": edges.tolist(), "expected": shares(values, edges).tolist()}

    fraud = dataset.frame.filter(pl.col("split") == "test")["is_fraud"].to_numpy()
    return {
        "bins": REFERENCE_BINS,
        "floor": REFERENCE_FLOOR,
        "score": binned(scores),
        "features": {
            n: binned(valid[n].to_numpy().astype(np.float64)) for n in load_feature_spec().names
        },
        "test_recall_at_t_hold": float(flagged_test[fraud].mean()) if fraud.any() else None,
    }


def run(
    run_dir: Path,
    as_of_day: int,
    *,
    developer: str,
    seed: int,
    trials: int,
    search_sample: float = 0.25,
    artifacts_dir: Path = Path("artifacts"),
    recent_positives: bool = False,
    recent_negatives: bool = False,
    recency_weight_days: int = 0,
    retrain: dict[str, Any] | None = None,
    feature_spec: str = "v2",
) -> Path:
    """Train, evaluate and export model v<N>; returns the new artifacts/v<N> folder."""
    rule: dict[str, Any] = {
        "recent_positives": recent_positives,
        "recent_negatives": recent_negatives,
        "recency_weight_days": recency_weight_days,
    }
    dataset = build_dataset(run_dir, as_of_day, feature_spec=feature_spec, **rule)
    x, y = dataset.matrix("train")
    xv, yv = dataset.matrix("valid")
    weight = dataset.frame.filter(pl.col("split") == "train")["weight"].to_numpy()
    found = search(
        x, y, xv, yv, seed=seed, trials=trials, search_sample=search_sample,
        base_weight=weight if (weight != 1.0).any() else None,
    )  # fmt: skip
    del x, y, xv, yv
    xt, _ = dataset.matrix("test")
    onnx_bytes = export_onnx(found.model)
    sklearn_buffer = io.BytesIO()
    joblib.dump(found.model, sklearn_buffer)
    sklearn_bytes = sklearn_buffer.getvalue()
    parity = onnx_max_abs_diff(onnx_bytes, found.model, xt)
    if parity > PARITY_TOLERANCE:
        raise ParityError(f"PAR-001 failed: ONNX differs from scikit-learn by {parity:.3g}")
    champion = score_champion(onnx_bytes, dataset)
    logistic = fit_logistic(dataset, seed)
    test = dataset.frame.filter(pl.col("split") == "test")
    rules_held, rules_fired = rules_only(test)
    rules = binary_model("rules_only", rules_held)
    uetrs = test["uetr"].to_list()
    models = [champion, logistic, rules]
    flagged = {m.name: test.filter(pl.Series(m.held | m.blocked))["uetr"].to_list() for m in models}
    honesty = test_split_summary(run_dir, as_of_day, uetrs, flagged)
    evaluation = evaluate(
        test.select("uetr", "day", "amount_cents", "is_fraud"),
        models,
        seed=seed,
        splits=dataset.splits,
        honesty=honesty,
    )
    evaluation["rules_only_fired_by_rule"] = rules_fired

    assert champion.calibrated is not None and champion.calibration is not None
    golden = golden_vectors(uetrs, xt, champion.raw, champion.calibrated, seed=seed)
    reasons = reason_reference(found.model, dataset, seed=seed)
    reference = monitoring_reference(
        dataset, onnx_bytes, champion, flagged_test=champion.held | champion.blocked | rules_held
    )

    version = next_version(artifacts_dir)
    meta: dict[str, Any] = {
        "model_name": MODEL_NAME,
        "version": version,
        "run_id": dataset.run_id,
        "feature_spec_version": feature_spec,
        "feature_names": load_feature_spec().names,
        "train_days": list(dataset.splits.train),
        "valid_days": list(dataset.splits.valid),
        "test_days": list(dataset.splits.test),
        "label_as_of_day": as_of_day,
        "maturity_days": dataset.maturity_days,
        "hyperparameters": found.params
        | {
            "early_stopping": True,
            "n_iter_no_change": 20,
            "random_state": seed,
            "n_iter": int(found.model.n_iter_),
            "search_trials": trials,
            "search_sample": found.search_sample,
        },
        "calibration": {
            "thresholds": champion.calibration.thresholds,
            "values": champion.calibration.values,
        },
        "t_hold": champion.t_hold,
        "t_block": champion.t_block,
        "reason_reference": reasons,
        "onnx_opset": TARGET_OPSET,
        "onnx_parity_max_abs_diff": parity,
        "library_versions": {"python": platform.python_version()}
        | {name: package_version(name) for name in LIBRARIES},
        "onnx_sha256": hashlib.sha256(onnx_bytes).hexdigest(),
        "sklearn_sha256": hashlib.sha256(sklearn_bytes).hexdigest(),
        "dataset_sha256": dataset.sha256,
        "git_commit": git_commit(),
        "developer": developer,
        "created_at_wall": datetime.now(UTC).isoformat(timespec="seconds"),
        "golden_vectors": golden,
        "monitoring_reference": reference,
        "training_rule": rule,
    }
    if retrain:
        meta["retrain"] = {"request_id": retrain["request_id"], "finding_id": retrain["finding_id"]}
    if missing := missing_meta_fields(meta):
        raise AssertionError(f"DOC-001: model_meta.json lacks {missing}")
    evaluation["run"] = {
        "model_name": MODEL_NAME,
        "version": version,
        "run_id": dataset.run_id,
        "as_of_day": as_of_day,
        "maturity_days": dataset.maturity_days,
        "dataset_sha256": dataset.sha256,
        "onnx_parity_max_abs_diff": parity,
        "training_rule": rule,
        "recent_positives": int((dataset.frame["recent"] & dataset.frame["is_fraud"]).sum()),
        "recent_negatives": int((dataset.frame["recent"] & ~dataset.frame["is_fraud"]).sum()),
    }
    search_log = {"seed": seed, "search_sample": found.search_sample, "trials": found.trials,
                  "best": found.params}  # fmt: skip

    return write_version(
        artifacts_dir,
        version,
        onnx_bytes=onnx_bytes,
        sklearn_bytes=sklearn_bytes,
        bodies={"model_meta.json": meta, "eval.json": evaluation, "search.json": search_log},
        render=lambda folder: render_eval(evaluation, folder),
    )
