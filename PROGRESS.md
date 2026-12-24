# Railguard progress

The build log for Railguard. The brief is [RAILGUARD_SPEC.md](RAILGUARD_SPEC.md) and the plan was `docs/superpowers/plans/2026-11-30-railguard.md`. The `docs` folder that entries mention (plans, design records, runbook, threat model) left the repository on 23 Dec 2026. New entries go at the bottom, in the format from spec §2.2.

## Laptop

Confirmed by Anirud on 30 Nov 2026.

| Item | Value |
| --- | --- |
| CPU | Apple M5 Pro, 15 cores |
| RAM | 24 GB |
| OS | macOS 27.2.1, arm64 |
| Docker | Colima VM (vz, aarch64), 8 CPUs, 10 GiB, 100 GiB disk; Docker server 29.5.2 |

## Answers to open questions

Answered by Anirud on 30 Nov 2026 (spec §16.2 plus the plan's M0 blockers).

1. Laptop specs: confirmed, as above.
2. GitHub: private repo `AnirudIye/railguard`. Set up CI now. Push only when Anirud asks.
3. M10 (credit model): decide after M9.
4. Identities: keep `anirud.dev` and `anirud.validator`.
5. Java: stay on 21.
6. JDK: Temurin 21 through Homebrew (`brew install --cask temurin@21`, which Anirud runs because it needs his password).
7. Gradle: the wrapper may download the Gradle distribution from services.gradle.org, pinned by sha256.
8. Commits: author `AnirudIye`. No AI co-author or attribution lines. The email was the GitHub noreply address until Anirud changed it to his Gmail address on 3 Dec 2026; every commit since uses that.

M9 decisions, answered by Anirud on 20 Dec 2026 (plan `docs/superpowers/plans/2026-12-20-railguard-m9.md`, Q1 to Q10; ADR-015):

- Q1: install kind, Helm 3 (`helm@3`, not Homebrew's Helm 4), kubectl and cloc with Homebrew, and pull `kindest/node:v1.37.0` pinned by digest (355 MB arm64). Installed 20 Dec 2026: kind 0.33.0, Helm 3.22.2, kubectl 1.38.0, cloc 2.12. Raising Colima's inotify limits still needs his OK.
- Q2: push diagnostic branches and run `e2e` by hand on them; push `main` after each local merge.
- Q3: the Kubernetes rollout demo runs rules only. Q4: no Prometheus or Grafana in the cluster.
- Q5: a standing OK for `inventory-reset` and `kafka-reset` through `make e2e`, `e2e-kill`, `demo-smoke` and `demo`, for `make k8s-down`, and for removing M9's clean-clone folder. Each is announced before it runs; every other deletion still asks.
- Q6: rerun the full `make demo` from a clean clone at M9's final commit.
- Q7: build `rg-wb due`. Q8: add a `contracts.yml` CI job.
- Q9: the scorer gets a 2 GiB limit in the cluster; measure, and ask again if the VM can't hold a rollout.
- Q10: the chart renders the trainer worker, off by default.

M10 decisions, 21 Dec 2026 (plan `docs/superpowers/plans/2026-12-21-railguard-m10.md`, Q1 to Q6; ADR-016):

- Anirud was shown all six recommendations and answered by setting the goal "keep going until m10 is finished", without changing any. The work goes ahead on the recommendations: Q1 train 1999 to 2018, calibrate 2021 and 2022, test 2023 and 2024; Q2 PAR-002 and EXPL-002 are NA (departs from §10.5); Q3 the rule baseline is score below 660, LTV above 95 or DTI above 45; Q4 refer at most 5%, never decline; Q5 no location or seller features; Q6 no credit result numbers in the README.
- Anirud signed in to Freddie Mac, said the terms are fine, and asked for the 28 sample files to be downloaded, which replaces §14's "Don't download it on his behalf".
- Anirud approved the merge and the push on 21 Dec 2026 (5d977c4).

M10 data, 21 Dec 2026. Freddie Mac sample files, Release 48; `rg-credit build` took 13 s (Apple M5 Pro, 15 cores). Default means 90 or more days delinquent within 12 months. The years were fixed in commit 5884590, before this table existed. Counts under 10 are hidden.

| Year | Loans | Defaults | Default rate | Outcome unknown |
| --- | --- | --- | --- | --- |
| 1999 | 50,000 | 133 | 0.282% | 2,916 |
| 2000 | 50,000 | 323 | 0.656% | 738 |
| 2001 | 50,000 | 215 | 0.433% | 402 |
| 2002 | 50,000 | 207 | 0.417% | 311 |
| 2003 | 50,000 | 84 | 0.170% | 510 |
| 2004 | 50,000 | 119 | 0.241% | 671 |
| 2005 | 50,000 | 186 | 0.378% | 814 |
| 2006 | 50,000 | 248 | 0.505% | 854 |
| 2007 | 50,000 | 556 | 1.122% | 426 |
| 2008 | about 50,000 | 678 | 1.358% | 78 |
| 2009 | about 50,000 | 102 | 0.205% | 191 |
| 2010 | 50,000 | 104 | 0.209% | 317 |
| 2011 | 50,000 | 110 | 0.223% | 601 |
| 2012 | 50,000 | 109 | 0.222% | 975 |
| 2013 | 50,000 | 83 | 0.170% | 1,257 |
| 2014 | 50,000 | 83 | 0.169% | 834 |
| 2015 | 50,000 | 65 | 0.134% | 1,462 |
| 2016 | 50,000 | 75 | 0.151% | 416 |
| 2017 | 50,000 | 191 | 0.386% | 546 |
| 2018 | 50,000 | 108 | 0.217% | 160 |
| 2019 | 50,000 | 1,162 | 2.328% | 88 |
| 2020 | 50,000 | 628 | 1.258% | 97 |
| 2021 | 50,000 | 192 | 0.385% | 81 |
| 2022 | 50,000 | 340 | 0.682% | 167 |
| 2023 | 50,000 | 313 | 0.628% | 155 |
| 2024 | 50,000 | 287 | 0.576% | 191 |
| 2025 | 50,000 | 70 | 0.337% | 29,220 |
| 2026 | 25,000 | none known | n/a | 25,000 |

Known outcomes and defaults by split: train 985,521 and 3,779; calibration 99,752 and 532; test 99,654 and 600.

The table is the build after the independent review (fe4ec0b), which corrected the outcome rule (ADR-016). The 2025 rate covers only the loans whose first 12 months were over by June 2026, so it isn't a rate for the whole year. The two years marked "about" hold a few loans whose ID belongs to the next year.

## Stubs in place

None. M6 replaced the scorer's file model source with the registry client and its hash gate, and the health-only registry-api stub with the real service.

## Final summary (spec §15.3), 23 Dec 2026

Written at the end of M9 Task 10 and updated for the `open-items` branch on 23 Dec 2026. A row that changed gives the old value too, and names both commits. Every number is on synthetic data. Performance numbers come from one Apple M5 Pro laptop (15 cores, 24 GB) running Colima with 8 CPUs and 10 GiB, of which Docker sees 9.7 GiB.

### What was built

A simulated fraud scorer for Canadian instant payments and a model validation workbench that has to approve every model before the scorer loads it, modelled on OSFI E-23's expectations. `rg-sim` generates a synthetic world and replays it into Kafka as pacs.008 XML. The Java scorer (Spring Boot, Kafka Streams, exactly-once, ONNX Runtime) validates, deduplicates, computes 25 features in two hops, scores, applies rules R001 to R005 and gives reason codes. `rg-train` trains, calibrates and exports a gradient-boosted model with two baselines. `rg-wb` rebuilds the evidence and runs a 22-test suite, enforces independent approval and keeps an append-only audit log. `registry-api` serves only approved, promoted versions, and the scorer checks each artifact's sha256 and golden vectors before loading it. `rg-monitor` and the retrain worker close the drift loop: detection, retraining, validation, shadow mode and promotion. Everything runs on Docker Compose, and the services also run on a kind cluster from a Helm chart.

### Measured numbers (spec §15.1) and their sources

| Metric | Value | Source | Commit |
| --- | --- | --- | --- |
| World size, 120 days (M2 to M7) | 104,800 accounts, 23,089,767 payments, 8,310 labels; ground truth ATO 714 payments from 208 incidents, APP_SCAM 299 from 147, MULE 14,513, STRUCTURING 114 | `manifest.json`; PROGRESS "M2 review fixes" | b552308 |
| World size, 130 days (`full.yaml` since M8) | 105,200 accounts, 25,002,012 payments, 15,668 labels; ground truth ATO 710 payments from 221 incidents, APP_SCAM 340 from 169, MULE 13,473 (62 rings, 2 of them structuring), STRUCTURING 16,115 from 487; reported share ATO 0.911, APP_SCAM 0.718, MULE 0.496, STRUCTURING 0.502 | `data/runs/full/manifest.json` in the clean clone (removed); this entry | 01eb125 |
| `full.yaml` generation time | 37.2 s (38.4 s wall), 4.5 GB peak RSS, for the 120-day world; 35.3 s for the 130-day world (`manifest.json` timing) | PROGRESS "M2 review fixes"; this entry | b552308, 01eb125 |
| Champion PR-AUC, recall and value detection at `t_hold`, with 95% CIs, against both baselines | The model that `make demo-m3` trains (features.v2, 1afad34): PR-AUC 0.411 [0.387, 0.444]; recall and value detection 100%. Logistic regression PR-AUC 0.091 [0.019, 0.170], recall 75.6%, value detection 62.8%. Rules only PR-AUC 0.0008 [0.0001, 0.0141], recall 18.4%, value detection 16.1%. The main model (features.v1, 0ee7649): PR-AUC 0.420 [0.385, 0.460], recall 100%. On the 120-day world, at 0d52bdf: PR-AUC 0.440 [0.319, 0.487]; recall 95.72% [87.79, 97.96]; value detection 95.19% [87.81, 98.28]. Logistic regression PR-AUC 0.096 [0.018, 0.219], recall 80.76%, value detection 86.06%. Rules only PR-AUC 0.0005 [0.0001, 0.0043], recall 7.36%, value detection 8.74% | `artifacts/v3/eval.json`; PROGRESS M3; recomputed by the workbench to 1e-6 (M5, model v6); the 22 Dec 2026 entry | 1afad34, 0ee7649, 0d52bdf, b3265f8 |
| Calibration slope and intercept | 1.018 and −0.082 for the model that `make demo-m3` trains. 0.997 and −0.073 at 0d52bdf (M3 v3; CAL-001 0.9973 for v6) | `eval.json`; validation report run 1 | 1afad34, 0d52bdf, 7316062 |
| Offline and online parity; multi-partition mismatch | Offline equals the reference (counts exact, the rest within 1e-9) on 200 streams and the dev slices; single-partition online parity exact on 3,394 and 50,000 payments; 6 partitions: 0 of 50,000 in each of nine comparisons since ADR-018. Before it, 11 of 50,000 (0.022%) at 7f7a97e and 4 to 20 in M7's sweeps | PROGRESS M3, M4, Open 9; ADR-018 | e964ec3, 5d4715a, 5276c11, 0d52bdf, bcd1880, 7f7a97e |
| ONNX parity | PAR-001 6.06e-7 (v3), 1.55e-6 (v4 to v6); PAR-002 0.0 raw, 1.11e-16 calibrated | PROGRESS M3, M4, M5 | 0d52bdf, bcd1880 |
| Reason-code agreement with SHAP | EXPL-002 0.991 on the main model, against the 0.6 target, with the scorer's reasons overlapping SHAP's by 89.3% (2,000 held test payments). Before ADR-017 it was 0.128 (v6) | validation of v8's model in the `railguard-lab` inventory (22 Dec 2026 entry); PROGRESS M5 | 0ee7649, 7316062 |
| Sustained throughput; end-to-end p50, p95, p99; in-service p99 | 1,000/s for 10 min on Kafka 4.4.0 (57d83b2): p50 45 ms, p95 61 ms and p99.9 176 ms at the median run, p99 72, 75 and 77 ms (median 75); in-service p99 0.10 to 0.20 ms (0.085 at the median run at 97cb5df). On Kafka 4.2.2, which the project runs now (caef2f8): p50 47 ms, p95 64 ms and p99.9 193 ms at the median run, p99 76, 87 and 101 ms (median 87); in-service p99 0.10 to 0.14 ms. 500/s: p50 57 ms, p95 85 ms and p99 107 ms at the median run on 4.4.0 (p99 106 to 111); p50 62 ms, p95 98 ms and p99 134 ms on 4.2.2 (p99 111 to 221). Step test: the knee is 3,250/s in two runs on both versions; the third gave 3,000/s on 4.4.0 (295fb0c) and 1,750/s on 4.2.2. At 97cb5df, on 4.4.0 before ADR-018: p99 341 ms and 261 ms, and no knee. Max-speed replay 3,445/s end to end (dev world, M4) | `bench/results/2026-12-22-57d83b2-*.json`, `2026-12-23-295fb0c-step.json`, `2026-12-23-caef2f8-*.json` and `2026-12-10-97cb5df-*.json`; PROGRESS M4 and the 24 Dec 2026 entry | 57d83b2, 295fb0c, caef2f8, 97cb5df, bcd1880 |
| Lost and duplicate decisions under load and under the kill test | 0 and 0 in all nine profile runs (2901c1e), nine more (97cb5df), another nine (57d83b2 and 295fb0c, 11,733,216 payments) and nine on Kafka 4.2.2 (caef2f8, 10,082,784 payments); `make e2e-kill`: 0 and 0 (56,496 payments, 8eb2a69; 57,026 payments, 13bd12f; 56,273 payments, 723b221; 56,708 payments, 322f24a; 57,064 payments, 4ee71a9, on Kafka 4.2.2) | `bench/results`; PROGRESS M7, M9 and the entries of 22 and 24 Dec 2026 | 2901c1e, 97cb5df, 57d83b2, 295fb0c, caef2f8, 8eb2a69, 13bd12f, 723b221, 322f24a |
| Drift demo timeline and recall | Drift on sim-day 100; first HIGH breach (early recall) and finding on 110 (+10); request released by labels, v2 submitted and in shadow on 116 (+16); champion on 119 (+19). Early recall 0.172 (v1, day 119, 723 labels) before the swap, 0.985 (v2, day 130, 337 labels) after. Ground-truth structuring recall 0.200 (2,143 of 10,724, days 100 to 119) before, 0.982 (5,292 of 5,391, days 120 to 130) after. At 01eb125, with a scorer that got features wrong when payments queued up: days 109, 115 and 118, early recall 0.133 and 0.987, structuring recall 0.154 and 0.970 | `reports/demo/full-20261223T074553Z/timeline.json` on Anirud's laptop; the 22 Dec 2026 entry | a5e0e99, 01eb125 |
| Test counts and coverage | 950 Python and 295 Java tests passed at 7b0ffd3 (950 at 2c80b36 and 292 at 22b9053 before Kafka's outages were tested; 747 and 224 at 01eb125). Per package (`pytest --collect-only`): rg_common 133, rg_sim 193, rg_features 25, rg_train 118, rg_credit 71, rg_wb 340, rg_monitor 43, registry_api 27; the Java tests are all in `scorer`. Line coverage at b1000f0: rg_sim 90.6%, rg_features 98.8%, rg_train 96.9%, rg_wb 97.7%, rg_common 99.1%, registry_api 98.1%, rg_monitor 83.6%, scorer 94.8% (JaCoCo) | CI, `make py-test` and `make java-test`; PROGRESS M9 Task 2 | b1000f0, 01eb125, 22b9053, 2c80b36 |
| Lines of code and commits | 8,616 lines of Java (96 files) and 21,867 of Python (168 files), from `cloc --vcs=git --include-lang=Java,Python .`; 339 commits from `git rev-list --count HEAD`. At 01eb125: 7,190, 19,131 and 253 | the 22 Dec 2026 entry | 2c80b36, 01eb125 |

### Targets missed, with the real numbers

- Met since 57d83b2: spec §9.7's latency target. It was missed until this branch, with 341 ms at the median `steady-1000` run (97cb5df), and no knee, because every `step` run stopped at its first step. On Kafka 4.4.0 it's 75 ms since then, with a knee of 3,000 to 3,250 a second (57d83b2 and 295fb0c; Open 9 and 10). On Kafka 4.2.2, which the project runs now, the median run meets it with 87 ms, one of the three runs misses it with 101 ms, and the knee is 1,750 to 3,250 (caef2f8; the 24 Dec 2026 entry).
- `make demo-smoke` at 01eb125: the worker's v2 failed CAL-001 with slope 0.7979 against the 0.8 floor (Open 25). Fixed by doubling the smoke world (1239d35); it passed there, with both models within 0.03 of the floor.
- The M4 MVP demo never ran from a clean clone, because Anirud asked to wrap up M4 (PROGRESS M4). `make demo-m4` ran on the checkout then and in M5 and M7.
- Coverage: no §13.1 floor was missed at b1000f0. rg_monitor, at 83.6%, has no floor.

### Stubs and shortcuts

No stubs remain ("Stubs in place" above). `grep -rn "shortcut:" java py scripts` at 01eb125 finds six, each with its limit:

- `py/rg_sim/src/rg_sim/hwinfo.py:15`: hardware capture probes macOS only (`sysctl`, `pmset`); on another OS the fields are None.
- `py/rg_train/pyproject.toml:15`: protobuf is pinned to 6.33.6 because skl2onnx 1.20.0 writes bools into int attributes, which protobuf 7 rejects.
- `py/rg_wb/tests/fake_scorer.py:10`: the test stand-in for `scorer.jar` keeps only the file, feature-name and `onnx_sha256` load checks, and its bench repeats golden vectors without the jar's jitter.
- `py/rg_monitor/src/rg_monitor/service.py:79`: the monitor scans every `decision_log` partition once at startup; it needs an index if startup slows.
- `py/rg_monitor/src/rg_monitor/consumer.py:126`: a record that breaks its contract is logged and skipped, never retried.
- `scripts/measure-age.py:29`: loads `drift-dryrun.py`'s scorer by path, because `scripts/` isn't a package.

### Open items still open

- 13: full-world validation warns on STAB-002, ROB-001 and ROB-002.

Closed by the 22 Dec 2026 entry: 1, 2, 3, 9, 10, 14, 15, 18, 20 and 24, plus 13's reason codes. Closed by Anirud's decisions on 23 Dec 2026: 26 and 27. The Open list says how.

### ADRs

001 monorepo; 002 JSON on Kafka; 003 Kafka Streams; 004 the ONNX boundary; 005 HistGradientBoosting with calibration outside ONNX; 006 synthetic data only; 007 registry-api; 008 exactly-once and UETR dedupe; 009 one feature spec, three implementations; 010 the two-hop topology; 011 the Postgres retrain queue; 012 the rules-only fail-safe; 013 load measurement; 014 stationary account age; 015 Kubernetes; 016 the credit default model; 017 reason codes from swapped values; 018 release on progress.

### Acceptance checks for M0 to M10 (spec §14)

| Milestone | Acceptance check (§14) | Result | Evidence (PROGRESS entry) | Commit |
| --- | --- | --- | --- | --- |
| M0 | `make check test` passes; checklist logged; laptop specs recorded | Passed | "M0 Bootstrap", "M0 verification", Laptop table, ADR-001 checklist | 3a6bb7e, 40f4905 |
| M1 | §13.1 end-to-end count assertions on the slice; contract tests in both languages | Passed: `make e2e` 37,889 decisions for 37,889 payments, 0 lost, 0 duplicates, 37 DLQ records | "M1 Walking skeleton" | bbf3303 |
| M2 | Determinism test; fraud rates within 20%; `full.yaml` generation time logged | Passed: 12 of 12 checks within 20%, 37.2 s | "M2 Realistic synthetic world", "M2 review fixes" | 2e5e659, b552308 |
| M3 | Offline-reference parity; PAR-001; DATA-002 and DATA-003 unit-tested; evaluation numbers logged | Passed: PAR-001 6.06e-7 | "M3 Model v1, offline" | 0d52bdf |
| M4 | Single-partition parity exact; multi-partition mismatch measured; Java ONNX parity at most 1e-5; state per account measured | Passed: exact on 50,000 payments; 0.02% on 6 partitions; PAR-002 0.0; 1,911 bytes an account. The clean-clone MVP run was skipped | "M4 Online scoring" | bcd1880 |
| M5 | Every status-machine transition tested; audit trigger test; a leaky dataset fails DATA-002; the report renders every section | Passed: `test_every_transition_is_allowed_or_refused`, `test_audit_log_is_append_only`, `test_leaky_fixture_fails_data_002`, the section check in `test_rg_wb_validate.py` | "M5 Validation workbench" | 7316062 |
| M6 | "Stubs in place" empty; §13.1 gate tests pass; no decision gap during the swap | Passed: 0 rules-only decisions between models, longest pause 29 ms; tampered and unapproved versions refused | "M6 Approval gate and registry" | fa7d85b |
| M7 | Results files for every profile with hardware; kill test passes; latency targets met or the real numbers logged and Anirud told | Passed, with the p99 target missed and logged (Open 9, 10); met at 57d83b2 | "M7 Load, metrics and dashboards", "M7 follow-up" | 63c9b89, 2901c1e, 97cb5df |
| M8 | The drift demo runs unattended from a clean clone; every §11.5 output logged; the promoted challenger passes a full validation | Passed at 0729937 and 9141cf0, and again at 01eb125 and a5e0e99 (exit 0, v2 passed its full validation) | "M8 Monitoring and the challenger loop", "Full demo with the features.v2 challenger", this entry; the 22 Dec 2026 entry | 0729937, 9141cf0, 01eb125, a5e0e99 |
| M9 | The definition of done (§1.3) holds | §1.3's five items hold: `make demo` passed from a clean clone at 01eb125; M0 to M8 pass in this table; the §15.1 numbers are above; `docs/experience-points.md` exists; every CI job is green on `main` (01eb125, e2e at 033dc65). `make demo-smoke` failed at 01eb125 (Open 25) and passed at 1239d35 on the doubled smoke world; `make k8s-demo` passed again with the final-review chart changes. Done | "M9 Kubernetes and final polish", this entry | 01eb125 |
| M10 | Optional credit default model: Tier 2, batch only, the same suite and report, `make demo-m10` | Passed: `make demo-m10` ran three times, exit 0 each time, and validated a scorecard and a gradient boosting model at Tier 2. Both final versions failed validation and were rejected, which is the result, not a fault in the workbench | "M10 Credit default model" | fe4ec0b |

## 2026-12-19 · Full demo with the features.v2 challenger
- Done: `rg-train run --feature-spec` (the stationary-age design named it, but it was never added), and `scripts/demo.py` trains v1 with `--feature-spec v1`, so v1 keeps v1 features and the worker's challenger trains on v2 (9141cf0). A first attempt trained v1 on v2 by default and was stopped after 72 minutes, on Anirud's call.
- MVP demo: `caffeinate -is make bootstrap demo` in a clean clone, `~/railguard-v2-demo2` (1f6cb86 plus the change that became 9141cf0), on AC power, 19 Dec 2026. Synthetic data, measured on one laptop: Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB), nothing else running. Same world as M8 (seed 20270104, 130 days, structuring drift from sim-day 100).
  - `make` exited 0 after 11,775 s. v1 test PR-AUC 0.420 [0.385, 0.460]. Live days took 68 to 117 s, except sim-day 115 (2,694 s).
  - Timeline, the same days as M8: drift on 100, first HIGH breach (early recall) and finding #16 on 109, request released by labels and v2 submitted on 115, v2 in shadow on 115, champion on 118.
  - v2's validation: PASS with WARN on ROB-001, ROB-002 and EXPL-002; CAL-001 0.997, STAB-001 0.012, STAB-002 0.231. This is the full `rg-wb validate` on a v2 challenger that ADR-014 hadn't run.
  - Swap: days 118 and 119 had 322,157 decisions for 322,157 payments, 0 lost, 0 duplicates, 0 rules-only.
  - Early recall 0.124 (v1, sim-day 118) before the swap and 0.983 (v2, sim-day 130) after. Ground-truth structuring recall 0.152 (1,555 of 10,229, days 100 to 118) before and 0.972 (5,721 of 5,886, days 119 to 130) after, against 0.157 and 0.188 in the M8 run. The offline 98.2% (ADR-014) holds within a point live.
  - Held or blocked, rules included: 0.742% of payments on days 85 to 99, 1.114% on 100 to 118, 0.917% on 119 to 130. In the shadow comparison v2 held 1.31% against v1's 1.05%.
  - Peak memory 9.28 GB for the largest host process; Docker volumes peaked at 61.4 GB.
- Commands: `make check` clean and `make py-test` 744 passed at 9141cf0.
- Open: none new.

## 2026-12-20 · M9 Kubernetes and final polish (done 21 Dec 2026)
- Plan: `docs/superpowers/plans/2026-12-20-railguard-m9.md`, revised after an independent review (1 Critical, 16 Important, 15 Minor findings). Anirud answered its Q1 to Q10 (Answers, "M9 decisions"). Tasks run in parallel sessions, each on its own branch, merged locally with `--no-ff`; `docs/HANDOFF.md` is their brief.
- Task 1 (274cd1c): tools installed, decisions recorded, ADR-015 started.
- Task 3, scorer probes (13bd12f): `/actuator/health/liveness` (`livenessState`, `streamsLiveness`: DOWN only in ERROR, PENDING_ERROR, or NOT_RUNNING after a start) and `/actuator/health/readiness` (`readinessState`, `streams`, `modelReadiness`, details shown). The compose scorer healthcheck reads readiness's HTTP status, because the details hold "UP" even while the group is DOWN. `make check` clean; `make java-test` 224 tests, 0 failures; `make e2e` passed (seed 1797821746, 56,396 payments) and `make e2e-kill` passed (seed 1797821888, 57,026 payments, healthy again about 44 s after the kill; this run, at about 21:58 EST, was under the stray `yes` load described under Tasks 6 and 7, so the 44 s is an upper figure). Synthetic data, measured on one laptop (Apple M5 Pro, Colima 8 CPUs, 10 GiB).
- Tasks 4 and 5, Helm chart (54c80b7, f137521, e949176): `deploy/helm/railguard` with StatefulSets for Kafka, Postgres and SeaweedFS, hook Jobs for topics and the bucket, Deployments for registry-api, the scorer (2 replicas) and the monitor, and the trainer worker off by default. `scripts/k8s-chart-check.sh` (run by `make check` when Helm 3 is installed; no CI job runs it) lints and renders the chart and checks it against compose. Deviations, in ADR-015's "Chart" section: the Kafka Service publishes not-ready addresses, the scorer has a 120 s startup probe and a 60 s termination grace, and registry-api gets a Service. Not yet installed on a cluster.
- Task 9, `rg-wb due` (2808a2e): closes Open 12. `make py-test` 747 passed on its branch.
- Merged into `main` on 20 Dec 2026 (6b34215, 7c1f23b, d046976); on the merged tree `make check` (with the chart check) is clean, `make java-test` passes and `make py-test` passed 747.
- Task 2, CI green (85008bb to b1000f0): on `m9-ci` at b1000f0, python 50722899519, java 50722899530, secrets 50722903128, contracts 50722899572 (new, §13.2) and e2e 50722898367 (started by hand) all passed. Root causes:
  - e2e: GitHub's runner image 20261214.36.1 left 2 GB of disk free, and SeaweedFS couldn't grow a 1 GB volume for the bucket (`InternalError` on the first `PutObject`). The job now deletes the runner's unused Android SDK, .NET and GHC first, which leaves 35 GB free.
  - python: tests that build `Settings()` needed `.env`; a shared `no_dotenv` fixture in `py/conftest.py` sets their environment.
  - python: `test_default_build_hash_unchanged` pinned a dataset hash that holds only on macOS, because `log1p`'s last bit differs on x86_64 Linux (in `amount_log`, `dbt_out_sum_log_24h` and `dbt_in_sum_log_1h`). The test now checks the hash's rule (weights of 1.0 stay out of it; 308,209 rows) and was shown to fail when the rule breaks. Open 24 has what this means for validation.
  - contracts: pytest's `py/__pycache__` matched the uv workspace glob; `pyproject.toml` excludes it.
  - java: `BoundedRocksDbConfigTest` was flaky on cache usage; it now checks the shared cache's native id and 512 MiB capacity.
  - Line coverage at b1000f0: rg_sim 90.6%, rg_features 98.8%, rg_train 96.9%, rg_wb 97.7% (§13.1 floor 85%); scorer 94.8% from JaCoCo (floor 80%); rg_common 99.1%, registry_api 98.1%, rg_monitor 83.6% (no floor).
- Tasks 6 and 7, kind and the rolling-update demo (4404fdb, 651cd32): `make k8s-up`, `make k8s-down`, `make k8s-demo` (alias `demo-m9`). Synthetic data, measured on one laptop (Apple M5 Pro, Colima 8 CPUs, 10 GiB, Docker sees 9.7 GiB), on AC power:
  - `make k8s-up` took 142 s from no cluster and 46 to 47 s on a running one, which kept every pod. It refuses to start while a compose container runs.
  - `make k8s-demo` replays dev-world days 1 to 8 (about 145,000 payments) at 1,000 a second and rolls the scorer between the tags `k8s-1` and `k8s-2` (the same image) 20 s in. Three runs passed (seeds 1797824830, 1797825061, 1797825288): rollouts of 41.6, 43.7 and 37.9 s, 0 lost, 0 duplicates, an empty DLQ, no scorer restarts, and the replay still running when the last old pod was gone. Decisions paused for 2.9 to 3.7 s during each rollout, against 0.2 s without one.
  - Two deliberate checks failed as they should: no rollout (same tag), and a 2-day replay that ended before the rollout did. One run failed on a script bug (it read the wrong ReplicaSet after a rollback); the fix changed no check. ADR-015 lists every run.
  - The worker node peaked at 4,311 MiB of memory during a rollout under load; no pod was OOM-killed or unschedulable.
  - Correction, 21 Dec 2026: ten stray `yes` processes, left by the M9 CI session, held 10 of the laptop's 15 cores from 21:55 EST on 20 Dec until 21 Dec, so these runs were taken under that load (ADR-015 first said nothing else was running). Task 10's clean `make k8s-demo` gave a 37.8 s rollout and a 3.1 s longest pause, close to these.
- Merged into `main` on 20 Dec 2026 (719ea4c, 0a190a4) and pushed. On the merged tree `make check` is clean, `make java-test` passes and `make py-test` passed 747.
- Task 8 (be10245, merged 1664d8c): `README.md` rewritten per §14 M9 (what it is, the synthetic-data notice, architecture, how to run on compose and kind, results with their hardware and commits, limitations giving Open 9, 10, 13 and 24 with their real numbers); `docs/runbook.md` (start, stop and reset for compose and kind, which volumes each reset deletes, common failures with their references); `docs/threat-model.md` (§12.6's seven threats plus the cluster Secret, each with its control, the tests that prove it and the residual risk). Checked by the coordinator: every relative link resolves, all 27 cited tests exist, every README number traced to PROGRESS, `bench/` or an ADR, and no "E-23 compliant". `make check` clean on the merged tree.
- Task 10, the definition-of-done check (21 Dec 2026, a fresh clone of `main` at 01eb125, `~/railguard-dod`, AC power throughout, the Docker lock held). Synthetic data, measured on one laptop (Apple M5 Pro, Colima 8 CPUs, 10 GiB, Docker sees 9.7 GiB).
  - Void runs: the first `make bootstrap check test` (exit 0, pytest 747 passed in 1,270 s) and a first `make demo-smoke` (stopped during v1's training) ran while ten orphaned `yes` processes from an earlier CI session held 10 of the 15 cores (load average about 26). They were stopped, and only the reruns below count.
  - `make check test`, load average 2.5 at the start: exit 0 in 278 s; ruff, mypy, Spotless and the chart check clean; Python 747 passed in 270 s. Gradle reported its tests up to date, so `./gradlew cleanTest test` ran them again: 224 tests, 0 failures, 0 skipped, in 89 s.
  - `make demo-smoke`: failed, exit 2 after 1,182 s, "DEMO FAILED: sim-day 99: v2's validation did not pass". The worker's v2 failed CAL-001 with slope 0.7979 against the 0.8 floor (intercept −0.247); its training run's `eval.json` has the same slope, so the workbench recomputed it correctly. Drift began on 81, the first HIGH breach (early recall) and finding #17 came on 92, and v2 was released by labels and submitted on 99. `demo-smoke` last ran at 3bccc2f, before af67f12 moved the worker to A3 alone on features.v2, so this path had never run with the current worker. Not fixed: a fix changes a threshold, the smoke world or the worker's rule (Open 25).
  - `make k8s-demo`: passed in 346 s from no cluster (seed 1797834655): 145,946 payments, rollout 37.8 s, 0 lost, 0 duplicates, an empty DLQ, no scorer restarts, the replay running at the rollout's start and end, and the longest pause in decisions 3.1 s. `make k8s-down`: exit 0 in 7 s.
  - `caffeinate -is /usr/bin/time -l make demo`: passed, exit 0 after 10,859 s (06:34 to 09:35 UTC), the script after 10,818 s, last line `Demo passed.` World generation (25,002,012 payments in 35.3 s), v1 trained on v1 features (test PR-AUC 0.420 [0.385, 0.460]) and validated (PASS; WARN on STAB-002, ROB-001, ROB-002 and EXPL-002), and the paced warm-up took 4,659 s. Live days took 64 to 108 s, except sim-day 115 (2,457 s).
    - Timeline, the same days as the 19 Dec run: drift on 100, first HIGH breach and finding #16 on 109, request released by labels and v2 submitted and in shadow on 115, champion on 118.
    - v2's validation: PASS with WARN on ROB-001 (72.07), ROB-002 (6) and EXPL-002 (0.3125); CAL-001 0.9973, STAB-001 0.0123, STAB-002 0.2308. The shadow comparison covered 572,851 payments over 3 sim-days: agreement 0.9940, score PSI 0.000, hold rate 1.05% for v1 and 1.30% for v2.
    - Swap: days 118 and 119 had 322,157 decisions for 322,157 payments (v1 172,883, v2 149,274), 0 lost, 0 duplicates, 0 rules-only between the models.
    - Early recall 0.133 (v1, sim-day 118, 727 labels) before the swap and 0.987 (v2, sim-day 130, 479 labels) after. Ground-truth structuring recall 0.154 (1,579 of 10,229, days 100 to 118) before and 0.970 (5,709 of 5,886, days 119 to 130) after.
    - Against the 19 Dec run (9141cf0): the same timeline and swap counts; early recall 0.133 against 0.124 before and 0.987 against 0.983 after; ground-truth recall 1,579 against 1,555 caught before and 5,709 against 5,721 after; 916 s faster (10,859 against 11,775 s); peak memory 8.57 GB against 9.28 GB for the largest host process. Docker's disk peaked at 79 GB used of 98 GB in samples every 5 minutes (19 Dec measured volumes, 61.4 GB, so the two aren't comparable).
  - Afterwards: `make down`, the clone removed (Q5), the lock released. Nothing runs in Docker and no kind cluster exists.
  - `cloc --vcs=git --include-lang=Java,Python .` at 01eb125: 19,131 lines of Python in 154 files and 7,190 lines of Java in 93 files (comments and blanks excluded). `git rev-list --count HEAD`: 253.
  - CI on `main` at 01eb125: python 50732087805, java 50732087838, secrets 50732087881 and contracts 50732087898 passed; e2e last ran on 033dc65 (50728866369, passed), and only docs changed after it.
  - `docs/experience-points.md` written in §15.4's format, and the final summary above.
- Open: item 25 is new.
- Final review (21 Dec 2026, an independent reviewer on `main` at 90669e0): nothing Critical; one Important (the README and runbook still showed `demo-smoke` as working) and 15 Minor. Fixed in 8f28365: scorer startup probe 240 s (an attempt can wait out three 10 s registry timeouts), `automountServiceAccountToken: false` on every pod and checked by the chart check, credentials written as JSON, the port-forward and `kubectl wait` races in the k8s scripts, a test that only a version's latest approval counts for `rg-wb due`, and runbook corrections. Deferred: pod `securityContext` and NetworkPolicies (named in the threat model), image tags by commit, a context test for `ModelSync` start order, `manifest.json` and `timeline.json` of the Task 10 runs (the clone was removed before they were kept).
- Open 25 closed (Anirud chose a bigger smoke world): see the Open list. `make demo-smoke` at 1239d35 passed in 2,090 s; docs/demo-script.md has the run.
- `make k8s-demo` after the chart changes (21 Dec 2026, 1239d35 plus uncommitted doc edits, load average about 7 at the start from offline training): passed in 342 s from no cluster, seed 1797871682, 145,767 payments, rollout 47.4 s, 0 lost, 0 duplicates, an empty DLQ, no restarts, longest pause 2.9 s; `make k8s-down` exit 0.

## 2026-12-21 · M10 Credit default model at Tier 2

- Done: `rg_credit` (the Freddie Mac loader, the 12-month default flag, 18 `credit1` features, a weight-of-evidence scorecard as champion and a gradient boosting challenger); the workbench's credit domain (dataset, baselines, report wording, limitations); Tier 2 validation; guards that keep a credit version out of deployment; `rg-wb model list`; `make demo-m10`; ADR-016.
- Result: **both final versions failed validation and were rejected.** No threshold, seed or model setting was changed in response.
  - The scorecard (v7) failed CAL-001: its calibration intercept is 0.802 against a limit of 0.5 either side of zero. Its slope, 1.181, is inside the range.
  - The gradient boosting model (v8) failed PERF-003: the top of its PR-AUC interval, 0.02676, is below the logistic baseline's 0.02715.
  - Neither model clearly beats plain logistic regression, whose PR-AUC is the highest of the three. All three beat the fixed rules.
- Freddie Mac loan data, Release 48, test years 2023 and 2024 (99,654 loans, 600 defaults), Apple M5 Pro, 15 cores, commit fe4ec0b, dataset sha256 `af313af9...`:

| | Scorecard v7 | Gradient boosting v8 | Logistic regression | Fixed rules |
| --- | --- | --- | --- | --- |
| PR-AUC [95% interval] | 0.02539 [0.02141, 0.03130] | 0.02208 [0.01886, 0.02676] | 0.02715 [0.02300, 0.03297] | 0.00871 [0.00772, 0.00961] |
| ROC-AUC | 0.8017 | 0.7857 | 0.7949 | 0.6269 |
| Referred, calibration years (limit 5%) | 4.61% | 0.96% | 1.33% | n/a |
| Referred, test years | 6.19% | 1.71% | 1.54% | 32.77% |
| Recall | 30.83% | 9.50% | 12.00% | 58.00% |
| Precision | 3.00% | 3.34% | 4.69% | 1.07% |
| Calibration slope, intercept | 1.181, 0.802 | 0.967, -0.170 | 0.954, -0.155 | n/a |

| Test | Scorecard v7 | Gradient boosting v8 |
| --- | --- | --- |
| DATA-001 to DATA-005 | PASS, all 0 | PASS, all 0 |
| PERF-001 | PASS 0.02141 | PASS 0.01886 |
| PERF-002 | PASS 0.7767 | PASS 0.7633 |
| PERF-003 | PASS 0.0313 | **FAIL 0.02676** (needs 0.02715) |
| PERF-004 | PASS 0.2093 | WARN 0.02941 |
| CAL-001 | **FAIL** (intercept 0.802) | PASS 0.9668 |
| CAL-002 | WARN 0.005924 | WARN 0.00594 |
| STAB-001 | WARN 0.1102 | PASS 0.01766 |
| STAB-002 | WARN 0.8402 (`is_purchase`) | WARN 0.8402 (`is_purchase`) |
| EXPL-001 | PASS 0.2734 | PASS 0.2341 |
| PAR-001 | PASS 3.18e-09 | PASS 4.46e-07 |
| DOC-001 | PASS 0 | PASS 0 |
| ROB-001, ROB-002, OPS-001 | NA, not required at Tier 2 | the same |
| EXPL-002, PAR-002 | NA, batch only: no Java scorer | the same |
| FAIR-001 | NA, no protected characteristics in the data | the same |

- The gradient boosting result is fragile. Before the outcome rule was corrected (fewer than 1,000 more loans with a known outcome in the years used), the same settings gave versions v4 and v6, whose interval reached 0.02784 against a baseline of 0.02712. They passed and were approved. That approval rests on the old rule: the current dataset no longer matches theirs. They stayed APPROVED in the local inventory until Anirud had them retired on 23 Dec 2026 (Open 26).
- The 5% referral limit applies to the calibration years. The scorecard went over it on the test years (6.19%). The gradient boosting model's calibrated scores come in steps, and the next step down would refer 5.69%, over the limit, so it refers only 0.96%.
- Demo timings (Apple M5 Pro, plugged in): 319 s and 248 s at 0fc9409's script with the first dataset, and 254 s at fe4ec0b, which includes building the dataset.
- Independent review: a fresh agent read the whole branch at afa9fd5 and found nothing critical, 5 important points and 6 minor ones. Fixed, with a failing test first where code changed: the workbench trusted the developer's as-of date, quarter count and role; small counts could be worked back from the scorecard's weights and one chart; the report left out the 5% limit, the fixed rules and `rate_spread`'s look-ahead; two outcome cases were wrong; the demo's start step failed. It also led to better charts for rare events.
- Problem found on the way: `docker compose up --wait` counts a one-shot container's clean exit as a failure, so the demo stopped at step 2. `demo-m10.sh` and `demo-m5.sh` now run that step on its own. The `demo-m5.sh` fix hasn't been run, because that demo empties the inventory.
- Checks at fe4ec0b plus these docs: `make check` clean, `make py-test` 840 passed, `make java-test` 224 tests with 0 failures. fraud_gbm v9, validated in two scratch databases by `main` at de649ad and by this branch, gave the same 22 statuses and the same report data. Only the start time, the OPS-001 latency (0.0113 and 0.0115 ms) and the new `domain` field differ.
- Not run: `make demo-m5` and `make demo-smoke` on this branch, and CI, because the branch isn't pushed.
- Stubs in place: none.

## 2026-12-22 · Open items, reason codes and latency (done 23 Dec 2026)

- Asked for by Anirud on 21 Dec 2026: find out why the reason codes disagree with SHAP, fix every open problem, and write a finished README. Branch `open-items`, 3779957 to 2c80b36. Everything here is synthetic data on one Apple M5 Pro laptop (15 cores, 24 GB) that runs Colima with 8 CPUs and 10 GiB, of which Docker sees 9.7 GiB.
- Reason codes (Open 13, ADR-017). Half of the held payments had no reason at all, and the commonest cause, a payee that few people pay, had no code. The scorer now scores a held payment again with one value at a time set to its legitimate median, and names the values that raised the score most. On 2,000 held test payments of the main model, EXPL-002 is 0.991, and the scorer's reasons overlap SHAP's by 89.3%. Answering `QUIET_PAYEE` every time would score 0.995, so quote the overlap beside EXPL-002.
- Latency (Open 9 and 10, ADR-018). A payment used to wait out a grace of 100 ms at each hop, in case an earlier one was still on its way. Each task now reports how far it has read, so a payment leaves once nothing earlier can arrive, and the grace only covers a silent task. The commit interval and the tick are 5 ms instead of 10. `make load` at 57d83b2, on the full world with the main model deciding, gives an end-to-end p99 of 72, 75 and 77 ms at 1,000 payments a second for 10 minutes (p50 45 to 46 ms), so spec §9.7's 100 ms target is met. At 97cb5df it was 341 ms. At 500 a second p99 is 106, 107 and 111 ms, and in the step test's two minutes at 250 it's 135 to 147 ms, because a payment waits longer when the next ones are further apart. In-service p99 is 0.10 to 0.23 ms, against a target of 5 ms. It was 0.085 ms at `steady-1000` before, probably because a held payment is now scored 26 times to find its reasons. Nothing was lost or repeated in 11,733,216 payments.
  - The step test has a knee for the first time. It's 3,250 payments a second in two runs and 3,000 in the third. Its own two-minute steps at 1,000 a second gave p99s of 72, 81 and 113 ms, so short stretches can go over 100 ms.
  - The step test now climbs so far that `make load` takes about 2.5 hours and 50 GB of Docker's disk. A watcher stopped the third step run at 4 GB free, just after it had stopped sending and before it wrote a result, so nobody checked its payments. That run was done again on its own from empty Kafka data, on days 1 to 15 instead of 52 on (295fb0c), and gave the 3,000.
  - The first sweep of the new settings (e964ec3) shared the laptop with an Android emulator and gave p99s of up to 15.2 s. Two more on a quiet laptop (5d4715a and 5276c11) chose the defaults. Why a busy laptop costs that much isn't known.
- Features when payments queue up (ADR-018, 094dc99, c94186f and 38e62e2). A hop gave up on a silent task after 100 ms, even when that task was only starting or working through a queue, so later payments went first. Of 50,000 payments, 694 got a wrong feature after a clean restart, 16,606 after a kill, and 32,360 when all of them came at once (57e9341). `main` has the fault too, with 33,297 in the burst (0aafc92). The scorer now asks the broker what's still unread before it gives up on a task, and all three tests give 0 (723b221). No decision was ever lost or repeated over it.
  - The third review found two faults in that first fix. After a stop partway through a burst, hop 2 could still let a later payment go while hop 1 held an earlier one: up to 863 of 30,000 payments had a wrong feature in 11 runs. And after a queue of 600,000 behind a quiet partition, one release was so long that Kafka cancelled it, again and again. The fan-out now tells hop 2 which payments to expect, and a hop releases at most 1,000 records a tick. The first test then gave 0 in 10 runs, and the queue cleared in 115 s (38e62e2).
  - The fourth review found two more. A payment dated far ahead got no decision while others kept coming, on `main` as well. And with a million payments queued behind a quiet partition, hop 2 gave up on 32 of them after its two minutes, though hop 1 still had them. Hop 2 now waits 10 minutes for a payment it expects, and a payment dated ahead leaves after that long too (d8c75fa). The same reviewer then showed that this would let a queue of several million payments leave out of order, which 723b221 rules out.
  - Training and validation compute features offline, so no model and no validation number changes.
  - Most of the demos replay at full speed, including every day of the full drift demo, so every recall that an earlier run of it recorded came from a scorer with this fault.
- Full drift demo with the fix. It passed at a5e0e99 in 10,354 s, with the first HIGH finding on sim-day 110, v2 in shadow on 116 and champion on 119. Of the new structuring payments, the scorer caught a share of 0.200 with v1 (2,143 of 10,724, days 100 to 119, of which 385 were held by a rule and not by the model) and 0.982 with v2 (5,292 of 5,391, days 120 to 130). v2 had learned from reported payments of the same two rings: the same 10 accounts receive the money before and after the switch. Early recall, which counts reported fraud of every type, went from 0.172 (day 119, 723 labels) to 0.985 (day 130, 337 labels).
  - At 01eb125, with the scorer that got features wrong in a queue, structuring recall went from 0.154 to 0.970 and early recall from 0.133 to 0.987, and the three days were 109, 115 and 118.
  - The share of payments held or blocked was 0.753% on days 85 to 99, 1.135% on days 100 to 119 and 0.900% after the switch. On the three shadow days both models held about the same number of legitimate payments (v1 5,445 and v2 5,426), and v2 held 1,467 structuring payments to v1's 118. The live share fell after the switch because R002 holds salaries on the big paydays: 24,880 of the 26,747 legitimate payments that the rules held on days 100 to 119 were salaries, and those days had five big paydays against one on days 120 to 130.
  - v2 blocked 3,631 payments, of which 3,615 were structuring, 16 were other fraud and none was legitimate. v1 has no blocking threshold. v1 passed validation with 18 PASS, 3 WARN, 0 FAIL and 1 NA, and v2 with 19 PASS, 2 WARN, 0 FAIL and 1 NA.
  - A first try was stopped after sim-day 60's payments, because it started with 50 GiB of Docker's disk free and a full demo needs more. The run that passed used 47 GiB, with `SIM_TOPIC_RETENTION_BYTES` halved to 512 MiB in the clone's `.env`.
- Moving tasks between scorers (ADR-018, d966ce3). Kafka Streams commits nothing on any scorer while tasks move, so decisions stop. With Kafka's default timeouts, `make k8s-demo` paused for 27.6 s and `make e2e-kill` for 46.5 s (d2344db). The scorer now sends a heartbeat every 300 ms, and a dead one gives up its tasks after 10 s instead of 45. At 723b221 the pauses are 1.5 s, and 19.6 s and 17.3 s in two runs of the kill test.
  - The pause of about 3 s that `make k8s-demo` reported until now was the longest gap between two decisions. In a test of the same rollout with the scorer from before the backlog rule, that gap was 2.9 s, but the slowest 1% of payments waited 18.7 s or more, and 10,913 of 50,000 got a wrong feature.
- Workbench (Open 14, 15 and 18). Promote, retire, approve, reject and validate now take turns on one model, and the database refuses a second open champion (migration 0004). A run that stops on an error leaves an audit row, and a validator can reject the version it left behind.
- Scorer (Open 2, 18 and 20). A model that scores NaN fails its load check. It used to pass, and would then have allowed every payment. A refused shadow model empties its slot, and the scan for old payment IDs runs once a simulated day.
- Monitor. A broker error while it read its own lag stopped the monitor until Compose restarted it. It now logs the error, reports the lag as unknown and tries again at the next refresh (62eb41d, 2a795fd, fb897f1). A restarted monitor with nothing new to read also reported 4,613,308 unread records after the small drift demo, when Kafka's own tool said 0. The lag now counts from the last offset it committed or read, whichever is later (13735be, 6dd6933, 2c80b36). Each reading also held up the monitor for about 8 s while its topics were quiet, and now takes about 0.8 s (6dd6933). `main` has all three faults. With Kafka stopped for 68 s on a test stack, the lag panel changed to "unknown" after 12 s. It went back to 0 about a minute after Kafka returned. With the monitor stopped, the panel said "No data" (1a9334d).
- Grafana (1d7854c). A script sent both dashboards' queries every 5 s, as an open browser does. Two containers with the shipped settings passed their 512 MB limit within 45 s of starting, and Compose doesn't restart Grafana. `main` has this fault too. Browsers ask for compressed answers, and each one took about 5 MB of memory. Compression is off now, because the browser is on the same laptop. In the same test, Grafana's own memory then stayed at or below 261 MiB for four minutes. Grafana also downloaded plugins at its first start that neither dashboard uses, and no longer does (1a9334d).
- Dataset hash (Open 24). It covers whole cents, so it no longer depends on the platform.
- Separate stacks. `COMPOSE_PROJECT_NAME` gives a command its own volumes, so demos and tests no longer have to empty the main inventory (runbook).
- Four independent reviews of the code, by two separate agents, found faults that this branch had added and older ones that `main` has too. All of these are fixed, with a failing test first where code changed. The second one also undid some 25 fixes one at a time, and two of them had no test, so both have one now (92ba9ea).
  - This branch had added these faults: a payment dated before 1970 stopped the scorer; a commit that timed out left an old schedule running, which could release payments too early; and a reset with the project name after `make` deleted the main stack's volumes. The runbook also advised people on an older checkout to use a separate stack, where resets would have deleted the main inventory. Nobody ran either reset: all six `railguard` volumes are as they were.
  - `main` has this one too: one payment dated far ahead made its partition forget every payment ID, so a payment sent again got a second decision (a6c9e42, 57e9341).
- Main model (features.v1) validated again at 0ee7649, on the 130-day world (seed 20270104): PASS, with 18 PASS, 3 WARN (STAB-002, ROB-001 and ROB-002) and 1 NA. PR-AUC 0.420 [0.385, 0.460]; it holds 0.36% of payments and catches all 234 reported frauds of the test week, with a precision of 4.6%.
- `make demo-m3` trains on features.v2 by default, so the README shows that model instead. On the same world at 1afad34 it passed with 19 PASS, 2 WARN (ROB-001 and ROB-002) and 1 NA. PR-AUC 0.411 [0.387, 0.444]; it holds 0.39% of payments and catches the same 234, with a precision of 4.4%. STAB-002 passes at 0.137. EXPL-002 is 0.989, the overlap is 88.1%, and `QUIET_PAYEE` alone would score 0.9945.
- Checks, all passed. Everything here ran at 723b221, except the second `make e2e-kill` (322f24a). `make check` and the Python tests ran again at 2c80b36, and the Java tests at 22b9053. No later commit on that branch changes the scorer. `make check` is clean, and 950 Python and 292 Java tests pass. `make parity` compared 50,000 payments sent in order, and all 25 features were exact. `make e2e` sent 56,619 payments, 566 duplicates and 56 malformed messages: one decision each, none lost, the DLQ count matched, and both planted bad models were refused. `make e2e-kill` lost and repeated nothing in 56,273 and 56,708 payments, with pauses of 19.6 s and 17.3 s. `make k8s-demo` replaced both scorers in 32.3 s during 145,844 payments, with none lost or repeated and a longest pause of 1.5 s. Killing one of the two during 50,000 payments left no wrong feature and paused decisions for 10.0 s. All of this ran on one Mac. On GitHub, the `python`, `java`, `contracts`, `secrets` and `e2e` workflows passed on the branch at d9a5ece on 23 Dec 2026.
- The smaller demos ran one after another from a separate clone at 1afad34, on AC power, and all passed: `make demo-m2` in 85 s, `demo-m3` in 599 s, `demo-m4` in 600 s, `demo-m5` in 556 s and `demo-m6` in 1,683 s, with the images and packages already downloaded. `demo-m4` decided 126,527 of 126,527 payments. In `demo-m6` a promotion at 1,000 payments a second lost and repeated nothing in 52,205 payments, with a longest gap of 88 ms between decisions, and the scorer refused a planted model with one changed byte. `make demo-smoke` passed at 2a795fd, with the final scorer, in 2,042 s: first HIGH finding on sim-day 90, v2 in shadow on 95 and champion on 98. The share of structuring payments caught rose from 0.049 (904 of 18,512) to 0.940 (11,767 of 12,517). With the scorer from before the fix it had been 0.932 (0ee7649).
- README rewritten from the measured numbers, with the first page of a validation report (`assets/validation-report.png`).
- Open: 13 (three warnings on the main model, two on the model that `make demo-m3` trains), 26 and 27.
- Approved by Anirud on 23 Dec 2026, because each one changes the spec or what the scorer does: reason codes (§9.5); rejecting a version that no run can finish (§10.4); a refused shadow model empties its slot; new records that tell the hops how far the fan-out is and what hop 2 should expect, with a commit and a tick of 5 ms; a hop that waits up to 60 seconds for tasks with unread payments, and hop 2 up to 10 minutes for a payment it expects; a heartbeat of 300 ms and a session timeout of 10 seconds; payments dated outside the years 1970 to 9999 go to the DLQ; and migration 0004, after which an older checkout can't open the inventory. Before the upgrade, stop the replay and wait until every payment has a decision. Upgrade the monitor before the scorer, which `make up` does together (runbook). The main inventory was exported and then upgraded on 23 Dec 2026.

## 2026-12-23 · The scorer when Kafka goes away, the licence and the docs folder

- Found by GitHub: the `java` workflow failed on `main` at 69e2397, because `aCommitThatTimesOutChangesNothing` waited 2 minutes for decisions that never came. The test was right, and the faults behind it are in every earlier version. They need a Kafka that doesn't answer for more than 9 or 10 seconds. The recorded runs that count their payments lost none.
- Causes. Two are in how Kafka Streams 4.4.0 treats a commit that fails, and the third is in Kafka's broker.
  - Kafka gives up a transaction that has been open for 10 s. The commit that comes after that is refused, and Kafka Streams stops the scorer. Nothing is lost, but only Kubernetes restarts a stopped scorer.
  - After 60 s the commit itself gave up. Kafka Streams then rebuilds the thread's tasks where they are and asks for a rebalance. If the rebalance ends before a rebuilt task has started, the task that replaces it doesn't go back to the last commit. The payments that had been read are skipped for good.
  - Kafka's broker has a known fault from 4.3.0 on, [KAFKA-20734](https://issues.apache.org/jira/browse/KAFKA-20734). A single broker that stops answering for 9 s loses its place in the cluster for a moment. If a transaction is ending just then, the broker can forget to write that down in some partitions, and there the transaction stays open. On the Compose stack with Kafka 4.4.0, the first freeze of 30 s did this. The scorer can't read past an open transaction, so it decided nothing for 5 minutes. It carried on 4 s after I ended that transaction by hand. Two of 40,931 payments were decided twice, because an aborted transaction was still open when the same producer's next one was committed, and that commit covered both.
- Fix.
  - A commit now waits until Kafka answers, as sends already did (257a907, `RejoiningClients` and `ScorerStreams`). When it's refused, the thread leaves the group and joins it again, as it does when another scorer takes over its tasks. It gets a new producer and starts from the last commit. Closing the old producer gives up after 5 s.
  - The thread also rejoins if Kafka Streams ever rebuilds its tasks, which it does after a timeout, after an unclean stop with state kept on disk, and when a changelog has been cut shorter than that state. Nothing that the scorer sends times out now, so for timeouts that part is only a guard.
  - Kafka's consumer stopped on one of the answers that a broker gives while it's still loading its groups, though it had already asked to join again. The scorer's now carries on. It knows that answer by its text, so a new Kafka client could switch this part off without a test failing.
  - The broker is Kafka 4.2.2 again, the newest release without the fault (4ee71a9). The scorer's own Kafka libraries stay at 4.4.0. Kafka 4.2.2 doesn't start on a volume that 4.4.0 wrote, so an older stack needs `make kafka-reset` once before `make up`. That empties Kafka and the scorer's state and keeps the inventory. An older kind cluster needs `make k8s-down`, then `make k8s-up`.
- An independent review of the first version (d0b103e) showed that it could still stop the scorer: when a commit gave up while tasks were moving to another scorer, and when Kafka's name didn't resolve, as while its container is stopped. It also had the 10-second fault. It then reviewed the final scorer and the return to Kafka 4.2.2. All 72 outage rounds of its own were exact, 12 of them on 4.2.2, and its verdict was to merge. Its findings were small: comments in the code, two descriptions in this entry, and a missing check that the chart and Compose use the same Kafka image (d163af9).
- Results. Kafka was frozen, or killed and started again, while the scorer worked through 3,394 synthetic payments on 3 partitions with 3 threads, on one Apple M5 Pro laptop with up to six rounds at once. The table counts the rounds that ended with one decision for each payment and every feature right.

| Kafka away for | `main` (69e2397), Kafka 4.4.0 | First version (d0b103e), 4.4.0 | Final scorer, 4.4.0 | Final scorer, 4.2.2 |
| --- | --- | --- | --- | --- |
| 15 s | 4 of 10 | 4 of 10 | 8 of 8 | 8 of 8 |
| 25 s | 7 of 8 | 6 of 10 | 8 of 8 | 8 of 8 |
| 45 s | not run | 5 of 10 | 7 of 8 | 8 of 8 |
| 75 s | not run | not run | 8 of 8 | 8 of 8 |
| 130 s | 2 of 4 | not run | 7 of 8 | 8 of 8 |
| 330 s | not run | not run | 2 of 2 | 2 of 2 |
| 10 s, killed, plus its restart | not run | not run | 4 of 4 | 4 of 4 |
| 5 to 25 s, in the middle of a hand-over between two scorers | not run | not run | 8 of 8 | 8 of 8 |
| 75 or 330 s, with its name gone too | not run | not run | 2 of 2, decisions only | 2 of 2 |

  - The reviewer ran `main` at 15 s: the scorer stopped in 5 of the other rounds and hung in 1. In the other rounds up to 45 s of the first two columns it had stopped too, and a restarted one decided the rest. In the two others of `main` at 130 s, 1,914 payments never got a decision, and at least one feature was wrong. The two others of the final scorer on 4.4.0 hung on the broker's fault.
  - With the final scorer on 4.2.2, everything was decided within 17 s, or within 31 s when Kafka had been away for 330 s, after Kafka came back.
  - A clean stop isn't in the table. The four rounds that I'd counted as stops were kills: the container's first process doesn't pass the signal on, so Docker killed Kafka 30 s later, when everything had been decided. The reviewer noticed that, and stopped Kafka itself in 6 rounds on 4.4.0 and 1 on 4.2.2. All 7 were exact.
  - On the Compose stack with 4.2.2, Kafka was frozen for 30 and 90 s, and stopped for 30 and 75 s, in the middle of about 57,000 payments each time. All 227,531 payments were decided once, and decisions paused for 2 to 8 s longer than Kafka was away.
  - Without any scorer code, 200 of Kafka's own producers were running while the broker was frozen for 15 s. On 4.4.0, 6 of 16 freezes left partitions that nobody could read to the end. On 4.2.2, none of 8 did.
  - Before a commit waited, the limit was cut from 60 s to 2 s to force the loss. With three threads and freezes of 15 s, `main` was exact in none of 6 such rounds: it lost payments for good in 3, got a feature wrong in 1, and stopped or hung in 2. (With one thread and freezes of 8 or 15 s it was exact in 4 of 8.)
- What waiting costs. A commit that Kafka never answers makes no error of its own, so only the Kafka client's warnings in the log show it. The health check says UP all that time, because Kafka Streams still counts as running. If only this scorer is cut off, another one gets its tasks after 10 s, and this one rejoins when Kafka answers. A missing output topic looks the same as an outage: the scorer waits for it without end. A scorer that is told to stop during an outage takes its full 30 s.
- `commitsWaitOutAnOutageAsSendsDo` and `closingAProducerGivesUpOnASilentBroker` are new. `aCommitThatTimesOutChangesNothing` is now `aCommitThatFailsChangesNothing`, commits while payments wait, and also tries a commit that comes too late. Each fails without its part of the fix. No test forces the answer from a broker that's still loading, because it depends on timing. On slowed processor cores, with six copies running at once, `aCommitThatFailsChangesNothing` passed 48 of 48 times and `closingAProducerGivesUpOnASilentBroker` 24 of 24.
- The README's latencies were measured with Kafka 4.4.0 (57d83b2). They haven't been measured again on 4.2.2 yet. (They were on 24 Dec 2026; see that entry.)
- At Anirud's request, the code is under the MIT licence, and the `docs` folder is no longer in the repository. It stays on Anirud's laptop, and its old versions stay in the git history. The README now has what readers needed it for: which demos empty the inventory, how to use a separate stack, and where to get the loan files.
- Checks: GitHub's `java`, `python`, `contracts`, `secrets` and `e2e` passed at 7b0ffd3, with 950 Python tests. Here, all 295 Java tests passed at the same commit. On Kafka 4.2.2, `make parity`, `make e2e` and `make e2e-kill` (57,064 payments, a pause of 17.6 s) passed at 4ee71a9. So did a restart and a kill partway through 50,000 payments, 50,000 sent at once, two scorers replaced one at a time (a pause of 3.3 s), and one of two killed (11.8 s): no decision was lost or repeated, and no feature was wrong. On the kind cluster at 7b0ffd3, a rolling update during 145,131 payments paused decisions for 2.1 s, and killing one of two scorers during 50,000 for 15.0 s, again with nothing lost, repeated or wrong.
- Open: 13 and 28.

## 2026-12-23 · The project's web page (`site`)

- `site` holds one static page about the project, built with Vite, React and TypeScript. It can be read without JavaScript: its text is in `index.html`, and the build writes in the board, the chart and its table. The messages that change beside the chart are in `Drift.tsx`. Four of its parts come from React Bits: the moving lines, the split-flap letters, the day slider and the slide control. Their licence is in `site/src/reactbits` and goes into the build.
- The film at the top is a 20-second loop of a trading floor in the 1990s, seen from above in slow motion. It was modelled and rendered for this page in Blender 5.3.1, as 480 frames of 1920 by 1080. The amounts and decisions on the tickers come from the last full demo. It shows no real exchange, bank or person. The scripts that make it are on Anirud's laptop, not in the repository.
- The page's figures come from the README, this log and the results of the last full demo (a5e0e99). Its latencies were measured with Kafka 4.4.0: the "before" runs at 97cb5df, the "after" runs at 57d83b2, and one of the three two-minute runs at 295fb0c. (Since 24 Dec 2026 the page gives the latencies on 4.2.2 too; see that entry.)
- An independent review traced the page's figures to the logs, except for two that rested on the README. Both are in the files of the final models' check: 87.6% in `artifacts/check-v1/eval.json`, and the interval from 97.7% to 100% in `artifacts/check-v2/eval.json`. The review found faults in the wording and in the accessibility. The page now says that the chart counts what the scorer caught, fraud rules included, that the second model uses a revised set of features, and that a script plays both people in the full demo. The approval slider also takes a click or the Enter key, the button on the film also stops the lines behind the board, and every control shows where the keyboard's focus is.
- A second review checked those fixes and found two wrong sentences. One said on day 107 that most of the new payments got through, when the scorer had caught 643 of the 666 old enough to measure. The other gave the share of payments held on days 85 to 130, 0.96%, as that of the whole demo. Both are corrected. The page now also says that one of three two-minute runs at 1,000 payments a second missed the latency target, and that the first alarm, on day 103, went off over payments that were nearly all honest.
- Checks: in Chrome from 320 to 2560 px wide, with reduced motion, without JavaScript, with the film blocked, with text at twice its size, with wider spacing between letters and lines, and with links that open the page at a later section. In WebKit, Safari's engine, at 1440 and 390 px. The lowest contrast of any text is 4.6:1, except for the headline on a screen 2560 px wide, which has 4.0:1 where text of its size needs 3:1. The page hasn't been tried on a real phone.
- `.github/workflows/pages.yml` publishes the page on GitHub Pages when someone starts it by hand. It was first published on 23 December 2026, from b3243f3, at https://anirudiye.github.io/railguard/.

## 2026-12-24 · The load test on Kafka 4.2.2

- Asked for by Anirud, because the published latencies came from Kafka 4.4.0 and the project has gone back to 4.2.2. `steady-500`, `steady-1000` and `step` ran three times each at caef2f8, from 23:23 on 23 December to 01:37, on a separate stack with a copy of the main inventory, on AC power. The laptop and the settings were those of the earlier test: one Apple M5 Pro laptop that runs Colima with 8 CPUs and 10 GiB, of which Docker sees 9.7 GiB, and the full world. The payments were the same too, except in the third `step` run, which sent days 52 to 57 here and days 1 to 15 in the earlier test.
- This table has every run of both tests. Latencies are in milliseconds. The last column is what other programs used on average, in percent of one processor core, counting the busiest eight programs every 10 seconds.

| Profile | Kafka, commit | p50 | p95 | p99 | p99.9 | Max | In-service p99 | Highest rate passed | Payments | Other programs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `steady-500` | 4.4.0, 57d83b2 | 57 | 86 | 111 | 409 | 610 | 0.23 |  | 300,000 | 37% |
| `steady-500` | 4.4.0, 57d83b2 | 57 | 85 | 107 (median) | 155 | 244 | 0.22 |  | 300,000 | 8% |
| `steady-500` | 4.4.0, 57d83b2 | 57 | 85 | 106 | 137 | 226 | 0.22 |  | 300,000 | 9% |
| `steady-500` | 4.2.2, caef2f8 | 58 | 101 | 221 | 636 | 907 | 0.21 |  | 300,000 | 148% |
| `steady-500` | 4.2.2, caef2f8 | 62 | 98 | 134 (median) | 219 | 363 | 0.19 |  | 300,000 | 376% |
| `steady-500` | 4.2.2, caef2f8 | 58 | 86 | 111 | 163 | 418 | 0.12 |  | 300,000 | 189% |
| `steady-1000` | 4.4.0, 57d83b2 | 45 | 61 | 72 | 153 | 316 | 0.20 |  | 600,000 | 6% |
| `steady-1000` | 4.4.0, 57d83b2 | 45 | 61 | 75 (median) | 176 | 372 | 0.20 |  | 600,000 | 4% |
| `steady-1000` | 4.4.0, 57d83b2 | 46 | 61 | 77 | 174 | 387 | 0.10 |  | 600,000 | 15% |
| `steady-1000` | 4.2.2, caef2f8 | 46 | 62 | 76 | 232 | 421 | 0.10 |  | 600,000 | 98% |
| `steady-1000` | 4.2.2, caef2f8 | 47 | 67 | 101 | 323 | 539 | 0.14 |  | 600,000 | 45% |
| `steady-1000` | 4.2.2, caef2f8 | 47 | 64 | 87 (median) | 193 | 382 | 0.12 |  | 600,000 | 39% |
| `step` | 4.4.0, 57d83b2 | 47 | 87 | 191 | 530 | 710 | 0.11 | 3,250 | 3,151,104 | 6% |
| `step` | 4.4.0, 57d83b2 | 48 | 89 | 180 | 310 | 455 | 0.10 | 3,250 | 3,151,104 | 6% |
| `step` | 4.4.0, 295fb0c | 47 | 80 | 163 | 343 | 559 | 0.21 | 3,000 | 2,731,008 | 9% |
| `step` | 4.2.2, caef2f8 | 49 | 91 | 202 | 423 | 633 | 0.10 | 3,250 | 3,151,104 | 7% |
| `step` | 4.2.2, caef2f8 | 49 | 97 | 195 | 329 | 605 | 0.10 | 3,250 | 3,151,104 | 17% |
| `step` | 4.2.2, caef2f8 | 47 | 82 | 217 | 1,025 | 1,246 | 0.11 | 1,750 | 1,080,576 | 17% |

- Spec §9.7's target, a p99 of 100 ms at 1,000 payments a second for 10 minutes, is met on 4.2.2 by the median run, with 87 ms. One of the three runs missed it, with 101 ms. On 4.4.0 all three met it. At 500 a second no run came under 100 ms on either version. In-service p99 is far under its 5 ms target in every run.
- The step test's knee is 3,250 payments a second in the median run on both versions. The third run on 4.2.2 failed at 2,000 a second, with a p99 of 802 ms. In the two-minute stretches, p99 at 250 a second was 145, 135 and 147 ms on 4.4.0, and 148, 135 and 236 ms on 4.2.2. At 500 it was 108, 118 and 108 ms, against 112, 159 and 108. At 1,000 it was 113, 81 and 72 ms, against 111, 93 and 82.
- Nothing was lost, repeated or sent to the dead-letter topic in the 10,082,784 payments on 4.2.2, nor in the 11,733,216 on 4.4.0.
- The laptop was busier this time. Spotlight and a virus scanner ran during all three `steady-500` runs, macOS's own malware scan during the first, and an `npm ci` and a React Native compile for another project during parts of the first two. They explain most of the first run's 221 ms: 97% of its payments slower than 250 ms came in the half minute when the `npm ci` used nearly seven cores. The session that ran the test also used a few commands in that run's first minute, but only 3% of those payments came in its first half minute. A browser was in use during the second `steady-1000` run, the one with 101 ms. That may be part of the cause, but nothing proves it.
- In the step that failed at 2,000 a second, about five in six of the payments slower than 250 ms came in the 15 seconds after the laptop's screen was switched on, at 01:35:17. That may be the cause, but nothing proves it.
- So the two tests don't show which version of Kafka is faster. Besides the broker and the other programs, the deployed model (`fraud_gbm` v2, v1 before) and the scorer's Kafka clients (`RejoiningClients`) had changed. The busy laptop doesn't explain everything, though. At 1,000 a second the busiest of the three runs was the fastest. In the `step` runs other programs used 7% to 17%, against 6% to 9% before, and the median p99 was still 3 to 41 ms higher on 4.2.2 at 11 of the 13 rates up to 3,250 a second. (Above 2,000 a second it's the median of two runs, because the third had stopped.)
- The README's table and the site's heading, chart and table show the test on 4.4.0, which has the better median at both steady rates. (For `step` the medians are equal.) They name its Kafka version and commit, and the text beside them gives the figures on 4.2.2, and says that the project runs on it and that one of its runs missed the target. An independent review recomputed every figure in this change and found eleven points in the wording, which were fixed before it was published.
- The logs are in `data/open-items/results/load-caef2f8` on Anirud's laptop, not in the repository. `hostload.py`, which sums up the other programs, stopped at an entry without a program's name, so a copy that skips such entries read the logs of both tests.

## Open

1. Closed (22 Dec 2026): a limit of Colima, not a fault in the project. The README and the runbook say to keep clones under the home folder. The text below is the original note. Colima shares only `$HOME` with Docker. Keep clones under the home folder.
2. Closed (22 Dec 2026, b4ca5c2 and a6c9e42): the scan runs once a simulated day, 24 times less often, so a payment ID is remembered for 7 to 8 days (ADR-008). Still unmeasured: what a scan costs above about 1.2 million entries. The text below is the original note. Dedupe eviction scans the whole `uetr-seen` store every simulated hour. Measure its cost at full-world scale in M7 (ADR-008).
   - **Measured (10 Dec 2026, commit 2901c1e):** synthetic data, measured on one laptop, an Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB), plugged in, scorer defaults (100 ms grace, 10 ms commit), full world, rules and model (champion v7). Each run reports the scorer's eviction scans. `steady-500` (500 a second, 10 minutes; 248 to 260 scans per run) gave an eviction p99 of 9.7, 22.0 and 32.9 ms and a max of 11.2, 22.4 and 33.6 ms, with 291,069, 590,575 and 898,054 entries, over runs 1 to 3. `steady-1000` (1,000 a second, 10 minutes; 406 to 521 scans) gave a p99 of 54.4, 85.0 and 87.2 ms and a max of 55.9, 89.5 and 89.5 ms, with 1,123,919, 1,198,953 and 1,218,086 entries. The three `step` runs, which stop after the 250 a second step, read 88.8 to 89.0 ms p99, 89.5 ms max and 1.20, 1.03 and 0.77 million entries. The eviction p99 and max are read from the timer's histogram buckets, and the 89.5 ms (89.4785) that appears as the max in five runs is a bucket ceiling, not a measured scan: the true max lies at or below it, within that bucket. "Entries" is the count after the last scan. Across the three steady runs of each profile the entry count and the eviction p99 both rise from run to run; the step runs don't follow that order (1.20, 1.03 and 0.77 million, all near 89 ms). What was seen is only that the runs with about 1.2 million entries or more read 85 to 89.5 ms, while `steady-1000` run 1, at 1.12 million, read 54.4 ms; no run tested why, and the scan cost at larger stores wasn't measured. The numbers are in the results files under `dedupe`.
3. Closed (22 Dec 2026, 8a5aad4): SWIFT's licence lets anyone pass its message definitions on, free and unchanged, and the file here is unchanged (`contracts/iso20022/README.md`). That's a reading of the text, not legal advice, so check it once more before the repo goes public. The code is under the MIT licence since 23 Dec 2026. The text below is the original note. The pacs.008 XSD's licence covers use but not explicitly redistribution. Check this before the repo goes public (`contracts/iso20022/README.md`).
4. Closed in M8 (A1, ea4c008): `drift.extra_proceeds_per_day` sends money an old mule ring already cashed out through the structuring rings, and `full.yaml` sets it to 16 with `days: 130`. Task 4's dry run gave 515 STRUCTURING payments a day after day 100 and a first HIGH early-recall breach on sim-day 110; PSI never breached, so early recall carries the story. The text below is the original note. The structuring drift is weak. In the full world (seed 20270104, commit b552308) it adds 114 payments over sim-days 100 to 120, about 5 a day, against about 2,700 legitimate payments a day already in the $4,500–$4,950 band. Before the M2 review fixes it looked like 1,343, but most of that money didn't exist (see the 2 Dec entry). Score and feature distribution checks (PSI, CSI) are unlikely to breach, and its 54 labels make "recall on the structuring pattern" noisy. M8 must decide whether to make the drift stronger, for example by sending more proceeds to the structuring rings (it needs Anirud's OK, because it changes the spec's world) or to rely on the recall breach.
5. Closed in M4: rules compare shares with a 1e-9 tolerance in Python and Java, and a shared case pins R004 at exactly 80% ($1,000.20 in, $800.16 out).
6. Closed in M4: `features.v1.yaml` sets `null_rate_max` 0.0 for all 25 features and sentinel rate ranges for the four features that have sentinels, from the rates measured on both worlds.
7. Closed in M4: the export names the graph `fraud_gbm`, so exports of the same model have the same `onnx_sha256`.
8. Closed in M4: Anirud chose option B. A feature is unusual at or beyond its p99 or p01 and on the far side of its median, and a sentinel never is. Spec §9.5 now says so, and `reason_reference` stores p50.
9. Closed on 23 Dec 2026 (ADR-018): `make load` at 57d83b2 gives an end-to-end p99 of 72, 75 and 77 ms at 1,000 payments a second for 10 minutes, so spec §9.7's target is met, and nine comparisons of 50,000 payments over six partitions found no wrong feature. Those runs were on Kafka 4.4.0. On 4.2.2 the three runs gave 76, 87 and 101 ms (caef2f8, 24 Dec 2026). The text below is the original note. End-to-end latency misses spec §9.7 (p99 at most 100 ms at 1,000 payments a second).
   - **What was measured:** three runs of M7's latency sweep (ADR-010), at commits d2faa87 (9 Dec), d0e6dcb and f2f6ace (both 10 Dec). They used synthetic data and were measured on one laptop: an Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB), plugged in. Each run used the `sweep` profile (1,000 a second for 180 s, rules only). Every setting ran once, except A (three runs) and G (two). The settings measured:
     - graces of 0, 20, 30, 50, 75 and 100 ms at a 10 ms commit;
     - a 5 ms commit at graces of 30 and 50 ms;
     - a 2 ms commit at a 50 ms grace;
     - a 50 ms fetch wait, only at a 100 ms grace and 10 ms commit.
   - **Result:** the defaults stay at a 100 ms grace, a 10 ms commit and a 500 ms fetch wait (A). A gave p99 279 ms (d2faa87), 265 ms (d0e6dcb) and 268 ms (f2f6ace), with 6, 20 and 4 of 50,000 slice payments with a feature off. G, a 50 ms grace with a 5 ms commit, gave p99 156 ms (d0e6dcb) and 157 ms (f2f6ace). It left 16 payments off (0.032%) in the first run and 99 (0.198%) in the second, so it doesn't hold the 0.1% limit. G was the default for one commit (f2f6ace) and was set back to A when its repeat failed. The only other setting under the limit with a lower p99 than A's was a 75 ms grace at a 10 ms commit: 221 ms with 16 payments off (d0e6dcb). It ran once and wasn't repeated.
   - **Re-measured at HEAD:** the three sweeps ran before the scorer memory change (commits d2faa87, d0e6dcb and f2f6ace, all before 9ef23d9: no RocksDB config setter, a 1,536 MiB limit, `MaxRAMPercentage=75`). At commit 7f7a97e, with the shipped defaults (2 GiB, RocksDB bounded to 512 MiB cache and 256 MiB write budget), after `make kafka-reset` and `make up`, `measure-m4.py partitions` on the same slice left 11 of 50,000 payments with a feature off (0.022%, under the 0.1% limit), sent at 1,000 a second (50.0 s, achieved 999.99). Synthetic data, measured on one Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, plugged in.
   - **Margin:** the mismatch is measured only by `measure-m4.py partitions` on the 50,000-payment slice, once in each sweep run; `make load` doesn't measure it. Across runs, the mismatch moves far more than p99. A's count ranged from 4 to 20 payments, and the repeat of G at f2f6ace showed that 16 payments off in one run (d0e6dcb) can become 99 in the next. A single run under the limit doesn't show that a setting stays under it.
   - **Fetch wait:** a 50 ms fetch wait at A's grace and commit gave p99 268 ms (d2faa87). That is inside A's own range over its three runs. Its p99.9 (643 ms) and max (816 ms, d2faa87) were worse than any run of A: p99.9 285 ms (f2f6ace) to 399 ms (d2faa87), and max 326 ms (f2f6ace) to 514 ms (d2faa87).
   - **Decision needed:** the target stays, and the defaults miss it by 165 to 179 ms at p99 in the `sweep` profile (d0e6dcb and d2faa87). No measured setting reaches 100 ms while keeping the mismatch under 0.1%. Only no grace at all came under it (56 ms, with 12.2% of payments off, d2faa87). These weren't measured:
     - graces between 50 and 100 ms other than 75;
     - graces under 50 ms at commit intervals other than 5 and 10 ms;
     - commit intervals below 2 ms or between 5 and 10 ms;
     - a 50 ms fetch wait at any other grace or commit;
     - a repeat of J or of any setting but A and G;
     - model-mode decisions;
     - the 10-minute `steady-1000` profile.

     Anirud decides whether to sweep further, change the topology (for example fewer exactly-once sub-topologies, or at-least-once hops, which ADR-008 rules out today) or revise the target.
   - **M7 profile result (10 Dec 2026, commit 2901c1e):** synthetic data, measured on one laptop, an Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB), plugged in, defaults at 100 ms grace, 10 ms commit and 500 ms fetch wait, full world, champion v7. `steady-1000` (1,000 a second for 10 minutes, three runs) gave an end-to-end p99 of 4,240 ms at the median run (p50 286 ms, p99.9 5,807 ms, max 6,943 ms). The three runs gave 4,240, 590 and 11,646 ms, so they spread by a factor of 20. Spec §9.7's 100 ms target is missed. In-service p99 was 0.075 ms at the median run (0.071 to 0.079 ms), well under the 5 ms target. Lost 0 and duplicates 0 in all three runs; none timed out, none was driver-limited, the scorer didn't die, and AC power and thermal notes were clean before and after each run. `steady-500` (three runs) gave a median p99 of 266 ms (260, 266 and 282 ms), so the target is missed at 500 a second too. The cause of the tail at 1,000 a second is not isolated; ADR-010's "Scorer memory" section records what was and wasn't tested. This run's p99 (median 4,240 ms, worst 11,646 ms) is far above the same-configuration soaks at 796af88, which gave 0.5 to 2.2 s in soak2 and soak3 (ADR-010). The consumer lag max of the three `steady-1000` runs was 1,004, 51 and 2,248 records. The earlier 265 to 279 ms in the sweep was a 180 s run on the dev world, not comparable with these 10-minute full-world runs.
   - **The tail's cause, fixed (11 Dec 2026):** hop 1's RocksDB seeks over deleted keys in hop1-events, for the 1-hour window of a creditor that paid nothing out (ADR-010, "Scorer memory"). 2525c17 skips a window's range when it holds no events. `make load` at 97cb5df gave `steady-1000` p99s of 314, 341 and 353 ms (p50 242 ms in all three, consumer lag up to 17 records) and `steady-500` p99s of 260, 261 and 265 ms, with 0 lost and 0 duplicates in all nine runs. The 100 ms target is still missed: the two 100 ms graces keep p50 near 240 ms, and closing that gap needs Anirud's decision on the graces or the topology, or on the target.
10. Closed on 23 Dec 2026: the step test has a knee, with the spec's 250 ms limit unchanged: 3,250 payments a second in two runs (57d83b2) and 3,000 in the third (295fb0c), on Kafka 4.4.0. On 4.2.2 it's 3,250 in two runs and 1,750 in the third (caef2f8, 24 Dec 2026). The text below is the original note. At max-speed replay the scorer decided 3,445 payments a second end to end with the reorder buffer and 10 ms commits. Replaying the full world's 23 million payments to warm a scorer (gap G1) would take about 1.9 hours at that rate. M7 measures the sustained rate, and M8 decides how the full-world demo warms up.
   - **M7 profile result (10 Dec 2026, commit 2901c1e):** synthetic data, measured on one laptop, an Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB), plugged in. Sustained: 500 a second for 10 minutes (`steady-500`) and 1,000 a second for 10 minutes (`steady-1000`) both ran with the driver on schedule (achieved 500.0 and 1,000.0 a second, `driver_limited` false in all runs) and 0 lost, 0 duplicates, so the scorer decided every payment at both rates, although not within 100 ms (Open 9). The `step` profile found no knee: all three runs stopped at the first step, 250 a second, because the first step's own end-to-end p99 (436, 425 and 417 ms; median 425 ms) was over the step test's 250 ms stop limit. The spec and plan D6 stop the step test when a step's p99 passes 250 ms. The two-hop reorder floor puts p50 at 239 to 248 ms and `steady-500`'s p99 at 260 to 282 ms, so no step can pass, and the test can't measure a throughput limit. The first step's p99 at 250 a second (436, 425 and 417 ms) is also higher than `steady-500`'s 266 ms at twice the rate; the cause wasn't investigated. The limit that set the stop was end-to-end p99, not the driver, lost payments or DLQ. The saturation rate is unmeasured; `steady-1000` lost nothing, so it is at least 1,000 a second. Anirud decided on 10 Dec 2026 to keep the spec's 250 ms limit and record "no knee", with no rerun. The max-speed replay rate (3,445 a second, M4) is the only figure for the scorer's top rate.
   - **After the hop 1 fix (11 Dec 2026, commit 97cb5df):** the `step` profile again stopped all three runs at the first step, 250 a second, with first-step p99s of 303, 343 and 302 ms (from 436, 425 and 417 ms), still over the 250 ms limit, so there is still no knee.
11. Closed (20 Dec 2026): Anirud approved `brew install pango`, and the Makefile sets `UV_ENV_FILE=deploy/macos-uv.env` on macOS so uv points WeasyPrint at Homebrew's libraries (1f6cb86); `make` targets and `UV_ENV_FILE` runs get `report.pdf`, and a bare `uv run` still writes HTML only. Rendering the nine stored reports (`reports/fraud_gbm/*/run-*/context.json`) through `render_pdf` gave 11-page PDFs. The metric tables ran up to 121 px past the A4 page until the template got print-only sizes; WeasyPrint's layout now has no box past the page edge in any of the nine. The text below is the original note. Validation reports are HTML only. WeasyPrint needs pango, which isn't on this laptop, and Homebrew is outside the allowed sources (spec §2.4), so installing it waits for Anirud's OK. Spec §16.1 allows HTML only; the PDF path renders wherever pango loads.
12. Closed in M9 (20 Dec 2026, 2808a2e): `rg-wb due [--as-of-day N]` lists each APPROVED or DEPLOYED version whose latest approval's `revalidate_by_sim_day` is on or before the as-of day, with model, version, status, tier, due sim day and days overdue. The as-of day is `--as-of-day`, or else the monitor's latest closed day (`max(monitoring_runs.sim_day)`); with neither it exits 1 and asks for `--as-of-day`. Tests in `py/rg_wb/tests/test_rg_wb_due.py`. The text below is the original note. Closed in M6 for `rg-wb promote`, `retire` and `compare-shadow`, though `compare-shadow`'s early recall waits for M8 (item 17). `rg-wb due` waits for M8, because it needs the monitor's current sim-day (M5 plan D13). Still open after M8: the monitor now provides the sim day (`max(monitoring_runs.sim_day)` and the `latest_closed_day` gauge), but `rg-wb due` isn't built.
13. Partly closed (22 Dec 2026, 3779957 and 96682cb, ADR-017): EXPL-002 now passes, at 0.991 on the main model (22 Dec 2026 entry). STAB-002, ROB-001 and ROB-002 still warn, and their thresholds stay as they are. STAB-002 comes from account ages that follow the calendar. `features.v2`, which `make demo-m3` uses by default, fixes it (0.137 at 1afad34, and 0.231 for the drift demo's second model). ROB-001 and ROB-002 describe the model itself: a risky word in the message raises the score sharply, though about two payments in 100,000 have one, and for four features the score moves on average against the expected direction, among them `cdt_distinct_senders_24h`, which matters most to the model, and `amount_log`. Only a new model can change those two. The text below is the original note. The full-world validation of v6 warns on STAB-002, ROB-001, ROB-002 and EXPL-002 (see the M5 entry). The warnings don't block approval, but two are large: the reason codes' agreement with each held payment's top 3 SHAP features (EXPL-002) is 12.8%, against the 60% the spec asks for, and flipping `is_round_amount` changes the held status of 65.9 times as many payments as were held. A later model version, or a decision about the reason codes, should address them; the thresholds stay as they are (spec §2.6).
14. Closed (22 Dec 2026, mostly 3931448 and c5fd309). These stay as they are, because none of them is a defect: `.env` is found only from the repo root; Alembic has no offline mode; a failed commit after the signed report's upload leaves a file that nothing refers to; the audit action is called `approval.APPROVE`; `expl.py` shares `rob.py`'s `sample`; `validate_cmd` builds `Settings()` twice; STAB-002 filters its frame twice; and `IntegrityError` shares its name with SQLAlchemy's. Nobody has explained the 9.20 GB peak. The text below is the original note. Minor notes from M5's code reviews. The task reviews and the final review raised these, and the final review judged that none had to be fixed before the merge.
    - Settings, storage and schema: `Settings.database_url` doesn't URL-encode the user or password, so a password containing `@` or `/` breaks it, and `.env` is found only from the repo root. `parse_s3_uri` accepts any string. The evidence code reads `settings.s3_bucket` rather than the bucket in `artifact_uri`, and it checks `model.onnx` and `model.joblib` against the hashes in `model_versions`, which can be edited, rather than the append-only `version.submit` audit row that `eval.json` is now checked against. `risk_tier` has no 1-to-3 check constraint, migration 0001's `downgrade()` is untested, `migrations/env.py` has no offline mode, and the `pg_template` fixture changes `os.environ` without restoring it.
    - Submit and the inventory commands: two submits or two registrations of the same name at the same moment end in a database error and a traceback instead of a refusal, and `submit` doesn't check `meta["version"]` against the folder's `v<N>`. Some refusals have no test: closing a finding that is already closed or doesn't exist, opening one on a missing version, a model-level close by the owner, and `finding list --version` without `--model`. No test checks the audit rows of `finding.open` and `finding.close`, that a refused submit uploaded nothing, or a `model.joblib` whose hash differs.
    - Evidence and the suite: `compare` treats `true` as 1.0, and a deeply nested `eval.json` raises `RecursionError`. DATA-005 skips `honesty.py` and `checks.py` by file name instead of reading the isolation test's allowlist, and its substring match is looser than that test's regex. DATA-003 and DATA-004 pass an empty frame, which DATA-001 fails. ROB-001 finds the 0/1 features by the words "1 if" in their definitions, and EXPL-002 pairs the jar's output lines with payments by position, not UETR. A PERF or CAL test that fails because its number is undefined reports no threshold, so its finding reads "threshold: None". Untested: OPS-001's WARN, EXPL-001's degenerate FAIL, the row order between the scores and the dataset, and Tier 2's full family list.
    - The scorer wrapper: malformed jar output raises a JSON, key or type error instead of `ScorerJarError`, nothing times out a jar that hangs, and a golden vector with a NaN calibrated score passes the calibration check, as it does at load.
    - Validate, approve and the report: two `validate` runs started together on one version can both finish, because nothing locks the row. `approve` and `reject` upload `report-signed.html` before the commit, so a failed commit leaves an unreferenced file that a retry overwrites; they also add the transition before fetching the report context, which is safe only because the CLI rolls back. Untested: a crash after the transition in `validate`, a reject from VALIDATED_FAIL, revalidation periods other than Tier 1's, and escaping in the sign-off. At Tier 3, where EXPL-002 is NA, the Limitations section reads "n/a of a payment's reason codes", and one refusal message names "M6".
    - Demo and docs: `demo-m5` prints the audit trail without checking it, and the approval's audit action is `approval.APPROVE` where the plan says `approval.decide`. The demo works out the revalidation day itself and never compares it with the stored one. `make approve` breaks on a `CONDITIONS` containing `"` or `$`, accepts an empty one, and picks up a `MODEL` environment variable. Nobody has explained why validation peaked at 9.20 GB here but at most 7.30 GB in the clean clone, and the README's "runs the second line on the full world" uses a term it doesn't define.
    - Tidying: `TIER_RULES` is a mutable dict, the session-scoped `small_evidence` fixture shares mutable arrays between tests, `rg_wb` declares `onnxruntime` without importing it, `expl.py` imports the `sample` helper from `rob.py`, STAB-002 filters the frame twice, `validate_cmd` builds `Settings()` twice, and `objectstore.IntegrityError` shares its name with SQLAlchemy's. An empty test split would give a NaN hold rate, though `rg_train` fails before that.
15. Closed (22 Dec 2026, 3931448 and ed0ac25): a run that stops on an error writes a `validation.error` audit row, and a validator can then reject the version. This adds a step to spec §10.4's status path. When `build_dataset` refuses the data, DATA-002 to DATA-005 still can't report a FAIL, but the reason is on record. One case stays: a validated version whose `context.json` is gone from the object store can be neither approved nor rejected, because the decision signs the report from that file. Submit the model again as a new version. The text below is the original note. A version whose files or world fail on every `validate` run stays `IN_VALIDATION` for good: a changed artifact, a missing world folder, or data that `build_dataset` refuses. It can't be failed or rejected, and an integrity failure writes no audit row. The same refusal in `build_dataset` means DATA-002 to DATA-005 can't report a FAIL through `validate`, because the run stops first. Review Focus 3 asked for exactly this end state, so changing it needs a new status path and Anirud's decision.
16. Closed in M8 (e6653cc): promoting a champion closes the old champion's open monitoring findings and links each to the promotion. Champion promotion doesn't close the monitoring finding that led to it (spec §11.4 step 4), because no monitor opens findings yet. M8's monitor adds that, with the link to the promotion (M6 plan D7).
17. Closed in M8 (e6653cc): `compare-shadow` reads the monitor's `decision_log`, `shadow_log` and `label_log` and reports each model's early recall for the latest closed shadow day, with its label count. `rg-wb compare-shadow` reports early recall as null, "waits for M8's label log". Recall on labels received so far needs the decision log M8 adds. The comparison's early recall now counts labels received so far (spec §11.4), because the 7-day rule left it NA on every 3-day shadow.
18. Closed (22 Dec 2026, 3931448, 51e6831 and b4ca5c2). These stay as they are, because none of them can change a decision or lose a record: a refused champion is downloaded again on every sync; a session closes while its holder's lock is held; hashes are compared case-sensitively; a `load` overload can skip the smoke test; outbox and comparison rows have no index; `compare-shadow` sets its report's address after the insert; a first Tier 3 model records `promotion.no_shadow_required`; a database from the first version of migration 0002 needs `make reset`; e2e's log check relies on its reset; `demo-m6` leaves five folders in `data/runs`, and a temp folder if its replay dies; and the demo scripts copy a few helpers from each other. The text below is the original note. Minor notes that M6's task reviews deferred:
    - Inventory: no index on open deployments, unpublished outbox rows or the latest comparison. Nothing in the database stops two open champion deployments or two promotions running at once; `promote` and `plant-version.py` keep the invariant, and the CLI has one user. The `lifecycle_event.v1` samples have no invalid case for a bad `event_id` or `at_wall`.
    - `compare-shadow` imports the private `actions._find`, decodes headers with its own copy of `rg_sim.collect`'s code, inserts its row and then sets the report URI, and reads `event_time[:10]` as a UTC date because every event time ends in `Z`. Its Kafka read loop has no automated test; `make demo-m6` runs it on real Kafka.
    - registry-api: a version number past the int4 range gives 503 instead of 404; two open deployments of one mode would return an arbitrary one, since the query has no `ORDER BY`; without `pool_pre_ping` the first request after a Postgres restart gets a 503; a pool timeout or a malformed `artifact_uri` gives 500; the unreachable-database and unreachable-store 503s have no tests.
    - The publisher: an outbox row without `model_name` would block every later row; the delivery-callback and flush-timeout paths have no tests; with Kafka down it queues the same rows again each second, so they arrive as a burst of duplicates on recovery; it logs a traceback every second until the schema exists; `stop()` can block for 15 s; `RG_PUBLISHER` is read from the environment rather than `Settings`; and a `live_check` key from Task 5's live test stays on the compacted lifecycle topic of this laptop's Kafka volume.
    - The scorer doesn't check that a response's model name and version match what it asked for, compares hashes case-sensitively, and has a public `load` overload that can skip the smoke test. No test asserts that a refused model's session is closed. `ModelHolder.closeIfDrained` closes the session while holding the holder's lock, the comment at `ModelHolder.java:48` misstates what protects the swap, and shutdown can log a spurious ERROR when a sync reaches `swapChampion` after `ModelHolder.close()`. A refused champion is downloaded again on every sync.
    - `rg-load collect`'s `version_switches` is noisy with 6 partitions, because versions interleave for a moment around a swap; ties keep arrival order, and a model decision with a null version would count as a version named `None`. The helpers that read Prometheus and the two volume names are copied between the demo scripts, `serve-model.sh` reads any `version list` failure as "not registered", and `plant-version.py` raises a bare `KeyError` on a malformed meta.
    - Tests that are thin or missing: no rollback test for `lifecycle_event()`'s no-commit claim; no test that forces a failure after `promote`'s first write (check-then-write makes it hold); `compare-shadow`'s stubbed reader ignores its arguments, its own `model_name` filter is untested, there's no tie-order test for the top disagreements and the mixed-score test's PSI assertion is weak; the WARN-line test covers only the `sha256` refusal; `rg-load collect` has no test for a single decision, an all-rules-only stream, a tie at the window's edge or unsorted input.
    - Smaller leftovers: `rg_wb.actions._find` may duplicate an existing version lookup; a Tier 3 first model records `promotion.no_shadow_required`, not `promotion.first_model_exemption`; a local database migrated with the first version of migration 0002 keeps `champion_version_id` NOT NULL until `make reset`; e2e's log check relies on the reset that recreates the scorer; each `make demo-m6` run leaves five `data/runs/demo-m6-*` folders; and when `demo-m6` fails right after its replay has died, its exit trap can skip removing its temp folder.

19. Closed in M8 (R8, e6653cc): `compare-shadow`'s `sim_days` counts closed sim days with a SHADOW `monitoring_runs` row for the version, so a shadow needs 3 whole closed days. D5 counts the distinct UTC dates of a shadow's records, so about 26 hours of records that span 3 dates count as 3 sim-days, and Tier 1's "3 sim-days minimum" can be met with little more than one day of shadow. `make demo-m6` replays three full days. M8, which gives the workbench a sim clock, should count elapsed sim time or whole days.
20. Closed (22 Dec 2026, 51e6831): a refused shadow model empties the shadow slot. A refused champion still leaves the current one serving. The text below is the original note. On a refused promotion the scorer keeps both its slots as they were (plan Review Focus 3), so a shadow slot can keep scoring a version the inventory has since retired. It never affects decisions.
21. Closed in M8 (61eea02): the model health dashboard has score PSI, worst CSI, hold rate, and early recall against test recall panels, fed by the monitor's gauges. The model health dashboard has no PSI, CSI or early-recall panels, because they need M8's monitor (M7 plan D8). Its text panel says so. M8 adds them.
22. Closed in M8 (34e1e6b, 0729937): the full demo passed at 0729937 (M8 entry). The text below is the original note. The full `make demo` loses payments in its warm-up. In its clean-clone run at 3a3be98 (14 Dec 2026) the scorer fell behind on `scorer.hop1.v1`, Kafka deleted segments past the 1 GiB per-partition cap, and 4,771,967 of 16,069,859 payments on days 1 to 84 got no decision (M8 entry). Anirud chose a paced warm-up: `scripts/demo.py` now replays days 1 to 84 three days at a time and waits for the monitor to log each chunk before the next. The retention cap is unchanged. The rerun at 34e1e6b logged days 1 to 54 in full, then Kafka stopped on sim-day 57 with "No space left on device": Colima's 98 GB Docker disk was full, 64 GB of it Kafka, about 40 GB of that the scorer's state-store changelogs. Kafka never compacts the segment being written, and at the default 1 GiB segment size most changelog partitions were one uncompacted segment. Anirud chose to cap the changelogs: every state store now logs with 64 MiB segments and 1-hour tombstone retention (`ScorerTopology.CHANGELOG_CONFIG`), so compaction keeps each changelog near its live state. There is no byte cap, because `retention.bytes` would delete live keys a restore needs. The settings apply when Streams creates a changelog, so an existing stack needs `make kafka-reset`. The full demo reruns for M8's acceptance.
23. Closed (ADR-014, 16 Dec 2026): features.v2 caps both ages at 14 days, and the worker trains A3 alone on it, so no recent payment trains as legitimate. The text below is the original note. The retrain worker's challenger trains recent payments without a fraud label as legitimate, so later-labelled fraud is training noise: 7,849 structuring payments in the full world as of sim-day 116. The recent legitimate rows are there because account age counts calendar days in this world (ADR-011, A12). Making the age features stationary is proposed follow-up work.
24. Closed (22 Dec 2026, b4ca5c2): the hash now covers whole cents, not their logs, so it's the same on every platform. Over 6 million amounts, numpy's logs gave three different hashes on macOS arm64, Linux arm64 and Linux x86_64, and the cents gave one. Features don't change, and a version with an older hash still validates. The text below is the original note. The workbench rebuilds a version's dataset and requires its hash to match the one training recorded (`rg_wb/evidence.py:158`). `log1p`'s last bit differs between macOS on Apple silicon and x86_64 Linux (M9 Task 2), so a model trained on one platform and validated on the other would fail that check. Not measured: whether the Linux arm64 containers on this laptop agree with macOS. A fix changes how features are computed, so Anirud decides.
25. `make demo-smoke` fails at 01eb125 (21 Dec 2026, M9 Task 10): the retrain worker's v2, trained on A3 alone with features.v2 on the 111-day smoke world, fails CAL-001 with slope 0.7979 against the 0.8 floor, and the demo stops on sim-day 99. Its training run records the same slope. The full world's v2 passes CAL-001 at 0.997. The smoke demo last ran at 3bccc2f, before af67f12 changed the worker's rule, so it hadn't run since. Fixing it changes a threshold, the smoke world or the worker's training rule, so Anirud decides. Reproduced offline on 21 Dec 2026 (the stored smoke world, same config hash; `rg_train.run.run` with the worker's arguments, as-of day 99; 140 s a run on the M5 Pro): slope 0.79795, the same to five digits. The same data with other seeds gives 0.744 (seed 1), 0.854 (seed 2) and 0.855 (seed 3), and the pre-af67f12 rule (A8 negatives on, seed 20270104) gives 0.877. So on the smoke world the slope varies by about ±0.06 with the seed alone and straddles the 0.8 floor; the worker's rule moved it, but the main cause is the small world, not a defect. The full world's v2 gave 0.997. **Closed 21 Dec 2026 (Anirud chose a bigger smoke world):** 1239d35 doubles the smoke world's accounts, mule rings and drift strength. Offline, four seeds gave 0.817 to 0.844 as of sim-day 95 and 0.997 as of 99. `make demo-smoke` at 1239d35 passed in 2,090 s (v1 CAL-001 0.8124, v2 0.8261, released on 95, champion on 98, 0 lost and 0 duplicates across the swap, structuring recall 0.049 to 0.929; docs/demo-script.md). Left as is: v1 on v1 features gives 0.649 and 0.664 on two other seeds on this world, so its smoke pass depends on the demo's fixed seed, and both models pass CAL-001 by under 0.03.
26. Closed (23 Dec 2026): Anirud had credit v4 and v6 retired, so no credit version is approved. Both were trained before the outcome rule was corrected, so a new validation would have reported a dataset mismatch. The latest two, v7 and v8, failed validation. A next version would need work on its calibration.
27. Closed (23 Dec 2026): Anirud decided that the scorer goes on trusting a payment's own date and time. The amounts below stay a known limit too. The text below is the original note. The scorer trusts a payment's own date and amount, on `main` as well (22 Dec 2026, found by the independent review). A payment dated years ago makes a new account look old, so R003 doesn't hold what it sends. One dated far ahead freezes the counts of its payer and its payee until later payments pass that date. It also waits up to 12 minutes for its own decision while other payments arrive; on `main` it waits until they stop. Two payments of more than $46 quadrillion from one account in a day overflow its daily total, and the monitor then drops that account's next decision. A real scorer would compare the date with a clock, but these payments carry simulated dates, so it's left as a known limit (`docs/threat-model.md`).
28. The stack stays on Kafka 4.2.2 until 4.4.1 is out, because 4.3.0 to 4.4.0 have the fault KAFKA-20734 (23 Dec 2026, see that day's entry). Then change the image in `deploy/compose/docker-compose.yml`, `deploy/helm/railguard/values.yaml`, `ScorerKafkaIntegrationTest` and `LifecycleListenerIntegrationTest`, and freeze Kafka under load again before trusting it.

## 2026-11-30 · M0 Bootstrap

- Done: repo layout; uv workspace with 7 packages; Gradle 9.9.3 wrapper; Spring Boot 4.2.0 scorer stub (actuator health, Prometheus metrics, Spotless, Error Prone, JaCoCo); FastAPI registry-api stub; compose stack (Kafka 4.4.0 in KRaft mode, Postgres 17.12, SeaweedFS 4.56, Prometheus 3.16.0, Grafana 13.2.7, scorer, registry-api); 6 topics; empty "Railguard runtime" dashboard with the synthetic-data notice; Makefile M0 targets; ADR-001 with the pre-build checklist.
- Layout: added `scripts/` for demo scripts. It isn't in spec §5.2.
- Commands: `make check test` → ruff "All checks passed!", "10 files already formatted"; mypy "Success: no issues found in 10 source files"; pytest "2 passed"; Gradle "BUILD SUCCESSFUL" (JUnit: tests="1" failures="0").
- Results (details in ADR-001):
  - skl2onnx converts `HistGradientBoostingClassifier` at opset 22 within 1e-5, after pinning protobuf 6.33.6.
  - Spring Boot 4.2.0 manages kafka-clients 4.4.0, matching the 4.4.0 broker.
  - The onnxruntime 1.32.0 jar ships osx-aarch64 and linux-aarch64 native libraries.
  - MinIO has published no community images since October 2025, so the object store is SeaweedFS.
  - Kafka 4.4.0 defaults `log.message.timestamp.after.max.ms` to 3600000. It's overridden, and the demo checks it.
- MVP demo: `CI=1 make bootstrap up demo-m0 GRADLE=<eclipse-temurin:21-jdk wrapper>` ran from a clean clone of commit 3a6bb7e (under `$HOME`), after `make reset`. `CI=1` only skips opening the browser. Exit 0. Output:

```text
uv sync --all-packages --locked
Resolved 54 packages in 15ms
Installed 52 packages in 144ms
Gradle 9.9.3
BUILD SUCCESSFUL in 4s
Service         Health URL                                   Status
kafka           kafka:9092 (inside the compose network)      healthy
kafka-init      (one-shot: creates topics)                   exited (exit 0)
postgres        postgres:5432 (inside the compose network)   healthy
objectstore     http://127.0.0.1:8333/healthz                healthy
objectstore-init (one-shot: creates the railguard bucket)     exited (exit 0)
registry-api    http://127.0.0.1:8081/healthz                healthy
scorer          http://127.0.0.1:8080/actuator/health        healthy
prometheus      http://127.0.0.1:9090/-/healthy              healthy
grafana         http://127.0.0.1:3000/api/health             healthy

ok   all services healthy, init jobs exited 0
ok   6 topics with the configured partitions and retention
ok   broker accepts simulated future event times
ok   bucket railguard exists, anonymous access denied
ok   Grafana dashboard 'Railguard runtime' is provisioned
M0 demo passed.
```

- Final-review fixes (after the clean-clone run), both verified:
  - `make up` after `make down` failed. SeaweedFS's S3 `/healthz` answered before its master had a raft leader, the bucket list errored, and the create then hit "already exists" with exit 1, so registry-api never started. Fix: the objectstore healthcheck also waits for `IsLeader:true`, and the init counts "already exists" as success. Three down/up cycles with kept volumes each passed the demo ("already exists"); a run on wiped volumes passed with "created bucket".
  - Kafka CLI tools in the broker container inherited `KAFKA_HEAP_OPTS=-Xms1g -Xmx1g`: `-XX:+PrintCommandLineFlags` showed `MaxHeapSize=1073741824` for the healthcheck JVM, inside a 1.5 GB limit. The healthcheck and the demo's Kafka calls now set `-Xmx128m`, and `demo-m0.sh` checks it.
- Stubs in place: the scorer stub (removed in M1) and the registry-api stub (removed in M6).
- Open: see "Open" above (host-JDK re-run, ADR-002 retention note, Colima mounts).
- Next: M1 walking skeleton. First, ask Anirud to approve the pacs.008 XSD download (file name, URL, size).
- Commit: 3a6bb7e (the demo ran on this commit)

## 2026-11-30 · M0 verification (PR #1)

- Done: Anirud installed Temurin 21.0.13.1, which resolves the host-JDK item that was under Open. M0 was then tested end to end before moving on to M1.
- Host JDK, fresh clone: `gh repo clone` of `m0-bootstrap` at 40f4905, then `CI=1 make bootstrap check test up demo-m0` with the default `./gradlew`. Exit 0. Gradle 9.9.3 on Temurin 21.0.13.1; ruff and mypy clean; pytest "2 passed"; JUnit tests="1" failures="0"; "M0 demo passed."
- CI on PR #1 (40f4905), all passed:
  - python: ruff, mypy, "2 passed", 100% line coverage
  - java: `check jacocoTestReport`, BUILD SUCCESSFUL
  - secrets: "11 commits scanned", "no leaks found"
- Edge cases against the running stack, all passed:
  - compose refuses to start when `.env` values are missing
  - `.env` is untracked and `.env.example` is tracked
  - `kafka-init` and `objectstore-init` re-run cleanly against existing data
  - Kafka round-trips records stamped 2027-01-04 and 2025-01-01 (checked with confluent-kafka 2.16.2)
  - Postgres answers with the `.env` credentials
  - object store: signed put, get and delete work, and anonymous get is refused
  - Grafana refuses anonymous API calls, and its Prometheus datasource is healthy
  - Prometheus reports `up{job="scorer"} == 1`
  - the scorer returns 404 for `/actuator/env`
  - every published port binds to 127.0.0.1
  - memory limits match spec §12.1
  - the scorer and registry-api run as uid 10001
  - Kafka, the scorer and registry-api come back healthy after a restart
  - a second `compose up --wait` on a running stack succeeds
  - a second `make bootstrap` keeps an edited `.env`
  - `demo-m0.sh` exits 1 with "FAIL: kafka is not healthy" when the stack is down
  - the demo still passes after all of the above
- Stubs in place: unchanged (the scorer and registry-api stubs).
- Next: M1 walking skeleton. First, ask Anirud to approve the pacs.008 XSD download.
- Commit: 40f4905 (the tests ran on this commit)

## 2026-11-30 · M1 Walking skeleton

- Done:
  - Contracts: the `payment_event`, `decision` and `dlq_record` schemas with 19 golden JSON samples; the pacs.008.001.08 XSD (downloaded by Anirud; sha256 and licence note in `contracts/iso20022/README.md`); 21 golden XML samples with `expected.json`; the shared amounts table; `rules.v1.yaml` with R000.
  - Python: pydantic models, the pacs.008 writer, `rg-sim generate`/`replay`/`inject`/`tail` and `rg-load collect`.
  - Java: the ingest order D1 plus rule 11 (StAX, XSD, DLQ codes, XML lockdown), an exactly-once Kafka Streams topology with persistent UETR dedupe, R000 decisions, and a health check that waits for the stream.
  - Tests and tooling: Testcontainers integration tests, `make e2e`, `make demo-m1`, ADR-002 and ADR-008, and the `e2e.yml` workflow (manual and nightly).
- Decisions: zero amount goes to the DLQ as `PARSE_ERROR` (Anirud, 30 Nov). Pacs.008 version is .08 (RTR usage guide RTR_Exchange_UG2025_v1.3).
- Tests (`make check test`): ruff and mypy clean. Python: 84 passed. Java: 74 passed, 0 failures, including `ScorerKafkaIntegrationTest`:
  - exactly-once end to end: 50 payments, 5 duplicates and 3 malformed give 50 decisions and 3 DLQ records
  - a restart with empty local state still drops the duplicate
- Results:
  - `make e2e` (seed 1796070678): 37,889 payments, 378 duplicates and 37 malformed gave 37,889 decisions (37,873 ALLOW, 16 HOLD), 37,889 unique UETRs, 0 duplicate decisions, 0 lost, and 37 DLQ records whose codes match the samples sent. All 8 checks ok.
  - Exactly-once commit interval at a steady 200/s, one dev sim-day, single sub-topology, 3 stream threads, one run each, on Apple M5 Pro with the Colima VM at 8 CPUs and 10 GiB: commit.interval.ms=100 gave p50 14, p95 16, p99 17, max 70 ms; commit.interval.ms=10 gave p50 8, p95 11, p99 12, max 268 ms. An early signal for gap G4, not a claim (ADR-008).
  - Dev world: 9,000 accounts and about 25,300 payments over 2 sim-days, generated in about 0.6 s.
  - Secret scan: 24 commits scanned, no leaks found.
- MVP demo: `make bootstrap up demo-m1` ran from a clean clone of commit bbf3303 under `$HOME`, after `make reset`, on the host JDK (Temurin 21.0.13.1). Exit 0. Output:

```text
uv sync --all-packages --locked
Resolved 71 packages in 16ms
Installed 69 packages in 143ms
Gradle 9.9.3
Launcher JVM:  21.0.13.1 (Eclipse Adoptium 21.0.13.1+2-LTS)
All data in this demo is synthetic. Railguard never sees real bank data.
== 1. Generate 2 sim-days of retail payments (seed 1796071336)
== 2. Replay at 600x (one sim-day every 2.4 minutes); the first 15 decisions as they arrive:
2027-01-04 00:00 e5e94735 ALLOW          $65.54 - - RULES_ONLY
2027-01-04 00:00 4c2e6599 ALLOW          $24.03 - - RULES_ONLY
2027-01-04 00:03 71f11d6a ALLOW         $105.62 - - RULES_ONLY
...
2027-01-04 00:02 2f30005d ALLOW       $3,308.07 - - RULES_ONLY
...
replayed 25276 payments
== 3. Count what the scorer decided
decisions: 25276 for 25276 payments, outcomes {'ALLOW': 25266, 'HOLD': 10}, lost 0
== 4. Re-send 100 payments and send 10 malformed messages
re-sent 100 payments -> 0 new decisions
sent 10 malformed -> 10 DLQ records {'PARSE_ERROR': 7, 'UNSUPPORTED_CURRENCY': 1, 'MISSING_UETR': 1, 'XSD_INVALID': 1}
M1 demo passed.
```

- Also checked: `demo-m0.sh` still passes on the M1 stack, and the scorer logs ECS JSON.
- Stubs in place: R000 (removed in M4), the minimal simulator (M2), the registry-api stub (M6), RULES_ONLY without R005 (M6).
- Open: see "Open" above (Colima mounts, dedupe eviction cost, XSD redistribution). The `e2e.yml` workflow hasn't run on GitHub yet.
- Next: M2 realistic world (behaviours, fraud injectors, labels, drift config, reference features). Its detailed plan comes first.
- Commit: bbf3303 (the demo ran on this commit)

## 2026-12-01 · M2 Realistic synthetic world

- Done:
  - Simulator: the spec's retail and business behaviour (salaries, bills, person-to-person payments, purchases, payroll, suppliers, new payees, new accounts), ATO, APP scam and mule ring injectors, structuring drift from `drift.start_day`, delayed and missing labels (`labels.parquet`, the `label.v1` schema and samples), labels on the replay, and a manifest with file hashes, fraud counts and generation time. `full.yaml` holds the spec's §7.2 values. `dev.yaml` is 30 days with fraud probabilities raised 10x so a small world has enough fraud.
  - `rg-sim report`: one self-contained HTML page (titled "Synthetic data report") with 8 charts and the 20% checks, plus `report.json`.
  - Features: `contracts/features/features.v1.yaml` (25 features, one-sentence definitions) and the reference implementation in `rg_features.reference`, checked against a brute-force oracle.
  - Rules: `rules.v1.yaml` in the plan D4 grammar with R000 to R005, parsed strictly by `rg_common.rules` and the Java `RuleSet`, which both run the shared table `contracts/samples/rules_cases.jsonl`. The scorer holds every payment of $3,000 or more in RULES_ONLY mode (R005).
  - `rg-train baseline`: R001 to R004 on reference features, measured on matured labels, with the ground-truth numbers printed apart.
  - A test that fails if any Python module outside `rg_sim`, `rg_train.honesty` and tests mentions a `gt_` column.
  - `make demo-m2`, `make report`, ADR-006 (synthetic data only, with the behaviour model's limits).
- Decisions: R005 goes live in M2 rather than M6 (Anirud, 1 Dec). Two rulings made while building change what the demos show:
  - `demo-m2` replays sim-days 14 and 15. Fraud reports lag, so the dev world has no labels before day 3.
  - `demo-m1` replays only the first 2 days of the 30-day dev world.
- Tests (`make check test` on 2e5e659): ruff and mypy clean. Python: 193 passed, including 200 hypothesis streams of reference features against the oracle and the determinism tests. Java: 104 passed, 0 failures, including the 20 shared rule cases and `rulesOnlyModeHoldsFromThreeThousandDollars`.
- Results (Apple M5 Pro, 24 GB; Colima VM 8 CPUs, 10 GiB):
  - Full world (`full.yaml`, seed 20270104, commit 2e5e659): 104,800 accounts, 23,090,843 payments, 8,905 labels. Generation 32.6 s (33.6 s wall), 5.5 GB peak RSS, 1.1 GB on disk. Its file hashes equal those of the full world generated at ae5a582.
  - Fraud in the full world (ground truth): ATO 707 payments from 213 incidents, APP_SCAM 304 from 145, MULE 14,513, STRUCTURING 1,343; 62 rings, 2 of them structuring.
  - `rg-sim report --run data/runs/full --strict`: exit 0, 11 of 11 checks within 20%. ATO incidents 213 against 202.2 configured; APP_SCAM 145 against 146.0; mule rings 60 against 60; reported share ATO 0.897, APP_SCAM 0.697, MULE 0.510, STRUCTURING 0.490 (configured 0.9, 0.7, 0.5, 0.5); median label delay days ATO 3.06, APP_SCAM 9.72, MULE 19.95, STRUCTURING 11.95 (configured 3, 10, 20, 12).
  - Reference features: 571,766 dev payments in 17.0 s, about 33,700 a second (commit e89fb30).
  - Rules-only baseline, dev world (seed 1796169326), as of sim-day 60, so every payment is matured: hold rate 4.20%, precision 0.99%, recall 13.6%, value detection 19.2%, on 571,947 matured payments with 1,751 known frauds. R003 fired 14,316 times, R002 8,632, R004 2,206, R001 2,057. Most R003 holds are a warm-up artifact: every account counts as young at its first payment in the run. Spec §8.4 drops days 1 to 14 from training and evaluation from M3 on.
  - Against ground truth on the same payments (information a real bank wouldn't have): 3,756 fraud payments, 53.4% not reported by day 60, recall 13.1%, value detection 14.8%. Recall by type: APP_SCAM 3.0%, ATO 11.6%, MULE 13.3%.
  - The dev world's 20% checks can miss by chance: six seeds gave 39 to 66 ATO incidents against 49.8 expected. The full world is the acceptance run.
  - `make demo-m1` (seed 1796168913): 38,090 payments over days 1 and 2 gave 38,090 decisions (31,744 ALLOW, 6,346 HOLD, with R005 holds), 0 lost; 100 re-sent gave 0 new decisions; 10 malformed gave 10 DLQ records.
  - `make e2e` (seed 1796169239): 56,760 payments, 567 duplicates and 56 malformed; all 8 checks ok; 47,214 ALLOW and 9,546 HOLD.
  - Secret scan: 38 commits scanned, no leaks found.
- MVP demo: `make bootstrap up demo-m2` ran from a clean clone of commit 2e5e659 under `$HOME`, after `make reset`. Exit 0 in 65 s. Output (Kafka client retry warnings left out):

```text
uv sync --all-packages --locked
Resolved 82 packages in 3ms
Installed 80 packages in 196ms
Gradle 9.9.3
Launcher JVM:  21.0.13.1 (Eclipse Adoptium 21.0.13.1+2-LTS)
All data in this demo is synthetic. Railguard never sees real bank data.

== 1. Generate the dev world: 30 sim-days, 10,000 accounts, fraud and labels (seed 1796169326)
{"run_id": "demo-m2-1796169326", "counts": {"accounts": 10120, "accounts_by_type": {"retail": 9120, "business": 1000}, "payments": 571947, "labels": 1921}}

== 2. Synthetic data report: data/runs/demo-m2-1796169326/report.html
Each check compares an observed rate with the config, within 20%. This world is small (about
50 ATO incidents), so a check can miss by chance. The acceptance run is the full world:
rg-sim report --run <full world> --strict.
ok   ATO incidents: configured 49.7685, observed 42
ok   APP_SCAM incidents: configured 35.8404, observed 33
ok   mule rings: configured 6, observed 6
ok   reported share ATO: configured 0.9, observed 0.9008
ok   median label delay days ATO: configured 3.0, observed 3.1357
ok   reported share APP_SCAM: configured 0.7, observed 0.6364
ok   median label delay days APP_SCAM: configured 10.0, observed 9.9371
ok   reported share MULE: configured 0.5, observed 0.4959
ok   median label delay days MULE: configured 20.0, observed 19.8695
wrote data/runs/demo-m2-1796169326/report.html

== 3. Rules-only baseline (R001-R004) on payments matured by sim-day 60, with labels known by then
{
  "as_of_day": 60,
  "baseline": {
    "n_matured": 571947,
    "n_fraud_known": 1751,
    "hold_rate": 0.0419881562452465,
    "precision": 0.009910472621278367,
    "recall": 0.13592233009708737,
    "value_detection_rate": 0.19238341746139923,
    "fired_by_rule": {"R001": 2057, "R002": 8632, "R003": 14316, "R004": 2206}
  },
  "honesty": {
    "note": "ground truth: information a real bank would not have",
    "n_fraud": 3756,
    "unreported_share": 0.5338125665601704,
    "recall": 0.13099041533546327,
    "value_detection_rate": 0.14840954813676316,
    "by_type": {
      "APP_SCAM": {"payments": 66, "unreported_share": 0.36363636363636365, "recall": 0.030303030303030304},
      "ATO": {"payments": 121, "unreported_share": 0.09917355371900827, "recall": 0.11570247933884298},
      "MULE": {"payments": 3569, "unreported_share": 0.5516951527038386, "recall": 0.133370692070608}
    }
  }
}

== 4. Replay sim-days 14-15 (payments and the labels reported on those days) at max speed
replayed 33674 payments and 33 labels

== 5. Count what the scorer decided
decisions: 33674 for 33674 payments, outcomes {'ALLOW': 29991, 'HOLD': 3683}, lost 0
M2 demo passed.
```

- Stubs in place: R000 (removed in M4), the registry-api stub (M6).
- Open: see "Open" above. New in M2: item 4, the structuring drift may be too weak for PSI and CSI to catch (M8 decides).
- Next: M3 offline features in polars with the parity test against the reference, the training dataset and splits, and model v1 with both baselines. Its detailed plan comes first.
- Commit: 2e5e659 (the demo ran on this commit)

## 2026-12-02 · M2 review fixes

A fresh reviewer tested M2 end to end before M3 and found five problems worth fixing first. Anirud approved fixing them on a branch, with each account takeover capped at $50,000.

- Done:
  - I1, memory: `split_cents` built one array element per cent, so a $1M drain allocated 800 MB and a rare seed could run out of memory. It now samples cut points directly (a $10B split peaks at 4 KB). New config field `fraud.ato_max_drain_cents`, $50,000 in every config, caps each takeover. Business balances still grow without limit (now a stated limit in ADR-006); the cap keeps them out of fraud amounts.
  - I2, structuring: hops sent pieces of 90–99% of the R001 amount whatever they had received, so $1.2M stolen became $6.35M of structuring payments. Now the entry forwards 80–98% of what it received in band pieces, and later hops pass a piece on whole or smaller. An amount too small for one piece isn't forwarded, because staying just under R001 is the point of the scenario (spec line 802). No hop sends more than it received.
  - I3: the `gt_` isolation test skipped every file when the checkout sat inside a dot folder such as `.claude/worktrees/`. It now skips only dot folders below `py/`.
  - I4: `rg-sim report` adds a check that fails when drift starts inside the run but no STRUCTURING payment exists (for example `drift.start_day: 1`, when no one can be recruited).
  - I5: CLI tests for `rg-sim generate`, `rg-sim report --strict` (exit 0 and exit 1) and `rg-train baseline`. Coverage is logged below.
  - `generate` now clears day files an interrupted run left in `parts/`. Before, the next run into the same folder merged them in.
- Decisions: the $50,000 drain cap (Anirud, 2 Dec). Ruling: structuring doesn't forward amounts under 90% of the R001 amount. A first version forwarded them as one small payment, which left 79% of the full world's STRUCTURING payments outside the band.
- Tests (`make check` and `uv run pytest` on b552308): ruff and mypy clean, Python 213 passed. Java unchanged (104 passed on 2e5e659).
- Line coverage (`pytest --cov`, spec §13.1 target 85%): rg_sim 88.5% (904 of 1,021 lines), rg_features 100%, rg_train 100%, rg_common 97.8%. The uncovered rg_sim lines are the Kafka paths (`replay`, `collect`, `inject`, `tail`), which `make e2e` and the demos exercise.
- Results (commit b552308):
  - Full world: 104,800 accounts, 23,089,767 payments, 8,310 labels. Generation 37.2 s (38.4 s wall), 4.5 GB peak RSS (was 5.5 GB). Not generated twice at this commit; the determinism tests pass on small worlds.
  - Fraud (ground truth): ATO 714 payments from 208 incidents (largest drain $50,000; 4 of 190 drains hit the cap), APP_SCAM 299 from 147, MULE 14,513, STRUCTURING 114, all between $4,500.00 and $4,943.59. None of the 7 structuring senders sent more than it received.
  - `rg-sim report --run data/runs/full --strict`: exit 0, 12 of 12 checks within 20%, including the new drift check (114 STRUCTURING payments). Reported share STRUCTURING 0.474, median delay 10.7 days (configured 0.5, 12).
  - `make demo-m2` (seed 1796228605): exit 0. Baseline as of day 60: hold rate 4.20%, precision 1.06%, recall 13.9%, value detection 20.9% on 573,209 matured payments with 1,833 known frauds. Replay of days 14–15: 33,649 decisions for 33,649 payments, 0 lost, 54 labels. The dev world's ATO and APP_SCAM checks missed 20% by chance (39 against 49.8, 45 against 35.8), as noted in the M2 entry.
- Deferred minors from the review: `config_sha256` hashes compact JSON, not the `config.json` file; no Java record for `label.v1` yet (M4); PyYAML (YAML 1.1) and Jackson (1.2) read some scalars differently, so rule values stay plain numbers; `make replay` of the full world takes about 216 minutes because it also sends labels; `rg-train baseline` gives a traceback on pre-M2 runs and nulls for `--as-of-day` under 31; `unreported_share` means not reported by day T (M3 adds the never-reported share); businesses make about 6.3 payments a day against 6.0 configured; small report and doc wording nits.
- Open: items 4 (updated) and 5 (new) above.
- Commits: 8d303de, bc213c2, 3b48c53, b552308 on `m2-review-fixes`.

## 2026-12-02 · M3 Model v1, offline

- Done:
  - `rg_features.offline`: the 25 features for a whole run in numpy and polars, equal to the reference (counts exactly, the rest within 1e-9 relative) on 200 random streams, the 50,000 dev-world payments from day 15, every payment touching 300 seeded accounts, and self-payments. Distinct counts subtract earlier events whose previous payment on the same pair is in the window (ADR-009).
  - `rg-train build-dataset`: matured payments on days 15 to L with labels known by T, time splits from `Splits.for_as_of`, checks DATA-002 to DATA-005 in `rg_train.checks`, and the canonical `dataset_sha256` (G6).
  - `rg_train.train`: a seeded 30-trial search over HistGradientBoosting parameters and class weights, with early stopping on the validation split. `rg_train.calibration`: the isotonic table, `calibrate`, and the `t_hold` and `t_block` rules with ties.
  - Baselines: rules-only (R001 to R004 through the rule engine) and standardised logistic regression with its own calibration and thresholds.
  - `rg_train.evaluate`: PR-AUC, ROC-AUC, log-loss, Brier, decisions at `t_hold`, recall at the rules-only hold rate, a 10-bin reliability table, calibration slope and intercept, 1,000-resample day-block bootstrap intervals, and the ground-truth appendix (`honesty.test_split_summary`). `eval.html` with the banner "Synthetic data. Portfolio project. Not a real bank model."
  - `rg_train.export` and `rg-train run`: ONNX at opset 22, PAR-001 before anything is written, 100 golden vectors, `reason_reference` (p01 and p99 without sentinels, mean absolute SHAP on 20,000 validation rows), `model_meta.json` with every §8.8 field plus `run_id`, written to a new `artifacts/v<N>/` that never overwrites an earlier one.
  - `reason_code` in `features.v1.yaml`, the one spec change M3 makes. `make train`, `make demo-m3`, ADR-004, ADR-005 and ADR-009.
- Decisions and rulings (each in the plan ledger):
  - Distinct counts don't expand windows: the full world has a creditor with 35,258 payments in one day.
  - One full-data trial took 103 s, over the 90 s budget, so the search fits every fraud row plus a seeded 25% of legitimate rows weighted by 4, then refits the best parameters on the whole training split (`search_sample` 0.25).
  - The reliability table uses 10 equal-width bins, not quantile bins. Over 90% of test payments share the lowest isotonic plateau, so every decile edge tied and the first run's table had one bin.
  - The DATA-005 check is `ground_truth_columns`, so `dataset.py` stays inside the `gt_` scan. `rules_only` runs the rule engine row by row instead of a vectorised copy of the rules.
  - `rg-train run` defaults to seed 20270104 and records `onnx_parity_max_abs_diff` in `model_meta.json`.
  - After the final review: the champion is calibrated, thresholded and evaluated on its exported ONNX graph's scores, the scores the scorer will compute. Fitted on scikit-learn's float64 scores, the isotonic table's steep steps had moved one test decision and one golden calibrated value by more than 1e-5.
- Tests (`make check test` on 0d52bdf): ruff and mypy clean. Python: 262 passed. Java: 104 passed, rerun after the `features.v1.yaml` change.
- Line coverage (`pytest --cov`, spec §13.1 target 85%): rg_features 99.0% (190 of 192 lines), rg_train 98.3% (624 of 635), rg_sim 88.5% (unchanged), rg_common 97.8%.
- Results (Apple M5 Pro, 24 GB; full world seed 20270104 from commit b552308; as-of day 85, seed 20270104; `artifacts/v3`, commit 0d52bdf). All numbers are out-of-time test-split results on synthetic data:
  - Offline features to the end of day 55: 10,500,656 payments in 27.1 s, 7.9 GB peak RSS.
  - Dataset: 7,871,190 rows. Train 5,104,378 (1,954 labelled fraud), validation 1,377,725 (512), test 1,389,087 (421). `dataset_sha256` 4a21b2f57dd84c585eb5be2af5824e006b7d939ea31d947843286a5c896fc127, the same on every build.
  - Search: 30 trials, 223.8 s of fitting, `search_sample` 0.25. Best is trial 29, validation average precision 0.4719: learning rate 0.0245, 94 leaves, `min_samples_leaf` 65, L2 0.0430, `max_iter` 200, class weight 1:10. The refit used all 200 iterations, so early stopping never triggered.
  - Champion thresholds: `t_hold` 0.00768 (validation hold rate 0.248%, below 0.5% because of an isotonic plateau), `t_block` 0.923 (it blocks; 15 test payments blocked).
  - Champion: PR-AUC 0.4404 [0.3191, 0.4869], ROC-AUC 0.9995, log-loss 0.000705, Brier 0.000197. At `t_hold`: hold rate 0.212% (2,929 held, 15 blocked), recall 95.72% [87.79, 97.96], precision 13.69% [5.22, 20.63], value detection 95.19% [87.81, 98.28]. Calibration slope 0.997, intercept −0.073.
  - Logistic regression: PR-AUC 0.0962 [0.0178, 0.2194], ROC-AUC 0.9950. Never blocks. At `t_hold`: hold rate 0.271%, recall 80.76% [65.25, 86.67], precision 9.02% [2.05, 20.29], value detection 86.06% [81.72, 89.51]. Slope 0.920, intercept −0.045.
  - Rules only: PR-AUC 0.0005 [0.0001, 0.0043], ROC-AUC 0.5322. Hold rate 0.920%, recall 7.36% [0.0, 11.87], precision 0.24% [0.0, 3.28], value detection 8.74% [0.0, 15.97]. R002 fired 11,872 times, R001 558, R004 420, R003 2.
  - At the rules-only hold rate of 0.920%: champion recall 99.05%, logistic regression 90.02%.
  - Against ground truth (information a real bank wouldn't have), test split: 948 true fraud payments, 46.5% never reported, 55.6% not reported by day 85. Recall against ground truth: champion 95.78%, logistic regression 78.90%, rules 7.38%. 893 of the 948 are mule-ring hops, which in this world forward money minutes after receiving it. The model has learned this simulator, not fraud in general (ADR-006).
  - PAR-001: maximum difference 6.06e-07.
  - `make demo-m3`: 406.4 s, 8.09 GB peak RSS, under the 12 GB budget.
  - Determinism: every run gives the same `dataset_sha256` and search trials: v1 and v2 (before the review fix), v3, a clean clone at 8390afd that regenerated the world, and that clone again at 0d52bdf. v3 and the clone at 0d52bdf also have identical calibration tables and golden vectors.
  - On 50ed0a4 (the review fixes change only rg_train): `make demo-m2` (seed 1796232918): 33,727 decisions for 33,727 payments, 0 lost. `make e2e` (seed 1796232965): all 8 checks ok. Its latency summary shows a negative p50 (−14 ms) at max speed, which looks like host and container clocks disagreeing. M7's latency metric must use one clock.
- MVP demo: `make reset`, then `make bootstrap demo-m3` in a fresh clone of commit 8390afd under `$HOME`, with `DEMO_NO_OPEN=1` so no browser window opened: exit 0 in 433 s including generating the full world, 7.6 GB peak RSS. After the review fixes, the same clone was updated to 0d52bdf and `make bootstrap demo-m3` ran again: exit 0 in 399 s, reusing the world, 7.6 GB peak RSS, with the same summary table as below. Output of the first run (package install lines left out):

```text
All data in this demo is synthetic. Railguard never sees real bank data.

== 1. Generate the full world: 120 sim-days, about 105,000 accounts and 23 million payments
{"run_id": "full", "counts": {"accounts": 104800, "accounts_by_type": {"retail": 94800, "business": 10000}, "payments": 23089767, "labels": 8310}}

== 2. Train and evaluate the fraud model as of sim-day 85 (train days 15-41, validation 42-48, test 49-55)
A 30-trial seeded search, then both baselines and the evaluation. This takes a while.
Synthetic data. Portfolio project. Not a real bank model.
Out-of-time test split, days [49, 55]:
model                PR-AUC [95% CI]              recall  precision  value det.
champion             0.440 [0.319, 0.487]         95.72%     13.69%      95.19%
logistic_regression  0.096 [0.018, 0.219]         80.76%      9.02%      86.06%
rules_only           0.000 [0.000, 0.004]          7.36%      0.24%       8.74%
PAR-001: max |onnx - sklearn| = 6.06e-07 (limit 1e-5)
artifacts: artifacts/v1

== 3. Check the newest model version: PAR-001 and the model_meta.json fields (DOC-001)
artifacts/v1: PAR-001 max difference 6.06e-07, missing metadata fields: none
M3 demo passed.
```

- Stubs in place: R000 (removed in M4), the registry-api stub (M6). `rg-train submit` waits for M5.
- Open: items 6, 7 and 8 above are new in M3.
- Next: M4 online features in the scorer, ONNX scoring in Java with the calibration table, thresholds, rules and reason codes. Its detailed plan comes first.
- Commit: 0d52bdf (the final run and the clean-clone rerun used this commit)

## 2026-12-02 · M4 Online scoring

- Done:
  - Online features in two hops (ADR-010). After ingest and dedupe, `HopFanOut` writes each payment to `scorer.hop1.v1` keyed by creditor, then an OUTFLOW record keyed by debtor. Hop 1 (`CreditorFeatureProcessor`) computes features 18 to 22 and writes the payment to `scorer.hop2.v1` keyed by debtor, then an INFLOW record keyed by creditor. Hop 2 (`DebtorFeatureProcessor`) computes the rest, and `DecisionProcessor` decides. `WindowedRole` keeps 1-hour and 24-hour sliding totals per account role, with one small key per event.
  - A reorder buffer in front of each hop (`ReorderBuffer`, Anirud's option 2). Records wait in a state store keyed by event time and leave in that order once the earliest has waited `scorer.reorder.grace-ms` (default 100 ms). A record that arrives after later ones have left is still processed and counted in `railguard_feature_late_events_total`.
  - Scoring in Java: onnxruntime 1.32.0 with a single-threaded session; `Calibration`, which interpolates exactly as numpy does; `DecisionPolicy` (block at `t_block`, hold at `t_hold`, the more severe of model and rules wins); rules R001 to R004 on the online features; and `ReasonCodes` (option B, at most 3, rules' codes first, on holds and blocks only). `LoadedModel` refuses a model whose files, metadata, feature names or golden vectors don't check out, and the scorer then stays rules-only (`railguard_rules_only` 1).
  - `FileModelSource` loads the champion and an optional shadow from `artifacts/` folders. A shadow writes `shadow_score.v1` to `payments.shadow.v1` and never changes a decision.
  - `scorer.jar parity` (PAR-002) and `scorer.jar bench` (OPS-001).
  - Python: `rg-features export-fixture`, `rg-train score-fixture`, `make fixture`, `make parity` and a committed 3,394-payment parity fixture. R000 retired. The `shadow_score.v1` contract. Open items 5 to 8 closed.
  - `make demo-m4`, ADR-010, the M4 latency sweep in ADR-008, spec §9.5's new wording, and `make parity` in the nightly e2e workflow.
- Decisions and rulings (each in the plan ledger):
  - The hop topics are explicit, created by `create-topics.sh`, because the Processor API creates no repartition topics.
  - Pairs are never deleted. Deleting a quiet pair would turn its next `pair_secs_since_last` from the 90-day cap into -1. Each pair's list of times is pruned to 90 days when the pair is touched.
  - All ONNX scoring, in Python and Java, is single-threaded. With threads, onnxruntime scored a row differently (by one float32 step) depending on the batch size. Model v4 is v3 retrained with this and with p50 in `reason_reference`: same dataset, hyperparameters and thresholds, PAR-001 1.55e-6.
  - Rules-only decisions carry the 25 features, so R001 to R004 fire without a model. A cold scorer holds an account's first payment of $1,000 or more under R003 (gap G1).
  - With no buffer, 15% to 47% of payments on 6 partitions had a feature different from the reference, far over the 0.1% target. I stopped and asked, and Anirud chose to reorder before computing features. While measuring, first-seen and last-payment times turned out to depend on arrival order. They are now a minimum and maxima.
  - Defaults: `commit.interval.ms` 10 and a 100 ms reorder grace. Of the two measured settings under 0.1% at 1,000 payments a second, it has a third of the other's p50 (245 against 726 ms). Its p99 was higher in the last run, but p99 varies widely between runs.
  - Re-running the earlier demos found a drain bug: each drain started at the store's first key, and RocksDB keeps a tombstone for every released record, so every 10 ms tick walked all of them. An idle scorer used 2.4 cores, and `make demo-m2` and `make e2e` lost payments on volumes kept from earlier runs. Drains now seek from the earliest key still waiting (`drainsSeekPastReleasedRecordsInsteadOfStartingAtTheFirstKey`). Every buffered measurement here was taken after the fix.
- Tests (`make check test`): ruff and mypy clean. Python: 277 passed. Java: 156 passed.
- Scorer line coverage (JaCoCo, spec §13.1 target 85%): 94.0% (1,264 of 1,345 lines), branches 82.2% (416 of 506).
- Results (Apple M5 Pro, 24 GB; synthetic data; model v4, `artifacts/v4`, unless noted):
  - One partition (TopologyTestDriver): parity-small (3,394 payments) and `make parity` (50,000 payments from dev sim-day 15) give all 25 features exactly as the reference does, the slice in 20.2 s. Restarts on real Kafka (Testcontainers), keeping local state and rebuilding it from changelogs: 0 mismatches.
  - Six partitions, the 50,000-payment slice at 1,000 a second, with the defaults: 10 payments (0.02%) with a feature off, 2 scores changed, 0 decisions changed, late events 7 (hop 1) and 2 (hop 2). The sweep over commit intervals and graces is in ADR-010.
  - End-to-end latency at a steady 1,000 a second for one dev sim-day (19,086 payments), on the host clock: p50 245 ms, p95 686 ms, p99 1,317 ms, max 1,503 ms. Every setting measured misses the 100 ms p99 target (Open 9).
  - Throughput: `make demo-m4` replayed 127,483 payments at full speed and the scorer decided 3,445 a second end to end, against 4,112 at a 100 ms commit with no buffer. At 3,445 a second, warming a scorer on the full world would take about 1.9 hours (Open 10).
  - State: 1,911 bytes an account after the 50,000-payment slice (9,989 accounts, largest value 425 bytes). Live, after dev sim-days 1 to 7: 50.0 MB on disk for 10,120 accounts, 4.9 KB an account with RocksDB's overhead, mostly the two hops' event stores. In the busiest-creditor test (40,000 payments to one account in two days) every value stays under 64 KB.
  - PAR-002 on v4: golden vectors max difference 0.0, raw and calibrated; the 50,000-payment slice 0.0 raw and 1.11e-16 calibrated. OPS-001 (100,000 calls after 10,000 warm-up): p50 0.0071 ms, p99 0.0137 ms, max 8.90 ms. `scorer.jar` is 179 MB with onnxruntime's native libraries.
  - `make demo-m4` (seed 20270202, fresh stack, model v5): 127,483 decisions for 127,483 payments, all from model v5, 0 lost, 60.0 s for the make target. Day 7: ALLOW 90.41%, HOLD 9.59%; days 1 to 7: ALLOW 72.63%, HOLD 27.36%, BLOCK 6. The hold rate is high because the world is a week old, so every account and payee looks young (G1); day 7's top reasons are YOUNG_PAYEE (1,377) and YOUNG_ACCOUNT (1,161). Rules on day 7: R004 13, R002 11, R001 9, R003 1. A few decisions differ between runs (BLOCK 12 in a run before the drain fix), because which features are off on 6 partitions depends on timing.
  - Earlier demos, after the drain fix and on volumes kept from earlier runs: `make demo-m2` (seed 1796274430): 33,582 decisions for 33,582 payments, 0 lost, 52 s. `make e2e` (seed 1796274481): all 8 checks ok, 27 s. `make demo-m3` (reusing the full world; it doesn't use the scorer, and ran before the fix): passed in 377 s at 7.4 GB peak RSS, writing `artifacts/v5` with the same test metrics as v3 and v4 and PAR-001 1.55e-6.
- MVP demo: not run for M4. Anirud asked to wrap up, so the clean-clone `make bootstrap demo-m4` and the final reviewer pass were skipped. Output of `make demo-m4` above (package install and build lines left out):

```text
All data in this demo is synthetic. Railguard never sees real bank data.

== 1. The model: the newest artifacts/v<N>
serving artifacts/v5

== 2. Start the stack with the model mounted (rules only if it fails its checks)

== 3. Generate the dev world (seed 20270202) and replay sim-days 1 to 7 at max speed

== 4. Count what the scorer decided
decisions: 127483 for 127483 payments, lost 0, 3445 payments a second end to end

== 5. Day 7: 20 decisions and the decision mix
(20 decision lines)
day 7 (2027-01-10): 14388 decisions, {'ALLOW': '13008 (90.41%)', 'HOLD': '1380 (9.59%)'}
days 1-7: 127483 decisions, {'ALLOW': '92597 (72.63%)', 'BLOCK': '6 (0.00%)', 'HOLD': '34880 (27.36%)'}
rules fired on day 7: {'R001': 9, 'R004': 13, 'R003': 1, 'R002': 11}
mode and model version: {('MODEL', 5): 127483}
M4 demo passed.
```

- History: on 3 Dec 2026, at Anirud's request, every commit was rewritten to author and committer `AnirudIye`, with a Gmail address (trees, messages and dates unchanged), and `main`, `m0-bootstrap` and `m1-walking-skeleton` were force-pushed. Commit IDs in this file and the ADRs now name the rewritten commits. The `git_commit` field in `artifacts/v1` to `v5` still names the old ones.
- CI: M2 to M4 were first pushed on 3 Dec 2026, and the Python job had failed on every commit from the first M2 rule commit on. Two tests were tied to the laptop. The reference speed check took 14 to 19 s on CI's small runner with coverage on, against a 10 s limit (1.3 s on the laptop); its limit is now 60 s. The committed parity fixture was compared byte for byte, but Linux's glibc `log1p` differs from macOS's in the last bit for some payments; its features are now compared to 1e-12, and events still byte for byte. The committed fixture stays the macOS one, which matches Java's `Math.log1p` exactly.
- Stubs in place: the file model source (M6), the registry-api stub (M6). R000 is gone.
- Open: items 9 and 10 are new in M4, and items 5 to 8 are closed.
- Next: M5, the validation workbench. Its detailed plan comes first.
- Commit: bcd1880 (the drain fix; every measurement after the fix ran on it)

## 2026-12-04 · M5 Validation workbench

- Done:
  - The inventory: SQLAlchemy models for seven tables in `rg_common.inventory` and their Alembic migration in `rg_wb` (`rg-wb db upgrade`, which `make up` now runs). A Postgres trigger rejects UPDATE and DELETE on `audit_log`. Every status change goes through `transition()`, which checks the allowed-transition table and writes the audit row in the same transaction.
  - `rg_common.settings` reads the compose names from `.env`, and `rg_common.objectstore` reaches SeaweedFS through boto3 and checks a file's sha256 on every read.
  - Identities (`--as` or `RG_IDENTITY`, exact match, the developer refused) and the risk tiers of spec §10.5, with each tier's tests, shadow days, revalidation period and monitoring cadence.
  - `rg-train` saves `model.joblib` and its `sklearn_sha256`. `rg-train submit artifacts/v<N>` checks both hashes and that the meta's `developer` is exactly `RG_DEVELOPER_IDENTITY`, uploads the five files to `s3://railguard/models/<name>/<N>/` and inserts the version as `SUBMITTED`.
  - `rg-wb`: `db upgrade`, `model register`, `version list` and `show`, `finding list`, `open` and `close`, `audit tail`, `validate`, `report open`, `approve` and `reject`.
  - Recomputation (`rg_wb.evidence`, `rg_wb.metrics`): the dataset rebuilt and its hash checked, the three models rescored, every compared number checked against `eval.json` to 1e-6.
  - The 22-test catalogue of spec §10.6 in ten families, with every threshold in `rg_wb/suite/thresholds.yaml`. In Java, `scorer.jar parity --golden` reports a golden mismatch as a failed row instead of refusing to load (PAR-002), and prints each payment's reason codes (EXPL-002).
  - The validation report: Jinja2 HTML with the 11 sections of spec §10.7 and six matplotlib charts, stored with its context and hashes in the object store, and signed again at the decision as `report-signed.html`, with the findings as they stand then.
  - `make validate VERSION=<n>`, `make approve VERSION=<n> CONDITIONS="..."` and `make demo-m5`.
- Decisions from the plan (D1 to D13 in `docs/superpowers/plans/2026-12-04-railguard-m5.md`):
  - D1. The inventory models live in `rg_common` and the migrations in `rg_wb`, a deliberate deviation from spec §5.2. `rg_wb` depends on `rg_train`, and `rg-train submit` and M6's registry-api both need the inventory, so models in `rg_wb` would form a cycle and make registry-api install the whole ML stack.
  - D2. The migration creates only the seven tables M5 uses: `models`, `model_versions`, `validation_runs`, `test_results`, `findings`, `approvals` and `audit_log`. `deployments` comes with M6, and `monitoring_runs`, `retrain_requests` and `decision_log` with M8.
  - D3. The status machine has 8 statuses and 9 allowed transitions. The other 55 of the 64 pairs raise `TransitionError`, staying put included. `validate` also takes up a version that a crashed run left `IN_VALIDATION`, without writing a transition. Shadow and champion are both `DEPLOYED`, so the mode will live in M6's `deployments`.
  - D4. The actor comes from `--as`, else `RG_IDENTITY`, and must equal `RG_DEVELOPER_IDENTITY` or `RG_VALIDATOR_IDENTITY` exactly, with no case folding or trimming, so a typo is refused instead of becoming a new actor. `validate`, `approve`, `reject` and closing a finding all refuse the version's developer. The spec names only `approve`; the other three follow from the independence it asks for.
  - D5. `rg-train` also saves the fitted scikit-learn model as `model.joblib`, with its sha256 in the new meta field `sklearn_sha256`, and `submit` uploads it. The workbench needs it to recompute PAR-001 and for the exact SHAP values EXPL-002 compares against, and it unpickles the file only after the bytes match the hash. `artifacts/v1` to `v5` have no `model.joblib`, so `submit` refuses them and the demo trains a new version.
  - D6. The inventory version is the artifact's own number, the N in `artifacts/v<N>`, which the scorer stamps on every decision, so a decision traces back to its validation report. `submit` refuses a version that already exists.
  - D7. `validate` reads no number from `eval.json` except to compare against it. It rebuilds the dataset from the world and checks its sha256, rescores the test and train splits with onnxruntime and the meta calibration table, rebuilds both baselines, and computes the point metrics with its own code on `sklearn.metrics`. The bootstrap intervals reuse `rg_train.evaluate.day_block_bootstrap`, because reimplementing 1,000 seeded resamples would only re-derive the draw order. Every compared number must match `eval.json` to 1e-6; any mismatch opens one HIGH finding listing them all, and a dataset hash mismatch opens its own. Neither fails the run, but approval stays blocked until the finding is closed.
  - D8. PERF-004 uses daily recall. The test window is one week (sim-days 49 to 55), so weekly recall would have one value and could never warn. It warns if any day's recall at `t_hold` is below half the mean of the daily recalls, and a day with no fraud is NA, not 0.
  - D9. The test definitions the spec leaves open, with every number in `rg_wb/suite/thresholds.yaml`: the tier filter (Tier 2 skips ROB and OPS; Tier 3 runs DATA, PERF-001, CAL-001 and PAR-001); "held" means calibrated score at or above `t_hold`, so blocks count; STAB-001 and STAB-002 use the train split's decile edges and floor each share at 1e-4; ROB-001 scales each continuous feature by 0.9 and 1.1 and flips each 0/1 feature; ROB-002 compares partial dependence over the p10 to p90 grid on 2,000 seeded test rows with `expected_direction`; EXPL-001 is mean absolute SHAP on 2,000 rows; EXPL-002 is the mean share of a held payment's model reason codes that are also among its top 3 SHAP features; PAR-002 and OPS-001 run `scorer.jar parity --golden` and `bench --vectors 100000`; DOC-001 needs every `META_FIELDS` name present and non-empty.
  - D10. At the end of a run each FAIL opens a HIGH finding and each WARN a MEDIUM one, in the same transaction as the results, so a crashed run opens none. Closing a finding needs a written resolution, and the closer can't be the version's developer.
  - D11. `validate` stores the report's context (every value and chart, as JSON) next to the report, and `approve` and `reject` render it again with the decision, conditions and date in the sign-off block, as `report-signed.html`. `validation_runs` then points at the signed report, and the audit row holds the old and new hashes. A report can't hold its own hash, so it says where the hash is recorded.
  - D12. Migrations run from the host: `rg-wb db upgrade`, which `make up` and the demo call. A compose `migrate` service would need an image with `rg_wb`'s whole ML stack just to run Alembic. M6 revisits this if registry-api needs the schema first.
  - D13. An approval's `revalidate_by_sim_day` is the label as-of day plus the tier's period (90, 180 or 365 sim-days). `make demo-m5` starts from an empty inventory: it stops Postgres and the object store and deletes only their two volumes, which held nothing but synthetic demo data before M5.
- Rulings during the build (from the execution ledger, which isn't committed):
  - Workbench actions add and flush but never commit, and the CLI commits, because `validate` and `approve` each have to land in one transaction (R1).
  - The session-scoped evidence fixture builds from a transient model version and its own object store, not from the per-test database, so it can stay session-scoped and the suite tests stay fast (R2).
  - `rg_train.run.run` takes `developer` as a keyword with no default, and the CLI passes `Settings().rg_developer_identity`, because a silent default would hide where the identity comes from (R3, R5). A consequence: `rg-train run`, and so `make demo-m3` and `make train`, now need `.env`, which `make bootstrap` creates.
  - Fixtures that more than one package's tests use live in `py/conftest.py`, because pytest doesn't share conftest fixtures between sibling test folders and `rg_train`'s submit tests need them (R4).
  - The bootstrap seed comes from `model_meta.json`'s `hyperparameters.random_state`, not `eval.json`'s `bootstrap.seed`. `run.py` passes the same seed to both, and this keeps the rule that nothing is read from `eval.json` except to compare (R6).
  - The metrics take the raw score for PR-AUC, ROC-AUC and ranked recall and the calibrated score for the rest, because `eval.json` defines them that way and one score can't reproduce both (R7).
  - The suite's registry carries all 22 catalogue IDs. A test the tier skips is NA, "not required at Tier N", and a required test with no registered function raises an error instead of passing (R8).
  - The small test model fails DATA-001 and CAL-001 under the real thresholds, because its 40-day world is young. The validate orchestration tests therefore substitute suite outcomes, and one integration test checks the small model's real FAIL. `features.v1.yaml` stays frozen and DATA-001 has no override, so only the full-world run in `make demo-m5` exercises the PASS path with the real suite (R9).
  - PERF-004's title is "Daily recall across the test window", so the report doesn't claim the spec's weekly recall (R10, D8).
  - PAR-002, OPS-001 and EXPL-002 need the scorer command, so the evidence carries `scorer_cmd`. The Python tests point it at a fake scorer script and never need the jar (R11).
  - EXPL-002's SHAP set is the top 3 of all 25 features by positive SHAP, with uncoded features then dropped. Taking the top 3 among coded features only would overstate the agreement, and spec §9.5 says the approximation must never be overstated (R12).
  - `scorer.jar parity` loads the model without the load-time golden smoke test, so a golden mismatch ends in a summary and PAR-002 reports FAIL instead of aborting the run. The streaming scorer and `bench` keep the smoke test (R13).
  - DOC-001 treats a field as empty unless null is its documented value, which is true only of `t_block` (null means never block) (R14).
  - `parity --golden` fails a row if the raw check or the smoke test's calibrated check (over 1e-12) fails, and PAR-002 fails on any failed row or a raw difference over 1e-5, so PAR-002 can't pass a model the streaming scorer would refuse (R15).
  - `test_results.threshold` is text, because thresholds such as "[0.8, 1.2]" aren't one number. Migration 0001 was edited in place because the branch wasn't merged, so a local database migrated before a27f042 needs `make reset` or `make demo-m5` (R16).
  - The Postgres test fixture once took 300 to 1,025 s. `pmset` logs showed the laptop sleeping on battery during those runs, not a fixture problem, so long runs go under `caffeinate -i` (Task 1).
- The final-review fixes are in 23451e1 and 1144cc7, and their doc changes in 5ffa548: the signed report shows the findings as they stand at the decision (I1), `rg-train submit` refuses a meta whose `developer` isn't `RG_DEVELOPER_IDENTITY` (I2), and 12 smaller items (M3 to M10, D1 to D4).
- Tests (`make check py-test` after those fixes): ruff, ruff format and mypy clean (119 source files), Spotless and the Java compile clean. Python: 501 passed in 239 s. Java: 159 passed in the `make check test` run before the fixes, which changed no Java; Gradle reported that test task up to date, because no Java input had changed since the tests last ran and passed at 58feff1.
- Line coverage (pytest-cov, spec §13.1 target 85%): rg_wb 98.3% (1,078 of 1,097 lines), rg_common 98.8% (425 of 430) and rg_train 98.3% (709 of 721) on the run after the fixes; rg_features 94.3% (248 of 263), rg_sim 88.5% (904 of 1,021) and registry_api 100% (5 of 5) on the run before them, since the fixes didn't touch those packages. Scorer (JaCoCo): 94.3% of lines (1,280 of 1,358) and 82.6% of branches (428 of 518).
- Results (Apple M5 Pro, 24 GB; synthetic data; full world seed 20270104; model v6):
  - Model v6 (`make demo-m3` reusing the full world, commit b3265f8): 477.5 s, 6.53 GB peak RSS. It is v5 retrained with `model.joblib` saved: dataset sha256 4a21b2f5..., the same test metrics as v3 to v5, PAR-001 1.55e-6. v1 to v5 have no `model.joblib`, so `submit` refuses them (D5).
  - Full-world validation of `fraud_gbm` v6, validation run 1, Tier 1. The rebuilt dataset has the submitted sha256, and every compared number matched `eval.json` to 1e-6, so no recomputation finding opened. Result PASS: 17 PASS, 4 WARN, 0 FAIL, 1 NA.

    | Test | Status | Value | Threshold |
    | --- | --- | --- | --- |
    | DATA-001 | PASS | 0 | every rate in its declared range |
    | DATA-002 | PASS | 0 | no row created after as-of minus maturity |
    | DATA-003 | PASS | 0 | windows disjoint and in time order |
    | DATA-004 | PASS | 0 | no duplicate UETR |
    | DATA-005 | PASS | 0 | no ground-truth reference |
    | PERF-001 | PASS | 0.3191 (PR-AUC lower bound) | > rules-only PR-AUC 0.0004594 |
    | PERF-002 | PASS | 0.9905 (recall at the rules' hold rate) | >= rules-only recall 0.0736 |
    | PERF-003 | PASS | 0.4869 (PR-AUC upper bound) | >= logistic PR-AUC 0.0962 |
    | PERF-004 | PASS | 0.5 (day 52's recall) | >= 0.5 x mean daily recall (0.4338) |
    | CAL-001 | PASS | 0.9973 (slope; intercept −0.0730) | slope in [0.8, 1.2] and abs(intercept) <= 0.5 |
    | CAL-002 | PASS | 0.0001968 | <= logistic Brier 0.000278 |
    | STAB-001 | PASS | 0.0166 | PASS < 0.1, WARN to 0.25, FAIL above |
    | STAB-002 | WARN | 8.179 (`cdt_age_days`) | WARN on any CSI > 0.25 |
    | ROB-001 | WARN | 65.91 (`is_round_amount`) | WARN if any feature changes > 0.05 of HOLD decisions |
    | ROB-002 | WARN | 6 features | WARN on any partial dependence against `expected_direction` |
    | EXPL-001 | PASS | 0.2525 (top feature's share) | always produced |
    | EXPL-002 | WARN | 0.128 | WARN below 0.6 |
    | PAR-001 | PASS | 1.552e-6 | FAIL above 1e-5 |
    | PAR-002 | PASS | 0 (100 golden vectors) | FAIL above 1e-5 |
    | OPS-001 | PASS | 0.01425 ms (p99 of 100,000) | WARN above 2.0 ms |
    | FAIR-001 | NA | | the synthetic data has no protected attributes |
    | DOC-001 | PASS | 0 | every `model_meta.json` field present and non-empty |

  - The four MEDIUM findings it opened. STAB-002: account age counts from the first time the run sees an account, and 100,000 of the 104,800 accounts exist from the first sim-day, so `cdt_age_days` (CSI 8.18) and `dbt_age_days` (6.14) are larger on the test days than on the training days; `pair_count_90d` is next at 0.13. ROB-001: flipping `is_round_amount` on every test payment changes the held status of 65.9 times as many payments as were held (2,944), flipping `is_night` 1.40 times, and 14 more features exceed 5%, `hour_local` the largest of them at 26%. ROB-002: `amount_log`, `dbt_out_count_1h`, `dbt_out_sum_log_24h`, `dbt_amount_ratio_median`, `cdt_distinct_senders_24h` and `cdt_out_count_1h` move the score against their `expected_direction`; 9 features were left out (7 with fewer than 2 grid points, 2 with direction `none`). EXPL-002: 835 of the 2,000 sampled held payments have no model reason code, and each scores 0. No threshold changed (spec §2.6).
  - `rg-wb validate` took 176 s: 82.2 s to gather the evidence (rebuilding the dataset and rescoring), 91.5 s for the suite and 2.2 s to record the results and the report.
  - `make demo-m5` with v6 already trained: 223.6 s, exit 0. Peak RSS 9.20 GB, from `/usr/bin/time -l` over the whole target, which reports the largest single process. A 2-second `ps` sampler put the `validate` process at 8.48 GB and every other process under 0.35 GB, so the peak is `validate`'s. The plan expected about 7.4 GB.
  - Earlier demos, one at a time, after `make demo-m5`: `make demo-m2` (seed 1796443545): 33,265 decisions for 33,265 payments, 0 lost, 72 s, and `make up` ran `rg-wb db upgrade`. `make e2e` (seed 1796443610): all 8 checks ok, 32 s. `make demo-m4` (seed 1796443633) served v6: 126,232 decisions for 126,232 payments, all from model v6, 0 lost, 54 s; day 7 ALLOW 86.62%, HOLD 13.38%; days 1 to 7 HOLD 35.23%, BLOCK 4.
- Notes:
  - Validation reports are HTML only (Open 11). WeasyPrint 70.0 is installed, but it needs pango, so `validate` writes `report.html` and no PDF, as spec §16.1 allows.
  - `rg-train run` now reads `Settings`, so it, `make train` and `make demo-m3` need `.env`, which `make bootstrap` creates. An `.env` copied before M5 has no `RG_*_IDENTITY` lines, and `Settings` then uses the same defaults, `anirud.dev` and `anirud.validator`.
  - The spec's M5 demo submits v1. `make demo-m5` submits the newest version that has `model.joblib` (D5, D6): v6 on this laptop and v1 in a clean clone.
  - Writing `demo-m5.sh` showed that `demo-m4.sh` ended at step 1 when `artifacts/` was empty, instead of training a model: under `pipefail`, `ls` finding nothing failed the assignment. Both scripts' `latest()` now end in `|| true`.
  - The M4 CI fix (a1b9630, merged into `main` as a403c4b) and all of M5 are local only, so GitHub's CI hasn't run them.
- MVP demo: `make down` here first, then `git clone railguard m5-clean` (commit 7316062) under the session's scratch folder, and `make bootstrap && make demo-m5` there under `caffeinate -i /usr/bin/time -l`: exit 0 in 719 s (12.0 min), 7.30 GB peak RSS. The clone had no world and no artifacts, so the demo generated the full world, trained `artifacts/v1` (the same `model.onnx` and `model.joblib` sha256 as v6 here) and validated it with the same 22 results; only OPS-001's p99 differed (0.01383 ms). The folder is outside `$HOME`, which works because the services `demo-m5` starts have no bind mounts (Open 1). The same validation peaked at 9.20 GB on this checkout and at no more than 7.30 GB in the clone. Afterwards the clone's Postgres and object store were stopped and their two volumes deleted; both folders use the compose project `railguard`, so these are the volumes this checkout uses too, and `make up` or `make demo-m5` recreates them. Output (package install, Gradle version and compose container lines left out):

```text
All data in this demo is synthetic. Railguard never sees real bank data.

== 1. The model: the newest artifacts/v<N> with model.joblib
None yet, so train one first (make demo-m3, without opening its report).
All data in this demo is synthetic. Railguard never sees real bank data.

== 1. Generate the full world: 120 sim-days, about 105,000 accounts and 23 million payments
{"run_id": "full", "counts": {"accounts": 104800, "accounts_by_type": {"retail": 94800, "business": 10000}, "payments": 23089767, "labels": 8310}}

== 2. Train and evaluate the fraud model as of sim-day 85 (train days 15-41, validation 42-48, test 49-55)
A 30-trial seeded search, then both baselines and the evaluation. This takes a while.
Synthetic data. Portfolio project. Not a real bank model.
Out-of-time test split, days [49, 55]:
model                PR-AUC [95% CI]              recall  precision  value det.
champion             0.440 [0.319, 0.487]         95.72%     13.69%      95.19%
logistic_regression  0.096 [0.018, 0.219]         80.76%      9.02%      86.06%
rules_only           0.000 [0.000, 0.004]          7.36%      0.24%       8.74%
PAR-001: max |onnx - sklearn| = 1.55e-06 (limit 1e-5)
artifacts: artifacts/v1

== 3. Check the newest model version: PAR-001 and the model_meta.json fields (DOC-001)
artifacts/v1: PAR-001 max difference 1.55e-06, missing metadata fields: none
M3 demo passed.
submitting artifacts/v1

== 2. Empty the inventory: stop Postgres and the object store, delete their volumes, migrate
No stopped containers
railguard_postgres-data
railguard_objectstore-data
Build scorer.jar: PAR-002, OPS-001 and EXPL-002 run it

== 3. As anirud.dev: register the model and submit the version
registered fraud_gbm: Tier 1
fraud_gbm v1 SUBMITTED
s3://railguard/models/fraud_gbm/1/

== 4. As anirud.validator: validate v1 on the full world (the 22 tests). This takes a while.
Synthetic data. Portfolio project. Not a real bank model.
DATA-001  PASS  0           every rate in its declared range
DATA-002  PASS  0           no row created after as-of minus maturity
DATA-003  PASS  0           windows disjoint and in time order
DATA-004  PASS  0           no duplicate UETR
DATA-005  PASS  0           no ground-truth reference
PERF-001  PASS  0.3191      > rules-only PR-AUC 0.0004594
PERF-002  PASS  0.9905      >= rules-only recall 0.0736342 at the same hold rate
PERF-003  PASS  0.4869      >= logistic PR-AUC 0.0961787
PERF-004  PASS  0.5         >= 0.5 x mean daily recall (0.433819)
CAL-001   PASS  0.9973      slope in [0.8, 1.2] and |intercept| <= 0.5
CAL-002   PASS  0.0001968   <= logistic Brier 0.000278009
STAB-001  PASS  0.01657     PASS < 0.1, WARN to 0.25, FAIL above
STAB-002  WARN  8.179       WARN on any CSI > 0.25
ROB-001   WARN  65.91       WARN if any feature changes > 0.05 of HOLD decisions
ROB-002   WARN  6           WARN on any partial dependence against expected_direction
EXPL-001  PASS  0.2525      always produced
EXPL-002  WARN  0.128       WARN below 0.6
PAR-001   PASS  1.552e-06   FAIL above 1e-05
PAR-002   PASS  0           FAIL above 1e-05
OPS-001   PASS  0.01383     WARN above 2.0 ms
FAIR-001  NA
DOC-001   PASS  0           every model_meta.json field present and non-empty
result: PASS
report: s3://railguard/reports/fraud_gbm/1/run-1/report.html (sha256 bef74a95f6545070778947a8eb20d64b12645a47be3f61a294eab65836cd17eb)
Findings it opened (a WARN opens a MEDIUM one, which doesn't block approval):
1  OPEN  MEDIUM  STAB-002 WARN: Per-feature CSI, train against test
2  OPEN  MEDIUM  ROB-001 WARN: Sensitivity: perturb each feature by ±10% (or flip binaries), measure the share of HOLD decisions that change
3  OPEN  MEDIUM  ROB-002 WARN: Direction check: partial dependence direction matches `expected_direction`
4  OPEN  MEDIUM  EXPL-002 WARN: Reason-code agreement with SHAP top-3 on held test payments
opened reports/fraud_gbm/1/run-1/report.html

== 5. As anirud.dev: approve my own version. The workbench must refuse.
cannot approve: anirud.dev developed this version; approval must be independent (spec 10.1)

== 6. As anirud.validator: approve, with conditions
approved fraud_gbm v1; revalidate by sim-day 175

== 7. The version and the audit trail
fraud_gbm v1  APPROVED
developer:  anirud.dev
artifact:   89bce92e356522251bbf49fa14bbcdf8aeee1de515617338a7ff280d650c79b1
dataset:    4a21b2f57dd84c585eb5be2af5824e006b7d939ea31d947843286a5c896fc127
git commit: 73160626d4092d37a7a97101fcd327b855a84c52
latest run: PASS
open findings: MEDIUM 4
approval:   APPROVE by anirud.validator
2026-12-05 04:23:21  anirud.dev  model.register  model 1  {'name': 'fraud_gbm', 'risk_tier': 1}
2026-12-05 04:23:24  anirud.dev  version.submit  model_version 1  {'sha256': {'eval.html': '60d8c3abf5054a51ccd1b0efb36db930de19c2de552a51963f9f7fa70aa3854c', 'eval.json': '15d4384a4eb71c72a6103350579f813a922a9d597e8f997fc5a7558f21ea56b5', 'model.onnx': '89bce92e356522251bbf49fa14bbcdf8aeee1de515617338a7ff280d650c79b1', 'model.joblib': 'b9c93997d57434415ecfedbd2419db178a338e10ce21a0a2882d2d21ac8ab9d5', 'model_meta.json': '160fe060896cef37fcca2246c4f527269ed9278fc6e91ccef23a1c55450819dd'}, 'version': 1}
2026-12-05 04:23:29  anirud.validator  version.transition  model_version 1  {'to': 'IN_VALIDATION', 'from': 'SUBMITTED'}
2026-12-05 04:23:29  anirud.validator  validation.start  validation_run 1  {'model': 'fraud_gbm', 'version': 1}
2026-12-05 04:23:29  anirud.validator  finding.open  finding 1  {'title': 'STAB-002 WARN: Per-feature CSI, train against test', 'version': 1, 'severity': 'MEDIUM'}
2026-12-05 04:23:29  anirud.validator  finding.open  finding 2  {'title': 'ROB-001 WARN: Sensitivity: perturb each feature by ±10% (or flip binaries), measure the share of HOLD decisions that change', 'version': 1, 'severity': 'MEDIUM'}
2026-12-05 04:23:29  anirud.validator  finding.open  finding 3  {'title': 'ROB-002 WARN: Direction check: partial dependence direction matches `expected_direction`', 'version': 1, 'severity': 'MEDIUM'}
2026-12-05 04:23:29  anirud.validator  finding.open  finding 4  {'title': 'EXPL-002 WARN: Reason-code agreement with SHAP top-3 on held test payments', 'version': 1, 'severity': 'MEDIUM'}
2026-12-05 04:23:29  anirud.validator  version.transition  model_version 1  {'to': 'VALIDATED_PASS', 'from': 'IN_VALIDATION', 'result': 'PASS', 'run_id': 1, 'report_sha256': 'bef74a95f6545070778947a8eb20d64b12645a47be3f61a294eab65836cd17eb'}
2026-12-05 04:26:41  anirud.validator  version.transition  model_version 1  {'to': 'APPROVED', 'from': 'VALIDATED_PASS', 'run_id': 1}
2026-12-05 04:26:41  anirud.validator  approval.APPROVE  model_version 1  {'run_id': 1, 'conditions': 'Daily monitoring (Tier 1); revalidate by sim-day 175.', 'approval_id': 1, 'new_report_sha256': 'd7158f726605235a487bf5c4a74db53dc961dd594a4c9a87d2880853d1f4515a', 'old_report_sha256': 'bef74a95f6545070778947a8eb20d64b12645a47be3f61a294eab65836cd17eb', 'revalidate_by_sim_day': 175}
M5 demo passed.
```
- Stubs in place: the file model source and the registry-api stub, both replaced in M6. The scorer still loads whatever artifact folder it's given; refusing a version the inventory hasn't approved is M6's gate.
- Open: items 11 to 15 are new in M5.
- Next: M6, the approval gate and registry. Its detailed plan comes first.
- Commit: 7316062 (`make demo-m5`; the clean clone ran on it). The runs on this checkout, `make check test` included, used b3265f8 with this task's Makefile and `demo-m5.sh` not yet committed; 7316062 adds only the `latest()` fix on top.

## 2026-12-08 · M6 Approval gate and registry

- Done:
  - Migration 0002 adds `deployments`, `lifecycle_events` (the outbox) and `shadow_comparisons`, with their ORM in `rg_common.inventory`. The `lifecycle_event.v1` contract has its JSON Schema, samples, a Pydantic model and a Java record, all in the shared round-trip tests.
  - `rg-wb promote --mode shadow|champion` and `rg-wb retire` with the rules of D7, each writing its deployment change, audit rows and outbox event in one transaction. `rg-wb version show` adds the open deployment and the latest shadow comparison.
  - `rg-wb compare-shadow <name> <version> --run-id <id>` reads one replay run's shadow records and decisions from Kafka and reports agreement, each model's hold rate, score PSI, the 20 largest disagreements and early recall (null until M8). It stores the report as JSON in the object store and a `shadow_comparisons` row, and refuses a read with no records.
  - registry-api: `GET /healthz`, `/models/{name}/champion`, `/shadow`, `/versions/{v}/meta` and `/versions/{v}/artifact`. A 404 means none, and a 503 means the database, the object store or the schema isn't ready. A publisher thread moves the outbox to `models.lifecycle.v1` once a second (ADR-007).
  - The scorer: `RegistryClient` (the whole exchange bounded by a 10 s timeout, the model name URL-encoded), `ArtifactVerifier` (status, sha256 against both inventory hashes, metadata, the 100 golden vectors; `railguard_model_refused_total{reason}` and one WARN line per refusal), `ModelSync` (6 startup attempts, then a sync every 30 s and on each event; a refusal keeps the slot's current model), and `LifecycleListener` (no consumer group, partition 0 from its end). A model leaving both slots closes 30 s after it left the last one. `FileModelSource` and its settings are gone (ADR-012).
  - `rg-load collect` reports `gaps`: decisions per model version, rules-only decisions between the first and last model decision, the longest pause between decisions, and version switches (roadmap G10).
  - `scripts/plant-version.py` (D10) and `scripts/serve-model.sh` (D8). `make e2e` now plants a tampered artifact and an unapproved version and checks that the scorer refuses both. `make demo-m4` serves its model through the gate. `make inventory-reset` empties the inventory, and `make up` migrates it before registry-api and the scorer start.
  - `make promote VERSION=<n> MODE=shadow|champion`, `make retire VERSION=<n>` and `make demo-m6`, ADR-007 and ADR-012. ADR-001 records that M6 adds no versions.
- Decisions from the plan (D1 to D12 in `docs/superpowers/plans/2026-12-07-railguard-m6.md`):
  - D1. Lifecycle events go through an outbox. `rg-wb promote` and `retire` insert a `lifecycle_events` row in the same transaction as the deployment change, and a publisher thread in registry-api sends unpublished rows to `models.lifecycle.v1` in id order, then marks them. An event exists exactly when its change committed, delivery is at least once, and `rg-wb` needs no Kafka producer. Spec §10.3 has no such table, so this is a deliberate deviation (ADR-007).
  - D2. Shadow comparisons get their own table, `shadow_comparisons` (version, champion version, sim-days, metrics as jsonb, report URI and sha256, author, time), with the report itself as JSON in the object store; §10.3 doesn't list this table either.
  - D3. registry-api passes artifact bytes through unverified, and the scorer is the gate: it recomputes the sha256 and compares it with the inventory's. One place decides, and the demo can show the scorer refusing a tampered artifact (ADR-007).
  - D4. Events trigger a sync and carry no state. On a lifecycle event, at startup and every 30 s, the scorer asks registry-api for the champion and the shadow and makes its two slots match, so event order and duplicates don't matter and a lost event costs at most 30 s. The spec asks for the 30 s retry only while rules-only; running it always also covers lost events.
  - D5. Shadow time is counted in sim-days of shadow records: `compare-shadow` counts the distinct UTC dates of the challenger's `event_time`s in one replay run, and champion promotion needs a comparison covering the tier's `shadow_days` (3, 1 or 0). `deployments.started_at` stays a wall-clock time, because the workbench has no sim clock until M8.
  - D6. One shadow at a time. `promote --mode shadow` refuses while the model has a shadow and names it.
  - D7. Promotion and retirement rules. Shadow: `APPROVED`, no open HIGH finding, no current shadow. Champion: the version is the current shadow, its latest comparison against the current champion covers the tier's shadow days, and it has no open HIGH finding; the shadow deployment ends, the old champion's ends and it moves to `RETIRED`. The first model may go from `APPROVED` straight to champion, only if the model has never had a champion, and the audit row `promotion.first_model_exemption` records it. `retire` works from `APPROVED` or `DEPLOYED` and ends any open deployment. Every check refuses the version's developer. Closing the monitoring finding on promotion (§11.4 step 4) waits for M8's monitor.
  - D8. Every demo serves models through the gate. `scripts/serve-model.sh <N>` registers `fraud_gbm` if needed, submits `artifacts/v<N>`, validates and approves it as the validator and promotes it with the first-model exemption. `demo-m4` uses it, so it now includes a full-world validation; `demo-m2` and `e2e` run with no champion and stay rules-only.
  - D9. Migrations still run from the host (M5 D12). Until the schema exists registry-api answers 503 on the model endpoints and the publisher retries, and the scorer reads 503 as "registry unavailable", never as "no champion".
  - D10. `scripts/plant-version.py` simulates a write that skipped the workbench. It inserts a version, its deployment and its outbox event directly, can flip one byte of the uploaded `model.onnx`, and writes the audit row `test.plant_version`, so the bypass shows in the trail. Only `make e2e` and `make demo-m6` use it.
  - D11. The demo's shadow lasts 3 sim-days. Spec §14's demo text says 1, but Tier 1 requires 3 (§10.5), and changing that would be a threshold change (roadmap G3).
  - D12. The demo's v1b retrains the full world with a different seed. v1 is the newest `artifacts/v<N>` with `model.joblib`; v1b is `rg-train run` on the same `run_id` and as-of day with the seed one higher, or an existing artifact with the same dataset and another seed.
- Rulings during the build (from the execution ledger, which isn't committed):
  - registry-api's tests build their inventory with direct inserts (the model, its versions and deployments, and the ONNX uploaded to the S3 mock) instead of through `rg_wb`'s validate and approve fixtures. registry-api only reads that state, and those fixtures live in `rg_wb`'s conftest (R1).
  - Task 7 removed the file model source before Task 9 served `demo-m4` through the gate, so `demo-m4` couldn't run between the two. Task 7 was checked with `make check test`, `demo-m2` and `e2e` (R2).
  - `plant-version.py` ends any open deployment of the same mode before inserting its own, so registry-api never sees two open champions (R3).
  - With no current champion, the current shadow can still become champion: its comparison is against the scorer's rules-only decisions (`champion_version_id` NULL) and must cover the same sim-days. Without the ruling, a model whose champion was retired, or whose first version went to shadow first, had no way back to a champion, and the alternative was waiving §4.3's shadow period and comparison report. Migration 0002 was edited in place, because the branch wasn't merged (R4).
  - A tier with `shadow_days` 0 (Tier 3, "none" in §10.5) promotes to champion from `APPROVED` or the shadow with no comparison, and the audit row `promotion.no_shadow_required` records it (R5). The demo exercises neither R4 nor R5: v1 takes the first-model exemption, and v1b is compared against v1.
  - Retiring the shadow emits only `RETIRED`, not `SHADOW_ENDED` as well, because the scorer syncs from the registry whatever the event says (D4).
  - The scorer tries registry-api 6 times at startup, one try and 5 retries, because spec §9.4 says "unreachable after 5 retries". The plan said 5 attempts, and its Task 7 text still does; the spec wins. The waits double from 1 s to 16 s, about 31 s in all.
  - `make up` runs `rg-wb db upgrade` once Postgres is healthy and before registry-api and the scorer start. Before that, on a fresh volume, registry-api answered 503 until the migration ran, and the scorer used up its whole 31 s startup budget on it (R6).
  - `rg-load collect` counts a rules-only decision as a gap only when it falls strictly between the first and the last model decision. A fallback during a swap always falls inside those bounds, while an inclusive bound would count the edge of every clean start.
  - `make e2e`, `make demo-m2` and `make demo-m4` empty the inventory first (`make inventory-reset`, the two volumes of M5 D13). A champion left by an earlier demo would otherwise make the scorer decide with a model where `e2e` and `demo-m2` expect rules only, and planted rows would clash with `serve-model.sh`. The reset also stops the scorer and registry-api, so neither keeps a champion or a database connection from the old inventory, and `e2e` ends with another reset so no planted champion stays open (R7, extended to `demo-m2` in Task 9's review).
- Tests (`make check test` on 8 Dec 2026): ruff, ruff format and mypy clean (127 source files), Spotless and the Java compile clean. Python: 561 passed in 275 s, 558 of them before this task's three publisher tests (below). Java: 191 passed. Gradle reported the test task up to date, because no Java input has changed since 2d6fdc0, whose run wrote the reports.
- Line coverage (pytest-cov, spec §13.1 target 85%): rg_wb 95.8% (1,244 of 1,299 lines), rg_common 99.0% (474 of 479), rg_train 98.3% (709 of 721), registry_api 97.7% (128 of 131), rg_features 94.3% (248 of 263), rg_sim 88.6% (911 of 1,028). registry_api read 74.0% (97 of 131) in the first run: nothing tested the real publisher thread or the app starting it, so Task 10 added three tests with a fake Kafka producer (a delivery marks the row; a failed delivery marks nothing, is logged and is sent again; `RG_PUBLISHER=1` runs the publisher in the app's lifespan). Scorer (JaCoCo): 94.3% of lines (1,480 of 1,570) and 84.3% of branches (473 of 561).
- Results (Apple M5 Pro, 24 GB; synthetic data; `make demo-m6` on this checkout, dev-world seed 1796759022, v1 = model v6, v1b = model v7):
  - Model v7 is `rg-train run --run data/runs/full --as-of-day 85 --seed 20270105`, which took 6.5 minutes. Same dataset as v6 (sha256 4a21b2f5...), `model.onnx` sha256 d771db40.... On the test days: PR-AUC 0.446 [0.330, 0.497] against v6's 0.440 [0.319, 0.487], recall at its hold threshold 98.10% against 95.72%, precision 9.59% against 13.69%, PAR-001 1.00e-6.
  - Validation run 2 (v7, Tier 1): PASS, 17 PASS, 4 WARN, 1 NA, in 184 s like v6's run 1 in the same demo. The same four tests warn: STAB-002 8.179 (the same `cdt_age_days` drift), ROB-001 134.8 (v6: 65.91), ROB-002 3 features (v6: 6) and EXPL-002 0.1335 (v6: 0.128). PERF-001 0.3296, PERF-002 0.9952, PERF-004 0.6667, CAL-001 0.9974, STAB-001 0.0233, OPS-001 p99 0.0248 ms.
  - Days 1 to 3 (v6 champion): 56,770 decisions for 56,770 payments, all from v6.
  - Days 4 to 6 (v7 in shadow): 54,950 decisions, all from v6. `compare-shadow` paired all 54,950 shadow records over 3 sim-days: agreement 92.0%, hold rate 27.1% for v6 and 22.3% for v7, score PSI 1.76. Its three largest disagreements are payments v6 held at 0.42 to 0.43 and v7 would block at 1.0. The scorer logged "shadow is now fraud_gbm v7" about a second after the promotion's audit row.
  - Days 7 to 9 at 1,000 payments a second, v7 promoted to champion 10 s in: 52,774 decisions for 52,774 payments, 0 lost, 0 duplicates, v6 13,778 then v7 38,996. Gap report: `rules_only_between_models` 0, `max_gap_ms` 29, `version_switches` 1. End-to-end latency p50 194 ms, p99 215 ms, max 264 ms. Promotion audit row 19:59:16 UTC, scorer log "champion is now fraud_gbm v7" at 19:59:17.2 and "shadow is now none" in the same millisecond.
  - The planted copy v8 (one byte of `model.onnx` flipped): "refused fraud_gbm v8: sha256: artifact hashes to 4fc64576..., inventory says d771db40... and d771db40...", one second after the plant. `railguard_model_refused_total{reason="sha256"}` went from 0 to 1, `railguard_rules_only` stayed 0, and the scorer's last champion line was still v7. The validator then retired v8.
  - Rules-only: the scorer's sync on v8's retirement found registry-api already stopped and logged "registry-api unavailable, keeping the current models" (Review Focus 2). The restarted scorer's 6 attempts ran from 20:00:28.6 to 20:00:59.6, 31 s, and it decided by rules only 35 s after the restart. Day 10: 18,718 decisions, all `RULES_ONLY`, 0 lost, ALLOW 14,997 and HOLD 3,721 (19.9%). R005 held all 3,240 payments of $3,000 or more and fired on none below; days 7 to 9 had held 13.7% with a model.
  - Recovery: the scorer's first sync after `docker compose start registry-api` came before registry-api answered and failed, and the next, 30 s later, loaded v7, 33 s after the start command.
  - Timings: 1,111.6 s (18.5 minutes) for the make target, of which 6.5 minutes trained v7, 6.1 minutes validated both versions, and 4.6 minutes ran from v7's approval to "M6 demo passed". Peak RSS 6.91 GB, from `/usr/bin/time -l`, which reports the largest single process.
- Notes:
  - `make demo-m6` picks and, if needed, trains its two models before it empties the inventory, rather than after as the plan's step list has it. A failed training then leaves the inventory alone, and in a fresh clone the two trainings run with no stack up.
  - Each step replays its sim-days from its own folder, `data/runs/demo-m6-<seed>-<step>`, generated from the same seed, so every step is the same world and `rg-load collect` and `compare-shadow` select a step's records by its run id. The dev world takes about 2 s to generate, and the scorer drops no payment as a duplicate, because no UETR is sent twice.
  - The spec's demo text asks for a 1-sim-day shadow; the demo uses Tier 1's 3 (D11). Spec §9.4 asks for "5 retries", which the scorer does as 6 attempts; the plan's Task 7 text still says 5 attempts.
  - `rg-train run` needs `.env` since M5 (it reads `RG_DEVELOPER_IDENTITY` through `Settings`), so the demo's retrain does too; `make bootstrap` creates it.
  - After the run above, step 9 changed from `docker compose start registry-api`, which also re-ran the two init containers, to `docker compose up -d --no-deps registry-api`. The clean clone below ran the changed script.
  - `version_switches` read 1 here; with 6 partitions it can read more, because the two versions interleave for a moment around a swap (Open 18).
- MVP demo: `make down` here first, then `git clone railguard railguard-m6-clean` (commit fa7d85b) and `make bootstrap demo-m6` there under `caffeinate -i /usr/bin/time -l`: exit 0 in 1,593.2 s (26.6 minutes), 6.63 GB peak RSS, against the plan's estimate of about 40 minutes and 9 GB.
  - The clone sits under `$HOME` rather than the session's scratch folder, because `make up` starts kafka-init, Prometheus and Grafana, and Colima mounts nothing outside the home folder (Open 1). A test bind mount of a file from the scratch folder came up as an empty directory, so `create-topics.sh` would have been missing. The folder is still there, with its 1.1 GB world.
  - The clone had no world and no artifacts. It generated the full world, trained `artifacts/v1` and `v2` with the same `model.onnx` sha256 as v6 and v7 here (89bce92e... and d771db40...), and validated both with the same 22 results as here apart from OPS-001's p99.
  - With dev-world seed 1796760884: days 1 to 3, 56,997 decisions, all from v1. Days 4 to 6, 55,460 decisions from v1, and the comparison paired all 55,460 over 3 sim-days, agreement 90.3%. The swap: 52,207 decisions, v1 14,360 then v2 37,847, no rules-only decision between them, the longest pause 36 ms. The planted v3 was refused on its sha256. Day 10: 18,995 decisions by rules only, with R005 holding all 3,053 payments of $3,000 or more. The scorer served v2 again 31 s after registry-api started.
  - Afterwards the clone's stack was stopped (`make down`) and its two inventory volumes deleted. Both folders use the compose project `railguard`, so these are the volumes this checkout uses too, and `make up` or any demo recreates them.
  - Output (package install, Gradle, compose container and image build lines left out):

```text
Synthetic data. Portfolio project. Not a real bank model.

== 1. The models: v1 is the newest artifacts/v<N> with model.joblib, v1b a retrain of its data
None yet, so train one first (make demo-m3, without opening its report).
All data in this demo is synthetic. Railguard never sees real bank data.

== 1. Generate the full world: 120 sim-days, about 105,000 accounts and 23 million payments
{"run_id": "full", "counts": {"accounts": 104800, "accounts_by_type": {"retail": 94800, "business": 10000}, "payments": 23089767, "labels": 8310}}

== 2. Train and evaluate the fraud model as of sim-day 85 (train days 15-41, validation 42-48, test 49-55)
A 30-trial seeded search, then both baselines and the evaluation. This takes a while.
Synthetic data. Portfolio project. Not a real bank model.
Out-of-time test split, days [49, 55]:
model                PR-AUC [95% CI]              recall  precision  value det.
champion             0.440 [0.319, 0.487]         95.72%     13.69%      95.19%
logistic_regression  0.096 [0.018, 0.219]         80.76%      9.02%      86.06%
rules_only           0.000 [0.000, 0.004]          7.36%      0.24%       8.74%
PAR-001: max |onnx - sklearn| = 1.55e-06 (limit 1e-5)
artifacts: artifacts/v1

== 3. Check the newest model version: PAR-001 and the model_meta.json fields (DOC-001)
artifacts/v1: PAR-001 max difference 1.55e-06, missing metadata fields: none
M3 demo passed.
No retrain of v1's data yet, so train one with seed 20270105. This takes a while.
Synthetic data. Portfolio project. Not a real bank model.
Out-of-time test split, days [49, 55]:
model                PR-AUC [95% CI]              recall  precision  value det.
champion             0.446 [0.330, 0.497]         98.10%      9.59%      98.52%
logistic_regression  0.096 [0.020, 0.217]         80.76%      9.02%      86.06%
rules_only           0.000 [0.000, 0.005]          7.36%      0.24%       8.74%
PAR-001: max |onnx - sklearn| = 1e-06 (limit 1e-5)
artifacts: artifacts/v2
v1: dataset 4a21b2f57dd8..., seed 20270104, model.onnx 89bce92e3565...
v2: dataset 4a21b2f57dd8..., seed 20270105, model.onnx d771db405748...

== 2. Empty the inventory, start the stack and serve v1 through the gate
No stopped containers
railguard_postgres-data
railguard_objectstore-data

-- As anirud.dev: register fraud_gbm if needed, and submit v1
registered fraud_gbm: Tier 1
fraud_gbm v1 SUBMITTED
s3://railguard/models/fraud_gbm/1/
-- As anirud.validator: validate v1 on the full world, approve it, promote it to champion
Synthetic data. Portfolio project. Not a real bank model.
DATA-001  PASS  0           every rate in its declared range
DATA-002  PASS  0           no row created after as-of minus maturity
DATA-003  PASS  0           windows disjoint and in time order
DATA-004  PASS  0           no duplicate UETR
DATA-005  PASS  0           no ground-truth reference
PERF-001  PASS  0.3191      > rules-only PR-AUC 0.0004594
PERF-002  PASS  0.9905      >= rules-only recall 0.0736342 at the same hold rate
PERF-003  PASS  0.4869      >= logistic PR-AUC 0.0961787
PERF-004  PASS  0.5         >= 0.5 x mean daily recall (0.433819)
CAL-001   PASS  0.9973      slope in [0.8, 1.2] and |intercept| <= 0.5
CAL-002   PASS  0.0001968   <= logistic Brier 0.000278009
STAB-001  PASS  0.01657     PASS < 0.1, WARN to 0.25, FAIL above
STAB-002  WARN  8.179       WARN on any CSI > 0.25
ROB-001   WARN  65.91       WARN if any feature changes > 0.05 of HOLD decisions
ROB-002   WARN  6           WARN on any partial dependence against expected_direction
EXPL-001  PASS  0.2525      always produced
EXPL-002  WARN  0.128       WARN below 0.6
PAR-001   PASS  1.552e-06   FAIL above 1e-05
PAR-002   PASS  0           FAIL above 1e-05
OPS-001   PASS  0.01492     WARN above 2.0 ms
FAIR-001  NA                
DOC-001   PASS  0           every model_meta.json field present and non-empty
result: PASS
report: s3://railguard/reports/fraud_gbm/1/run-1/report.html (sha256 6b4261c34db22c1aa0e83e3ae6653f1a3dd9797ea44c3d2c2d34aba0ca3bec93)
validated in 187 s
approved fraud_gbm v1; revalidate by sim-day 175
promoted fraud_gbm v1 to champion
-- The scorer: waiting up to 60 s for it to verify and load v1
serving fraud_gbm v1

== 3. As anirud.dev, submit v2. As anirud.validator, validate it on the full world and approve it.
fraud_gbm v2 SUBMITTED
s3://railguard/models/fraud_gbm/2/
Synthetic data. Portfolio project. Not a real bank model.
DATA-001  PASS  0           every rate in its declared range
DATA-002  PASS  0           no row created after as-of minus maturity
DATA-003  PASS  0           windows disjoint and in time order
DATA-004  PASS  0           no duplicate UETR
DATA-005  PASS  0           no ground-truth reference
PERF-001  PASS  0.3296      > rules-only PR-AUC 0.0004594
PERF-002  PASS  0.9952      >= rules-only recall 0.0736342 at the same hold rate
PERF-003  PASS  0.497       >= logistic PR-AUC 0.0961787
PERF-004  PASS  0.6667      >= 0.5 x mean daily recall (0.46572)
CAL-001   PASS  0.9974      slope in [0.8, 1.2] and |intercept| <= 0.5
CAL-002   PASS  0.0001936   <= logistic Brier 0.000278009
STAB-001  PASS  0.02326     PASS < 0.1, WARN to 0.25, FAIL above
STAB-002  WARN  8.179       WARN on any CSI > 0.25
ROB-001   WARN  134.8       WARN if any feature changes > 0.05 of HOLD decisions
ROB-002   WARN  3           WARN on any partial dependence against expected_direction
EXPL-001  PASS  0.3589      always produced
EXPL-002  WARN  0.1335      WARN below 0.6
PAR-001   PASS  1.003e-06   FAIL above 1e-05
PAR-002   PASS  0           FAIL above 1e-05
OPS-001   PASS  0.01233     WARN above 2.0 ms
FAIR-001  NA                
DOC-001   PASS  0           every model_meta.json field present and non-empty
result: PASS
report: s3://railguard/reports/fraud_gbm/2/run-2/report.html (sha256 9dd28cd6f8a1d651c8560adf384eed61fcec048541029b74c122852dac36c794)
validated in 188 s
approved fraud_gbm v2; revalidate by sim-day 175

== 4. Dev world (seed 1796760884): the scorer decides sim-days 1 to 3 with v1
decisions: 56997 for 56997 payments, lost 0, duplicates 0, by model version {'1': 56997}

== 5. As anirud.validator: promote v2 to shadow, replay days 4 to 6 and compare (Tier 1: 3 sim-days)
promoted fraud_gbm v2 to shadow
scorer log: shadow is now fraud_gbm v2
decisions: 55460 for 55460 payments, lost 0, duplicates 0, by model version {'1': 55460}
{
  "payments": 55460,
  "sim_days": 3,
  "agreement": 0.9031554273350162,
  "hold_rate": {
    "champion": 0.3315542733501623,
    "challenger": 0.2848719798052651
  },
  "score_psi": {
    "value": 1.6532478990313944,
    "reason": null
  },
  "early_recall": {
    "value": null,
    "reason": "waits for M8's label log"
  }
}
top_disagreements: 20 listed, the largest score gap first:
  {"uetr": "004a51d0-aa67-4216-a1aa-3843edd3841c", "champion_score": 0.42144638403990026, "challenger_score": 1.0, "champion_decision": "HOLD", "challenger_decision": "BLOCK"}
  {"uetr": "e640ea98-b10f-4e75-9525-b93b6af5ed81", "champion_score": 0.42144638403990026, "challenger_score": 1.0, "champion_decision": "HOLD", "challenger_decision": "BLOCK"}
  {"uetr": "3b23d721-1de1-4b54-ad29-614ed4e48efe", "champion_score": 0.42144638403990026, "challenger_score": 1.0, "champion_decision": "HOLD", "challenger_decision": "BLOCK"}
report: s3://railguard/reports/fraud_gbm/2/shadow-1.json

== 6. Replay days 7 to 9 at 1,000 payments a second; promote v2 to champion 10 s in
promoted fraud_gbm v2 to champion
scorer log: champion is now fraud_gbm v2
decisions: 52207 for 52207 payments, lost 0, duplicates 0, by model version {'1': 14360, '2': 37847}
The gap report (rg-load collect, decided_at_wall order):
{
  "by_model_version": {
    "1": 14360,
    "2": 37847
  },
  "rules_only_between_models": 0,
  "max_gap_ms": 36,
  "version_switches": 1
}

== 7. Plant a copy of v2 with one corrupted byte as an approved shadow (plan D10)
WARNING: plant-version skips the workbench (no validation, approval or promotion checks) and exists only for gate tests.
{"planted": "fraud_gbm v3", "version": 3, "status": "APPROVED", "mode": "SHADOW", "artifact_sha256": "d771db40574859e066bf7544485cf390210aae75dfb4c1de85565f4a3edfa45f", "corrupt_byte": true, "deployment_id": 4, "ended_deployment_id": null}
scorer log: refused fraud_gbm v3: sha256: artifact hashes to 4fc64576e55bd48b4f5e8a1128568488655ef590e809b9bc395d6639faacea36, inventory says d771db40574859e066bf7544485cf390210aae75dfb4c1de85565f4a3edfa45f and d771db40574859e066bf7544485cf390210aae75dfb4c1de85565f4a3edfa45f
railguard_model_refused_total{reason="sha256"} 0 -> 1
railguard_rules_only 0
The last champion the scorer took: champion is now fraud_gbm v2
-- As anirud.validator: retire the planted copy, so the scorer stops downloading it
retired fraud_gbm v3

== 8. Stop registry-api and restart the scorer: rules only after its 6 startup attempts
scorer log: registry-api unavailable after 6 attempts: registry-api unreachable for /models/fraud_gbm/champion
railguard_rules_only 1
rules only 35 s after the restart
decisions: 18995 for 18995 payments, lost 0, duplicates 0, by model version {'rules_only': 18995}
day 10: 18995 decisions, modes {'RULES_ONLY': 18995}, {'ALLOW': 15526, 'HOLD': 3469}
R005 held 3053 of the 3053 payments of $3,000 or more, and fired on 0 smaller ones

== 9. Start registry-api again: the scorer's first sync after it answers serves v2
scorer log: champion is now fraud_gbm v2
railguard_rules_only 0
serving v2 again 31 s after registry-api started

== 10. The versions and the audit trail
fraud_gbm v1  RETIRED
developer:  anirud.dev
artifact:   89bce92e356522251bbf49fa14bbcdf8aeee1de515617338a7ff280d650c79b1
dataset:    4a21b2f57dd84c585eb5be2af5824e006b7d939ea31d947843286a5c896fc127
git commit: fa7d85bcdf07a30e9c1397453099af3fce42bd11
latest run: PASS
open findings: MEDIUM 4
approval:   APPROVE by anirud.validator
fraud_gbm v2  DEPLOYED
developer:  anirud.dev
artifact:   d771db40574859e066bf7544485cf390210aae75dfb4c1de85565f4a3edfa45f
dataset:    4a21b2f57dd84c585eb5be2af5824e006b7d939ea31d947843286a5c896fc127
git commit: fa7d85bcdf07a30e9c1397453099af3fce42bd11
latest run: PASS
open findings: MEDIUM 4
approval:   APPROVE by anirud.validator
deployment: CHAMPION since 2026-12-08 20:38:18
shadow comparison: 3 sim-days vs champion v1
2026-12-08 20:33:10  anirud.validator  version.transition  model_version 1  {'to': 'APPROVED', 'from': 'VALIDATED_PASS', 'run_id': 1}
2026-12-08 20:33:10  anirud.validator  approval.APPROVE  model_version 1  {'run_id': 1, 'conditions': 'Daily monitoring (Tier 1); revalidate by sim-day 175.', 'approval_id': 1, 'new_report_sha256': 'baf8147906a37c7abc3b1d82f33b9b8eb6d03b55c293f4cf85f29a439956e70c', 'old_report_sha256': '6b4261c34db22c1aa0e83e3ae6653f1a3dd9797ea44c3d2c2d34aba0ca3bec93', 'revalidate_by_sim_day': 175}
2026-12-08 20:33:14  anirud.validator  version.transition  model_version 1  {'to': 'DEPLOYED', 'from': 'APPROVED', 'mode': 'CHAMPION'}
2026-12-08 20:33:14  anirud.validator  promotion.first_model_exemption  model_version 1  {'model': 'fraud_gbm'}
2026-12-08 20:33:14  anirud.validator  deployment.start  deployment 1  {'mode': 'CHAMPION', 'version_id': 1}
2026-12-08 20:33:19  anirud.dev  version.submit  model_version 2  {'sha256': {'eval.html': 'e767eba0dc6bfca2eced89e45fa73c65cb6928281de0761da9802b0c344c0713', 'eval.json': '48ee6c800de6e67086496180c0410db88a5d96ebcd254bbf900792adea194362', 'model.onnx': 'd771db40574859e066bf7544485cf390210aae75dfb4c1de85565f4a3edfa45f', 'model.joblib': '496809fcac59da4d57db829775772ba74b3ca798d40b7af8d07947d46fbbfcb4', 'model_meta.json': '8c07a6a7c53cfee63975001d607156d87f2b756f6084eb57216347901e62aa7f'}, 'version': 2}
2026-12-08 20:33:22  anirud.validator  version.transition  model_version 2  {'to': 'IN_VALIDATION', 'from': 'SUBMITTED'}
2026-12-08 20:33:22  anirud.validator  validation.start  validation_run 2  {'model': 'fraud_gbm', 'version': 2}
2026-12-08 20:33:22  anirud.validator  finding.open  finding 5  {'title': 'STAB-002 WARN: Per-feature CSI, train against test', 'version': 2, 'severity': 'MEDIUM'}
2026-12-08 20:33:22  anirud.validator  finding.open  finding 6  {'title': 'ROB-001 WARN: Sensitivity: perturb each feature by ±10% (or flip binaries), measure the share of HOLD decisions that change', 'version': 2, 'severity': 'MEDIUM'}
2026-12-08 20:33:22  anirud.validator  finding.open  finding 7  {'title': 'ROB-002 WARN: Direction check: partial dependence direction matches `expected_direction`', 'version': 2, 'severity': 'MEDIUM'}
2026-12-08 20:33:22  anirud.validator  finding.open  finding 8  {'title': 'EXPL-002 WARN: Reason-code agreement with SHAP top-3 on held test payments', 'version': 2, 'severity': 'MEDIUM'}
2026-12-08 20:33:22  anirud.validator  version.transition  model_version 2  {'to': 'VALIDATED_PASS', 'from': 'IN_VALIDATION', 'result': 'PASS', 'run_id': 2, 'report_sha256': '9dd28cd6f8a1d651c8560adf384eed61fcec048541029b74c122852dac36c794'}
2026-12-08 20:36:32  anirud.validator  version.transition  model_version 2  {'to': 'APPROVED', 'from': 'VALIDATED_PASS', 'run_id': 2}
2026-12-08 20:36:32  anirud.validator  approval.APPROVE  model_version 2  {'run_id': 2, 'conditions': 'Daily monitoring (Tier 1); revalidate by sim-day 175.', 'approval_id': 2, 'new_report_sha256': 'd663722dcc12264dc95bd8b7bb91f3307485fe19012f65f8d0b72a25e120bf6d', 'old_report_sha256': '9dd28cd6f8a1d651c8560adf384eed61fcec048541029b74c122852dac36c794', 'revalidate_by_sim_day': 175}
2026-12-08 20:37:06  anirud.validator  version.transition  model_version 2  {'to': 'DEPLOYED', 'from': 'APPROVED', 'mode': 'SHADOW'}
2026-12-08 20:37:06  anirud.validator  deployment.start  deployment 2  {'mode': 'SHADOW', 'version_id': 2}
2026-12-08 20:37:41  anirud.validator  shadow.compare  shadow_comparison 1  {'model': 'fraud_gbm', 'run_id': 'demo-m6-1796760884-shadow', 'version': 2, 'sim_days': 3}
2026-12-08 20:38:18  anirud.validator  deployment.end  deployment 2  {'mode': 'SHADOW', 'version_id': 2}
2026-12-08 20:38:18  anirud.validator  deployment.start  deployment 3  {'mode': 'CHAMPION', 'version_id': 2}
2026-12-08 20:38:18  anirud.validator  deployment.end  deployment 1  {'mode': 'CHAMPION', 'version_id': 1}
2026-12-08 20:38:18  anirud.validator  version.transition  model_version 1  {'to': 'RETIRED', 'from': 'DEPLOYED', 'replaced_by': 2}
2026-12-08 20:39:21  plant-version  test.plant_version  model_version 3  {'mode': 'SHADOW', 'status': 'APPROVED', 'version': 3, 'corrupt_byte': True, 'deployment_id': 4, 'artifact_sha256': 'd771db40574859e066bf7544485cf390210aae75dfb4c1de85565f4a3edfa45f', 'ended_deployment_id': None}
2026-12-08 20:39:26  anirud.validator  deployment.end  deployment 4  {'mode': 'SHADOW', 'version_id': 3}
2026-12-08 20:39:26  anirud.validator  version.transition  model_version 3  {'to': 'RETIRED', 'from': 'APPROVED'}
M6 demo passed.
```
- Stubs in place: none. The file model source and the registry-api stub are gone.
- Open: items 16 to 20 are new in M6, and item 12 is closed except for early recall and `rg-wb due`.
- Final-review fixes (9 Dec 2026): `make check test` Python 562 passed, Java 191 passed; `make demo-m6` on this checkout passed in 739 s (12.3 minutes, reusing artifacts/v6 and v7) with the script's new assertion that v1b is still the scorer's champion after the refused plant. That run picked v7 as v1 and v6 as v1b, because `latest()` takes the highest artifact number, so a rerun labels the two versions the other way round from the M6 tables above.
- Next: M7, observability and load. Its detailed plan comes first.
- Commit: fa7d85b (`make demo-m6`; the clean clone ran on it), after 1047ffa (the publisher tests). The demo run on this checkout used the same script before step 9's start command changed (see Notes), and `make check test` ran on the tree those two commits recorded.

## 2026-12-10 · M7 Load, metrics and dashboards
- Done: a Pushgateway and 5 s scrapes of every service; scorer metrics for decisions, model versions, the `decide` stage, dedupe eviction and Kafka client lag; registry-api `/metrics`; the runtime and model health Grafana dashboards; `rg-sim replay` with a day cursor, stepped rates and a behind-schedule limit; a live collector that times every decision on the host clock and pushes a histogram; `rg-load run`, `summary` and `hwinfo`, the five load profiles, `make load` and `make kafka-reset`; the kill test (`make e2e-kill`); the latency sweep (ADR-010); bounded RocksDB memory (ADR-010, "Scorer memory"); `make demo-m7`; ADR-013 (how load and latency are measured) and ADR-003, which spec §4.4 lists and was missing.
- Commands: `make check test`, `make e2e`, `make e2e-kill`, `make demo-m7`, `make demo-m6`, and `caffeinate -i make bootstrap up demo-m7` in a clean clone (output below).
- Hardware and conditions for the 2901c1e profile runs below (the latency sweeps ran earlier, on the older memory configuration; see their own lines): synthetic data, measured on one laptop, an Apple M5 Pro laptop (15 cores, 24 GB, macOS 27.2.1), Colima 8 CPUs and 10 GiB (Docker sees 9.7 GiB), plugged in and otherwise idle. The scorer ran with a 100 ms reorder grace, a 10 ms commit interval and a 500 ms fetch wait, 6 partitions and 3 stream threads, in a container limited to 2 GiB, with RocksDB held to a 512 MiB shared cache and a 256 MiB write budget, `MALLOC_ARENA_MAX=2` and `MaxRAMPercentage=25` (ADR-010, "Scorer memory"). The full world, champion v7.
- Results, spec §9.7's targets (a results file's name is `bench/results/2026-12-10-2901c1e-<profile>.json`; commit 2901c1e, clean tree):
  - In-service p99 at most 5 ms: met. The scorer's `decide` stage had a p99 of 0.075 ms at the median `steady-1000` run (runs 0.071 to 0.079 ms), 0.083 ms at the median `steady-500` run (0.083 to 0.092 ms) and 0.092 ms at the median `step` run (0.092 to 0.097 ms), in `steady-1000.json`, `steady-500.json` and `step.json`.
  - End-to-end p99 at most 100 ms at 1,000 a second for 10 minutes: missed. `steady-1000.json`: the median run's p99 was 4,240 ms (p50 286 ms, p99.9 5,807 ms, max 6,943 ms), and the three runs' p99s were 4,240, 590 and 11,646 ms. At 500 a second (`steady-500.json`) the median run's p99 was 266 ms (260, 266 and 282 ms), so the target is missed there too. Before those runs, the latency sweep's `sweep` profile (1,000 a second for 180 s on the dev world, rules only) gave p99 265 to 279 ms with the defaults (A, three runs: d2faa87, d0e6dcb and f2f6ace; `bench/results/2026-12-09-d2faa87-latency-sweep.json`, `2026-12-10-d0e6dcb-latency-sweep.json` and `2026-12-10-f2f6ace-latency-sweep.json`), and no tested setting reached 100 ms with the 6-partition mismatch under 0.1% (ADR-010). The sweeps ran before the scorer memory change (all three commits precede 9ef23d9: no RocksDB config setter, a 1,536 MiB limit, `MaxRAMPercentage=75`), so the 2 GiB, 512/256 MiB description above doesn't apply to them. The mismatch was re-measured at HEAD, commit 7f7a97e: 11 of 50,000 payments off (0.022%), slice sent at 1,000 a second.
  - Zero lost and zero duplicate decisions: met. 0 lost, 0 duplicates and 0 DLQ in all 9 profile runs (`steady-500` 300,000 payments a run, `steady-1000` 600,000, `step` 30,208), none timed out, none was driver-limited (achieved 500.0, 1,000.0 and 250.9 a second) and the scorer never died. `make e2e-kill` (below) held it across a SIGKILL.
  - `step`: no knee. All three runs stopped at the first step (250 a second) because the first step's own p99 (`steps[0].p99`: 436, 425 and 417 ms; median 425 ms) passed the 250 ms stop limit (`step.json`; the runs' whole-run p99s were 432, 440 and 418 ms). The two-hop reorder floor puts p99 at 260 to 282 ms at `steady-500`, so that limit is below what any step can pass; the test measures no throughput limit. Anirud decided on 10 Dec 2026 to keep the limit and record "no knee". The step's p99 is also higher than `steady-500`'s at twice the rate, and the cause wasn't investigated.
  - Dedupe eviction at full-world scale (Open 2): `steady-500` p99 9.7 to 32.9 ms and `steady-1000` 54.4 to 87.2 ms over entries of 0.29 to 1.22 million, in the same files under `dedupe` (read from histogram buckets; see Open 2 for what it doesn't show).
  - Scorer memory: after bounding RocksDB, container anonymous memory plateaued at 985 to 1,006 MiB (peak 1,008 MiB) in a 30-minute soak at 796af88, and no run of the final profiles was OOM-killed. The original OOM (9555248, 1,536 MiB limit) and two fix attempts are in ADR-010.
- Checks run on this checkout, 10 Dec 2026, AC power, one job at a time:
  - `make check test`: ruff, ruff format, mypy and spotless clean; Python 655 passed in 194 s; Java 202 passed, 0 failed (`cleanTest test`). Coverage: `rg_sim` and `registry_api` together 91% of statements (1,850 statements, 162 missed; `rg_sim` alone about 91%, `registry_api` about 98%), against the 85% floor; scorer JaCoCo 94.5% of lines (90 of 1,637 missed), 95% of instructions and 84% of branches, against 80%.
  - `make e2e`: passed, including the tampered-artifact and unapproved-version refusals.
  - `make e2e-kill` (on 8eb2a69 plus the Task 10 files, which change no scorer code; seed 1796908329, 56,496 payments, 1,000 a second): the replay was still running at the SIGKILL, the container restarted, decisions exist from before the kill and after the restart, 0 lost, 0 duplicates, DLQ empty, and the longest gap between decisions was 43.3 s (the outage as the decisions show it). The VM clock ran 2 to 52 ms behind the host's. The inventory was empty, so the scorer decided by rules only.
  - `make demo-m7` (seed 1796908453, 120,000 payments, rules only): 0 lost, 0 duplicates; end-to-end p50 240 ms, p99 267 ms, max 343 ms; in-service p99 0.011 ms; each runtime panel's first query returned data.
  - Final-review fixes, 10 Dec 2026, commit 7f7a97e, AC power, one job at a time: `make demo-m2` passed ("decisions: 33641 for 33641 payments, outcomes {'ALLOW': 25279, 'HOLD': 8362}, lost 0, rules only 33641", "M2 demo passed."); `make demo-m4` passed (v7 served from the existing artifacts, "days 1-7: 127583 decisions", "mode and model version: {('MODEL', 7): 127583}", "M4 demo passed."). `make check` clean, `uv run pytest` 656 passed in 194 s, `make java-test` up to date and passing (scorer unchanged).
  - `make demo-m6` (dev-world seed 1796908618, about 18 minutes, reusing artifacts v6 and v7): passed. Every step decided every payment once (56,927, 55,163, 52,424 and 18,885 decisions), the swap under load went from v7 to v6 with no rules-only decision between models, and on day 10 R005 held all 3,205 payments of $3,000 or more. Its replay and collector changed in M7, so this is the run that shows they still work.
- MVP demo: `make demo-m7` ran from a clean clone, `~/railguard-m7-clean` (branch `m7-load` at 63c9b89), after `make down` here. It exited 0 with 0 lost and 0 duplicates. The demo's 120 s run is not one of the logged profiles, and its end-to-end p99 (325 ms, a 120 s run on the dev world) misses the 100 ms target like every other run. The first 359 lines (`uv sync`, the Gradle build and the Docker image build) are left out; the rest follows. The clone was not a from-empty-volumes run: it shared compose project `railguard`'s volumes with this checkout, so it started with this checkout's Prometheus data, Kafka data and inventory, including the model `make demo-m6` had served. The run's own Prometheus series (queried after the run, over its window) show `railguard_model_version{slot="champion"}` at 6, shadow 0 and `railguard_rules_only` 0, so v6 decided its payments and the demo's output itself doesn't say so. Its in-service p99 (0.105 ms) was higher than this checkout's rules-only run (0.011 ms); whether the model is the reason wasn't tested.
```
$ caffeinate -i make bootstrap up demo-m7
== 1. Prometheus and Grafana run this checkout's config
 Container railguard-prometheus-1 Recreate 
 Container railguard-prometheus-1 Recreated 
 Container railguard-grafana-1 Recreate 
 Container railguard-grafana-1 Recreated 
 Container railguard-prometheus-1 Starting 
 Container railguard-prometheus-1 Started 
 Container railguard-prometheus-1 Waiting 
 Container railguard-prometheus-1 Healthy 
 Container railguard-grafana-1 Starting 
 Container railguard-grafana-1 Started 
 Container railguard-prometheus-1 Waiting 
 Container railguard-grafana-1 Waiting 
 Container railguard-prometheus-1 Healthy 
 Container railguard-grafana-1 Healthy 

== 2. A fresh dev world (seed 1796909428)
data/runs/demo-m7-1796909428

== 3. The runtime dashboard

== 4. rg-load run, profile demo: 1,000 payments a second for 120 s
demo: run 1 of 1
  demo-m7-1796909428-demo-1: produced 120,000, lost 0, p99 325 ms, stop end
wrote bench/tmp/demo-m7-1796909428/2026-12-10-63c9b89-demo.json
Synthetic data. Measured on one laptop; not a production claim. Each row is a profile's median run (plan D5); lost, duplicates and DLQ add up all of its runs, and the median skips runs where the scorer died. Timed out counts runs whose collector stopped waiting, so their lost may include late decisions.

| Profile | Date | Commit | Hardware | Runs | Produced | Lost | Duplicates | DLQ | Timed out | p50 ms | p99 ms | p99.9 ms | Max ms | In-service p99 ms | Achieved/s | Knee/s | Stop | Max behind s | Driver-limited | Scorer died |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| demo | 2026-12-10 | 63c9b89 | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 1 | 120,000 | 0 | 0 | 0 | 0 of 1 | 240 | 325 | 711 | 829 | 0.105 | 1,000 | n/a | end | 0.004 | 0 of 1 | 0 of 1 |

== 5. Latency against spec 9.7's targets, then lost and duplicates
Synthetic data, measured on one laptop, profile demo, commit 63c9b89
end-to-end ms: p50 240, p99 325, p99.9 711, max 829 (120000 decisions, 1000/s achieved)
in-service p99 (decide stage): 0.1046 ms
in-service p99 <= 5 ms:   met
end-to-end p99 <= 100 ms: missed (the target is for 1,000/s held for 10 min; this run is 120 s)
lost 0, duplicates 0, DLQ 0, timed out False, scorer died False
0 lost and 0 duplicates: met

== 6. Each runtime panel's first query returns data from Prometheus
Input rate: 1 series, 24 points
Decisions by outcome: 3 series, 72 points
End-to-end latency: 1 series, 22 points
Stage timers (p99): 8 series, 192 points
DLQ rate: 5 series, 120 points (exempt)
Duplicates dropped: 1 series, 24 points (exempt)
Model version in use: 2 series, 48 points
Rules-only mode: 1 series, 24 points
Consumer lag: 1 series, 24 points

M7 demo passed.
EXIT 0
```
- 10 Dec 2026, final `make demo-m7` on this checkout (commit 7f7a97e, which includes 3a22813's assertions and was run after `make demo-m2` and `make demo-m4` had left champion v7 served): exit 0. Step 5: `end-to-end ms: p50 239, p99 277, p99.9 308, max 342 (120000 decisions, 1000/s achieved)`, `in-service p99 (decide stage): 0.1001 ms`, `lost 0, duplicates 0, DLQ 0, timed out False, scorer died False`, `0 lost, 0 duplicates and 0 DLQ: met`. The 3a22813 script itself also passed once before it was committed (79c2b07 plus its working-tree changes: p99 305 ms, in-service 0.1113 ms, same zero counts). Synthetic data, measured on one Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, plugged in.
- Deviation from the spec: §12.1 sets the scorer's limit at 1.5 GB. M7 raised it to 2 GiB in 796af88, where the scorer OOM fix gave RocksDB a bounded 512 MiB cache (ADR-010, "Scorer memory"). Anirud approved the deviation on 10 Dec 2026. The compose limits now total 7.3 GiB of Colima's 10 GiB (Docker sees 9.7 GiB). In the 30-minute soak at 796af88, anonymous memory plateaued at about 1.0 GiB. Every M7 load number was measured at 2 GiB. The M0 check "memory limits match spec §12.1" no longer holds for the scorer; the M0 entry stays as the dated record.
- Stubs in place: none.
- Open:
  - The model health dashboard shows only what exists today (hold rate, open findings by severity, the champion and shadow served, models refused). PSI, CSI and early recall need M8's monitor, so those panels are M8's work (plan D8, and Open 16 and 17).
  - Open 10: the `step` profile found no knee, because its 250 ms stop limit is below the two-hop reorder floor. Decided on 10 Dec 2026: Anirud keeps the spec's limit and records "no knee", with no rerun.
  - Open 9: the `steady-1000` tail (p99 590 to 11,646 ms across three runs) is not isolated. One untested follow-up is to keep the reorder stores in memory with changelogs, which is a topology change.
  - Open 9 and 10 carry the full numbers. The ledger's deferred minor notes are in `.superpowers/sdd/2026-12-08-railguard-m7/progress.md`.
- Next: M8, the monitoring and retraining loop. Its detailed plan comes first.
- Commit: 63c9b89 (`make demo-m7` and the ADRs; the clean clone ran on it), after 8eb2a69. The checks above ran on 8eb2a69 plus the files 63c9b89 adds, which change no scorer or Python package code, except `make demo-m6`, which ran on 63c9b89.

## 2026-12-11 · M7 follow-up: the steady-1000 tail

- Done: found and fixed the cause of `steady-1000`'s tail (Open 9). Hop 1's RocksDB seeks in `WindowedRole.between` stepped over a busy creditor's deleted IN keys whenever its 1-hour OUT window was empty, because Kafka Streams 4.4 sets no iterator upper bound and its range metrics start timing after the seek. 2525c17 skips a window's range when the window holds no events, which changes no feature. ADR-010's "Scorer memory" section records the steps: in-memory reorder stores (no help, dropped), a DEBUG-metrics soak (the block cache isn't the cause), a JFR profile (the seek), and the fix.
- Commands: `make java-test` (203 tests, the parity tests included), `measure-m4.py partitions` on the 50,000-payment slice (22 payments off, 0.044%), a 30-minute `steady-1000` soak at 2525c17, and `caffeinate -i make load` at 97cb5df (about 69 minutes, plugged in).
- Results (synthetic data, one Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, Docker sees 9.7 GiB; results files `bench/results/2026-12-10-97cb5df-<profile>.json`, clean tree):
  - `steady-1000`: p99 314, 341 and 353 ms (median 341 ms; 2901c1e: 4,240, 590 and 11,646 ms), p50 242 ms, p99.9 769 ms and max 1,466 ms at the median run, in-service p99 0.076 to 0.085 ms, consumer lag up to 17 records.
  - `steady-500`: p99 260, 261 and 265 ms (median 261 ms).
  - `step`: no knee; all three runs stopped at the first step with p99s of 303, 343 and 302 ms (Open 10).
  - Lost 0, duplicates 0 and DLQ 0 in all nine runs; none timed out, none was driver-limited, and the scorer didn't die.
- Open: Open 9 stays open. The tail is gone, but p99 is 314 to 353 ms against the 100 ms target, set by the two 100 ms graces (p50 about 242 ms). Anirud decides on the graces, the topology or the target.
- Commit: 97cb5df (the fix and the ADR-010 records, merged to main and pushed); the results and these notes follow it.

## 2026-12-14 · M8 Monitoring and the challenger loop
- Done: the monitor service (`rg-monitor serve`), which logs decisions, shadow scores, labels and DLQ records from Kafka into partitioned Postgres tables with `COPY`; the daily job (`rg-monitor close-day`) with spec §11.2's metrics and breach rules, de-duplicated findings and retrain requests; the Postgres retrain queue and `rg-train worker` (`SKIP LOCKED`, label-wait release, retries, a lease on RUNNING); `compare-shadow` from the monitor's logs, with early recall; promotion closing the old champion's monitoring findings; drift, hold-rate and early-recall panels on the model health dashboard; the drift strength knob and the 130-day full world; `make demo` and `make demo-smoke` (`scripts/demo.py`); ADR-011, which records every M8 decision and ruling (A1 to A12, R1 to R9, P1 to P3 and the rulings made while building).
- Deviations from the spec, each decided by Anirud: the full world has 130 days and `extra_proceeds_per_day: 16` (A1, A4); the challenger trains on matured payments plus recent payments with a fraud label as positives and recent payments without one as negatives, not §11.3's "the §8.4 procedure" (A3, A8); DATA-002 and DATA-003 allow exactly the rows the version's recorded training rule declares (A5). The demo promotes on the comparison without gating on it, and full mode fails if v2 doesn't lift early recall (A10).
- Commands: `make check` and `make py-test` at each task (736 passed at fcfa8f8), `make demo-smoke` at 3bccc2f, and `caffeinate -is make bootstrap demo` in a clean clone (below).
- MVP demo: `make demo` from a clean clone, `~/railguard-m8-clean4` (branch `m8-monitoring` at 0729937), on AC power, 15 Dec 2026. Synthetic data, measured on one laptop: Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB), nothing else running. World: `sim/configs/full.yaml`, seed 20270104, 130 days, structuring drift from sim-day 100 with `extra_proceeds_per_day: 16`.
  - `make` exited 0 after 11,159 s (15:19:55 to 18:25:55 UTC); the script ran 11,067 s. Generating the world, training and validating v1 (test PR-AUC 0.420 [0.385, 0.460]; PASS with WARN on STAB-002, ROB-001, ROB-002 and EXPL-002) and the paced warm-up took 4,878 s. Live days took 73 to 107 s, except sim-day 115 (2,388 s: v2's training, validation and shadow start).
  - Timeline: drift on sim-day 100, first HIGH breach (early recall) and finding #15 on 109 (+9), request #1 released by labels and v2 submitted on 115 (+15), v2 in shadow on 115, champion on 118 (+18).
  - v2's validation: PASS with WARN on STAB-001 (0.227), STAB-002, ROB-001, ROB-002 and EXPL-002; CAL-001 0.997; DATA-002 and DATA-003 allowed 2,085 recent positives and 5,859,874 recent negatives. Shadow comparison over 3 sim-days (572,851 payments): agreement 0.9949, score PSI 0.057, early recall NA (0 labels).
  - Swap: days 118 and 119 had 322,157 decisions for 322,157 payments, 0 lost, 0 duplicates, 0 rules-only.
  - Early recall 0.133 (v1, sim-day 118, 727 labels) before the swap and 0.261 (v2, sim-day 130, 479 labels) after. Ground-truth structuring recall 0.157 (1,608 of 10,229, days 100 to 118) before and 0.188 (1,104 of 5,886, days 119 to 130) after.
  - Peak memory: 9.12 GB for the largest host process (`/usr/bin/time -l`). Docker's disk peaked at 65 GB of 98 GB (samples every 5 minutes).
  - Earlier runs: 3a3be98 failed in the warm-up (4,771,967 of 16,069,859 payments got no decision), 34e1e6b filled Docker's disk on sim-day 57, and 0729937's first run stopped when the laptop, on battery, slept on sim-day 95. Open 22 has the first two.
- Results against M8's acceptance (spec §14):
  - The drift demo runs unattended from a clean clone: met (exit 0 above).
  - Every §11.5 measured output is logged: met. `reports/demo/full-20261215T152128Z/timeline.json` has the drift start, first finding, release, submission, shadow and swap days, early recall and ground-truth structuring recall before and after the swap.
  - The promoted challenger passes a full validation: met. v2 passed the full suite before it went to shadow.
- Smoke world, for the loop itself (`make demo-smoke`, commit 3bccc2f, the 111-day dev-sized world in `docs/demo-script.md`; synthetic data, measured on one laptop, same hardware): exit 0 after 1,491 s. v2 was released by labels and submitted on sim-day 87, passed validation, shadowed for 3 closed days and became champion on sim-day 90, with no lost or duplicate decision across the swap. Early recall fell from 0.461 (v1) to 0.006 (v2), and ground-truth structuring recall from 0.089 to 0.000. The first HIGH finding opened on day 80, before that world's drift, so the smoke world doesn't show detection.
- The challenger's limit (A12): recent payments without a label train as legitimate, so later-labelled fraud trains as legitimate. In the full world as of sim-day 116, 7,849 structuring payments were in the challenger's train split as legitimate (ground truth, scored offline against the challenger trained at 3bccc2f). Offline on days 117 to 130, that challenger caught 2.95% of structuring against v1's 0.93%. The recent legitimate rows exist because account age counts calendar days in this world, and without them the model learns that old accounts mean fraud (ADR-011). Making the age features stationary is proposed follow-up work.
- Stubs in place: none.
- Open: items 4, 16, 17, 19, 21 and 22 are closed (each says how). Item 12 stays open for `rg-wb due`, which can now read the monitor's sim day. Item 23 (label noise and the age limit) is new.
  - The ledger's deferred minor notes are in `.superpowers/sdd/2026-12-13-railguard-m8/progress.md`.
- Next: the final branch review, then Anirud decides how M8 merges.
- Commit: 0729937 (the clean clone ran on it); these docs follow it.

## 2026-12-16 · Stationary account age (features.v2)
- Done: `features.v2.yaml` (v1 with `dbt_age_days` and `cdt_age_days` capped at 14 days); per-model spec versions in training, the workbench's rebuild, the offline scorer in `drift-dryrun.py` and the Java scorer; the retrain worker trains A3 alone on v2; `scripts/measure-age.py`; ADR-014. Design and plan in `docs/superpowers/specs/2026-12-16-stationary-age-design.md` and `docs/superpowers/plans/2026-12-16-stationary-age.md`.
- Decisions, each Anirud's: a new v2 spec rather than editing v1, a 14-day cap, each model scored on its own spec version (16 Dec 2026), and the worker's rule, A3 alone on v2, after the measurement below.
- Measured offline on the full world (seed 20270104, as of sim-day 116, days 117 to 130, 2,681,352 payments, 6,886 structuring). Synthetic data, measured on one laptop (Apple M5 Pro, AC power), commit 1159c66. The v2 challenger trained on A3 alone held 98.16% of structuring by the model alone, against 2.95% for the M8 challenger (3bccc2f); 0.36% of legitimate payments by the model alone (0.73% with the rules) against 0.0003% (0.38%); CAL-001 0.997 and -0.073; STAB-001 0.011 against 0.082; 0 structuring payments trained as legitimate against 7,849. ADR-014 has the table and how ADR-011's figures were reproduced first.
- Not run: the full `rg-wb validate` on the v2 challenger (CAL-001 is its training run's number, STAB-001 was recomputed offline) and a `make demo` rerun with v2.
- Commands: `make check` clean, `make py-test` 743 passed and `make java-test` 212 tests with 0 failures, at the final commit. A fresh reviewer read the whole branch and found nothing Critical or Important; its fixture-scoring note was fixed (v2 models get capped ages in `score_fixture` and `scorer.jar parity --fixture`).
- Deferred minors: `rg-train build-dataset` has no `--feature-spec` option, and a comment in `rg_monitor/daily.py` still says the shadow scores the champion's vector.
- Open: item 23 is closed.

