"""ROB, EXPL, PAR, OPS, FAIR and DOC (spec 9.5, 10.6; M5 plan D5, D9), the scorer.jar wrapper and
its Python fake."""

import json
import shlex
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import polars as pl
import pytest
from sklearn.tree import DecisionTreeClassifier

from rg_common.features import load_feature_spec
from rg_common.inventory import TestStatus
from rg_train.dataset import Dataset
from rg_train.export import META_FIELDS, export_onnx, onnx_probability
from rg_wb import scorer_jar
from rg_wb.evidence import Artifacts, Evidence
from rg_wb.suite import CATALOGUE_ORDER, TESTS, load_thresholds, rob, run_suite
from rg_wb.suite.doc import doc_001
from rg_wb.suite.expl import agreement, overlap
from rg_wb.suite.rob import rob_001, rob_002

FAKE = Path(__file__).with_name("fake_scorer.py")
FAKE_CMD = f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE))}"
NAMES = load_feature_spec().names


def toy_evidence(
    feature: int, values: list[float], *, threshold: float = 1.0, decreasing: bool = False
) -> Evidence:
    """Every row a test row, every feature 0 except `feature`, which takes `values`. The model is a
    depth-1 tree exported to ONNX: raw 1 (held) when the feature is above threshold, or below it
    when decreasing, else raw 0. The calibration is the identity and t_hold 0.5."""
    fit = np.zeros((2, 25), dtype=np.float32)
    fit[:, feature] = [threshold - 1, threshold + 1]  # the tree splits at the midpoint
    model = DecisionTreeClassifier(max_depth=1).fit(fit, [1, 0] if decreasing else [0, 1])
    x = np.zeros((len(values), 25))
    x[:, feature] = values
    frame = pl.DataFrame(x, schema=NAMES).with_columns(split=pl.lit("test"), is_fraud=False)
    none: Any = None
    dataset = Dataset(frame, "toy", 0, 0, none, "")
    onnx = export_onnx(model)
    raw = onnx_probability(onnx, dataset.matrix("test")[0])
    meta = {"calibration": {"thresholds": [0.0, 1.0], "values": [0.0, 1.0]}, "t_hold": 0.5}
    return Evidence(
        artifacts=Artifacts(onnx, model, meta, {}),
        dataset=dataset,
        run_dir=none,
        raw={"test": raw},
        calibrated=raw,
        held=raw >= 0.5,
        baselines={},
        recomputed={},
        mismatches=[],
        dataset_sha256="",
        dataset_matches=True,
        scorer_cmd=FAKE_CMD,
        tolerance=1e-6,
    )


def test_rob_001_counts_flips_over_held_rows() -> None:
    # Held before: 1.05, 1.15, 2.0, 3.0. Times 0.9 drops 1.05; times 1.1 adds 0.92 and 0.95.
    ev = toy_evidence(0, [0.5, 0.92, 0.95, 1.05, 1.15, 2.0, 3.0])
    out = rob_001(ev, load_thresholds())
    assert out.details["flip_share"]["amount_log"] == pytest.approx(2 / 4)
    assert out.value == pytest.approx(0.5)
    assert set(out.details["flip_share"]) == set(NAMES)
    assert all(v == 0 for k, v in out.details["flip_share"].items() if k != "amount_log")
    assert out.status is TestStatus.WARN


def test_rob_001_leaves_sentinels_alone() -> None:
    # dbt_amount_ratio_median's sentinel is -1; the model holds below -0.95. Times 0.9 would move
    # -1 to -0.9 and release all three, so a perturbed sentinel would flip 3 of 3.
    ev = toy_evidence(9, [-1.0, -1.0, -1.0, 2.0, 3.0], threshold=-0.95, decreasing=True)
    out = rob_001(ev, load_thresholds())
    assert int(ev.held.sum()) == 3
    assert out.details["flip_share"]["dbt_amount_ratio_median"] == 0
    assert out.status is TestStatus.PASS and out.value == 0


def test_rob_001_flips_the_five_0_1_features_and_scales_the_rest() -> None:
    # A 1 is held. Scaling it by 0.9 or 1.1 keeps it above 0.5; flipping changes all 4 rows.
    shares = {
        name: rob_001(
            toy_evidence(i, [0.0, 0.0, 0.0, 1.0], threshold=0.5), load_thresholds()
        ).details["flip_share"][name]
        for i, name in enumerate(NAMES)
    }
    flipped = {name for name, share in shares.items() if share == 4}
    assert flipped == {
        "is_round_amount", "is_night", "cross_institution", "remit_keyword", "dbt_new_payee",
    }  # fmt: skip
    assert all(shares[name] == 0 for name in set(NAMES) - flipped)


def test_rob_001_is_na_when_nothing_is_held() -> None:
    out = rob_001(toy_evidence(0, [0.1, 0.2]), load_thresholds())
    assert out.status is TestStatus.NA and out.value is None


def test_rob_002_detects_a_reversed_direction() -> None:
    values = np.linspace(0.0, 2.0, 50).tolist()
    out = rob_002(toy_evidence(0, values, decreasing=True), load_thresholds())
    assert out.status is TestStatus.WARN and out.details["mismatches"] == ["amount_log"]
    assert out.value == 1
    pd = out.details["partial_dependence"]["amount_log"]
    assert len(pd["grid"]) == 9 and pd["mean_raw"][0] == 1.0 and pd["mean_raw"][-1] == 0.0
    # direction none, and constant features with a one-point grid, are listed, not checked
    assert out.details["skipped"]["hour_local"] == "direction none"
    assert out.details["skipped"]["is_night"] == "fewer than 2 grid points"
    assert set(out.details["skipped"]) | set(out.details["partial_dependence"]) == set(NAMES)

    same_way = rob_002(toy_evidence(0, values), load_thresholds())
    assert same_way.status is TestStatus.PASS and same_way.details["mismatches"] == []


def test_rob_002_is_na_when_no_feature_can_be_checked() -> None:
    out = rob_002(toy_evidence(0, [1.0, 1.0]), load_thresholds())
    assert out.status is TestStatus.NA


def test_rob_002_never_passes_a_nan_curve(monkeypatch: pytest.MonkeyPatch) -> None:
    ev = toy_evidence(0, np.linspace(0.0, 2.0, 50).tolist())
    monkeypatch.setattr(rob, "onnx_probability", lambda _, x: np.full(len(x), np.nan))
    out = rob_002(ev, load_thresholds())
    assert out.status is TestStatus.WARN and "amount_log" in out.details["mismatches"]


def test_expl_001_fails_when_no_feature_matters(small_evidence: Evidence) -> None:
    flat = SimpleNamespace(shap_values=lambda x: np.zeros_like(x))
    ev = replace(small_evidence, artifacts=replace(small_evidence.artifacts, model=flat))
    out = TESTS["EXPL-001"].run(ev, load_thresholds())
    assert out.status is TestStatus.FAIL and out.details["reason"] == "no SHAP importance"


def test_ops_001_warns_above_its_limit(small_evidence: Evidence) -> None:
    strict = load_thresholds() | {"OPS-001": {"vectors": 200, "warn_p99_ms": 0.0}}
    out = TESTS["OPS-001"].run(small_evidence, strict)
    assert out.status is TestStatus.WARN and out.value is not None and out.value > 0


def test_expl_002_agreement_formula() -> None:
    assert (
        agreement(
            [["NEW_PAYEE", "YOUNG_ACCOUNT"], []], [["NEW_PAYEE", "AMOUNT_HIGH"], ["AMOUNT_HIGH"]]
        )
        == 0.25
    )
    assert agreement([["AMOUNT_HIGH"]], [["AMOUNT_HIGH", "NEW_PAYEE", "NIGHT_TIME"]]) == 1.0


def test_expl_002_overlap_counts_the_codes_left_out() -> None:
    assert overlap(
        [["AMOUNT_HIGH"], [], []], [["AMOUNT_HIGH", "NEW_PAYEE"], ["NEW_PAYEE"], []]
    ) == (pytest.approx(0.5 / 3))


def test_expl_002_refuses_scores_for_other_payments(
    small_evidence: Evidence, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = scorer_jar.parity

    def swapped(*args: Any, **kwargs: Any) -> Any:
        lines, summary = real(*args, **kwargs)
        return [lines[1], lines[0], *lines[2:]], summary

    monkeypatch.setattr(scorer_jar, "parity", swapped)
    with pytest.raises(scorer_jar.ScorerJarError, match="other payments"):
        TESTS["EXPL-002"].run(small_evidence, load_thresholds())


def test_catalogue_is_complete() -> None:
    assert sorted(TESTS) == sorted(CATALOGUE_ORDER)
    assert CATALOGUE_ORDER == [
        "DATA-001", "DATA-002", "DATA-003", "DATA-004", "DATA-005",
        "PERF-001", "PERF-002", "PERF-003", "PERF-004", "CAL-001", "CAL-002",
        "STAB-001", "STAB-002", "ROB-001", "ROB-002", "EXPL-001", "EXPL-002",
        "PAR-001", "PAR-002", "OPS-001", "FAIR-001", "DOC-001",
    ]  # fmt: skip


def test_model_tests_on_the_small_model(small_evidence: Evidence) -> None:
    out = run_suite(small_evidence, 1, load_thresholds())
    assert out["PAR-001"].status is TestStatus.PASS
    assert out["PAR-001"].value is not None and out["PAR-001"].value <= 1e-5
    assert out["PAR-002"].status is TestStatus.PASS
    assert out["PAR-002"].value is not None and out["PAR-002"].value <= 1e-5
    assert out["EXPL-001"].status is TestStatus.PASS
    importance = out["EXPL-001"].details["importance"]
    assert set(importance) == set(NAMES)
    assert out["EXPL-001"].value == pytest.approx(
        max(importance.values()) / sum(importance.values())
    )
    expl_002 = out["EXPL-002"]
    assert expl_002.value is not None and 0.0 <= expl_002.value <= 1.0
    assert expl_002.details["payments"] == min(2000, int(small_evidence.held.sum()))
    assert expl_002.status is (TestStatus.WARN if expl_002.value < 0.6 else TestStatus.PASS)
    assert 0.0 < expl_002.details["overlap"] <= expl_002.value
    assert 0.0 < expl_002.details["commonest_code_agreement"] <= 1.0
    assert set(out["ROB-001"].details["flip_share"]) == set(NAMES)
    assert out["ROB-002"].status in (TestStatus.PASS, TestStatus.WARN)
    assert out["OPS-001"].value is not None and out["OPS-001"].value > 0
    assert out["FAIR-001"].status is TestStatus.NA
    assert "no protected attributes" in out["FAIR-001"].details["reason"]
    assert out["DOC-001"].status is TestStatus.PASS


def full_meta() -> dict[str, Any]:
    return {name: "set" for name in META_FIELDS}


@pytest.mark.parametrize("empty", [None, "", [], {}, float("nan")])
def test_doc_001_counts_empty_values(empty: Any) -> None:
    out = doc_001({**full_meta(), "git_commit": empty})
    assert out.status is TestStatus.FAIL and out.details["missing"] == ["git_commit"]


def test_doc_001_passes_zero_and_false_and_fails_an_absent_field() -> None:
    assert doc_001({**full_meta(), "t_block": 0.0, "version": False}).status is TestStatus.PASS
    meta = full_meta()
    del meta["sklearn_sha256"]
    assert doc_001(meta).details["missing"] == ["sklearn_sha256"]


def test_doc_001_t_block_null_means_never_block() -> None:  # Ruling R14
    assert doc_001({**full_meta(), "t_block": None}).status is TestStatus.PASS
    assert doc_001({**full_meta(), "t_block": float("nan")}).details["missing"] == ["t_block"]
    meta = full_meta()
    del meta["t_block"]
    assert doc_001(meta).details["missing"] == ["t_block"]


def test_scorer_jar_error_is_raised_on_a_crash(tmp_path: Path) -> None:
    exits_2 = f"{shlex.quote(sys.executable)} -c 'import sys; sys.exit(2)'"
    model, meta = tmp_path / "model.onnx", tmp_path / "model_meta.json"
    with pytest.raises(scorer_jar.ScorerJarError):
        scorer_jar.parity(exits_2, model, meta, golden=True)
    with pytest.raises(scorer_jar.ScorerJarError):
        scorer_jar.bench(exits_2, model, meta, 10)
    # exit 1 without a summary is a model that can't load, not a parity failure
    with pytest.raises(scorer_jar.ScorerJarError, match="needs model.onnx and model_meta.json"):
        scorer_jar.parity(FAKE_CMD, model, meta, golden=True)


def prints(stdout: str, stderr: str = "") -> str:
    code = f"import sys; print({stdout!r}); print({stderr!r}, file=sys.stderr)"
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


SUMMARY = '{"rows": 1, "failures": 0, "max_raw_diff": 0.0}'


@pytest.mark.parametrize(
    ("line", "summary"),
    [("not json", SUMMARY), ("[1]", SUMMARY), ('{"uetr": "a"}', SUMMARY),
     ('{"uetr": "a", "reasons": []}', '{"rows": 1}')],
)  # fmt: skip
def test_scorer_output_that_makes_no_sense_is_a_scorer_jar_error(
    tmp_path: Path, line: str, summary: str
) -> None:
    with pytest.raises(scorer_jar.ScorerJarError, match="printed something unexpected"):
        scorer_jar.parity(prints(line, summary), tmp_path / "m", tmp_path / "j", golden=True)


def test_a_bench_without_a_p99_is_a_scorer_jar_error(tmp_path: Path) -> None:
    with pytest.raises(scorer_jar.ScorerJarError, match="printed something unexpected"):
        scorer_jar.bench(prints('{"p50_ms": 1.0}'), tmp_path / "m", tmp_path / "j", 10)


def test_a_scorer_that_hangs_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scorer_jar, "TIMEOUT_S", 0.5)
    hangs = f"{shlex.quote(sys.executable)} -c 'import time; time.sleep(60)'"
    with pytest.raises(scorer_jar.ScorerJarError, match="still running after 0.5 s"):
        scorer_jar.bench(hangs, tmp_path / "m", tmp_path / "j", 10)


def test_scorer_jar_returns_the_data_of_a_parity_failure(
    small_artifacts: Path, tmp_path: Path
) -> None:
    golden = json.loads((small_artifacts / "model_meta.json").read_text())["golden_vectors"]
    fixture = tmp_path / "fixture.jsonl"
    rows = [golden[0] | {"raw": golden[0]["raw"] + 0.01}, golden[1]]
    fixture.write_text("".join(json.dumps(r) + "\n" for r in rows))
    lines, summary = scorer_jar.parity(
        FAKE_CMD,
        small_artifacts / "model.onnx",
        small_artifacts / "model_meta.json",
        fixture=fixture,
    )
    assert summary["rows"] == 2 and summary["failures"] == 1
    assert summary["max_raw_diff"] == pytest.approx(0.01, abs=1e-5)
    assert [line["uetr"] for line in lines] == [golden[0]["uetr"], golden[1]["uetr"]]
    assert set(lines[0]) == {"uetr", "raw", "calibrated", "model_outcome", "reasons"}


@pytest.mark.parametrize(("field", "value"), [("raw", 0.01), ("calibrated", 0.0)])
def test_par_002_fails_on_a_golden_mismatch(
    small_evidence: Evidence, field: str, value: float
) -> None:  # Rulings R13, R15: the verdict a normal load would reach, with the numbers
    meta = json.loads(json.dumps(small_evidence.artifacts.meta))
    meta["golden_vectors"][0][field] += 0.01
    ev = replace(small_evidence, artifacts=replace(small_evidence.artifacts, meta=meta))
    out = TESTS["PAR-002"].run(ev, load_thresholds())
    assert out.status is TestStatus.FAIL and out.details["failures"] == 1
    assert out.value == pytest.approx(value, abs=1e-6)  # max_raw_diff, whichever field is off
    assert out.details[f"max_{field}_diff"] == pytest.approx(0.01, abs=1e-6)
    # bench keeps the golden smoke test, like the jar: the same model doesn't load there
    with (
        scorer_jar.model_files(ev.artifacts.onnx, meta) as (onnx, meta_file),
        pytest.raises(scorer_jar.ScorerJarError, match="golden vectors disagree"),
    ):
        scorer_jar.bench(ev.scorer_cmd, onnx, meta_file, 10)


def test_scorer_jar_bench_reads_the_latency_summary(small_artifacts: Path) -> None:
    out = scorer_jar.bench(
        FAKE_CMD, small_artifacts / "model.onnx", small_artifacts / "model_meta.json", 200
    )
    assert out["vectors"] == 200 and 0 < out["p50_ms"] <= out["p99_ms"] <= out["max_ms"]
