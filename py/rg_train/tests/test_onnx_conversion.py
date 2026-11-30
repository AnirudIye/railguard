"""skl2onnx converts HistGradientBoostingClassifier within the PAR-001 tolerance (spec 5.1, 8.8)."""

import numpy as np
import onnxruntime as ort
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType
from sklearn.ensemble import HistGradientBoostingClassifier

TARGET_OPSET = 22  # highest opset skl2onnx 1.20.0 supports; ADR-001


def test_hist_gbm_onnx_matches_sklearn_within_1e_5() -> None:
    rng = np.random.default_rng(20270104)
    x = rng.normal(size=(5000, 25)).astype(np.float32)
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(size=5000) > 2.0).astype(np.int64)
    model = HistGradientBoostingClassifier(max_iter=100, random_state=0).fit(x, y)
    onx = convert_sklearn(
        model,
        initial_types=[("features", FloatTensorType([None, 25]))],
        options={id(model): {"zipmap": False}},
        target_opset=TARGET_OPSET,
    )
    session = ort.InferenceSession(onx.SerializeToString(), providers=["CPUExecutionProvider"])
    onnx_proba = session.run(None, {"features": x})[1][:, 1]
    assert np.max(np.abs(onnx_proba - model.predict_proba(x)[:, 1])) <= 1e-5
