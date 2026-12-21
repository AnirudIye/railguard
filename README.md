# Railguard

Railguard is a portfolio project with two halves. The first is a simulated real-time fraud scorer for Canadian instant payments, a bank's first line of defence. The second is a model validation workbench, the second line, which must approve every model version before the scorer will load it. A monitor watches live decisions, detects drift and drives a challenger model through validation, shadow mode and promotion. The workflow is modelled on OSFI E-23's expectations for model risk management; no bank or regulator has reviewed it. Everything runs on one laptop.

**All payments data in this project is synthetic.** Railguard has never scored a real payment or used data from a bank or its customers, and nobody uses it in production. Every detection number below comes from a simulator whose fraud follows rules the simulator wrote, so it shows that the pipeline works, not how a model would do on real payments ([ADR-006](docs/adr/006-synthetic-data-only.md)).

## Architecture

```text
rg-sim ──pacs.008 XML──▶ Kafka ──▶ scorer (Java, Kafka Streams, ONNX) ──▶ decisions, shadow scores
  │ labels                              ▲ approved models only                     │
  ▼                                     │                                          ▼
world folder ──▶ rg-train ──submit──▶ inventory (Postgres + SeaweedFS) ◀── rg-monitor ── retrain queue
                                        ▲              │                                    │
                         rg-wb validate, approve,      └──▶ registry-api                    ▼
                         promote (the validator)                                  rg-train worker
```

- `rg-sim` generates a synthetic world of accounts and payments with account takeover, APP scams, mule rings and structuring, and fraud reports that arrive late or never. It replays the world into Kafka as ISO 20022 pacs.008 messages.
- The scorer (`java/scorer`) validates each message against the XSD, drops duplicates by UETR, computes 25 features in two Kafka Streams hops (one keyed by creditor, one by debtor; [ADR-010](docs/adr/010-two-hop-topology.md)), scores the payment with an ONNX gradient-boosted model and its calibration table, applies rules R001 to R004, and gives up to three reasons for each hold or block. It runs exactly-once ([ADR-008](docs/adr/008-exactly-once-and-uetr-dedupe.md)).
- `rg-train` builds a dataset from payments whose labels have had 30 days to arrive, trains, calibrates and sets thresholds, scores two baselines, and exports to ONNX.
- `rg-wb`, the workbench, rebuilds the dataset itself, recomputes every number the developer reported, runs the Tier 1 test suite and writes a validation report. It refuses to let a model's developer validate or approve it, and every inventory change writes an append-only audit row.
- `registry-api` serves the scorer only versions the validator approved and promoted. The scorer checks each model's sha256 and 100 golden vectors before loading it, and with no champion it decides by rules only, holding every payment of $3,000 or more ([ADR-007](docs/adr/007-registry-api.md), [ADR-012](docs/adr/012-rules-only-fail-safe.md)).
- `rg-monitor` logs decisions and labels into Postgres, computes drift and early recall at each simulated day's close, and queues a retrain when a HIGH finding opens. `rg-train worker` claims the request, trains a challenger and submits it ([ADR-011](docs/adr/011-postgres-retrain-queue.md)).

The same services run on Docker Compose (`deploy/compose`) and on a local kind cluster from the Helm chart `deploy/helm/railguard` ([ADR-015](docs/adr/015-kubernetes.md)). [RAILGUARD_SPEC.md](RAILGUARD_SPEC.md) is the full specification, and `docs/adr` holds decisions 001 to 015.

## How to run

You need Docker, [uv](https://docs.astral.sh/uv/) and Java 21 (Eclipse Temurin); the kind cluster also needs kind, kubectl and Helm 3 (`brew install kind kubernetes-cli helm@3`). With Colima, keep the clone under your home folder, because Colima shares only that folder with Docker. For PDF validation reports, install pango (`brew install pango`) and run `rg-wb` through `make`. [docs/runbook.md](docs/runbook.md) covers starting, stopping and resetting both stacks, and the failures this project has hit.

### Compose

```bash
make bootstrap
make up
make demo-m2
```

`make up` starts the stack, and `make down` stops it and keeps its data. Several demos empty the model inventory first, in volumes that every clone on the machine shares; the runbook lists which.

| Command | What it shows | Time on this laptop |
| --- | --- | --- |
| `make demo-m1` | Replay, decisions, duplicates dropped, malformed messages on the dead-letter topic | not logged |
| `make demo-m2` | A 30-day world, its data report, the rules-only baseline next to ground truth | about 1 minute |
| `make demo-m3` | The 120-day world, training, both baselines, ONNX export (no Docker) | about 7 minutes |
| `make demo-m4` | The model scoring live through the approval gate | about 5 minutes |
| `make demo-m5` | Validation, the self-approval refusal, approval with conditions, the audit trail | about 4 minutes |
| `make demo-m6` | Shadow mode, a champion swap under load, a tampered artifact refused, the rules-only fail-safe | 18.5 minutes |
| `make demo-m7` | A 120 s load run against the latency targets, and the Grafana dashboard | not logged |
| `make demo-smoke` | The drift story on a small world | about 35 minutes |
| `caffeinate -is make demo` | The full drift story ([docs/demo-script.md](docs/demo-script.md)) | 3 hours 16 minutes |

`make e2e` and `make e2e-kill` are the end-to-end and kill tests, about 10 minutes each. `make load` runs the logged load profiles ([bench/README.md](bench/README.md)).

### Kind

```bash
make down
make k8s-demo
make k8s-down
```

`make k8s-demo` creates the cluster if it doesn't exist (`make k8s-up`), replays about 145,000 payments at 1,000 a second, rolls the scorer to a new image tag 20 s in, and fails on any lost or duplicate decision. The compose stack and the cluster can't run together. `make k8s-down` deletes the cluster and its data.

## Results

Every number here is on synthetic data. Performance numbers were measured on one Apple M5 Pro laptop (15 cores, 24 GB) running Colima with 8 CPUs and 10 GiB, of which Docker sees 9.7 GiB, and say nothing about production scale. [PROGRESS.md](PROGRESS.md) has the full log behind each number.

### The synthetic world

The full world (`sim/configs/full.yaml`, seed 20270104, 120 sim-days, commit b552308) has 104,800 retail and business accounts, 23,089,767 payments and 8,310 fraud labels. Ground-truth fraud: 714 account-takeover payments from 208 incidents, 299 APP-scam payments from 147 incidents, 14,513 mule-ring payments and 114 structuring payments. `rg-sim report --strict` found all 12 of its checks within 20% of the configured values; the reported share for structuring was 0.474 against 0.5 configured. M8 extended the world to 130 days and strengthened its structuring drift (ADR-011, A1 and A4).

### Model v1 against both baselines

Out-of-time test days (sim-days 49 to 55) of the full world, model trained as of sim-day 85, commit 0d52bdf, with 95% day-block bootstrap intervals:

| Model | PR-AUC [95% CI] | Recall at its hold threshold | Precision | Hold rate |
| --- | --- | --- | --- | --- |
| Gradient-boosted trees (champion) | 0.440 [0.319, 0.487] | 95.7% | 13.7% | 0.21% |
| Logistic regression | 0.096 [0.018, 0.219] | 80.8% | 9.0% | 0.27% |
| Rules only (R001 to R004) | 0.0005 [0.0001, 0.004] | 7.4% | 0.24% | 0.92% |

The workbench rebuilt this dataset with the same sha256 and matched every number to 1e-6 (model v6, 4 Dec 2026). The champion's lead says little about real fraud: 893 of the 948 true fraud payments in the test days are mule-ring hops, which in this world forward money within minutes. In the 130-day world, v1 scored a test PR-AUC of 0.420 [0.385, 0.460] (commit 9141cf0).

### Feature parity

Single-partition feature parity is exact: on one partition the scorer computes all 25 features as the Python reference does, on a 3,394-payment fixture and a 50,000-payment dev-world slice (PROGRESS M4 entry). On 6 partitions at 1,000 payments a second, with the shipped defaults, 11 of the 50,000 payments (0.022%) had a feature different from the reference, under the 0.1% limit (commit 7f7a97e). The rate varies between runs: M7's latency sweeps gave 6, 20 and 4 payments off with the same settings (commits d2faa87, d0e6dcb and f2f6ace, before a scorer memory change; PROGRESS Open 9).

### The drift demo

`make demo` from a clean clone at commit 9141cf0 (19 Dec 2026, exit 0 after 11,775 s): structuring drift started on sim-day 100, the first HIGH early-recall finding opened on day 109, the retrain worker submitted v2 on day 115, and v2 went to shadow that day and became champion on day 118. Across the swap, days 118 and 119 had 322,157 decisions for 322,157 payments, none lost or duplicated. Early recall rose from 0.124 (v1, day 118) to 0.983 (v2, day 130), and ground-truth structuring recall from 0.152 (days 100 to 118) to 0.972 (days 119 to 130). v2 trains on features.v2, which caps account age at 14 days ([ADR-014](docs/adr/014-stationary-account-age.md)); the M8 run at 0729937, before that change, lifted structuring recall only from 0.157 to 0.188.

### Throughput and latency

From `make load` at commit 97cb5df, full world, three 10-minute runs per profile ([results](bench/results/2026-12-10-97cb5df-steady-1000.json)):

| Profile | Rate | End-to-end p50 | End-to-end p99 | In-service p99 | Lost | Duplicates |
| --- | --- | --- | --- | --- | --- | --- |
| `steady-500` | 500/s | 239 ms | 261 ms | 0.087 ms | 0 | 0 |
| `steady-1000` | 1,000/s | 242 ms | 341 ms | 0.085 ms | 0 | 0 |

Latency is the median run, and lost and duplicates add up all three runs. The three `steady-1000` runs gave p99s of 314, 341 and 353 ms. The in-service p99, the scorer's decide stage, meets the 5 ms target; the end-to-end p99 misses the 100 ms target (see Limitations). [bench/README.md](bench/README.md) explains the method, and [ADR-013](docs/adr/013-load-measurement.md) how latency is measured. At maximum replay speed the scorer decided 3,445 payments a second end to end on the dev world (PROGRESS M4 entry and Open 10), the only measure of its top rate.

Under the kill test, `make e2e-kill` killed the scorer mid-replay with SIGKILL: 56,496 payments, 0 lost and 0 duplicates (seed 1796908329, commit 8eb2a69).

### The rolling update on kind

A clean run of `make k8s-demo` (21 Dec 2026, commit 01eb125, rules only) rolled the scorer in 37.8 s while 145,946 payments replayed at 1,000 a second, with 0 lost and 0 duplicate decisions, an empty dead-letter topic and no scorer restarts; decisions paused for 3.1 s during the rollout. Three earlier passing runs (20 Dec, branch commit 4404fdb) gave the same counts, with rollouts of 37.9 to 43.7 s and pauses of 2.9 to 3.7 s, but ran while stray processes held most of the laptop's cores. The two tags are the same image, so the demo proves the rollout, not a code change ([ADR-015](docs/adr/015-kubernetes.md)).

## Limitations

These targets in the spec were missed, and the real numbers stand.

- End-to-end latency: spec §9.7 asks for a p99 of 100 ms or less at a sustained 1,000 payments a second. The scorer reached 341 ms at the median `steady-1000` run and 261 ms at 500 a second (commit 97cb5df). Its two 100 ms reorder graces keep p50 near 240 ms, and no measured setting reached 100 ms while keeping feature mismatches under 0.1%. Closing the gap needs a decision on the graces, the topology or the target (PROGRESS Open 9).
- No throughput knee: the `step` profile stops at the first step whose p99 passes 250 ms. Every run stopped at the first step, 250 a second, with first-step p99s of 303, 343 and 302 ms (commit 97cb5df), so the test found no knee and the scorer's saturation rate is unmeasured. It is at least 1,000 a second, because `steady-1000` lost nothing. Anirud chose to keep the 250 ms limit and record "no knee" (PROGRESS Open 10).
- Reason codes: EXPL-002 asks that a held payment's reason codes agree with its top 3 SHAP features at least 60% of the time. Model v6 reached 12.8% on the full world, and 835 of the 2,000 held payments sampled had no model reason code at all. The warning doesn't block approval (PROGRESS Open 13).
- Cross-platform dataset hash: the workbench requires the dataset it rebuilds to hash exactly as training recorded. `log1p`'s last bit differs between macOS on Apple silicon and x86_64 Linux, so a model trained on one and validated on the other would fail that check. Whether the Linux arm64 containers on this laptop agree with macOS wasn't measured (PROGRESS Open 24).

Other limits: full-world validation also warns on STAB-002, ROB-001 and ROB-002 (PROGRESS Open 13); the kind cluster has no champion model, no Prometheus and no Grafana, and no CI job runs the chart check or the Kubernetes demo; the trainer worker is never enabled in the cluster. [docs/threat-model.md](docs/threat-model.md) lists each security control's remaining risk.

## A second model at Tier 2

The workbench also validates `credit_default`, a mortgage default model. It uses the only real data in the project: Freddie Mac's public sample of loans it bought from 1999 on. The model scores files of loans in a batch and never scores live, and `rg-wb promote` refuses to deploy it.

It's rated medium for materiality and medium for complexity, which makes it Tier 2. It gets the same suite and the same report as the fraud model, without the robustness and latency tests that Tier 1 adds. Two more tests don't apply, because they need the Java scorer. A scorecard is the champion and a gradient boosting model is the challenger. [ADR-016](docs/adr/016-credit-default-model.md) has the design, the data's terms and its limits.

`make demo-m10` trains and validates both versions. It needs files that only you can download, because Freddie Mac asks you to sign in and accept its terms. The results aren't in this README, because the terms limit how they can be published.

## Status

Milestones M0 to M8 are done: bootstrap, the walking skeleton, the synthetic world, the offline model, online scoring, the validation workbench, the approval gate and registry, load and observability, and monitoring with the challenger loop. M9 (Kubernetes and final polish) is done: the Helm chart and kind cluster, the rolling-update demo, CI green on `main`, the runbook and threat model, and the definition-of-done run with the full demo from a clean clone (PROGRESS has the final summary). M10 adds a second, lower-tier model to the workbench: a mortgage default model trained on Freddie Mac loan data, for batch use only (see [A second model at Tier 2](#a-second-model-at-tier-2)). [PROGRESS.md](PROGRESS.md) is the build log.
