# Railguard M4 (online features and live model scoring) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Java scorer computes the 25 features live in a two-hop Kafka Streams topology, equal to the Python reference on one partition and measured on six. It then scores each payment with model v1 through onnxruntime, the calibration table, the thresholds, rules R001 to R004 and the decision policy, with reason codes. `make demo-m4` shows live model decisions.

**Architecture:**
- **Hop 1, keyed by creditor:** the creditor features (18 to 22).
- **Hop 2, keyed by debtor:** the debtor and pair features (6 to 17, 23, 24). Hop 2 also scores.
- **Activity records:** each hop forwards small records so that each account's inflows and outflows meet in one store (D1).
- **State:** sliding-window totals per account, kept exact when payments arrive in order (D2).
- **The model** is loaded from a local `artifacts/v<N>/` folder. This is a stub until M6's registry.
- **Shadow scoring** is wired but unused until M8.

**Tech Stack:** Java 21, Kafka Streams 4.4.0 (Processor API, RocksDB stores, `TopologyTestDriver`), onnxruntime 1.32.0 for Java (Maven Central), Spring Boot 4.2.0, JUnit 5 and AssertJ. On the Python side: rg_features, rg_train and typer.

**Spec:** `RAILGUARD_SPEC.md`:
- §8.3 (parity tests)
- §8.6 (decision policy)
- §9.1 to §9.8 (the scorer)
- §6.1 and §6.2 (`payments.shadow.v1`, `shadow_score.v1`)
- §10.6 (DATA-001, PAR-002, OPS-001)
- §14 M4, §15.1 and §16.1

Read it with the roadmap (`docs/superpowers/plans/2026-11-30-railguard.md`): its M4 section, gaps G1 and G4, and Review Focus item 2.

**PROGRESS Open item 8 (reason codes for flags and capped features) is settled: Anirud chose option B on 2 Dec 2026.** The options were:
- **A. Keep spec §9.5 as written.** A feature is unusual when it is strictly above p99 (direction up) or strictly below p01 (direction down). Under this rule NEW_PAYEE and NIGHT_TIME can never fire. Neither can FAST_FORWARDING from the capped in/out ratio. No contract change.
- **B. Chosen:** "at or beyond the percentile, and on the far side of the median":
  - Direction up: `value >= p99 and value > p50`.
  - Direction down: `value <= p01 and value < p50`.
  - A sentinel value is never unusual.
  - Flags at their maximum fire. Flags that are rare in legitimate payments (p99 = 0) fire only when set. Continuous features change only at exact ties.
  - The cost: `reason_reference` gains `p50`, the M3 model is retrained in Task 2, and spec §9.5's wording changes to match.

## Global Constraints

Everything in the roadmap's and M1 to M3's Global Constraints still applies.

- **Branch and merge.** Work on `m4-online-scoring`. Merge locally with `git merge --no-ff`, push only when Anirud asks, and add no AI attribution.
- **Feature spec v1 freezes at the end of M4.** After the merge, any change means `features.v2.yaml`. M4 may add the DATA-001 ranges and nothing else to it.
- **Parity tolerances are the M3 ones.** The 15 count, flag and hour features match exactly. The other 10 match within 1e-9 relative (1e-12 absolute). Single-partition parity must be exact by that standard. The 6-partition mismatch rate is measured, and if it's 0.1% or more of payments, stop and ask (§8.3).
- **Java ONNX parity is at most 1e-5** on raw scores (PAR-002).
- **The ground-truth ban holds.** Java never sees a `gt_` column. The fixture exporter reads only `INPUT_COLUMNS`.
- **State is bounded.** Values stay far below Kafka's 1 MB record limit for the busiest account: one full-world creditor receives 35,258 payments in a day. Measure the state size per account and log it.
- **Latency targets are reported, never lowered** (§9.7, G4). M4 measures. M7 owns the load test.
- **Earlier milestones keep working.** `make demo-m2`, `make demo-m3` and `make e2e` must still pass. With no model folder configured, the scorer runs in RULES_ONLY mode exactly as before (R005 and the `railguard_rules_only` gauge).
- **Stubs.** The file model source goes under PROGRESS "Stubs in place" (removed in M6). R000 is removed.
- **No committed models.** `*.onnx` stays out of git. The Java tests' model is built at test time: a Gradle task runs `uv run python scripts/make-test-model.py`, so the Java CI job installs uv.
- **Coverage.** The scorer's line coverage is at least 80% (JaCoCo, §13.1). Log it.

## Decisions taken in this plan

ADR-010 records D1 to D3. PROGRESS records the rest.

**D1. Topology (§9.3).** The spec's diagram leaves one gap. Hop 1 is keyed by creditor, but `cdt_out_count_1h` and `cdt_age_days` need that account's outgoing payments and its first appearance as a debtor. So the stages are:
1. `ingest`, then `dedupe` (keyed by debtor, as in M1).
2. `dedupe` forwards two records into the hop-1 repartition topic: first the payment, keyed by creditor; then an **outflow activity** record, keyed by debtor, holding (event_ms, uetr, cents, creditor).
3. **Hop 1** (`CreditorFeatureProcessor`):
   - For an outflow activity record, it updates that account's outgoing state and emits nothing.
   - For a payment, it reads the creditor's state, computes features 18 to 22, and then records the inflow. It forwards the payment with its creditor features, keyed by debtor. Then it forwards an **inflow activity** record (event_ms, uetr, cents, debtor), keyed by creditor, into the hop-2 repartition topic.
4. **Hop 2** (`DebtorFeatureProcessor`):
   - For an inflow activity record, it updates that account's incoming state.
   - For a payment, it reads the debtor and pair state, computes features 6 to 17, 23 and 24, and then records the outflow and pair. It adds features 0 to 5 and scores.

Emitting the payment before its own activity record keeps a self-payment (debtor equals creditor) from counting itself. A record's Kafka timestamp is its event time. Features use the payment's own `event_ms`, never wall time. The roadmap (§16.1) has a GlobalKTable fallback; ask before switching to it.

**D2. State (§9.3 notes).** Window maths must stay exact for in-order input, and each record must stay small.
- **Windowed role state.** Each account has an outgoing role and an incoming role. Each role keeps a summary value: count and sum for the last 1 hour, count and sum for the last 24 hours, distinct counterparties in 24 hours, new-payee count in 24 hours (outgoing role only), the time of the last event, and the time up to which the window has been advanced. Events are stored one per key: (account, role, event_ms big-endian, uetr). Counterparty multiplicities are stored as (account, role, counterparty) to count.
- **Advancing the window.** Before a payment at time `t` reads a role, the summary slides to `[t - W, t)`. A range scan from the old window start subtracts the events that fell out of each window. Each event enters and leaves each window once, so the cost is constant per event even for the 35,258-payments-a-day creditor. The new-payee count needs no multiset: two new-payee payments to one creditor can't both fall inside 24 hours (ADR-009).
- **Late events.** If a payment is older than the last time the window was advanced (only possible across partitions), the summary can't move backwards. The features then use the current summary, which is approximate. They count toward the measured mismatch, and a metric counts them.
- **Per-account values:** first seen (any role), the last 50 outgoing amounts, and the times of the last outgoing and last incoming payments.
- **Pair state**, keyed `debtor|creditor`: payment times within 90 days and the last payment time.
- **Eviction** runs on a stream-time punctuator every simulated hour. It deletes events older than stream time minus the longest window (24 hours for events, 90 days for pair times) minus 1 day of grace. Keeping extra old events never changes a feature, because reads are bounded by each payment's own `t`.
- **Implementation choices.** Stores are persistent RocksDB with changelogs. Serdes are hand-written binary, with no JSON in state.

**D3. Parity fixtures and the harness (§8.3).**
- **`rg-features export-fixture`** writes:
  - `events.jsonl`: key, event_ms, the pacs.008 XML rendered with `rg_common.render_pacs008`, and the headers.
  - `expected.jsonl`: uetr and the 25 features from `reference_features` run on exactly those events. Both sides start cold, so no warm-up history is needed.
  - `rg-train score-fixture --fixture <dir> --model <dir>` adds each row's ONNX raw score (onnxruntime on the float32 vector) and calibrated score in `scored.jsonl`. It lives in rg_train because rg_train already depends on rg_features.
- **Selections:**
  - `--slice` takes 50,000 consecutive dev-world payments from sim-day 15.
  - `--accounts K --seed S` takes every payment touching K seeded accounts.
  - `--edges` appends a deterministic stream with these cases: equal timestamps, exact 1-hour, 24-hour and 90-day edges, self-payments and Unicode remittance text.
- **Committed fixture.** `java/scorer/src/test/resources/fixtures/parity-small/` holds about 2,000 dev-world payments (`--accounts 40`) plus the edge stream, gzipped. The Java CI job runs it with no Python. `make fixture` regenerates it, and a Python test checks that the committed copy equals a fresh export.
- **The 50,000-payment slice** is exported to `java/scorer/build/fixtures/`, which is gitignored. `make parity` runs it with the tagged JUnit test `OnlineReferenceParityTest`. The e2e CI workflow runs `make parity`, because it has both toolchains.
- **Restart (roadmap Review Focus 2):**
  - A `TopologyTestDriver` run on a persistent state directory processes days 1 to 20 of the account fixture, closes, reopens, processes days 21 to 25, and must be exact on days 21 to 25.
  - A Testcontainers test does the same through real Kafka, but deletes the local state directory before restarting, so state comes back from the changelogs.
- **The 6-partition measurement** replays the 50,000-payment slice through `make up` and compares the decisions' `features` with `expected.jsonl`. It reports the mismatching payments and features, and the late-event metric.

**D4. Floating point across languages.**
- **Feature formulas** copy the reference literally:
  - `Math.log1p(cents / 100.0)`
  - `(t - last) / 1000.0`, capped
  - the median of the last 50 amounts as `(a + b) / 2.0` on long sums
  - `in / (out + cents)`, capped at 10
  - `hour` from `java.time` with zone `America/Toronto`
  - keywords from `toUpperCase(Locale.ROOT)` split on `[^A-Z0-9]+`

  The parity tolerances above absorb the 1-ulp differences that libm allows.
- **The model input** is `(float)` of each double, taken once, in `FeatureVector.asFloats()`.
- **`Calibration.apply`** copies `numpy.interp`:
  - clamp to the first and last values outside the table;
  - binary search for `j` with `t[j] <= x < t[j+1]`;
  - return `v[j]` when `x == t[j]`;
  - otherwise `slope * (x - t[j]) + v[j]`, with `slope = (v[j+1] - v[j]) / (t[j+1] - t[j])`;
  - no `Math.fma`.

  It's tested against values Python computed on 10,000 points, within 1e-12. A difference above 0 is logged, because numpy may fuse the multiply and add.
- **R004's share at exactly 80% (PROGRESS Open item 5).** Both rule engines compare the derived share with a tolerance of 1e-9 times the value. `gte 0.8` holds when `share >= 0.8 * (1 - 1e-9)`, and `lte`, `gt` and `lt` follow the same pattern. Plain inputs (`amount_cents`, raw features) compare exactly. A shared rule case at exactly 80% pins it.

**D5. Model loading (§9.4).**
- **Source.** `scorer.model.source=file` with `scorer.model.dir`, a folder holding `model.onnx` and `model_meta.json`. Empty means no model.
- **`LoadedModel.load(dir)`** builds a model or explains why it can't:
  - parse the metadata;
  - check that `sha256(model.onnx)` equals `onnx_sha256`;
  - check that `feature_names` equals the feature spec;
  - open one reused `OrtSession` (CPU);
  - read the calibration table, `t_hold`, `t_block` (may be null), `reason_reference`, `model_name` and `version`.
- **`GoldenSmokeTest`** runs every golden vector. ONNX raw must be within 1e-5 of `raw`, and `Calibration.apply(golden raw)` within 1e-12 of `calibrated`. Any failure means the model isn't loaded.
- **`ModelHolder`** keeps an `AtomicReference<LoadedModel>` for the champion and one for the shadow.
  - `swapChampion(next)` replaces the reference, then closes the old session after `scorer.model.drain` (default 30 s) on a scheduler.
  - If no model is loaded, or it fails to load or smoke-test, the holder stays empty and decisions are RULES_ONLY, with the gauge `railguard_rules_only` at 1 as today. A file source retries every 30 s.
  - With `scorer.require-model=true`, startup fails instead.
- **Shadow slot.** `scorer.model.shadow-dir` loads one; nothing sets it until M8.

**D6. Decisions and reasons (§8.6, §9.5, §9.6).**
- **The model's outcome** comes from the calibrated score: BLOCK when `t_block` isn't null and the score is at least `t_block`, HOLD when it's at least `t_hold`, otherwise ALLOW.
- **Rules.** In MODEL mode the rules are R001 to R004 on the full feature map, through `RuleSet` as today. R005 still fires only in RULES_ONLY mode. The final decision is the most severe outcome: BLOCK beats HOLD beats ALLOW.
- **`decision.v1` in MODEL mode:**
  - `score` is the calibrated score;
  - `model_name` and `model_version` come from the metadata;
  - `features` holds the 25 doubles;
  - `feature_spec_version` is `v1`;
  - `mode` is `MODEL`.
- **Reasons:**
  - Only for HOLD and BLOCK; ALLOW gets `[]`.
  - Rule codes come first, in rule order and without repeats.
  - Then the codes of unusual features (Open item 8 rule) in descending global importance, without repeats.
  - At most 3 in all, matching the spec's `decision.v1` example.
  - In RULES_ONLY mode, reasons stay the fired rules' codes, as today.
- **Shadow.** With a shadow model loaded, the same float vector is scored and a `shadow_score.v1` record (§6.2) goes to `payments.shadow.v1`, keyed by UETR with the inbound headers. It never changes the decision. `would_decide` is the shadow model's outcome from its own thresholds and the same rules.

**D7. Contracts and Python changes.**
- **`shadow_score.v1`.** Fields: `uetr`, `event_time`, `model_name`, `model_version`, `score`, `would_decide`, `champion_version`, `champion_decision`. It gets a JSON Schema with `additionalProperties: false`, a Pydantic model, a Java record, and valid and invalid samples checked in both languages.
- **R000 is removed** from `rules.v1.yaml`, its shared cases, the Python and Java tests that name it, the M2 demo text and the golden-sample comment.
- **DATA-001 ranges (Open item 6).** `features.v1.yaml` gains `null_rate_max: 0.0` for every feature. Features with a sentinel also get `sentinel_rate: [low, high]`. Measure each sentinel rate on the M3 full-world dataset and on a dev-world dataset; then `low = 0.5 × min`, `high = min(1, 1.5 × max)`, rounded outward to 3 decimals. `FeatureDef` gains both fields. Java ignores them.
- **Deterministic ONNX (Open item 7).** `convert_sklearn(..., name="fraud_gbm")`. A test checks that two exports of one model are byte-identical.
- **Option B only.** `reason_reference` gains `p50`. Then `make train` produces the model M4 loads (`artifacts/v4`).
- **`rg-sim tail`** shows the score (4 decimals) and `model_name` v`model_version` when present.

**D8. Command-line modes and measurements (§9.7, §9.8).**
- **The jar's modes.** `java -jar scorer.jar parity --model <onnx> --meta <json> --fixture <jsonl> [--out <jsonl>]` and `bench --model --meta --vectors N` run without Spring: `ScorerApplication.main` dispatches on the first argument.
  - The fixture lines are `{uetr, features}`. Either the golden vectors (`--golden` reads them from the metadata) or `expected.jsonl` from D3.
  - The output lines are `{uetr, raw, calibrated, decision}`.
  - `bench` scores N vectors drawn with a fixed seed from the golden vectors, perturbed within each feature's p01 to p99. It reports p50, p99 and max per call after 10,000 warm-up calls.
- **`make demo-m4`:**
  1. Use the newest `artifacts/v<N>`, or run `make train` if there is none.
  2. `make up` with the folder mounted read-only and `SCORER_MODEL_DIR` set.
  3. Generate the dev world and replay sim-days 1 to 7 at max speed. Days 1 to 6 warm up the state (G1).
  4. Print 20 decisions from day 7 through `tail`.
  5. Print the decision mix for day 7 and for all days.
  6. Assert that the decision count equals the payment count, that no payment is lost, and that every decision is `mode: MODEL` with the model version.
- **Measured and logged:**
  - single-partition parity;
  - the 6-partition mismatch rate;
  - PAR-002 on the golden vectors and on the slice;
  - `bench` p50 and p99;
  - the state size per account: total store bytes over accounts, and the largest single value;
  - the sustained replay throughput, with the full-world warm-up it implies (G1);
  - end-to-end p50 and p99 at EOS `commit.interval.ms` of 100, 20 and 10 with three sub-topologies (G4, ADR-008).

## Review Focus

1. **Self-payments and the order of activity records.** A payment from an account to itself, two payments at the same millisecond with UETRs in either order, and an account whose first appearance is as a debtor that later receives money. The current payment must never count itself, and both ages must use the first appearance in any role. Tasks 4 and 5 test each case through the edge stream.
2. **The busiest account.** The 24-hour window of a creditor with tens of thousands of payments a day must keep every stored value small and every payment's cost constant. Task 4 adds a test that pushes 40,000 payments to one creditor through `TopologyTestDriver`. It asserts that the largest serialized value stays under 64 KB and that the features still match the reference.
3. **A restart mid-stream, from local state and from changelogs.** Task 5's two restart tests (D3).
4. **Boundaries across languages.** R004 at exactly 80%, a calibrated score exactly at `t_hold`, a feature at a float32 rounding midpoint, and a golden vector replayed through the whole topology. Tasks 1, 6 and 7 pin each.
5. **A missing or bad model.** A missing folder, a changed `model.onnx` (hash mismatch), metadata missing `t_hold`, a golden vector that disagrees, and `require-model=true` with no model. Each must give RULES_ONLY with the gauge at 1, or a refused start, never a crash mid-stream. A champion swap must close the old session only after the drain. Task 6 tests each.

---

### Task 1: Contracts and rules (shadow_score.v1, R000 out, R004 boundary, DATA-001 ranges)

**Files:**
- Create:
  - `contracts/schemas/shadow_score.v1.schema.json`
  - `contracts/samples/json/shadow_score/{valid-01.json,invalid-01.json}`
  - `java/scorer/src/main/java/com/railguard/scorer/decision/ShadowScore.java`
- Modify:
  - `contracts/rules/rules.v1.yaml` and `contracts/samples/rules_cases.jsonl`
  - `contracts/features/features.v1.yaml`
  - `py/rg_common/src/rg_common/{rules.py,features.py,models.py}`
  - `java/scorer/src/main/java/com/railguard/scorer/rules/Condition.java`
  - the tests that name R000 (`test_rg_common_rules.py`, `test_rg_sim_replay.py`, `RuleSetTest.java`, `ScorerTopologyTest.java`)
  - `scripts/demo-m2.sh` and `scripts/make-golden-samples.py` (comments)

**Interfaces:**
- Produces:
  - `rg_common.models.ShadowScore` (Pydantic) and the Java `record ShadowScore(...)` with the D7 fields
  - `FeatureDef.null_rate_max: float` and `FeatureDef.sentinel_rate: tuple[float, float] | None`
  - `rules.SHARE_TOLERANCE = 1e-9` and `Condition.SHARE_TOLERANCE`

- [ ] **Step 1: Write the failing tests**
  - the shadow samples validate (or fail) against the schema and round-trip in both languages, in the style of the existing contract tests;
  - a shared rule case `R004 at exactly 80% of the hour's inflow` fires in both engines;
  - `load_rules()` has no R000, and a $10,000 payment in MODEL mode with no features fires nothing;
  - every feature in `load_feature_spec()` has `null_rate_max == 0.0`, and every feature with a `missing_value` has a `sentinel_rate` with `0 <= low <= high <= 1`.
- [ ] **Step 2: Run them and confirm they fail.** Run `uv run pytest py/rg_common -q` and `cd java && ./gradlew :scorer:test`. Expected: the new tests fail.
- [ ] **Step 3: Implement D7's contract items and D4's share tolerance.** Measure the sentinel rates as D7 says, record the measured numbers in the ledger, and write the ranges.
- [ ] **Step 4: Run the tests.** Run `make check test`. Expected: everything passes.
- [ ] **Step 5: Commit.** Commit message: `feat(contracts): add shadow_score.v1, retire R000, pin R004's boundary and declare DATA-001 ranges`.

### Task 2: Python tooling (fixture exporter, deterministic ONNX, p50, tail)

**Files:**
- Create:
  - `py/rg_features/src/rg_features/{fixture.py,cli.py}` (script `rg-features`)
  - `py/rg_features/tests/test_rg_features_fixture.py`
  - `java/scorer/src/test/resources/fixtures/parity-small/{events.jsonl.gz,expected.jsonl.gz}`
- Modify:
  - `py/rg_features/pyproject.toml` (typer, and the `rg-features` script)
  - `py/rg_train/src/rg_train/{export.py,reasons.py,cli.py}` (`score-fixture`)
  - `py/rg_sim/src/rg_sim/tail.py`
  - `Makefile` (`fixture`, `parity`)

**Interfaces:**
- Consumes: `reference_features`, `read_inputs`, `rg_common.render_pacs008`, `onnx_probability`, `calibrate`
- Produces:
  - `export_fixture(run_dir: Path, out_dir: Path, *, slice_from_day: int | None, count: int | None, accounts: int | None, seed: int, edges: bool) -> dict[str, int]`, which writes `events.jsonl` and `expected.jsonl` (D3) and returns their counts
  - `rg_train.export.score_fixture(fixture_dir: Path, model_dir: Path, out: Path) -> int`, which writes `{uetr, raw, calibrated}` per row
  - `edge_stream() -> list[dict]`, the deterministic edge payments
  - CLI `rg-features export-fixture` with those options and `--gzip`

- [ ] **Step 1: Write the failing tests**
  - On a hand stream, `expected.jsonl` equals `reference_features` on `events.jsonl`'s payments, and each XML parses back to the same payment.
  - The export is deterministic, and `score_fixture` writes raw and calibrated scores equal to `onnx_probability` and `calibrate`.
  - The committed `parity-small` fixture equals a fresh `make fixture` export.
  - Two `export_onnx` calls on one model give identical bytes.
  - Under option B, `reason_reference` has `p50` without sentinels.
  - `format_decision` shows the score and the model version for a MODEL decision and is unchanged for RULES_ONLY.
- [ ] **Step 2: Run them and confirm they fail.** Run `uv run pytest py -q -k "fixture or onnx or reason or tail"`. Expected: import errors and failures.
- [ ] **Step 3: Implement D3's exporter and D7's Python items.** Run `make fixture` and commit the result. Under option B, run `make train` and ledger the new version folder, its PAR-001 value and its headline metrics. Training is deterministic, so they should equal v3's.
- [ ] **Step 4: Run the tests.** Run `make check test`. Expected: everything passes.
- [ ] **Step 5: Commit.** Commit message: `feat(features): add the parity fixture exporter, deterministic onnx export and reason p50`.

### Task 3: Java feature foundations and the parity harness (features 0 to 5)

**Files:**
- Create, under `java/scorer/src/main/java/com/railguard/scorer/features/`:
  - `FeatureSpec.java` (names, windows and keywords from `features.v1.yaml`)
  - `FeatureVector.java` (25 doubles with `get(name)`, `asMap()` and `asFloats()`)
  - `PaymentFeatures.java` (features 0 to 5)
- Create, under `java/scorer/src/test/java/com/railguard/scorer/features/`:
  - `ParityFixture.java` (reads `events` and `expected`, gzipped or plain)
  - `PaymentFeaturesTest.java`
  - `OnlineReferenceParityTest.java`
- Modify:
  - `ScorerTopology.java`
  - `DecisionProcessor.java` (it now receives a `FeatureVector`)
  - `RuleSet.java` (the loader reuses `FeatureSpec`)

**Interfaces:**
- Produces:
  - `FeatureSpec.load()` with `names()`, `index(name)`, `windowMs(String)` and `remitKeywords()`
  - `FeatureVector` as above
  - `PaymentFeatures.compute(PaymentEvent, FeatureSpec) -> double[6]`
  - `ParityFixture.load(Path) -> List<Case>`
  - `ParityFixture.compare(actual, expected, int[] featureIndexes) -> Report` (mismatching payments by feature, using the Global Constraints tolerances)

- [ ] **Step 1: Write the failing tests**
  - `PaymentFeaturesTest`: Toronto hours across both 2027 DST changes; keyword tokens (`SAFEWAY 12` isn't SAFE, `SAFE-ACCOUNT` is, Unicode upper-casing); `ROUND_AMOUNT` at $100 and $100.01; cross-institution.
  - `OnlineReferenceParityTest.smallFixtureFeatures0to5`: pipe the `parity-small` events through the topology and assert 0 mismatches on features 0 to 5.
- [ ] **Step 2: Run them and confirm they fail.** Run `./gradlew :scorer:test --tests '*features*'`. Expected: compile errors.
- [ ] **Step 3: Implement.** Decisions carry `features` (0 to 5 filled, the rest `NaN`) until Task 5, and the mode is still RULES_ONLY.
- [ ] **Step 4: Run the tests.** Run `make check test`. Expected: everything passes, the M1 topology tests included.
- [ ] **Step 5: Commit.** Commit message: `feat(scorer): add the feature spec, payment features and the online parity harness`.

### Task 4: Hop 1, creditor features 18 to 22, and the windowed state

**Files:**
- Create, under `java/scorer/src/main/java/com/railguard/scorer/features/`:
  - `WindowedRole.java` (D2's sliding summary over the event and multiplicity stores)
  - `StateSerdes.java`
  - `ActivityRecord.java`
  - `CreditorFeatureProcessor.java`
  - `Eviction.java` (the punctuator)
- Create tests: `WindowedRoleTest.java` and `CreditorFeatureProcessorTest.java`
- Modify: `ScorerTopology.java` (the hop-1 repartition, with dedupe forwarding payment-then-outflow as D1 says)

**Interfaces:**
- Consumes: `FeatureSpec`, `ParityFixture`
- Produces:
  - `WindowedRole.advanceTo(long t)`, then `count1h()`, `count24h()`, `sum1hCents()`, `sum24hCents()`, `distinct24h()`, `newFlag24h()`, `lastEventMs()`, then `add(event)`
  - `ActivityRecord(kind OUTFLOW|INFLOW, account, eventMs, uetr, cents, counterparty, newPayee)`
  - The hop-1 output: the payment plus `double[5]` creditor features, keyed by debtor

- [ ] **Step 1: Write the failing tests**
  - `WindowedRoleTest`: hand sequences around exact 1-hour and 24-hour edges, equal timestamps in UETR order, repeated counterparties and eviction with grace. A late event (`t` before the last advance) keeps the summary and increments the late counter.
  - `CreditorFeatureProcessorTest` (Review Focus 1 and 2): a self-payment, an account that first appears as a debtor, and 40,000 payments to one creditor (largest serialized value under 64 KB, features equal to the reference).
  - `OnlineReferenceParityTest.smallFixtureCreditorFeatures`: 0 mismatches on features 18 to 22.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement D1's hop 1 and D2.**
- [ ] **Step 4: Run the tests.** Run `make check test`. Expected: everything passes.
- [ ] **Step 5: Commit.** Commit message: `feat(scorer): add hop 1 with creditor features and windowed state`.

### Task 5: Hop 2, debtor and pair features, full parity and restarts

**Files:**
- Create, under `java/scorer/src/main/java/com/railguard/scorer/features/`:
  - `DebtorFeatureProcessor.java`
  - `PairState.java`
  - `AccountState.java` (first seen, last 50 amounts, last in and out)
  - `StateSizes.java` (the measurement helper)
- Create tests: `DebtorFeatureProcessorTest.java`, `RestartParityTest.java` (TopologyTestDriver), `ChangelogRestartIT.java` (Testcontainers)
- Modify:
  - `ScorerTopology.java` (the hop-2 repartition that merges payments and inflow activity; then decide)
  - `build.gradle.kts` (a `parityTest` task for the `@Tag("parity-50k")` test)

**Interfaces:**
- Consumes: Task 4's `WindowedRole`, `ActivityRecord` and hop-1 output
- Produces: `DebtorFeatureProcessor`, which emits the payment with a complete `FeatureVector`; `StateSizes.measure(stores) -> {accounts, totalBytes, maxValueBytes, bytesPerAccount}`

- [ ] **Step 1: Write the failing tests**
  - `DebtorFeatureProcessorTest`: the median of 3, 4 and 50 amounts; new payee across exactly 90 days; the pair "seconds since last" cap; the inflow ratio cap at 10.
  - `OnlineReferenceParityTest.smallFixtureAll25`: 0 mismatches on all 25 features.
  - `parity-50k`, tagged: 0 mismatches on the exported slice.
  - `RestartParityTest` and `ChangelogRestartIT`: 0 mismatches on days 21 to 25 after the restart (D3).
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement D1's hop 2.**
- [ ] **Step 4: Run all the parity checks**

Run `make check test`, then `make parity`.

Expected: everything passes with 0 mismatches. Ledger: the slice's payment count, its run time, and `StateSizes` after the slice and after the whole dev world.

- [ ] **Step 5: Commit.** Commit message: `feat(scorer): add hop 2 with debtor and pair features, exact online parity and restart tests`.

### Task 6: Model loading (onnxruntime, calibration, golden smoke test, holder, file source)

**Files:**
- Create, under `java/scorer/src/main/java/com/railguard/scorer/model/`:
  - `LoadedModel.java`
  - `ModelMeta.java` (record)
  - `Calibration.java`
  - `GoldenSmokeTest.java`
  - `ModelHolder.java`
  - `FileModelSource.java`
- Create tests: `CalibrationTest.java`, `LoadedModelTest.java`, `ModelHolderTest.java`
- Create `scripts/make-test-model.py`. It writes a deterministic tiny model: HistGradientBoosting with 20 iterations on seeded synthetic 25-feature data, through `rg_train`'s calibration, thresholds, `reason_reference` and golden vectors. The outputs are `model.onnx`, `model_meta.json` and `calibration_cases.json` (10,000 points with `np.interp` values) in `java/scorer/build/test-model/`. It also writes `scored.jsonl` for the `parity-small` fixture with `score_fixture`.
- Modify `.github/workflows/java.yml` (set up uv and run `uv sync --all-packages --locked` before Gradle)
- Modify:
  - `java/gradle/libs.versions.toml` and `build.gradle.kts` (`com.microsoft.onnxruntime:onnxruntime:1.32.0`)
  - `ScorerProperties.java` (`model.source`, `model.dir`, `model.shadowDir`, `model.drain`, `requireModel`)
  - `ScorerConfig.java`
  - `build.gradle.kts` (a `testModel` Exec task that `test` depends on)

**Interfaces:**
- Produces:
  - `LoadedModel.load(Path dir, FeatureSpec) -> LoadedModel`, which throws `ModelLoadException` naming the check that failed
  - `LoadedModel.raw(float[]) -> double`, `calibrated(double) -> double`, `meta()`, `close()`
  - `Calibration.apply(double)`
  - `GoldenSmokeTest.run(LoadedModel) -> List<String>` (failures)
  - `ModelMeta.ReasonRef(name, p01, p50, p99, importance, reasonCode, direction)`, the reason reference type `ReasonCodes` reads
  - `ModelHolder.champion() -> Optional<LoadedModel>`, `shadow()`, `swapChampion(LoadedModel)`, `setShadow(LoadedModel)`

- [ ] **Step 1: Write the failing tests**
  - `CalibrationTest`: `calibration_cases.json` within 1e-12, plus exact hits on every threshold and the clamps.
  - `LoadedModelTest`: the test model loads and passes the golden smoke test. Each Review Focus 5 failure gives a `ModelLoadException` with its reason.
  - `ModelHolderTest`: a swap returns the new model at once and closes the old session only after the drain (a 100 ms drain in the test). With no model configured, the holder is empty and the gauge reads 1. `requireModel=true` with no model fails startup.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement D4's calibration and D5.** If onnxruntime's Java build can't load opset 22 on this laptop, stop and ask.
- [ ] **Step 4: Run the tests.** Run `make check test`. Expected: everything passes. Ledger the golden smoke test's largest raw difference.
- [ ] **Step 5: Commit.** Commit message: `feat(scorer): load the model from a file with calibration, golden smoke test and a drain-safe holder`.

### Task 7: Scoring, decision policy, reasons and shadow output

**Files:**
- Create:
  - `java/scorer/src/main/java/com/railguard/scorer/decision/DecisionPolicy.java`
  - `java/scorer/src/main/java/com/railguard/scorer/model/ReasonCodes.java`
  - `java/scorer/src/main/java/com/railguard/scorer/metrics/StageTimers.java`
  - tests `DecisionPolicyTest.java`, `ReasonCodesTest.java`, `ModelDecisionsTest.java`
- Modify:
  - `DecisionProcessor.java`
  - `Decision.java` (a `model(...)` factory next to `rulesOnly`)
  - `ScorerTopology.java` (the shadow sink)
  - `ScorerProperties.java` (`topics.shadow`)
  - `application.yml`

**Interfaces:**
- Consumes: `ModelHolder`, `LoadedModel`, `RuleSet`, `FeatureVector`
- Produces:
  - `DecisionPolicy.decide(FeatureVector, PaymentEvent, Optional<LoadedModel>) -> Decision`
  - `ReasonCodes.from(List<Rule> fired, FeatureVector, List<ModelMeta.ReasonRef>) -> List<String>`
  - `ShadowScore` records on `payments.shadow.v1`
  - stage timers `parse`, `dedupe`, `hop1`, `hop2`, `score`, `rules` and `emit`

- [ ] **Step 1: Write the failing tests**
  - `DecisionPolicyTest`: a score exactly at `t_hold` holds; just below allows; `t_block` null never blocks; a rule HOLD with a model BLOCK gives BLOCK; RULES_ONLY is unchanged from M2.
  - `ReasonCodesTest`: rule codes first, no repeats, at most 3, ordered by importance; the Open item 8 rule at the edges (a flag at p99 equal to its maximum, p99 equal to p50, a sentinel); `[]` for ALLOW.
  - `ModelDecisionsTest`:
    - the `parity-small` fixture runs through the whole topology with the test model, and the expected scores come from its `scored.jsonl`;
    - every decision is valid `decision.v1`, in MODEL mode, carrying the model version;
    - its `score` equals the expected calibrated score within 1e-12;
    - its raw score is within 1e-5;
    - a shadow model writes one valid `shadow_score.v1` per payment and changes no decision.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement D6.**
- [ ] **Step 4: Run the tests.** Run `make check test`. Expected: everything passes.
- [ ] **Step 5: Commit.** Commit message: `feat(scorer): score with the model, apply the decision policy and reason codes, and emit shadow scores`.

### Task 8: `scorer.jar parity` and `bench`

**Files:**
- Create:
  - `java/scorer/src/main/java/com/railguard/scorer/cli/{ParityCommand.java,BenchCommand.java}`
  - `CliTest.java`
- Modify: `ScorerApplication.java` (dispatch on the first argument, before Spring starts)

**Interfaces:**
- Produces: D8's two modes, exiting 0 on success, 1 on a parity failure and 2 on bad arguments

- [ ] **Step 1: Write the failing tests**
  - `parity --golden` on the test model writes 100 lines with raw within 1e-5 and exits 0;
  - a fixture with a wrong expected raw exits 1;
  - `bench --vectors 20000` prints p50, p99 and max as JSON.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement D8's modes.**
- [ ] **Step 4: Run the tests, then measure PAR-002 and OPS-001**

Run `make check test`, then:
- `java -jar java/scorer/build/libs/scorer.jar parity --golden ...` on Task 2's model;
- `parity` on the 50,000-payment slice, with expected scores from `score-fixture` on Task 2's model;
- `bench --vectors 100000`.

Ledger the largest raw difference for each, and bench's p50, p99 and max.

- [ ] **Step 5: Commit.** Commit message: `feat(scorer): add the parity and bench command-line modes`.

### Task 9: Live demo, measurements, ADR-010, PROGRESS and the clean clone

**Files:**
- Create: `scripts/demo-m4.sh` and `docs/adr/010-two-hop-topology.md`
- Modify:
  - `deploy/compose/docker-compose.yml` (mount `../../artifacts` read-only at `/models`, and `SCORER_MODEL_DIR` from `.env`, empty by default)
  - `.env.example`
  - `Makefile` (`demo-m4`)
  - `.github/workflows/e2e.yml` (`make parity`)
  - `README.md` and `PROGRESS.md`

- [ ] **Step 1: Write `demo-m4.sh` as D8 says.** Then run `make demo-m4` and record its output and timings.
- [ ] **Step 2: Measure, and record exactly in the ledger**
  - the 6-partition mismatch rate and the late-event count on the 50,000-payment slice. If the rate is 0.1% or more, stop and ask (§8.3);
  - the sustained replay throughput, with the projected full-world warm-up time (G1);
  - end-to-end p50, p99 and max at `commit.interval.ms` 100, 20 and 10;
  - `StateSizes` after the dev world;
  - PAR-002 and OPS-001 from Task 8.
- [ ] **Step 3: Write ADR-010.** It covers D1 to D3, the ordering trade-off and its measured rate, the late-event approximation, state sizes, and the GlobalKTable fallback that wasn't taken. Add the G4 sweep to ADR-008.
- [ ] **Step 4: Check the earlier demos, then run the clean clone**

Run `make demo-m2`, `make demo-m3` (it reuses the world and adds a version) and `make e2e`. Then `make reset`, clone the branch into a fresh folder under `$HOME`, and run `make bootstrap demo-m4` there.

Write a PROGRESS entry with every measured number, the test counts, the scorer's JaCoCo line coverage, the commit and the demo output. Note the file model source under "Stubs in place", remove R000 from that list, and close Open items 5 to 8. Add the M4 demo and its decision mix to the README, labelled as synthetic.

- [ ] **Step 5: Merge.** Push and open a PR only when Anirud asks; otherwise merge locally with `--no-ff`.

---

## Self-review notes

- **Coverage of spec §14 M4:**
  - the two-hop topology: Tasks 3 to 5
  - online parity with `TopologyTestDriver`: Tasks 3 to 5
  - the multi-partition measurement: Task 9
  - ONNX scoring with calibration, thresholds, rules R001 to R004, the policy and reasons: Tasks 6 and 7
  - shadow plumbing: Tasks 1 and 7
  - `parity` and `bench`: Task 8
  - the file model source: Task 6
  - retiring R000: Task 1
  - ADR-010: Task 9
- **Acceptance:**
  - exact single-partition parity: Task 5
  - the mismatch rate measured and logged: Task 9
  - Java ONNX parity at most 1e-5: Tasks 6 and 8
  - state size per account: Tasks 5 and 9
- **Open items closed:** 5 (Task 1), 6 (Task 1), 7 (Task 2) and 8 (Tasks 2 and 7, option B).
- **Left for later on purpose:**
  - the registry client, lifecycle events and ADR-012 (M6)
  - the 1,000 payments a second, 10-minute load test (M7)
  - the full-world demo-size decision (G1): M4 only measures throughput, and the choice is Anirud's in M8
  - compare-shadow (M6)
