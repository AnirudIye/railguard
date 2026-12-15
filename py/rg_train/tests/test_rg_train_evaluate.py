"""Out-of-time evaluation, the day-block bootstrap, the honesty appendix and the HTML report
(spec 8.7; M3 plan D5)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from sklearn.metrics import average_precision_score

from rg_train import honesty as gt
from rg_train.dataset import Splits
from rg_train.evaluate import (
    BANNER,
    calibration_line,
    day_block_bootstrap,
    evaluate,
    reliability,
    render_eval,
    weighted_average_precision,
)
from rg_train.honesty import NOTE
from rg_train.scored import ScoredModel, binary_model


def test_weighted_average_precision_matches_sklearn() -> None:
    rng = np.random.default_rng(8)
    for _ in range(20):
        y = (rng.random(3_000) < 0.05).astype(np.int64)
        score = rng.integers(0, 40, size=3_000) / 40  # many ties
        weight = rng.integers(0, 4, size=3_000).astype(np.float64)
        want = average_precision_score(y, score, sample_weight=weight)
        got = weighted_average_precision(y, score, weight)
        assert got is not None and abs(got - want) <= 1e-12
    y = np.array([1, 0, 1, 0])
    assert (
        weighted_average_precision(y, np.array([0.9, 0.1, 0.8, 0.2]), np.array([0, 1, 0, 2.0]))
        is None
    )


def test_bootstrap_is_seeded_and_skips_fraud_free_draws() -> None:
    rng = np.random.default_rng(2)
    days = np.repeat(np.arange(49, 56), 100)
    y = ((days == 51) & (rng.random(700) < 0.2)).astype(np.int64)
    score = rng.random(700) + y * 0.5
    stat = lambda w: weighted_average_precision(y, score, w)  # noqa: E731
    first = day_block_bootstrap(days, stat, resamples=1_000, seed=4)
    again = day_block_bootstrap(days, stat, resamples=1_000, seed=4)
    assert first == again
    used, low, high = first["n_resamples_used"], first["low"], first["high"]
    assert isinstance(used, int) and 0 < used < 1_000
    assert low is not None and high is not None and low <= high
    none = day_block_bootstrap(days, lambda w: None, resamples=50, seed=4)
    assert none == {"low": None, "high": None, "n_resamples_used": 0}


def test_calibration_slope_and_intercept_near_identity() -> None:
    rng = np.random.default_rng(3)
    score = rng.uniform(0.01, 0.99, size=200_000)
    y = (rng.random(200_000) < score).astype(np.int64)
    line = calibration_line(y, score)
    assert line is not None
    slope, intercept = line
    assert abs(slope - 1) < 0.05 and abs(intercept) < 0.1
    assert calibration_line(np.zeros(10, dtype=np.int64), np.full(10, 0.5)) is None
    assert calibration_line(np.ones(10, dtype=np.int64), np.full(10, 0.5)) is None


def sample_frame(n_per_day: int = 400, seed: int = 0) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    days = np.repeat(np.arange(49, 56), n_per_day)
    return pl.DataFrame(
        {
            "uetr": [f"00000000-0000-4000-8000-{i:012d}" for i in range(days.size)],
            "day": days,
            "amount_cents": rng.integers(100, 1_000_000, size=days.size),
            "is_fraud": rng.random(days.size) < 0.03,
        }
    )


def probability(name: str, frame: pl.DataFrame, seed: int) -> ScoredModel:
    rng = np.random.default_rng(seed)
    y = frame["is_fraud"].to_numpy()
    raw = np.clip(rng.normal(0.2, 0.1, size=y.size) + 0.4 * y, 0, 1)
    t_hold, t_block = float(np.quantile(raw, 0.995)), float(np.quantile(raw, 0.999))
    blocked = raw >= t_block
    return ScoredModel(name, "probability", raw, raw, (raw >= t_hold) & ~blocked, blocked,
                       t_hold, t_block, None, 0.005)  # fmt: skip


def test_value_detection_counts_held_or_blocked() -> None:
    frame = pl.DataFrame(
        {
            "uetr": [f"00000000-0000-4000-8000-{i:012d}" for i in range(4)],
            "day": [49, 49, 50, 50],
            "amount_cents": [100, 200, 700, 5],
            "is_fraud": [True, True, True, False],
        }
    )
    raw = np.array([0.9, 0.6, 0.1, 0.2])
    model = ScoredModel("m", "probability", raw, raw, np.array([False, True, False, False]),
                        np.array([True, False, False, False]), 0.5, 0.8, None, 0.0)  # fmt: skip
    result = evaluate(frame, [model], seed=1, splits=Splits.for_as_of(85), honesty={"note": NOTE})
    at_hold = result["models"]["m"]["at_t_hold"]
    assert at_hold["value_detection_rate"] == pytest.approx(300 / 1_000)
    assert at_hold["recall"] == pytest.approx(2 / 3)
    assert at_hold["precision"] == 1.0
    assert (at_hold["held"], at_hold["blocked"]) == (1, 1)


def test_eval_json_shape() -> None:
    frame = sample_frame()
    rules_held = np.zeros(frame.height, dtype=bool)
    rules_held[::50] = True
    models = [
        probability("champion", frame, 1),
        probability("logistic_regression", frame, 2),
        binary_model("rules_only", rules_held),
    ]
    honesty = {"note": NOTE, "n_fraud": 3}
    result = evaluate(frame, models, seed=5, splits=Splits.for_as_of(85), honesty=honesty)
    json.dumps(result)  # plain JSON, no numpy types
    assert list(result["models"]) == ["champion", "logistic_regression", "rules_only"]
    rules = result["models"]["rules_only"]
    assert rules["kind"] == "binary"
    assert rules["log_loss"] is None and rules["brier"] is None
    assert rules["calibration_slope"] is None and rules["reliability"] is None
    assert result["rules_only_hold_rate"] == pytest.approx(rules_held.mean())
    for name in ("champion", "logistic_regression"):
        m = result["models"][name]
        assert m["recall_at_rules_hold_rate"]["recall"] is not None
        assert m["log_loss"] > 0 and 0 < m["brier"] < 1
        assert 1 <= m["reliability"]["bins"] <= 10
        assert m["pr_auc_ci"]["n_resamples_used"] == 1_000
        assert m["pr_auc_ci"]["low"] <= m["pr_auc"] <= m["pr_auc_ci"]["high"]
    assert result["split_days"]["warmup"] == [1, 14]
    assert result["split_days"]["test"] == [49, 55]
    assert "warm-up" in result["split_days"]["note"]
    assert result["honesty"] == honesty
    assert result["banner"] == BANNER == "Synthetic data. Portfolio project. Not a real bank model."


def test_eval_report_says_synthetic(tmp_path: Path) -> None:
    frame = sample_frame()
    models = [
        probability("champion", frame, 1),
        binary_model("rules_only", np.zeros(frame.height, bool)),
    ]
    honesty = {"note": NOTE, "n_fraud": 3, "never_reported_share": 0.2,
               "not_reported_by_t_share": 0.5, "models": {}, "by_type": {}}  # fmt: skip
    result = evaluate(frame, models, seed=5, splits=Splits.for_as_of(85), honesty=honesty)
    html = render_eval(result, tmp_path).read_text()
    assert "Synthetic data. Portfolio project. Not a real bank model." in html
    assert "days 1 to 14" in html and "warm-up" in html
    assert NOTE in html
    assert html.count("data:image/png;base64,") >= 3


def test_eval_report_states_the_training_rule(tmp_path: Path) -> None:
    frame = sample_frame()
    models = [probability("champion", frame, 1), binary_model("r", np.zeros(frame.height, bool))]
    honesty = {"note": NOTE, "n_fraud": 3, "never_reported_share": 0.2,
               "not_reported_by_t_share": 0.5, "models": {}, "by_type": {}}  # fmt: skip
    result = evaluate(frame, models, seed=5, splits=Splits.for_as_of(85), honesty=honesty)
    rule = {"recent_positives": True, "recent_negatives": True, "recency_weight_days": 7}
    result["run"] = {
        "model_name": "fraud_gbm", "version": 2, "run_id": "r", "as_of_day": 85,
        "maturity_days": 14, "dataset_sha256": "x", "training_rule": rule,
        "recent_positives": 2_100, "recent_negatives": 5_860_000,
    }  # fmt: skip
    html = render_eval(result, tmp_path).read_text()
    assert "2100 labelled immature fraud payments added as train positives (weight 2)" in html
    assert (
        "5860000 immature payments with no fraud label by the as-of day added as negatives" in html
    )
    result["run"]["training_rule"] = {**rule, "recent_negatives": False}
    html = render_eval(result, tmp_path).read_text()
    assert "labelled immature fraud payments" in html and "added as negatives" not in html


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def test_honesty_test_split_summary(tmp_path: Path) -> None:
    start, day = 1_799_020_800_000, 86_400_000
    u = [f"00000000-0000-4000-8000-{i:012d}" for i in range(6)]
    pl.DataFrame(
        {
            "uetr": u,
            "amount_cents": [100, 300, 600, 50, 70, 999],
            "gt_is_fraud": [True, True, True, False, False, True],
            "gt_fraud_type": ["ATO", "MULE", "MULE", None, None, "ATO"],
        }
    ).write_parquet(tmp_path / "payments.parquet")
    pl.DataFrame(
        {"uetr": [u[0], u[1]], "labelled_at": [iso(start + 80 * day), iso(start + 90 * day)]}
    ).write_parquet(tmp_path / "labels.parquet")
    (tmp_path / "manifest.json").write_text(json.dumps({"start": "2027-01-04T00:00:00+00:00"}))
    out = gt.test_split_summary(
        tmp_path, 85, test_uetrs=u[:5], held={"champion": [u[0], u[2], u[3]]}
    )
    assert out["note"] == NOTE
    assert out["n_fraud"] == 3  # u[5] is fraud but not in the test split
    assert out["never_reported_share"] == pytest.approx(1 / 3)  # u[2] never gets a label
    assert out["not_reported_by_t_share"] == pytest.approx(2 / 3)  # u[1] arrives after T
    assert out["models"]["champion"]["recall"] == pytest.approx(2 / 3)
    assert out["models"]["champion"]["value_detection_rate"] == pytest.approx(700 / 1_000)
    assert out["by_type"]["MULE"]["payments"] == 2


def test_reliability_keeps_its_bins_when_most_scores_share_a_plateau() -> None:
    rng = np.random.default_rng(9)
    score = np.where(rng.random(100_000) < 0.97, 0.0004, rng.uniform(0.05, 1.0, size=100_000))
    y = (rng.random(100_000) < score).astype(np.float64)
    table = reliability(y, score)
    assert table["bins"] >= 8  # isotonic plateaus must not collapse the table to one bin
    assert sum(b["n"] for b in table["table"]) == 100_000
    assert all(b["n"] > 0 for b in table["table"])
    assert table["table"][0]["low"] == 0.0 and table["table"][-1]["high"] == 1.0


def test_evaluate_gives_nulls_not_a_crash_when_every_test_row_is_fraud() -> None:
    frame = sample_frame(n_per_day=20).with_columns(is_fraud=pl.lit(True))
    result = evaluate(frame, [probability("champion", frame, 1)], seed=1,
                      splits=Splits.for_as_of(85), honesty={"note": NOTE})  # fmt: skip
    m = result["models"]["champion"]
    assert m["roc_auc"] is None and m["calibration_slope"] is None
    assert m["pr_auc"] == 1.0
