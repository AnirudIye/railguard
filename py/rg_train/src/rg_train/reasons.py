"""The reason reference the scorer turns into reason codes (spec 9.5, M3 plan D6).

For each feature: its 1st, 50th and 99th percentiles on legitimate training payments (sentinel
values left out), its global importance (mean absolute SHAP on 20,000 seeded validation rows),
and its reason code and direction from features.v1.yaml. At scoring time (M4) a feature is
unusual when it is at or above p99 and above p50 (direction up), or at or below p01 and below
p50 (down). A sentinel never is (PROGRESS Open item 8, option B).
"""

from typing import Any

import numpy as np
import shap

from rg_common.features import load_feature_spec
from rg_train.dataset import Dataset

SHAP_ROWS = 20_000


def reason_reference(model: Any, dataset: Dataset, *, seed: int) -> list[dict[str, Any]]:
    x, y = dataset.matrix("train")
    legit = x[y == 0]
    del x
    xv, _ = dataset.matrix("valid")
    rows = np.sort(
        np.random.default_rng(seed).choice(len(xv), size=min(SHAP_ROWS, len(xv)), replace=False)
    )
    importance = np.abs(np.asarray(shap.TreeExplainer(model).shap_values(xv[rows]))).mean(axis=0)
    reference = []
    for i, feature in enumerate(load_feature_spec().features):
        values = legit[:, i]
        if feature.missing_value is not None:
            values = values[values != np.float32(feature.missing_value)]
        p01, p50, p99 = np.percentile(values, [1, 50, 99]) if values.size else (None,) * 3
        reference.append(
            {
                "name": feature.name,
                "p01": None if p01 is None else float(p01),
                "p50": None if p50 is None else float(p50),
                "p99": None if p99 is None else float(p99),
                "importance": float(importance[i]),
                "reason_code": feature.reason_code,
                "direction": feature.expected_direction,
            }
        )
    return reference
