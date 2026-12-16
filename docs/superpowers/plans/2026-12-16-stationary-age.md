# Stationary Account Age (features.v2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add features.v2 (both account ages capped at 14 days), scored per model, and measure whether a challenger trained on it without A8's recent negatives beats the M8 challenger's 2.95% structuring recall.

**Architecture:** Every implementation keeps computing the v1 vector. v2 is derived from it by `min(value, cap)` on each feature that declares a `cap`. Training, the scorer, the workbench and the monitor apply the caps of the model's own `feature_spec_version` (missing means v1). Rules keep reading the v1 vector.

**Tech Stack:** Python 3 (polars, numpy, pytest, uv), Java 25 Kafka Streams scorer (Gradle, JUnit, AssertJ), YAML contracts.

**Spec:** `docs/superpowers/specs/2026-12-16-stationary-age-design.md` (approved by Anirud, 16 Dec 2026).

## Global Constraints

- `features.v1.yaml` and `rules.v1.yaml` stay byte-for-byte unchanged. No threshold, maturity, split or warm-up value changes.
- v2 cap: `dbt_age_days` and `cdt_age_days` at 14.0. No other difference from v1.
- A model meta without `feature_spec_version` means v1.
- Commit as the repo's configured identity (AnirudIye, iyengar.anirud@gmail.com), with no AI attribution or Co-Authored-By line.
- Never commit `data/`, `artifacts/`, `reports/`, `*.parquet`, `*.onnx` or `*.joblib`. Label every reported number as synthetic data, measured on one laptop.
- Heavy jobs (full-world training and validation) one at a time, on AC power, under `caffeinate -i`.

## Review Focus

1. A v1 model scored through the scorer after this change: identical scores, decision `features` and `feature_spec_version` "v1". Pinned in Task 4 (`v1ModelKeepsRawAges`).
2. A shadow model on a different spec version from the champion: each scores its own vector. Pinned in Task 4 (`shadowScoresOnItsOwnSpec`).
3. Rules-only mode (no champion): the decision records the v1 vector and "v1", and R003 still fires below 2 days. Covered by the existing topology tests, which must stay green unchanged.
4. A workbench rebuild of an old v1 model (no `feature_spec_version` in its meta): dataset hash unchanged. Pinned in Task 2 (`test_old_meta_rebuilds_v1`).
5. The monitor comparing a v2 version's reference against a day logged by a v1 champion: the ages are capped before the CSI. Pinned in Task 3.

---

### Task 1: features.v2 contract and Python loader

**Files:**
- Create: `contracts/features/features.v2.yaml`
- Modify: `py/rg_common/src/rg_common/features.py`
- Test: `py/rg_features/tests/test_rg_features_reference.py` (spec tests live there)

**Interfaces:**
- Produces: `FeatureDef.cap: float | None` (default None); `FeatureSpec.caps -> dict[int, float]` (index to cap); `FeatureSpec.cap_array(x: np.ndarray) -> np.ndarray` (a capped copy of an (n, 25) array, input untouched); `FeatureSpec.cap_frame(frame: pl.DataFrame) -> pl.DataFrame` (caps the named columns, other columns untouched); `load_feature_spec(version: str = "v1")` as now.

- [ ] **Step 1: Write the failing tests**

```python
def test_v2_is_v1_with_age_capped_at_14() -> None:
    v1, v2 = load_feature_spec("v1"), load_feature_spec("v2")
    assert v2.version == "v2" and v2.names == v1.names
    assert {f.name: f.cap for f in v2.features if f.cap} == {"dbt_age_days": 14.0, "cdt_age_days": 14.0}
    assert all(f.cap is None for f in v1.features)
    same = lambda f: (f.index, f.dtype, f.entity, f.missing_value, f.expected_direction,
                      f.reason_code, f.null_rate_max, f.sentinel_rate)
    assert [same(f) for f in v1.features] == [same(f) for f in v2.features]

def test_cap_array_and_frame() -> None:
    v2 = load_feature_spec("v2")
    x = np.full((2, 25), 30.0); x[1] = 3.0
    capped = v2.cap_array(x)
    i, j = v2.names.index("dbt_age_days"), v2.names.index("cdt_age_days")
    assert capped[0, i] == capped[0, j] == 14.0 and capped[1, i] == 3.0
    assert capped[0, 0] == 30.0 and x[0, i] == 30.0  # other features and the input untouched
    frame = pl.DataFrame({"uetr": ["a"], "dbt_age_days": [30.0], "cdt_age_days": [2.0]})
    assert v2.cap_frame(frame).row(0) == ("a", 14.0, 2.0)
    assert load_feature_spec("v1").cap_array(x)[0, i] == 30.0
```

- [ ] **Step 2: Run and see them fail**

Run: `uv run pytest py/rg_features/tests/test_rg_features_reference.py -k "v2 or cap_array" -v`
Expected: FAIL (`features.v2.yaml` not found).

- [ ] **Step 3: Write `features.v2.yaml`**

Copy v1. Change: `version: v2`; a header saying v2 is v1 with the two ages capped at 14 days so that age is stationary from day 15 (the training warm-up), why (ADR-014, ADR-011 A7/A12), and that implementations compute v1 and apply `cap`. On both age features add `cap: 14` and change "capped at 365" in the definition to "capped at 14". Nothing else changes.

- [ ] **Step 4: Implement the loader changes** in `rg_common/features.py`: read the optional `cap` key (`f.get("cap")`, as float), plus `caps`, `cap_array` and `cap_frame` as above. `cap_array` uses `np.minimum` on the capped columns of a copy; `cap_frame` uses `pl.min_horizontal(col, cap)`, or a `clip(upper_bound=cap)`.

- [ ] **Step 5: Run the tests**

Run: `uv run pytest py/rg_features py/rg_common -q`
Expected: PASS, including the existing spec tests (which still load v1).

- [ ] **Step 6: Commit**: `feat(features): features.v2, v1 with account age capped at 14 days`

---

### Task 2: Training and the workbench use the model's spec version

**Files:**
- Modify: `py/rg_train/src/rg_train/dataset.py`, `py/rg_train/src/rg_train/run.py`, `py/rg_train/src/rg_train/cli.py`, `py/rg_train/src/rg_train/worker.py`, `py/rg_wb/src/rg_wb/evidence.py`
- Test: `py/rg_train/tests/test_rg_train_dataset.py`, `py/rg_train/tests/test_rg_train_train.py` (or wherever `run()`'s meta is tested), `py/rg_wb/tests/test_rg_wb_evidence.py`

**Interfaces:**
- Consumes: `load_feature_spec(version).cap_frame` (Task 1).
- Produces: `build_dataset(run_dir, as_of_day, maturity_days=..., *, feature_spec: str = "v1", recent_positives=..., recent_negatives=..., recency_weight_days=...)` with `Dataset.feature_spec: str`; `run(..., feature_spec: str = "v2")` writes `meta["feature_spec_version"] = feature_spec`. The monitoring reference, the reason reference and the golden vectors all come from the capped dataset. CLI: `rg-train run --feature-spec {v1,v2}` (default v2). Worker: `run_and_submit(..., feature_spec: str = "v2")`, passed through to `run`.

- [ ] **Step 1: Write the failing tests**
  - `test_v2_dataset_caps_ages`: on the existing dev/fixture run used by the dataset tests, `build_dataset(..., feature_spec="v2")` has `max(dbt_age_days) <= 14` and `max(cdt_age_days) <= 14`, the same UETRs and labels as v1, and a different `sha256`.
  - `test_old_meta_rebuilds_v1`: `build_dataset` with no `feature_spec` gives the same `sha256` as before this change (assert against the hash the existing hash test already pins, or the v1 build).
  - `test_run_records_feature_spec`: `run(..., feature_spec="v2")` on the small fixture writes `feature_spec_version == "v2"`, and every golden vector's age entries are `<= 14`.
  - Evidence: a meta with `feature_spec_version: "v2"` makes `gather` call `build_dataset` with `feature_spec="v2"`; a meta without it passes `"v1"` (monkeypatch `build_dataset` and assert the keyword).

- [ ] **Step 2: Run and see them fail**: `uv run pytest py/rg_train py/rg_wb/tests/test_rg_wb_evidence.py -q -k "v2 or old_meta or feature_spec"`. Expected: FAIL (unexpected keyword `feature_spec`).

- [ ] **Step 3: Implement.** `build_dataset` applies `load_feature_spec(feature_spec).cap_frame` to `run_features(...)`'s result before the `with_columns`. `run()` passes `feature_spec` through and uses `load_feature_spec(feature_spec)` for the meta fields. `evidence.gather` passes `feature_spec=meta.get("feature_spec_version", "v1")`. The worker's training rule stays M8's (`recent_negatives=True`) until Task 6 decides.

- [ ] **Step 4: Run** `make py-test`. Expected: PASS.

- [ ] **Step 5: Commit**: `feat(train): train on a chosen feature spec, v2 by default; the workbench rebuilds with the model's own`

---

### Task 3: Monitor and offline scoring apply the version's caps

**Files:**
- Modify: `py/rg_monitor/src/rg_monitor/daily.py` (where `day_metrics` is called for `mv`), `scripts/drift-dryrun.py` (`score()`)
- Test: `py/rg_monitor/tests/test_rg_monitor_daily.py`

**Interfaces:**
- Consumes: `FeatureSpec.cap_array` (Task 1).
- Produces: `drift-dryrun.score(run_dir, folder, first_day)` scores the model on `load_feature_spec(meta.get("feature_spec_version", "v1")).cap_array(x)` and runs the rules on the raw v1 vector. The returned `features` column is the capped vector, as the scorer would log it.

- [ ] **Step 1: Failing test** `test_close_day_caps_ages_for_a_v2_reference`: a version whose meta says `feature_spec_version: "v2"` and whose reference bins for `dbt_age_days` put everything in the bin holding 14. A day of logged decisions with `dbt_age_days` = 60 gives that feature's CSI ≈ 0 (below the WARN threshold). The same day against a v1 meta gives a large CSI.
- [ ] **Step 2: Run and see it fail**: `uv run pytest py/rg_monitor/tests/test_rg_monitor_daily.py -k caps -v`.
- [ ] **Step 3: Implement.** Before `day_metrics`, replace `decisions["features"]` (and `history`'s, if it has features) with the capped lists for `mv.meta`'s spec version. In `drift-dryrun.score()`, cap before ONNX scoring only.
- [ ] **Step 4: Run** `uv run pytest py/rg_monitor -q` and `make check`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(monitor): compare a version's drift on its own feature spec`

---

### Task 4: Java scorer scores each model on its own spec

**Files:**
- Modify: `java/scorer/src/main/java/com/railguard/scorer/features/FeatureSpec.java`, `features/FeatureVector.java`, `model/LoadedModel.java`, `topology/DecisionProcessor.java`
- Test: `java/scorer/src/test/java/com/railguard/scorer/features/FeatureSpecTest.java` (create if absent), `model/LoadedModelTest.java`, `topology/ScorerTopologyTest.java` (or `DecisionProcessorTest` if one exists)

**Interfaces:**
- Produces: `FeatureSpec.load(String version)` (`load()` = `load("v1")`), throwing `IllegalArgumentException` for a version with no `features.<v>.yaml` on the classpath; a new record component `Map<String, Double> caps`; `FeatureVector.forSpec(FeatureSpec target)` returns a new vector over `target` with its caps applied (the same values when there are no caps); `LoadedModel.spec()` is the model's own `FeatureSpec`, resolved in `load` from `meta.featureSpecVersion()` (null means "v1"). An unknown version raises `ModelLoadException("unknown feature_spec_version vN")`, so `ModelHolder` refuses it the way it refuses a sha256 mismatch. The feature-names check compares against the model's own spec.
- `DecisionProcessor`: `FeatureVector mv = features.forSpec(model.spec())` for the champion and, separately, for the shadow. The champion's decision carries `mv.asList()`, `model.spec().version()`, and reason codes from `mv` with `model.spec()`. Rules and rules-only decisions keep the v1 vector and `spec.version()`.

- [ ] **Step 1: Failing tests**
  - `FeatureSpecTest.v2CapsAges`: `load("v2").caps()` equals `{dbt_age_days=14.0, cdt_age_days=14.0}`; `load("v1").caps()` is empty; `load("v9")` throws.
  - `FeatureVectorTest.forSpecCaps`: a vector with both ages at 30.0 gives 14.0 under v2, keeps every other value, and is unchanged under v1.
  - `LoadedModelTest.refusesUnknownSpecVersion`: the test model's meta with `feature_spec_version` rewritten to "v9" raises `ModelLoadException`; rewritten to "v2" loads, and `spec().version()` is "v2". The golden vectors still pass, because they are model inputs.
  - Topology, `v1ModelKeepsRawAges`: the test model as champion (v1 meta) with a payment whose debtor was first seen 30 days earlier. The decision's `features[14]` is 30.0, and `feature_spec_version` is "v1".
  - Topology, `v2ModelScoresCappedAges`: the same model with its meta rewritten to v2. The decision's `features[14]` is 14.0, `feature_spec_version` is "v2", and the score equals the model's score on the capped vector.
  - Topology, `shadowScoresOnItsOwnSpec`: a v1 champion and a v2 shadow (the same ONNX). The shadow record's score equals `calibrated(raw(capped))`, and the decision equals the v1 case.
- [ ] **Step 2: Run and see them fail**: `make java-test` (or `cd java/scorer && ./gradlew test --tests '*FeatureSpec*' --tests '*LoadedModel*' --tests '*ScorerTopology*'`).
- [ ] **Step 3: Implement** as in Interfaces. `FeatureSpec.load(version)` reads `/contracts/features/features.<version>.yaml` and the optional `cap`. Keep the existing error messages, naming the file's version.
- [ ] **Step 4: Run** `make java-test`. Expected: all green, the existing 202 included.
- [ ] **Step 5: Commit**: `feat(scorer): score each model on its own feature spec version`

---

### Task 5: Measurement script (no heavy run yet)

**Files:**
- Create: `scripts/measure-age.py`
- Test: run it on the dev world with the small test model (below).

**Interfaces:**
- Consumes: `drift-dryrun.score` (Task 3), loaded with `importlib.util.spec_from_file_location` (a shortcut, because scripts/ isn't a package; move `score` into a module if a third script needs it); `rg_wb.report.honesty.structuring_recall`.
- Produces: `uv run python scripts/measure-age.py --run data/runs/full --model <artifacts dir>... --days 117 130 --out reports/age-v2/measure.json`. For each model it reports `feature_spec_version`, `training_rule`, `t_hold`, the structuring payments/held/recall on the days, the hold rate over all payments on those days, and the number of ground-truth STRUCTURING payments the model's training rule put in train as `is_fraud == False` (rebuild the dataset with the meta's rule and spec, then join `gt_fraud_type` from `payments.parquet`).

- [ ] **Step 1:** Write the script. Its docstring says synthetic data, measured on one laptop, and gives the command.
- [ ] **Step 2: Smoke run** on a dev world with the v1 test model; it must finish and write JSON.
- [ ] **Step 3: Baseline recount (heavy, one job).** `caffeinate -i uv run python scripts/measure-age.py --run /Users/anirud/railguard/data/runs/full --model /Users/anirud/railguard/data/demo/t10b-full/artifacts/v1 /Users/anirud/railguard/artifacts/v1 --days 117 130 ...`. Expected: recall 0.0295 (t10b) and 0.0093 (v1) to the shown precision, and 7,849 STRUCTURING trained as legitimate for t10b. **If it doesn't reproduce, stop and ask Anirud how the 2.95% was counted** before Task 6.
- [ ] **Step 4: Commit**: `feat(scripts): measure structuring recall and label noise per model, offline`

---

### Task 6: Train and validate the v2 challengers, decide the worker's rule

Heavy, one job at a time, on AC power. Each training takes about 25 minutes and peaks at 12.4 GB. Stack up for validation only.

- [ ] **Step 1:** Train rule 1. `rg-train run` has no training-rule flags, so call `rg_train.run.run` directly: `caffeinate -i uv run python -c "from pathlib import Path; from rg_train.run import run; print(run(Path('data/runs/full'), 116, developer='anirud.dev', seed=20270104, trials=30, artifacts_dir=Path('data/age-v2/artifacts'), feature_spec='v2', recent_positives=True, recency_weight_days=14))"`, run from the main checkout `/Users/anirud/railguard`, where the data lives.
- [ ] **Step 2:** Validate it the way M8 validated t10b: submit to the local stack's registry and run `rg-wb validate` at the full tier. Record CAL-001 (slope, intercept), STAB-001, the overall result and any FAIL.
- [ ] **Step 3:** Measure with Task 5's script (alongside the baseline numbers from Task 5 Step 3).
- [ ] **Step 4:** If rule 1 fails CAL-001 or STAB-001: train, validate and measure rule 2 (`recent_negatives=True` added), the same way.
- [ ] **Step 5: Stop and report to Anirud**: the table of rules against the baseline. Change the worker's default (`worker.py`'s `recent_negatives=True  # M8 A8`) only to the rule he picks. Change it, with its test, in this task's commit: `feat(train): the retrain worker trains <rule> on features.v2 (ADR-014)`.

---

### Task 7: Docs and final checks

**Files:**
- Create: `docs/adr/014-stationary-account-age.md`
- Modify: `docs/adr/011-postgres-retrain-queue.md` (A12 and Consequences: one line each pointing to ADR-014, with the A8 status as decided), `PROGRESS.md` (Open 23 closed or updated, and a dated entry with the measured table as produced), `README.md` (feature section: v2 and the per-model spec), `RAILGUARD_SPEC.md` (feature section: a recorded deviation pointing to features.v2 and ADR-014; no other spec text changes)

- [ ] **Step 1:** Write ADR-014: context (A7), decision (D1 to D3), approaches, the measurement table (synthetic data, one laptop, commits), consequences (v1 models unchanged; the CSI findings on age should stop for v2 versions; the rollback limit in the monitor). Apply `deslop-writing`.
- [ ] **Step 2:** Update the other docs as listed.
- [ ] **Step 3:** Run `make check`, `make py-test` and `make java-test`. Expected: all green. Paste the counts into PROGRESS.
- [ ] **Step 4:** Check that `git status` shows no data, artifacts, reports, parquet, onnx or joblib files. Commit: `docs: ADR-014 stationary account age, results, Open 23`.
