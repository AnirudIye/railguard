"""ONNX export with PAR-001, golden vectors, the reason reference, model_meta.json and
rg-train run (spec 8.8, 9.5, 10.6 PAR-001 and DOC-001; M3 plan D6, D7)."""

import hashlib
import json
from pathlib import Path
from typing import get_args

import numpy as np
import onnxruntime as ort
import polars as pl
import pytest
from sklearn.ensemble import HistGradientBoostingClassifier
from typer.testing import CliRunner

from rg_common.contracts import CONTRACTS_DIR
from rg_common.features import load_feature_spec, load_reason_codes
from rg_common.models import ReasonCode
from rg_train import run as run_module
from rg_train.calibration import CalibrationTable, calibrate, fit_calibration, hold_threshold
from rg_train.cli import app
from rg_train.codes import swap_contributions, top_codes
from rg_train.dataset import Dataset, build_dataset
from rg_train.export import (
    export_onnx,
    golden_vectors,
    missing_meta_fields,
    onnx_max_abs_diff,
    onnx_probability,
    score_fixture,
)
from rg_train.reasons import reason_reference

REASONS = {
    "amount_log": "AMOUNT_HIGH",
    "is_round_amount": "ROUND_AMOUNT",
    "is_night": "NIGHT_TIME",
    "remit_keyword": "REMITTANCE_KEYWORD",
    "dbt_out_count_1h": "BURST_OUTGOING",
    "dbt_out_count_24h": "BURST_OUTGOING",
    "dbt_out_sum_log_24h": "BURST_OUTGOING",
    "dbt_secs_since_last_out": "BURST_OUTGOING",
    "dbt_amount_ratio_median": "AMOUNT_VS_HISTORY",
    "dbt_new_payee": "NEW_PAYEE",
    "pair_count_90d": "NEW_PAYEE",
    "dbt_new_payees_24h": "MANY_NEW_PAYEES",
    "dbt_distinct_payees_24h": "MANY_NEW_PAYEES",
    "dbt_age_days": "YOUNG_ACCOUNT",
    "dbt_in_sum_log_1h": "FAST_FORWARDING",
    "dbt_secs_since_last_in": "FAST_FORWARDING",
    "dbt_in_out_ratio_24h": "FAST_FORWARDING",
    "cdt_out_count_1h": "FAST_FORWARDING",
    "cdt_in_count_1h": "PAYEE_FAN_IN",
    "cdt_in_count_24h": "PAYEE_FAN_IN",
    "cdt_distinct_senders_24h": "PAYEE_FAN_IN",
    "cdt_age_days": "YOUNG_PAYEE",
}  # D6's table; hour_local, cross_institution and pair_secs_since_last have no code


def test_reason_codes_are_in_the_decision_enum() -> None:
    schema = json.loads((CONTRACTS_DIR / "schemas" / "decision.v1.schema.json").read_text())
    allowed = set(schema["properties"]["reasons"]["items"]["enum"])
    spec = load_feature_spec()
    assert {f.name: f.reason_code for f in spec.features if f.reason_code} == REASONS
    assert set(REASONS.values()) <= allowed
    assert all(f.reason_code is None for f in spec.features if f.expected_direction == "none")


def fitted(seed: int = 0) -> tuple[HistGradientBoostingClassifier, np.ndarray]:
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(4_000, 25)).astype(np.float32)
    x[:, 9] = np.where(rng.random(4_000) < 0.3, -1.0, np.abs(x[:, 9]))  # a -1 sentinel feature
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(size=4_000) > 2.0).astype(np.int64)
    return HistGradientBoostingClassifier(max_iter=40, random_state=0).fit(x, y), x


def test_onnx_parity_on_float32() -> None:
    model, x = fitted()
    assert onnx_max_abs_diff(export_onnx(model), model, x) <= 1e-5


def test_golden_vectors_round_trip_exactly() -> None:
    model, x = fitted(1)
    raw = model.predict_proba(x)[:, 1]
    uetrs = [f"00000000-0000-4000-8000-{i:012d}" for i in range(len(x))]
    vectors = golden_vectors(uetrs, x, raw, raw * 0.5, seed=3)
    assert len(vectors) == 100 and len({v["uetr"] for v in vectors}) == 100
    top = sorted(raw, reverse=True)[:50]
    assert [v["raw"] for v in vectors[:50]] == [float(r) for r in top]
    back = json.loads(json.dumps(vectors))
    features = np.array([v["features"] for v in back], dtype=np.float32)
    index = [uetrs.index(v["uetr"]) for v in back]
    assert features.tobytes() == x[index].tobytes()  # float32 bit for bit
    session = ort.InferenceSession(export_onnx(model), providers=["CPUExecutionProvider"])
    onnx_raw = session.run(None, {"features": features})[1][:, 1]
    assert np.max(np.abs(onnx_raw - [v["raw"] for v in back])) <= 1e-5
    assert golden_vectors(uetrs, x, raw, raw, seed=3) == golden_vectors(uetrs, x, raw, raw, seed=3)


def test_reason_reference_excludes_sentinels() -> None:
    model, x = fitted(2)
    names = load_feature_spec().names
    y = model.predict(x)
    frame = pl.DataFrame(x.astype(np.float64), schema=names).with_columns(
        is_fraud=pl.Series(y.astype(bool)),
        split=pl.Series(np.where(np.arange(len(x)) % 2 == 0, "train", "valid")),
    )
    data = Dataset(frame, "unit", 85, 30, None, "")  # type: ignore[arg-type]
    reference = reason_reference(model, data, seed=4)
    assert [r["name"] for r in reference] == names
    ratio = next(r for r in reference if r["name"] == "dbt_amount_ratio_median")
    legit = x[(np.arange(len(x)) % 2 == 0) & (y == 0), 9]
    clean = legit[legit != -1.0]
    assert ratio["p01"] == pytest.approx(float(np.percentile(clean, 1)))
    assert ratio["p01"] > 0  # the 30% of -1 rows would have dragged it to -1
    assert ratio["p50"] == pytest.approx(float(np.percentile(clean, 50)))
    assert all(r["importance"] >= 0 for r in reference)
    assert sum(r["importance"] for r in reference) > 0
    spec = {f.name: f for f in load_feature_spec().features}
    for r in reference:
        assert r["reason_code"] == spec[r["name"]].reason_code
        assert r["direction"] == spec[r["name"]].expected_direction


def test_the_reason_table_names_known_features_and_codes() -> None:
    schema = json.loads((CONTRACTS_DIR / "schemas" / "decision.v1.schema.json").read_text())
    allowed = set(schema["properties"]["reasons"]["items"]["enum"])
    assert allowed == set(get_args(ReasonCode))
    table = load_reason_codes()
    assert set(table) < set(load_feature_spec().names)  # the two with no code aren't listed
    for name, rule in table.items():
        assert {rule.above, rule.below, rule.missing} - {None} <= allowed, name
        assert rule.at_least is None or rule.above, name
        assert rule.at_most is None or rule.below, name


@pytest.mark.parametrize(
    ("feature", "code", "last", "past"),
    [
        ("dbt_amount_ratio_median", "AMOUNT_VS_HISTORY", 2, 1.99),  # twice the usual amount
        ("dbt_new_payees_24h", "MANY_NEW_PAYEES", 2, 1),
        ("dbt_secs_since_last_out", "BURST_OUTGOING", 3_600, 3_601),  # the last hour
        ("dbt_age_days", "YOUNG_ACCOUNT", 14, 14.01),
        ("cdt_age_days", "YOUNG_PAYEE", 14, 14.01),
        ("dbt_secs_since_last_in", "FAST_FORWARDING", 86_400, 86_401),  # the last 24 hours
        ("dbt_in_out_ratio_24h", "FAST_FORWARDING", 0.5, 0.49),
        ("pair_count_90d", "NEW_PAYEE", 0, 1),
    ],
)
def test_a_code_goes_no_further_than_its_claim(
    feature: str, code: str, last: float, past: float
) -> None:  # the claims are spec 9.5's; AMOUNT_HIGH's $1,000 is among the cases below
    rule, median = load_reason_codes()[feature], 0 if past < last else 1e9
    assert rule.code(last, median, None) == code
    assert rule.code(past, median, None) is None


SPEC = load_feature_spec()
MEDIANS = {"dbt_new_payee": 0, "is_night": 0, "pair_count_90d": 9, "amount_log": 4,
           "dbt_secs_since_last_in": 5_000, "hour_local": 12, "cdt_in_count_24h": 74,
           "cdt_distinct_senders_24h": 51, "dbt_amount_ratio_median": 1,
           "pair_secs_since_last": 9_000}  # fmt: skip
WEIGHTS = {"dbt_new_payee": 9.0, "is_night": 5.0, "pair_count_90d": -0.7, "amount_log": 0.6,
           "dbt_secs_since_last_in": -0.001, "hour_local": -3.0, "cdt_in_count_24h": -0.02,
           "cdt_distinct_senders_24h": -0.04, "dbt_amount_ratio_median": 1.5,
           "pair_secs_since_last": -0.01}  # fmt: skip


@pytest.mark.parametrize(
    ("values", "codes"),
    [
        ({}, []),  # nothing off its median
        ({"dbt_new_payee": 1, "is_night": 1}, ["NEW_PAYEE", "NIGHT_TIME"]),
        ({"dbt_new_payee": 1, "is_night": 1, "amount_log": 9, "pair_count_90d": 0},
         ["NEW_PAYEE", "NIGHT_TIME"]),  # one code once, and three features, not three codes
        ({"cdt_distinct_senders_24h": 1, "cdt_in_count_24h": 1}, ["QUIET_PAYEE"]),
        ({"hour_local": 3, "is_night": 1, "dbt_new_payee": 1, "amount_log": 9},
         ["NEW_PAYEE", "NIGHT_TIME"]),  # hour_local is first and has no code: not replaced
        ({"amount_log": 1}, []),  # a value that lowers the score is no reason
        ({"amount_log": 5}, []),  # above the median, but not $1,000
        ({"amount_log": np.log1p(1_000)}, ["AMOUNT_HIGH"]),
        ({"amount_log": np.log1p(999.99)}, []),
        ({"pair_count_90d": 5}, []),  # below the median, but not a new payee
        ({"pair_count_90d": 0}, ["NEW_PAYEE"]),
        ({"dbt_amount_ratio_median": 1.5}, []),
        ({"dbt_amount_ratio_median": 2}, ["AMOUNT_VS_HISTORY"]),
        ({"pair_secs_since_last": -1}, ["NEW_PAYEE"]),  # never paid before
        ({"dbt_secs_since_last_in": -1}, []),  # never received: not fast forwarding
        ({"dbt_secs_since_last_in": 60}, ["FAST_FORWARDING"]),
        ({"dbt_out_count_1h": 9}, []),  # the reference has no median for it
    ],
)  # fmt: skip
def test_reason_codes_name_what_raised_the_score(
    values: dict[str, float], codes: list[str]
) -> None:  # ReasonCodesTest.java has the same cases
    weights = np.array([WEIGHTS.get(n, 1.0) for n in SPEC.names])
    reference = [{"name": n, "p50": MEDIANS.get(n)} for n in SPEC.names]
    row = MEDIANS | values
    x = np.array([[row.get(n, 0.0) for n in SPEC.names]], dtype=np.float32)
    raised = swap_contributions(lambda rows: rows @ weights, x, reference)
    assert top_codes(raised[0], x[0], reference, SPEC) == codes


def test_missing_meta_fields() -> None:
    assert "golden_vectors" in missing_meta_fields({})
    assert missing_meta_fields({"model_name": "fraud_gbm"})[0] != "model_name"


FILES = {"model.onnx", "model.joblib", "model_meta.json", "eval.json", "eval.html", "search.json"}


def test_run_end_to_end_on_a_small_world(small_run: Path, tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    v1 = run_module.run(
        small_run, 70, seed=5, trials=2, artifacts_dir=artifacts, developer="anirud.dev"
    )
    assert v1 == artifacts / "v1"
    assert {p.name for p in v1.iterdir()} == FILES
    meta = json.loads((v1 / "model_meta.json").read_text())
    assert missing_meta_fields(meta) == []
    assert meta["model_name"] == "fraud_gbm" and meta["version"] == 1
    assert meta["developer"] == "anirud.dev" and meta["run_id"] == small_run.name
    assert meta["onnx_parity_max_abs_diff"] <= 1e-5
    assert meta["sklearn_sha256"] == hashlib.sha256((v1 / "model.joblib").read_bytes()).hexdigest()
    assert meta["feature_spec_version"] == "v2"
    assert meta["dataset_sha256"] == build_dataset(small_run, 70, feature_spec="v2").sha256
    assert meta["train_days"] == [15, 26] and meta["test_days"] == [34, 40]
    assert meta["feature_names"] == load_feature_spec().names
    evaluation = json.loads((v1 / "eval.json").read_text())
    assert list(evaluation["models"]) == ["champion", "logistic_regression", "rules_only"]
    assert len(json.loads((v1 / "search.json").read_text())["trials"]) == 2
    before = {p.name: p.read_bytes() for p in v1.iterdir()}

    v2 = run_module.run(
        small_run, 70, seed=5, trials=2, artifacts_dir=artifacts, developer="anirud.dev"
    )
    assert v2 == artifacts / "v2"
    assert {p.name: p.read_bytes() for p in v1.iterdir()} == before  # v1 untouched
    meta2 = json.loads((v2 / "model_meta.json").read_text())
    assert meta2["dataset_sha256"] == meta["dataset_sha256"]
    assert [g["raw"] for g in meta2["golden_vectors"]] == [g["raw"] for g in meta["golden_vectors"]]


def test_par_001_failure_writes_nothing(
    small_run: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_module, "onnx_max_abs_diff", lambda *a: 1e-3)
    with pytest.raises(run_module.ParityError, match="PAR-001"):
        run_module.run(
            small_run, 70, seed=5, trials=1, artifacts_dir=tmp_path / "artifacts", developer="x"
        )
    assert not (tmp_path / "artifacts").exists() or not any((tmp_path / "artifacts").iterdir())


@pytest.mark.usefixtures("no_dotenv")
def test_run_command_prints_the_summary(small_run: Path, tmp_path: Path) -> None:
    args = ["run", "--run", str(small_run), "--as-of-day", "70", "--trials", "1",
            "--seed", "5", "--artifacts", str(tmp_path / "a")]  # fmt: skip
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "champion" in result.output and "rules_only" in result.output
    assert "PAR-001" in result.output and str(tmp_path / "a" / "v1") in result.output


@pytest.mark.usefixtures("no_dotenv")
def test_run_command_trains_on_the_chosen_feature_spec(small_run: Path, tmp_path: Path) -> None:
    args = ["run", "--run", str(small_run), "--as-of-day", "70", "--trials", "1",
            "--seed", "5", "--artifacts", str(tmp_path / "a"), "--feature-spec", "v1"]  # fmt: skip
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    meta = json.loads((tmp_path / "a" / "v1" / "model_meta.json").read_text())
    assert meta["feature_spec_version"] == "v1"


def test_shipped_onnx_reproduces_calibration_thresholds_and_golden_vectors(
    small_run: Path, tmp_path: Path
) -> None:
    """The scorer runs model.onnx, so the table, t_hold and golden vectors come from its scores."""
    v1 = run_module.run(
        small_run, 70, seed=5, trials=1, artifacts_dir=tmp_path / "a", developer="x"
    )
    meta = json.loads((v1 / "model_meta.json").read_text())
    onnx_bytes = (v1 / "model.onnx").read_bytes()
    data = build_dataset(small_run, 70)
    xv, yv = data.matrix("valid")
    valid_raw = onnx_probability(onnx_bytes, xv)
    table = fit_calibration(valid_raw, yv)
    assert meta["calibration"] == {"thresholds": table.thresholds, "values": table.values}
    assert meta["t_hold"] == hold_threshold(calibrate(valid_raw, table))
    golden = meta["golden_vectors"]
    features = np.array([g["features"] for g in golden], dtype=np.float32)
    raw = onnx_probability(onnx_bytes, features)
    assert raw.tolist() == [g["raw"] for g in golden]
    shipped = CalibrationTable(**meta["calibration"])
    assert calibrate(raw, shipped).tolist() == [g["calibrated"] for g in golden]


def test_onnx_export_is_byte_identical_for_one_model() -> None:
    model, _ = fitted(3)
    assert export_onnx(model) == export_onnx(model)


def test_score_fixture_matches_onnx_and_calibrate(tmp_path: Path) -> None:
    model, x = fitted(4)
    onnx_bytes = export_onnx(model)
    raw = onnx_probability(onnx_bytes, x[:500])
    table = fit_calibration(raw, (raw > np.median(raw)).astype(int))
    (tmp_path / "model").mkdir()
    (tmp_path / "model" / "model.onnx").write_bytes(onnx_bytes)
    reference = [{"name": n, "p50": 0.0} for n in SPEC.names]
    meta = {"calibration": {"thresholds": table.thresholds, "values": table.values},
            "reason_reference": reference}  # fmt: skip
    (tmp_path / "model" / "model_meta.json").write_text(json.dumps(meta))
    (tmp_path / "fx").mkdir()
    rows = [{"uetr": f"u{i}", "features": [float(v) for v in x[i]]} for i in range(50)]
    (tmp_path / "fx" / "expected.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    out = tmp_path / "scored.jsonl"
    assert score_fixture(tmp_path / "fx", tmp_path / "model", out) == 50
    scored = [json.loads(line) for line in out.read_text().splitlines()]
    assert [r["uetr"] for r in scored] == [r["uetr"] for r in rows]
    assert [r["raw"] for r in scored] == raw[:50].tolist()
    assert [r["calibrated"] for r in scored] == calibrate(raw[:50], table).tolist()
    # amount_log and is_round_amount drive the model, and only the second is past its bound here
    assert {c for r in scored for c in r["reasons"]} >= {"ROUND_AMOUNT"}


def test_onnx_scores_do_not_depend_on_the_batch() -> None:
    """A batch of 500 once came out one float32 step away from batches of 50 or 1 (threads)."""
    model, x = fitted(4)
    onnx_bytes = export_onnx(model)
    whole = onnx_probability(onnx_bytes, x[:500])
    one_at_a_time = [onnx_probability(onnx_bytes, x[i : i + 1])[0] for i in range(500)]
    assert whole.tolist() == one_at_a_time


def test_score_fixture_caps_ages_for_a_v2_model(tmp_path: Path) -> None:
    """A fixture holds raw v1 vectors; a features.v2 model scores them capped (ADR-014)."""
    ages = [load_feature_spec().names.index(n) for n in ("dbt_age_days", "cdt_age_days")]
    rng = np.random.default_rng(5)
    x = rng.normal(size=(4_000, 25)).astype(np.float32)
    x[:, ages] = rng.uniform(0.0, 40.0, size=(4_000, 2))
    y = (x[:, ages[0]] > 20.0).astype(np.int64)  # older than 20 days: a model that reads age
    model = HistGradientBoostingClassifier(max_iter=20, random_state=0).fit(x, y)
    onnx_bytes = export_onnx(model)
    raw = onnx_probability(onnx_bytes, x[:500])
    table = fit_calibration(raw, (raw > np.median(raw)).astype(int))
    (tmp_path / "model").mkdir()
    (tmp_path / "model" / "model.onnx").write_bytes(onnx_bytes)
    meta = {"calibration": {"thresholds": table.thresholds, "values": table.values},
            "reason_reference": [{"name": n, "p50": None} for n in SPEC.names],
            "feature_spec_version": "v2"}  # fmt: skip
    (tmp_path / "model" / "model_meta.json").write_text(json.dumps(meta))
    rows = x[:50].astype(np.float64)
    rows[:, ages] = 30.0
    (tmp_path / "fx").mkdir()
    (tmp_path / "fx" / "expected.jsonl").write_text(
        "".join(
            json.dumps({"uetr": f"u{i}", "features": r.tolist()}) + "\n" for i, r in enumerate(rows)
        )
    )
    out = tmp_path / "scored.jsonl"
    score_fixture(tmp_path / "fx", tmp_path / "model", out)
    capped = rows.copy()
    capped[:, ages] = 14.0
    want = onnx_probability(onnx_bytes, capped.astype(np.float32))
    assert (want != onnx_probability(onnx_bytes, rows.astype(np.float32))).all()  # age matters
    assert [json.loads(line)["raw"] for line in out.read_text().splitlines()] == want.tolist()
