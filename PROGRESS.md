# Railguard progress

The build log for Railguard. The brief is [RAILGUARD_SPEC.md](RAILGUARD_SPEC.md) and the plan is [docs/superpowers/plans/2026-11-30-railguard.md](docs/superpowers/plans/2026-11-30-railguard.md). New entries go at the bottom, in the format from spec §2.2.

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
8. Commits: author `AnirudIye` with the GitHub noreply email. No AI co-author or attribution lines.

## Stubs in place

- The scorer runs placeholder rule R000 (hold at $10,000 or more), retired in M4. R001 to R004 need the streaming features that arrive in M4, so today only R000 and the R005 fail-safe can fire.
- registry-api is a health-only FastAPI stub. Replaced in M6.

## Open

1. Colima shares only `$HOME` with Docker. Keep clones under the home folder.
2. Dedupe eviction scans the whole `uetr-seen` store every simulated hour. Measure its cost at full-world scale in M7 (ADR-008).
3. The pacs.008 XSD's licence covers use but not explicitly redistribution. Check this before the repo goes public (`contracts/iso20022/README.md`).
4. In the full world, structuring adds only about 30 to 50 payments a day, against about 2,700 legitimate payments a day already in the $4,500–$4,950 band (`data/runs/full/report.html`, drift chart). Score and feature distribution checks (PSI, CSI) may not breach. The early-recall drop is the likelier signal. M8 must decide whether to make the drift scenario stronger (it needs Anirud's OK, because it changes the spec's world) or to rely on the recall breach.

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
- MVP demo: `CI=1 make bootstrap up demo-m0 GRADLE=<eclipse-temurin:21-jdk wrapper>` ran from a clean clone of commit 5250f64 (under `$HOME`), after `make reset`. `CI=1` only skips opening the browser. Exit 0. Output:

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
- Commit: 5250f64 (the demo ran on this commit)

## 2026-11-30 · M0 verification (PR #1)

- Done: Anirud installed Temurin 21.0.13.1, which resolves the host-JDK item that was under Open. M0 was then tested end to end before moving on to M1.
- Host JDK, fresh clone: `gh repo clone` of `m0-bootstrap` at b36698d, then `CI=1 make bootstrap check test up demo-m0` with the default `./gradlew`. Exit 0. Gradle 9.9.3 on Temurin 21.0.13.1; ruff and mypy clean; pytest "2 passed"; JUnit tests="1" failures="0"; "M0 demo passed."
- CI on PR #1 (b36698d), all passed:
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
- Commit: b36698d (the tests ran on this commit)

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
- MVP demo: `make bootstrap up demo-m1` ran from a clean clone of commit ebe1ab2 under `$HOME`, after `make reset`, on the host JDK (Temurin 21.0.13.1). Exit 0. Output:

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
- Commit: ebe1ab2 (the demo ran on this commit)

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
- Tests (`make check test` on 5cf4435): ruff and mypy clean. Python: 193 passed, including 200 hypothesis streams of reference features against the oracle and the determinism tests. Java: 104 passed, 0 failures, including the 20 shared rule cases and `rulesOnlyModeHoldsFromThreeThousandDollars`.
- Results (Apple M5 Pro, 24 GB; Colima VM 8 CPUs, 10 GiB):
  - Full world (`full.yaml`, seed 20270104, commit 5cf4435): 104,800 accounts, 23,090,843 payments, 8,905 labels. Generation 32.6 s (33.6 s wall), 5.5 GB peak RSS, 1.1 GB on disk. Its file hashes equal those of the full world generated at d6bedb9.
  - Fraud in the full world (ground truth): ATO 707 payments from 213 incidents, APP_SCAM 304 from 145, MULE 14,513, STRUCTURING 1,343; 62 rings, 2 of them structuring.
  - `rg-sim report --run data/runs/full --strict`: exit 0, 11 of 11 checks within 20%. ATO incidents 213 against 202.2 configured; APP_SCAM 145 against 146.0; mule rings 60 against 60; reported share ATO 0.897, APP_SCAM 0.697, MULE 0.510, STRUCTURING 0.490 (configured 0.9, 0.7, 0.5, 0.5); median label delay days ATO 3.06, APP_SCAM 9.72, MULE 19.95, STRUCTURING 11.95 (configured 3, 10, 20, 12).
  - Reference features: 571,766 dev payments in 17.0 s, about 33,700 a second (commit 092b600).
  - Rules-only baseline, dev world (seed 1796169326), as of sim-day 60, so every payment is matured: hold rate 4.20%, precision 0.99%, recall 13.6%, value detection 19.2%, on 571,947 matured payments with 1,751 known frauds. R003 fired 14,316 times, R002 8,632, R004 2,206, R001 2,057. Most R003 holds are a warm-up artifact: every account counts as young at its first payment in the run. Spec §8.4 drops days 1 to 14 from training and evaluation from M3 on.
  - Against ground truth on the same payments (information a real bank wouldn't have): 3,756 fraud payments, 53.4% not reported by day 60, recall 13.1%, value detection 14.8%. Recall by type: APP_SCAM 3.0%, ATO 11.6%, MULE 13.3%.
  - The dev world's 20% checks can miss by chance: six seeds gave 39 to 66 ATO incidents against 49.8 expected. The full world is the acceptance run.
  - `make demo-m1` (seed 1796168913): 38,090 payments over days 1 and 2 gave 38,090 decisions (31,744 ALLOW, 6,346 HOLD, with R005 holds), 0 lost; 100 re-sent gave 0 new decisions; 10 malformed gave 10 DLQ records.
  - `make e2e` (seed 1796169239): 56,760 payments, 567 duplicates and 56 malformed; all 8 checks ok; 47,214 ALLOW and 9,546 HOLD.
  - Secret scan: 38 commits scanned, no leaks found.
- MVP demo: `make bootstrap up demo-m2` ran from a clean clone of commit 5cf4435 under `$HOME`, after `make reset`. Exit 0 in 65 s. Output (Kafka client retry warnings left out):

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
- Commit: 5cf4435 (the demo ran on this commit)
