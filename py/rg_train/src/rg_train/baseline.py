"""Baselines (spec 8.5). The M2 rules-only baseline runs R001-R004 on reference features over a
whole run; M3 runs the same rules on a dataset's offline features (equal by parity) and adds
logistic regression (plan D4). Reads only payment-event columns, never ground truth (G8)."""

from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from rg_common.features import load_feature_spec
from rg_common.rules import evaluate, fraud_rules, load_rules
from rg_features.reference import INPUT_COLUMNS, FeatureState
from rg_train.dataset import Dataset
from rg_train.labels import DAY_MS, MATURITY_DAYS, epoch_ms, matured, run_start_ms
from rg_train.scored import ScoredModel, probability_model

PAYMENT_COLUMNS = [
    "uetr", "created_at", "amount_cents", "debtor_account", "debtor_agent",
    "creditor_account", "creditor_agent", "remittance_text",
]  # fmt: skip


def score_matured(
    run_dir: Path, as_of_day: int, maturity_days: int = MATURITY_DAYS
) -> pl.DataFrame:
    """Matured payments with uetr, amount_cents, is_fraud (known by T), fired (rule ids), held."""
    start_ms = run_start_ms(run_dir)
    payments = (
        pl.scan_parquet(run_dir / "payments.parquet")
        .select(PAYMENT_COLUMNS)
        .with_columns(event_ms=epoch_ms("created_at"))
        .filter(pl.col("event_ms") <= start_ms + as_of_day * DAY_MS)
        .sort("event_ms", "uetr")
        .collect()
    )
    names = load_feature_spec().names
    rules = fraud_rules(load_rules())
    state = FeatureState()
    fired = []
    for p in payments.select(INPUT_COLUMNS).iter_rows(named=True):
        features = dict(zip(names, state.process(p), strict=True))
        hits = evaluate(rules, amount_cents=p["amount_cents"], mode="MODEL", features=features)
        fired.append([r.id for r in hits])
    scored = payments.select("uetr", "amount_cents").with_columns(
        fired=pl.Series(fired, dtype=pl.List(pl.String))
    )
    labels = pl.read_parquet(run_dir / "labels.parquet")
    return (
        matured(payments, labels, start_ms, as_of_day, maturity_days)
        .join(scored, on="uetr", maintain_order="left")
        .with_columns(held=pl.col("fired").list.len() > 0)
    )


def _share(part: float, whole: float) -> float | None:
    return part / whole if whole else None


def baseline_metrics(scored: pl.DataFrame) -> dict[str, Any]:
    fraud = scored.filter("is_fraud")
    caught = fraud.filter("held")
    n_held = int(scored["held"].sum())
    return {
        "n_matured": scored.height,
        "n_fraud_known": fraud.height,
        "hold_rate": _share(n_held, scored.height),
        "precision": _share(caught.height, n_held),
        "recall": _share(caught.height, fraud.height),
        "value_detection_rate": _share(
            int(caught["amount_cents"].sum()), int(fraud["amount_cents"].sum())
        ),
        "fired_by_rule": {
            r.id: int(scored["fired"].list.contains(r.id).sum()) for r in fraud_rules(load_rules())
        },
    }


def rules_only_baseline(run_dir: Path, as_of_day: int) -> dict[str, Any]:
    """Hold rate, precision, recall and value detection of R001-R004 on matured payments."""
    return {"as_of_day": as_of_day} | baseline_metrics(score_matured(run_dir, as_of_day))


def rules_only(frame: pl.DataFrame) -> tuple[npt.NDArray[np.bool_], dict[str, int]]:
    """R001-R004 through the rule engine, row by row: held flags and how often each rule fired."""
    names = load_feature_spec().names
    rules = fraud_rules(load_rules())
    held = np.zeros(frame.height, dtype=bool)
    fires: Counter[str] = Counter()
    for i, row in enumerate(frame.select("amount_cents", *names).iter_rows()):
        hits = evaluate(
            rules,
            amount_cents=row[0],
            mode="MODEL",
            features=dict(zip(names, row[1:], strict=True)),
        )
        held[i] = bool(hits)
        fires.update(r.id for r in hits)
    return held, {r.id: fires[r.id] for r in rules}


def fit_logistic(dataset: Dataset, seed: int) -> ScoredModel:
    """Standardised logistic regression on the float32 training matrix, with its own isotonic
    table and thresholds set on validation."""
    x, y = dataset.matrix("train")
    model = make_pipeline(
        StandardScaler(),
        LogisticRegression(class_weight="balanced", max_iter=2000, random_state=seed),
    ).fit(x, y)
    return probability_model("logistic_regression", lambda x: model.predict_proba(x)[:, 1], dataset)
