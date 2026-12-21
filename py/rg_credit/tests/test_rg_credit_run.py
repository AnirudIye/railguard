"""Training, evaluating and writing a credit version, on generated loans."""

import json
from dataclasses import replace
from pathlib import Path

import joblib
import numpy as np
import polars as pl
import pytest

from rg_common.features import load_feature_spec
from rg_credit.dataset import build_credit_dataset
from rg_credit.policy import policy_held
from rg_credit.run import REFERRAL_RATE, credit_logistic, train
from rg_train.export import missing_meta_fields, onnx_probability
from rg_train.submit import SUBMITTED_FILES

KINDS = ["scorecard", "gbm"]


@pytest.mark.parametrize("kind", KINDS)
def test_both_kinds_write_a_complete_version(credit_artifacts: dict[str, Path], kind: str) -> None:
    out = credit_artifacts[kind]
    assert all((out / name).is_file() for name in SUBMITTED_FILES)
    meta = json.loads((out / "model_meta.json").read_text())
    assert missing_meta_fields(meta) == []
    role = {"scorecard": "champion", "gbm": "challenger"}[kind]
    assert (meta["model_name"], meta["domain"], meta["kind"], meta["role"]) == (
        "credit_default", "credit", kind, role,
    )  # fmt: skip
    assert meta["feature_names"] == load_feature_spec("credit1").names
    assert meta["test_block_count"] == 8
    assert "training_rule" not in meta
    assert {p.name for p in credit_artifacts.values()} == {"v1", "v2"}


@pytest.mark.parametrize("kind", KINDS)
def test_the_shipped_onnx_matches_the_shipped_model(
    credit_run: Path, credit_artifacts: dict[str, Path], kind: str
) -> None:
    out, x = credit_artifacts[kind], build_credit_dataset(credit_run).matrix("test")[0]
    model = joblib.load(out / "model.joblib")
    raw = onnx_probability((out / "model.onnx").read_bytes(), x)
    assert np.abs(raw - model.predict_proba(x)[:, 1]).max() <= 1e-5


@pytest.mark.parametrize("kind", KINDS)
def test_artifacts_hold_no_real_loan(
    credit_run: Path, credit_artifacts: dict[str, Path], kind: str
) -> None:
    out = credit_artifacts[kind]
    names = ("model_meta.json", "eval.json", "eval.html", "search.json")
    text = "".join((out / name).read_text() for name in names)
    frame = build_credit_dataset(credit_run).frame
    assert not [i for i in frame["uetr"].str.strip_chars_start("0").to_list() if i in text]
    features = frame.select(load_feature_spec("credit1").names).to_numpy().astype(np.float32)
    rows = {tuple(r) for r in features.tolist()}
    golden = json.loads((out / "model_meta.json").read_text())["golden_vectors"]
    assert len(golden) == 100
    assert not [g for g in golden if tuple(g["features"]) in rows]


@pytest.mark.parametrize("kind", KINDS)
def test_it_refers_at_most_five_percent_and_never_declines(
    credit_artifacts: dict[str, Path], kind: str
) -> None:
    out = credit_artifacts[kind]
    meta = json.loads((out / "model_meta.json").read_text())
    champion = json.loads((out / "eval.json").read_text())["models"]["champion"]
    assert meta["t_block"] is None and champion["at_t_hold"]["blocked"] == 0
    assert 0 < champion["valid_hold_rate"] <= REFERRAL_RATE == 0.05
    assert meta["achieved_referral_rate"] == champion["valid_hold_rate"]


def test_the_page_talks_about_loans(credit_artifacts: dict[str, Path]) -> None:
    for out in credit_artifacts.values():
        page = (out / "eval.html").read_text().lower()
        assert "<img" not in page  # a chart of loans per score bin would show small counts
        assert "freddie mac loan data" in page and "defaults" in page
        for word in ("synthetic", "fraud", "payment", "uetr"):
            assert word not in page
        assert "honesty" not in json.loads((out / "eval.json").read_text())


def test_scorecard_bins_hold_no_counts(credit_artifacts: dict[str, Path]) -> None:
    """With exact weights of evidence and the split's totals, a count could be worked back."""
    meta = json.loads((credit_artifacts["scorecard"] / "model_meta.json").read_text())
    for row in meta["scorecard"]["bins"]:
        assert not {"loans", "defaults"} & row.keys()
        assert row["woe"] == round(row["woe"], 2)


def test_the_logistic_baseline_reads_a_missing_value_as_the_median(credit_run: Path) -> None:
    data = build_credit_dataset(credit_run)
    known = data.frame.filter((pl.col("split") == "train") & (pl.col("dti") != -1))["dti"]
    assert (data.frame["dti"] == -1).any()
    filled = data.frame.with_columns(
        pl.when(pl.col("dti") == -1).then(known.median()).otherwise(pl.col("dti")).alias("dti")
    )
    expected = credit_logistic(replace(data, frame=filled), seed=1).raw
    np.testing.assert_allclose(credit_logistic(data, seed=1).raw, expected)


def test_policy_ignores_missing_values() -> None:
    frame = pl.DataFrame(
        {
            "credit_score": [-1.0, 659.0, 660.0, 700.0, 700.0, 700.0],
            "ltv": [-1.0, 80.0, 95.0, 96.0, 80.0, 80.0],
            "dti": [-1.0, 30.0, 45.0, 30.0, 46.0, 30.0],
        }
    )
    assert policy_held(frame).tolist() == [False, True, False, True, True, False]


def test_a_model_that_refers_nobody_stops(
    credit_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("rg_credit.run.REFERRAL_RATE", 1e-9)
    with pytest.raises(ValueError, match="refers no loans"):
        train(credit_run, "scorecard", developer="anirud.dev", seed=1, trials=1,
              artifacts_dir=tmp_path)  # fmt: skip
    assert not list(tmp_path.iterdir())
