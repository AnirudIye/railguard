"""FAIR-001 and DOC-001 (spec 10.6; plan D9): the fairness test the data can't support,
and model card completeness."""

import math
from collections.abc import Mapping
from typing import Any

from rg_common.inventory import TestStatus
from rg_train.export import META_FIELDS
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test


@suite_test("FAIR-001")
def fair_001(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    reason = (
        "The data has no protected characteristics. Location and seller were left out because "
        "they can stand in for them. A real lender would need this test."
        if ev.domain == "credit"
        else "The synthetic data has no protected attributes. "
        "A real deployment would need this test."
    )
    return Outcome(TestStatus.NA, details={"reason": reason})


# Fields whose null is a documented value, not a gap (Ruling R14): calibration.block_threshold
# returns None when no score qualifies, meaning the model never blocks.
NULL_MEANS_SOMETHING = frozenset({"t_block"})


def _empty(name: str, value: Any) -> bool:
    if value is None:
        return name not in NULL_MEANS_SOMETHING
    return value in ("", [], {}) or (isinstance(value, float) and math.isnan(value))


def doc_001(meta: Mapping[str, Any]) -> Outcome:
    """Every META_FIELDS name present and non-empty: None (except t_block's), "", [], {} and NaN
    are empty; 0 and False aren't. Stricter than rg_train's missing_meta_fields (presence only)."""
    missing = [name for name in META_FIELDS if name not in meta or _empty(name, meta[name])]
    return Outcome(
        TestStatus.FAIL if missing else TestStatus.PASS, len(missing),
        "every model_meta.json field present and non-empty", {"missing": missing},
    )  # fmt: skip


@suite_test("DOC-001")
def _doc_001(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return doc_001(ev.artifacts.meta)
