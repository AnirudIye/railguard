"""Seeded search, the isotonic calibration table and the hold and block thresholds (spec 8.5,
8.6; M3 plan D3)."""

from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.isotonic import IsotonicRegression

from rg_train.calibration import (
    block_threshold,
    calibrate,
    fit_calibration,
    hold_threshold,
)
from rg_train.train import search, search_rows


def test_calibrate_matches_isotonic_predict() -> None:
    rng = np.random.default_rng(1)
    raw = rng.beta(0.5, 8, size=5_000)
    y = (rng.random(5_000) < raw).astype(np.int64)
    table = fit_calibration(raw, y)
    iso = IsotonicRegression(out_of_bounds="clip").fit(raw, y)
    probe = np.concatenate([rng.uniform(-0.5, 1.5, size=10_000), [raw.min(), raw.max()]])
    np.testing.assert_allclose(calibrate(probe, table), iso.predict(probe), rtol=0, atol=1e-12)
    assert table.thresholds == sorted(table.thresholds)
    assert len(table.thresholds) == len(table.values)


def test_hold_threshold_with_ties() -> None:
    scores = np.linspace(0.0, 1.0, 1_000)
    t = hold_threshold(scores)
    assert (scores >= t).sum() == 5
    assert t == scores[-5]
    plateau = np.concatenate([np.linspace(0.0, 0.5, 992), np.full(8, 0.9)])  # top 8 rows tie
    t = hold_threshold(plateau)
    assert t > 0.9
    assert (plateau >= t).mean() < 0.005


def test_hold_threshold_takes_a_lower_plateau_when_it_fits() -> None:
    scores = np.concatenate([np.linspace(0.0, 0.5, 995), np.full(3, 0.8), [0.95, 0.95]])
    t = hold_threshold(scores)
    assert t == 0.8 and (scores >= t).sum() == 5  # 0.5 would hold 6


def test_block_threshold_cases() -> None:
    scores = np.linspace(0.0, 1.0, 10_000)
    never = np.zeros(10_000, dtype=np.int64)
    never[::2] = 1  # precision is about 0.5 everywhere
    assert block_threshold(scores, never) is None

    y = np.zeros(10_000, dtype=np.int64)
    y[-30:] = 1  # the top 30 rows (0.3%) are all fraud
    t = block_threshold(scores, y)
    assert t is not None
    blocked = scores >= t
    assert blocked.mean() <= 0.001 and y[blocked].mean() >= 0.9
    assert t == scores[-10]  # the cap stops it at 10 rows, not 30

    y2 = np.zeros(10_000, dtype=np.int64)
    y2[-30:-20] = 1  # fraud sits at 0.2-0.3%, under clean rows: precision fails inside the cap
    assert block_threshold(scores, y2) is None


def small_data(seed: int, n: int = 6_000) -> tuple[np.ndarray, ...]:
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, 5)).astype(np.float32)
    logit = 2.5 * x[:, 0] - 1.5 * x[:, 1] - 5.0
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(np.int64)
    half = n // 2
    return x[:half], y[:half], x[half:], y[half:]


def test_search_is_seeded_and_logs_every_trial() -> None:
    data = small_data(4)
    first = search(*data, seed=7, trials=3)
    again = search(*data, seed=7, trials=3)
    keys = ("params", "n_iter", "valid_average_precision")
    assert [[t[k] for k in keys] for t in first.trials] == [
        [t[k] for k in keys] for t in again.trials
    ]
    assert len(first.trials) == 3
    for trial in first.trials:
        p = trial["params"]
        assert set(p) == {
            "learning_rate", "max_leaf_nodes", "min_samples_leaf", "l2_regularization",
            "max_iter", "class_weight",
        }  # fmt: skip
        assert 0.02 <= p["learning_rate"] <= 0.3
        assert 15 <= p["max_leaf_nodes"] <= 127
        assert 20 <= p["min_samples_leaf"] <= 1_000
        assert 1e-3 <= p["l2_regularization"] <= 10
        assert p["max_iter"] in (200, 500, 1_000)
        assert p["class_weight"] in ("balanced", {0: 1, 1: 10}, {0: 1, 1: 100})
        assert trial["fit_seconds"] >= 0 and 1 <= trial["n_iter"] <= p["max_iter"]
    best = max(first.trials, key=lambda t: t["valid_average_precision"])
    assert first.params == best["params"]
    assert first.search_sample == 1.0
    assert isinstance(first.model, HistGradientBoostingClassifier)


def test_search_sample_keeps_every_fraud_row() -> None:
    rng = np.random.default_rng(0)
    y = (rng.random(40_000) < 0.01).astype(np.int64)
    rows, weights = search_rows(y, 0.25, seed=3)
    assert set(np.flatnonzero(y == 1)) <= set(rows.tolist())
    legit = rows[y[rows] == 0]
    assert 0.23 < legit.size / (y == 0).sum() < 0.27
    assert np.all(weights[y[rows] == 1] == 1.0) and np.all(weights[y[rows] == 0] == 4.0)
    assert np.all(np.diff(rows) > 0)
    assert search_rows(y, 1.0, seed=3)[0].tolist() == list(range(y.size))


def test_search_with_a_sample_refits_on_every_training_row() -> None:
    x, y, xv, yv = small_data(5)
    result = search(x, y, xv, yv, seed=2, trials=2, search_sample=0.25)
    assert result.search_sample == 0.25
    refit = HistGradientBoostingClassifier(
        **result.params, early_stopping=True, n_iter_no_change=20, random_state=2
    ).fit(x, y, X_val=xv, y_val=yv)
    np.testing.assert_array_equal(result.model.predict_proba(xv), refit.predict_proba(xv))


def test_search_with_no_validation_fraud_raises() -> None:
    x, y, xv, _ = small_data(6)
    with pytest.raises(ValueError, match="validation split has no fraud"):
        search(x, y, xv, np.zeros(len(xv), dtype=np.int64), seed=1, trials=1)


def test_search_with_no_training_fraud_raises() -> None:
    x, y, xv, yv = small_data(6)
    with pytest.raises(ValueError, match="training split has no fraud"):
        search(x, np.zeros(len(x), dtype=np.int64), xv, yv, seed=1, trials=1)


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.tuples(st.floats(0, 1), st.booleans()), min_size=2, max_size=60),
    st.lists(st.floats(-1, 2), min_size=1, max_size=20),
)
def test_calibrate_equals_isotonic_predict_for_any_data(
    points: list[tuple[float, bool]], probe: list[float]
) -> None:
    raw = np.array([r for r, _ in points])
    y = np.array([int(f) for _, f in points])
    table = fit_calibration(raw, y)
    want = IsotonicRegression(out_of_bounds="clip").fit(raw, y).predict(np.array(probe))
    np.testing.assert_allclose(calibrate(np.array(probe), table), want, rtol=0, atol=1e-12)


@pytest.mark.parametrize("sample", [1.0, 0.5])
def test_base_weight_reaches_the_final_fit(monkeypatch: pytest.MonkeyPatch, sample: float) -> None:
    from rg_train import train

    rng = np.random.default_rng(0)
    x = rng.normal(size=(400, 3)).astype(np.float32)
    y = (x[:, 0] + rng.normal(scale=0.5, size=400) > 1).astype(np.int64)
    base = np.where(np.arange(400) % 2 == 0, 2.0, 1.0)
    calls: list[Any] = []
    real = train._fit

    def spy(params: Any, x: Any, y: Any, xv: Any, yv: Any, seed: Any, weight: Any = None) -> Any:
        calls.append((len(y), weight))
        return real(params, x, y, xv, yv, seed, weight)

    monkeypatch.setattr(train, "_fit", spy)
    train.search(x, y, x, y, seed=1, trials=1, search_sample=sample, base_weight=base)
    size, weight = calls[-1]  # the final fit: the refit on all rows, or the best trial at 1.0
    assert size == 400 if sample < 1.0 else True
    assert weight is not None and weight.size == size
    if sample < 1.0:
        assert len(calls) == 2 and np.array_equal(weight, base)
    else:
        assert np.array_equal(weight, base)
