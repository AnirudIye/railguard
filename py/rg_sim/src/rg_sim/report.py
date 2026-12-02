"""rg-sim report: one self-contained HTML page describing a synthetic world (spec 7.9).

Volumes by day and hour, amounts by payment type, fraud by type, label delays, reported versus
unreported fraud, mule ring sizes, and the drift around its start day, plus checks that the
observed fraud rates are within 20% of what the config implies (spec 14 M2 acceptance). This
module is part of rg_sim, so it may read ground-truth columns (spec 7.4).
"""

import base64
import io
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")  # files only, never a window

import jinja2  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import polars as pl  # noqa: E402

from rg_sim.config import FRAUD_TYPES, SimConfig  # noqa: E402
from rg_sim.injectors.ato import daily_probability  # noqa: E402
from rg_sim.world import R001_AMOUNT_CENTS  # noqa: E402

DAY_MS = 86_400_000
TOLERANCE = 0.20
TEMPLATE = Path(__file__).parent / "templates" / "report.html.j2"


def _epoch_ms(column: str) -> pl.Expr:
    return (
        pl.col(column)
        .str.to_datetime("%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="ms", time_zone="UTC")
        .dt.epoch("ms")
    )


def _check(name: str, expected: float, observed: float, exact: bool = False) -> dict[str, Any]:
    ok = observed == expected if exact else abs(observed - expected) <= TOLERANCE * expected
    return {
        "name": name,
        "configured": round(expected, 4),
        "observed": round(observed, 4),
        "within_20pct": bool(ok),
    }


def build_report(run_dir: Path, config: SimConfig | None = None) -> dict[str, Any]:
    """Statistics, checks and chart data for one run."""
    if config is None:
        config = SimConfig.model_validate_json((run_dir / "config.json").read_text())
    manifest = json.loads((run_dir / "manifest.json").read_text())
    start_ms = int(config.start.timestamp() * 1000)
    payments = (
        pl.scan_parquet(run_dir / "payments.parquet")
        .with_columns(event_ms=_epoch_ms("created_at"))
        .with_columns(day=(pl.col("event_ms") - start_ms) // DAY_MS + 1)
    )
    labels = pl.read_parquet(run_dir / "labels.parquet").with_columns(
        labelled_ms=_epoch_ms("labelled_at")
    )
    accounts = pl.read_parquet(run_dir / "accounts.parquet")
    fraud = manifest["fraud"]

    open_days = (config.days - accounts["open_day"]).to_numpy()
    retail = (accounts["account_type"] == "retail").to_numpy()
    expected_ato = float(open_days.sum() * daily_probability(config.fraud.ato_monthly_prob))
    expected_app = float(
        open_days[retail].sum() * daily_probability(config.fraud.app_scam_monthly_prob)
    )
    checks = [
        _check("ATO incidents", expected_ato, fraud["incidents_by_type"]["ATO"]),
        _check("APP_SCAM incidents", expected_app, fraud["incidents_by_type"]["APP_SCAM"]),
        _check(
            "mule rings",
            config.fraud.mule_rings,
            manifest["mule_rings"]["count"] - manifest["mule_rings"]["structuring_count"],
            exact=True,
        ),
    ]
    fraud_rows = (
        payments.filter(pl.col("gt_is_fraud")).select("uetr", "gt_fraud_type", "event_ms").collect()
    )
    delays = labels.join(fraud_rows, on="uetr").with_columns(
        delay_days=(pl.col("labelled_ms") - pl.col("event_ms")) / DAY_MS
    )
    counts = fraud["payments_by_type"]
    if config.drift.enabled and config.drift.start_day <= config.days:
        # Drift that never happens (no structuring ring could be recruited) must not pass silently.
        structuring = counts.get("STRUCTURING", 0)
        checks.append(
            {
                "name": "STRUCTURING payments from the drift start day (at least 1)",
                "configured": 1,
                "observed": structuring,
                "within_20pct": structuring > 0,
            }
        )
    for kind in FRAUD_TYPES:
        if counts.get(kind, 0) == 0:
            continue
        checks.append(
            _check(
                f"reported share {kind}",
                config.fraud.report_prob[kind],
                labels.filter(pl.col("fraud_type") == kind).height / counts[kind],
            )
        )
        kind_delays = delays.filter(pl.col("fraud_type") == kind)["delay_days"]
        if kind_delays.len():
            checks.append(
                _check(
                    f"median label delay days {kind}",
                    config.fraud.report_delay_days_median[kind],
                    float(kind_delays.median()),  # type: ignore[arg-type]
                )
            )

    by_day = payments.group_by("day").len().sort("day").collect()
    local_hour = (
        payments.select(
            pl.from_epoch("event_ms", time_unit="ms")
            .dt.replace_time_zone("UTC")
            .dt.convert_time_zone(config.behaviour.timezone_for_diurnal)
            .dt.hour()
            .alias("hour")
        )
        .group_by("hour")
        .len()
        .sort("hour")
        .collect()
    )
    amounts = (
        payments.select("gt_payment_type", "amount_cents")
        .collect()
        .group_by("gt_payment_type", maintain_order=True)
        .head(20_000)
    )
    near_threshold = (
        payments.group_by("day")
        .agg(
            near=(
                (pl.col("amount_cents") >= 0.9 * R001_AMOUNT_CENTS)
                & (pl.col("amount_cents") < R001_AMOUNT_CENTS)
            ).sum(),
            structuring=(pl.col("gt_fraud_type") == "STRUCTURING").sum(),
        )
        .sort("day")
        .collect()
    )
    return {
        "run_id": manifest["run_id"],
        "manifest": manifest,
        "config": json.loads(config.model_dump_json()),
        "checks": checks,
        "series": {
            "by_day": by_day.to_dict(as_series=False),
            "by_hour": local_hour.to_dict(as_series=False),
            "amounts": amounts.to_dict(as_series=False),
            "delays": delays.select("fraud_type", "delay_days").to_dict(as_series=False),
            "near_threshold": near_threshold.to_dict(as_series=False),
        },
    }


def _png(fig: Any) -> str:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode()


def _charts(report: dict[str, Any]) -> dict[str, str]:
    s, manifest, config = report["series"], report["manifest"], report["config"]
    charts: dict[str, str] = {}

    fig, ax = plt.subplots(figsize=(8, 3))
    ax.plot(s["by_day"]["day"], s["by_day"]["len"])
    ax.set(title="Payments per sim day", xlabel="sim day", ylabel="payments")
    charts["Volume by day"] = _png(fig)

    fig, ax = plt.subplots(figsize=(8, 3))
    ax.bar(s["by_hour"]["hour"], s["by_hour"]["len"])
    ax.set(title="Payments by local hour (America/Toronto)", xlabel="hour", ylabel="payments")
    charts["Volume by hour"] = _png(fig)

    amounts = pl.DataFrame(s["amounts"])
    kinds = sorted(amounts["gt_payment_type"].unique().to_list())
    fig, ax = plt.subplots(figsize=(8, 3.5))
    ax.boxplot(
        [
            np.log10(
                amounts.filter(pl.col("gt_payment_type") == k)["amount_cents"].to_numpy() / 100
            )
            for k in kinds
        ],
        tick_labels=kinds,
        showfliers=False,
    )
    ax.set(title="Amount by payment type (log10 dollars, up to 20,000 per type)", ylabel="log10($)")
    charts["Amounts by payment type"] = _png(fig)

    counts = manifest["fraud"]["payments_by_type"]
    total = manifest["counts"]["payments"]
    fig, ax = plt.subplots(figsize=(8, 3))
    ax.bar(list(counts), list(counts.values()))
    for i, k in enumerate(counts):
        ax.annotate(
            f"{1e4 * counts[k] / total:.2f} per 10k",
            (i, counts[k]),
            ha="center",
            va="bottom",
            fontsize=8,
        )
    ax.set(title="Fraud payments by type (ground truth)", ylabel="payments")
    charts["Fraud by type"] = _png(fig)

    delays = pl.DataFrame(s["delays"])
    fig, ax = plt.subplots(figsize=(8, 3))
    for k in sorted(delays["fraud_type"].unique().to_list()):
        ax.hist(
            delays.filter(pl.col("fraud_type") == k)["delay_days"].to_numpy(),
            bins=40,
            alpha=0.5,
            label=k,
        )
    if delays.height:  # a world too short for any label has nothing to put in a legend
        ax.legend()
    ax.set(title="Label delay (days from payment to report)", xlabel="days", ylabel="labels")
    charts["Label delays"] = _png(fig)

    shares = manifest["fraud"]["reported_share_by_type"]
    reported = [counts[k] * shares[k] for k in counts]
    fig, ax = plt.subplots(figsize=(8, 3))
    ax.bar(list(counts), reported, label="reported")
    ax.bar(
        list(counts),
        [counts[k] - r for k, r in zip(counts, reported, strict=True)],
        bottom=reported,
        label="never reported",
    )
    ax.legend()
    ax.set(title="Reported versus never-reported fraud payments", ylabel="payments")
    charts["Reported versus unreported"] = _png(fig)

    fig, ax = plt.subplots(figsize=(8, 3))
    ax.hist(manifest["mule_rings"]["sizes"], bins=range(2, 17))
    ax.set(title="Mule ring sizes", xlabel="members", ylabel="rings")
    charts["Mule ring sizes"] = _png(fig)

    near = s["near_threshold"]
    fig, ax = plt.subplots(figsize=(8, 3))
    ax.plot(near["day"], near["near"], label="payments at 90-99% of $5,000")
    ax.plot(near["day"], near["structuring"], label="STRUCTURING (ground truth)")
    if config["drift"]["enabled"] and config["drift"]["start_day"] <= config["days"]:
        ax.axvline(config["drift"]["start_day"], color="black", linestyle="--", label="drift start")
    ax.legend()
    ax.set(title="Drift: payments just under the R001 threshold", xlabel="sim day")
    charts["Drift before and after the start day"] = _png(fig)
    return charts


def render(report: dict[str, Any], out_dir: Path) -> None:
    """Write report.html (charts embedded) and report.json to out_dir."""
    charts = _charts(report)
    template = jinja2.Template(TEMPLATE.read_text(), autoescape=True)
    (out_dir / "report.html").write_text(template.render(report=report, charts=charts))
    summary = {k: report[k] for k in ("run_id", "checks", "manifest", "config")}
    (out_dir / "report.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
