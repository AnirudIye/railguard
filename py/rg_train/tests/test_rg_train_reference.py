"""The monitoring reference and the training rule in model_meta.json (M8 plan, task 2)."""

import json
from pathlib import Path

import numpy as np
import pytest

from rg_common.drift import bin_edges, psi_from_shares, shares
from rg_common.features import load_feature_spec
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.dataset import build_dataset
from rg_train.export import onnx_probability
from rg_train.run import run


def test_reference_matches_validation_split(small_run: Path, small_artifacts: Path) -> None:
    meta = json.loads((small_artifacts / "model_meta.json").read_text())
    ref = meta["monitoring_reference"]
    assert (ref["bins"], ref["floor"]) == (10, 1e-4)
    data = build_dataset(
        small_run, meta["label_as_of_day"], feature_spec=meta["feature_spec_version"]
    )
    xv, _ = data.matrix("valid")
    scores = calibrate(
        onnx_probability((small_artifacts / "model.onnx").read_bytes(), xv),
        CalibrationTable(**meta["calibration"]),
    )
    assert ref["score"]["edges"] == bin_edges(scores, 10).tolist()
    assert abs(sum(ref["score"]["expected"]) - 1) < 1e-9
    valid = data.frame.filter(data.frame["split"] == "valid")
    assert set(ref["features"]) == set(load_feature_spec().names)
    for name, f in ref["features"].items():
        values = valid[name].to_numpy().astype(np.float64)
        assert f["edges"] == bin_edges(values, 10).tolist()
        assert abs(sum(f["expected"]) - 1) < 1e-9
    recall = ref["test_recall_at_t_hold"]
    assert recall is None or 0 <= recall <= 1
    assert meta["training_rule"] == {
        "recent_positives": False,
        "recent_negatives": False,
        "recency_weight_days": 0,
    }


def test_shares_and_psi_from_shares() -> None:
    edges = np.array([1.0, 2.0])
    s = shares(np.array([0.5, 1.0, 1.5, 3.0]), edges)
    assert s.tolist() == [0.5, 0.25, 0.25]
    assert psi_from_shares(s, s, 1e-4) == 0.0
    assert np.isnan(psi_from_shares(s, shares(np.array([]), edges), 1e-4))


def test_evidence_rebuilds_with_training_rule(small_run: Path, tmp_path: Path) -> None:
    out = run(small_run, 60, developer="anirud.dev", seed=5, trials=1,
              artifacts_dir=tmp_path, recent_positives=True, recent_negatives=True,
              recency_weight_days=14, retrain={"request_id": 3, "finding_id": 4})  # fmt: skip
    meta = json.loads((out / "model_meta.json").read_text())
    assert meta["training_rule"] == {
        "recent_positives": True,
        "recent_negatives": True,
        "recency_weight_days": 14,
    }
    assert meta["retrain"] == {"request_id": 3, "finding_id": 4}
    assert meta["feature_spec_version"] == "v2"  # run() trains on features.v2 (ADR-014)
    ages = [load_feature_spec().names.index(n) for n in ("dbt_age_days", "cdt_age_days")]
    assert all(g["features"][i] <= 14.0 for g in meta["golden_vectors"] for i in ages)
    rebuilt = build_dataset(
        small_run, meta["label_as_of_day"], feature_spec="v2", **meta["training_rule"]
    )
    assert rebuilt.sha256 == meta["dataset_sha256"]
    assert rebuilt.frame["recent"].sum() > 0
    assert (rebuilt.frame["recent"] & ~rebuilt.frame["is_fraud"]).sum() > 0
    rule_a3 = meta["training_rule"] | {"recent_negatives": False}
    assert (
        build_dataset(small_run, 60, feature_spec="v2", **rule_a3).sha256 != meta["dataset_sha256"]
    )
    assert build_dataset(small_run, 60, **meta["training_rule"]).sha256 != meta["dataset_sha256"]
    assert pytest.approx(1.0) == sum(meta["monitoring_reference"]["score"]["expected"])
