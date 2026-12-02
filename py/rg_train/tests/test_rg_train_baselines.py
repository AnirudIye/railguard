"""Rules-only and logistic regression baselines, and the champion's validation-set thresholds
(spec 8.5, 8.6; M3 plan D4)."""

from collections import Counter
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from sklearn.ensemble import HistGradientBoostingClassifier

from rg_train.baseline import fit_logistic, rules_only, score_matured
from rg_train.calibration import calibrate
from rg_train.dataset import Dataset, build_dataset
from rg_train.export import export_onnx, onnx_probability
from rg_train.scored import ScoredModel, score_champion


@pytest.fixture(scope="module")
def dev_data(dev_run: Path) -> Dataset:
    return build_dataset(dev_run, as_of_day=60)


def test_rules_only_on_dev_world_matches_m2_baseline(dev_run: Path, dev_data: Dataset) -> None:
    test = dev_data.frame.filter(pl.col("split") == "test")
    held, fires = rules_only(test)
    m2 = score_matured(dev_run, 60).join(test.select("uetr"), on="uetr", how="semi")
    assert m2.height == test.height
    assert set(test.filter(held)["uetr"]) == set(m2.filter("held")["uetr"])
    want = Counter(rule for hits in m2["fired"].to_list() for rule in hits)
    assert fires == {r: want.get(r, 0) for r in ("R001", "R002", "R003", "R004")}
    assert 0 < held.sum() < test.height


def check_thresholds(scored: ScoredModel, test_rows: int) -> None:
    assert scored.kind == "probability" and scored.calibration is not None
    assert scored.raw.shape == (test_rows,)
    assert scored.calibrated is not None and scored.t_hold is not None
    np.testing.assert_array_equal(scored.calibrated, calibrate(scored.raw, scored.calibration))
    assert scored.valid_hold_rate is not None and 0 <= scored.valid_hold_rate <= 0.005
    flagged = scored.calibrated >= scored.t_hold
    assert np.array_equal(scored.held | scored.blocked, flagged)
    assert not (scored.held & scored.blocked).any()
    if scored.t_block is None:
        assert not scored.blocked.any()
    else:
        assert scored.t_block >= scored.t_hold
        assert np.array_equal(scored.blocked, scored.calibrated >= scored.t_block)


def test_logistic_baseline_is_seeded_and_thresholded(dev_data: Dataset) -> None:
    first = fit_logistic(dev_data, seed=3)
    again = fit_logistic(dev_data, seed=3)
    np.testing.assert_array_equal(first.raw, again.raw)
    assert first.name == "logistic_regression"
    check_thresholds(first, dev_data.matrix("test")[0].shape[0])


def test_champion_is_calibrated_and_thresholded_on_validation(dev_data: Dataset) -> None:
    x, y = dev_data.matrix("train")
    xv, yv = dev_data.matrix("valid")
    model = HistGradientBoostingClassifier(max_iter=50, random_state=0).fit(x, y)
    onnx_bytes = export_onnx(model)
    scored = score_champion(onnx_bytes, dev_data)
    assert scored.name == "champion"
    check_thresholds(scored, dev_data.matrix("test")[0].shape[0])
    np.testing.assert_array_equal(
        scored.raw, onnx_probability(onnx_bytes, dev_data.matrix("test")[0])
    )
