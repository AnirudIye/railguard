# Railguard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Railguard from `RAILGUARD_SPEC.md`: a simulated real-time pacs.008 fraud scorer (Java, Kafka Streams, ONNX) gated by a Python model-validation workbench, with drift monitoring and a challenger loop, all on one laptop with synthetic data.

**Architecture:** A Python simulator replays synthetic ISO 20022 payments to Kafka. A Java 21 Spring Boot scorer computes streaming features in a two-hop Kafka Streams topology, scores them with an ONNX model, and publishes decisions. A Python workbench validates and approves models into a Postgres inventory, and the scorer loads only approved, hash-verified artifacts through a FastAPI registry. A Python monitor drives retraining, shadow mode and promotion.

**Tech Stack:** Python 3.12 (uv workspace, polars, scikit-learn, skl2onnx, FastAPI, SQLAlchemy/Alembic), Java 21 (Spring Boot, Kafka Streams, onnxruntime, Gradle Kotlin DSL), Kafka 4.x in KRaft mode, Postgres 17, S3-compatible object store, Prometheus, Grafana, Docker Compose, kind and Helm.

**Spec:** `RAILGUARD_SPEC.md` (v1.0, 30 Nov 2026). Executors read the spec and this plan together. Section numbers below (§) refer to the spec.

## How this plan is organised

The spec has 11 milestones and estimates about 10 weeks of part-time work. A plan with every task broken down to test-first steps would be longer than the code, and later milestones would go stale before they started. So:

- **Part A** is the roadmap for M0 to M10. For each milestone it gives the build order, the spec gaps to settle, the risks, and what to measure. It doesn't repeat the spec's task lists.
- **Part B** breaks M0 into test-first tasks.
- Each later milestone gets its own detailed plan, `docs/superpowers/plans/<date>-railguard-mN.md`, written once the previous milestone's acceptance checks pass. Rule §2.2.1 already forbids starting earlier, and the detailed plan can then use the real interfaces and versions.

## Global Constraints

- Python 3.12, one uv workspace, one `uv.lock`. mypy strict, ruff (lint and format), pytest. No untyped public functions. Money is `int` cents (§2.7).
- Java 21 (Eclipse Temurin). Gradle Kotlin DSL, wrapper, `gradle/libs.versions.toml`. Spotless (google-java-format), Error Prone, JUnit 5, AssertJ, Testcontainers, JaCoCo. Money is `long` cents.
- Kafka 4.x using the `apache/kafka` image, single broker, KRaft mode. PostgreSQL 17. Prometheus and Grafana from their official images.
- Install only from Maven Central, PyPI and official Docker images. Pin every version, and pin images by digest. No `curl | bash`.
- All ports bind to `127.0.0.1`. Credentials come from `.env`, which is copied from `.env.example`.
- Compose memory limits: Kafka 1.5 GB, scorer 1.5 GB, Postgres 1 GB, every other service 512 MB or less.
- Business logic uses event time only. Wall clock appears only in `rg-sent-at` and `decided_at_wall`.
- Institutions are 901 to 915 (`SIM BANK n`). Names are `SIM PERSON n` and `SIM MERCHANT n`. No real institution numbers or names.
- "Synthetic data" appears on the README, every report and every dashboard. Never write "E-23 compliant"; write "modelled on OSFI E-23's expectations".
- Commits use conventional-commit messages. **Never add `Co-Authored-By` or any other AI attribution** (§2.5). This overrides the agent harness's default attribution lines. Never push.
- Never commit `.env`, `data/`, `artifacts/`, `reports/`, `*.parquet` or `*.onnx`. The exception is golden fixtures under 2 MB in `tests/golden/`.
- Every milestone ends with `make demo-mN` run from a clean clone, with the output pasted into `PROGRESS.md`. Every stub is listed under "Stubs in place" with the milestone that removes it.
- Never report a number or test result that wasn't run. Every performance number names the hardware, the load profile and the commit.
- No dead code and no commented-out blocks. Every `TODO` points to a line under "Open" in `PROGRESS.md`.
- The installed `make` is GNU Make 3.81 (the macOS default). Don't use newer Make features such as `.ONESHELL`, `!=` or `undefine`.
- Add a Makefile target only in the milestone where it first works, because §5.4 requires every target to work from a clean clone.

## Facts gathered on 30 Nov 2026 (this laptop)

| Item | Value |
| --- | --- |
| CPU, cores, RAM, OS | Apple M5 Pro, 15 cores, 24 GB, macOS 27.2.1, arm64 |
| Installed | Docker CLI 29.10.0, uv 0.13.0, Python 3.12.15, git 2.55.0, GNU Make 3.81, Node 26.7.0 |
| Missing | Any JDK, Gradle, kind, helm, kubectl, cloc, gitleaks |
| Docker | Runs through Colima, not Docker Desktop, with a vz aarch64 VM and a 100 GiB disk. It was stuck at 2 CPUs and 4 GiB, and was restarted at 8 CPUs and 10 GiB. Docker server 29.5.2. Record these as the "Docker CPU and memory allowance" in `rg-load hwinfo` (§12.4) |
| Repo | `git init -b main` was run on 30 Nov 2026, with no commits yet. `origin` is `https://github.com/AnirudIye/railguard` (private) |

What this means: 24 GB comfortably fits the 16 GB compose budget. Because the machine is arm64, every image and the onnxruntime native library need `linux/arm64` builds. That check is in Task 3 and Task 5.

## Decisions needed from Anirud before M0 code

### Answers so far (30 Nov 2026)

Copy these into `PROGRESS.md` in Task 1.

| # | Decision | Answer |
| --- | --- | --- |
| 1 | Hardware | Confirmed |
| 6 | JDK | Install Temurin 21 with Homebrew |
| 7 | Gradle distribution download | Approved |
| 9 | `git init` | Done. Never add Claude or any AI as co-author or contributor |
| 2 | CI | Set it up now (Task 7) |
| 5 | Java version | Stay on 21 |
| 8 | Docker | Done. Colima restarted with 8 CPUs and 10 GB (the daemon reports 8 CPUs and 9.7 GiB) |
| 2 | GitHub repo | Done. Private repo `AnirudIye/railguard` created and added as `origin`. Push only when Anirud asks; `gh` is logged in as AnirudIye with the `repo` and `workflow` scopes |
| — | Commit identity | Done. Repo-local `user.name=AnirudIye` and `user.email=304538822+AnirudIye@users.noreply.github.com` |
| 3 | M10 | Decide after M9 |
| 4 | Identity names | No objection given, so keep `anirud.dev` and `anirud.validator` |

### The original questions

These are the §16.2 questions, plus blockers this plan found.

1. **Hardware:** confirm the values in the table above. §5.1 says to ask, so these were detected and still need confirming.
2. **GitHub:** the repo name and visibility, and whether CI should be set up now (§13.2).
3. **M10:** whether to build the credit model.
4. **Identities:** whether `anirud.dev` and `anirud.validator` are fine.
5. **Java version:** stay on 21, or move to a newer LTS? Recommendation: stay on 21. It's the spec default and matches the job postings.
6. **How to get a JDK:** none is installed. Option (a) is Homebrew `temurin@21`, which downloads from Adoptium rather than an allowed source, so it needs Anirud's OK under §2.4. Option (b) is running every Gradle command inside the official `eclipse-temurin:21` image. Recommendation: (a), because an IDE needs a local JDK.
7. **Gradle distribution:** the wrapper downloads Gradle from `services.gradle.org`, which isn't Maven Central, so §2.4 requires an OK. The download is pinned with `distributionSha256Sum`. The same question may come up for Gradle plugins if a plugin marker isn't on Maven Central. Task 3 tries `mavenCentral()` only and stops to ask if that fails.
8. **Docker:** start Docker Desktop.
9. **Git:** OK to run `git init -b main` in `/Users/anirud/railguard`. This is local only, with no remote.

Questions asked later, in the milestone that needs them:

- M1: permission to download the pacs.008 XSD (file name, URL and size).
- M4 or M8: the demo world size (gap G1).
- M9: permission to install kind, helm, kubectl and cloc.
- M10: Anirud downloads the Freddie Mac data himself.

## Spec gaps this plan resolves or flags

Each gap has a recommendation. The milestone named in brackets records it as an ADR or a PROGRESS entry.

- **G1. The scorer starts cold if the live replay begins at day 85 (critical, M4).** Offline features such as `dbt_new_payee`, `pair_count_90d`, `dbt_age_days` and `cdt_age_days` are computed over everything since the run started. If the scorer first sees the world at day 85, every payee looks new and every account looks 0 days old. Hold rates explode, PSI breaches on the first day, and R003 fires on everything. **Recommendation:** the live scorer always consumes the world from day 1. Days 1 to 84 are warm-up, and the monitor and collector ignore sim days before `live_start_day: 85`. Cost: the full world is about 186k payments a day (90k × 1.4 + 10k × 6) × 120 days ≈ 22M payments, so warm-up is about 15.6M payments, or hours at 1,000/s. Measure real throughput in M4, then ask Anirud whether `make demo` may use a smaller demo world. That would be a scope change, so it needs his decision.
- **G2. Sim-day timings depend on laptop speed (M8).** If the replay keeps running while v2 trains and is validated, sim time keeps moving. "Sim-days to v2" would then measure wall-clock speed. **Recommendation:** the demo orchestrator replays one sim-day at a time. After each day it runs `rg-monitor close-day <d>` (the same function the watermark rule calls in service mode), the worker poll, and any workbench steps, then replays the next day. This makes the reported timeline deterministic.
- **G3. Champion promotion needs a shadow report before M8 builds one (M6).** §4.3 step 4 requires a shadow comparison report for champion promotion. The M6 demo promotes v1b after 1 sim-day of shadow, but Tier 1 requires 3 sim-days (§10.5), and `compare-shadow` is an M8 task. **Recommendation:** build a minimal `rg-wb compare-shadow` in M6 that reads `payments.shadow.v1` directly and reports agreement rate, hold rate for each model, and score PSI. M8 adds early recall from `label_log`. The M6 demo runs a 3-sim-day shadow. Shortening it would change a threshold, so that needs Anirud.
- **G4. Exactly-once latency versus the 100 ms p99 target (M1 early warning, M4 and M7 measurement).** Under `exactly_once_v2`, a downstream task reads a repartition topic only after the upstream transaction commits. The default EOS `commit.interval.ms` is 100 ms. The full topology has 3 sub-topologies (ingest and dedupe, hop 1, hop 2 and scoring), so one payment can wait up to about 3 commit intervals. Expect p99 above 100 ms with defaults. **Plan:** measure at `commit.interval.ms` 100, 20 and 10 in M1 (one sub-topology) and in M4 (three). Record the throughput and latency trade-off in ADR-008. Report real numbers; never lower the target.
- **G5. Kafka and simulated timestamps (M0).** Kafka 4.0 changed the default of `log.message.timestamp.after.max.ms` to 1 hour (KIP-1030; verify this in M0). Event times start on 2027-01-04, which is ahead of today's wall clock, so with `CreateTime` set to event time, every produce would be rejected, including to Streams' internal topics. Set the value broker-wide to `9223372036854775807`. The opposite failure follows: around **4 Jan 2027, partway through this project**, the wall clock passes the sim dates. After that, time-based retention (`retention.ms`, and Streams windowed-store changelogs) deletes records as soon as they're written, measured against their event timestamps. **Recommendation:**
  - Give simulation topics `retention.ms=-1` with a `retention.bytes` cap set in `.env`. The full world is tens of GB of uncompressed XML, so the cap also protects the Docker disk. Use zstd compression on the producer.
  - Build Streams state only from key-value stores with stream-time punctuator eviction, as §9.3 already describes. This includes the UETR dedupe store. Use no windowed stores, so changelogs are compact-only.
  - Record this in ADR-002.
- **G6. `dataset_sha256` is defined, but the dataset is never uploaded (M3).** §10.5 says the workbench "reloads the dataset by hash", but `rg-train submit` uploads only model files. **Recommendation:** the workbench rebuilds the dataset from `run_id` and `as_of_day` using `rg_features.offline`, then checks the hash. Hash a canonical form (UETR bytes, then the float64 feature matrix, then the label vector, in row order) instead of the Parquet bytes, so writer metadata can't break the match. Define this in M3, because `model_meta.json` carries it.
- **G7. Rule R004 needs dollars, but the vector holds `log1p(dollars)` (M2).** **Recommendation:** the rule engine takes `(amount_cents, features)`. R004 checks `amount_cents >= 0.8 * expm1(dbt_in_sum_log_1h) * 100`. That float is used only in a comparison and is never stored as money. Python and Java must use the same formula, with a parity test on rule outcomes.
- **G8. The `gt_` isolation test needs an allowlist (M2).** Two honesty appendices exist: the one in the `rg_train` evaluation (§8.7) and the one in the `rg_wb` report (§10.7). **Recommendation:** allow `gt_` columns only in `rg_sim/**`, `rg_train/honesty.py` and `rg_wb/report/honesty.py`. Any other reference fails the test.
- **G9. Where the XML is built, and how fast the simulator must be (M2).** Generating 22M payments in under 10 minutes needs generation vectorised per day with numpy, not a Python loop per payment. **Recommendation:** `generate` writes Parquet only. XML is rendered at replay time, and the 1% XSD sample is taken during that rendering. If generation takes over 10 minutes, report the real time and ask.
- **G10. M6 needs collector proof before M7 builds the collector.** The no-decision-gap check in M6 needs `rg-load collect`. **Recommendation:** M1 builds the counting part (decisions per UETR, duplicates and losses against the produced count) as the end-to-end assertion tool. M6 adds gap detection, and M7 adds the HDR latency histogram.

## Review Focus

These are the five failure modes the spec implies but no spec test exercises, most likely first. Each one has a test in the milestone that owns the code.

1. **Wall clock later than event time.** After about 4 Jan 2027, simulated records must still be accepted, stay retained, and restore Streams state after a restart. The test asserts the broker config in M0 Task 5. In M1, an integration test produces a record timestamped 2027-01-04 and a record 30 days older than the wall clock, waits past the retention check interval, and reads both back.
2. **Scorer started cold, or restarted, partway through the world.** Features after warm-up, and after a restart from changelogs, must equal the reference implementation. The M4 test replays days 1 to 20, restarts the scorer, replays days 21 to 25, and asserts parity on days 21 to 25.
3. **The shadow model promoted to champion.** This scorer instance holds the same version in both slots for a moment. Ending the shadow must not close the session the champion uses. The M6 test promotes a shadow model to champion with lifecycle events delivered in both orders, then asserts the champion is still scoring 30 s after the drain, with no decision gap and no shadow records afterwards.
4. **Amount edge cases across languages.** Python and Java must agree on every input.
   - `"1"`, `"1.5"`, `"1.50"` and `"0.01"` parse to 100, 150, 150 and 1 cents.
   - `"1.234"` passes the XSD, so it goes to the DLQ as `PARSE_ERROR`.
   - `"-1.00"` goes to the DLQ as `XSD_INVALID`.
   - An 18-digit amount that overflows `long` cents goes to the DLQ as `PARSE_ERROR`, never a wrapped value. Python ints don't overflow, so Python needs the same explicit range check.
   - A zero amount is still undecided. The recommendation is `PARSE_ERROR` with the detail "zero amount", but Anirud decides in M1.

   The M1 test is a parametrised test in both languages over one shared table in `contracts/samples/amounts.jsonl`.
5. **Days with empty metric windows.** If a day has zero labels in the early-recall window, or zero decisions, the metric must be reported as NA. It must not be computed as 0, which would breach the "drop over 30%" rule and open a false HIGH finding and a retrain. The M8 test runs a daily job on a day with no labels and asserts no finding opens.

---

# Part A: Milestone roadmap

Order is strictly M0 → M9 (§2.2.1). M10 and the review UI (§9.9) are optional. The Python-only fallback track (M0, M2, M3, M5) is used only if Anirud asks for it. Inside a milestone, the Python and Java tracks can run in parallel once the contracts they share are committed.

The riskiest milestones are M4 (two-hop topology and parity), M2 (simulator realism and speed) and M8 (orchestrating the drift demo).

### M0 Bootstrap

See Part B. Delivers `make demo-m0`. ADR-001.

### M1 Walking skeleton

- **Ask first:** permission to download the XSD, giving the file name, URL and size. Check the RTR usage guide for the pacs.008 version (§6.4).
- **Order:**
  1. Contracts: `payment_event`, `decision` and `dlq_record` schemas, the XSD, golden samples, `amounts.jsonl` and `rules.v1.yaml` with R000.
  2. In parallel: the Python track (minimal simulator, pacs.008 writer, replay with event-time timestamps and headers, `tail`, counting collector) and the Java track (XSD validation with XXE disabled and a size limit, StAX parser, DLQ, UETR dedupe, R000, decisions).
  3. `make demo-m1`.
- **Settle:**
  - Review Focus 4 (amounts).
  - Review Focus 1, the behavioural half (timestamps).
  - A threat-model control: a DOCTYPE or entity message and an oversize message both go to the DLQ and never exhaust memory.
  - ADR-008 must note a limit: dedupe is per partition, keyed by debtor, so a reused UETR with a different debtor isn't caught.
- **Measure:** latency of the one-sub-topology skeleton at EOS `commit.interval.ms` 100 and 10 (G4). Log it as an early signal, not a claim.
- **Compose:** add a host listener for Kafka. Makefile adds `sim`, `replay`, `tail` and `e2e` (the count assertions only).
- **ADRs:** 002, 008. **Stubs:** R000 (removed in M4), minimal simulator (M2), registry-api (M6).

### M2 Realistic world

- **Order:**
  1. Behaviours (§7.3).
  2. Injectors: ATO, mules, APP scams, test faults. Each is its own module with its own tests.
  3. Labels and delays.
  4. Drift config.
  5. `manifest.json` and the determinism test.
  6. Data report.
  7. `features.v1.yaml` and `rg_features.reference`.
  8. Python rule engine (G7) and the rules-only baseline on matured labels.
  9. `gt_` isolation test (G8).
- **Contracts:** `label.v1` schema.
- **Measure:** `full.yaml` generation time against the 10-minute target (G9), and whether fraud rates land within 20% of the configured rates.
- **ADR:** 006. **Risk:** mule fan-out comes out too regular. Check the data report before building M3 on top of it.

### M3 Model v1, offline

- **Order:**
  1. `rg_features.offline` (polars), with parity against the reference on a 50k slice.
  2. Dataset builder: maturity rules, splits, and the day 1 to 14 warm-up exclusion. Put the DATA-002 and DATA-003 logic in reusable functions; M5 calls them.
  3. Training: 30 random-search trials, isotonic calibration as a table, `t_hold` and `t_block`.
  4. Baselines: rules-only and logistic regression.
  5. Evaluation: day-block bootstrap and the honesty appendix.
  6. ONNX export, PAR-001, golden vectors and `model_meta.json`.
- **Settle:**
  - G6, the `dataset_sha256` definition.
  - Train on features cast to float32, then compare ONNX against scikit-learn on those same float32 inputs. The M0 smoke test establishes this pattern.
  - `rg-train submit` waits until M5, because the inventory table arrives then. The M3 demo writes artifacts locally.
- **Risk:** polars memory on about 22M rows with 24 GB of RAM. Compute features lazily, day by day.
- **ADRs:** 004, 005, 009.

### M4 Online features and live model scoring (largest milestone)

- **Order (front-load risk):**
  1. Build the `TopologyTestDriver` parity harness against `export-fixture` first, using stateless features 0 to 5.
  2. Hop 2 debtor features.
  3. Hop 1 creditor features and inflow activity records.
  4. ONNX scoring, calibration, thresholds, rules R001 to R004, `DecisionPolicy` and reason codes.
  5. Shadow plumbing (`shadow_score.v1` schema).
  6. `parity` and `bench` CLI modes.
  7. File model source (logged as a stub).
  8. Retire R000.
- **State:** key-value stores only, with ring buffers and stream-time punctuators (G5).
- **Settle:**
  - G1: replay from day 1 and measure how long warm-up takes. Ask about the demo world if warm-up is too slow.
  - Review Focus 2 test (cold start and restart).
- **Measure:**
  - Single-partition parity: must be exact.
  - 6-partition mismatch rate: target under 0.1%. If it's higher, stop and ask.
  - Java ONNX parity: 1e-5 or better.
  - State size per account.
  - G4 commit-interval sweep.
- **Fallback (§16.1):** compute creditor features from a GlobalKTable. Ask Anirud before switching.
- **ADR:** 010. **Stub:** file model source (removed in M6).

### M5 Workbench

- **Order:**
  1. Alembic schema, the append-only audit trigger and its test (Testcontainers Postgres).
  2. Status machine, with every allowed and forbidden transition tested, plus hypothesis.
  3. Identities.
  4. Test registry and `thresholds.yaml`.
  5. Test families: DATA, PERF, CAL, STAB, ROB, EXPL, PAR, OPS, FAIR, DOC.
  6. Independent recomputation: rebuild the dataset (G6), rescore with the ONNX model, and compare against `eval.json` at 1e-6.
  7. Automatic findings.
  8. Report: HTML, plus PDF if WeasyPrint's system libraries work.
  9. `approve`, `reject` and tier rules.
  10. `rg-train submit`.
- **Compose:** add `migrate`. Add `RG_*_IDENTITY` to `.env.example`.
- **Verify:** `shap.TreeExplainer` supports `HistGradientBoostingClassifier` in the pinned version (needed for EXPL-001 and EXPL-002).
- **Acceptance fixture:** a leaky dataset with one immature row must fail DATA-002.

### M6 Approval gate and registry

- **Order:**
  1. registry-api endpoints and their tests.
  2. Lifecycle events (`lifecycle_event.v1` schema).
  3. Scorer `RegistryClient`, `ArtifactVerifier` (sha256 and status) and `GoldenSmokeTest`.
  4. Hot swap with a 30 s drain.
  5. Rules-only mode: R005, the gauge, and retry every 30 s.
  6. Remove the file model source.
  7. Minimal `compare-shadow` (G3).
  8. Promotion rules: shadow period, report, and the first-model exemption written to the audit log.
  9. Collector gap detection (G10).
- **Settle:** Review Focus 3 test.
- **Acceptance:** "Stubs in place" is empty.
- **ADRs:** 007, 012.

### M7 Observability and load

- **Work:** all metrics, both dashboards, the collector's HDR histogram, `rg-load hwinfo`, the three profiles run 3 times each, the kill test (`make e2e-kill`) and `bench/README.md`.
- **Watch for:** the step test may hit the Python replayer's ceiling before the scorer's. The collector records the input rate actually achieved, and the report names whichever limit was hit.
- **Conditions:** about 2 hours of machine time, with the laptop plugged in and idle. If the §9.7 targets are missed, log the real numbers and tell Anirud.

### M8 Monitoring and the challenger loop

- **Order:**
  1. Monitor consumers and the log tables: `decision_log` partitioned by sim day and loaded with `COPY`, plus `shadow_log` and `label_log`.
  2. Daily job.
  3. Breach rules and finding de-duplication.
  4. Retrain queue (`FOR UPDATE SKIP LOCKED`) and the worker, including the label-wait release rules.
  5. Add early recall to `compare-shadow`.
  6. Champion promotion: retire the old champion and close the finding.
  7. Demo orchestrator (G2).
- **Compose:** add `monitor` and `trainer-worker`.
- **Settle:** G2, and G1's demo-world decision. Review Focus 5 test.
- **ADR:** 011.

### M9 Kubernetes and final polish

- **Ask first:** permission to install kind, helm, kubectl and cloc.
- **Work:**
  - A Helm chart with no Bitnami charts and no operators.
  - Scorer readiness that is true only when Streams is RUNNING and either a model or rules-only mode is active.
  - A rolling-update demo, proved by the collector.
  - README, runbook, and threat model. Map each control to its test; most of those tests exist by now.
  - `experience-points.md`, containing logged facts only.
  - A definition-of-done (§1.3) check run from a clean clone.
  - Confirm every CI job is green on `main`. CI starts in M0 Task 7. M1 adds `contracts.yml` and `e2e.yml` once there are contracts and a `make e2e` for them to run.

### M10 Optional credit model

Only if Anirud says yes, and only after he has downloaded the Freddie Mac data himself (§14 M10).

---

# Part B: M0 detailed tasks

M0 acceptance (§14): `make up` brings every container to healthy, and `make demo-m0` prints each service's health and opens an empty "Railguard runtime" dashboard. `make check test` passes. The checklist results and laptop specs are logged.

Services in M0 are `kafka`, `kafka-init`, `postgres`, `objectstore`, `objectstore-init`, `registry-api`, `scorer`, `prometheus` and `grafana`. The `migrate`, `monitor` and `trainer-worker` services arrive in M5 and M8.

The repo layout adds one directory that §5.2 doesn't list: `scripts/`, for demo scripts. Log that choice in PROGRESS (§2.3).

### Task 1: Repository skeleton

**Blocked on:** decision 9 (git init).

**Files:**
- Create: `.gitignore`, `README.md`, `PROGRESS.md`

**Interfaces:**
- Produces: the `PROGRESS.md` sections that every later entry appends to: `## Laptop`, `## Answers to open questions`, `## Stubs in place`, `## Open`, then dated entries in the §2.2 format.

- [x] **Step 1: `git init -b main` in `/Users/anirud/railguard`** (done 30 Nov 2026)

- [ ] **Step 2: Write `.gitignore`**

This is §5.3. Anchor `data/`, `artifacts/`, `reports/` and `bench/tmp/` to the root, so that package folders with those names, such as `rg_wb/.../reports/`, aren't ignored. `build/` and `.gradle/` should match at any depth.

```gitignore
.env
/data/
/artifacts/
/reports/
/bench/tmp/
*.parquet
*.onnx
.venv/
build/
.gradle/
node_modules/
!**/tests/golden/**
```

- [ ] **Step 3: Verify the ignore rules**

```bash
for p in .env data/runs/x/payments.parquet artifacts/v1/model.onnx reports/a.html java/scorer/build/libs/scorer.jar py/rg_sim/x.parquet bench/tmp/a.json; do git check-ignore -q "$p" || echo "NOT IGNORED: $p"; done
for p in .env.example contracts/samples/pacs008/valid-01.xml py/rg_sim/tests/golden/tiny.parquet py/rg_train/tests/golden/tiny.onnx bench/results/2027-01-01-abc-steady.json py/rg_wb/src/rg_wb/reports/cover.html.j2 py/rg_sim/src/rg_sim/data/names.py; do git check-ignore -q "$p" && echo "WRONGLY IGNORED: $p"; done
```

Expected: no output.

- [ ] **Step 4: Write a stub `README.md` and the `PROGRESS.md` skeleton**

The README has three things: a one-paragraph description, the notice "All data in this project is synthetic. Railguard has never used real bank data or real customers and is not used in production.", and a status line pointing to `PROGRESS.md`.

`PROGRESS.md` gets the sections listed under Interfaces. Fill `## Laptop` with the facts table, marked "pending Anirud's confirmation" until he confirms.

- [ ] **Step 5: Commit**

```bash
git add .gitignore README.md PROGRESS.md
git commit -m "chore: add repo skeleton, gitignore and progress log"
```

### Task 2: Python workspace and ONNX conversion check

**Files:**
- Create: `pyproject.toml` (workspace root, holding the ruff, mypy and pytest config) and `.python-version` (`3.12`)
- Create, for each of the 7 packages (`rg_common`, `rg_sim`, `rg_features`, `rg_train`, `rg_wb`, `registry_api`, `rg_monitor`):
  - `py/<pkg>/pyproject.toml`
  - `py/<pkg>/src/<pkg>/__init__.py`
  - `py/<pkg>/src/<pkg>/py.typed`
- Create: `py/rg_train/tests/test_onnx_conversion.py`, `uv.lock`
- Create: `docs/adr/001-monorepo.md` (the Python half of the version table)

**Interfaces:**
- Produces:
  - Workspace members, importable by package name.
  - Commands: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy py`, `uv run pytest`.
  - `TARGET_OPSET`, the pinned ONNX opset that M3 reuses.

- [ ] **Step 1: Pick versions and record them in ADR-001**

From PyPI, take the latest stable release of every Python library in §5.1, plus the dev tools. Record each version with its PyPI URL and today's date.

Add to `pyproject` only what M0 uses: numpy, scikit-learn, skl2onnx, onnx and onnxruntime in `rg_train`, and pytest, pytest-cov, hypothesis, mypy and ruff as dev dependencies. Later milestones add the rest at the versions ADR-001 records (§5.1: don't upgrade mid-project without a logged reason).

Pick the highest ONNX opset that both skl2onnx and onnxruntime support.

- [ ] **Step 2: Write the failing test**

```python
"""skl2onnx converts HistGradientBoostingClassifier within the PAR-001 tolerance (spec 5.1, 8.8)."""
import numpy as np
import onnxruntime as ort
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType
from sklearn.ensemble import HistGradientBoostingClassifier

TARGET_OPSET = 0  # replace with the opset chosen in step 1 (ADR-001)


def test_hist_gbm_onnx_matches_sklearn_within_1e_5() -> None:
    rng = np.random.default_rng(20270104)
    x = rng.normal(size=(5000, 25)).astype(np.float32)
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(size=5000) > 2.0).astype(np.int64)
    model = HistGradientBoostingClassifier(max_iter=100, random_state=0).fit(x, y)
    onx = convert_sklearn(
        model,
        initial_types=[("features", FloatTensorType([None, 25]))],
        options={id(model): {"zipmap": False}},
        target_opset=TARGET_OPSET,
    )
    session = ort.InferenceSession(onx.SerializeToString(), providers=["CPUExecutionProvider"])
    onnx_proba = session.run(None, {"features": x})[1][:, 1]
    assert np.max(np.abs(onnx_proba - model.predict_proba(x)[:, 1])) <= 1e-5
```

- [ ] **Step 3: Run it to confirm it fails**

Run: `uv run pytest py/rg_train/tests/test_onnx_conversion.py -v`

Expected: an error, because there's no workspace yet.

- [ ] **Step 4: Create the workspace**

- The root `[tool.uv.workspace]` has `members = ["py/*"]`. Each package uses the `src/` layout with a `tests/` folder.
- Pin every dependency with `==`.
- Set mypy to `strict = true`. Add an `ignore_missing_imports` override for `sklearn.*`, `skl2onnx.*` and `onnxruntime.*` only.
- Set ruff `target-version = "py312"`.
- Set pytest `testpaths = ["py"]`.

- [ ] **Step 5: Run the test to confirm it passes**

Run: `uv sync --all-packages && uv run pytest -v`

Expected: `1 passed`.

If the conversion fails, or the difference is over 1e-5, stop. The §16.1 fallback (LightGBM with onnxmltools) changes ADR-005, so ask Anirud first.

- [ ] **Step 6: Run the lint and type checks**

Run: `uv run ruff check . && uv run ruff format --check . && uv run mypy py`

Expected: no errors.

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml .python-version uv.lock py docs/adr/001-monorepo.md
git commit -m "build(py): add uv workspace and onnx conversion check"
```

### Task 3: Scorer stub (Java)

**Blocked on:** decisions 6 (JDK) and 7 (Gradle distribution).

**Files:**
- Create:
  - `java/settings.gradle.kts`
  - `java/gradle/libs.versions.toml`
  - `java/gradlew`, `java/gradlew.bat`, `java/gradle/wrapper/*`
  - `java/scorer/build.gradle.kts`
  - `java/scorer/src/main/java/com/railguard/scorer/ScorerApplication.java`
  - `java/scorer/src/main/resources/application.yml`
  - `java/scorer/src/test/java/com/railguard/scorer/ScorerApplicationTest.java`
  - `java/scorer/Dockerfile`
- Modify: `docs/adr/001-monorepo.md` (the Java half)

**Interfaces:**
- Produces:
  - `java/scorer/build/libs/scorer.jar`, set with `bootJar { archiveFileName = "scorer.jar" }`.
  - Actuator on port 8080, exposing `/actuator/health` and `/actuator/prometheus`.
  - Spring application name `railguard-scorer`.

- [ ] **Step 1: Pick versions and record them in ADR-001**

Choose these versions:

- the latest Spring Boot GA line that supports Java 21
- the `kafka-clients` version that line manages, confirmed compatible with the latest `apache/kafka` 4.x broker (§16.1 says to pin the client Spring Boot manages)
- the latest Gradle
- Spotless, Error Prone and the Error Prone Gradle plugin
- onnxruntime

Then download the onnxruntime jar from Maven Central and run `unzip -l` on it. Confirm it contains `ai/onnxruntime/native/linux-aarch64/` (the scorer runs in Docker on this Mac) and `osx-aarch64/`. Record the result.

- [ ] **Step 2: Generate the wrapper without installing Gradle**

```bash
docker run --rm -v "$PWD/java":/w -w /w gradle:<version>-jdk21 gradle wrapper --gradle-version <version> --gradle-distribution-sha256-sum <sha256>
```

In `settings.gradle.kts`, set `pluginManagement { repositories { mavenCentral() } }`. If a plugin marker doesn't resolve, stop and ask before adding the Gradle Plugin Portal.

- [ ] **Step 3: Write the failing test**

`ScorerApplicationTest.healthIsUpAndPrometheusIsExposed()` uses `@SpringBootTest(webEnvironment = RANDOM_PORT)` and the HTTP test client of the chosen Boot line. It asserts:

```java
assertThat(get("/actuator/health").statusCode()).isEqualTo(200);
assertThat(get("/actuator/health").body()).contains("\"status\":\"UP\"");
assertThat(get("/actuator/prometheus").body()).contains("jvm_memory_used_bytes");
```

- [ ] **Step 4: Run it to confirm it fails**

Run: `cd java && ./gradlew :scorer:test`

Expected: FAIL, because there's no application class.

- [ ] **Step 5: Implement**

`ScorerApplication` is a plain `@SpringBootApplication` with a `main` method.

`application.yml` sets:
- `server.port: 8080`
- `management.endpoints.web.exposure.include: health,prometheus`
- `spring.application.name: railguard-scorer`

The build uses:
- the Java toolchain 21
- the web starter, the actuator, and `micrometer-registry-prometheus`
- Spotless with `googleJavaFormat()`
- Error Prone with warnings as errors
- JaCoCo, finalized by `test`

- [ ] **Step 6: Run the checks**

Run: `cd java && ./gradlew check`

Expected: `BUILD SUCCESSFUL`. This covers tests, `spotlessCheck` and the Error Prone compile.

- [ ] **Step 7: Write the Dockerfile**

- Base image `eclipse-temurin:21-jre`, pinned by digest, and it must have an arm64 manifest.
- Copy `build/libs/scorer.jar`.
- Set `JAVA_TOOL_OPTIONS=-XX:MaxRAMPercentage=75`.
- Run as a non-root user.

Run: `docker build -t railguard/scorer:dev java/scorer`

Expected: the build succeeds.

- [ ] **Step 8: Commit**

```bash
git add java docs/adr/001-monorepo.md
git commit -m "feat(scorer): add spring boot stub with actuator health"
```

### Task 4: registry-api stub

**Files:**
- Create: `py/registry_api/src/registry_api/app.py`, `py/registry_api/tests/test_app.py`, `py/registry_api/Dockerfile`
- Modify: `py/registry_api/pyproject.toml` to add fastapi and uvicorn, plus httpx as a dev dependency

**Interfaces:**
- Produces: `registry_api.app:app`, served by `uvicorn registry_api.app:app --host 0.0.0.0 --port 8081`, with `GET /healthz` returning `{"status": "ok"}`.

- [ ] **Step 1: Write the failing test**

```python
from fastapi.testclient import TestClient

from registry_api.app import app


def test_healthz_returns_ok() -> None:
    response = TestClient(app).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `uv run pytest py/registry_api -v`

Expected: FAIL with `ModuleNotFoundError: registry_api.app`.

- [ ] **Step 3: Implement `app = FastAPI(title="railguard-registry-api")` with `GET /healthz`**

- [ ] **Step 4: Run it to confirm it passes**

Run: `uv sync --all-packages && uv run pytest py/registry_api -v`

Expected: `1 passed`.

- [ ] **Step 5: Write the Dockerfile and build it**

- Base image `python:3.12-slim`, pinned by digest.
- Install uv with `pip install uv==<ADR-001 pin>`, from PyPI, so no other image source is needed.
- The build context is the repo root, because the lockfile lives there.
- Run `uv sync --frozen --no-dev --package registry_api`.
- Run as a non-root user.

Run: `docker build -f py/registry_api/Dockerfile -t railguard/registry-api:dev .`

Expected: the build succeeds.

- [ ] **Step 6: Commit**

```bash
git add py/registry_api uv.lock
git commit -m "feat(registry-api): add fastapi stub with healthz"
```

### Task 5: Compose infrastructure

**Files:**
- Create:
  - `deploy/compose/docker-compose.yml`
  - `deploy/compose/kafka/create-topics.sh`
  - `deploy/compose/prometheus/prometheus.yml`
  - `deploy/compose/grafana/provisioning/datasources/prometheus.yml`
  - `deploy/compose/grafana/provisioning/dashboards/railguard.yml`
  - `deploy/compose/grafana/dashboards/railguard-runtime.json`
  - `.env.example`
  - `scripts/demo-m0.sh`
- Modify: `docs/adr/001-monorepo.md` (the image table and the object store choice)

**Interfaces:**
- Consumes: the `railguard/scorer:dev` image (Task 3) and the `railguard/registry-api:dev` image (Task 4).
- Produces:
  - Compose project `name: railguard`.
  - The six topics in §6.1.
  - Bucket `railguard`.
  - Grafana dashboard uid `railguard-runtime`.
  - Host ports 3000, 9090, 8081 and 8080 on `127.0.0.1`.

- [ ] **Step 1: Choose the images and record them in ADR-001**

Check MinIO's licence and image status. My information, current to mid-2026, says MinIO's community edition went source-only in October 2025 and stopped publishing images, so expect this check to fail. If it does, use SeaweedFS: it's Apache-2.0 and runs as a single container with `weed server -s3`. §5.1 permits this and code reaches the store through boto3. Record the choice.

Pin `apache/kafka` (latest 4.x), `postgres:17`, Prometheus, Grafana and the object store by digest. Confirm each one has an arm64 manifest with `docker buildx imagetools inspect <image>`.

Verify the KIP-1030 default for `log.message.timestamp.after.max.ms` (G5) in that Kafka version's docs.

- [ ] **Step 2: Write `scripts/demo-m0.sh` (the failing check)**

The script prints `<service>  <health URL>  <status>` for every service, then asserts the following. It exits 1 on the first failure.

1. Every long-running service is `healthy`, and `kafka-init` and `objectstore-init` exited 0. Read this from `docker compose ps --format json`.
2. Each §6.1 topic exists with the partition count set in `.env`. Check with `kafka-topics.sh --describe` inside the kafka container.
3. `models.lifecycle.v1` has `cleanup.policy=compact`. The other topics have `retention.ms=-1` and a `retention.bytes` value (G5).
4. The broker's `log.message.timestamp.after.max.ms` is `9223372036854775807`. Check with `kafka-configs.sh --describe --all` on broker 1.
5. Bucket `railguard` exists. Check with the object store's own CLI inside its container.
6. `GET http://127.0.0.1:3000/api/dashboards/uid/railguard-runtime` returns 200, using the admin credentials from `.env`.

Finally, the script runs `open http://127.0.0.1:3000/d/railguard-runtime`.

Run: `scripts/demo-m0.sh`

Expected: FAIL, because no stack is running.

- [ ] **Step 3: Write `.env.example`**

Use obvious local-only defaults:

- Postgres user, password and database
- object store keys
- Grafana admin credentials
- `INBOUND_PARTITIONS=6`, `DLQ_PARTITIONS=1`, `DECISIONS_PARTITIONS=6`, `SHADOW_PARTITIONS=6`, `LABELS_PARTITIONS=3`
- `SIM_TOPIC_RETENTION_BYTES`

- [ ] **Step 4: Write the compose file and the topic script**

**kafka:**
- KRaft, single combined node.
- `KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR=1`, `KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR=1`, `KAFKA_TRANSACTION_STATE_LOG_MIN_ISR=1`. Exactly-once needs these on a single broker.
- `KAFKA_LOG_MESSAGE_TIMESTAMP_AFTER_MAX_MS=9223372036854775807`.
- `KAFKA_AUTO_CREATE_TOPICS_ENABLE=false`.
- Heap `-Xmx1g`, memory limit 1.5 GB.
- Healthcheck: `kafka-broker-api-versions.sh` against localhost.

**kafka-init:**
- Uses the same image and runs `create-topics.sh`.
- Uses `--create --if-not-exists`, so it's idempotent.
- Starts after kafka is `service_healthy`.

**postgres:**
- `pg_isready` healthcheck, 1 GB limit.

**objectstore and objectstore-init:**
- `objectstore-init` creates the `railguard` bucket.

**registry-api:**
- Port 8081.
- Healthcheck: Python `urllib` against `/healthz`.
- 512 MB limit.

**scorer:**
- Port 8080.
- Healthcheck: `bash -c 'exec 3<>/dev/tcp/127.0.0.1/8080 && printf "GET /actuator/health HTTP/1.0\r\n\r\n" >&3 && grep -q UP <&3'`. The JRE image has no curl.
- 1.5 GB limit.
- Starts after kafka-init has `service_completed_successfully`.

**prometheus:**
- Scrapes `scorer:8080/actuator/prometheus`.
- 512 MB limit.

**grafana:**
- Mounts the provisioning files read-only.
- 512 MB limit.

**For every service:** ports use the form `127.0.0.1:<port>:<port>`.

The dashboard JSON has title "Railguard runtime", uid `railguard-runtime`, and one text panel reading "Synthetic data. Portfolio project. Not a real bank system."

- [ ] **Step 5: Run the check to confirm it passes**

Run: `cp -n .env.example .env; docker compose --env-file .env -f deploy/compose/docker-compose.yml up -d --wait && scripts/demo-m0.sh`

Expected: every line shows `healthy`, every assertion passes, and the dashboard opens.

- [ ] **Step 6: Commit**

```bash
git add deploy .env.example scripts/demo-m0.sh docs/adr/001-monorepo.md
git commit -m "feat(deploy): add compose stack with kafka, postgres, object store, prometheus and grafana"
```

### Task 6: Makefile, clean-clone demo, ADR-001 and the PROGRESS entry

**Files:**
- Create: `Makefile`
- Modify: `docs/adr/001-monorepo.md` (finalise), `PROGRESS.md` (add an entry), `README.md` (add how to run M0)

**Interfaces:**
- Produces these M0 targets only: `bootstrap`, `check`, `py-test`, `java-test`, `test`, `up`, `down`, `reset`, `demo-m0`.

- [ ] **Step 1: Write the Makefile (Make 3.81-compatible)**

| Target | What it runs |
| --- | --- |
| `bootstrap` | `uv sync --all-packages --frozen`, then `cd java && ./gradlew --version`, then `[ -f .env ] \|\| cp .env.example .env` |
| `check` | ruff check, ruff format check, mypy, then `cd java && ./gradlew spotlessCheck compileJava compileTestJava` |
| `py-test` | `uv run pytest` |
| `java-test` | `cd java && ./gradlew test` |
| `test` | both of the above |
| `up` | `cd java && ./gradlew :scorer:bootJar`, then `docker compose ... up -d --build --wait` |
| `down` | `docker compose ... down` |
| `reset` | `docker compose ... down -v` |
| `demo-m0` | `$(MAKE) up && scripts/demo-m0.sh` |

- [ ] **Step 2: Run the M0 acceptance checks**

Run: `make check test`

Expected: everything passes. That means 2 Python tests (the ONNX conversion check and registry `/healthz`) and 1 Java test.

- [ ] **Step 3: Run the demo from a clean clone and capture the output**

First stop the working-copy stack, because the clone uses the same project name and ports.

```bash
make down
```

```bash
tmp=$(mktemp -d) && git clone . "$tmp/railguard" && cd "$tmp/railguard" && make bootstrap up demo-m0 2>&1 | tee "$tmp/demo-m0.log"; make down
```

Expected: `demo-m0.sh` exits 0.

- [ ] **Step 4: Finalise ADR-001 and write the PROGRESS entry**

ADR-001 has four headings: Context, Decision, Alternatives considered, Consequences. It includes:
- every pinned version, with its source URL and date
- the results of the §5.1 checklist

The PROGRESS entry follows the §2.2 format and includes:
- the confirmed laptop specs
- the answers to §16.2
- the real output from Steps 2 and 3
- under "Stubs in place": the health-only scorer (replaced in M1) and the health-only registry-api (replaced in M6)
- the `scripts/` directory added to the layout
- next step: M1, starting with asking for the XSD
- the commit hash

- [ ] **Step 5: Commit**

```bash
git add Makefile docs/adr/001-monorepo.md PROGRESS.md README.md
git commit -m "docs: record m0 decisions, adr-001 and clean-clone demo"
```

### Task 7: CI (GitHub Actions)

Anirud asked for CI now. The repo `AnirudIye/railguard` exists and is private. The workflows first run when Anirud asks for a push (§2.4). `contracts.yml` and `e2e.yml` wait for M1, because before then they would have nothing to check.

**Files:**
- Create: `.github/workflows/python.yml`, `.github/workflows/java.yml`, `.github/workflows/secrets.yml`
- Modify: `docs/adr/001-monorepo.md` (pinned action SHAs)

**Interfaces:**
- Consumes: the commands behind the `check`, `py-test` and `java-test` targets from Task 6. CI runs the same commands as a local run.

- [ ] **Step 1: Scan the repo for secrets locally first**

```bash
docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:<pinned> git /repo --redact
```

Use the subcommand syntax of the pinned gitleaks version.

Expected: `no leaks found`.

- [ ] **Step 2: Write the three workflows**

Every workflow runs on every push and on `ubuntu-latest`. Pin every action by its full commit SHA: `actions/checkout`, `astral-sh/setup-uv`, and `actions/setup-java` with `distribution: temurin`, `java-version: 21` and `cache: gradle`.

| Workflow | Steps |
| --- | --- |
| `python.yml` | `uv sync --all-packages --frozen`, then ruff check, ruff format check, `mypy py`, and `pytest --cov` with the coverage report printed. Cache uv |
| `java.yml` | `cd java && ./gradlew check jacocoTestReport` |
| `secrets.yml` | Check out with `fetch-depth: 0`, then run the Step 1 command on the full history |

Keep only these per-push jobs, because private repos get limited free Actions minutes (§13.2).

- [ ] **Step 3: Commit**

```bash
git add .github docs/adr/001-monorepo.md
git commit -m "ci: add python, java and secret-scan workflows"
```

- [ ] **Step 4: After the first push Anirud asks for, confirm all three runs passed**

Run: `gh run list --limit 3`

Expected: `completed success` for `python`, `java` and `secrets`. Paste the output into `PROGRESS.md`.

---

## Self-review notes

- **Coverage:** every spec section maps to a milestone in Part A.
  - §5 and §12.1 go to M0. §6 goes to M1 and M2. §7 goes to M1 and M2.
  - §8 goes to M2 (the reference features), M3 and M4.
  - §9 goes to M1, M4, M6 and M7. §10 goes to M5 and M6. §11 goes to M6 and M8.
  - §12.2 to §12.4 go to M7. §12.5 and §12.6 go to M9. §13.2 runs once the repo exists. §15 is ongoing and ends in M9.
  - The ADR assignments match §14.
  - Schemas the spec doesn't assign to a milestone: `label.v1` goes to M2, `shadow_score.v1` to M4, `lifecycle_event.v1` to M6.
- **Proportion:** the plan is well under the spec's length. Part A references the spec instead of copying it.
- **Not checked here:** the current versions of Kafka, Spring Boot, the Python libraries and MinIO. These are M0 Task 2, 3 and 5 steps by design (§5.1). G5's KIP-1030 default and the MinIO status come from my training data and must be verified.
