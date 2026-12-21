"""The weight-of-evidence scorecard and its ONNX graph."""

import math

import numpy as np
import numpy.typing as npt
import pytest

from rg_credit.scorecard import Scorecard, fit_scorecard, scorecard_onnx
from rg_train.export import onnx_probability

Matrix = npt.NDArray[np.float32]
Labels = npt.NDArray[np.int64]


def two_bins() -> tuple[Matrix, Labels]:
    """90 goods and 10 defaults at 1, then 50 and 50 at 2."""
    x = np.repeat([1.0, 2.0], 100).astype(np.float32).reshape(-1, 1)
    y = np.r_[np.zeros(90), np.ones(10), np.zeros(50), np.ones(50)].astype(np.int64)
    return x, y


@pytest.fixture(scope="module")
def world() -> tuple[Matrix, Labels]:
    """A score, a ratio with 5% missing, a rare flag, a constant and a spread that can be -1."""
    rng = np.random.default_rng(3)
    n = 20_000
    score, ratio = rng.integers(500, 850, n), rng.integers(20, 98, n).astype(float)
    ratio[rng.random(n) < 0.05] = -1
    flag, spread = rng.random(n) < 0.04, np.round(rng.normal(0, 1, n), 1)
    logit = (
        -3 - 0.02 * (score - 700) + 0.03 * np.where(ratio < 0, 0, ratio - 70) + 3 * flag + spread
    )
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(np.int64)
    x = np.column_stack([score, ratio, flag, np.ones(n), spread]).astype(np.float32)
    return x, y


NAMES = ["score", "ratio", "flag", "constant", "spread"]
CAN_BE_MISSING = [True, True, True, True, False]


@pytest.fixture(scope="module")
def card(world: tuple[Matrix, Labels]) -> Scorecard:
    return fit_scorecard(*world, NAMES, CAN_BE_MISSING, seed=1)


def test_woe_matches_a_hand_worked_table() -> None:
    card = fit_scorecard(*two_bins(), ["x"], [False], seed=1)
    # 140 goods and 60 defaults: half a default is matched by 0.5 * 140 / 60 goods.
    goods = 0.5 * 140 / 60
    want = [
        math.log(((90 + goods) / 140) / (10.5 / 60)),
        math.log(((50 + goods) / 140) / (50.5 / 60)),
    ]
    rows = card.table()
    assert [r["woe"] for r in rows] == pytest.approx(want, abs=1e-12)
    assert [(r["loans"], r["defaults"]) for r in rows] == [(100, 10), (100, 50)]


def test_missing_has_its_own_bin(card: Scorecard, world: tuple[Matrix, Labels]) -> None:
    first = next(r for r in card.table() if r["feature"] == "ratio")
    assert first["missing"] and first["loans"] == int((world[0][:, 1] == -1).sum())


def test_a_missing_value_never_seen_in_training_is_neutral(card: Scorecard) -> None:
    assert next(r for r in card.table() if r["feature"] == "score")["loans"] == 0
    assert next(r for r in card.table() if r["feature"] == "score")["woe"] == pytest.approx(0)


def test_minus_one_is_a_real_value_when_the_feature_cannot_be_missing(card: Scorecard) -> None:
    assert not any(r["missing"] for r in card.table() if r["feature"] == "spread")
    near = np.tile(np.array([700, 70, 0, 1, 0], dtype=np.float32), (2, 1))
    near[:, 4] = [-1.0, -1.01]
    a, b = card.predict_proba(near)[:, 1]
    assert a == b


def test_a_bin_with_no_defaults_is_finite() -> None:
    x = np.repeat([1.0, 2.0], 100).astype(np.float32).reshape(-1, 1)
    y = np.r_[np.zeros(100), np.zeros(50), np.ones(50)].astype(np.int64)
    assert np.isfinite(fit_scorecard(x, y, ["x"], [False], seed=1).predict_proba(x)).all()


def test_constant_feature_contributes_zero(card: Scorecard, world: tuple[Matrix, Labels]) -> None:
    assert card.dropped == ["constant"]
    assert (card.shap_values(world[0])[:, 3] == 0).all()


def test_a_rare_flag_keeps_its_bin(card: Scorecard) -> None:
    assert len([r for r in card.table() if r["feature"] == "flag"]) == 3  # missing, 0, 1


def test_small_bins_are_merged(card: Scorecard, world: tuple[Matrix, Labels]) -> None:
    rows = [r for r in card.table() if not r["missing"]]
    assert min(r["loans"] for r in rows) >= 0.02 * len(world[1])
    assert max(sum(r["feature"] == n for r in rows) for n in NAMES) <= 8


def test_onnx_matches_predict_proba(card: Scorecard, world: tuple[Matrix, Labels]) -> None:
    rng = np.random.default_rng(5)
    x = world[0][rng.integers(0, len(world[0]), 5_000)]
    edges = []
    for j, cuts in enumerate(card.edges):
        for cut in cuts:
            for value in (np.nextafter(cut, np.float32(-np.inf)), cut,
                          np.nextafter(cut, np.float32(np.inf))):  # fmt: skip
                row = x[0].copy()
                row[j] = value
                edges.append(row)
    x = np.vstack([x, *edges])
    diff = np.abs(onnx_probability(scorecard_onnx(card), x) - card.predict_proba(x)[:, 1])
    assert diff.max() <= 1e-6


def test_shap_values_add_up(card: Scorecard, world: tuple[Matrix, Labels]) -> None:
    x = world[0][:500]
    p = card.predict_proba(x)[:, 1]
    total = card.shap_values(x).sum(axis=1) + card.mean_logit
    assert np.abs(total - np.log(p / (1 - p))).max() <= 1e-9


def test_scorecard_ranks(card: Scorecard, world: tuple[Matrix, Labels]) -> None:
    x, y = world
    p = card.predict_proba(x)[:, 1]
    assert p[y == 1].mean() > 2 * p[y == 0].mean()


def test_no_defaults_raises() -> None:
    x, y = two_bins()
    with pytest.raises(ValueError, match="default"):
        fit_scorecard(x, np.zeros_like(y), ["x"], [False], seed=1)
