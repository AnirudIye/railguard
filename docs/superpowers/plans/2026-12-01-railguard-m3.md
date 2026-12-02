# Railguard M3 (model v1, offline) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Train fraud model v1 offline on the full synthetic world. Build fast polars features that match the reference exactly, a leak-free dataset with time splits, a seeded hyperparameter search with calibration and thresholds, both baselines, an out-of-time evaluation with day-block bootstrap CIs and a ground-truth appendix, and an ONNX export with parity, golden vectors and `model_meta.json`. `make demo-m3` runs it all and opens the evaluation report.

**Architecture:**
- `rg_features.offline` computes the 25 features for a whole run in one pass over narrow columns. Window counts and sums come from per-account cumulative sums and binary search. Distinct counts explode each payment's bounded 24-hour window. It returns exactly what `rg_features.reference` returns, and parity tests hold it there.
- `rg_train` builds the dataset (maturity, warm-up exclusion, splits, the DATA-002 to DATA-005 checks and a canonical hash), runs the search, fits isotonic calibration as a table, sets `t_hold` and `t_block`, scores both baselines, evaluates on the test split, exports ONNX and writes everything to `artifacts/v<N>/`.
- No Java and no Kafka change. The scorer keeps running R000 and R005 until M4.

**Tech Stack:** Python 3.12: polars, numpy, scikit-learn 1.9.1, skl2onnx, onnxruntime, shap 0.54.1, matplotlib, jinja2, hypothesis.

**Spec:** `RAILGUARD_SPEC.md` §8.1–§8.8, §9.5 (what `reason_reference` stores), §10.6 (DATA-002 to DATA-005, PAR-001 and DOC-001, whose logic M3 writes and M5 reuses), §15.1–§15.2 and §14 M3. Read it with the roadmap's Global Constraints and gap G6 in `docs/superpowers/plans/2026-11-30-railguard.md`.

**Before Task 1:** M3 builds on `rg_features.reference`, `rg_train.labels` and `rg_common.rules`. Fix every Critical and Important finding from the M2 review on `main` first.

## Global Constraints

Everything in the roadmap's, M1's and M2's Global Constraints still applies.

- **Branch and merge.** Work on `m3-model-v1`. Merge locally with `git merge --no-ff`, push only when Anirud asks, and add no AI attribution.
- **Ground truth.** `gt_` columns are read only in `rg_train/honesty.py` (and `rg_sim`). The dataset, training, baselines and evaluation never see them. The M2 isolation test keeps guarding this.
- **Honest numbers.** Every reported metric is an out-of-time test-split number on synthetic data. Validation numbers drive choices and are never reported as results (§15.2).
- **Determinism.** The same run, as-of day and seed give the same `dataset_sha256`, the same search trials and the same golden-vector scores.
- **float32 at the model boundary.** Features are computed in float64, cast to float32 once, and that float32 matrix feeds training, ONNX parity and the golden vectors.
- **Feature spec v1** may still change until the end of M4. M3 adds one field, `reason_code`, and changes no definition.
- **Artifacts.** Write to `artifacts/v<N>/` (gitignored). Never overwrite an existing version folder. Never commit artifacts, datasets or ONNX files.
- **Memory.** `rg-train run` on the full world must stay under 12 GB peak RSS, so it fits beside a running Colima VM (10 GiB of 24 GB). Measure and log it.
- **Synthetic labelling.** The evaluation report carries the banner "Synthetic data. Portfolio project. Not a real bank model."
- **Earlier milestones keep working.** `make demo-m2` and `make e2e` must still pass at the end of M3.

## Decisions taken in this plan

Task 7 records these in ADR-004, ADR-005, ADR-009 and PROGRESS.

**D1. Offline features (§8.2, §8.3).** `offline_features(payments)` has the same contract as `reference_features`: input sorted by `(event_ms, uetr)`, output `uetr` plus 25 Float64 columns in spec order and in input order. It raises `ValueError` on unsorted input. The algorithm:
- Number the payments `seq = 0..n-1` and code accounts as integers.
- Build an event table with two rows per payment: the debtor's outgoing event and the creditor's incoming event, ordered by `(account, seq)`. Keep a running total of counts and cents for each account and role.
- A window over `[t - W, t)` in `(event_ms, uetr)` order runs from the first event with `event_ms >= t - W` (the lower edge counts) to the first event with `seq >= s` (excluded). Find both ends with `searchsorted` on per-account key arrays. Sums stay `int64` cents until `log1p(cents / 100)`.
- Pair features (`dbt_new_payee`, `pair_count_90d`, `pair_secs_since_last`) use the same method on `(debtor, creditor)` pairs.
- Distinct counts (`dbt_distinct_payees_24h`, `dbt_new_payees_24h`, `cdt_distinct_senders_24h`) explode each payment's 24-hour index range, which is short, and count unique counterparties. `dbt_new_payees_24h` counts only events whose own `dbt_new_payee` was 1.
- `dbt_amount_ratio_median` is `rolling_median(50, min_samples=3)` over the debtor's outgoing amounts, shifted by one. polars averages the two middle values for an even count, as the reference does.
- First seen is the account's earliest event. Time since the last outgoing or incoming payment uses the previous event of that role, with no window.
- Features of a payment depend only on earlier payments, so computing them on a prefix of the run gives the same values. Task 2 tests that.

**D2. Dataset and splits (§8.4, G6).**
- `Splits.for_as_of(as_of_day, maturity_days=30)`. The last matured day is `L = as_of_day - maturity_days`. Test is days `L-6..L`, validation `L-13..L-7`, train `15..L-14`, and days 1–14 are warm-up. For as-of day 85 that gives train 15–41, validation 42–48 and test 49–55, the spec's table.
- Features are computed on every payment created up to `T - maturity_days`, from day 1. Rows are the matured payments on days 15 to L. A payment matured at exactly `T - 30 days` falls on day `L+1` and is left out. The label is "a label arrived by T" (M2 D6).
- `dataset_sha256` (G6) is the sha256 of the UETRs as 36 ASCII bytes each, then the float64 feature matrix in C order, little-endian, then the labels as uint8, all in row order. It doesn't depend on Parquet bytes.
- `build_dataset` runs four checks and raises `ValueError` naming the one that fails. They live in `rg_train/checks.py`, so M5's workbench reuses them:
  - DATA-002: no row created after `T - maturity_days`.
  - DATA-003: the splits don't overlap, are in time order, and every row's day is inside its split.
  - DATA-004: no duplicate UETRs.
  - DATA-005: no `gt_` column.

**D3. Training (§8.5).**
- The model is `HistGradientBoostingClassifier(early_stopping=True, n_iter_no_change=20, random_state=seed)`, fitted with `X_val=`/`y_val=` from the validation split. That's the spec's early stopping on the validation split, which scikit-learn 1.9.1 supports.
- The search is 30 trials, seeded with `np.random.default_rng(seed)`:
  - `learning_rate`: log-uniform 0.02–0.3
  - `max_leaf_nodes`: integer 15–127
  - `min_samples_leaf`: log-uniform integer 20–1,000
  - `l2_regularization`: log-uniform 1e-3–10
  - `max_iter`: one of 200, 500 or 1,000
  - `class_weight`: `"balanced"`, or explicit weights `{0: 1, 1: 10}` or `{0: 1, 1: 100}`. §8.5 says to choose the imbalance handling on validation PR-AUC, so it's part of the search.
- The best trial has the highest validation average precision on raw scores. `search.json` records every trial's parameters, `n_iter_`, validation average precision and fit seconds.
- **Fallback for time.** Task 3 times one full-data trial on the full world. If it takes more than 90 s, `run` searches on all fraud rows plus a seeded 25% of legitimate training rows, weighted ×4, then refits the chosen parameters on the full training split. The choice is the `search_sample` argument (1.0 or 0.25), decided once in Task 3 and recorded in `hyperparameters`.
- Calibration is `IsotonicRegression(out_of_bounds="clip")` on the validation raw scores, stored as `{thresholds, values}` (its `X_thresholds_` and `y_thresholds_`). `calibrate(raw, table)` is `np.interp(raw, thresholds, values)`. That's the one interpolation M4 copies into Java.
- `t_hold` is the lowest distinct calibrated validation score `s` with `mean(score >= s) <= 0.005`. A payment is held when `score >= t_hold`. Isotonic plateaus can make the real rate lower than 0.5%, so log the real validation rate.
- `t_block` is the lowest distinct `s` with validation precision of `score >= s` at least 0.9 and `mean(score >= s) <= 0.001`. If there is none, it's `null`, the model never blocks, and the log says so (§8.6).

**D4. Baselines (§8.5).**
- **Rules-only:** R001–R004 from `rg_common.rules`, on the dataset's offline features. These equal the reference features by Task 1's parity, which keeps the run inside the memory and time budget. Its score is binary (held or not), so log-loss, Brier and calibration are `null` for it.
- **Logistic regression:** `StandardScaler` plus `LogisticRegression(class_weight="balanced", max_iter=2000)` on the float32 training matrix. It gets its own isotonic table and `t_hold` by D3's rules.

**D5. Evaluation (§8.7).**
- Each model is measured on its own. Combining the model with rule outcomes (§8.6's final decision) is the scorer's job in M4.
- PR-AUC and ROC-AUC use raw scores, which carry the ranking. Log-loss, Brier, the reliability table and calibration slope and intercept use calibrated scores. Decisions use calibrated scores with each model's own `t_hold` and `t_block`.
- At `t_hold`, report hold rate, recall, precision and value detection: fraud cents held or blocked over all fraud cents. Also report the champion's and the logistic model's recall at the rules-only hold rate. PERF-002 in M5 needs it.
- The reliability table has 10 quantile bins of calibrated test scores. Tied edges merge, and the bin count is logged. Calibration slope and intercept come from an unpenalised logistic regression of the label on `logit(clip(score, 1e-6, 1 - 1e-6))`.
- The bootstrap resamples the 7 test days with replacement, 1,000 times, seeded. Each resample turns into row weights (how many times each row's day was drawn). Weighted average precision uses one score sort per model and cumulative sums, and is tested equal to scikit-learn's `average_precision_score(sample_weight=...)`. A resample with no fraud gives no value and is counted. The CI is the 2.5th and 97.5th percentiles of the rest, with `n_resamples_used` reported.
- **Honesty appendix** (`rg_train.honesty`), for the test-split payments:
  - the share of ground-truth fraud never reported (no label at all)
  - the share not reported by T
  - each model's recall and value detection against ground truth

  It's labelled "ground truth: information a real bank would not have".

**D6. Export and metadata (§8.8, §9.5).**
- **ONNX:** `convert_sklearn` with input `features` `FloatTensorType([None, 25])`, zipmap off, opset `TARGET_OPSET = 22` (ADR-001), moved from the M0 test into `rg_train.export`.
- **PAR-001:** onnxruntime against `predict_proba` on the whole float32 test split. A maximum absolute difference above 1e-5 stops the run with exit 1 before anything is written.
- **Golden vectors:** the 50 highest-scoring test rows plus 50 others chosen with the seed. Each has `uetr`, `features` (the float32 values as JSON numbers), `raw` and `calibrated`.
- **`reason_reference`**, one entry per feature: `name`, `p01` and `p99` of the feature on legitimate training rows (sentinel values left out), `importance` (mean absolute SHAP, `shap.TreeExplainer`, on 20,000 seeded validation rows), `reason_code`, and `direction` (from `features.v1.yaml`). At scoring time (M4), "unusual" means strictly above `p99` for `up` or strictly below `p01` for `down`. A sentinel value is never unusual.
- **`reason_code`** goes into `features.v1.yaml`. Every code must be in the decision schema's reason enum, and features with direction `none` have no code:

  | Code | Features |
  | --- | --- |
  | `AMOUNT_HIGH` | `amount_log` |
  | `ROUND_AMOUNT` | `is_round_amount` |
  | `NIGHT_TIME` | `is_night` |
  | `REMITTANCE_KEYWORD` | `remit_keyword` |
  | `BURST_OUTGOING` | `dbt_out_count_1h`, `dbt_out_count_24h`, `dbt_out_sum_log_24h`, `dbt_secs_since_last_out` |
  | `AMOUNT_VS_HISTORY` | `dbt_amount_ratio_median` |
  | `NEW_PAYEE` | `dbt_new_payee`, `pair_count_90d` |
  | `MANY_NEW_PAYEES` | `dbt_new_payees_24h`, `dbt_distinct_payees_24h` |
  | `YOUNG_ACCOUNT` | `dbt_age_days` |
  | `FAST_FORWARDING` | `dbt_in_sum_log_1h`, `dbt_secs_since_last_in`, `dbt_in_out_ratio_24h`, `cdt_out_count_1h` |
  | `PAYEE_FAN_IN` | `cdt_in_count_1h`, `cdt_in_count_24h`, `cdt_distinct_senders_24h` |
  | `YOUNG_PAYEE` | `cdt_age_days` |
  | none | `hour_local`, `cross_institution`, `pair_secs_since_last` |

- **`model_meta.json`** has every §8.8 field, plus `run_id`, so M5 can rebuild the dataset (G6). `model_name` is `fraud_gbm` (§6.2). `version` is the next free integer under `artifacts/`. `developer` is `anirud.dev` (§10.1). `missing_meta_fields(meta)` is DOC-001's logic.

**D7. Commands.**
- `rg-train build-dataset --run <dir> --as-of-day N --out <file.parquet>` writes the dataset and prints its rows, fraud by split and hash.
- `rg-train run --run <dir> --as-of-day N [--seed S] [--trials 30] [--open]` runs everything and writes `artifacts/v<N>/`:
  - `model.onnx`
  - `model_meta.json`
  - `eval.json`
  - `eval.html`
  - `search.json`

  It prints a summary table: each model's test PR-AUC with CI, plus recall, precision and value detection at `t_hold`.
- `make train` and `make demo-m3` wrap it (§5.4). `rg-train submit` waits for M5.

## Review Focus

1. **Leakage across the maturity edge.** A payment created at exactly `T - 30 days`, one 1 ms later, a label arriving 1 ms after T, and features that would change if later payments were visible. Task 2 pins each case and the prefix-invariance property.
2. **Splits or resamples with no fraud.** A tiny world, or a bootstrap draw of fraud-free days, must give `null` and counted skips, not a crash or a 0. Tasks 3 and 5 test it.
3. **Isotonic plateaus.** Ties at the top of the calibrated scores can push the real hold rate far below 0.5%, or leave no block threshold. Task 3 pins the tie rule and the `null` block case.
4. **float32 at the boundary.** The golden vectors, ONNX parity and training must all see the same float32 values. Large or fractional features (seconds up to 7,776,000, ratios) must round-trip through JSON exactly. Task 6 tests the round trip.
5. **Offline features at the edges and at scale.** Equal timestamps, window edges at exactly 1 h, 24 h and 90 days, accounts first seen as creditors, and 50-payment medians across a long history. Task 1 runs hypothesis streams, a dev-world slice and an account-subset slice against the reference, and measures the full world.

---

### Task 1: Offline features in polars, with parity against the reference

**Files:**
- Create:
  - `py/rg_features/src/rg_features/offline.py`
  - `py/rg_features/tests/test_rg_features_offline.py`

**Interfaces:**
- Consumes:
  - `rg_features.reference.reference_features(df) -> pl.DataFrame` and `INPUT_COLUMNS`
  - `rg_common.features.load_feature_spec()`
  - the hypothesis `streams()` strategy from `test_rg_features_reference.py`, imported by putting the test folder on `sys.path`, as the oracle is
- Produces:
  - `offline_features(payments: pl.DataFrame) -> pl.DataFrame`, with the same contract as `reference_features` (D1)
  - `run_features(run_dir: Path, until_ms: int) -> pl.DataFrame`: features for every payment in `payments.parquet` with `event_ms <= until_ms`. It reads only `INPUT_COLUMNS` (with `created_at` parsed to `event_ms`) and returns `uetr`, `event_ms`, `amount_cents` and the 25 features.

- [ ] **Step 1: Write the failing tests**

`INTEGER_FEATURES` is the 15 count, flag and hour features. Those must match exactly. Every other feature must match within `rel=1e-9, abs=1e-12`.
- `test_offline_matches_reference_on_random_streams`: hypothesis, 200 examples, the M2 strategy (equal timestamps, edges at exactly 1 h, 24 h and 90 days).
- `test_offline_matches_reference_on_dev_slice`: generate the dev world into a session-scoped temp folder, then compare the 50,000 payments starting at sim-day 15 (§8.3).
- `test_offline_matches_reference_on_account_subset`: every dev-world payment that involves one of 300 seeded accounts, across all 30 days. This covers long gaps, the 30-day caps and 50-payment medians.
- `test_offline_rejects_unsorted_input`
- `test_run_features_reads_no_gt_columns`: drop the `gt_` columns from a copy of `payments.parquet`; the result must be unchanged.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest py/rg_features -q -k offline`

Expected: an import error for `rg_features.offline`.

- [ ] **Step 3: Implement D1 in `offline.py`**

- [ ] **Step 4: Run the tests until they pass, then measure**

Run: `uv run pytest py/rg_features -q`, then time `run_features` on `data/runs/full` up to the end of day 55 with `/usr/bin/time -l`.

Expected: all pass. Log the measurement in the ledger: rows, seconds and peak RSS. The target is under 10 minutes and under 12 GB. If it misses, log the real numbers. Then process the run in 10-day chunks with a 90-day lookback, plus per-account first-seen, last-event and last-50-amounts carried between chunks. Prove that with a chunked-against-whole parity test before moving on.

- [ ] **Step 5: Commit**

Commit message: `feat(features): add polars offline features with reference parity`.

---

### Task 2: Dataset builder, splits, DATA-002 to DATA-005 and the canonical hash

**Files:**
- Create:
  - `py/rg_train/src/rg_train/{dataset.py,checks.py}`
  - `py/rg_train/tests/test_rg_train_dataset.py`
- Modify:
  - `py/rg_train/src/rg_train/cli.py` (adds `build-dataset`)
  - `py/rg_train/pyproject.toml`

**Interfaces:**
- Consumes:
  - `run_features(run_dir, until_ms)` (Task 1)
  - `rg_train.labels.matured(...)`, `run_start_ms(run_dir)`, `DAY_MS` and `MATURITY_DAYS` (M2)
- Produces:
  - `Splits(warmup_days: int, train: tuple[int, int], valid: tuple[int, int], test: tuple[int, int])` and `Splits.for_as_of(as_of_day: int, maturity_days: int = 30) -> Splits`
  - `Dataset(frame: pl.DataFrame, run_id: str, as_of_day: int, maturity_days: int, splits: Splits, sha256: str)`. `frame` holds `uetr`, `event_ms`, `day`, `amount_cents`, the 25 features, `is_fraud: bool` and `split` (`train`, `valid` or `test`), in `(event_ms, uetr)` order.
  - `build_dataset(run_dir: Path, as_of_day: int, maturity_days: int = 30) -> Dataset`
  - `dataset_sha256(frame: pl.DataFrame) -> str` (D2)
  - `Dataset.matrix(split: str) -> tuple[np.ndarray, np.ndarray]`: float32 features and int labels
  - in `checks.py`, each returning a list of problem strings (empty means it passes):
    - `maturity_leaks(frame, as_of_ms, maturity_days)` (DATA-002)
    - `split_problems(frame, splits)` (DATA-003)
    - `duplicate_uetrs(frame)` (DATA-004)
    - `gt_columns(frame)` (DATA-005)

- [ ] **Step 1: Write the failing tests**

- `test_splits_for_as_of_85_match_spec`: train (15, 41), valid (42, 48), test (49, 55), warm-up 14.
- `test_maturity_edges`: a hand-built world in the style of the M2 baseline test. It has payments on day 14, on day 15, at the last millisecond of day 55, and at exactly `T - 30 days` (day 56, matured but outside the splits). It also has a label 1 ms after T. Only the day-15 and day-55 rows are in the dataset, and the late-labelled payment is legitimate.
- `test_features_are_prefix_invariant`: on the dev world, features of the rows up to day 20, computed on payments up to day 20, equal the same rows computed on all 30 days.
- `test_each_check_catches_its_problem`:
  - a row created 1 ms after the cutoff (DATA-002)
  - overlapping splits, out-of-order splits, and a row outside its split (DATA-003)
  - a repeated UETR (DATA-004)
  - a `gt_is_fraud` column (DATA-005)
- `test_dataset_hash_is_canonical`: the hash is the same after a Parquet round trip, and changes when one label flips, one feature changes by 1 ulp, or two rows swap.
- `test_build_dataset_ignores_gt_columns`: the same dataset and hash with `gt_` columns dropped from `payments.parquet`.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest py/rg_train -q -k "dataset or maturity_edges or prefix or check"`

Expected: import errors.

- [ ] **Step 3: Implement D2 and `rg-train build-dataset`**

- [ ] **Step 4: Run the tests, then build the full-world dataset**

Run: `uv run pytest py -q`, then `uv run rg-train build-dataset --run data/runs/full --as-of-day 85 --out data/datasets/full-85.parquet` under `/usr/bin/time -l`.

Expected: everything passes. Log rows and fraud by split, the hash, seconds and peak RSS. A second build must print the same hash.

- [ ] **Step 5: Commit**

Commit message: `feat(train): add the dataset builder with maturity, splits, data checks and canonical hash`.

---

### Task 3: Search, calibration table and thresholds

**Files:**
- Create:
  - `py/rg_train/src/rg_train/{train.py,calibration.py}`
  - `py/rg_train/tests/test_rg_train_train.py`

**Interfaces:**
- Consumes: `Dataset.matrix(split)` (Task 2)
- Produces:
  - `CalibrationTable(thresholds: list[float], values: list[float])`
  - `fit_calibration(raw: np.ndarray, y: np.ndarray) -> CalibrationTable`
  - `calibrate(raw: np.ndarray, table: CalibrationTable) -> np.ndarray`
  - `hold_threshold(scores: np.ndarray, rate: float = 0.005) -> float`
  - `block_threshold(scores: np.ndarray, y: np.ndarray, precision: float = 0.9, max_rate: float = 0.001) -> float | None`
  - `SearchResult(model: HistGradientBoostingClassifier, params: dict[str, Any], trials: list[dict[str, Any]], search_sample: float)`
  - `search(x_train, y_train, x_valid, y_valid, *, seed: int, trials: int = 30, search_sample: float = 1.0) -> SearchResult`

- [ ] **Step 1: Write the failing tests**

- `test_calibrate_matches_isotonic_predict`: 10,000 random raw scores, including values below and above the fitted range. The results equal `IsotonicRegression.predict` within 1e-12.
- `test_hold_threshold_with_ties`:
  - 1,000 distinct scores give exactly 5 held.
  - When the top plateau covers 8 rows, the threshold goes above the plateau and fewer than 0.5% are held.
- `test_block_threshold_cases`:
  - precision never reaches 0.9: `None`
  - it reaches 0.9 at a 0.3% block rate: the cap moves it up to at most 0.1%
  - no score meets both conditions: `None`
- `test_search_is_seeded_and_logs_every_trial`: small synthetic data, 3 trials, run twice with the same seed. The params, `n_iter_` and validation average precision are identical in both runs. Each trial has all six parameters inside D3's ranges.
- `test_search_sample_keeps_every_fraud_row`: with `search_sample=0.25`, every fraud row is fitted, about 25% of legitimate rows are fitted with weight 4, and the final model is refitted on all rows.
- `test_search_with_no_validation_fraud_raises`: `ValueError` with a message that says why, instead of an undefined average precision.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest py/rg_train -q -k "calibrat or threshold or search"`

Expected: import errors.

- [ ] **Step 3: Implement D3**

- [ ] **Step 4: Run the tests, then time one trial on the full dataset**

Run: `uv run pytest py -q`, then fit one trial on the full-world train split.

Expected: all pass. Log the trial's seconds. If they exceed 90, `run` uses `search_sample=0.25` (D3). Ledger it as a ruling.

- [ ] **Step 5: Commit**

Commit message: `feat(train): add seeded search, isotonic calibration table and hold and block thresholds`.

---

### Task 4: Rules-only and logistic regression baselines

**Files:**
- Modify: `py/rg_train/src/rg_train/baseline.py` (adds `rules_only` and `fit_logistic`)
- Create:
  - `py/rg_train/src/rg_train/scored.py` (`ScoredModel` and `score_champion`)
  - `py/rg_train/tests/test_rg_train_baselines.py`

**Interfaces:**
- Consumes:
  - `rg_common.rules.{load_rules, fraud_rules, evaluate}`
  - `Dataset` (Task 2)
  - `fit_calibration`, `calibrate`, `hold_threshold` and `block_threshold` (Task 3)
- Produces:
  - `ScoredModel(name: str, kind: Literal["probability", "binary"], raw: np.ndarray, calibrated: np.ndarray | None, held: np.ndarray, blocked: np.ndarray, t_hold: float | None, t_block: float | None, calibration: CalibrationTable | None)`, scored on the test split. Task 5 evaluates it.
  - `rules_only(frame: pl.DataFrame) -> tuple[np.ndarray, dict[str, int]]`: held flags and fires per rule
  - `fit_logistic(dataset: Dataset, seed: int) -> ScoredModel`
  - `score_champion(model, dataset: Dataset) -> ScoredModel`: calibrates on validation, sets thresholds on validation and scores the test split

- [ ] **Step 1: Write the failing tests**

- `test_rules_only_matches_rule_engine_row_by_row`: 500 dataset rows, each compared with `evaluate(fraud_rules(...), ...)`.
- `test_rules_only_on_dev_world_matches_m2_baseline`: on the dev world's test-split rows, the held set equals what `rg_train.baseline.score_matured` holds for the same UETRs. The M2 path runs on reference features, so this is an end-to-end parity check.
- `test_logistic_baseline_is_seeded_and_thresholded`: the same seed gives the same scores, `t_hold` holds at most 0.5% of validation, and `kind == "probability"`.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest py/rg_train -q -k "rules_only or logistic"`

Expected: import errors.

- [ ] **Step 3: Implement D4**

- [ ] **Step 4: Run the full Python suite**

Run: `uv run pytest py -q`

Expected: everything passes.

- [ ] **Step 5: Commit**

Commit message: `feat(train): add rules-only and logistic regression baselines on the dataset`.

---

### Task 5: Evaluation, day-block bootstrap, honesty appendix and the HTML report

**Files:**
- Create:
  - `py/rg_train/src/rg_train/evaluate.py`
  - `py/rg_train/src/rg_train/templates/eval.html.j2`
  - `py/rg_train/tests/test_rg_train_evaluate.py`
- Modify:
  - `py/rg_train/src/rg_train/honesty.py`
  - `py/rg_train/pyproject.toml` (adds matplotlib and jinja2 at the ADR-001 versions)

**Interfaces:**
- Consumes: `ScoredModel` (Task 4), the test-split frame (Task 2), and `rg_train.honesty`
- Produces:
  - `weighted_average_precision(y: np.ndarray, score: np.ndarray, weight: np.ndarray) -> float | None`
  - `day_block_bootstrap(days: np.ndarray, statistic: Callable[[np.ndarray], float | None], *, resamples: int = 1000, seed: int) -> dict[str, float | int | None]`: `low`, `high`, `n_resamples_used`
  - `evaluate(test: pl.DataFrame, models: list[ScoredModel], *, seed: int) -> dict[str, Any]`, the `eval.json` body (D5)
  - `honesty.test_split_summary(run_dir: Path, as_of_day: int, test_uetrs: list[str], held: dict[str, list[str]]) -> dict[str, Any]`
  - `render_eval(evaluation: dict[str, Any], out_dir: Path) -> Path`, which writes `eval.html` with base64 charts (PR curves for the three models, reliability diagram, score distributions)

- [ ] **Step 1: Write the failing tests**

- `test_weighted_average_precision_matches_sklearn`: random scores with ties and integer weights 0 to 3, within 1e-12. All-zero fraud weight returns `None`.
- `test_bootstrap_is_seeded_and_skips_fraud_free_draws`: 7 days, only one of which has fraud. The same seed gives the same CI, and `n_resamples_used` is below 1,000 and above 0.
- `test_value_detection_counts_held_or_blocked`: a hand-built case where one fraud is blocked and not held.
- `test_calibration_slope_and_intercept_near_identity`: on scores drawn from a known calibrated process (labels ~ Bernoulli(score), 200,000 rows, seeded), the slope is within 0.05 of 1 and the intercept within 0.1 of 0.
- `test_eval_json_shape`:
  - the three models by name
  - `null` log-loss for the rules model
  - recall at the rules-only hold rate for the two probability models
  - a `split_days` block that states days 1–14 are warm-up only (§8.4)
  - the honesty block with its note
- `test_eval_report_says_synthetic`: the HTML contains "Synthetic data. Portfolio project. Not a real bank model." and says that rows from days 1–14 were excluded as warm-up.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest py/rg_train -q -k "average_precision or bootstrap or value_detection or calibration_slope or eval"`

Expected: import errors.

- [ ] **Step 3: Implement D5**

- [ ] **Step 4: Run the full Python suite**

Run: `uv run pytest py -q`

Expected: everything passes. The gt_ isolation test still passes, so only `honesty.py` mentions `gt_`.

- [ ] **Step 5: Commit**

Commit message: `feat(train): add out-of-time evaluation with day-block bootstrap and honesty appendix`.

---

### Task 6: ONNX export, PAR-001, golden vectors, reason reference, `model_meta.json` and `rg-train run`

**Files:**
- Create:
  - `py/rg_train/src/rg_train/{export.py,reasons.py,run.py}`
  - `py/rg_train/tests/test_rg_train_export.py`
- Modify:
  - `contracts/features/features.v1.yaml` (adds `reason_code`)
  - `py/rg_common/src/rg_common/features.py` (`FeatureDef.reason_code: str | None`)
  - `py/rg_features/tests/test_rg_features_reference.py` (the spec test)
  - `py/rg_train/tests/test_onnx_conversion.py` (imports `TARGET_OPSET`)
  - `py/rg_train/src/rg_train/cli.py`
  - `py/rg_train/pyproject.toml` (adds shap 0.54.1)
  - `docs/adr/001-monorepo.md` (shap is first used in M3)

**Interfaces:**
- Consumes: everything from Tasks 2 to 5
- Produces:
  - `TARGET_OPSET = 22`
  - `export_onnx(model) -> bytes`
  - `onnx_max_abs_diff(onnx_bytes: bytes, model, x: np.ndarray) -> float`
  - `golden_vectors(uetrs, x32, raw, calibrated, *, seed: int, n_top: int = 50, n_random: int = 50) -> list[dict[str, Any]]`
  - `reason_reference(model, dataset: Dataset, *, seed: int) -> list[dict[str, Any]]`
  - `missing_meta_fields(meta: dict[str, Any]) -> list[str]` (DOC-001)
  - `run(run_dir: Path, as_of_day: int, *, seed: int, trials: int, artifacts_dir: Path = Path("artifacts")) -> Path`, which returns the new `artifacts/v<N>` folder
  - CLI `rg-train run` (D7)

- [ ] **Step 1: Write the failing tests**

- `test_reason_codes_are_in_the_decision_enum`: every non-null `reason_code` in `features.v1.yaml` is in `decision.v1`'s reasons enum. Features whose direction is `none` have no code. The table matches D6.
- `test_onnx_parity_on_float32`: a small fitted model, with a maximum difference of at most 1e-5 on its float32 inputs.
- `test_golden_vectors_round_trip_exactly`:
  - there are 100 vectors and the UETRs are distinct
  - the first 50 are the top raw scores
  - the features survive JSON round-trip as float32 bit for bit
  - onnxruntime on the round-tripped features reproduces `raw` within 1e-5
- `test_reason_reference_excludes_sentinels`: a feature whose legitimate rows are 30% `-1` gets `p01` from the non-sentinel values. Every feature has an importance of at least 0.
- `test_run_end_to_end_on_a_small_world`. The world uses `dev.yaml` with 1,500 accounts over 40 days, fraud raised, as-of day 70 and 2 trials. Then:
  - `artifacts/v1/` holds the five files
  - `missing_meta_fields(meta) == []`
  - PAR-001 is at most 1e-5
  - `eval.json` has three models
  - a second run writes `v2` with the same `dataset_sha256` and the same golden `raw` scores
  - an existing `v1` is never overwritten
- `test_par_001_failure_writes_nothing`: patch the parity function to return 1e-3. The run raises and leaves no new version folder.

- [ ] **Step 2: Run them and confirm they fail**

Run: `uv run pytest py/rg_train py/rg_features -q -k "reason or onnx or golden or run_end or par_001"`

Expected: failures and import errors. The spec test fails on the missing `reason_code`.

- [ ] **Step 3: Implement D6 and D7**

First, smoke-test `shap.TreeExplainer` on a fitted `HistGradientBoostingClassifier` from scikit-learn 1.9.1. If shap 0.54.1 can't explain it, stop and ask Anirud, because the spec names mean absolute SHAP (§9.5).

- [ ] **Step 4: Run the full suite**

Run: `make check test`

Expected: everything passes.

- [ ] **Step 5: Commit**

Commit message: `feat(train): add onnx export with par-001, golden vectors, reason reference and rg-train run`.

---

### Task 7: The full-world run, demo-m3, ADRs, PROGRESS and the clean-clone run

**Files:**
- Create:
  - `scripts/demo-m3.sh`
  - `docs/adr/004-onnx-boundary.md`
  - `docs/adr/005-hist-gbm-and-calibration-outside-onnx.md`
  - `docs/adr/009-one-feature-spec-three-implementations.md`
- Modify:
  - `Makefile` (adds `train` and `demo-m3`)
  - `README.md`
  - `PROGRESS.md`

- [ ] **Step 1: Write `scripts/demo-m3.sh`**

The script:
1. Prints the synthetic-data line.
2. Generates `data/runs/full` from `full.yaml` unless its manifest's `config_sha256` already matches.
3. Runs `rg-train run --run data/runs/full --as-of-day 85 --open`.
4. Prints the summary table and the path to the artifacts.
5. Exits 1 if `rg-train run` fails, if PAR-001 is above 1e-5, or if `missing_meta_fields` isn't empty.

`make train` runs step 3 without `--open`. Neither target needs Docker.

- [ ] **Step 2: Run the full world and record the numbers exactly**

Run: `/usr/bin/time -l make demo-m3`

Record in the ledger, exactly as printed:
- dataset rows and fraud by split, and `dataset_sha256`
- search seconds, the best params and `n_iter_`, and whether the D3 fallback applied
- the real validation hold rate at `t_hold`, and which `t_block` case applies
- every model's test metrics and CIs
- recall at the rules-only hold rate
- the calibration slope and intercept
- the honesty numbers
- PAR-001's maximum difference
- the total seconds and peak RSS

- [ ] **Step 3: Write ADR-004, ADR-005 and ADR-009**

- ADR-004 covers ONNX as the boundary: opset 22, float32 input, zipmap off, PAR-001, and the protobuf pin.
- ADR-005 covers HistGradientBoosting: class weights, external-validation early stopping, isotonic as a table outside the graph, one interpolation in both languages, and the thresholds and their tie rules.
- ADR-009 covers one feature spec with three implementations: the D1 algorithm, the parity tolerances and fixtures, prefix invariance, the M4 online plan, and `reason_code` living in the spec.

- [ ] **Step 4: Check the earlier demos, then run the clean clone**

Run `make demo-m2` and `make e2e`. Then run `make reset`, clone the branch into a fresh folder under `$HOME`, and run `make bootstrap demo-m3` there.

Paste the output into PROGRESS with the measured numbers, the test counts and the commit. Add to the README: what `make demo-m3` shows, and the champion's test PR-AUC with its CI next to both baselines. Label the numbers as out-of-time results on synthetic data.

Add a line under PROGRESS "Open": DATA-001 needs null and sentinel rate ranges in `features.v1.yaml` before the M4 freeze. The M3 dataset gives the observed rates to set them from.

- [ ] **Step 5: Push and open a PR only when Anirud asks, then merge locally with `--no-ff`**

---

## Self-review notes

- **Coverage of spec §14 M3:**
  - polars features with reference parity: Task 1
  - dataset builder with maturity rules and splits: Task 2
  - training with search, calibration and thresholds: Task 3
  - baselines: Task 4
  - evaluation with bootstrap CIs and the honesty appendix: Task 5
  - ONNX export with Python parity, golden vectors and `model_meta.json`: Task 6
  - ADR-004, ADR-005 and ADR-009, and the demo: Task 7
- **Acceptance:**
  - offline-reference parity: Task 1
  - PAR-001: Task 6
  - DATA-002 and DATA-003 logic unit-tested: Task 2
  - evaluation numbers logged exactly: Task 7
- **Roadmap items settled:** G6 (the dataset hash) in Task 2, float32 training in D3 and Task 6, and `rg-train submit` deferred to M5.
- **Left for later on purpose:**
  - online features and the Java side of calibration and reason codes (M4)
  - DATA-001's ranges (Open, before the M4 freeze)
  - the workbench's recomputation of `eval.json` and the other §10.6 tests (M5)
  - `rg-train submit` (M5)
