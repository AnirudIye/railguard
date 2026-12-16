"""Drift dry run (M8 Task 4). Synthetic data only, measured on one laptop.

Generates a world (or reuses one whose config hash matches), trains v1 as of sim-day 85 with
rg_train.run (or reuses the newest version in <out>/artifacts), then scores every payment from
the first early-recall window day (72) to the end offline, as the scorer would: the ONNX model,
the calibration table and thresholds from model_meta.json, and the hold rules (BLOCK if
score >= t_block, else HOLD if score >= t_hold or a rule fires). For each sim day from 85 it runs
the monitor's day_metrics and breaches with the labels known by that day, then prints the first
HIGH breach, the day the retrain request would be released (spec 11.3) and the last day the
story needs. Writes <out>/dryrun.json.

Ground truth is read only through rg_wb.report.honesty, for the structuring line.

    caffeinate -i uv run python scripts/drift-dryrun.py --config sim/configs/full.yaml \\
        --out data/dryrun/<setting>
"""

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from rg_common.features import load_feature_spec
from rg_features.offline import run_features
from rg_monitor.breaches import breaches
from rg_monitor.metrics import day_metrics, early_recall_days, labels_known_by, select_window
from rg_sim.config import load_config
from rg_sim.world import build
from rg_train.baseline import rules_only
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.export import onnx_probability
from rg_train.labels import DAY_MS, MATURITY_DAYS, epoch_ms, run_start_ms
from rg_train.run import next_version, run
from rg_wb.report.honesty import structuring_by_day

AS_OF_DAY = LIVE_START_DAY = 85
LATEST_FIRST_BREACH, DRIFT_DAY = 110, 100
MIN_NEW_POSITIVE_LABELS, MAX_WAIT_DAYS = 50, 10  # spec 11.3
TRAIN_AND_VALIDATE_DAYS, SHADOW_DAYS, AFTER_SWAP_DAYS = 1, 3, 7


def world(config_path: Path, run_dir: Path) -> float:
    config = load_config(config_path)
    want = hashlib.sha256(config.model_dump_json().encode()).hexdigest()
    manifest = run_dir / "manifest.json"
    if manifest.exists() and json.loads(manifest.read_text())["config_sha256"] == want:
        print(f"world: reusing {run_dir}")
        return 0.0
    started = time.perf_counter()
    build(config, run_dir)
    return time.perf_counter() - started


def model(run_dir: Path, artifacts: Path) -> tuple[Path, float]:
    if (n := next_version(artifacts)) > 1:
        print(f"model: reusing {artifacts}/v{n - 1}")
        return artifacts / f"v{n - 1}", 0.0
    started = time.perf_counter()
    folder = run(run_dir, AS_OF_DAY, developer="anirud.dev", seed=20270104, trials=30,
                 artifacts_dir=artifacts)  # fmt: skip
    return folder, time.perf_counter() - started


def score(run_dir: Path, folder: Path, first_day: int) -> pl.DataFrame:
    """uetr, sim_day, decision, score and features for every payment from first_day on. As the
    scorer does (ADR-014), the model sees its own feature spec's vector and the rules see v1's."""
    meta = json.loads((folder / "model_meta.json").read_text())
    names = load_feature_spec().names
    caps = load_feature_spec(meta.get("feature_spec_version", "v1")).caps
    start = run_start_ms(run_dir)
    frame = (
        run_features(run_dir, start + 10_000 * DAY_MS)
        .with_columns(sim_day=((pl.col("event_ms") - start) // DAY_MS + 1).cast(pl.Int64))
        .filter(pl.col("sim_day") >= first_day)
    )
    seen = frame.select(names).with_columns(pl.col(n).clip(upper_bound=c) for n, c in caps.items())
    raw = onnx_probability((folder / "model.onnx").read_bytes(), seen.to_numpy().astype(np.float32))
    scores = calibrate(raw, CalibrationTable(**meta["calibration"]))
    t_hold, t_block = meta["t_hold"], meta["t_block"]
    below = scores < t_hold
    rule_held, _ = rules_only(frame.filter(pl.Series(below)))
    held = scores >= t_hold
    held[np.flatnonzero(below)] = rule_held
    blocked = scores >= t_block if t_block is not None else np.zeros(scores.size, dtype=bool)
    decision = np.where(blocked, "BLOCK", np.where(held, "HOLD", "ALLOW"))
    return frame.select(
        "uetr",
        "sim_day",
        decision=pl.Series(decision),
        score=pl.Series(scores),
        features=seen.select(features=pl.concat_list(names))["features"],
    )


def tag(breach: dict[str, Any]) -> str:
    feature = f"/{breach['feature']}" if breach["feature"] else ""
    return f"{breach['severity']}:{breach['metric']}{feature}"


def release(labels: pl.DataFrame, decisions: pl.DataFrame, breach_day: int) -> dict[str, Any]:
    """Spec 11.3: the first day with 50 fraud labels for payments after the breach day, or the
    breach day + 10 sim-days."""
    after = decisions.filter(pl.col("sim_day") > breach_day).select("uetr")
    arrived = labels.filter("is_fraud").join(after, on="uetr", how="semi")["label_sim_day"]
    for day in range(breach_day + 1, breach_day + MAX_WAIT_DAYS + 1):
        if (count := int((arrived <= day).sum())) >= MIN_NEW_POSITIVE_LABELS:
            return {"day": day, "condition": "min_new_positive_labels", "labels": count}
    day = breach_day + MAX_WAIT_DAYS
    return {"day": day, "condition": "max_wait_days", "labels": int((arrived <= day).sum())}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    started = time.perf_counter()
    run_dir = args.out / "run"
    generate_s = world(args.config, run_dir)
    folder, train_s = model(run_dir, args.out / "artifacts")
    meta = json.loads((folder / "model_meta.json").read_text())
    reference, t_hold = meta["monitoring_reference"], meta["t_hold"]
    days = int(json.loads((run_dir / "manifest.json").read_text())["days"])

    decisions = score(run_dir, folder, early_recall_days(LIVE_START_DAY)[0])
    start = run_start_ms(run_dir)
    labels = pl.read_parquet(
        run_dir / "labels.parquet", columns=["uetr", "is_fraud", "labelled_at"]
    )
    labels = labels.select(
        "uetr", "is_fraud", label_sim_day=(epoch_ms("labelled_at") - start) // DAY_MS + 1
    )

    rows: list[dict[str, Any]] = []
    yesterday: dict[str, Any] | None = None
    for day in range(LIVE_START_DAY, days + 1):
        today = day_metrics(
            decisions.filter(pl.col("sim_day") == day),
            select_window(decisions, day),
            decisions.filter(pl.col("sim_day") <= day - MATURITY_DAYS),  # scored from day 72 only
            labels_known_by(labels, day),
            0,
            0,
            reference,
            t_hold,
            load_feature_spec().names,
        )
        found, notes = breaches(today, yesterday, reference)
        rows.append(
            {
                "day": day,
                "metrics": today,
                "notes": notes,
                "breaches": [
                    {
                        "metric": b.metric,
                        "feature": b.feature,
                        "severity": b.severity.value,
                        "value": b.value,
                    }
                    for b in found
                ],
            }  # fmt: skip
        )
        yesterday = today
        er = today["early_recall"]
        print(
            f"day {day}: volume {today['volume']} hold {today['hold_rate']:.4%} "
            f"psi {today['score_psi'] or 0:.3f} early recall "
            f"{'NA' if er is None else f'{er:.3f}'} ({today['early_recall_labels']} labels) "
            + " ".join(map(tag, rows[-1]["breaches"]))
        )

    def high(row: dict[str, Any]) -> list[str]:
        return [b["metric"] for b in row["breaches"] if b["severity"] == "HIGH"]

    first = next((r for r in rows if high(r)), None)
    released = release(labels, decisions, first["day"]) if first else None
    last_day = (
        released["day"] + TRAIN_AND_VALIDATE_DAYS + SHADOW_DAYS + AFTER_SWAP_DAYS
        if released
        else None
    )
    pre_drift = {
        r["day"]: [tag(b) for b in r["breaches"]]
        for r in rows
        if r["day"] < DRIFT_DAY and r["breaches"]
    }
    pre_drift_high = sorted(d for d, tags in pre_drift.items() if any("HIGH" in t for t in tags))
    flagged = set(decisions.filter(pl.col("decision") != "ALLOW")["uetr"].to_list())
    truth = structuring_by_day(run_dir, flagged, DRIFT_DAY)
    summary = {
        "config": str(args.config),
        "drift": json.loads((run_dir / "config.json").read_text())["drift"],
        "days": days,
        "model": str(folder),
        "test_recall_at_t_hold": reference["test_recall_at_t_hold"],
        "first_high": {"day": first["day"], "metrics": high(first)} if first else None,
        "pre_drift_breaches": pre_drift,
        "pre_drift_high_days": pre_drift_high,
        "release": released,
        "story_last_day": last_day,
        "meets_criteria": bool(
            first
            and first["day"] <= LATEST_FIRST_BREACH
            and not pre_drift_high
            and last_day is not None
            and last_day <= days
        ),
        "structuring_ground_truth": truth,
        "seconds": {
            "generate": round(generate_s),
            "train": round(train_s),
            "total": round(time.perf_counter() - started),
        },  # fmt: skip
        "daily": rows,
    }
    (args.out / "dryrun.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    after = [r["payments"] for r in truth["by_day"] if r["day"] > DRIFT_DAY]
    print(f"\ntest recall at t_hold: {reference['test_recall_at_t_hold']:.3f}")
    print(f"first HIGH breach: {summary['first_high']}")
    print(f"HIGH breaches on days {LIVE_START_DAY}-{DRIFT_DAY - 1}: {pre_drift_high or 'none'}")
    print(
        f"any breach on days {LIVE_START_DAY}-{DRIFT_DAY - 1}: "
        + ("; ".join(f"{d}: {' '.join(t)}" for d, t in pre_drift.items()) or "none")
    )
    print(f"release: {released}")
    print(f"story's last day: {last_day} (world has {days} days)")
    print(
        f"ground truth ({truth['note']}): {truth['payments']} STRUCTURING payments from day "
        f"{DRIFT_DAY}, {sum(after) / max(days - DRIFT_DAY, 1):.1f} a day after day {DRIFT_DAY}, "
        f"{truth['labelled']} labelled, recall {truth['recall']}"
    )
    print(f"meets the Task 4 criteria: {summary['meets_criteria']}")
    print(f"seconds: {summary['seconds']}")


if __name__ == "__main__":
    main()
