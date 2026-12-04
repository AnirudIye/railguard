"""FAIR-001 and DOC-001 (spec 10.6; plan D9): the fairness test the synthetic data can't support,
and model card completeness."""

from collections.abc import Mapping
from typing import Any

from rg_common.inventory import TestStatus
from rg_train.export import META_FIELDS
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test


@suite_test("FAIR-001")
def fair_001(_: Evidence, __: Mapping[str, Any]) -> Outcome:
    reason = (
        "The synthetic data has no protected attributes. A real deployment would need this test."
    )
    return Outcome(TestStatus.NA, details={"reason": reason})


def doc_001(meta: Mapping[str, Any]) -> Outcome:
    """Every META_FIELDS name present and non-empty: None, "", [] and {} are empty; 0 and False
    aren't. Stricter than rg_train's missing_meta_fields, which checks presence only."""
    missing = [name for name in META_FIELDS if meta.get(name) in (None, "", [], {})]
    return Outcome(
        TestStatus.FAIL if missing else TestStatus.PASS, len(missing),
        "every model_meta.json field present and non-empty", {"missing": missing},
    )  # fmt: skip


@suite_test("DOC-001")
def _doc_001(ev: Evidence, _: Mapping[str, Any]) -> Outcome:
    return doc_001(ev.artifacts.meta)
