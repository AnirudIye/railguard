"""Reason codes (spec 9.5, ADR-017), the Python copy of the scorer's ReasonCodes: which of a
payment's values raised the model's score, and what each may be called.

To see what one value adds, score the payment again with that value set to its median on legitimate
training payments. The workbench names SHAP's top features with the same top_codes (EXPL-002)."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
import numpy.typing as npt

from rg_common.features import FeatureSpec, load_reason_codes

Floats = npt.NDArray[np.float64]
TOP = 3


def swap_contributions(
    score: Callable[[npt.NDArray[np.float32]], Floats],
    x: npt.NDArray[np.float32],
    reference: Sequence[Mapping[str, Any]],
) -> Floats:
    """One row per payment, one column per feature: the raw score less the raw score with that
    feature at its p50 in reference (in feature order). A feature with no p50 adds 0."""
    n, f = x.shape
    medians = np.array([np.nan if r["p50"] is None else r["p50"] for r in reference], np.float32)
    swapped = np.repeat(x, f, axis=0)
    swapped[np.arange(n * f), np.tile(np.arange(f), n)] = np.where(
        np.isnan(medians), x, medians
    ).ravel()
    return score(x)[:, None] - score(swapped).reshape(n, f)


def top_codes(
    raised: Floats,
    values: npt.NDArray[np.float32],
    reference: Sequence[Mapping[str, Any]],
    spec: FeatureSpec,
) -> list[str]:
    """The codes of the 3 features that raised one payment's score most, without repeats. A feature
    with no code that is true of its value is dropped, never replaced by the next one."""
    codes = []
    for i in np.argsort(-raised, kind="stable")[:TOP]:
        rule, median = load_reason_codes().get(spec.features[i].name), reference[i]["p50"]
        if raised[i] > 0 and rule is not None and median is not None:
            codes.append(
                rule.code(
                    float(values[i]), float(np.float32(median)), spec.features[i].missing_value
                )
            )
    return list(dict.fromkeys(c for c in codes if c is not None))
