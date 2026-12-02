"""ONNX export, the PAR-001 parity check, golden vectors and the DOC-001 metadata check (spec 8.8,
10.6; M3 plan D6). The scorer (M4) loads model.onnx and checks itself against the golden vectors."""

from collections.abc import Sequence
from typing import Any

import numpy as np
import numpy.typing as npt
import onnxruntime as ort
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType

TARGET_OPSET = 22  # highest opset skl2onnx 1.20.0 supports; ADR-001
PARITY_TOLERANCE = 1e-5
META_FIELDS = (
    "model_name", "version", "feature_spec_version", "feature_names", "train_days", "valid_days",
    "test_days", "label_as_of_day", "maturity_days", "hyperparameters", "calibration", "t_hold",
    "t_block", "reason_reference", "onnx_opset", "library_versions", "onnx_sha256",
    "dataset_sha256", "git_commit", "developer", "created_at_wall", "golden_vectors", "run_id",
)  # fmt: skip


def export_onnx(model: Any) -> bytes:
    """The model as ONNX: input `features` float32 [None, 25], probabilities as a plain tensor."""
    onx = convert_sklearn(
        model,
        initial_types=[("features", FloatTensorType([None, 25]))],
        options={id(model): {"zipmap": False}},
        target_opset=TARGET_OPSET,
    )
    return bytes(onx.SerializeToString())


def onnx_probability(onnx_bytes: bytes, x: npt.NDArray[np.float32]) -> npt.NDArray[np.float64]:
    session = ort.InferenceSession(onnx_bytes, providers=["CPUExecutionProvider"])
    return np.asarray(session.run(None, {"features": x})[1][:, 1], dtype=np.float64)


def onnx_max_abs_diff(onnx_bytes: bytes, model: Any, x: npt.NDArray[np.float32]) -> float:
    """PAR-001: the largest |onnxruntime - predict_proba| fraud probability over x."""
    if not len(x):
        return 0.0
    return float(np.max(np.abs(onnx_probability(onnx_bytes, x) - model.predict_proba(x)[:, 1])))


def golden_vectors(
    uetrs: Sequence[str],
    x32: npt.NDArray[np.float32],
    raw: npt.ArrayLike,
    calibrated: npt.ArrayLike,
    *,
    seed: int,
    n_top: int = 50,
    n_random: int = 50,
) -> list[dict[str, Any]]:
    """The n_top highest raw scores, then n_random other rows chosen with the seed. Features are
    the float32 values written as JSON numbers, so they read back bit for bit."""
    raw64 = np.asarray(raw, dtype=np.float64)
    cal64 = np.asarray(calibrated, dtype=np.float64)
    top = np.argsort(-raw64, kind="stable")[:n_top]
    rest = np.setdiff1d(np.arange(raw64.size), top)
    pick = np.random.default_rng(seed).choice(rest, size=min(n_random, rest.size), replace=False)
    return [
        {
            "uetr": uetrs[i],
            "features": [float(v) for v in x32[i]],
            "raw": float(raw64[i]),
            "calibrated": float(cal64[i]),
        }
        for i in [*top.tolist(), *np.sort(pick).tolist()]
    ]


def missing_meta_fields(meta: dict[str, Any]) -> list[str]:
    """DOC-001: the model_meta.json fields (spec 8.8, plus run_id) that are absent."""
    return [name for name in META_FIELDS if name not in meta]
