"""Builds the tiny deterministic model the Java tests load (M4 plan Task 6). Synthetic data only.

ONNX files stay out of git, so Gradle runs this before the Java tests. It trains a small
HistGradientBoostingClassifier on seeded synthetic 25-feature data and writes, into --out:
model.onnx and model_meta.json (calibration, thresholds, reason reference and golden vectors, made
by the same rg_train code as a real run), calibration_cases.json (10,000 points with numpy.interp
values, for Calibration.apply), and scored.jsonl (the parity-small fixture scored by this model).
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier

from rg_common.features import load_feature_spec
from rg_train.calibration import block_threshold, calibrate, fit_calibration, hold_threshold
from rg_train.dataset import Dataset
from rg_train.export import (
    TARGET_OPSET,
    export_onnx,
    golden_vectors,
    onnx_probability,
    score_fixture,
)
from rg_train.reasons import reason_reference

SEED = 20270104
NOISE, EDGE = 1.0, 3.6  # rare, noisy fraud, so the calibration has small plateaus


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    args = parser.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)

    names = load_feature_spec().names
    rng = np.random.default_rng(SEED)
    x = rng.normal(size=(60_000, 25)).astype(np.float32)
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(scale=NOISE, size=60_000) > EDGE).astype(np.int64)
    split = np.array(["train"] * 36_000 + ["valid"] * 12_000 + ["test"] * 12_000)
    model = HistGradientBoostingClassifier(max_iter=20, random_state=0).fit(
        x[split == "train"], y[split == "train"]
    )
    onnx_bytes = export_onnx(model)
    valid_raw = onnx_probability(onnx_bytes, x[split == "valid"])
    table = fit_calibration(valid_raw, y[split == "valid"])
    valid_cal = calibrate(valid_raw, table)
    test_raw = onnx_probability(onnx_bytes, x[split == "test"])
    frame = pl.DataFrame(x.astype(np.float64), schema=names).with_columns(
        is_fraud=pl.Series(y.astype(bool)), split=pl.Series(split)
    )
    dataset = Dataset(frame, "test-model", 85, 30, None, "")  # type: ignore[arg-type]
    uetrs = [f"00000000-0000-4000-8000-{i:012d}" for i in range(12_000)]
    meta = {
        "model_name": "fraud_gbm",
        "version": 1,
        "run_id": "test-model",
        "feature_spec_version": "v1",
        "feature_names": names,
        "calibration": {"thresholds": table.thresholds, "values": table.values},
        "t_hold": hold_threshold(valid_cal),
        "t_block": block_threshold(valid_cal, y[split == "valid"]),
        "reason_reference": reason_reference(model, dataset, seed=SEED),
        "onnx_opset": TARGET_OPSET,
        "onnx_sha256": hashlib.sha256(onnx_bytes).hexdigest(),
        "golden_vectors": golden_vectors(
            uetrs, x[split == "test"], test_raw, calibrate(test_raw, table), seed=SEED
        ),
    }
    (out / "model.onnx").write_bytes(onnx_bytes)
    (out / "model_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    points = np.concatenate([rng.uniform(-0.2, 1.2, size=10_000), table.thresholds])
    cases = {
        "thresholds": table.thresholds,
        "values": table.values,
        "points": points.tolist(),
        "expected": np.interp(points, table.thresholds, table.values).tolist(),
    }
    (out / "calibration_cases.json").write_text(json.dumps(cases) + "\n")
    rows = score_fixture(args.fixture, out, out / "scored.jsonl")
    print(json.dumps({"out": str(out), "t_block": meta["t_block"], "scored": rows}))


if __name__ == "__main__":
    main()
