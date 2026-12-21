"""The validation suite (spec 10.6): a registry of tests over an Evidence, in catalogue order."""

from rg_wb.suite import cal, data, doc, expl, ops, par, perf, rob, stab  # noqa: F401  (registers)
from rg_wb.suite.registry import (
    CATALOGUE,
    CATALOGUE_ORDER,
    SUITE_VERSION,
    TESTS,
    Outcome,
    SuiteTest,
    SuiteTestMissing,
    catalogue,
    load_thresholds,
    run_suite,
)

__all__ = [
    "CATALOGUE",
    "CATALOGUE_ORDER",
    "SUITE_VERSION",
    "TESTS",
    "Outcome",
    "SuiteTest",
    "SuiteTestMissing",
    "catalogue",
    "load_thresholds",
    "run_suite",
]
