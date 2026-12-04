"""The validation suite (spec 10.6): a registry of tests over an Evidence, in catalogue order."""

from rg_wb.suite import cal, data, perf, stab  # noqa: F401  (importing registers the tests)
from rg_wb.suite.registry import (
    CATALOGUE,
    CATALOGUE_ORDER,
    SUITE_VERSION,
    TESTS,
    Outcome,
    SuiteTest,
    SuiteTestMissing,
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
    "load_thresholds",
    "run_suite",
]
