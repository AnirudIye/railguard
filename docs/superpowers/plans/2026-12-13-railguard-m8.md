# Railguard M8 (monitoring and the challenger loop) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Railguard catches its own drift and replaces its model through the gate.
- A monitor logs every decision, shadow score, label and DLQ record to Postgres and, at each sim-day close, computes spec §11.2's Tier 1 metrics for the champion and the shadow.
- Breaches open de-duplicated findings. An open HIGH finding queues a retrain request, and `rg-train worker` trains a challenger once labels allow.
- `compare-shadow` reads the logs and adds early recall. Champion promotion closes the finding that started the loop.
- `make demo` tells spec §11.5's story on the full world, unattended, one sim-day at a time, and logs every measured output.

**Architecture:**
- **Logs and queue (Postgres):** migration 0003 adds `decision_log` (range-partitioned by sim day), `shadow_log`, `label_log`, `dlq_log`, `monitoring_runs` and `retrain_requests`, and gives `findings` the columns de-duplication needs.
- **`rg_monitor` package:**
  - `metrics.py`: pure functions over one day's frames. The daily job uses them, and so does the drift dry run (Task 4).
  - `consumer.py`: the Kafka-to-Postgres loop, with batched `COPY` and offsets committed after the database commit.
  - `daily.py`: `close_day`.
  - `cli.py`: `rg-monitor serve` and `rg-monitor close-day <d>`.
- **Worker:** `rg-train worker` claims requests with `FOR UPDATE SKIP LOCKED`, releases them under §11.3's label rules, and trains with a recorded training rule that the workbench rebuilds exactly.
- **Demo:** `scripts/demo.py` replays days 1 to 84 as warm-up, then one sim-day at a time. After each day it closes the day, polls the worker once, and runs any workbench step that is due (roadmap gap G2).

**Tech Stack:** Python 3.12 and Java 21, as before. No new Python package (psycopg's `copy`, confluent-kafka, polars, prometheus-client and SQLAlchemy are already pinned). No new image or Java library. The Java scorer doesn't change.

**Spec:** `RAILGUARD_SPEC.md`:
- §4.2: the time model and the monitor's "today".
- §6.1 and §6.2: topics and value schemas.
- §7.7: the drift.
- §8.4: splits.
- §10.3: the inventory.
- §11: all of it.
- §14 M8.
- §15.1 and §15.2.

Read it with the roadmap (`docs/superpowers/plans/2026-11-30-railguard.md`): its M8 section, gaps G1 and G2, and Review Focus 5. PROGRESS Open items 4, 12, 16, 17, 19 and 21 land in this milestone.

## Decisions Anirud made for this plan (13 Dec 2026)

- **A1. Stronger drift.** The structuring drift may be strengthened in `full.yaml` (PROGRESS Open 4). Task 4 measures it and picks the setting. Earlier full-world numbers stay logged against their commits.
- **A2. Full world.** `make demo` uses the full world, warm from day 1 (G1). It takes hours, unattended, with the laptop plugged in.
- **A3. Labelled recent fraud.** The challenger trains on matured payments as §8.4 says, plus immature payments that already have a fraud label, as extra positives in the train split only. Validation and test stay matured-only. ADR-011 and the eval report record this deviation from §11.3's "the §8.4 procedure".
- **A4. Extend the world if needed.** If Task 4's dry run shows the story doesn't fit in 120 days, raise `full.yaml`'s `days` until it fits. Drift stays at day 100 and live replay starts at day 85.

## Global Constraints

Everything in the roadmap's and M1 to M7's Global Constraints still applies.

- **Branch and merge.** Work on `m8-monitoring`. Merge locally with `git merge --no-ff`, push only when Anirud asks, and add no AI attribution. Author and commit with the identity already in this repo's git config; don't change it.
- **Dependencies.** Nothing new. If a task finds it needs a package, stop and ask.
- **Time.** Business logic uses sim event time only (§4.2). A record's sim day is `floor((event_ms - run_start_ms) / 86_400_000) + 1`, the convention `rg_train.dataset` uses. `decided_at_wall`, `received_at_wall` and `rg-sent-at` are never used for days, windows or metrics.
- **Spec values, verbatim (§11.2, §11.3):**
  - Score PSI against the model's validation-split score distribution, 10 quantile bins fixed at validation: over 0.25 is HIGH; 0.10 to 0.25 is watch only.
  - Feature CSI per feature: any over 0.25 is MEDIUM, naming the features.
  - Hold rate outside 0.25% to 1.0% for 2 days in a row is MEDIUM.
  - Early recall: the share of labels received so far, for payments 7 or more days old, whose payment was held or blocked. It covers the 7-day window ending 7 days before the closed day. A drop of more than 30% relative to the test-split recall is HIGH.
  - Matured recall and precision at `t_hold`: reported, never alerting.
  - DLQ above 0.5% of volume is MEDIUM. Duplicates are reported.
  - `min_new_positive_labels` 50, `max_wait_days` 10 sim-days, 3 retries with backoff, recency weight 2 for the newest 14 matured days.
  - Tier 1 shadow minimum: 3 sim-days.
- **Live window.** `live_start_day` is 85. The monitor logs every day, but the daily job runs only for days at or after 85 (G1).
- **NA, never 0 (roadmap Review Focus 5).** A metric whose denominator is empty is `null` with a reason, and a `null` never breaches.
- **Inventory rules.** Every state change goes through `rg_common.inventory.transition` or writes an `audit` row in the same transaction. `audit_log` stays append-only.
- **Identities.** The worker submits as the developer identity `anirud.dev`. The demo validates, approves and promotes as `anirud.validator`. Independence checks stay as they are.
- **Honesty.** Ground-truth (`gt_`) columns are read only in the G8 allowlist: `rg_sim/**`, `rg_train/honesty.py` and `rg_wb/report/honesty.py`. Every number logged from the demo says "synthetic data", names the world (seed, days, drift settings), the commit and the hardware, and is "measured on one laptop".
- **Memory.** The VM has 10 GiB and the compose limits already total 7.3 GiB. The monitor gets 768m. Training and validation on the full world peak at 7.6 to 9.2 GB, so they run on the host, not in the VM (ruling R3).
- **Earlier demos keep working.** `make e2e`, `demo-m4`, `demo-m6` and `demo-m7` must pass. `demo-m6` used `compare-shadow` over Kafka; it now needs the monitor running (Task 8 updates it).
- **Heavy runs.** Task 4's dry run and Task 11's demo run one at a time, plugged in, under `caffeinate -i`.

## Rulings made while writing this plan

Each is recorded in ADR-011 in Task 11.

- **R1. Calibrated score for PSI.** Decisions and shadow records carry only the calibrated score, so PSI compares calibrated scores with the validation split's calibrated scores. Cost if wrong: isotonic ties merge bins (`bin_edges` already drops duplicate edges), which makes PSI less sensitive.
- **R2. The monitoring reference ships in `model_meta.json`.** `rg-train run` writes `monitoring_reference`: the validation-split score and per-feature bin edges with expected shares, and the test-split recall at `t_hold`. The monitor never rebuilds a dataset. Cost if wrong: models v1 to v7 already in `artifacts/` have no reference. The demo trains its own v1, so that doesn't matter there.
- **R3. The worker runs on the host in the demo.** The compose `trainer-worker` service exists under the `worker` profile with the same command, but full-world training doesn't fit in the VM next to the stack. Cost if wrong: on a bigger VM, the service could run as is.
- **R4. Duplicates versus redelivery.** Each log row keeps its Kafka partition and offset. A second row with the same UETR and the same offset is a redelivery and is dropped. A second row with the same UETR and a different offset is a scorer duplicate and is counted. Cost if wrong: none for correctness, because EOS should make the count 0.
- **R5. DLQ day.** A DLQ record's sim day comes from its Kafka record timestamp, which the scorer keeps from the inbound record (event time). Task 5 tests this.
- **R6. Findings stay open until promotion or a human closes them.** A metric that recovers adds evidence but doesn't close its finding. Cost if wrong: a stale finding blocks nothing except a duplicate retrain request.
- **R7. One active retrain request per model.** A HIGH finding while a request is QUEUED, WAITING_FOR_LABELS or RUNNING links to that request instead of adding a second.
- **R8. Shadow sim-days count closed days (PROGRESS Open 19).** `compare-shadow`'s `sim_days` is the number of closed sim days with a SHADOW `monitoring_runs` row for that version since its deployment started, not distinct dates in records.
- **R9. Label-release count.** "Fraud labels for payments created after the drift's first breach day" counts `label_log` rows whose payment's sim day (from `decision_log`) is after the breach day of the finding that queued the request.

## Review Focus

These are the five failure modes most likely to bite that no spec test exercises. Each has a test in the task that owns the code.

1. **Empty windows.** A day with no labels in the early-recall window, or no decisions for a version, gives `null` metrics and opens no finding (roadmap Review Focus 5). Owner: Task 3, `test_empty_label_window_is_na_and_opens_nothing`, plus Task 6 end to end.
2. **Monitor restart and redelivery.** The monitor is killed after a database commit but before its offset commit. The redelivered batch adds no rows, and `duplicates` stays 0. Owner: Task 5, `test_redelivered_batch_adds_nothing`.
3. **Two workers, one queue.** Two sessions poll at once and exactly one claims the request. Owner: Task 7, `test_skip_locked_one_claimant`.
4. **`close-day` run twice for the same day.** The second run changes nothing: no second `monitoring_runs` row, no evidence added twice, no second retrain request. Owner: Task 6, `test_close_day_is_idempotent`.
5. **A day with two champion versions.** A swap mid-day splits that day's decisions between two versions. Metrics are computed per `model_version`, never mixed, and the old version's run is marked `partial: true`. Owner: Task 6, `test_swap_day_metrics_per_version`.

---

### Task 1: Migration 0003 and the ORM

**Files:**
- Create: `py/rg_wb/src/rg_wb/migrations/versions/0003_monitoring.py`
- Modify: `py/rg_common/src/rg_common/inventory.py`
- Test: `py/rg_wb/tests/test_rg_wb_monitoring_schema.py`

**Interfaces:**
- Produces these tables:
  - `decision_log(sim_day int, uetr text, event_time timestamptz, decision text, score float8 null, model_name text null, model_version int null, mode text, rules_fired text[], features float8[], amount_cents bigint, kafka_partition int, kafka_offset bigint)`. Range-partitioned on `sim_day`, with one partition per day created on demand by `ensure_partition(conn, sim_day)`. Primary key `(sim_day, uetr, kafka_offset)`.
  - `shadow_log(sim_day, uetr, event_time, model_name, model_version, score, would_decide, champion_version int null, champion_decision, kafka_partition, kafka_offset)`. Primary key `(uetr, model_version, kafka_offset)`; index on `(model_version, sim_day)`.
  - `label_log(uetr primary key, is_fraud, fraud_type, labelled_at timestamptz, label_sim_day int, source)`.
  - `dlq_log(sim_day, error_code, kafka_partition, kafka_offset)`. Primary key `(kafka_partition, kafka_offset)`.
  - `monitoring_runs` as in §10.3, plus a unique key on `(version_id, sim_day, mode)`.
  - `retrain_requests` as in §10.3, plus `requested_sim_day int`, `breach_sim_day int`, `released_sim_day int null`, `release_reason text null`, `last_error text null` and `next_attempt_at timestamptz null`. A partial unique index allows one request per `model_id` where the status is in QUEUED, WAITING_FOR_LABELS or RUNNING (R7).
  - `findings` gains `metric text null`, `feature text null`, `evidence jsonb not null default '[]'`, `first_sim_day int null`, `last_sim_day int null` and `closed_by_deployment_id int null` (a foreign key to `deployments`). A partial unique index on `(model_id, version_id, metric, coalesce(feature, ''))` applies where `source = 'MONITORING' and status = 'OPEN'`.
- Produces ORM classes `MonitoringRun` and `RetrainRequest`, an enum `RetrainStatus`, and the new `Finding` columns. The log tables stay Core-only (`sqlalchemy.Table`), because they are written with `COPY`.

- [ ] **Step 1: Write the failing schema tests.** Using `db_url` from `py/conftest.py`, the tests upgrade to head and assert:
  - `test_decision_log_partitioned_by_day`: `ensure_partition(conn, 101)` creates `decision_log_d101`, and rows for days 101 and 102 land in their own partitions.
  - `test_one_open_monitoring_finding_per_key`: a second OPEN MONITORING finding with the same model, version, metric and feature raises `IntegrityError`. A CLOSED one doesn't.
  - `test_one_active_retrain_request`: a second QUEUED request for the same model raises. One whose first is DONE doesn't.
  - `test_monitoring_run_unique_per_day_and_mode`.
  - `test_downgrade_0003_round_trip`: downgrade to 0002, then upgrade to head.
- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest py/rg_wb/tests/test_rg_wb_monitoring_schema.py -q`. Expected: fail, no revision 0003.
- [ ] **Step 3: Write migration 0003, the ORM additions and `ensure_partition(conn: Connection, sim_day: int) -> None`** in `inventory.py`. It runs `CREATE TABLE IF NOT EXISTS decision_log_d<N> PARTITION OF decision_log FOR VALUES FROM (N) TO (N+1)`.
- [ ] **Step 4: Run the tests and see them pass.** Then run the whole of `py/rg_wb/tests`. Expected: all pass, including the 0001 and 0002 schema tests.
- [ ] **Step 5: Commit** with the message `feat(inventory): monitoring logs, runs, retrain queue and finding keys (migration 0003)`.

### Task 2: Monitoring reference and the training rule

**Files:**
- Modify: `py/rg_train/src/rg_train/{run.py,dataset.py,train.py,checks.py}`, `py/rg_wb/src/rg_wb/evidence.py`, `py/rg_train/src/rg_train/templates/eval.html.j2`
- Test: `py/rg_train/tests/test_rg_train_reference.py`, `py/rg_train/tests/test_rg_train_dataset.py` (extend)

**Interfaces:**
- Produces `model_meta.json["monitoring_reference"]`:
  `{"bins": 10, "floor": 1e-4, "score": {"edges": [...], "expected": [...]}, "features": {name: {"edges": [...], "expected": [...]}}, "test_recall_at_t_hold": float | null}`.
  - Edges come from `rg_wb.suite.stab.bin_edges` on the validation split's calibrated scores and on each feature. Move `bin_edges` and `psi` to `rg_common.drift` so `rg_monitor` doesn't import `rg_wb`; `stab.py` re-imports them.
  - `expected` is the validation split's share in each bin.
  - Recall is (held or blocked) over labelled frauds, on the test split. It is decided the way the scorer decides, by the model and the rules together, so it compares like with like with the monitor's early recall.
- Produces `rg_common.drift.shares(values, edges) -> np.ndarray` and `psi_from_shares(expected, actual, floor) -> float`. With `actual` from an empty sample, the result is `nan`.
- Produces `build_dataset(run_dir, as_of_day, maturity_days=30, *, recent_positives: bool = False, recency_weight_days: int = 0) -> Dataset`.
  - With `recent_positives`, payments created after the matured cutoff and up to `as_of_day` that have a label known by `as_of_day` join the **train** split with `is_fraud=True` and `recent=True` (A3).
  - The frame gains `recent` (bool) and `weight` (float64). The weight is 2.0 for train rows in the newest `recency_weight_days` matured train days and for recent rows, and 1.0 otherwise.
  - `maturity_leaks` exempts `recent` rows only.
  - `dataset_sha256` hashes the weight vector after the labels whenever any weight differs from 1.0. A v1 dataset's hash is unchanged.
- Produces `search(..., base_weight: np.ndarray | None = None)`, which multiplies its weights into `search_rows`' weights and into the final fit.
- Produces `run(..., recent_positives=False, recency_weight_days=0, retrain: dict | None = None)`, which writes `meta["training_rule"] = {"recent_positives": bool, "recency_weight_days": int}`. With `retrain`, it also writes `meta["retrain"] = {"request_id": ..., "finding_id": ...}`.
- Consumes in `evidence.py`: `build_dataset(run_dir, meta["label_as_of_day"], **meta.get("training_rule", {}))`, so validation rebuilds v2's dataset exactly and its hash check holds.

- [ ] **Step 1: Write the failing tests:**
  - `test_reference_matches_validation_split`: on `small_run`, `run()`'s reference edges equal `bin_edges` of the validation split's calibrated scores, and the expected shares sum to 1 within 1e-9.
  - `test_recent_positives_join_train_only`: with `recent_positives=True`, every `recent` row is in train with `is_fraud`. Valid and test rows are identical to a default build. No unlabelled immature row appears.
  - `test_recency_weight_doubles_newest_14_train_days`.
  - `test_default_build_hash_unchanged`: the sha256 matches the value the existing fixture pins.
  - `test_evidence_rebuilds_with_training_rule`: a meta with `training_rule` rebuilds a dataset whose hash equals the one `run()` recorded.
- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest py/rg_train/tests/test_rg_train_reference.py py/rg_train/tests/test_rg_train_dataset.py -q`. Expected: fail.
- [ ] **Step 3: Implement it.** `eval.html` states the training rule in its data section ("N labelled immature payments added as train positives; newest 14 matured train days weighted 2"). Add `monitoring_reference` and `training_rule` to the DOC-001 required fields only for new versions. `missing_meta_fields` must still accept old metas, which `rg-wb validate` reads.
- [ ] **Step 4: Run the tests and see them pass.** Then run `make py-test`. Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(train): monitoring reference in model_meta, recorded training rule for challengers`.

### Task 3: Tier 1 metrics and breach rules (pure)

**Files:**
- Create: `py/rg_monitor/src/rg_monitor/{metrics.py,breaches.py}`, `py/rg_monitor/tests/test_rg_monitor_metrics.py`, `py/rg_monitor/tests/test_rg_monitor_breaches.py`
- Modify: `py/rg_monitor/pyproject.toml`, to depend on `rg-common`, `polars`, `numpy`, `sqlalchemy`, `psycopg`, `confluent-kafka`, `prometheus-client` and `typer` (all already pinned in the workspace), plus the `rg-monitor = "rg_monitor.cli:app"` script.

**Interfaces:**
- Produces `day_metrics(decisions: pl.DataFrame, window: pl.DataFrame, matured: pl.DataFrame, labels: pl.DataFrame, dlq_count: int, duplicates: int, reference: dict, t_hold: float, feature_names: list[str]) -> dict`. The arguments:
  - `decisions`: the closed day's rows for one model version.
  - `window`: that version's rows for days `d-13` to `d-7`.
  - `matured`: its rows created on or before `d-30`.
  - `labels`: the `label_log` rows known by the end of day `d`.

  It returns:
  ```text
  {"volume", "score_psi", "csi": {name: value}, "hold_rate", "early_recall",
   "early_recall_labels", "matured_recall", "matured_precision", "dlq_count", "dlq_rate",
   "duplicates", "na": {metric: reason}}
  ```
  Every rate with an empty denominator is `None`, with its reason in `na`. For the shadow, `decision` is `would_decide` and `score` is the shadow score.
- Produces `Breach(metric: str, feature: str | None, severity: Severity, value: float, threshold: str)` and `breaches(today: dict, yesterday: dict | None, reference: dict) -> tuple[list[Breach], list[str]]`. The second element lists watch-only notes, such as "score PSI 0.14 in watch band". The thresholds are module constants holding the Global Constraints values, each with a §11.2 comment. Hold-rate breaches need `yesterday["hold_rate"]` outside the band too.

- [ ] **Step 1: Write the failing tests**, on hand-built frames:
  - `test_psi_zero_on_reference_shares`
  - `test_psi_over_025_is_high`, `test_psi_watch_band_no_breach`
  - `test_csi_names_every_feature_over_025`
  - `test_hold_rate_needs_two_days` (one day out: none; two days out: MEDIUM)
  - `test_early_recall_window_and_drop`: labels on day `d-6` payments are excluded. Recall 0.5 against a test recall of 0.8 is a 37.5% drop, which is HIGH. 0.6 against 0.8 is 25%, so no breach.
  - `test_empty_label_window_is_na_and_opens_nothing` (Review Focus 1)
  - `test_no_decisions_all_na`
  - `test_dlq_over_half_percent_is_medium`
  - `test_matured_metrics_never_breach`
- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest py/rg_monitor -q`. Expected: fail, missing module.
- [ ] **Step 3: Implement it** with `rg_common.drift`.
- [ ] **Step 4: Run the tests and see them pass.** Expected: pass.
- [ ] **Step 5: Commit** with the message `feat(monitor): Tier 1 daily metrics and breach rules`.

### Task 4: Drift strength and the world's length (measurement)

**Files:**
- Modify: `py/rg_sim/src/rg_sim/{config.py,injectors/structuring.py}` and whatever routes proceeds into the structuring rings, `sim/configs/full.yaml`, `py/rg_sim/tests/test_rg_sim_structuring.py`
- Create: `scripts/drift-dryrun.py`

**Context:** the current full world has 114 STRUCTURING payments over days 100 to 120 (54 labelled), against about 138 fraud payments a day, mostly MULE (14,513), and about 70 labels a day. PSI and CSI can't move at that size. Early recall is the realistic HIGH trigger: structuring labels must be a large enough share of the window's labels, and the champion must miss them.

- [ ] **Step 1: Find the cause before changing anything** (superpowers:systematic-debugging). Find why proceeds after day 100 still flow mostly as MULE, and why only about 5 structuring payments a day appear. Write the cause in the task report.
- [ ] **Step 2: Write the failing test `test_drift_strength_scales_structuring`.** On a small config, raising the new knob raises the count of STRUCTURING payments after `start_day`, and with the knob at its default the count equals today's (no change to worlds that don't set it). Name the knob from what Step 1 finds, for example `drift.proceeds_share` or `drift.structuring_rings`, and add it to `Drift` with a default that reproduces today's world.
- [ ] **Step 3: Implement it.** Run the test and see it pass. Run `uv run pytest py/rg_sim -q`. Expected: all pass, with the existing world fixtures unchanged.
- [ ] **Step 4: Write `scripts/drift-dryrun.py --config <yaml> --out <dir>`.** It generates the world, trains v1 as of day 85 with `rg_train.run`, and scores every payment from day 85 to the end offline with the ONNX model and rules (the `rg_train.scored` helpers). For each day from 85 on, it calls Task 3's `day_metrics` and `breaches` with the label arrival the monitor would see. It prints:
  - the first HIGH breach (metric and day);
  - the day §11.3's release would happen (≥ 50 labels on payments after the breach day, or 10 days);
  - the last day the story needs: release, plus 1 day to train and validate, plus 3 shadow days, plus 7 days after the swap.

  It writes `dryrun.json`. It reads no `gt_` column, except through `rg_wb.report.honesty` for the structuring recall line.
- [ ] **Step 5: Run the dry run and choose the setting.** Start at today's setting, then raise the knob one step at a time (one heavy run at a time, plugged in, under `caffeinate -i`). Choose the smallest setting where:
  - a HIGH breach happens by day 110;
  - no HIGH breach happens on days 85 to 99 (no false alarm before the drift);
  - the story's last day fits in `days`.

  If the last day falls after 120, raise `days` to that day rounded up to a multiple of 5 (A4). Set both in `full.yaml`. Record each run's setting and numbers in the task report. If no setting gives a HIGH breach by day 110 without a false alarm before day 100, stop and report to the controller with the numbers. That is a plan-level problem for Anirud.
- [ ] **Step 6: Commit** with the message `feat(sim): drift strength knob; full world drift and length set from the dry run`. The commit body carries the dry-run table.

### Task 5: Monitor consumer and service

**Files:**
- Create: `py/rg_monitor/src/rg_monitor/{consumer.py,service.py,cli.py,settings.py}`, `py/rg_monitor/Dockerfile`, `py/rg_monitor/tests/test_rg_monitor_consumer.py`
- Modify: `deploy/compose/docker-compose.yml`, `deploy/compose/prometheus/prometheus.yml`, `.env.example`

**Interfaces:**
- Produces `write_batch(conn, records: list[KafkaRecord], run_start_ms: int) -> BatchStats`. `KafkaRecord` is `(topic, partition, offset, timestamp_ms, value: bytes)`.
  - It parses each record with the `rg_common.contracts` models and calls `ensure_partition` for each new day.
  - It `COPY`s into temp staging tables, then runs `INSERT … SELECT … ON CONFLICT DO NOTHING` (R4) and commits.
  - It returns counts per topic and the duplicates (same UETR, different offset) per day.
- Produces `rg-monitor serve`: one consumer, group `railguard-monitor`, on `payments.decisions.v1`, `payments.shadow.v1`, `payments.labels.v1` and `payments.dlq.v1`.
  - Batches of up to 5,000 records or 500 ms.
  - Offsets are committed only after `write_batch` commits.
  - Prometheus on port 9102: `railguard_monitor_decisions_total{outcome,mode,model_version}`, `railguard_monitor_labels_total`, `railguard_monitor_lag_records`, `railguard_monitor_latest_closed_day`, and `railguard_monitor_drift{model_version,mode,metric,feature}`, which Task 6 sets.
  - In service mode, `today` = the maximum event time seen − 10 minutes, floored to a day (§4.2). When `today` passes a day at or after `live_start_day` that has no run yet, `serve` calls `close_day` (Task 6), unless `RG_MONITOR_AUTO_CLOSE=0`.
  - `run_start_ms` comes from `RG_RUN_START` (ISO), defaulting to `2027-01-04T00:00:00Z`.
- Compose: the `monitor` service, built from `py/rg_monitor/Dockerfile` (the registry-api pattern), with a 768m limit, a health check on `/healthz`, depending on kafka-init and a migrated postgres. Prometheus scrapes `monitor:9102`.

- [ ] **Step 1: Write the failing tests** (Postgres testcontainer; the records are built in the test, with no Kafka):
  - `test_batch_lands_in_day_partitions`
  - `test_redelivered_batch_adds_nothing` (Review Focus 2): the same batch twice gives the same row counts and 0 duplicates.
  - `test_same_uetr_new_offset_counts_duplicate`
  - `test_dlq_day_from_record_timestamp` (R5)
  - `test_label_sim_day_from_labelled_at`
  - `test_today_is_max_event_minus_grace_floored`
- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest py/rg_monitor/tests/test_rg_monitor_consumer.py -q`. Expected: fail.
- [ ] **Step 3: Implement it.** Then run `make up`, replay 2 days of the dev world (`rg-sim replay --speed max --to-day 2`), and check that the `decision_log` row count for days 1 and 2 equals the decisions `rg-load collect` counts for the run. Copy the two numbers into the report.
- [ ] **Step 4: Run the tests and see them pass.** Then run `make e2e`. Expected: pass.
- [ ] **Step 5: Commit** with the message `feat(monitor): Kafka-to-Postgres logs with COPY, metrics endpoint, compose service`.

### Task 6: The daily job, findings and retrain requests

**Files:**
- Create: `py/rg_monitor/src/rg_monitor/daily.py`, `py/rg_monitor/tests/test_rg_monitor_daily.py`
- Modify: `py/rg_monitor/src/rg_monitor/cli.py`

**Interfaces:**
- Produces `close_day(session: Session, sim_day: int, *, live_start_day: int = 85) -> list[MonitoringRun]`.
  - Before `live_start_day`, it returns `[]`.
  - For each version with rows that day, in `decision_log` (mode CHAMPION, by `model_version`) and in `shadow_log` (mode SHADOW), it loads the frames Task 3 needs from the logs, plus the reference from that version's `model_versions.meta`, and computes `day_metrics`.
  - A version whose deployment started or ended during that sim day gets `metrics["partial"] = true`. Its breaches are recorded but open no finding (Review Focus 5).
  - It writes one `monitoring_runs` row per version and mode with `metrics`, `breaches` and the watch notes. If the row already exists, it returns the existing one and changes nothing (Review Focus 4).
- For each breach on a CHAMPION run, it upserts a MONITORING finding keyed by (model, version, metric, feature):
  - **New:** opened with `first_sim_day`, title `"<metric> breach on <model> v<N>"`, and an audit `finding.open`.
  - **Existing:** appends `{"sim_day", "value", "threshold"}` to `evidence`, sets `last_sim_day`, and writes an audit `finding.evidence`.

  Shadow breaches are recorded in `monitoring_runs` only.
- A HIGH finding queues a `retrain_requests` row: status QUEUED, `requested_sim_day` = d, `breach_sim_day` = the finding's `first_sim_day`, and an audit `retrain.request`. If a request is already active (R7), the finding links to it instead.
- It sets the monitor's Prometheus drift gauges and `latest_closed_day` when called inside `serve`.
- Produces `rg-monitor close-day <d> [--live-start-day 85]`, which prints a one-line summary per run and exits 0.

- [ ] **Step 1: Write the failing tests.** Seed the logs with rows built in the test, plus a registered version whose meta holds a reference.
  - `test_close_day_before_live_start_does_nothing`
  - `test_high_breach_opens_finding_and_request`
  - `test_second_day_appends_evidence_not_new_finding`
  - `test_close_day_is_idempotent` (Review Focus 4)
  - `test_swap_day_metrics_per_version` (Review Focus 5)
  - `test_shadow_breach_opens_no_finding`
  - `test_empty_day_opens_nothing` (Review Focus 1, end to end)
  - `test_active_request_not_duplicated` (R7)
- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest py/rg_monitor/tests/test_rg_monitor_daily.py -q`. Expected: fail.
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run the tests and see them pass.** Expected: pass.
- [ ] **Step 5: Commit** with the message `feat(monitor): daily job, de-duplicated findings, retrain requests`.

### Task 7: Retrain worker

**Files:**
- Create: `py/rg_train/src/rg_train/worker.py`, `py/rg_train/tests/test_rg_train_worker.py`
- Modify: `py/rg_train/src/rg_train/cli.py`, `deploy/compose/docker-compose.yml` (the `trainer-worker` service under `profiles: [worker]`, R3)

**Interfaces:**
- Produces `claim(session) -> RetrainRequest | None`, which runs `SELECT … WHERE status IN ('QUEUED','WAITING_FOR_LABELS') AND (next_attempt_at IS NULL OR next_attempt_at <= now()) ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1`.
- Produces `poll_once(session_factory, *, run_dir: Path, current_sim_day: int, artifacts: Path, trainer=run_and_submit) -> str`. It returns one of `"idle"`, `"waiting"`, `"released:labels"`, `"released:max_wait"`, `"done:v<N>"` or `"failed"`.
  - **QUEUED:** moves to WAITING_FOR_LABELS (audit).
  - **Release check (R9):** count `label_log` rows with `is_fraud` whose `decision_log` sim day is after `breach_sim_day` and whose `label_sim_day` ≤ `current_sim_day`. If the count is ≥ 50, release with reason `labels` and the count. Otherwise, if `current_sim_day - requested_sim_day ≥ 10`, release with reason `max_wait`. Otherwise the request stays waiting. On release, it sets `released_sim_day`, `release_reason` and status RUNNING, and writes an audit `retrain.release` with the condition, count and day.
  - **RUNNING:** commits, then calls `trainer(run_dir, as_of_day=current_sim_day, developer="anirud.dev", recent_positives=True, recency_weight_days=14, retrain={"request_id", "finding_id"})`. That is `rg_train.run.run` followed by `rg_train.submit.submit`. On success: DONE, `result_version_id`, and an audit `retrain.done`.
  - **On an exception:** `attempts += 1`, `last_error` = the first 500 characters, and `next_attempt_at` = now + 2^attempts × 5 s. The status goes back to WAITING_FOR_LABELS, already released, so it retrains next poll. After attempt 3, the status is FAILED with an audit `retrain.failed`.
  - `current_sim_day` = the highest `sim_day` in `monitoring_runs` unless given.
- Produces `rg-train worker --run <dir> [--once] [--poll-s 10] [--sim-day N]`.

- [ ] **Step 1: Write the failing tests** (Postgres testcontainer; the trainer stubbed as a function that returns a version id or raises):
  - `test_skip_locked_one_claimant` (Review Focus 3): two sessions in two threads, one request, exactly one claims.
  - `test_waits_then_releases_on_labels`: 49 labels give `waiting`; the 50th gives `released:labels`.
  - `test_labels_before_breach_day_dont_count` (R9)
  - `test_releases_on_max_wait`
  - `test_retry_with_backoff_then_failed`
  - `test_done_links_version_and_finding`
- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest py/rg_train/tests/test_rg_train_worker.py -q`. Expected: fail.
- [ ] **Step 3: Implement it.** Add one slow test, `test_worker_trains_real_challenger_on_small_run` (`small_run`, real trainer). It asserts that `meta["training_rule"]["recent_positives"]` is true and that `rg-wb validate` rebuilds the dataset hash.
- [ ] **Step 4: Run the tests and see them pass.** Then run `make py-test`. Expected: pass.
- [ ] **Step 5: Commit** with the message `feat(train): retrain worker with SKIP LOCKED, label-wait release and retries`.

### Task 8: `compare-shadow` from the logs, and champion promotion closes the finding

**Files:**
- Modify: `py/rg_wb/src/rg_wb/{shadow.py,actions.py,cli.py}`, `py/rg_wb/tests/{test_rg_wb_shadow.py,test_rg_wb_promote.py}`, `scripts/demo-m6.sh`

**Interfaces:**
- `compare_shadow(session, client, settings, *, name, version, actor)` drops `run_id`, `idle_s` and `timeout_s`. It reads `shadow_log` joined with `decision_log` on UETR, for days since the shadow deployment started, against the current champion version (or rules-only NULL). Same refusals as today.
- `summarise` gains `early_recall: {"champion": float | None, "challenger": float | None, "labels": int}` over labels received so far for the compared payments that are 7 or more days old by the latest closed day (PROGRESS Open 17). `sim_days` follows R8.
- `promote(..., mode=CHAMPION)`: after the old champion retires, every OPEN MONITORING finding on the old champion's version closes:
  - `closed_by` = actor, `closed_by_deployment_id` = the new deployment's id, `resolution` = `"replaced by v<N> (deployment <id>)"`;
  - an audit `finding.close` (PROGRESS Open 16).
- `rg-wb compare-shadow <name> <version>` drops `--run-id`. `demo-m6.sh` starts the monitor and waits for its lag to reach 0 before comparing.

- [ ] **Step 1: Write the failing tests:**
  - `test_compare_reads_logs_and_reports_early_recall`
  - `test_compare_sim_days_counts_closed_shadow_days` (R8): records spanning 3 dates but 1 closed day count as 1.
  - `test_compare_no_labels_early_recall_null`
  - `test_champion_promotion_closes_monitoring_findings`
  - `test_promotion_leaves_validation_findings_alone`

  Remove or rewrite the Kafka-reader tests the new reader replaces.
- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest py/rg_wb/tests/test_rg_wb_shadow.py py/rg_wb/tests/test_rg_wb_promote.py -q`. Expected: fail.
- [ ] **Step 3: Implement it.**
- [ ] **Step 4: Run the tests and see them pass.** Then run `make demo-m6`. Expected: exit 0.
- [ ] **Step 5: Commit** with the message `feat(wb): compare-shadow from monitor logs with early recall; champion promotion closes monitoring findings`.

### Task 9: Dashboard panels

**Files:**
- Modify: the model health dashboard JSON under `deploy/compose/grafana/`

- [ ] **Step 1: Add panels.** Score PSI per version and mode (with 0.10 and 0.25 threshold lines), the worst feature CSI and the count over 0.25, hold rate (with the 0.25% to 1.0% band), early recall against the test recall, labels received, monitor lag, and the latest closed day. All of them come from Task 5's metric names. Replace the text panel that says these wait for M8 (PROGRESS Open 21). Keep the "Synthetic data" note.
- [ ] **Step 2: Verify it.** Run `make up`, replay and close two dev-world days at or after a test `--live-start-day 1`, and check through the Grafana API that each new panel's query returns data. Put the query results in the report.
- [ ] **Step 3: Commit** with the message `feat(grafana): drift, hold-rate and early-recall panels from the monitor`.

### Task 10: Demo orchestrator

**Files:**
- Create: `scripts/demo.py`, `docs/demo-script.md`
- Modify: `Makefile` (`demo:`), `py/rg_wb/src/rg_wb/report/honesty.py` (`structuring_recall(run_dir, decisions: pl.DataFrame, days: tuple[int, int]) -> dict`), `.gitignore` if needed

**Interfaces:**
- `make demo` runs `inventory-reset kafka-reset up`, then `caffeinate -i uv run python scripts/demo.py --config sim/configs/full.yaml`. `scripts/demo.py`:
  1. Generates the world if absent (Task 4's config), trains v1 as of day 85 as `anirud.dev`, then submits, validates, approves and promotes it to champion (first-model exemption) as `anirud.validator`.
  2. Starts the monitor with `RG_MONITOR_AUTO_CLOSE=0`, replays days 1 to 84 at `--speed max`, and waits until the monitor has logged every payment of those days (decision_log + dlq_log rows equal the replay's produced count for each day, checked by SQL, with a 10-minute timeout).
  3. For d = 85 to the last day: replays day d, waits as in step 2, then runs `rg-monitor close-day d` and `rg-train worker --once --sim-day d` on the host (R3). It reads new findings, requests and versions from the inventory, then:
     - when a challenger is SUBMITTED, validates, approves and promotes it to shadow;
     - once `compare-shadow` can report 3 sim-days, compares and promotes it to champion.

     Each workbench step starts before day d+1 replays, so the timeline is deterministic (G2).
  4. Writes `reports/demo/<run_id>/timeline.json` and prints a timeline table:
     - first breach (day, metric);
     - finding id and open day;
     - request release day and condition;
     - v2 submitted day;
     - v2 shadow day;
     - v2 champion day;
     - sim-days from drift start to each of those;
     - early recall before and after the swap, as observed in `monitoring_runs`;
     - the honesty appendix: ground-truth structuring recall for the champion before and after the swap, from `structuring_recall`.

     The decisions are checked to have no gap across the swap with `rg-load collect`'s gap block.
  5. Exits non-zero if any step fails, if no HIGH finding opens, or if v2 is never promoted. It prints which.
- `docs/demo-script.md` tells the story in spec §11.5's order: what to watch in Grafana at each step, and the commands the script runs.

- [ ] **Step 1: Write a smoke mode.** `scripts/demo.py --config sim/configs/dev.yaml --smoke` uses `--live-start-day` and a drift start the dev config can reach, and runs end to end in under 30 minutes. Write `test_demo_timeline_shape` for the pure timeline builder in `scripts/demo.py`, from synthetic inventory rows, then run it and see it fail.
- [ ] **Step 2: Implement it.** Run the test and see it pass. Then run the smoke mode. Expected: exit 0 and a complete timeline. If the dev world's drift is too weak to breach, the smoke mode may plant a finding with `rg-wb finding open` and say so on screen; the full run never does.
- [ ] **Step 3: Commit** with the message `feat(demo): day-at-a-time drift demo orchestrator and demo script`.

### Task 11: Full demo from a clean clone, ADR-011 and the log

**Files:**
- Create: `docs/adr/011-*.md` (Postgres as the retrain queue's source of truth, `SKIP LOCKED`; A1 to A4; R1 to R9)
- Modify: `PROGRESS.md`, `README.md`

- [ ] **Step 1: Run it.** Clone `m8-monitoring` at HEAD into `~/railguard-m8-clean` (Colima mounts only `$HOME`), then run `make bootstrap demo` plugged in, under `caffeinate -i`, alone on the laptop. Record the wall time, the peak memory, and the timeline output verbatim.
- [ ] **Step 2: Check §14 M8 acceptance from the output.**
  - The demo ran unattended (exit 0).
  - Every §11.5 measured output is present: sim-days from drift start to the first finding, to v2 submitted and to v2 champion, and structuring recall before and after.
  - v2's validation is PASS on the full suite.

  If any is missing, report the real output. Don't edit the numbers or rerun until it looks good without saying so.
- [ ] **Step 3: Write ADR-011, the PROGRESS M8 entry and the README section.**
  - PROGRESS gets the §2.2 format with hardware, commit, world settings and "synthetic data, measured on one laptop".
  - Close PROGRESS Open 4, 16, 17, 19 and 21, with what closed each. Leave 12 (`rg-wb due`) open with a note that the monitor now provides the sim day.
  - All docs follow the deslop-writing skill.
- [ ] **Step 4: Commit** with the message `docs: ADR-011, M8 demo results, PROGRESS and README`.
