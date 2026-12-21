"""A weight-of-evidence scorecard, its exact SHAP values and its ONNX graph.

Each feature is cut into bins, each bin gets the log ratio of its share of good loans to its share
of defaults, and a logistic regression weighs the features. A loan's logit is the intercept plus
one contribution per feature, so the model is a lookup table that anyone can check by hand.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
import onnx
from onnx import TensorProto, helper, numpy_helper
from sklearn.linear_model import LogisticRegression

from rg_train.export import TARGET_OPSET

MIN_INFORMATION = 0.02  # a feature with a lower training information value is dropped
Floats = npt.NDArray[np.float64]
Matrix = npt.NDArray[np.float32]


@dataclass(frozen=True)
class Scorecard:
    names: list[str]
    can_be_missing: list[bool]
    # Per feature, ascending float32 cuts; a value's bin is how many cuts it reaches. A feature
    # that can be missing has 0 as its first cut, so bin 0 is the missing marker (-1).
    edges: list[Matrix]
    loans: list[npt.NDArray[np.int64]]
    defaults: list[npt.NDArray[np.int64]]
    woe: list[Floats]
    information: list[float]
    dropped: list[str]
    coefficients: Floats  # 0 for a dropped feature
    intercept: float
    mean_contributions: Floats  # over the training loans
    n_iter: int

    @property
    def mean_logit(self) -> float:
        return float(self.intercept + self.mean_contributions.sum())

    def _contributions(self, x: Matrix) -> Floats:
        return np.column_stack(
            [
                self.woe[j][_bins(x[:, j], cuts)] * self.coefficients[j]
                for j, cuts in enumerate(self.edges)
            ]
        )

    def predict_proba(self, x: npt.ArrayLike) -> Floats:
        logit = self.intercept + self._contributions(np.asarray(x, dtype=np.float32)).sum(axis=1)
        p = 1 / (1 + np.exp(-logit))
        return np.column_stack([1 - p, p])

    def shap_values(self, x: npt.ArrayLike) -> Floats:
        """Exact for an additive model with independent features: each contribution minus its
        training mean, in log-odds of default."""
        return self._contributions(np.asarray(x, dtype=np.float32)) - self.mean_contributions

    def table(self) -> list[dict[str, Any]]:
        """The scorecard, one row per bin."""
        rows = []
        for j, name in enumerate(self.names):
            cuts = self.edges[j].tolist()
            for b, woe in enumerate(self.woe[j].tolist()):
                rows.append(
                    {
                        "feature": name,
                        "missing": self.can_be_missing[j] and b == 0,
                        "low": cuts[b - 1] if b else None,
                        "high": cuts[b] if b < len(cuts) else None,
                        "loans": int(self.loans[j][b]),
                        "defaults": int(self.defaults[j][b]),
                        "woe": woe,
                        "coefficient": float(self.coefficients[j]),
                    }
                )
        return rows


def _bins(values: Matrix, cuts: Matrix) -> npt.NDArray[np.int64]:
    """Both sides float32, as in the ONNX graph, so a loan on a cut lands in the same bin."""
    return np.searchsorted(cuts, values, side="right").astype(np.int64)


def _cuts(values: Matrix, max_bins: int, min_loans: float) -> Matrix:
    """Quantile cuts, or every value of a feature that has few, without bins under min_loans."""
    found = np.unique(values)
    if found.size > max_bins:
        steps = np.arange(1, max_bins) / max_bins
        found = np.r_[found[0], np.unique(np.quantile(values, steps, method="higher"))]
    cuts = [c for c in np.unique(found)[1:]]
    kept: list[np.float32] = []
    below = 0
    for cut in cuts:
        under = int((values < cut).sum())
        if under - below >= min_loans:
            kept.append(cut)
            below = under
    while kept and int((values >= kept[-1]).sum()) < min_loans:
        kept.pop()
    return np.array(kept, dtype=np.float32)


def fit_scorecard(
    x: Matrix,
    y: npt.NDArray[np.int64],
    names: list[str],
    can_be_missing: list[bool],
    *,
    seed: int,
    max_bins: int = 8,
    min_bin_share: float = 0.02,
) -> Scorecard:
    goods, bads = int((y == 0).sum()), int((y == 1).sum())
    if not goods or not bads:
        raise ValueError("a scorecard needs both defaults and good loans to train on")
    edges, loans, defaults, woes, information = [], [], [], [], []
    columns = np.empty(x.shape, dtype=np.float64)
    for j in range(x.shape[1]):
        values = x[:, j]
        present = values[values >= 0] if can_be_missing[j] else values
        cuts = _cuts(present, max_bins, min_bin_share * len(y)) if present.size else present
        if can_be_missing[j]:
            cuts = np.r_[np.float32(0), cuts].astype(np.float32)
        which = _bins(values, cuts)
        n = np.bincount(which, minlength=len(cuts) + 1)
        bad = np.bincount(which, weights=y, minlength=len(cuts) + 1).astype(np.int64)
        # Half a default and its share of good loans, so an empty bin is neutral, not risky.
        good_share = (n - bad + 0.5 * goods / bads) / goods
        bad_share = (bad + 0.5) / bads
        woe = np.log(good_share / bad_share)
        edges.append(cuts)
        loans.append(n)
        defaults.append(bad)
        woes.append(woe)
        information.append(float(((n - bad) / goods - bad / bads) @ woe))
        columns[:, j] = woe[which]
    keep = [j for j, value in enumerate(information) if value >= MIN_INFORMATION]
    if not keep:
        raise ValueError("no feature separates defaults from good loans")
    fit = LogisticRegression(C=np.inf, max_iter=1_000, random_state=seed).fit(columns[:, keep], y)
    coefficients = np.zeros(x.shape[1])
    coefficients[keep] = fit.coef_[0]
    return Scorecard(
        names=list(names),
        can_be_missing=list(can_be_missing),
        edges=edges,
        loans=loans,
        defaults=defaults,
        woe=woes,
        information=information,
        dropped=[names[j] for j in range(len(names)) if j not in keep],
        coefficients=coefficients,
        intercept=float(fit.intercept_[0]),
        mean_contributions=columns.mean(axis=0) * coefficients,
        n_iter=int(fit.n_iter_[0]),
    )


def scorecard_onnx(card: Scorecard) -> bytes:
    """The same lookup as an ONNX graph: input `features` float32 [None, n], outputs `label` and
    `probabilities`, the shape skl2onnx gives a classifier. Sums are float64 until the last step."""
    n, width = len(card.names), max(len(c) for c in card.edges)
    cuts = np.full((1, n, max(width, 1)), np.inf, dtype=np.float32)
    points = np.zeros((n, width + 1), dtype=np.float64)
    for j, own in enumerate(card.edges):
        cuts[0, j, : len(own)] = own
        points[j, : len(own) + 1] = card.woe[j] * card.coefficients[j]
    constants: dict[str, npt.NDArray[Any]] = {
        "cuts": cuts,
        "points": points.ravel(),
        "offsets": np.arange(n, dtype=np.int64) * (width + 1),
        "intercept": np.array([card.intercept]),
        "one": np.array([1.0]),
        "half": np.array([0.5]),
        "last": np.array([2], dtype=np.int64),
        "across": np.array([1], dtype=np.int64),
    }
    nodes = [
        helper.make_node("Unsqueeze", ["features", "last"], ["wide"]),
        helper.make_node("GreaterOrEqual", ["wide", "cuts"], ["reached"]),
        helper.make_node("Cast", ["reached"], ["counted"], to=TensorProto.INT64),
        helper.make_node("ReduceSum", ["counted", "last"], ["bin"], keepdims=0),
        helper.make_node("Add", ["bin", "offsets"], ["cell"]),
        helper.make_node("Gather", ["points", "cell"], ["contributions"], axis=0),
        helper.make_node("ReduceSum", ["contributions", "across"], ["total"], keepdims=1),
        helper.make_node("Add", ["total", "intercept"], ["logit"]),
        helper.make_node("Sigmoid", ["logit"], ["bad"]),
        helper.make_node("Sub", ["one", "bad"], ["good"]),
        helper.make_node("Concat", ["good", "bad"], ["both"], axis=1),
        helper.make_node("Cast", ["both"], ["probabilities"], to=TensorProto.FLOAT),
        helper.make_node("GreaterOrEqual", ["bad", "half"], ["flagged"]),
        helper.make_node("Cast", ["flagged"], ["flags"], to=TensorProto.INT64),
        helper.make_node("Squeeze", ["flags", "across"], ["label"]),
    ]
    graph = helper.make_graph(
        nodes,
        "credit_default",
        [helper.make_tensor_value_info("features", TensorProto.FLOAT, [None, n])],
        [
            helper.make_tensor_value_info("label", TensorProto.INT64, [None]),
            helper.make_tensor_value_info("probabilities", TensorProto.FLOAT, [None, 2]),
        ],
        [numpy_helper.from_array(value, name) for name, value in constants.items()],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", TARGET_OPSET)])
    model.ir_version = 10  # what skl2onnx writes at this opset; onnxruntime reads it
    onnx.checker.check_model(model, full_check=True)
    return bytes(model.SerializeToString())
