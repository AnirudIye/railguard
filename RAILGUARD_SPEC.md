# Railguard: build spec for a coding agent

Owner: Anirud Iyengar · Spec version 1.0 · 30 Nov 2026

This file is the complete brief for building Railguard. Hand it to a coding agent as the first thing it reads. It has everything the agent needs: what to build, the rules to follow while building it, the order to build it in, how to prove each step works, and how to report results honestly.

## Contents

1. Mission, scope and definition of done
2. Working rules for the agent
3. Domain background
4. Architecture and data flow
5. Stack, versions and repo layout
6. Data contracts
7. Simulator
8. Features and fraud model
9. Scorer service (first line)
10. Workbench, inventory and approval (second line)
11. Monitoring, shadow mode and the challenger loop
12. Infrastructure, observability and load testing
13. Testing strategy and CI
14. Milestones, MVPs and acceptance checks
15. Measurement, honesty rules and resume handoff
16. Risks, fallbacks and open questions
17. Sources

---

## 1. Mission, scope and definition of done

Build Railguard, a portfolio project for Anirud Iyengar (University of Waterloo, Computer Science, term 1A). Railguard has two halves. The first is a real-time fraud scorer for Canadian instant payments (the bank's "first line of defence"). The second is a model validation workbench (the "second line") that must approve every model version before the scorer will load it. A monitor watches live decisions, detects drift, and drives a challenger model through validation, shadow mode and promotion. Everything runs on one laptop at $0 cost, on synthetic data.

The project exists to get Anirud interviews with Toronto bank technology teams (payments, fraud, model risk, credit risk) and with Deloitte's risk and AI practices. Every design choice below serves one of two goals:

- Use the stack those teams use: Java, Spring Boot, Kafka and Kubernetes for the runtime, and Python for modelling and validation.
- Produce honest, measured numbers he can defend in an interview.

This document is the whole brief. A coding agent that has never seen the conversation that produced it should be able to build the project from section 1 to section 17 without asking for missing context. Where a decision is left open, the document says so and says who decides.

### 1.1 In scope

1. A deterministic Python simulator that produces synthetic ISO 20022 pacs.008 credit transfers for a population of accounts, injects labelled fraud, and emits fraud labels on a realistic delay.
2. A fraud model trained in Python (scikit-learn gradient boosting), exported to ONNX, and scored inside a Java service.
3. A Java 21 Spring Boot scorer that consumes payments from Kafka, validates and dedupes them, computes streaming features with Kafka Streams, scores them, and publishes allow, hold or block decisions with reason codes.
4. A Python validation workbench: a test library, a Postgres model inventory, risk tiering, versioned validation reports and an approval workflow.
5. A registry API and an approval gate. The scorer loads only approved, hash-verified model artifacts and hot-swaps them without downtime.
6. A monitor that computes drift and calibration as labels mature, opens findings on breaches, requests a retrain, and moves a challenger through validation, shadow mode and promotion.
7. Docker Compose for local runs, a Helm chart for a local Kubernetes cluster, Prometheus and Grafana, and a load driver that measures end-to-end latency.
8. Optional milestone M10: a mortgage default (probability of default) model on Freddie Mac's public loan-level data, validated by the same workbench.
9. Documentation: README, architecture decision records, a threat model, a runbook, and a facts-only experience-points file for Anirud's resume.

### 1.2 Out of scope (do not build)

- Any connection to a real bank, a real payment network, or real customer data.
- Real money movement of any kind. Railguard decides; it never moves funds.
- A production-grade UI. A small review page for held payments is optional (section 9.9). Nothing else needs a frontend.
- Cloud deployment. Everything runs locally. Do not create cloud accounts.
- Deep learning models, LLMs in the decision path, or graph neural networks. Gradient boosting plus rules is the design.

### 1.3 Definition of done

The project is done when all of the following are true and recorded in `PROGRESS.md`:

1. On a clean machine with Docker installed, `make up` starts the full stack and `make demo` runs the scripted end-to-end story from milestone M8 without manual steps (except the clearly marked human approval step, which the demo script performs with the validator identity).
2. Every acceptance check in section 14 passes, and its evidence (command, output, date, git commit) is logged.
3. The measured numbers in section 15 exist, each with the exact command, hardware and commit that produced it.
4. `docs/experience-points.md` exists in the format given in section 15.4 and contains only facts that the logs support.
5. All CI jobs in section 13 are green on the default branch.

---

## 2. Working rules for the agent

Read this whole document before writing any code. Then follow these rules for the life of the project.

### 2.1 A working MVP at every step

This is the most important working rule.

- Every milestone in section 14 ends with a working MVP. The MVP is a runnable demo, started by one command (`make demo-mN`), that shows the new capability working end to end on top of everything built so far.
- The default branch must always run. `make up && make demo-mN` for the latest finished milestone must work from a clean clone at every commit on the default branch. If a change needs several broken steps, do it on a branch and merge only when the demo runs again.
- Build thin and end to end first, then deepen. Milestone M1 is a walking skeleton: payments flow from the simulator through Kafka into the Java scorer and out as decisions, using a single trivial rule, before any modelling exists. Each later milestone replaces a stub with the real thing while the demo keeps running.
- A stub is allowed only if it's named and logged. Write it in `PROGRESS.md` under "Stubs in place", with the milestone that removes it. The final milestone must leave that list empty.
- A milestone isn't done until its MVP demo has been run from a clean clone (`git clone` into a temp directory, `make bootstrap up demo-mN`) and the output pasted into `PROGRESS.md`.

### 2.2 How to work

1. Work the milestones in section 14 in order. Don't start a milestone until every acceptance check of the one before it passes and is logged.
2. Keep `PROGRESS.md` at the repo root. Append an entry at the end of every work session, in this shape, so a different agent can pick up cold:

```markdown
## 2026-12-03 · M2 Realistic world
- Done: account population, salary and bill behaviour, pacs.008 writer
- Commands: `make py-test` (41 passed), `rg-sim generate --config sim/configs/dev.yaml`
- Results: 60 sim-days -> 1,184,220 payments, 0 XSD failures
- MVP demo: `make demo-m2` ran from clean clone, output below
- Stubs in place: scorer still uses amount-only rule R000 (removed in M4)
- Open: mule ring fan-out is too regular, see note
- Next: fraud injectors (section 7.5)
- Commit: 3f9c2ab
```

3. Record every non-trivial design decision as an architecture decision record in `docs/adr/NNN-title.md` with four headings: Context, Decision, Alternatives considered, Consequences. Section 4.4 lists the ADRs that must exist. Add more as needed.
4. When an external fact matters (a schema version, a library API, a config key), check the official docs first. Use a documentation tool such as Context7 if your harness has one. Don't guess. Record the source in the ADR or a code comment.
5. Hand small, mechanical tasks (renames, formatting passes, boilerplate, lockfile bumps, docstring fill-ins) to a cheaper subagent if your harness supports one. Keep design, debugging and verification work yourself.

### 2.3 Decide yourself

You may decide these without asking: exact library versions within the constraints of section 5, internal module and class names, test structure, refactors, log formats, and any detail this document leaves open that doesn't change scope or a measured claim. Write the decision down (ADR or PROGRESS entry).

### 2.4 Stop and ask Anirud first

- Anything that needs an account, registration, licence acceptance or payment. Example: the Freddie Mac dataset in M10.
- Downloading any file that isn't a package from Maven Central, PyPI, npm or an official Docker image. This includes the ISO 20022 XSD in M1. Say the file name, source URL and size when you ask.
- Pushing to a remote, creating a GitHub repo, opening a pull request, or making anything public.
- Changing scope, the non-goals, or any acceptance threshold. If a threshold can't be met after a real effort, report the real number and the reason, then wait. Never lower a threshold quietly.
- Deleting data, git history or anything outside the repo.
- Adding any service that could ever cost money.

### 2.5 Git rules

- Commit in small, working steps with conventional-commit messages, for example `feat(scorer): add uetr dedupe store`.
- Never add yourself or any AI tool as an author or co-author. No `Co-Authored-By` trailers for AI tools, and no AI attribution lines in commit messages or pull request text. The commits belong to Anirud.
- Never commit secrets, `.env` files, raw generated data, model artifacts or rendered reports. Section 5.3 has the `.gitignore` and the golden-sample exceptions.
- Don't push unless Anirud asks.

### 2.6 Honesty rules (non-negotiable)

- Never report a test as passing, a number as measured, or a feature as done without having run it. Paste real output into `PROGRESS.md`.
- Never fabricate, round up or cherry-pick a metric. If a run is bad, log it. Section 15 has the full claim rules, modelled on the rules Anirud uses for his fightprob project.
- Label all data as synthetic in the README, the reports and the dashboards. No output may imply real bank data, real customers or production use.
- Every performance number must name the hardware, the load profile and the commit that produced it.

### 2.7 Code quality bar

- Python: strict mypy, ruff for lint and format, pytest. No untyped public functions. Money is always integer cents (`int`), never floats.
- Java: Spotless with google-java-format, Error Prone, JUnit 5 with AssertJ, Testcontainers for anything touching Kafka or Postgres. Money is `long` cents.
- No dead code or commented-out blocks on the default branch. A `TODO` must point to a line in `PROGRESS.md` under "Open".
- Install only from Maven Central, PyPI and official Docker images. Pin every version. No `curl | bash` installers.

---

## 3. Domain background

The agent needs six pieces of context. Each one shapes a design decision later in this document.

### 3.1 Canada's Real-Time Rail

Payments Canada launched the Real-Time Rail (RTR) on 9 November 2026. It clears and settles payments 24/7 in seconds, carries ISO 20022 data, and launched with mandatory centralized fraud services ([Wealth Professional](https://www.wealthprofessional.ca/news/industry-news/payments-canada-launches-national-payment-system-that-settles-in-seconds/393988)). RTR payments are irrevocable ([Payments Canada](https://www.payments.ca/node/181)).

What this means for the design: a fraud decision has to land before settlement. So the scorer is a streaming service with a latency budget (section 9.7), not a nightly batch job. A wrong "allow" can't be reversed, so the system has a "hold" outcome that routes a payment to human review instead of guessing.

### 3.2 ISO 20022 and pacs.008

RTR uses ISO 20022 messages. The customer credit transfer between banks is `pacs.008` (FI to FI Customer Credit Transfer). Payments Canada publishes an RTR usage guide for it ([RTR pacs.008 usage guide](https://www.paiements.ca/sites/default/files/RTR_FItoFI_CustomerCreditTransfer_pacs.008.pdf)).

Fields that matter here:

- `PmtId/UETR`: the Unique End-to-end Transaction Reference. It's a version 4 UUID (RFC 4122) that must stay the same across the payment's whole life ([BIS Nexus docs](https://docs.bis.org/nexus/messaging-and-translation/specific-message-elements)). Railguard dedupes on it.
- `PmtId/EndToEndId`, `PmtId/InstrId`, `PmtId/TxId`: other references. Store them, but don't dedupe on them.
- `IntrBkSttlmAmt` with a `Ccy` attribute: the amount, always CAD here.
- `Dbtr`, `DbtrAcct`, `DbtrAgt`, `Cdtr`, `CdtrAcct`, `CdtrAgt`: payer, payee and their banks.
- `GrpHdr/MsgId`, `GrpHdr/CreDtTm`: message ID and creation time. `RmtInf/Ustrd`: free-text remittance info.

Section 6.4 gives the exact element mapping and the schema version to use.

### 3.3 OSFI Guideline E-23 (model risk)

OSFI's revised Guideline E-23, Model Risk Management, takes effect on 1 May 2027 for federally regulated financial institutions ([OSFI backgrounder](https://www.osfi-bsif.gc.ca/index%2ephp/en/news/backgrounder-guideline-e-23-model-risk-management)). It covers all models regardless of source (in-house or third-party) or purpose, and adds expectations for AI and ML models ([Torys](https://www.torys.com/our-latest-thinking/publications/2025/10/osfi-updates-and-expands-scope-of-guideline-e-23)). It's principles-based and risk-based: the effort spent on a model is proportional to its risk.

What this means for the design: a model inventory, a risk rating per model, validation whose depth depends on that rating, independent approval before use, ongoing monitoring, and an audit trail. Railguard implements each of these (section 10). Never claim Railguard makes anyone "E-23 compliant". Say it's "modelled on E-23's expectations".

### 3.4 Three lines of defence

Banks split risk work into three lines. The first line (the business and its engineers) builds and runs models. The second line (model risk management) validates them independently and can block or retire them. The third line (internal audit) checks that the first two did their jobs. Railguard builds lines one and two and enforces the boundary between them in code. The append-only audit log (section 10.3) is what a third line would read.

### 3.5 Fraud patterns the simulator must produce

- Account takeover (ATO): a criminal controls a real customer's account and drains it to new payees, often in several quick payments, often at night.
- Money mules: accounts that receive stolen funds and forward them within minutes, often in chains or fan-outs across several accounts and banks.
- Authorized push payment (APP) scams: the real customer is tricked into paying a new payee. These look normal except for the new payee, an unusual amount and the timing.
- Structuring: many payments kept just under a threshold. This is the drift scenario in section 7.7.

### 3.6 Delayed and missing labels

A bank learns that a payment was fraud days or weeks later, from a customer report or an investigation, and some fraud is never reported. The simulator reproduces this (section 7.6). Training, evaluation and monitoring may only use labels that would have been known at the time. Otherwise the metrics leak the future, and every number in the project becomes dishonest.

---

## 4. Architecture and data flow

Railguard is seven processes and five pieces of infrastructure, split along the bank's first and second lines. The only path from a trained model to live scoring runs through the workbench's approval and a hash check in the scorer.

```text
FIRST LINE (runtime)                                   SECOND LINE (governance)

rg-sim ──payments.inbound.v1──▶ scorer (Java)          rg-train ──submit version──▶ rg-wb workbench
  │                               │   ▲                    ▲                          │ validate
  │                               │   │ loads only         │ retrain request          │ report
  │                               │   │ APPROVED + sha256  │ (Postgres queue)         │ approve (independent)
  │                 payments.decisions.v1                  │                          ▼
  │                 payments.shadow.v1                     │                  Postgres inventory
  │                               ▼   │                    │                  object store: artifacts, reports
  └──payments.labels.v1──▶ monitor (Python) ──findings─────┘                          │
       (delayed)                  │                                                   ▼
                                  └─ metrics to Postgres + Prometheus         registry-api (FastAPI)
                                                                                      │
                                              scorer ◀──models.lifecycle.v1───────────┘
```

### 4.1 Components

| Component | Language | Responsibility |
| --- | --- | --- |
| `rg-sim` | Python | Generates the synthetic world (accounts, payments, fraud, labels) into Parquet, and replays it to Kafka in event-time order at a chosen speed. |
| `scorer` | Java 21, Spring Boot | Validates and dedupes pacs.008, computes streaming features, scores with the champion model, shadow-scores with a challenger, applies rules, publishes decisions. Exposes metrics. |
| `rg-train` | Python | Builds the offline feature table from Parquet using only matured labels, trains, calibrates, exports ONNX, checks parity, and submits a new model version to the inventory. Also runs as `trainer-worker`, polling the retrain queue. |
| `rg-wb` (workbench) | Python | Runs the validation suite, renders the report, records findings, enforces risk-tier rules and validator independence, approves or rejects, and promotes to shadow or champion. |
| `registry-api` | Python, FastAPI | Read-only HTTP view of the inventory for the scorer: which version is champion or shadow, its metadata, and its artifact bytes. Publishes lifecycle events on behalf of the workbench. |
| `monitor` | Python | Consumes decisions, shadow scores and labels. Computes daily drift, calibration and alert-rate metrics, opens findings on breaches, and queues retrain requests. |
| `review-ui` (optional) | TypeScript, React | Lists held payments with reasons for a human reviewer. Build only if time allows (section 9.9). |

Infrastructure: Apache Kafka (single broker, KRaft mode), PostgreSQL, an S3-compatible object store (section 5.1), Prometheus and Grafana.

### 4.2 Time model

All business logic runs on simulated event time, never wall-clock time.

- The simulator's world starts at `2027-01-04T00:00:00Z` by default and runs for a configured number of days.
- Every event carries its event time (`GrpHdr/CreDtTm` for payments, `labelled_at` for labels). Kafka record timestamps are set to event time.
- `rg-sim replay --speed 60` sends events in event-time order at 60x real time (one simulated day every 24 minutes). `--speed max` sends as fast as possible, for load tests. `--rate N` caps payments per second.
- Kafka Streams windows use event time, through a timestamp extractor that reads the record timestamp.
- The monitor's "today" is the latest simulated day that has fully closed: the maximum event time seen, minus a 10-minute grace period, floored to the day.
- Two wall-clock values exist only for latency measurement: the `rg-sent-at` header set by the replayer at produce time, and `decided_at_wall` set by the scorer. Never use them in business logic.

### 4.3 The approval gate

The gate is the heart of the project. Implement it exactly like this:

1. `rg-train` uploads `model.onnx` and `model_meta.json` to the object store and inserts a `model_versions` row with status `SUBMITTED` and the artifact's sha256.
2. `rg-wb validate` runs the suite, stores results, renders the report, and moves the version to `VALIDATED_PASS` or `VALIDATED_FAIL`.
3. `rg-wb approve` succeeds only if the version is `VALIDATED_PASS`, every finding of severity HIGH on it is closed, and the approver identity differs from the version's developer identity. It sets `APPROVED` and writes an expiry (revalidation due date).
4. `rg-wb promote --mode shadow|champion` writes a `deployments` row and publishes a `models.lifecycle.v1` event. Champion promotion requires that the version spent at least the configured shadow period in shadow and has a shadow comparison report (section 11.4). The very first model is exempt from the shadow requirement, and that exemption is written to the audit log.
5. On that event, or on startup, the scorer asks `registry-api` for the current champion and shadow. For each one it downloads the artifact, recomputes sha256, and refuses to load on any mismatch or on any status other than `APPROVED` or `DEPLOYED`. It builds a new ONNX session, runs a smoke test on 100 golden feature vectors whose expected scores ship in `model_meta.json`, and only then swaps it in atomically.
6. Every decision records the model version that produced it, so any decision traces back to its validation report.

### 4.4 Required architecture decision records

Write these in `docs/adr/` during the milestone that makes each decision:

1. ADR-001 Monorepo with Python and Java side by side.
2. ADR-002 JSON with JSON Schema on Kafka, rather than Avro with a schema registry. Fewer moving parts; schemas are still checked in CI in both languages.
3. ADR-003 Kafka Streams inside the scorer, rather than Flink. One fewer cluster to run, and the bank Java postings name Kafka and Spring.
4. ADR-004 ONNX as the boundary between Python training and Java scoring.
5. ADR-005 scikit-learn HistGradientBoostingClassifier as the champion family, with calibration applied outside the ONNX graph.
6. ADR-006 Synthetic data only, and why.
7. ADR-007 A registry API in front of Postgres and the object store, rather than the scorer reading them directly.
8. ADR-008 Exactly-once processing plus UETR dedupe.
9. ADR-009 One feature spec, three implementations (reference, offline, online), and parity tests.
10. ADR-010 Two-hop Kafka Streams topology for creditor-side features, and the cross-partition ordering trade-off.
11. ADR-011 Postgres-backed retrain queue rather than a message broker queue.
12. ADR-012 Fail-safe behaviour when no approved model is available (rules-only mode).

---

## 5. Stack, versions and repo layout

### 5.1 Versions

Pin exact versions in lockfiles. Where this section says "latest", pick the latest stable release at the start of M0, record it in ADR-001, and don't upgrade mid-project without a reason logged in `PROGRESS.md`.

Pre-build verification checklist (do this in M0, before writing feature code, and log the results):

- [ ] Confirm the latest Spring Boot GA line that supports Java 21, and that `spring-kafka` in that line ships a Kafka client compatible with the Kafka broker version chosen.
- [ ] Confirm `skl2onnx` converts `HistGradientBoostingClassifier` for the scikit-learn version chosen, by running a 20-line conversion and parity script. The converter doesn't support categorical splits, so the model must not use `categorical_features`.
- [ ] Confirm the object store image: default MinIO's official image. Check its current licence and that the official image is still published. If not, use SeaweedFS or Garage, both of which speak the S3 API. All code talks S3 through `boto3` (Python), so the choice is swappable.
- [ ] Confirm `com.microsoft.onnxruntime:onnxruntime` (CPU) has a build for the laptop's OS and CPU architecture.
- [ ] Ask Anirud for the laptop's CPU model, core count, RAM and OS, and record them. The performance targets in section 9.7 depend on them.

| Area | Choice |
| --- | --- |
| Python | 3.12, managed with `uv` as a workspace (one `uv.lock`) |
| Python libraries | polars, numpy, scikit-learn, skl2onnx, onnx, onnxruntime, shap, pydantic v2, pydantic-settings, typer, confluent-kafka, SQLAlchemy 2, psycopg 3, alembic, fastapi, uvicorn, httpx, boto3, jinja2, weasyprint (optional, PDF only), matplotlib, lxml, jsonschema, pyyaml, prometheus-client, structlog, hdrhistogram |
| Python dev tools | pytest, pytest-cov, hypothesis, mypy (strict), ruff |
| Java | 21 LTS (Eclipse Temurin) |
| Java build | Gradle with the Kotlin DSL, the Gradle wrapper, and a version catalog (`gradle/libs.versions.toml`) |
| Java libraries | Spring Boot (latest GA supporting Java 21), spring-kafka, kafka-streams, Spring Boot Actuator, Micrometer Prometheus registry, Jackson, `com.networknt:json-schema-validator`, `com.microsoft.onnxruntime:onnxruntime` |
| Java dev tools | JUnit 5, AssertJ, Testcontainers (Kafka, PostgreSQL), Awaitility, Spotless (google-java-format), Error Prone, JaCoCo |
| Kafka | Apache Kafka 4.x, official `apache/kafka` image, single broker in KRaft mode. Kafka 4.0 is the first major release that runs entirely without ZooKeeper ([Apache Kafka](https://kafka.apache.org/blog/2025/03/18/apache-kafka-4.0.0-release-announcement/)) |
| Database | PostgreSQL 17, official image |
| Object store | MinIO by default (see checklist) |
| Observability | Prometheus and Grafana, official images |
| Kubernetes (M9) | kind, Helm 3, kubectl |
| Optional UI | Node LTS, Vite, React, TypeScript |

XML: Python uses `lxml` for building and XSD validation. Java uses the JDK's built-in `javax.xml.validation` with a cached, thread-safe `Schema` and per-thread `Validator`, plus StAX (`javax.xml.stream`) for fast parsing.

### 5.2 Repo layout

```text
railguard/
├── README.md
├── PROGRESS.md
├── Makefile
├── .env.example
├── pyproject.toml                 # uv workspace root
├── uv.lock
├── contracts/
│   ├── schemas/                   # JSON Schema (draft 2020-12) for every Kafka value
│   │   ├── payment_event.v1.schema.json
│   │   ├── decision.v1.schema.json
│   │   ├── shadow_score.v1.schema.json
│   │   ├── label.v1.schema.json
│   │   ├── dlq_record.v1.schema.json
│   │   └── lifecycle_event.v1.schema.json
│   ├── iso20022/                  # pacs.008 XSD (downloaded in M1 after asking) + README with source and licence
│   ├── features/
│   │   └── features.v1.yaml       # the single feature spec (section 8.1)
│   ├── rules/
│   │   └── rules.v1.yaml          # rule definitions (section 9.6)
│   └── samples/                   # golden valid and invalid messages for contract tests
├── py/
│   ├── rg_common/                 # schema models, feature spec loader, settings, logging, s3 helpers
│   ├── rg_sim/                    # simulator + replayer + tail tool + load collector
│   ├── rg_features/               # reference and polars feature implementations
│   ├── rg_train/                  # training, calibration, export, trainer-worker
│   ├── rg_wb/                     # workbench CLI, validation suite, reports, inventory models, migrations
│   ├── registry_api/              # FastAPI app
│   └── rg_monitor/                # monitor service
├── java/
│   ├── settings.gradle.kts
│   ├── gradle/libs.versions.toml
│   └── scorer/
│       ├── build.gradle.kts
│       └── src/{main,test}/java/com/railguard/scorer/...
├── deploy/
│   ├── compose/docker-compose.yml
│   ├── compose/kafka/create-topics.sh
│   ├── compose/prometheus/prometheus.yml
│   ├── compose/grafana/{provisioning,dashboards}/
│   └── helm/railguard/            # M9
├── bench/
│   ├── results/                   # JSON results, committed
│   └── README.md
├── docs/
│   ├── adr/
│   ├── threat-model.md
│   ├── runbook.md
│   ├── demo-script.md
│   └── experience-points.md       # written in M9
├── review-ui/                     # optional
└── .github/workflows/
```

### 5.3 `.gitignore` essentials

Ignore: `.env`, `data/`, `artifacts/`, `reports/`, `*.parquet`, `*.onnx`, `.venv/`, `build/`, `.gradle/`, `node_modules/`, `bench/tmp/`.

Exceptions that are committed: `contracts/samples/**`, `tests/golden/**` in each package (small Parquet or JSONL fixtures under 2 MB each, plus small ONNX models used only by tests), and `bench/results/*.json`.

### 5.4 Makefile targets

Every target must work from a clean clone after `make bootstrap`.

| Target | What it does |
| --- | --- |
| `bootstrap` | Installs the Python workspace with uv, runs the Gradle wrapper once, copies `.env.example` to `.env` if missing |
| `check` | ruff, mypy, Spotless check, Error Prone build |
| `py-test`, `java-test`, `test` | Unit and integration tests |
| `up`, `down`, `reset` | Start, stop, and wipe the compose stack (volumes included for `reset`) |
| `sim`, `replay`, `tail` | Generate a world, replay it, pretty-print decisions |
| `train`, `validate`, `approve`, `promote` | Wrap the `rg-train` and `rg-wb` commands with defaults |
| `load` | Runs the load profile in section 12.4 and writes `bench/results/` |
| `e2e`, `e2e-kill` | The end-to-end and chaos tests in section 13.1 |
| `demo-m1` … `demo-m10`, `demo` | Milestone MVP demos. `demo` is the final full story |
| `k8s-up`, `k8s-demo`, `k8s-down` | M9 |

---

## 6. Data contracts

### 6.1 Kafka topics

Create topics with `deploy/compose/kafka/create-topics.sh` at stack start. Partition counts are defaults. Make them configurable through `.env`.

| Topic | Key | Value | Partitions | Retention | Producer | Consumers |
| --- | --- | --- | --- | --- | --- | --- |
| `payments.inbound.v1` | debtor account ID | raw pacs.008 XML (UTF-8) | 6 | 7 days | rg-sim replay | scorer |
| `payments.dlq.v1` | debtor account ID or `unknown` | `dlq_record.v1` JSON | 1 | 7 days | scorer | monitor, humans |
| `payments.decisions.v1` | UETR | `decision.v1` JSON | 6 | 7 days | scorer | monitor, load collector, tail, review-ui |
| `payments.shadow.v1` | UETR | `shadow_score.v1` JSON | 6 | 7 days | scorer | monitor |
| `payments.labels.v1` | UETR | `label.v1` JSON | 3 | 30 days | rg-sim replay | monitor |
| `models.lifecycle.v1` | model name | `lifecycle_event.v1` JSON | 1 | compacted | registry-api | scorer |

Kafka Streams creates its own internal repartition and changelog topics. Name the application ID `railguard-scorer` so they're easy to spot.

Headers on `payments.inbound.v1`: `rg-sent-at` (wall-clock epoch milliseconds at produce time) and `rg-run-id` (simulator run ID). The scorer copies both headers onto the matching decision and shadow records.

### 6.2 Value schemas

Each schema lives in `contracts/schemas/` as JSON Schema draft 2020-12 with `additionalProperties: false`. Python has Pydantic models and Java has records for each one. Contract tests validate the golden samples against the schema in both languages, and round-trip them through both models.

`payment_event.v1` is the normalized form of a pacs.008 transaction. It's used inside the scorer, in Parquet, and in test fixtures:

```json
{
  "uetr": "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f",
  "msg_id": "RGSIM-20270104-000001",
  "end_to_end_id": "E2E-000001",
  "instr_id": "INSTR-000001",
  "tx_id": "TX-000001",
  "created_at": "2027-01-04T08:15:02.120Z",
  "amount_cents": 125000,
  "currency": "CAD",
  "debtor_account": "CA-905-000000012345",
  "debtor_agent": "905",
  "debtor_name": "SIM PERSON 12345",
  "creditor_account": "CA-911-000000067890",
  "creditor_agent": "911",
  "creditor_name": "SIM MERCHANT 67890",
  "remittance_text": "INVOICE 4471"
}
```

`decision.v1`:

```json
{
  "uetr": "8a1f7c3e-5b2d-4c9a-9e1f-0d2b3c4a5e6f",
  "event_time": "2027-01-04T08:15:02.120Z",
  "decision": "HOLD",
  "score": 0.0731,
  "model_name": "fraud_gbm",
  "model_version": 3,
  "rules_fired": ["R001"],
  "reasons": ["NEW_PAYEE_HIGH_AMOUNT", "AMOUNT_VS_HISTORY", "NIGHT_TIME"],
  "features": [0.0, 3.0, 1.0],
  "feature_spec_version": "v1",
  "debtor_account": "CA-905-000000012345",
  "creditor_account": "CA-911-000000067890",
  "amount_cents": 125000,
  "decided_at_wall": 1798963000123,
  "mode": "MODEL"
}
```

Field notes: `decision` is `ALLOW`, `HOLD` or `BLOCK`. `score` is the calibrated fraud probability, or `null` in rules-only mode. `model_version` is `null` in rules-only mode. `features` is the full vector in spec order (the monitor needs it for drift). `mode` is `MODEL` or `RULES_ONLY`.

`shadow_score.v1`: `uetr`, `event_time`, `model_name`, `model_version`, `score`, `would_decide`, `champion_version`, `champion_decision`.

`label.v1`: `uetr`, `is_fraud` (always `true`, since the simulator only emits labels for reported fraud), `fraud_type` (`ATO`, `MULE`, `APP_SCAM`, `STRUCTURING`), `labelled_at` (event time), `source` (`CUSTOMER_REPORT` or `INVESTIGATION`).

`dlq_record.v1`: `received_at_wall`, `error_code` (`XSD_INVALID`, `PARSE_ERROR`, `UNSUPPORTED_CURRENCY`, `MISSING_UETR`, `BAD_UETR_FORMAT`), `error_detail` (first 500 characters), `raw` (the original message, truncated to 64 KB), `kafka_partition`, `kafka_offset`.

`lifecycle_event.v1`: `event_id`, `model_name`, `model_version`, `action` (`PROMOTED_SHADOW`, `PROMOTED_CHAMPION`, `RETIRED`, `SHADOW_ENDED`), `artifact_sha256`, `at_wall`, `actor`.

### 6.3 Identifiers and fictional institutions

- Account IDs: `CA-<institution>-<12 digits>`, for example `CA-905-000000012345`.
- Institutions: use only the fictional numbers 901 to 915, named `SIM BANK 901` and so on. Never use real Canadian institution numbers or real bank names.
- UETR: a random version 4 UUID from the simulator's seeded RNG (deterministic per seed).
- Names: `SIM PERSON n` and `SIM MERCHANT n`. No realistic personal names.

### 6.4 pacs.008 mapping

Schema version: use `pacs.008.001.08` (namespace `urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08`) unless the RTR usage guide in section 3.2 names a different version for RTR, in which case use that and record it in an ADR. Download the XSD from the ISO 20022 message catalogue at iso20022.org after asking (rule 2.4). Store it in `contracts/iso20022/` with a README giving the source URL, download date and licence note.

Each simulated message holds exactly one transaction (`NbOfTxs = 1`).

| pacs.008 element (relative to `Document/FIToFICstmrCdtTrf`) | `payment_event` field | Notes |
| --- | --- | --- |
| `GrpHdr/MsgId` | `msg_id` | |
| `GrpHdr/CreDtTm` | `created_at` | ISO 8601 with milliseconds, UTC |
| `GrpHdr/NbOfTxs` | (none) | always `1` |
| `GrpHdr/SttlmInf/SttlmMtd` | (none) | always `CLRG` |
| `CdtTrfTxInf/PmtId/InstrId` | `instr_id` | |
| `CdtTrfTxInf/PmtId/EndToEndId` | `end_to_end_id` | |
| `CdtTrfTxInf/PmtId/TxId` | `tx_id` | |
| `CdtTrfTxInf/PmtId/UETR` | `uetr` | required; lowercase UUID v4; DLQ if missing or malformed |
| `CdtTrfTxInf/IntrBkSttlmAmt` (+ `@Ccy`) | `amount_cents`, `currency` | decimal with 2 places converted to integer cents with no float arithmetic; DLQ if `Ccy` isn't `CAD` |
| `CdtTrfTxInf/ChrgBr` | (none) | always `SLEV` |
| `CdtTrfTxInf/Dbtr/Nm` | `debtor_name` | |
| `CdtTrfTxInf/DbtrAcct/Id/Othr/Id` | `debtor_account` | |
| `CdtTrfTxInf/DbtrAgt/FinInstnId/ClrSysMmbId/MmbId` | `debtor_agent` | |
| `CdtTrfTxInf/CdtrAgt/FinInstnId/ClrSysMmbId/MmbId` | `creditor_agent` | |
| `CdtTrfTxInf/Cdtr/Nm` | `creditor_name` | |
| `CdtTrfTxInf/CdtrAcct/Id/Othr/Id` | `creditor_account` | |
| `CdtTrfTxInf/RmtInf/Ustrd` | `remittance_text` | optional; max 140 characters |

If the chosen XSD version requires elements not listed here (for example `InstgAgt` and `InstdAgt`), fill them with the debtor and creditor agents and log the choice in the ADR.

Golden samples: commit at least 5 valid messages and 10 invalid ones (one per error code, plus wrong namespace, truncated XML, negative amount, amount with 3 decimals, and a duplicate UETR pair) in `contracts/samples/pacs008/`.

---

## 7. Simulator

`rg-sim` creates a synthetic world that's realistic enough for the fraud model to have something real to learn and for the drift demo to be convincing. It must be deterministic: the same config and seed produce byte-identical outputs.

### 7.1 Commands

```text
rg-sim generate --config sim/configs/dev.yaml --out data/runs/<run_id>
rg-sim report   --run data/runs/<run_id>              # HTML data report
rg-sim replay   --run data/runs/<run_id> --speed 60 [--from-day 85] [--to-day 120] [--rate 1000]
rg-sim tail     --topic payments.decisions.v1         # pretty printer
```

### 7.2 Config

Two configs ship: `dev.yaml` (fast, for tests and quick demos) and `full.yaml` (the world used for every reported metric).

```yaml
seed: 20270104
start: "2027-01-04T00:00:00Z"
days: 120                      # dev.yaml: 30
accounts:
  retail: 90000                # dev.yaml: 9000
  business: 10000              # dev.yaml: 1000
  institutions: [901, 902, 903, 904, 905, 906, 907, 908, 909, 910, 911, 912, 913, 914, 915]
  new_accounts_per_day: 40     # accounts opened during the run (mules often recruit these)
behaviour:
  timezone_for_diurnal: "America/Toronto"
  retail_payments_per_day_mean: 1.4
  business_payments_per_day_mean: 6.0
  new_payee_rate_per_month: 1.5
fraud:
  ato_monthly_prob: 0.0005
  app_scam_monthly_prob: 0.0004
  mule_rings: 60
  mule_ring_size: [3, 15]
  report_prob: {ATO: 0.9, APP_SCAM: 0.7, MULE: 0.5, STRUCTURING: 0.5}
  report_delay_days_median: {ATO: 3, APP_SCAM: 10, MULE: 20, STRUCTURING: 12}
  report_delay_days_max: 60
drift:
  enabled: true
  start_day: 100
  scenario: structuring
test_faults:                   # only in test configs
  duplicate_rate: 0.0
  malformed_rate: 0.0
```

### 7.3 Accounts and behaviour

- Each account has an institution, an open date (before the start for the initial population, during the run for new accounts), a type (retail or business), and per-account behaviour parameters drawn once from seeded distributions.
- Retail accounts receive salary (biweekly or monthly, from a business account), pay recurring bills to business accounts (rent, utilities, phone, on fixed days with small jitter), make person-to-person transfers to a small friend set (chosen with a power-law so a few friends get most payments), and make occasional one-off payments.
- Business accounts pay payroll on schedule, pay suppliers (other business accounts), and receive customer payments.
- Amounts are lognormal with per-account location and scale, per payment type. Salary and bills are near-constant per account.
- Timing follows a diurnal curve by local hour (low from midnight to 6 am, peaks at lunch and early evening) and a weekly curve. The rail runs 24/7, so night payments exist but are rare.
- Each account has a known-payee set that grows at `new_payee_rate_per_month`.
- Track an approximate balance per account (start balance plus inflows minus outflows, floored at zero). ATO drains use it.

### 7.4 Outputs

Write to `data/runs/<run_id>/`:

- `accounts.parquet`: account attributes, including ground-truth flags (`is_mule`, `mule_ring_id`, `compromised_at`).
- `payments.parquet`: every payment as `payment_event` fields plus ground-truth columns `gt_is_fraud`, `gt_fraud_type`, `gt_scenario_id`, sorted by `(created_at, uetr)`.
- `labels.parquet`: the label events that will be emitted (only reported fraud).
- `manifest.json`: run ID, config hash, seed, library versions, git commit, row counts, fraud counts by type, and a sha256 of every output file.

Ground-truth columns are for the data report and for the honesty appendix in evaluation reports. Training, validation and monitoring must never read them. Enforce that with a test that fails if any module outside `rg_sim` and the report appendix references a column starting with `gt_`.

### 7.5 Fraud injectors

Each injector is a separate, unit-tested module with its own config block and a docstring describing the real-world pattern it imitates.

- ATO: each month, each account is compromised with probability `ato_monthly_prob`. Within 2 to 48 hours of compromise, the attacker sends 1 to 6 payments to 1 to 3 mule accounts the victim has never paid, totalling 50% to 95% of the victim's balance. They're more likely at night, minutes apart, and the remittance text switches to short generic strings.
- Mule rings: `mule_rings` rings of 3 to 15 accounts. About half are recently opened accounts and half are existing ones. When a ring receives fraud proceeds, each hop forwards 80% to 98% of what it got within 5 to 90 minutes, splitting into 1 to 3 onward payments, until funds reach a cash-out account at another institution. Every hop payment is labelled `MULE` in ground truth.
- APP scams: each month, each retail account is scammed with probability `app_scam_monthly_prob`. The victim sends 1 to 3 payments to a new payee (a mule account), at 3 to 20 times their median payment, with round amounts more likely, at normal daytime hours, with remittance text drawn from a small template list ("INVESTMENT", "INVOICE PAYMENT", "SAFE ACCOUNT TRANSFER"). The proceeds then flow through a mule ring.
- Test faults (test configs only): duplicates re-send an existing payment with the same UETR, and malformed messages break the XML in one of the ways covered by the golden invalid samples.

### 7.6 Labels

For each fraud payment, draw "reported" with probability `report_prob[type]`. If reported, draw a delay from a lognormal with the configured median, capped at `report_delay_days_max`, and emit a `label.v1` at `created_at + delay`. ATO and APP labels come from `CUSTOMER_REPORT`. Mule and structuring labels come from `INVESTIGATION`. Unreported fraud never gets a label, which is realistic label noise. The evaluation report must state the unreported rate from ground truth.

Definition used everywhere: at as-of time `T`, a payment is matured if `T - created_at >= maturity_days` (default 30). A matured payment with a label known by `T` is fraud. A matured payment without one is treated as legitimate. Immature payments are excluded from training and from label-based metrics.

### 7.7 Drift scenario

When `drift.enabled` and `sim_day >= drift.start_day`, the mule rings switch to structuring. Inbound proceeds are forwarded as many payments of 90% to 99% of the hold-rule amount threshold (rule R001 in section 9.6), with more hops, through a newly recruited batch of accounts at an institution that had little mule activity before. This should shift several feature distributions (amount ratio, counts per hour, fan-in) and lower the champion's recall. That's what the monitor has to catch in M8.

### 7.8 Replay

- Merge payments and labels into one event-time-ordered stream (ties broken by UETR), and produce payments as pacs.008 XML to `payments.inbound.v1` and labels to `payments.labels.v1`.
- Pace by `--speed` (simulated seconds per real second) and cap by `--rate` (payments per second). Set the record timestamp to event time and add the two headers in section 6.1.
- Use an idempotent producer with `acks=all`. Report produced counts at the end, plus any errors.
- Generate the XML with lxml from a template. Validate 1% of messages against the XSD during generation (all of them in tests), and fail the run on any invalid message that wasn't an injected fault.
- Target: `generate` for `full.yaml` finishes in under 10 minutes on the dev laptop. Measure it and log the real time.

### 7.9 Data report

`rg-sim report` renders one HTML page: volumes by day and hour, the amount distribution by payment type, fraud counts and rates by type, the label delay distribution, the reported versus unreported split, mule ring sizes, and drift before and after the start day. Charts use matplotlib. The page title says "Synthetic data".

---

## 8. Features and fraud model

### 8.1 The feature spec

`contracts/features/features.v1.yaml` is the single source of truth. Each feature has: `name`, `index` (its position in the model input vector), `dtype` (always float64 in computation, cast to float32 for ONNX), `entity` (debtor, creditor, pair or payment), `window`, `definition` (one exact sentence), `missing_value` (the sentinel used when undefined), and `expected_direction` (`up`, `down` or `none`, used by validation test ROB-002).

Recorded deviation (16 Dec 2026, ADR-014, approved by Anirud): `features.v2.yaml` is v1 with `dbt_age_days` and `cdt_age_days` capped at 14 days instead of 365. Each model scores on the spec version its `model_meta.json` names; v1 stays as specified here.

Shared rules for every windowed feature:

- Windows look back over event time and exclude the current payment. "Last 1 hour" means `created_at - 3600 s <= t < created_at`, compared on the `(event_time, uetr)` order.
- Ties: events with equal timestamps are ordered by UETR string. Both implementations must follow this.
- Account "first seen" is the earliest event time at which the account appeared as debtor or creditor in the stream since the run started. This is a deliberate proxy for account age: pacs.008 doesn't carry open dates, and a bank's real account-age field is out of scope.
- Amount features use `log1p(amount_cents / 100)`.
- Local hour uses America/Toronto with daylight saving handled by the tz database (Java `ZoneId`, Python `zoneinfo`).

The v1 feature set (index order):

| # | Name | Entity | Definition |
| --- | --- | --- | --- |
| 0 | `amount_log` | payment | log1p of the amount in dollars |
| 1 | `is_round_amount` | payment | 1 if the amount is a multiple of $100, else 0 |
| 2 | `hour_local` | payment | local hour 0 to 23 |
| 3 | `is_night` | payment | 1 if the local hour is 0 to 5 |
| 4 | `cross_institution` | payment | 1 if debtor and creditor agents differ |
| 5 | `remit_keyword` | payment | 1 if the remittance text contains any word on the fixed list in the spec |
| 6 | `dbt_out_count_1h` | debtor | outgoing payments in the last hour |
| 7 | `dbt_out_count_24h` | debtor | outgoing payments in the last 24 hours |
| 8 | `dbt_out_sum_log_24h` | debtor | log1p of outgoing dollars in the last 24 hours |
| 9 | `dbt_amount_ratio_median` | debtor | amount divided by the median of the debtor's last 50 outgoing amounts; `-1` if fewer than 3 |
| 10 | `dbt_new_payee` | pair | 1 if the debtor hasn't paid this creditor in the last 90 days |
| 11 | `dbt_new_payees_24h` | debtor | distinct new payees paid in the last 24 hours |
| 12 | `dbt_distinct_payees_24h` | debtor | distinct payees paid in the last 24 hours |
| 13 | `dbt_secs_since_last_out` | debtor | seconds since the debtor's previous outgoing payment, capped at 30 days; `-1` if none |
| 14 | `dbt_age_days` | debtor | days since the debtor was first seen, capped at 365 |
| 15 | `dbt_in_sum_log_1h` | debtor | log1p of dollars received by the debtor in the last hour |
| 16 | `dbt_secs_since_last_in` | debtor | seconds since the debtor last received money, capped at 30 days; `-1` if never |
| 17 | `dbt_in_out_ratio_24h` | debtor | dollars in over the last 24 hours divided by (dollars out over the last 24 hours + this amount), capped at 10 |
| 18 | `cdt_in_count_1h` | creditor | payments received by the creditor in the last hour |
| 19 | `cdt_in_count_24h` | creditor | payments received by the creditor in the last 24 hours |
| 20 | `cdt_distinct_senders_24h` | creditor | distinct senders to the creditor in the last 24 hours |
| 21 | `cdt_age_days` | creditor | days since the creditor was first seen, capped at 365 |
| 22 | `cdt_out_count_1h` | creditor | payments sent by the creditor in the last hour |
| 23 | `pair_count_90d` | pair | payments from this debtor to this creditor in the last 90 days |
| 24 | `pair_secs_since_last` | pair | seconds since the previous payment on this pair, capped at 90 days; `-1` if none |

Adding or changing a feature means a new spec version (`features.v2.yaml`), a new feature spec version in model metadata, and new parity fixtures. Never edit v1 after M4.

### 8.2 Three implementations

1. Reference (`rg_features.reference`): a plain, readable Python loop over payments in `(created_at, uetr)` order, with per-account state in dictionaries and deques. It's slow and it's the source of truth.
2. Offline (`rg_features.offline`): a fast polars implementation for building training tables over millions of rows.
3. Online: the Kafka Streams topology in the scorer (section 9.3).

### 8.3 Parity tests

- Offline versus reference: on a 50,000-payment slice of the dev world, every feature of every row must match exactly for integer features and within 1e-9 relative error for float features. Run in CI.
- Online versus reference: `rg_features export-fixture` writes the slice's input events (JSONL) and expected features (JSONL). A Java integration test replays the events through the topology with Kafka Streams' `TopologyTestDriver` (one partition), and every feature must match with the same tolerances. Run in CI.
- Multi-partition online run: replay the same slice through the real stack with 6 partitions, capture `features` from the decisions, and compare. Two-hop repartitioning can reorder a creditor's inflow event against the same account's later outgoing payment when they travel through different partitions (section 9.3). Report the mismatch rate as a measured number. Target below 0.1% of payments, and if it's higher, report it and stop for a decision (rule 2.4). This trade-off goes in ADR-010.

### 8.4 Training data and splits

`rg-train build-dataset --run <run_id> --as-of-day 85` builds the table with the offline features, plus labels known as of day 85, keeping only payments matured as of day 85 (created on or before day 55).

Time-based splits for model v1, all inside matured days 1 to 55:

| Split | Sim days | Purpose |
| --- | --- | --- |
| Train | 1 to 41 | fit |
| Validation | 42 to 48 | hyperparameter choice, early stopping, calibration, thresholds |
| Test (out-of-time) | 49 to 55 | the reported numbers, touched once per model version |
| Unlabelled gap | 56 to 84 | not used (labels not mature); this is realistic |
| Live | 85 to 120 | replayed through the scorer for monitoring; drift starts on day 100 |

Days 1 to 14 can be used to warm up state for features but not as training rows, since 24-hour and 90-day windows are incomplete early on. Exclude rows from days 1 to 14 from training and say so in the report.

### 8.5 Model

- Champion family: `sklearn.ensemble.HistGradientBoostingClassifier`, numeric features only, no `categorical_features`.
- Class imbalance: the fraud rate will be well under 1%. Use `class_weight="balanced"` or explicit sample weights. Choose on validation PR-AUC.
- Hyperparameter search: 30 random-search trials over `learning_rate`, `max_leaf_nodes`, `min_samples_leaf`, `l2_regularization` and `max_iter` (with early stopping on the validation split). Seeded. Log every trial to `artifacts/<version>/search.json`.
- Calibration: fit isotonic regression on validation (raw model probability to observed frequency). Store it as a piecewise-linear table (thresholds and values) in `model_meta.json`. Apply it in Python and Java with the same interpolation code path, and parity-test it. Keep calibration out of the ONNX graph (ADR-005).
- Baselines, trained and evaluated on the same splits: rules-only (the rule set in section 9.6, applied to reference features) and logistic regression on standardized features.

### 8.6 Thresholds and decision policy

- `t_hold`: the calibrated score at which 0.5% of validation payments would be held.
- `t_block`: the lowest score at which validation precision is at least 0.9, capped so blocks are at most 0.1% of payments. If no threshold reaches 0.9 precision, the model never blocks on its own and only rules can block. Log which case applies.
- Final decision: the most severe of the model's outcome and any rule's outcome (`BLOCK` beats `HOLD` beats `ALLOW`).

### 8.7 Evaluation protocol

Report on the out-of-time test split, for the champion and both baselines:

- PR-AUC (average precision), ROC-AUC, log-loss and Brier score.
- At `t_hold`: recall, precision, and value detection rate (fraud dollars held or blocked over total fraud dollars).
- Calibration: a 10-bin reliability table and plot, plus calibration slope and intercept (logistic regression of the label on the logit of the score).
- 95% confidence intervals from a day-block bootstrap (resample whole days with replacement, 1,000 resamples, seeded), because payments within a day are correlated.
- An honesty appendix using ground truth (`gt_` columns): the share of fraud that was never reported, and recall measured against ground truth. Label it clearly as information that a real bank wouldn't have.

Write the evaluation to `artifacts/<version>/eval.json` and an HTML report. The workbench reads `eval.json` and recomputes the key numbers itself instead of trusting it (section 10.5).

### 8.8 Export and metadata

- Convert with `skl2onnx.convert_sklearn`, input `FloatTensorType([None, 25])`, zipmap off, and a pinned target opset recorded in metadata.
- ONNX parity: onnxruntime probabilities against `predict_proba` on the whole test split. Max absolute difference at most 1e-5.
- Golden vectors: 100 feature vectors from the test split (the 50 highest-scoring plus 50 random), with expected raw and calibrated scores, stored in `model_meta.json` for the scorer's smoke test.
- `model_meta.json` fields: `model_name`, `version`, `feature_spec_version`, `feature_names` (in order), `train_days`, `valid_days`, `test_days`, `label_as_of_day`, `maturity_days`, `hyperparameters`, `calibration` (thresholds, values), `t_hold`, `t_block`, `reason_reference` (section 9.5), `onnx_opset`, `library_versions`, `onnx_sha256`, `dataset_sha256`, `git_commit`, `developer`, `created_at_wall`, `golden_vectors`.
- `rg-train submit` uploads `model.onnx`, `model_meta.json`, `eval.json` and the evaluation HTML to `s3://railguard/models/<name>/<version>/`, and inserts the `model_versions` row (section 10.3).

---

## 9. Scorer service (first line)

### 9.1 Package layout

```text
com.railguard.scorer
├── ScorerApplication.java
├── config/          # typed @ConfigurationProperties, topic names, thresholds
├── ingest/          # XsdValidator, Pacs008Parser (StAX), PaymentEvent record, DlqRecord
├── dedupe/          # UetrDedupeProcessor + store
├── features/        # FeatureSpec loader, state classes, DebtorFeatureProcessor, CreditorFeatureProcessor, FeatureVector
├── model/           # ModelHolder, LoadedModel, OnnxScorer, Calibration, ReasonCodes, GoldenSmokeTest
├── rules/           # RuleEngine, Rule, rules.v1.yaml loader
├── decision/        # DecisionPolicy, Decision record, ShadowScore record
├── registry/        # RegistryClient (HTTP), LifecycleListener (Kafka consumer), ArtifactVerifier
├── topology/        # ScorerTopology builder
├── metrics/         # Micrometer meters and stage timers
└── cli/             # `parity` and `bench` command-line modes (no web server)
```

### 9.2 Processing guarantees

- Kafka Streams with `processing.guarantee=exactly_once_v2`.
- `num.stream.threads` from config (default 3). With 6 input partitions, at most 6 tasks run.
- Default deserialization error handler: send to the DLQ, never crash the stream.
- State stores are persistent (RocksDB) with changelogs, so a restart rebuilds state.

### 9.3 Topology

```text
payments.inbound.v1 (key: debtor)
  │
  ├─ validate XSD + parse to PaymentEvent ── on error ──▶ payments.dlq.v1
  │
  ├─ dedupe on UETR (store: uetr-seen, 7-day retention) ── duplicate ──▶ drop + metric
  │
  ├─ HOP 1: repartition by creditor account
  │     CreditorFeatureProcessor (store: account-state, keyed by account)
  │       reads the creditor's state → features 18–22
  │       records an inflow on the creditor's state
  │       emits the event + creditor features, rekeyed by debtor
  │       also emits an "inflow activity" record keyed by the creditor account
  │
  ├─ HOP 2: repartition by debtor account (merges payments and inflow activity records)
  │     DebtorFeatureProcessor (store: debtor-state, keyed by account)
  │       inflow activity record → update that account's inflow history, emit nothing
  │       payment → read debtor state → features 6–17 and 23–24 → update debtor and pair state
  │
  ├─ payment features 0–5 (stateless)
  │
  ├─ score: champion (ONNX) → calibrate → thresholds → rules → DecisionPolicy → reasons
  ├─ shadow: if a challenger is loaded, score the same vector → payments.shadow.v1
  └─ payments.decisions.v1
```

Notes:

- Pair state (features 10, 23, 24) lives in the debtor store, keyed by `debtor|creditor` with 90-day retention.
- Inflow features for the debtor (15 to 17) need the account's inflows, which hop 1 learns about under the creditor key. Hop 1 forwards them as activity records to hop 2 so that both inflows and outflows for an account live in one store. The cost is the ordering trade-off measured in section 8.3. Document it in ADR-010.
- State must be bounded. Keep only the events each window needs (ring buffers with time eviction), the last 50 outgoing amounts, and payee maps with 90-day eviction done by a punctuator every simulated hour. Measure the store size per account in M4 and log it.

### 9.4 Model holder and hot swap

- `ModelHolder` keeps an `AtomicReference<LoadedModel>` for the champion and another for the shadow.
- `LoadedModel` holds the ONNX Runtime `OrtSession` (reused across calls; `run` is thread-safe), the calibration table, the thresholds, the reason reference data and the version metadata.
- On swap: build and smoke-test the new model fully, swap the reference, and close the old session after a 30-second drain delay so in-flight calls finish.
- Startup: fetch the champion from `registry-api`. With no approved champion (or the registry unreachable after 5 retries with backoff), run in `RULES_ONLY` mode, mark decisions `mode: RULES_ONLY`, set the `railguard_rules_only` gauge to 1, and keep retrying every 30 seconds. Under rules-only mode, rule R005 holds every payment of $3,000 or more. That's the fail-safe in ADR-012. `scorer.require-model=true` makes the service refuse to start instead (for the Kubernetes readiness demo).
- Until M6, a temporary `scorer.model.source=file` setting loads a local file. It must be listed under "Stubs in place" and removed in M6.

### 9.5 Reason codes

Exact SHAP values aren't available from an ONNX tree ensemble inside the service, so the scorer uses a documented approximation (changed 21 Dec 2026, ADR-017; until then a feature gave its code when its value was past its 1st or 99th percentile):

1. At training time, `rg-train` stores in `reason_reference` each feature's 1st, 50th and 99th percentile on legitimate training payments (sentinel values left out), and its global importance (mean absolute SHAP on validation).
2. When the model holds or blocks a payment, the scorer scores it again once per feature, with that one value set to the feature's median. A feature's contribution is how much the raw score drops.
3. The 3 features with the largest positive contributions give their codes, largest first, without repeats. `contracts/features/reason-codes.v1.yaml` says which code is true of which values. A feature with nothing true to say gives none, and the next feature doesn't take its place.
4. Rules that fired add their own codes first, and the list stops at 3. When only rules held the payment, the model gives no codes, because its score wasn't the reason.

The workbench measures how often these codes agree with the codes of exact SHAP's top 3 features on held test payments (test EXPL-002). That agreement rate goes in the report and is never overstated: the report also gives the overlap of the two lists, and what one constant code would score.

The reason codes, and what each one claims when the model gives it. "Typical" means the median over legitimate training payments, so for a payee it's the payee of a typical payment. A few busy payees receive most payments, and by this measure an ordinary person's account is quiet.

| Code | What it claims |
| --- | --- |
| `AMOUNT_HIGH` | $1,000 or more, and more than a typical payment |
| `AMOUNT_LOW` | Less than a typical payment |
| `AMOUNT_VS_HISTORY` | At least twice the payer's usual amount |
| `NEW_PAYEE` | The payer hasn't paid this payee in the last 90 days |
| `MANY_NEW_PAYEES` | The payer paid at least two new payees in the last 24 hours |
| `BURST_OUTGOING` | The payer made more payments, or paid more payees, in the last 24 hours than typical, or made another payment in the last hour |
| `FAST_FORWARDING` | Money may be passing through: the payer received some in the last 24 hours, or the payee sent some in the last hour |
| `PAYEE_FAN_IN` | The payee receives more payments, or from more people, than typical |
| `QUIET_PAYEE` | The payee receives fewer payments, or from fewer people, than typical |
| `YOUNG_ACCOUNT`, `YOUNG_PAYEE` | The payer's, or the payee's, account first appeared at most 14 days ago |
| `NIGHT_TIME`, `ROUND_AMOUNT`, `REMITTANCE_KEYWORD` | What the feature of that name says (§8.1) |

A code from a rule claims what the rule says instead (§9.6). `NEW_PAYEE_HIGH_AMOUNT` comes only from a rule.

### 9.6 Rules

`contracts/rules/rules.v1.yaml`, evaluated on the same feature vector in both Python (baselines) and Java (live):

| ID | Condition | Outcome | Code |
| --- | --- | --- | --- |
| R000 | amount ≥ $10,000 | HOLD | `AMOUNT_HIGH` (M1 skeleton rule only; retired in M4) |
| R001 | `dbt_new_payee = 1` and amount ≥ $5,000 | HOLD | `NEW_PAYEE_HIGH_AMOUNT` |
| R002 | `dbt_new_payees_24h ≥ 4` | HOLD | `MANY_NEW_PAYEES` |
| R003 | `dbt_age_days < 2` and amount ≥ $1,000 | HOLD | `YOUNG_ACCOUNT` |
| R004 | `dbt_in_sum_log_1h > 0` and `dbt_secs_since_last_in < 1800` and `dbt_new_payee = 1` and amount ≥ 80% of the last hour's inflow | HOLD | `FAST_FORWARDING` |
| R005 | rules-only mode and amount ≥ $3,000 | HOLD | `FAIL_SAFE_REVIEW` |

The structuring drift (section 7.7) keeps payments just under the R001 amount, which is the point of the scenario.

### 9.7 Latency and throughput targets

These are targets to measure against, not claims. Record the real numbers whatever they are.

- In-service scoring step (feature vector to decision, excluding Kafka): p99 at most 5 ms.
- End to end (`rg-sent-at` to `decided_at_wall`): p99 at most 100 ms at a sustained 1,000 payments per second for 10 minutes, on the dev laptop, 6 partitions, 3 stream threads.
- Zero lost payments, and zero duplicate decisions, under that load.

Stage timers (Micrometer `Timer` with percentile histograms): `parse`, `dedupe`, `hop1`, `hop2`, `score`, `rules`, `emit`.

### 9.8 Command-line modes

The same jar runs without the web server for tooling:

- `java -jar scorer.jar parity --model model.onnx --meta model_meta.json --fixture fixture.jsonl` scores every vector and writes results for the workbench's PAR-002 test.
- `java -jar scorer.jar bench --model ... --vectors 100000` measures in-process scoring latency (for OPS-001).

### 9.9 Optional review UI

Only if every required milestone is done: a Vite, React and TypeScript page that consumes held decisions through a small endpoint on `registry-api` (`GET /review/held?limit=100`, fed by the monitor's `decision_log` table) and shows the payment, score, reasons and model version. No write actions.

---

## 10. Workbench, inventory and approval (second line)

### 10.1 Identities and independence

- Every CLI action takes an identity from `RG_IDENTITY` (or `--as`). Two identities are configured: `RG_DEVELOPER_IDENTITY=anirud.dev` and `RG_VALIDATOR_IDENTITY=anirud.validator`.
- `rg-train` stamps the developer identity on each version. `rg-wb approve` refuses if the approver equals the version's developer.
- The README must say plainly that one person plays both roles in this project, and that the point is the mechanism: the code enforces the separation a bank would require.

### 10.2 CLI

```text
rg-wb model register --name fraud_gbm --purpose "..." --materiality HIGH --complexity HIGH
rg-wb version list|show <name> [<version>]
rg-wb validate <name> <version>            # runs the suite, writes the report
rg-wb report open <name> <version>
rg-wb finding list|open|close ...
rg-wb approve <name> <version> --conditions "..." --as anirud.validator
rg-wb reject  <name> <version> --reason "..."
rg-wb promote <name> <version> --mode shadow|champion
rg-wb retire  <name> <version>
rg-wb compare-shadow <name> <challenger> --days 3   # section 11.4
rg-wb due                                   # versions whose revalidation is due
rg-wb audit tail
```

### 10.3 Inventory schema

Postgres, migrations with Alembic, owned by `rg_wb`.

| Table | Key columns |
| --- | --- |
| `models` | `id`, `name` (unique), `purpose`, `owner`, `materiality` (HIGH/MEDIUM/LOW), `complexity` (HIGH/MEDIUM/LOW), `risk_tier` (1 to 3), `created_at` |
| `model_versions` | `id`, `model_id`, `version` (int, unique per model), `status`, `artifact_uri`, `artifact_sha256`, `meta` (jsonb), `feature_spec_version`, `developer`, `git_commit`, `dataset_sha256`, `created_at` |
| `validation_runs` | `id`, `version_id`, `validator`, `suite_version`, `started_at`, `finished_at`, `result` (PASS/FAIL), `report_uri`, `report_sha256`, `summary` (jsonb) |
| `test_results` | `id`, `run_id`, `test_id`, `status` (PASS/WARN/FAIL/NA), `value`, `threshold`, `details` (jsonb) |
| `findings` | `id`, `model_id`, `version_id` (nullable), `source` (VALIDATION/MONITORING), `severity` (HIGH/MEDIUM/LOW), `title`, `detail`, `status` (OPEN/CLOSED), `opened_at`, `closed_at`, `closed_by`, `resolution` |
| `approvals` | `id`, `version_id`, `approver`, `decision` (APPROVE/REJECT), `conditions`, `decided_at`, `revalidate_by_sim_day` |
| `deployments` | `id`, `version_id`, `mode` (CHAMPION/SHADOW), `started_at`, `ended_at`, `promoted_by` |
| `monitoring_runs` | `id`, `version_id`, `sim_day`, `mode`, `metrics` (jsonb), `breaches` (jsonb), `created_at` |
| `retrain_requests` | `id`, `model_id`, `reason_finding_id`, `requested_at`, `status` (QUEUED/WAITING_FOR_LABELS/RUNNING/DONE/FAILED), `attempts`, `locked_by`, `locked_at`, `result_version_id` |
| `decision_log` | written by the monitor; partitioned by sim day; one row per decision (section 11.1) |
| `audit_log` | `id`, `at`, `actor`, `action`, `entity`, `entity_id`, `payload` (jsonb) |

`audit_log` is append-only. A trigger rejects UPDATE and DELETE, and a test proves it. Every state change in the inventory writes an audit row in the same transaction.

### 10.4 Version status machine

```text
SUBMITTED → IN_VALIDATION → VALIDATED_PASS → APPROVED → DEPLOYED (shadow or champion) → RETIRED
                         ↘ VALIDATED_FAIL → (new version needed)
                         ↘ REJECTED (no run can finish)
             APPROVED → REJECTED is not allowed; use RETIRED
```

A run that stops on an error (changed files, a missing dataset, data the loader refuses) leaves the version `IN_VALIDATION` and writes a `validation.error` audit row. The version can be validated again, or a validator can reject it (added 21 Dec 2026; until then it stayed `IN_VALIDATION` for good).

Every transition goes through one function that checks the allowed-transition table, writes the audit row, and raises on anything else. Unit-test every allowed and every forbidden transition.

### 10.5 Risk tiers

Tier comes from materiality and complexity:

| Materiality ↓ / Complexity → | HIGH | MEDIUM | LOW |
| --- | --- | --- | --- |
| HIGH | Tier 1 | Tier 1 | Tier 2 |
| MEDIUM | Tier 1 | Tier 2 | Tier 3 |
| LOW | Tier 2 | Tier 3 | Tier 3 |

The fraud model is materiality HIGH (it can hold and block payments automatically) and complexity HIGH, so Tier 1. The optional credit model in M10 is advisory with no live use, so materiality MEDIUM, complexity MEDIUM, Tier 2.

| Requirement | Tier 1 | Tier 2 | Tier 3 |
| --- | --- | --- | --- |
| Test suite | full | all except ROB and OPS | DATA, PERF-001, CAL-001, PAR-001 |
| Baseline comparison | required | required | optional |
| Independent approval | required | required | required |
| Shadow before champion | 3 sim-days minimum | 1 sim-day | none |
| Revalidation | every 90 sim-days | every 180 | every 365 |
| Monitoring | daily | weekly | monthly |

The workbench doesn't trust `eval.json`. It reloads the dataset by hash, recomputes the test-split predictions from the ONNX artifact, and recomputes every metric. A mismatch beyond 1e-6 with the developer's numbers is itself a HIGH finding.

### 10.6 Test catalogue

Each test is a function registered under an ID, with tier applicability, a threshold, and a status rule. Thresholds live in `rg_wb/suite/thresholds.yaml` and are versioned with the suite.

| ID | Test | Pass rule (Tier 1) |
| --- | --- | --- |
| DATA-001 | Feature null and sentinel rates within the ranges declared in the spec | FAIL if any feature is out of range |
| DATA-002 | Label maturity: no training row created after the as-of day minus the maturity period | FAIL on any leak |
| DATA-003 | Train, validation and test windows don't overlap and are in time order | FAIL otherwise |
| DATA-004 | No duplicate UETRs in the dataset | FAIL on any |
| DATA-005 | No `gt_` column reachable from the training code path (static check plus dataset column check) | FAIL on any |
| PERF-001 | Test PR-AUC with day-block bootstrap 95% CI | lower CI bound above the rules-only point estimate |
| PERF-002 | Recall and value detection rate at `t_hold` | recall at least the rules-only recall at the same hold rate |
| PERF-003 | Champion against logistic regression baseline | champion's PR-AUC CI not entirely below the baseline's point estimate |
| PERF-004 | Weekly recall across the test window | WARN if any week falls below half the mean |
| CAL-001 | Calibration slope and intercept | slope in [0.8, 1.2] and abs(intercept) ≤ 0.5 on the logit scale |
| CAL-002 | Brier score against baseline | WARN if worse than the logistic baseline |
| STAB-001 | Score PSI, train against test | PASS < 0.10, WARN 0.10 to 0.25, FAIL > 0.25 |
| STAB-002 | Per-feature CSI, train against test | WARN on any > 0.25 |
| ROB-001 | Sensitivity: perturb each feature by ±10% (or flip binaries), measure the share of HOLD decisions that change | WARN if any single feature flips more than 5% |
| ROB-002 | Direction check: partial dependence direction matches `expected_direction` | WARN on any mismatch |
| EXPL-001 | Global SHAP importance computed and charted | NA never; always produced |
| EXPL-002 | Reason-code agreement with SHAP top-3 on held test payments | WARN below 60% |
| PAR-001 | ONNX against scikit-learn, max absolute difference | FAIL above 1e-5 |
| PAR-002 | Java scorer against Python on the golden fixture (via `scorer.jar parity`) | FAIL above 1e-5 |
| OPS-001 | In-process scoring latency p99 (via `scorer.jar bench`) | WARN above 2 ms |
| FAIR-001 | Fairness | NA, with the written reason: the synthetic data has no protected attributes. A real deployment would need this test |
| DOC-001 | Model card completeness (every `model_meta.json` field present and non-empty) | FAIL on any missing |

Result: the run is FAIL if any test is FAIL. Every FAIL opens a HIGH finding automatically. Every WARN opens a MEDIUM finding, which a validator may close with a written resolution.

### 10.7 Validation report

Jinja2 templates render HTML always, and PDF through WeasyPrint when it's installed. Store both in the object store and their sha256 in `validation_runs`.

Sections, in order:

1. Cover: model, version, tier, overall result, validator, wall date and sim as-of day, and a banner reading "Synthetic data. Portfolio project. Not a real bank model."
2. Summary: result, key metrics with CIs, open findings count, recommendation.
3. Model description: purpose, features, training windows, hyperparameters, thresholds.
4. Data: volumes, fraud rate as observed, maturity rules, exclusions.
5. Test results: the full catalogue table with values, thresholds and status.
6. Charts: PR curves (champion and baselines), reliability diagram, score distributions train against test, CSI by feature, weekly recall, SHAP importance.
7. Findings and their status.
8. Limitations: synthetic data, label noise and unreported fraud, the account-age proxy, the reason-code approximation and its measured agreement, and the partition-ordering mismatch rate.
9. Conditions of approval, if any.
10. Sign-off block: validator identity, decision, date.
11. Appendix: config, hashes (artifact, dataset, report), library versions, and the ground-truth honesty numbers clearly labelled.

---

## 11. Monitoring, shadow mode and the challenger loop

### 11.1 Monitor service

- Consumes `payments.decisions.v1`, `payments.shadow.v1` and `payments.labels.v1` as a consumer group `railguard-monitor`.
- Writes every decision to `decision_log` (batched `COPY`, partition by sim day), every shadow score to `shadow_log`, and every label to `label_log`.
- Exposes Prometheus metrics: decisions by outcome, by mode and by model version; labels received; lag; the latest drift values per model.
- At each sim-day close (section 4.2), runs the daily job for the champion and the shadow, and writes `monitoring_runs`.

### 11.2 Daily metrics and breach rules (Tier 1)

| Metric | Computed on | Breach |
| --- | --- | --- |
| Score PSI against the model's validation-split score distribution (10 quantile bins fixed at validation) | the closed day | > 0.25: HIGH finding; 0.10 to 0.25: watch only |
| Feature CSI per feature | the closed day | any > 0.25: MEDIUM finding naming the features |
| Hold rate | the closed day | outside 0.25% to 1.0% for 2 days in a row: MEDIUM |
| Early recall: share of labels received so far (for payments 7 or more days old) whose payment was held or blocked | the 7-day window ending 7 days before the closed day | drop of more than 30% relative to the test-split recall: HIGH |
| Matured recall and precision at `t_hold` | payments matured by the closed day | reported, not alerting (it lags by 30 days) |
| DLQ and duplicate counts | the closed day | DLQ above 0.5% of volume: MEDIUM |

Findings are de-duplicated: one open finding per model, metric and feature at a time, updated with new evidence each day.

### 11.3 Retrain queue

Any open HIGH monitoring finding creates a `retrain_requests` row. `trainer-worker` (`rg-train worker`) polls the table with `SELECT ... FOR UPDATE SKIP LOCKED`, the same pattern Anirud used with Postgres as the source of truth in DiffLens (ADR-011).

- A request waits in `WAITING_FOR_LABELS` until at least `min_new_positive_labels` (default 50) fraud labels exist for payments created after the drift's first breach day, or until `max_wait_days` (default 10 sim-days) pass. Detect fast, retrain when labels allow. Log which condition released it.
- The worker trains a challenger with the section 8.4 procedure, shifted so the as-of day is the current sim day, and recency-weighted so the newest 14 matured days count double. It submits the new version as `SUBMITTED` with a link to the finding.
- Failed runs retry 3 times with backoff and then go to `FAILED` with the error.

### 11.4 Shadow and promotion

1. The validator validates and approves the challenger, then promotes it to shadow.
2. The scorer loads it as the shadow model. Shadow scores go to `payments.shadow.v1` and never affect decisions.
3. After at least 3 sim-days, `rg-wb compare-shadow` writes a comparison report: agreement rate between champion and challenger, the hold rate each would produce, early recall each would reach on labels received so far, score PSI between them, and the payments where they disagree most.
4. `rg-wb promote --mode champion` requires that report, a passing challenger validation, and no open HIGH findings against the challenger. The old champion's deployment ends, it moves to `RETIRED`, and the original monitoring finding closes with a link to the promotion.

### 11.5 The drift demo

`docs/demo-script.md` and `make demo` tell this story on the `full.yaml` world, replaying days 85 to 120 at high speed:

1. Days 85 to 99: champion v1 runs; the monitor reports stable metrics.
2. Day 100: structuring starts.
3. The first PSI or CSI breach opens a finding (log the sim day).
4. The retrain request waits for labels, then the worker trains v2 (log the release condition and sim day).
5. The demo script validates v2, approves it as the validator identity, and promotes it to shadow.
6. After 3 sim-days, the shadow comparison runs, and v2 is promoted to champion with a hot swap and no gap in decisions.
7. The script prints a timeline and the before-and-after numbers: early recall as observed, and the ground-truth recall in the honesty appendix.

Measured outputs: sim-days from drift start to first finding, to v2 submitted, and to v2 champion. Also recall on the structuring pattern before and after the swap.

---

## 12. Infrastructure, observability and load testing

### 12.1 Docker Compose

Services: `kafka`, `kafka-init` (creates topics, then exits), `postgres`, `objectstore`, `objectstore-init` (creates the `railguard` bucket), `migrate` (runs Alembic, then exits), `registry-api`, `scorer`, `monitor`, `trainer-worker`, `prometheus`, `grafana`. Each long-running service has a healthcheck, and dependants wait on `service_healthy`.

- Memory limits fit a 16 GB laptop: Kafka 1.5 GB, scorer 1.5 GB, Postgres 1 GB, the rest 512 MB or less. If the laptop has less RAM, scale down partitions and the world size, and log it.
- Ports: Grafana 3000, Prometheus 9090, registry-api 8081, scorer actuator 8080, object store console as the image defines. Bind to `127.0.0.1` only.
- All credentials come from `.env` (copied from `.env.example`, which holds obvious local-only defaults).

### 12.2 Metrics and dashboards

The scorer exposes `/actuator/prometheus`. The Python services expose `/metrics`. Grafana dashboards are provisioned from JSON committed in `deploy/compose/grafana/dashboards/`:

- "Railguard runtime": input rate, decision rate by outcome, end-to-end latency p50, p95 and p99 (from the load collector's pushed histogram, or the scorer's stage timers), stage timers, DLQ rate, duplicates dropped, model version in use, rules-only gauge, consumer lag.
- "Railguard model health": score PSI and top feature CSIs over sim days, hold rate, early recall, open findings by severity, the current champion and shadow versions.

Each dashboard has a text panel reading "Synthetic data".

### 12.3 Logs

Structured JSON logs everywhere (structlog in Python, Logback JSON encoder in Java) with `uetr` and `model_version` on every payment-related line. Never log full XML at INFO.

### 12.4 Load testing

- Driver: `rg-sim replay --speed max --rate <N> --duration 10m` on a pre-generated world.
- Collector: `rg-load collect` consumes decisions, computes end-to-end latency per decision from the echoed `rg-sent-at` header and `decided_at_wall`, and records an HDR histogram. It also counts decisions per UETR to detect duplicates and compares against the produced count to detect losses.
- Profiles: steady 500/s and 1,000/s for 10 minutes each, then a step test that adds 250/s every 2 minutes until p99 passes 250 ms or errors appear, to find the knee.
- Hardware capture: `rg-load hwinfo` records CPU model, core count, RAM, OS, Docker CPU and memory allowance, and Java and Python versions.
- Output: `bench/results/<date>-<commit>-<profile>.json` plus a markdown summary table in `bench/README.md`. Run each profile 3 times and report the median run with the spread.
- The laptop must be plugged in and otherwise idle. Note any thermal throttling seen.

### 12.5 Kubernetes (M9)

- A kind cluster with one control plane and one worker, created by `make k8s-up`.
- Helm chart `deploy/helm/railguard` with templates for scorer (Deployment, 2 replicas, readiness probe true only when Kafka Streams is RUNNING and a model or rules-only mode is active), registry-api, monitor, trainer-worker, and minimal StatefulSets for Kafka (KRaft, single node), Postgres and the object store. Don't use Bitnami charts (their free catalog changed in 2025). Don't use operators unless the minimal StatefulSets prove unworkable, and record any change in an ADR.
- Images built locally and loaded with `kind load docker-image`.
- Demo: `make k8s-demo` replays a slice, triggers a rolling update of the scorer (new image tag), and shows zero lost or duplicate decisions during the rollout, measured by the collector.

### 12.6 Threat model (`docs/threat-model.md`)

Cover at least: a tampered model artifact (sha256 check), an unapproved model reaching the scorer (status check and gate), replayed or duplicated payments (UETR dedupe and exactly-once), malformed or hostile XML (XSD validation, size limits, XXE disabled in both parsers), poisoned labels (labels only from the trusted simulator topic, and the workbench's own recomputation), secrets in the repo (env files, ignore rules, a secret scan in CI), and self-approval (identity check plus the audit log). For each: the threat, the control, the test that proves the control, and the residual risk.

---

## 13. Testing strategy and CI

### 13.1 Test layers

| Layer | Python | Java |
| --- | --- | --- |
| Unit | pytest; hypothesis for window logic, maturity rules, calibration interpolation and the status machine | JUnit 5 and AssertJ for parser, dedupe, each feature, rules, decision policy, calibration, reasons |
| Contract | every golden sample against every JSON Schema; pacs.008 valid and invalid samples against the XSD | same samples, same schemas, same XSD |
| Parity | reference vs offline features; ONNX vs scikit-learn | reference fixture vs topology (`TopologyTestDriver`); Java ONNX + calibration vs Python |
| Integration | Postgres (Testcontainers via `testcontainers-python`) for inventory, audit trigger and retrain queue locking | Testcontainers Kafka for the full topology with exactly-once on |
| End to end | `make e2e`: compose up, dev world 3 sim-days at max speed with 1% duplicates and 0.1% malformed, assert decisions equal unique valid payments, duplicates add no decisions, DLQ count equals malformed count, the gate refuses a tampered artifact and an unapproved version | |
| Chaos | `make e2e-kill`: kill the scorer container mid-replay, restart it, assert no lost or duplicate decisions | |
| Determinism | two `generate` runs with the same seed produce identical file hashes | |

Coverage targets: 85% lines for `rg_sim`, `rg_features`, `rg_train` and `rg_wb`; 80% for the scorer (JaCoCo). Never game coverage with assertion-free tests. Log the actual numbers.

### 13.2 CI (GitHub Actions)

Only once Anirud has created the repo and asked for CI (rule 2.4).

- `python.yml` on every push: ruff, mypy, pytest with coverage.
- `java.yml` on every push: Gradle build, Spotless check, Error Prone, unit and Testcontainers tests, JaCoCo.
- `contracts.yml` on every push: schemas, samples, parity fixtures.
- `e2e.yml` manual and nightly: the compose end-to-end test. Private repos have a limited number of free Actions minutes, so keep this one out of the per-push path and cache dependencies.
- A secret scan (for example gitleaks) on every push.

---

## 14. Milestones, MVPs and acceptance checks

Every milestone ends with a working MVP demo run from a clean clone (rule 2.1). Size estimates assume part-time work and add up to about 10 weeks for M0 to M9.

### M0 Bootstrap (2 to 3 days)

- Tasks: repo layout, uv workspace, Gradle wrapper, Makefile, `.env.example`, compose with infrastructure only plus a stub Spring Boot scorer and stub FastAPI registry-api that each report healthy, `PROGRESS.md`, ADR-001, the pre-build verification checklist (section 5.1).
- MVP demo (`make demo-m0`): `make up` brings every container to healthy, then the script prints each service's health URL and status and opens Grafana with an empty "Railguard runtime" dashboard.
- Acceptance: `make check test` passes on the empty packages; the checklist results are logged; the laptop specs are recorded.

### M1 Walking skeleton (about 1 week)

- Tasks: a minimal simulator (normal retail payments only, no fraud, `dev.yaml` with 2 sim-days), the pacs.008 writer with XSD validation (after asking to download the XSD), replay; scorer ingest with XSD validation, StAX parsing, DLQ, UETR dedupe, rule R000 only, decisions topic; `rg-sim tail`; JSON schemas and golden samples for `payment_event`, `decision`, `dlq_record`; ADR-002, ADR-008.
- MVP demo (`make demo-m1`): generates 2 sim-days, replays at speed 600, and `tail` shows decisions streaming in the terminal. Then the script re-sends 100 payments (no new decisions appear) and sends 10 malformed ones (10 DLQ records appear).
- Acceptance: the end-to-end count assertions in section 13.1 pass on this slice; contract tests pass in both languages.

### M2 Realistic world (about 1 week)

- Tasks: full behaviours (section 7.3), all fraud injectors, labels and delays, drift config, determinism, `manifest.json`, data report; `rg_features.reference`; rules-only baseline evaluation in Python on matured labels; the `gt_` isolation test; ADR-006.
- MVP demo (`make demo-m2`): generates the dev world, opens the data report, prints the rules-only baseline metrics on matured labels, and replays a slice through the live pipeline, which still runs R000. R000 stays listed under "Stubs in place".
- Acceptance: determinism test passes; the data report shows fraud rates within 20% of the configured rates; `full.yaml` generation time is measured and logged.

### M3 Model v1, offline (about 1 week)

- Tasks: polars features with reference parity; dataset builder with maturity rules and splits; training with search, calibration and thresholds; baselines; evaluation with bootstrap CIs and the honesty appendix; ONNX export and Python parity; golden vectors; `model_meta.json`; ADR-004, ADR-005, ADR-009.
- MVP demo (`make demo-m3`): `rg-train run --run <full world> --as-of-day 85` produces the artifacts and opens the evaluation report comparing the model with rules-only and logistic regression.
- Acceptance: offline-reference parity passes; PAR-001 passes; DATA-002 and DATA-003 logic is unit-tested; the evaluation numbers are logged in `PROGRESS.md` exactly as produced.

### M4 Online features and live model scoring (about 1.5 weeks)

- Tasks: the two-hop topology; the online-reference parity test with `TopologyTestDriver`; the multi-partition mismatch measurement; ONNX scoring in Java with calibration, thresholds, rules R001 to R004, the decision policy and reason codes; shadow plumbing (unused until M8); `scorer.jar parity` and `bench` modes; the temporary file-based model source (logged as a stub); retire R000; ADR-010.
- MVP demo (`make demo-m4`): the scorer loads model v1 from a local file; the replay shows live decisions with scores, reasons and model version in `tail`; the script prints the decision mix.
- Acceptance: single-partition parity is exact; the multi-partition mismatch rate is measured and logged; Java ONNX parity at most 1e-5; state size per account is measured and logged.

### M5 Workbench (about 1.5 weeks)

- Tasks: inventory schema and migrations, the audit trigger, the status machine, identities, the full test catalogue, independent recomputation, findings, the report (HTML, plus PDF if WeasyPrint works), approve, reject, tier rules.
- MVP demo (`make demo-m5`): registers `fraud_gbm`, submits v1, validates it, opens the report, tries to approve as the developer identity (refused, with the message shown), approves as the validator identity, and prints the audit log.
- Acceptance: every status-machine transition is tested; the audit trigger test passes; a deliberately leaky dataset (a fixture with one immature row) fails DATA-002; the report renders with every section.

### M6 Approval gate and registry (about 1 week)

- Tasks: registry-api endpoints (`GET /models/{name}/champion`, `GET /models/{name}/shadow`, `GET /models/{name}/versions/{v}/meta`, `GET /models/{name}/versions/{v}/artifact`, `GET /healthz`); lifecycle events; scorer registry client, artifact verifier, smoke test and hot swap; rules-only fail-safe with R005; remove the file model source; ADR-007, ADR-012.
- MVP demo (`make demo-m6`): live replay running on v1; the script promotes a retrained v1b (same data, different seed) to champion with a 1-sim-day shadow, the scorer swaps with no gap in decisions, then the script corrupts one byte of a copied artifact and registers it, and the scorer refuses it (log line and metric shown); finally it stops registry-api and shows rules-only mode taking over.
- Acceptance: "Stubs in place" is empty; the gate tests in section 13.1 pass; no decision gap appears during the swap (collector proof).

### M7 Observability and load (about 1 week)

- Tasks: all metrics, both dashboards, the load collector, the hardware capture, the three load profiles, the kill test, `bench/README.md`.
- MVP demo (`make demo-m7`): a 2-minute 1,000/s run with Grafana open, followed by the printed latency summary and the zero-loss and zero-duplicate result.
- Acceptance: results files exist for every profile with hardware info; the kill test passes; the latency targets in section 9.7 are either met or the real numbers are logged and Anirud has been told.

### M8 Monitoring and the challenger loop (about 1.5 weeks)

- Tasks: monitor service and logs tables, daily metrics, breach rules, finding de-duplication, the retrain queue and worker, shadow comparison, champion promotion rules, the drift demo script, ADR-011.
- MVP demo (`make demo`, the final story): section 11.5 end to end on the full world.
- Acceptance: the drift demo runs unattended from a clean clone; every measured output in section 11.5 is logged; the promoted challenger passes a full validation.

### M9 Kubernetes and final polish (about 1 week)

- Tasks: Helm chart, kind scripts, rolling-update demo; README (what it is, a synthetic-data notice, architecture, how to run, results with links to bench files, limitations); runbook (start, stop, reset, common failures); threat model; `docs/experience-points.md`.
- MVP demo (`make k8s-demo`): section 12.5.
- Acceptance: the definition of done in section 1.3 holds.

### M10 Optional: credit default model (about 2 weeks)

- Ask first: Anirud must register for and download the Freddie Mac Single-Family Loan-Level Dataset himself (it requires registration) and confirm the licence allows this use. Don't download it on his behalf.
- Tasks: loader for the origination and performance files; a 12-month 90-plus-days-delinquent default flag; origination features only; out-of-time split by origination year; a logistic scorecard with weight-of-evidence binning as champion and gradient boosting as challenger; register as Tier 2; run the same suite (with tier rules applied); report. Batch only, no live scoring.
- MVP demo (`make demo-m10`): the inventory lists two models with different tiers, and the credit model's validation report opens.
- Acceptance: the report renders with every section, and the tier rules visibly change which tests ran.

Time-limited fallback order, if Anirud needs a resume line fast: M0, M2, M3 and M5 can run first as a Python-only track that ends in a validated, approved model with a report. Do this only if Anirud asks. The default order above keeps the walking skeleton first.

---

## 15. Measurement, honesty rules and resume handoff

### 15.1 Numbers to measure and log

| Metric | Source | Logged in |
| --- | --- | --- |
| World size (accounts, payments, fraud by type, reported share) | `manifest.json` | PROGRESS, README |
| Generation time for `full.yaml` | `rg-sim generate` timing | PROGRESS |
| Champion PR-AUC, recall and value detection at `t_hold`, with 95% CIs, against both baselines | `eval.json` plus workbench recomputation | report, README |
| Calibration slope and intercept | workbench | report |
| Offline and online feature parity results; multi-partition mismatch rate | parity tests | PROGRESS, README |
| ONNX parity max difference (Python and Java) | PAR-001, PAR-002 | report |
| Reason-code agreement with SHAP | EXPL-002 | report |
| Sustained throughput; end-to-end p50, p95, p99; in-service p99 | load profiles | `bench/results`, README |
| Lost and duplicate decisions under load and under the kill test | collector | `bench/results`, README |
| Drift demo timeline (sim-days to finding, to v2, to swap) and recall before and after | demo script | PROGRESS, README |
| Test counts and coverage per package | CI | PROGRESS |
| Lines of code per language and commit count (at the end) | `cloc` and `git rev-list --count` | experience points |

### 15.2 Claim rules

These rules bind whoever writes about Railguard later, including resume writers:

- Never claim real bank data, real customers, production use, or deployment at any company.
- Never claim Railguard is "E-23 compliant" or certified. Say "modelled on OSFI E-23's expectations".
- Every detection number must say it was measured on synthetic data, and it must be the out-of-time test number (or the monitor's number for live sim-days), never a training or validation number.
- Every latency or throughput number must say it was measured on one laptop and name the profile. Never extrapolate to "production scale".
- Parity claims must be exact: "single-partition feature parity is exact; the 6-partition mismatch rate was X%".
- Never say "real-time fraud prevention" without "simulated".
- If a target in this spec was missed, the real number is what gets reported.

### 15.3 What to tell Anirud at the end

A short summary in `PROGRESS.md`: what was built, every number in 15.1 with its source file, every target missed and by how much, every stub or shortcut that remains (should be none), and the list of ADRs.

### 15.4 Experience-points file format

Write `docs/experience-points.md` in exactly this format, which mirrors the format Anirud uses for his other projects. Fill it only with facts the logs support. Leave out any line whose number doesn't exist yet. Never write a placeholder.

```markdown
Railguard: experience points
Resume facts for the Railguard fraud scorer and model validation workbench, from the experience bank (<version>, <date>). Use only what is written here.

Project
Railguard: real-time payment fraud scorer and model validation workbench (<Mon YYYY> – <Mon YYYY or present>, solo project)

Experience points
* <one line: what it is, first line plus second line, synthetic ISO 20022 instant payments>
* Source at <URL> (<public or private> as of <date>); first commit <date>; <N> commits and about <N> lines of Java and <N> lines of Python as of <date>
* Stack: <exact list>; <test counts> tests; runs on one laptop at $0 cost
* Scorer: <throughput> payments/s sustained for 10 min with p99 end-to-end latency of <N> ms on <hardware>; zero lost or duplicate decisions under load and after a forced restart
* Model: on out-of-time synthetic test data, <metric> of <value> (95% interval <a> to <b>) against <baseline value> for the rules-only baseline
* Workbench: <N> automated validation tests across data, performance, calibration, stability, robustness, explainability and parity; independent-approval gate; append-only audit log
* Drift loop: detected an injected structuring pattern <N> sim-days after it began and promoted a retrained challenger through validation and shadow mode <N> sim-days later; recall on the pattern went from <a> to <b>

Rules for whoever writes the resume
* Never claim: real bank data, production use, E-23 compliance, or fraud caught in the real world. All data is synthetic.
* Latency numbers are from one laptop under the stated load profile.
* <any project-specific caveats, for example the partition mismatch rate, missed targets>
* Don't link the repository while it is private.
```

---

## 16. Risks, fallbacks and open questions

### 16.1 Risks and fallbacks

| Risk | Fallback |
| --- | --- |
| The two-hop topology is too complex or the mismatch rate is too high | Keep debtor features in the main path. Compute creditor features from a GlobalKTable that hop 1 updates, accept eventual consistency, measure the mismatch, and record it in ADR-010. Ask Anirud before switching |
| skl2onnx can't convert the chosen model or opset | LightGBM with `onnxmltools`; rerun all parity tests; update ADR-005 |
| The laptop runs out of memory | Fewer partitions, fewer stream threads, the `dev.yaml` world for load tests; log the change |
| WeasyPrint system dependencies fail | HTML reports only; note it in PROGRESS |
| The MinIO image or licence is a problem | SeaweedFS or Garage behind the same S3 code |
| The XSD download is blocked or the licence is unclear | Stop and ask Anirud (rule 2.4) |
| Spring Boot or Kafka client versions don't line up | Pin the Kafka client the Spring Boot line manages; record it in ADR-001 |
| Time overrun | Cut in this order: review UI, M10, Kubernetes (M9 Helm part only), PDF reports. Never cut the gate, the parity tests or the honesty rules |

### 16.2 Open questions for Anirud

Ask these in M0 and record the answers in `PROGRESS.md`:

1. The laptop's CPU model, core count, RAM and OS.
2. The GitHub repo name and visibility, and whether CI should be set up now.
3. Whether to do M10 (the credit model).
4. Whether the identity names in section 10.1 are fine.
5. Whether to stay on Java 21 or move to a newer LTS if one is supported by the chosen Spring Boot line.

---

## 17. Sources

- [Wealth Professional: Payments Canada launches the Real-Time Rail](https://www.wealthprofessional.ca/news/industry-news/payments-canada-launches-national-payment-system-that-settles-in-seconds/393988)
- [Payments Canada: Real-Time Rail payment system](https://www.payments.ca/node/181)
- [Payments Canada: RTR FI to FI Customer Credit Transfer (pacs.008) usage guide](https://www.paiements.ca/sites/default/files/RTR_FItoFI_CustomerCreditTransfer_pacs.008.pdf)
- [BIS Nexus: specific message elements, including the UETR](https://docs.bis.org/nexus/messaging-and-translation/specific-message-elements)
- [OSFI: backgrounder on Guideline E-23](https://www.osfi-bsif.gc.ca/index%2ephp/en/news/backgrounder-guideline-e-23-model-risk-management)
- [Torys: OSFI updates and expands the scope of Guideline E-23](https://www.torys.com/our-latest-thinking/publications/2025/10/osfi-updates-and-expands-scope-of-guideline-e-23)
- [Apache Kafka 4.0.0 release announcement](https://kafka.apache.org/blog/2025/03/18/apache-kafka-4.0.0-release-announcement/)
- [skl2onnx: supported scikit-learn models](https://onnx.ai/sklearn-onnx/supported.html)
- [Scotiabank junior software engineer posting (Spring Boot, Kafka, Docker, Kubernetes)](https://employmenthero.com/en-ca/jobs/position/careerbeacon-demo-junior-software-engineer-ene7b/)
- [CIBC software developer co-op posting (Java, Spring Boot, Python)](https://www.tealhq.com/job/software-application-developer-co-op_7ea1a2bcb67bdb7887e7d355eb6956791238f)
- ISO 20022 message catalogue: iso20022.org (download the pacs.008 XSD there in M1, after asking)
- Freddie Mac Single-Family Loan-Level Dataset: freddiemac.com, research datasets (M10 only; Anirud registers and downloads)
