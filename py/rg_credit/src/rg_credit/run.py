"""rg-credit train (ADR-016): a scorecard or a gradient boosting model on the credit dataset,
written as a version folder that rg-train submit and the workbench take like any other.

Test years are scored once, after the settings, the calibration and the cutoff are fixed on the
calibration years. Nothing written holds a real loan: the golden vectors are generated.
"""

import hashlib
import io
import platform
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any, Literal

import joblib
import numpy as np
import numpy.typing as npt
import polars as pl

from rg_credit.dataset import RELEASE, build_credit_dataset
from rg_credit.policy import policy_held
from rg_credit.scorecard import MIN_INFORMATION, Scorecard, fit_scorecard, scorecard_onnx
from rg_train.baseline import fit_logistic
from rg_train.calibration import CalibrationTable, calibrate
from rg_train.dataset import Dataset
from rg_train.evaluate import evaluate, render_eval
from rg_train.export import (
    PARITY_TOLERANCE,
    TARGET_OPSET,
    export_onnx,
    missing_meta_fields,
    onnx_max_abs_diff,
    onnx_probability,
)
from rg_train.run import LIBRARIES, ParityError, git_commit, next_version, write_version
from rg_train.scored import ScoredModel, binary_model, probability_model
from rg_train.train import search

MODEL_NAME = "credit_default"
BANNER = "Freddie Mac loan data, for non-commercial research. Batch only: never scores live."
Kind = Literal["scorecard", "gbm"]
KINDS: tuple[Kind, ...] = ("scorecard", "gbm")
ROLES: dict[Kind, str] = {"scorecard": "champion", "gbm": "challenger"}
REFERRAL_RATE = 0.05  # at most this share of calibration-year loans goes to manual review
MAX_BINS, MIN_BIN_SHARE = 8, 0.02
SEARCH_SAMPLE = 0.25
GOLDEN_ROWS = 100
SMALL = 10  # Freddie Mac's terms: a count from 1 to 9 is written as "<10"
TEMPLATE = Path(__file__).parent / "templates" / "eval.html.j2"


def hide_small(count: int) -> int | str:
    return f"<{SMALL}" if 0 < count < SMALL else count


def kind_of(model: Any) -> Kind:
    return "scorecard" if isinstance(model, Scorecard) else "gbm"


def dataset_facts(dataset: Dataset, kind: Kind) -> dict[str, Any]:
    """The model_meta.json fields that follow from the dataset and the kind of model. Training
    writes them, and the workbench works them out again to check them."""
    test_days = dataset.frame.filter(pl.col("split") == "test")["day"]
    return {
        "kind": kind,
        "role": ROLES[kind],
        "data_release": RELEASE,
        "feature_spec_version": dataset.feature_spec,
        "feature_names": dataset.spec.names,
        "train_days": list(dataset.splits.train),
        "valid_days": list(dataset.splits.valid),
        "test_days": list(dataset.splits.test),
        "test_block_count": test_days.n_unique(),
        "label_as_of_day": dataset.as_of_day,
        "maturity_days": dataset.maturity_days,
    }


def credit_logistic(dataset: Dataset, seed: int) -> ScoredModel:
    """The logistic baseline, as training and validation both fit it."""
    return fit_logistic(dataset, seed, hold_rate=REFERRAL_RATE, block=False, fill_missing=True)


def _golden_rows(x: npt.NDArray[np.float32], seed: int) -> npt.NDArray[np.float32]:
    """Generated loans: each feature drawn on its own from its training deciles, then rounded to
    two significant figures, so no row is a real loan."""
    rng = np.random.default_rng(seed)
    deciles = np.quantile(x, np.linspace(0, 1, 11), axis=0)
    drawn = np.column_stack(
        [deciles[rng.integers(0, 11, GOLDEN_ROWS), j] for j in range(x.shape[1])]
    )
    return np.array([[float(f"{v:.2g}") for v in row] for row in drawn], dtype=np.float32)


def _scorecard_meta(card: Scorecard) -> dict[str, Any]:
    """The scorecard without its counts, and with rounded weights: an exact weight and the split's
    totals would give a small count back."""
    bins = [
        {k: v for k, v in row.items() if k not in ("loans", "defaults")}
        | {"woe": round(row["woe"], 2)}
        for row in card.table()
    ]
    return {
        "bins": bins,
        "intercept": card.intercept,
        "information": dict(zip(card.names, card.information, strict=True)),
        "dropped": card.dropped,
    }


def _fit(
    kind: Kind, dataset: Dataset, seed: int, trials: int
) -> tuple[Any, bytes, dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The model, its ONNX graph, its hyperparameters, extra meta and the search log."""
    x, y = dataset.matrix("train")
    names = dataset.spec.names
    if kind == "scorecard":
        can_be_missing = [f.missing_value is not None for f in dataset.spec.features]
        card = fit_scorecard(
            x, y, names, can_be_missing, seed=seed, max_bins=MAX_BINS, min_bin_share=MIN_BIN_SHARE
        )
        params = {
            "max_bins": MAX_BINS,
            "min_bin_share": MIN_BIN_SHARE,
            "min_information_value": MIN_INFORMATION,
            "n_iter": card.n_iter,
            "random_state": seed,
        }
        return card, scorecard_onnx(card), params, {"scorecard": _scorecard_meta(card)}, {}
    found = search(
        x, y, *dataset.matrix("valid"), seed=seed, trials=trials, search_sample=SEARCH_SAMPLE
    )
    params = found.params | {
        "early_stopping": True,
        "n_iter_no_change": 20,
        "random_state": seed,
        "n_iter": int(found.model.n_iter_),
        "search_trials": trials,
        "search_sample": found.search_sample,
    }
    graph = export_onnx(found.model, n_features=len(names), name=MODEL_NAME)
    return found.model, graph, params, {}, {"trials": found.trials, "best": found.params}


def train(
    run_dir: Path,
    kind: Kind,
    *,
    developer: str,
    seed: int,
    trials: int,
    artifacts_dir: Path = Path("artifacts/credit"),
) -> Path:
    """Train, evaluate and export credit_default v<N>; returns the new folder."""
    dataset = build_credit_dataset(run_dir)
    model, onnx_bytes, params, extra, log = _fit(kind, dataset, seed, trials)
    buffer = io.BytesIO()
    joblib.dump(model, buffer)
    sklearn_bytes = buffer.getvalue()
    parity = onnx_max_abs_diff(onnx_bytes, model, dataset.matrix("test")[0])
    if parity > PARITY_TOLERANCE:
        raise ParityError(f"PAR-001 failed: ONNX differs from Python by {parity:.3g}")
    champion = probability_model(
        "champion",
        lambda x: onnx_probability(onnx_bytes, x),
        dataset,
        hold_rate=REFERRAL_RATE,
        block=False,
    )
    if not champion.valid_hold_rate:
        raise ValueError(
            f"the {kind} refers no loans: its top calibrated score covers more than "
            f"{REFERRAL_RATE:.0%} of the calibration years"
        )
    assert champion.calibration is not None
    test = dataset.frame.filter(pl.col("split") == "test")
    evaluation = evaluate(
        test.select("uetr", "day", "amount_cents", "is_fraud"),
        [champion, credit_logistic(dataset, seed), binary_model("rules_only", policy_held(test))],
        seed=seed,
        splits=dataset.splits,
        honesty={},
    )
    del evaluation["honesty"]  # the payments simulator's ground truth has no counterpart here
    evaluation["banner"] = BANNER
    evaluation["bootstrap"]["unit"] = "origination quarter"
    evaluation["split_days"]["note"] = (
        "Days count from 1 January 1999. Splits follow loan origination."
    )
    version = next_version(artifacts_dir)
    golden = _golden_rows(dataset.matrix("train")[0], seed)
    golden_raw = onnx_probability(onnx_bytes, golden)
    table: CalibrationTable = champion.calibration
    meta: dict[str, Any] = {
        "model_name": MODEL_NAME,
        "version": version,
        "domain": "credit",
        "run_id": dataset.run_id,
        **dataset_facts(dataset, kind),
        "hyperparameters": params,
        "calibration": {"thresholds": table.thresholds, "values": table.values},
        "t_hold": champion.t_hold,
        "t_block": None,
        "achieved_referral_rate": champion.valid_hold_rate,
        "reason_reference": {"note": "batch only: no reason codes"},
        "onnx_opset": TARGET_OPSET,
        "onnx_parity_max_abs_diff": parity,
        "library_versions": {"python": platform.python_version()}
        | {name: package_version(name) for name in LIBRARIES},
        "onnx_sha256": hashlib.sha256(onnx_bytes).hexdigest(),
        "sklearn_sha256": hashlib.sha256(sklearn_bytes).hexdigest(),
        "dataset_sha256": dataset.sha256,
        "git_commit": git_commit(),
        "developer": developer,
        "created_at_wall": datetime.now(UTC).isoformat(timespec="seconds"),
        "golden_vectors": [
            {
                "uetr": f"generated-{i:03d}",
                "features": [float(v) for v in golden[i]],
                "raw": float(golden_raw[i]),
                "calibrated": float(c),
            }
            for i, c in enumerate(calibrate(golden_raw, table))
        ],
    } | extra
    if missing := missing_meta_fields(meta):
        raise AssertionError(f"DOC-001: model_meta.json lacks {missing}")
    evaluation["run"] = {
        name: meta[name]
        for name in (
            "model_name", "version", "kind", "role", "run_id", "data_release", "test_block_count",
            "dataset_sha256", "onnx_parity_max_abs_diff",
        )
    }  # fmt: skip
    return write_version(
        artifacts_dir,
        version,
        onnx_bytes=onnx_bytes,
        sklearn_bytes=sklearn_bytes,
        bodies={
            "model_meta.json": meta,
            "eval.json": evaluation,
            "search.json": {"seed": seed} | log,
        },
        render=lambda folder: render_eval(evaluation, folder, TEMPLATE),
    )
