# Railguard

Railguard is a portfolio project with two halves. The first is a simulated real-time fraud scorer for Canadian instant payments, the bank's first line of defence. The second is a model validation workbench, the second line, which must approve every model version before the scorer will load it. Everything runs on one laptop.

**All data in this project is synthetic.** Railguard has never used real bank data or real customers, and it is not used in production.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/) and Java 21 (Eclipse Temurin). With Colima, keep the repo under your home folder, because Colima only shares that folder with Docker. Validation reports also come as PDFs when pango is installed (`brew install pango` on macOS); the Makefile points uv at Homebrew's libraries, so run `rg-wb` through `make` or set `UV_ENV_FILE=deploy/macos-uv.env` yourself.

```bash
make bootstrap
make demo-m2
```

`make demo-m2` takes about a minute once the Docker images are pulled. It starts by emptying the model inventory (every model, validation report, approval and the audit log) in the Postgres and object-store volumes of compose project `railguard`, which every clone on the machine shares:

1. It generates a 30-day synthetic world of 10,000 retail and business accounts, with account takeover, APP scams and mule rings injected, and fraud reports that arrive late or never.
2. It writes the data report (`report.html`) and opens it.
3. It prints the rules-only baseline (rules R001 to R004) on payments whose labels have had 30 days to arrive. Next to it, and labelled as ground truth, it prints what those labels miss.
4. It replays two sim-days of payments and fraud reports through Kafka into the Java scorer and checks that every payment gets a decision.

`make demo-m3` trains the fraud model and needs no Docker. It generates the full 120-day world (about 23 million payments; skipped if `data/runs/full` already matches `sim/configs/full.yaml`), then runs `rg-train run` as of sim-day 85. That builds the dataset from payments whose labels have had 30 days to arrive, runs a seeded 30-trial search, calibrates the model and sets its hold and block thresholds on the validation days, scores both baselines, and evaluates all three on the test days. It exports the model to ONNX, checks that onnxruntime and scikit-learn agree within 1e-5, writes everything to a new `artifacts/v<N>/` and opens the evaluation report. It takes about 7 minutes and 9 GB of memory once the world exists. `make train` does the same without opening the report.

`make demo-m4` scores payments live with the model. It empties the model inventory, takes the newest `artifacts/v<N>` that has `model.joblib` (running `make demo-m3` first if there is none), and serves it through the approval gate: it submits the version, validates it on the full world, approves it and promotes it to champion. Then it generates the dev world, replays sim-days 1 to 7 through Kafka at full speed, and checks that every payment got a decision from that model version. It prints 20 decisions from day 7 with their scores and reasons, and the decision mix. It takes about 5 minutes once a model exists, most of them for the validation.

`make demo-m5` runs the second line on the full world. It empties the model inventory by stopping Postgres and the object store and deleting only their two volumes. Those volumes belong to the compose project `railguard`, which every clone on this machine shares, so running the demo in one clone also empties the inventory of any other. As the developer, `anirud.dev`, it registers `fraud_gbm` and submits the newest `artifacts/v<N>` that has `model.joblib`, running `make demo-m3` first if there is none. As the validator, `anirud.validator`, it runs `rg-wb validate`, which doesn't trust the developer's `eval.json`: the workbench rebuilds the dataset from the world and checks its sha256, rescores the test days with the ONNX model, rebuilds both baselines, and recomputes every number, which must match `eval.json` to 1e-6. It then runs the 22 tests that Tier 1 requires, opens a finding for every warning or failure, and writes the validation report, which the demo opens (set `DEMO_NO_OPEN=1` to skip that). The workbench refuses the developer's attempt to approve their own version, the validator approves it with conditions, and the demo prints the audit trail. Once a model exists it takes about 4 minutes, and the validation peaked at 9.2 GB of memory. In a fresh clone, which first generates the world and trains a model, `make bootstrap demo-m5` took 12 minutes. `make validate VERSION=<n>` and `make approve VERSION=<n> CONDITIONS="..."` run those two steps as the validator.

`make demo-m6` runs the whole approval gate live. Model v1 is the newest `artifacts/v<N>` with `model.joblib`, and v1b is a retrain of the same dataset with the next seed, which the demo trains unless one exists. After emptying the inventory it submits, validates and approves both versions, and promotes v1 to champion with the first-model exemption. The scorer, which loads a model only after downloading it from `registry-api` and checking its sha256 and its 100 golden vectors, decides dev-world sim-days 1 to 3 with v1. Then:

1. The validator promotes v1b to shadow. The demo replays days 4 to 6, and `rg-wb compare-shadow` compares the two models over those 3 sim-days, the shadow period Tier 1 requires.
2. Days 7 to 9 replay at 1,000 payments a second, and 10 s in the validator promotes v1b to champion. `rg-load collect` checks that every payment got exactly one decision, from v1 or v1b, and that no rules-only decision fell between two model decisions.
3. The demo plants a copy of v1b with one corrupted byte as an approved shadow, skipping the workbench. The scorer refuses it on its sha256, logs the refusal and counts it in `railguard_model_refused_total`, and v1b keeps deciding.
4. It stops `registry-api` and restarts the scorer, which gives up after 6 attempts (about 31 s) and decides day 10 by rules only, while R005 holds every payment of $3,000 or more. Once `registry-api` is back, the scorer's next sync loads v1b again.

On this laptop the demo took 18.5 minutes and 6.9 GB of memory at peak, 6.5 minutes of it to train v1b. In a fresh clone, which first generates the world and trains both models, `make bootstrap demo-m6` took 27 minutes. `make promote VERSION=<n> MODE=shadow` (or `MODE=champion`) and `make retire VERSION=<n>` run those steps as the validator, and [ADR-007](docs/adr/007-registry-api.md) and [ADR-012](docs/adr/012-rules-only-fail-safe.md) explain the registry and the rules-only fail-safe.

One person plays both roles in this project: Anirud is `anirud.dev`, who trains and submits models, and also `anirud.validator`, who validates and approves them. The point is the mechanism: the code enforces the separation a bank would require. The workbench refuses to validate, approve or reject a version as its developer, or to close a finding on it, and it accepts only the two configured identities, spelled exactly. Every change to the inventory writes a row to an audit log that a Postgres trigger keeps append-only. The workflow is modelled on OSFI E-23's expectations for model risk management; no bank or regulator has reviewed it.

`make demo-m1` replays two sim-days at 600x while decisions print as they arrive, then shows that re-sent payments add no decisions and malformed messages land on the dead-letter topic. `make e2e` first empties the same inventory, then runs the end-to-end count checks on a fresh 3-day world, then plants a tampered artifact and an unapproved version as champions and checks that the scorer refuses both. `make down` stops the stack, and `make reset` also deletes its data.

## Load testing

`make demo-m7` runs the load harness against the running stack: it generates a fresh dev world, replays it at 1,000 payments a second for 120 s with `rg-load run`, prints the end-to-end and in-service latency next to spec §9.7's targets, and checks that no decision was lost or duplicated and that each panel of the runtime Grafana dashboard (`http://127.0.0.1:3000/d/railguard-runtime`) has data, except "DLQ rate" and "Duplicates dropped", which may show only zeros on a clean run (demo-m7 exempts them). Like `make load`, it refuses to run on battery power. `make load` runs the logged profiles (`steady-500`, `steady-1000` and `step`, three runs each, about 70 minutes as measured at 2901c1e, up to about 3 hours if the step test runs to 5,000/s; plug the laptop in and leave it idle). `make e2e-kill` SIGKILLs the scorer mid-replay: seed 1796908329, 56,496 payments, 0 lost and 0 duplicates (synthetic data, measured on one Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, commit 8eb2a69). Methods, profiles and results are in [bench/README.md](bench/README.md), and [ADR-013](docs/adr/013-load-measurement.md) records how latency is measured.

Synthetic data, measured on one Apple M5 Pro laptop (Colima, 8 CPUs, 10 GiB) at commit 2901c1e, full world, profiles `steady-500` and `steady-1000` (10 minutes each, three runs): the scorer decided every payment exactly once at 500 and 1,000 a second. The in-service p99 was 0.075 ms at the median `steady-1000` run, under the 5 ms target. The end-to-end p99 was not under 100 ms: 266 ms at 500 a second and a median of 4,240 ms at 1,000 a second, over three runs from 590 to 11,646 ms. That target is missed, and its cause isn't isolated (PROGRESS Open 9).

## Monitoring and the challenger loop

`rg-monitor` reads the scorer's decisions, shadow scores, labels and dead letters from Kafka into Postgres. When a sim-day closes, it computes the metrics in spec §11.2 for the champion and any shadow: score PSI, feature CSI, hold rate and early recall (the share of fraud labels received so far, for payments 7 to 13 days old, whose payment was held). A breach opens a finding, and a HIGH one queues a retrain request in Postgres. `rg-train worker` claims it with `SKIP LOCKED`, waits for 50 new fraud labels or 10 sim-days, trains a challenger and submits it. [ADR-011](docs/adr/011-postgres-retrain-queue.md) explains the queue and records every M8 decision.

`make demo` tells spec §11.5's drift story on the full 130-day world, one sim-day at a time from day 85, and takes hours; `make demo-smoke` runs the same script on a smaller world in about 25 minutes. [docs/demo-script.md](docs/demo-script.md) walks through both.

The smoke run at commit 3bccc2f exited 0: the worker trained v2 on sim-day 87, the validator approved it, it shadowed for 3 closed days and became champion on day 90 with no lost or duplicate decision. It didn't help. Early recall fell from 0.461 to 0.006, because the challenger trains recent payments without a fraud label as legitimate, and in this world account age counts calendar days, which forces that choice (ADR-011). The full run from a clean clone at commit 0729937 exited 0 after 3 hours 6 minutes. The structuring drift started on sim-day 100, the first HIGH early-recall finding opened on day 109, v2 was trained on day 115 and became champion on day 118, and early recall rose from 0.133 to 0.261 with no lost or duplicate decision across the swap. Since then the challenger trains on features.v2, which caps account age at 14 days ([ADR-014](docs/adr/014-stationary-account-age.md)). The full run at commit 9141cf0 followed the same timeline, and ground-truth structuring recall rose from 0.152 before the swap to 0.972 after it, against 0.157 to 0.188 before. Synthetic data, measured on one Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB).

## Status

Milestones M0 (bootstrap), M1 (walking skeleton), M2 (realistic synthetic world), M3 (fraud model v1, offline), M4 (online scoring), M5 (validation workbench), M6 (approval gate and registry) and M7 (load and observability) are done. M8 (monitoring and the challenger loop) is done: the full drift demo runs unattended from a clean clone. The scorer computes the model's 25 features as payments stream in, in two Kafka Streams hops (one keyed by creditor, one by debtor, [ADR-010](docs/adr/010-two-hop-topology.md)), and gets the same values as the Python reference. It scores each payment with the ONNX model, its calibration table and its hold and block thresholds, applies rules R001 to R004, and gives up to three reasons for each hold or block. It takes its champion and shadow only from `registry-api`, and only versions the validator approved and promoted. With no champion it decides by rules only, and the R005 fail-safe holds every payment of $3,000 or more.

Model v1 results, out-of-time on the test days (sim-days 49 to 55) of the synthetic full world, with 95% day-block bootstrap intervals:

| Model | PR-AUC | Recall at its hold threshold | Precision | Hold rate |
| --- | --- | --- | --- | --- |
| Gradient-boosted trees (champion) | 0.440 [0.319, 0.487] | 95.7% | 13.7% | 0.21% |
| Logistic regression | 0.096 [0.018, 0.219] | 80.8% | 9.0% | 0.27% |
| Rules only (R001 to R004) | 0.0005 [0.0001, 0.004] | 7.4% | 0.24% | 0.92% |

These are results on synthetic data, and the fraud follows the simulator's injectors. Most fraud in the test days is mule-ring forwarding (893 of 948 true fraud payments), which in this world moves money within minutes of receiving it, so a model can learn it far more easily than real fraud. The numbers show the pipeline works and that the champion beats both baselines on the same days; they say nothing about performance on real payments. [ADR-006](docs/adr/006-synthetic-data-only.md) explains why all data is synthetic and what that limits. See [PROGRESS.md](PROGRESS.md) for the build log.

M4 results, on the synthetic dev world (`make demo-m4`, seed 20270202, model v5, a fresh scorer replaying sim-days 1 to 7):

| | Decisions | Allow | Hold | Block |
| --- | --- | --- | --- | --- |
| Day 7 | 14,388 | 90.41% | 9.59% | 0 |
| Days 1 to 7 | 127,483 | 72.63% | 27.36% | 6 |

The hold rate is far above the 0.21% the model holds on the full world's test days because this world is only a week old. Every account and payee is young against a model trained on weeks of history, so the most common reasons are YOUNG_PAYEE and YOUNG_ACCOUNT. With 6 partitions at 1,000 payments a second, 10 of 50,000 payments had a feature different from the reference, and no decision changed. End-to-end latency at that rate was 245 ms at p50 and 1,317 ms at p99 on this laptop, far over the 100 ms p99 target. M7 measured it properly; see Load testing above.

M5 results, from the validation report of model v6 (`make demo-m5` on 4 Dec 2026; validation run 1). Model v6 is v5 retrained with `model.joblib` saved, on the same dataset (sha256 `4a21b2f5...`). The workbench rebuilt that dataset with the same hash, and every number it recomputed matched the developer's `eval.json` to 1e-6, so the M3 table above is also the workbench's. The run's result is PASS: 17 tests passed, 4 warned, and FAIR-001 is not applicable because the synthetic data has no protected attributes.

| Test | What it measures | Value | Rule |
| --- | --- | --- | --- |
| PERF-001 | Champion PR-AUC [95% day-block bootstrap interval] | 0.440 [0.319, 0.487] | lower bound above the rules-only PR-AUC, 0.0005 |
| PERF-002 | Champion recall at the rules-only hold rate (0.92%) | 99.05% | at least the rules' recall, 7.36% |
| PERF-003 | Champion PR-AUC interval against logistic regression | upper bound 0.487 | not entirely below logistic regression's 0.096 |
| CAL-001 | Calibration slope and intercept (logit scale) | 0.997 and −0.073 | slope in [0.8, 1.2], intercept within ±0.5 |
| PAR-001 | ONNX against scikit-learn, largest difference | 1.55e-6 | fail above 1e-5 |
| PAR-002 | Java scorer against Python on 100 golden vectors | 0.0 | fail above 1e-5 |
| OPS-001 | In-process scoring latency p99, 100,000 calls | 0.014 ms | warn above 2 ms |
| EXPL-002 | Share of a held payment's reason codes among its top 3 SHAP features | 12.8% | warn below 60% |

The four warnings each opened a MEDIUM finding, and none of them blocks approval:

- STAB-002: the account-age features drift between the training days (15 to 41) and the test days (49 to 55), with a CSI of 8.18 for `cdt_age_days` and 6.14 for `dbt_age_days`. An account's age counts from the first time the run sees it, and most accounts exist from the first sim-day, so nearly every account is older on the test days. features.v2 caps both ages at 14 days to remove this drift; models trained since ADR-014 use it.
- ROB-001: flipping `is_round_amount` on every test payment changes the held status of 65.9 times as many payments as were held, against a limit of 5%, and flipping `is_night` changes 1.4 times as many.
- ROB-002: 6 features have partial dependence against their `expected_direction` in `features.v1.yaml`, among them `amount_log` and `dbt_out_count_1h`.
- EXPL-002: of the 2,000 held test payments sampled, 835 have no model reason code at all, and each of those scores 0.

The validator approved v6 with the condition "Daily monitoring (Tier 1); revalidate by sim-day 175." These results come from synthetic data and validate the mechanism, not a model fit for real payments.

M6 results, from `make demo-m6` on 8 Dec 2026 (dev-world seed 1796759022). v1 is model v6, and v1b is v7, trained on v6's dataset with seed 20270105; v7 scores PR-AUC 0.446 [0.330, 0.497] on the full world's test days against v6's 0.440. Both passed validation with the same four warnings.

| Step | Payments | Decided by |
| --- | --- | --- |
| Days 1 to 3, v6 champion | 56,770 | v6 |
| Days 4 to 6, v7 in shadow | 54,950 | v6, with v7 scoring every payment in shadow |
| Days 7 to 9 at 1,000 a second, v7 promoted 10 s in | 52,774 | v6 (13,778), then v7 (38,996) |
| Day 10, registry-api stopped and the scorer restarted | 18,718 | rules only |

Every step decided every payment exactly once. Across the swap no rules-only decision fell between two model decisions, the longest pause between consecutive decisions was 29 ms, and end-to-end latency was 194 ms at p50 and 264 ms at most. Over the 3 shadow days the two models agreed on 92.0% of payments, and v6 held 27.1% of them against v7's 22.3%. The scorer refused the planted copy, v8, with the log line "refused fraud_gbm v8: sha256: artifact hashes to 4fc64576..., inventory says d771db40...", and `railguard_model_refused_total{reason="sha256"}` went from 0 to 1 while v7 kept deciding. On day 10, rules only, R005 held all 3,240 payments of $3,000 or more and fired on none below, for a hold rate of 19.9%; in the clean-clone run of the same script the scorer took its model back 31 s after registry-api started again (PROGRESS, M6 entry). The hold rates are high because the dev world is only days old (see the M4 results), and like every number here they describe the simulator, not real payments.
