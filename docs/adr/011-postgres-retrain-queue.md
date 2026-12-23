# ADR-011: Postgres as the retrain queue's source of truth

Status: accepted, 14 Dec 2026 (M8)

## Context

When the monitor opens a HIGH finding, spec §11.3 asks for a retrain request that a worker picks up, holds until enough new fraud labels exist, trains on, and submits as a challenger. A request lives for days of sim time: it can wait up to 10 sim-days for labels, run a training that takes 25 minutes on the full world, fail, and retry with backoff. Each step must leave an audit row, and the request must link to the finding that caused it and to the version it produced.

The finding, the model versions, the audit log and the deployments already live in the Postgres inventory (ADR-007). Kafka is in the stack too, and a topic could carry the requests. But a Kafka message has no state to update: the worker would need a second store for "waiting since day 110, 37 labels so far, attempt 2", and the request and its finding could disagree after a crash between the two writes.

M8 also had to settle how the monitor, the worker and the demo agree on sim time, what the challenger trains on, and how the workbench's leakage checks treat that training set. The plan's decisions (A1 to A4), its rulings (R1 to R9, P1 to P3) and the decisions made while building it are recorded below, because each one changes what a number in the demo means.

## Decision

The queue is the `retrain_requests` table in the inventory (migration 0003), and Postgres is its only source of truth.

- `rg-monitor close-day` inserts the request in the same transaction as the HIGH finding and both audit rows, so a request never exists without its finding. Its status starts at QUEUED.
- One active request per model (R7). A partial unique index on `model_id` where the status is QUEUED, WAITING_FOR_LABELS or RUNNING enforces it. A HIGH finding that opens while a request is active links to that request in its audit payload instead of adding one.
- `rg-train worker` claims the oldest claimable request with `SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1`, the pattern from DiffLens that §11.3 names. Two workers polling at once never claim the same row (`test_skip_locked_one_claimant`).
- The worker releases a request when at least 50 fraud labels exist for payments created after the breach day (R9: `label_log` rows whose payment's sim day in `decision_log` is after the breach day), or when 10 sim-days have passed. It logs which condition released it and on which sim day.
- Training marks the request RUNNING and commits before it starts. RUNNING is a lease: `next_attempt_at` is set to the database's `now()` plus 7,200 s, and `claim()` takes back a RUNNING request only after the lease expires, counting it as a failed attempt. A worker killed mid-training (an OOM on this 10 GiB laptop, a Ctrl-C) therefore can't block the model's queue for good under R7.
- A failed attempt goes back to the released WAITING_FOR_LABELS state with a backoff of 10 s and then 20 s. The third failure sets FAILED with the error.
- The worker submits as the developer identity `anirud.dev`, and the request records the new version.
- The worker runs on the host in the demo (R3). The compose `trainer-worker` service exists under the `worker` profile with the same command, but full-world training peaks at 12.4 GB, which doesn't fit in the VM beside the stack.

### Decisions Anirud made for the plan (13 Dec 2026)

- A1. The structuring drift may be strengthened in `full.yaml` (PROGRESS Open 4). Task 4 measured eight settings and chose `extra_proceeds_per_day: 16`, the smallest with which the monitor caught the drift by sim-day 110 in a dry run.
- A2. `make demo` uses the full world, warm from day 1. It takes hours, unattended, plugged in.
- A3. The challenger trains on matured payments as §8.4 says, plus immature payments that already have a fraud label, as extra positives in the train split only. Validation and test stay matured-only. This deviates from §11.3's "the section 8.4 procedure", and the eval report records it.
- A4. If the story doesn't fit in 120 days, raise `days`. Task 4 raised it to 130; drift stays at day 100 and live replay starts at day 85.

### Rulings from the plan

- R1. PSI compares calibrated scores with the validation split's calibrated scores, because decisions and shadow records carry only the calibrated score. Isotonic ties merge bins, which makes PSI less sensitive.
- R2. `rg-train run` writes a `monitoring_reference` into `model_meta.json`: the validation-split score and per-feature bin edges with expected shares, and the test-split recall at `t_hold`. The monitor never rebuilds a dataset. Models v1 to v7 trained before M8 have no reference.
- R3. The worker runs on the host in the demo (above).
- R4. Each log row keeps its Kafka partition and offset. A second row with the same UETR and offset is a redelivery and is dropped; with a different offset it's a scorer duplicate and is counted.
- R5. A DLQ record's sim day comes from its Kafka record timestamp, which the scorer copies from the inbound record.
- R6. A finding stays open until a promotion or a person closes it. A metric that recovers adds evidence but doesn't close the finding.
- R7. One active retrain request per model (above).
- R8. `compare-shadow`'s `sim_days` counts closed sim days with a SHADOW `monitoring_runs` row for the version since its deployment started. This closes PROGRESS Open 19, where 26 hours of records spanning 3 UTC dates counted as 3 days.
- R9. The label count for release, as above.
- P1. `rg-monitor serve` refreshes its drift gauges and `latest_closed_day` from `monitoring_runs` every 15 s, because the demo closes days from a separate process. The gauges can lag up to 15 s.
- P2. The monitor retries until migration 0003's tables exist, as registry-api's publisher does; there is no separate migrate service.
- P3. Old model metas without `monitoring_reference` or `training_rule` still validate. Task 2 dropped the assertion it first planned in `run()`, so nothing but `run()` always writing both fields keeps them present.

### Rulings made while building M8

- Test recall in the monitoring reference counts held, blocked and rules-held payments, because the scorer decides with the model and rules together and the monitor's early recall comes from those decisions.
- The logistic baseline trains on the same rows as the challenger, unweighted. It's a baseline only and is never deployed.
- The monitor closes day `d` only when every decision partition it's assigned has an event past day `d` (the minimum over partitions of each one's latest event time). Under consumer lag a global maximum would close a day before all of it arrived. The displayed "today" still follows §4.2. On restart the monitor seeds each partition's latest event time from `decision_log`.
- `close_day` sets no gauges (P1). A version is partial on day `d` when another version of the same model and mode also has rows that day, which marks the swap day from the logs in sim time rather than from the wall-clock `deployments.started_at`.
- The worker uses the `rg-train run` defaults it doesn't override: seed 20270104 and 30 trials.
- Early recall in `compare-shadow` counts the fraud labels received by the latest closed day with a SHADOW run for the challenger, over all compared payments (spec §11.4 step 3). It has no 7-day age limit, which the monitor's own early-recall metric keeps. With no closed day it's null with 0 labels.
- The model health dashboard reads hold rate, early recall and test recall from the same gauge family as PSI and CSI, because Grafana has only the Prometheus datasource.
- The demo runs the monitor with `RG_MONITOR_AUTO_CLOSE=0` and closes each day itself after logging it, so `serve` and the CLI never race to close the same day. `make demo-m6` closes its shadow days 4 to 6 the same way, with `--live-start-day 1`.
- The demo's wait fails after 10 minutes with no new log row, not 10 minutes in all, because logging the full world's 84 warm-up days takes longer than that.

### Decisions Anirud made while building M8 (14 Dec 2026)

- A5. DATA-002 and DATA-003 read the version's recorded `training_rule`. They allow only the rows the rule declares (immature payments with a fraud label known by the as-of day, in the train split only), and any other immature or overlapping row still fails. The smoke run's first v2 had failed DATA-002 on exactly those rows.
- A6. CAL-001 and STAB-001 stay as they are. Measured first, a worker-style v2 on the full world failed both (slope 0.382, intercept -5.06; STAB-001 PSI 4.88).
- A7. Diagnose before changing anything. The diagnosis found the cause in the data, not in the checks: account age counts calendar days in this world, so the only train rows older than the matured window were A3 fraud rows, and the model learned "older account means fraud".
- A8. Keep A3 and add the same immature days' payments without a fraud label by the as-of day as negatives at weight 1. Training rule key `recent_negatives`; DATA-002 and DATA-003 allow those rows too when the rule declares them. A full-world v2 trained this way (as of sim-day 116, commit 3bccc2f) passed validation: CAL-001 0.997 and -0.072, STAB-001 0.082.
- A9. Measure that v2 against v1 after the drift, offline and with no training (below).
- A10. The demo reports the shadow comparison and promotes as the validator would, with no gate on the comparison. Full mode exits non-zero if v2's early recall after the swap isn't above v1's before it, or if either value is missing.
- A11. "Settled negatives" (only payments older than the 90th-percentile label delay) was not trained: that delay is 38 days, longer than the 30-day maturity, so the rule yields no negatives and rebuilds the failing A6 dataset.
- A12. Keep the A8 training rule. These docs state its label noise and the age limit, and making the age features stationary is proposed as follow-up work. Superseded on 16 Dec 2026 by ADR-014: the age features are stationary in features.v2, and the worker trains A3 alone on them.

## Alternatives considered

- A Kafka topic of retrain requests. Kafka would deliver each request, but the waiting, the label count, the attempts and the lease would need another store, and nothing would keep the request and its finding consistent across a crash. The inventory already has the finding and the audit log, so one transaction covers all three.
- An advisory lock or a `locked_by` column checked in application code. Both work for one worker, but `SKIP LOCKED` lets a second worker skip a claimed row without waiting on it and needs no cleanup when a session dies, because Postgres drops the row lock with the session.
- No lease on RUNNING. A worker that died mid-training would leave the request RUNNING forever, and R7 would block every later request for the model.
- Training the challenger on matured payments only, as §8.4 says. Measured on the full world as of sim-day 116 with recency weight 14 and no A3 rows, it passed CAL-001 but caught 0.9% of post-drift structuring, the same as v1. The model can't learn a drift whose labels haven't matured.
- A3 without negatives. It catches 37% to 69% of post-drift structuring offline, but it fails CAL-001 and STAB-001 and holds 7.5% of payments against a 0.5% target, because of the age leak (A7).

## Consequences

- The challenger learns recent fraud only through labels, and A8 trains every recent payment without a label as legitimate. In the full world as of sim-day 116, 7,849 structuring payments sat in the challenger's train split as legitimate (ground truth, scored offline against the challenger trained at commit 3bccc2f), 85% of the structuring it saw. Synthetic data, measured on one laptop.
- So the challenger barely improves on v1 after the drift. Offline on full-world days 117 to 130, v2 caught 2.95% of structuring payments against v1's 0.93%, and early recall on sim-day 127 was 0.176 against 0.040 (synthetic data, one laptop, commit 3bccc2f).
- The age features (`dbt_age_days`, `cdt_age_days`) count days since the world started, so any training set whose newest days hold only fraud teaches the model that age means fraud. The recent negatives are there to remove that region, and they bring the label noise with them. Making the age features stationary changes the feature spec, the Java scorer and the golden vectors, so it was left as follow-up work in M8. ADR-014 made them stationary and dropped A8: offline, the v2 challenger caught 98.2% of structuring on days 117 to 130.
- A request that finishes DONE or FAILED while its HIGH finding stays open (R6) is not queued again. A new request needs a new HIGH finding.
- A training run longer than the 2-hour lease would be retried while it's still running. The full world trains in about 25 minutes on this laptop.
- MEDIUM CSI findings open from the first live day for `dbt_age_days`, `cdt_age_days` and `pair_count_90d`, which drift with the world's age (Task 4 dry run: CSI 5 to 8 on the two ages on days 85 to 99). They don't queue retraining.
- The full `make demo` needed two fixes before it ran the queue end to end. Its first run (14 Dec 2026, commit 3a3be98) stopped in the warm-up: the scorer fell behind the max-speed replay on its `scorer.hop1.v1` repartition topic, the broker dropped segments past the 1 GiB per-partition `retention.bytes` cap (`SIM_TOPIC_RETENTION_BYTES`), and 4,771,967 of the 16,069,859 warm-up payments got no decision. The demo now replays the warm-up 3 days at a time. The next run filled Docker's disk with uncompacted state-store changelogs, which now use 64 MiB segments (ADR-002). At commit 0729937 (15 Dec 2026) it passed: finding on sim-day 109, v2 released by labels and submitted on 115, champion on 118, early recall 0.133 before the swap and 0.261 after (synthetic data, measured on one laptop). PROGRESS has the numbers.
