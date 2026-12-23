"""ONNX export, the PAR-001 parity check, golden vectors and the DOC-001 metadata check (spec 8.8,
10.6; M3 plan D6). The scorer (M4) loads model.onnx and checks itself against the golden vectors."""

import gzip
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import onnxruntime as ort
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType

from rg_common.features import load_feature_spec
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.codes import swap_contributions, top_codes

TARGET_OPSET = 22  # highest opset skl2onnx 1.20.0 supports; ADR-001
PARITY_TOLERANCE = 1e-5
META_FIELDS = (
    "model_name", "version", "feature_spec_version", "feature_names", "train_days", "valid_days",
    "test_days", "label_as_of_day", "maturity_days", "hyperparameters", "calibration", "t_hold",
    "t_block", "reason_reference", "onnx_opset", "library_versions", "onnx_sha256",
    "sklearn_sha256", "dataset_sha256", "git_commit", "developer", "created_at_wall",
    "golden_vectors", "run_id",
)  # fmt: skip


def export_onnx(model: Any, *, n_features: int = 25, name: str = "fraud_gbm") -> bytes:
    """The model as ONNX: input `features` float32 [None, n_features], probabilities as a plain
    tensor."""
    onx = convert_sklearn(
        model,
        initial_types=[("features", FloatTensorType([None, n_features]))],
        options={id(model): {"zipmap": False}},
        target_opset=TARGET_OPSET,
        name=name,  # skl2onnx otherwise names the graph with a random UUID
    )
    return bytes(onx.SerializeToString())


def onnx_session(onnx_bytes: bytes) -> ort.InferenceSession:
    """One thread: onnxruntime's tree ensemble sums trees in a different order when it splits work
    across threads, so a row's score would depend on the batch it came in. Single-threaded scores
    are the same for any batch size, and match the Java scorer's one-payment-at-a-time calls."""
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return ort.InferenceSession(onnx_bytes, options, providers=["CPUExecutionProvider"])


def onnx_probability(onnx_bytes: bytes, x: npt.NDArray[np.float32]) -> npt.NDArray[np.float64]:
    session = onnx_session(onnx_bytes)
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


def score_fixture(fixture_dir: Path, model_dir: Path, out: Path) -> int:
    """Score a parity fixture's expected features with a model folder: one {uetr, raw, calibrated,
    reasons} line per row, raw from onnxruntime on the float32 vector of the model's own feature
    spec and reasons the model's codes for it (spec 9.5). Returns the row count."""
    path = fixture_dir / "expected.jsonl"
    text = (
        gzip.decompress(path.with_name(path.name + ".gz").read_bytes()).decode()
        if not path.exists()
        else path.read_text()
    )
    rows = [json.loads(line) for line in text.splitlines()]
    meta = json.loads((model_dir / "model_meta.json").read_text())
    table = CalibrationTable(**meta["calibration"])
    x = np.array([r["features"] for r in rows], dtype=np.float64).reshape(len(rows), 25)
    spec = load_feature_spec(meta.get("feature_spec_version", "v1"))
    for name, cap in spec.caps.items():  # fixture rows are v1 vectors (ADR-014)
        i = spec.names.index(name)
        x[:, i] = np.minimum(x[:, i], cap)
    x32 = x.astype(np.float32)
    onnx_bytes = (model_dir / "model.onnx").read_bytes()
    raw = onnx_probability(onnx_bytes, x32)
    calibrated = calibrate(raw, table)
    reference = meta["reason_reference"]
    raised = swap_contributions(lambda batch: onnx_probability(onnx_bytes, batch), x32, reference)
    reasons = [top_codes(a, b, reference, spec) for a, b in zip(raised, x32, strict=True)]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "".join(
            json.dumps({"uetr": r["uetr"], "raw": float(a), "calibrated": float(c), "reasons": q})
            + "\n"
            for r, a, c, q in zip(rows, raw, calibrated, reasons, strict=True)
        )
    )
    return len(rows)
