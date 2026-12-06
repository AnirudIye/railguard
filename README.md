# Railguard

Railguard is a portfolio project with two halves. The first is a simulated real-time fraud scorer for Canadian instant payments, the bank's first line of defence. The second is a model validation workbench, the second line, which must approve every model version before the scorer will load it. Everything runs on one laptop.

**All data in this project is synthetic.** Railguard has never used real bank data or real customers, and it is not used in production.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/) and Java 21 (Eclipse Temurin). With Colima, keep the repo under your home folder, because Colima only shares that folder with Docker.

```bash
make bootstrap
make demo-m2
```

`make demo-m2` takes about a minute once the Docker images are pulled:

1. It generates a 30-day synthetic world of 10,000 retail and business accounts, with account takeover, APP scams and mule rings injected, and fraud reports that arrive late or never.
2. It writes the data report (`report.html`) and opens it.
3. It prints the rules-only baseline (rules R001 to R004) on payments whose labels have had 30 days to arrive. Next to it, and labelled as ground truth, it prints what those labels miss.
4. It replays two sim-days of payments and fraud reports through Kafka into the Java scorer and checks that every payment gets a decision.

`make demo-m3` trains the fraud model and needs no Docker. It generates the full 120-day world (about 23 million payments; skipped if `data/runs/full` already matches `sim/configs/full.yaml`), then runs `rg-train run` as of sim-day 85. That builds the dataset from payments whose labels have had 30 days to arrive, runs a seeded 30-trial search, calibrates the model and sets its hold and block thresholds on the validation days, scores both baselines, and evaluates all three on the test days. It exports the model to ONNX, checks that onnxruntime and scikit-learn agree within 1e-5, writes everything to a new `artifacts/v<N>/` and opens the evaluation report. It takes about 7 minutes and 9 GB of memory once the world exists. `make train` does the same without opening the report.

`make demo-m4` scores payments live with the model. It takes the newest `artifacts/v<N>` (running `make demo-m3` first if there is none), starts the stack with that version mounted, and checks that the scorer loaded it. Then it generates the dev world, replays sim-days 1 to 7 through Kafka at full speed, and checks that every payment got a decision from that model version. It prints 20 decisions from day 7 with their scores and reasons, and the decision mix. It takes about 3 minutes once a model exists.

`make demo-m5` runs the second line on the full world. It empties the model inventory by stopping Postgres and the object store and deleting only their two volumes. Those volumes belong to the compose project `railguard`, which every clone on this machine shares, so running the demo in one clone also empties the inventory of any other. As the developer, `anirud.dev`, it registers `fraud_gbm` and submits the newest `artifacts/v<N>` that has `model.joblib`, running `make demo-m3` first if there is none. As the validator, `anirud.validator`, it runs `rg-wb validate`, which doesn't trust the developer's `eval.json`: the workbench rebuilds the dataset from the world and checks its sha256, rescores the test days with the ONNX model, rebuilds both baselines, and recomputes every number, which must match `eval.json` to 1e-6. It then runs the 22 tests that Tier 1 requires, opens a finding for every warning or failure, and writes the validation report, which the demo opens (set `DEMO_NO_OPEN=1` to skip that). The workbench refuses the developer's attempt to approve their own version, the validator approves it with conditions, and the demo prints the audit trail. Once a model exists it takes about 4 minutes, and the validation peaked at 9.2 GB of memory. In a fresh clone, which first generates the world and trains a model, `make bootstrap demo-m5` took 12 minutes. `make validate VERSION=<n>` and `make approve VERSION=<n> CONDITIONS="..."` run those two steps as the validator.

One person plays both roles in this project: Anirud is `anirud.dev`, who trains and submits models, and also `anirud.validator`, who validates and approves them. The point is the mechanism: the code enforces the separation a bank would require. The workbench refuses to validate, approve or reject a version as its developer, or to close a finding on it, and it accepts only the two configured identities, spelled exactly. Every change to the inventory writes a row to an audit log that a Postgres trigger keeps append-only. The workflow is modelled on OSFI E-23's expectations for model risk management; no bank or regulator has reviewed it.

`make demo-m1` replays two sim-days at 600x while decisions print as they arrive, then shows that re-sent payments add no decisions and malformed messages land on the dead-letter topic. `make e2e` runs the end-to-end count checks on a fresh 3-day world. `make down` stops the stack, and `make reset` also deletes its data.

## Status

Milestones M0 (bootstrap), M1 (walking skeleton), M2 (realistic synthetic world), M3 (fraud model v1, offline), M4 (online scoring) and M5 (validation workbench) are done. The scorer computes the model's 25 features as payments stream in, in two Kafka Streams hops (one keyed by creditor, one by debtor, [ADR-010](docs/adr/010-two-hop-topology.md)), and gets the same values as the Python reference. It scores each payment with the ONNX model, its calibration table and its hold and block thresholds, applies rules R001 to R004, and gives up to three reasons for each hold or block. If no model loads, it decides with the rules and the R005 fail-safe, which holds every payment of $3,000 or more.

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

The hold rate is far above the 0.21% the model holds on the full world's test days because this world is only a week old. Every account and payee is young against a model trained on weeks of history, so the most common reasons are YOUNG_PAYEE and YOUNG_ACCOUNT. With 6 partitions at 1,000 payments a second, 10 of 50,000 payments had a feature different from the reference, and no decision changed. End-to-end latency at that rate was 245 ms at p50 and 1,317 ms at p99 on this laptop, far over the 100 ms p99 target. The load test in M7 measures it properly.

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

- STAB-002: the account-age features drift between the training days (15 to 41) and the test days (49 to 55), with a CSI of 8.18 for `cdt_age_days` and 6.14 for `dbt_age_days`. An account's age counts from the first time the run sees it, and most accounts exist from the first sim-day, so nearly every account is older on the test days.
- ROB-001: flipping `is_round_amount` on every test payment changes the held status of 65.9 times as many payments as were held, against a limit of 5%, and flipping `is_night` changes 1.4 times as many.
- ROB-002: 6 features have partial dependence against their `expected_direction` in `features.v1.yaml`, among them `amount_log` and `dbt_out_count_1h`.
- EXPL-002: of the 2,000 held test payments sampled, 835 have no model reason code at all, and each of those scores 0.

The validator approved v6 with the condition "Daily monitoring (Tier 1); revalidate by sim-day 175." These results come from synthetic data and validate the mechanism, not a model fit for real payments.
