"""Structuring recall and label noise per model, offline (ADR-014). Synthetic data only, measured
on one laptop.

For each model folder: scores every payment on sim days --days as the scorer would
(drift-dryrun.score: the model on its own feature spec's vector, the rules on v1's, BLOCK at
t_block, HOLD at t_hold or a fired rule), then reports the ground-truth STRUCTURING payments on
those days and the share held or blocked (rg_wb.report.honesty.structuring_recall), and the hold
rate over all payments. With --noise it also rebuilds the model's training set (its recorded
training rule and feature spec) and counts the STRUCTURING payments it trained as legitimate.

    caffeinate -i uv run python scripts/measure-age.py --run data/runs/full \\
        --model data/demo/t10b-full/artifacts/v1 --model artifacts/v1 --days 117 130 \\
        --noise --out reports/age-v2/measure.json
"""

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

import polars as pl

from rg_common.drift import psi
from rg_train.dataset import build_dataset
from rg_train.export import onnx_probability
from rg_wb.report.honesty import structuring_recall

# shortcut: scripts/ isn't a package, so load drift-dryrun's scorer by path; move score() into a
# module if a third script needs it
_spec = importlib.util.spec_from_file_location(
    "dryrun", Path(__file__).with_name("drift-dryrun.py")
)
assert _spec is not None and _spec.loader is not None
dryrun = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dryrun)


def noise(run_dir: Path, folder: Path, meta: dict[str, Any]) -> dict[str, Any]:
    """Ground-truth STRUCTURING payments in the model's train split, and those trained as legit.
    Also CAL-001 as the developer's eval.json records it (rg-wb validate recomputes it within
    tolerance) and STAB-001 as stab_001 computes it: raw-score PSI, train against test, 10 bins,
    floor 1e-4 (thresholds.yaml), so a challenger can be judged without the registry stack."""
    data = build_dataset(
        run_dir,
        meta["label_as_of_day"],
        feature_spec=meta.get("feature_spec_version", "v1"),
        **meta.get("training_rule", {}),
    )
    truth = (
        pl.scan_parquet(run_dir / "payments.parquet")
        .filter(pl.col("gt_fraud_type") == "STRUCTURING")
        .select("uetr")
        .collect()["uetr"]
    )
    train = data.frame.filter((pl.col("split") == "train") & pl.col("uetr").is_in(truth.implode()))
    onnx = (folder / "model.onnx").read_bytes()
    raw = {s: onnx_probability(onnx, data.matrix(s)[0]) for s in ("train", "test")}
    champion = json.loads((folder / "eval.json").read_text())["models"]["champion"]
    return {
        "structuring_in_train": train.height,
        "structuring_trained_as_legit": int((~train["is_fraud"]).sum()),
        "cal_001": [champion["calibration_slope"], champion["calibration_intercept"]],
        "stab_001": psi(raw["train"], raw["test"], 10, 1e-4),
    }


def measure(run_dir: Path, folder: Path, days: tuple[int, int], with_noise: bool) -> dict[str, Any]:
    meta = json.loads((folder / "model_meta.json").read_text())
    decisions = dryrun.score(run_dir, folder, days[0]).filter(pl.col("sim_day") <= days[1])
    out: dict[str, Any] = {
        "model": str(folder),
        "feature_spec_version": meta.get("feature_spec_version", "v1"),
        "training_rule": meta.get("training_rule"),
        "label_as_of_day": meta["label_as_of_day"],
        "git_commit": meta.get("git_commit"),
        "t_hold": meta["t_hold"],
        "hold_rate": decisions.filter(pl.col("decision") != "ALLOW").height / decisions.height,
        "structuring": structuring_recall(run_dir, decisions.select("uetr", "decision"), days),
        # the model alone, no rules: score >= t_hold (t_block is never below it)
        "structuring_model_only": structuring_recall(
            run_dir,
            decisions.select(
                "uetr",
                decision=pl.when(pl.col("score") >= meta["t_hold"])
                .then(pl.lit("HOLD"))
                .otherwise(pl.lit("ALLOW")),
            ),
            days,
        ),
    }
    if with_noise:
        out |= noise(run_dir, folder, meta)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--model", type=Path, action="append", required=True)
    parser.add_argument("--days", type=int, nargs=2, default=[117, 130])
    parser.add_argument("--noise", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    days = (args.days[0], args.days[1])
    results = []
    for folder in args.model:
        r = measure(args.run, folder, days, args.noise)
        s = r["structuring"]
        recall = "n/a" if s["recall"] is None else f"{s['recall']:.4f}"
        alone = r["structuring_model_only"]["recall"]
        recall += f" (model alone {'n/a' if alone is None else f'{alone:.4f}'})"
        print(
            f"{folder}: {r['feature_spec_version']} {r['training_rule']} "
            f"structuring {s['held']}/{s['payments']} = {recall}, "
            f"hold rate {r['hold_rate']:.4f}"
            + (
                f", trained as legit {r['structuring_trained_as_legit']}, "
                f"CAL-001 {r['cal_001']}, STAB-001 {r['stab_001']:.4f}"
                if args.noise
                else ""
            ),
            flush=True,
        )
        results.append(r)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"note": "Synthetic data, measured on one laptop.",
                                    "days": list(days), "models": results}, indent=2))  # fmt: skip


if __name__ == "__main__":
    main()
