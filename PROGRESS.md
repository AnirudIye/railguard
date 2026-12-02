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
4. The structuring drift is weak. In the full world (seed 20270104, commit 054014e) it adds 114 payments over sim-days 100 to 120, about 5 a day, against about 2,700 legitimate payments a day already in the $4,500–$4,950 band. Before the M2 review fixes it looked like 1,343, but most of that money didn't exist (see the 2 Dec entry). Score and feature distribution checks (PSI, CSI) are unlikely to breach, and its 54 labels make "recall on the structuring pattern" noisy. M8 must decide whether to make the drift stronger, for example by sending more proceeds to the structuring rings (it needs Anirud's OK, because it changes the spec's world) or to rely on the recall breach.
5. R004 at exactly 80% of the hour's inflow: Python's and Java's `expm1` can differ by one ulp, so the two sides can disagree on that exact boundary. M4 must pin it (compare in cents, or add a shared case at the boundary) before the scorer computes features.
6. DATA-001 needs null and sentinel rate ranges in `features.v1.yaml` before the M4 freeze. The M3 dataset (`data/datasets/full-85.parquet`, or `rg-train build-dataset`) gives the observed rates to set them from.
7. Two ONNX exports of the same model have different `onnx_sha256` values (artifacts v1 and v2 of the M3 run). The M3 review found the cause: skl2onnx gives each graph a random UUID as `graph.name`. Passing `name="fraud_gbm"` to `convert_sklearn` makes the bytes identical. Fix it before M5, whose registry and M6's hash gate treat the hash as the model's identity.
8. Reason codes for flags and capped features can never fire under spec §9.5's rule (unusual means strictly above p99 or below p01 of legitimate payments). In the M3 model's reason reference, `dbt_new_payee` and `is_night` have p99 1.0, their maximum, `pair_count_90d` has p01 0, its minimum, and `dbt_in_out_ratio_24h` has p99 10.0, its cap. So NEW_PAYEE and NIGHT_TIME are unreachable. The p99 and p01 values are also set by busy merchants (`cdt_distinct_senders_24h` p99 is 17,597; `dbt_secs_since_last_in` p01 is 27 s), so PAYEE_FAN_IN and FAST_FORWARDING will rarely fire on mule hops. The M4 plan must settle a rule for flags and capped features with Anirud before the freeze, because it changes a spec-defined behaviour.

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
- Tests (`make check` and `uv run pytest` on 054014e): ruff and mypy clean, Python 213 passed. Java unchanged (104 passed on 5cf4435).
- Line coverage (`pytest --cov`, spec §13.1 target 85%): rg_sim 88.5% (904 of 1,021 lines), rg_features 100%, rg_train 100%, rg_common 97.8%. The uncovered rg_sim lines are the Kafka paths (`replay`, `collect`, `inject`, `tail`), which `make e2e` and the demos exercise.
- Results (commit 054014e):
  - Full world: 104,800 accounts, 23,089,767 payments, 8,310 labels. Generation 37.2 s (38.4 s wall), 4.5 GB peak RSS (was 5.5 GB). Not generated twice at this commit; the determinism tests pass on small worlds.
  - Fraud (ground truth): ATO 714 payments from 208 incidents (largest drain $50,000; 4 of 190 drains hit the cap), APP_SCAM 299 from 147, MULE 14,513, STRUCTURING 114, all between $4,500.00 and $4,943.59. None of the 7 structuring senders sent more than it received.
  - `rg-sim report --run data/runs/full --strict`: exit 0, 12 of 12 checks within 20%, including the new drift check (114 STRUCTURING payments). Reported share STRUCTURING 0.474, median delay 10.7 days (configured 0.5, 12).
  - `make demo-m2` (seed 1796228605): exit 0. Baseline as of day 60: hold rate 4.20%, precision 1.06%, recall 13.9%, value detection 20.9% on 573,209 matured payments with 1,833 known frauds. Replay of days 14–15: 33,649 decisions for 33,649 payments, 0 lost, 54 labels. The dev world's ATO and APP_SCAM checks missed 20% by chance (39 against 49.8, 45 against 35.8), as noted in the M2 entry.
- Deferred minors from the review: `config_sha256` hashes compact JSON, not the `config.json` file; no Java record for `label.v1` yet (M4); PyYAML (YAML 1.1) and Jackson (1.2) read some scalars differently, so rule values stay plain numbers; `make replay` of the full world takes about 216 minutes because it also sends labels; `rg-train baseline` gives a traceback on pre-M2 runs and nulls for `--as-of-day` under 31; `unreported_share` means not reported by day T (M3 adds the never-reported share); businesses make about 6.3 payments a day against 6.0 configured; small report and doc wording nits.
- Open: items 4 (updated) and 5 (new) above.
- Commits: 33db1c5, a06b525, c5e3087, 054014e on `m2-review-fixes`.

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
- Tests (`make check test` on 02c16ee): ruff and mypy clean. Python: 262 passed. Java: 104 passed, rerun after the `features.v1.yaml` change.
- Line coverage (`pytest --cov`, spec §13.1 target 85%): rg_features 99.0% (190 of 192 lines), rg_train 98.3% (624 of 635), rg_sim 88.5% (unchanged), rg_common 97.8%.
- Results (Apple M5 Pro, 24 GB; full world seed 20270104 from commit 054014e; as-of day 85, seed 20270104; `artifacts/v3`, commit 02c16ee). All numbers are out-of-time test-split results on synthetic data:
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
  - Determinism: every run gives the same `dataset_sha256` and search trials: v1 and v2 (before the review fix), v3, a clean clone at d061d23 that regenerated the world, and that clone again at 02c16ee. v3 and the clone at 02c16ee also have identical calibration tables and golden vectors.
  - On 0921b64 (the review fixes change only rg_train): `make demo-m2` (seed 1796232918): 33,727 decisions for 33,727 payments, 0 lost. `make e2e` (seed 1796232965): all 8 checks ok. Its latency summary shows a negative p50 (−14 ms) at max speed, which looks like host and container clocks disagreeing. M7's latency metric must use one clock.
- MVP demo: `make reset`, then `make bootstrap demo-m3` in a fresh clone of commit d061d23 under `$HOME`, with `DEMO_NO_OPEN=1` so no browser window opened: exit 0 in 433 s including generating the full world, 7.6 GB peak RSS. After the review fixes, the same clone was updated to 02c16ee and `make bootstrap demo-m3` ran again: exit 0 in 399 s, reusing the world, 7.6 GB peak RSS, with the same summary table as below. Output of the first run (package install lines left out):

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
- Commit: 02c16ee (the final run and the clean-clone rerun used this commit)
