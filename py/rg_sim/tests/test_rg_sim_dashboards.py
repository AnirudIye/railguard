"""The provisioned Grafana dashboards: honest, complete, and querying metrics that exist."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

DASHBOARDS = Path(__file__).resolve().parents[3] / "deploy/compose/grafana/dashboards"
UIDS = ["railguard-runtime", "railguard-model-health"]

# The M7 plan's metric table, the histograms' series and the M8 monitor's gauges.
KNOWN = {
    "railguard_stage_seconds_bucket",
    "railguard_stage_seconds_count",
    "railguard_stage_seconds_sum",
    "railguard_decisions_total",
    "railguard_model_version",
    "railguard_rules_only",
    "railguard_dlq_records_total",
    "railguard_duplicates_dropped_total",
    "railguard_feature_late_events_total",
    "railguard_model_refused_total",
    "railguard_dedupe_eviction_seconds_bucket",
    "railguard_dedupe_eviction_seconds_count",
    "railguard_dedupe_eviction_seconds_sum",
    "railguard_dedupe_entries",
    "kafka_consumer_fetch_manager_records_lag_max",
    "railguard_open_findings",
    "railguard_lifecycle_outbox_pending",
    "railguard_inventory_up",
    "railguard_monitor_drift",
    "railguard_monitor_labels_total",
    "railguard_monitor_lag_records",
    "railguard_monitor_latest_closed_day",
    "rg_load_e2e_latency_seconds_bucket",
    "rg_load_e2e_latency_seconds_count",
    "rg_load_e2e_latency_seconds_sum",
}


def dashboard(uid: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((DASHBOARDS / f"{uid}.json").read_text())
    return loaded


def panels(uid: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = dashboard(uid)["panels"]
    return found


def titles(uid: str) -> set[str]:
    return {p["title"] for p in panels(uid)}


def exprs(uid: str) -> list[str]:
    return [t["expr"] for p in panels(uid) for t in p.get("targets", [])]


@pytest.mark.parametrize("uid", UIDS)
def test_dashboard_says_synthetic_data(uid: str) -> None:
    assert any("Synthetic data" in p.get("options", {}).get("content", "") for p in panels(uid))


@pytest.mark.parametrize("uid", UIDS)
def test_dashboard_refreshes_every_5s_on_the_provisioned_datasource(uid: str) -> None:
    assert dashboard(uid)["refresh"] == "5s"
    for p in panels(uid):
        for t in p.get("targets", []):
            assert t["datasource"] == {"type": "prometheus", "uid": "prometheus"}


def test_runtime_dashboard_has_every_spec_panel() -> None:
    assert {
        "Input rate",
        "Decisions by outcome",
        "End-to-end latency",
        "Stage timers (p99)",
        "DLQ rate",
        "Duplicates dropped",
        "Model version in use",
        "Rules-only mode",
        "Consumer lag",
    } <= titles("railguard-runtime")


def test_model_health_dashboard_has_the_panels_m7_can_fill() -> None:
    assert {
        "Hold rate",
        "Open findings by severity",
        "Champion and shadow",
        "Models refused",
    } <= titles("railguard-model-health")


@pytest.mark.parametrize("uid", UIDS)
def test_dashboard_queries_use_known_metrics(uid: str) -> None:
    found = exprs(uid)
    assert found
    for expr in found:
        used = set(re.findall(r"\b(?:railguard|rg_load|kafka)_[a-z0-9_]+", expr))
        assert used and used <= KNOWN, expr


def test_hold_rate_counts_block_as_held() -> None:
    # ADR-005 holds a payment at score >= t_hold, and t_block is above it, so BLOCK is held too.
    (panel,) = [p for p in panels("railguard-model-health") if p["title"] == "Hold rate"]
    (target,) = panel["targets"]
    assert target["expr"].startswith('sum(rate(railguard_decisions_total{outcome=~"HOLD|BLOCK"}')


def test_the_lag_panel_never_shows_an_old_number() -> None:
    (panel,) = [
        p for p in panels("railguard-model-health") if p["title"] == "Monitor lag (records)"
    ]
    (target,) = panel["targets"]
    assert target["instant"] is True  # a stopped monitor: "No data", not its last number
    assert panel["options"]["reduceOptions"]["calcs"] == ["last"]  # the default skips NaN
    (unknown,) = panel["fieldConfig"]["defaults"]["mappings"]
    assert unknown["options"] == {"match": "nan", "result": {"text": "unknown"}}
