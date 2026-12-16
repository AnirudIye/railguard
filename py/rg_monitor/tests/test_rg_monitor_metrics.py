from typing import Any

import numpy as np
import polars as pl

from rg_common.drift import bin_edges, shares
from rg_monitor.breaches import breaches
from rg_monitor.metrics import (
    day_metrics,
    early_recall_days,
    labels_known_by,
    select_window,
)

NAMES = ["a", "b"]
RNG = np.random.default_rng(0)
VAL = RNG.normal(size=2000)
EDGES = bin_edges(VAL, 10)
REF = {
    "bins": 10,
    "floor": 1e-4,
    "score": {"edges": EDGES.tolist(), "expected": shares(VAL, EDGES).tolist()},
    "features": {
        n: {"edges": EDGES.tolist(), "expected": shares(VAL, EDGES).tolist()} for n in NAMES
    },
    "test_recall_at_t_hold": 0.8,
}
EMPTY = pl.DataFrame(
    schema={
        "uetr": pl.String,
        "sim_day": pl.Int64,
        "decision": pl.String,
        "score": pl.Float64,
        "features": pl.List(pl.Float64),
    }
)
NO_LABELS = pl.DataFrame(
    schema={"uetr": pl.String, "is_fraud": pl.Boolean, "label_sim_day": pl.Int64}
)


def frame(
    decisions: list[str],
    scores: Any = None,
    feats: Any = None,
    day: int = 20,
    prefix: str = "u",
) -> pl.DataFrame:
    n = len(decisions)
    scores = VAL[:n] if scores is None else scores
    feats = [[float(x), float(x)] for x in VAL[:n]] if feats is None else feats
    return pl.DataFrame(
        {
            "uetr": [f"{prefix}{i}" for i in range(n)],
            "sim_day": [day] * n,
            "decision": decisions,
            "score": list(scores),
            "features": feats,
        },
        schema=EMPTY.schema,
    )


def labels(rows: list[tuple[str, bool, int]]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=NO_LABELS.schema, orient="row")


def run(
    dec: pl.DataFrame,
    window: pl.DataFrame = EMPTY,
    matured: pl.DataFrame = EMPTY,
    lab: pl.DataFrame = NO_LABELS,
    dlq: int = 0,
) -> dict[str, Any]:
    return day_metrics(dec, window, matured, lab, dlq, 0, REF, 0.5, NAMES)


def test_psi_zero_on_reference_shares() -> None:
    m = run(frame(["ALLOW"] * 2000))
    assert m["score_psi"] < 1e-9
    assert all(v < 1e-9 for v in m["csi"].values())
    assert m["volume"] == 2000


def test_no_decisions_all_na() -> None:
    m = run(EMPTY, dlq=0)
    assert m["volume"] == 0
    for k in ["score_psi", "hold_rate", "early_recall", "matured_recall", "matured_precision"]:
        assert m[k] is None and k in m["na"]
    assert m["dlq_rate"] is None and "dlq_rate" in m["na"]


def test_rules_only_day_has_na_psi_but_csi() -> None:
    m = run(frame(["ALLOW"] * 100, scores=[None] * 100))
    assert m["score_psi"] is None and "score_psi" in m["na"]
    assert set(m["csi"]) == set(NAMES)


def test_hold_rate_and_dlq_rate() -> None:
    m = run(frame(["HOLD", "BLOCK", "ALLOW", "ALLOW"]), dlq=1)
    assert m["hold_rate"] == 0.5
    assert m["dlq_rate"] == 1 / 5


def test_early_recall_and_matured() -> None:
    win = frame(["HOLD", "ALLOW", "ALLOW", "BLOCK"], prefix="w")
    lab = labels([("w0", True, 5), ("w1", True, 6), ("w2", False, 6)])
    mat = frame(["HOLD", "HOLD", "ALLOW"], prefix="m")
    mlab = labels([("m0", True, 3), ("m2", True, 4)])
    m = run(frame(["ALLOW"]), win, mat, lab.vstack(mlab))
    assert m["early_recall"] == 0.5 and m["early_recall_labels"] == 2
    assert m["matured_recall"] == 0.5
    assert m["matured_precision"] == 0.5


def test_empty_label_window_is_na() -> None:
    win = frame(["HOLD", "ALLOW"], prefix="w")
    m = run(frame(["ALLOW"]), win)
    assert m["early_recall"] is None and "early_recall" in m["na"]
    assert m["early_recall_labels"] == 0
    assert m["matured_precision"] is None and "matured_precision" in m["na"]


def test_early_recall_window_and_drop() -> None:
    d = 30
    assert early_recall_days(d) == (17, 23)
    allf = pl.concat(
        [
            frame(["HOLD"], day=day, prefix=f"p{day}_")
            for day in (16, 17, 20, 23, 24)  # 24 is d-6: too recent
        ]
    )
    win = select_window(allf, d)
    assert sorted(win["sim_day"].to_list()) == [17, 20, 23]
    lab = labels(
        [("p17_0", True, 25), ("p20_0", True, 30), ("p23_0", True, 31), ("p24_0", True, 25)]
    )
    known = labels_known_by(lab, d)
    assert sorted(known["uetr"].to_list()) == ["p17_0", "p20_0", "p24_0"]  # 30 known, 31 not
    m = run(frame(["ALLOW"]), win, EMPTY, known)
    assert (
        m["early_recall"] == 1.0 and m["early_recall_labels"] == 2
    )  # d-6 payment p24_0 is labelled but out of the window
    # 0.5 against a test recall of 0.8 is a 37.5% drop: HIGH
    b, _ = breaches({"early_recall": 0.5}, None, REF)
    assert [(x.metric, x.severity.value) for x in b] == [("early_recall", "HIGH")]


def test_a_v2_reference_bins_raw_ages_as_capped() -> None:
    """ADR-014: the monitor needn't cap logged ages for a features.v2 version. Its reference's
    edges all sit below the reference's maximum, 14, so a raw age past 14 shares 14's open top bin.
    A v1 champion's logged ages therefore give a v2 shadow the same CSI as capped ones would."""
    rng = np.random.default_rng(3)
    raw = rng.uniform(0.0, 120.0, size=5000)
    reference = np.minimum(rng.uniform(0.0, 120.0, size=5000), 14.0)
    edges = bin_edges(reference, 10)
    assert edges.max() < 14.0
    assert np.array_equal(shares(raw, edges), shares(np.minimum(raw, 14.0), edges))
