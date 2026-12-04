"""OPS-001 (spec 9.7, 10.6; plan D9): in-process scoring latency through `scorer.jar bench`."""

from collections.abc import Mapping
from typing import Any

from rg_common.inventory import TestStatus
from rg_wb import scorer_jar
from rg_wb.evidence import Evidence
from rg_wb.suite.registry import Outcome, suite_test


@suite_test("OPS-001")
def ops_001(ev: Evidence, thresholds: Mapping[str, Any]) -> Outcome:
    cfg = thresholds["OPS-001"]
    with scorer_jar.model_files(ev.artifacts.onnx, ev.artifacts.meta) as (onnx, meta):
        result = scorer_jar.bench(ev.scorer_cmd, onnx, meta, cfg["vectors"])
    value = float(result["p99_ms"])
    status = TestStatus.PASS if value <= cfg["warn_p99_ms"] else TestStatus.WARN  # a NaN warns
    return Outcome(status, value, f"WARN above {cfg['warn_p99_ms']} ms", result)
