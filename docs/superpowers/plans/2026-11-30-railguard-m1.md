# Railguard M1 (walking skeleton) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Payments flow from a minimal Python simulator, as pacs.008 XML, through Kafka into the Java scorer, and come out as decisions. The scorer validates, sends bad messages to the DLQ, dedupes on UETR and applies one rule (R000). `make demo-m1` shows it working.

**Architecture:** `rg-sim generate` writes a deterministic 2-day world of ordinary retail payments to Parquet. `rg-sim replay` renders each payment as pacs.008 XML with lxml and produces it to `payments.inbound.v1` at event time. The scorer is a Kafka Streams topology (exactly-once). It ingests (size check, StAX parse, UETR checks, XSD, currency, amount), dedupes in a persistent key-value store, applies R000 and writes `decision.v1` JSON. `rg-sim inject` re-sends duplicates and malformed messages, and `rg-load collect` counts what came out.

**Tech Stack:** Python 3.12 (pydantic, lxml, numpy, polars, confluent-kafka, typer, pyyaml, jsonschema), Java 21 (Spring Boot 4.2.0, spring-kafka 4.2.0, kafka-streams 4.4.0, Jackson 3, Testcontainers 2.0.5), Kafka 4.4.0.

**Spec:** `RAILGUARD_SPEC.md`, mainly §4.2, §6, §7.1–7.4 and §7.8, §9.1–9.3, §12.3, §13.1 and §14 M1. Read it with the roadmap's M1 section and Global Constraints in `docs/superpowers/plans/2026-11-30-railguard.md`.

## Global Constraints

Everything in the roadmap's Global Constraints still applies. These are the extra M1 rules:

- **Branch.** All work happens on `m1-walking-skeleton`. Merge locally with `git merge --no-ff`, never through GitHub's merge button or API, so the merge commit gets the noreply author. No AI attribution anywhere.
- **Versions.** New dependencies come at the versions in ADR-001. Version numbers for the M1 Java libraries:
  - spring-kafka 4.2.0, kafka-streams and kafka-streams-test-utils 4.4.0, and testcontainers-kafka 2.0.5 come from the Boot BOM.
  - Jackson YAML is `tools.jackson.dataformat:jackson-dataformat-yaml`, version 3.1.8 from the Jackson BOM.
  - `com.networknt:json-schema-validator` is pinned at 3.0.9, test scope only.
- **Money.** It is always integer cents. Python formats cents as a decimal string with no float arithmetic. Java parses with `BigDecimal` into `long` cents.
- **Message size.** At most 65,536 bytes. Anything larger goes to the DLQ as `PARSE_ERROR` before any parsing.
- **XML parsing is locked down in both languages.**
  - No DTDs, no external entities, no network access.
  - Java: StAX `SUPPORT_DTD=false` and `IS_SUPPORTING_EXTERNAL_ENTITIES=false`. The XSD `Validator` has `ACCESS_EXTERNAL_DTD=""` and `ACCESS_EXTERNAL_SCHEMA=""`, plus `disallow-doctype-decl` turned on.
  - Python: `lxml.etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)`.
- **Contracts.** `contracts/` is the only copy. The scorer jar copies `contracts/` onto its classpath at build time, and Python reads it relative to the repo root.
- **Time.** Kafka record timestamps are event times. `rg-sent-at` and `decided_at_wall` are wall-clock milliseconds, used only for latency.
- **Stubs.** The stubs logged in M1 are R000 (removed in M4), the minimal simulator (M2), the registry-api stub (M6), and RULES_ONLY mode without R005 (M6).

## Decisions taken in this plan

These are recorded in ADR-002 and ADR-008 in Task 9. Each one is in the plan so that Python and Java agree.

**D1. DLQ classification order.** The first matching rule wins:

| # | Check | Error code |
| --- | --- | --- |
| 1 | More than 65,536 bytes | `PARSE_ERROR` |
| 2 | Not valid UTF-8 | `PARSE_ERROR` |
| 3 | Contains a DOCTYPE, or isn't well-formed or is truncated | `PARSE_ERROR` |
| 4 | Root namespace isn't `urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08` | `XSD_INVALID` |
| 5 | `NbOfTxs` isn't `1` | `PARSE_ERROR` |
| 6 | `PmtId/UETR` is missing | `MISSING_UETR` |
| 7 | UETR isn't a lowercase UUID v4 | `BAD_UETR_FORMAT` |
| 8 | XSD validation fails | `XSD_INVALID` |
| 9 | `Ccy` isn't `CAD` | `UNSUPPORTED_CURRENCY` |
| 10 | Amount has more than 2 decimals, overflows `long` cents, or is zero (see Q1) | `PARSE_ERROR` |

Checks 6 and 7 run before the XSD because otherwise the XSD's own UETR pattern would catch them first and the specific codes could never appear. A negative amount fails the XSD (`minInclusive 0`), so it's reported as `XSD_INVALID`.

**D2. Decisions without a model (M1 to M5).**

- `mode` is `"RULES_ONLY"`.
- `score`, `model_name`, `model_version` and `feature_spec_version` are `null`, and `features` is `[]`.
- R000 holds any amount of $10,000 or more with reason `AMOUNT_HIGH`.
- The `decision.v1` schema only requires the model fields when `mode` is `"MODEL"` (an `if`/`then` rule).

**D3. Fault injection.**

- `rg-sim inject` sends duplicates after the replay rather than mixed in: N re-sends of the run's first N payments, with identical XML and key.
- It also sends M malformed messages, cycling through the golden invalid samples.
- The end-to-end test uses N = 1% and M = 0.1% (at least 1) of the payment count.

**D4. Contract tests in CI.** They run inside `python.yml` and `java.yml`, not in a separate `contracts.yml`, because that would only repeat the same tests. `e2e.yml` (manual and nightly) is added.

**D5. RTR usage guide.** Messages are valid against the base XSD and also follow the RTR guide (RTR_Exchange_UG2025_v1.3):

- `InstgAgt` is the debtor agent and `InstdAgt` is the creditor agent.
- `SttlmInf/ClrSys/Cd` is `RTR`, and `PmtTpInf/LclInstrm/Prtry` is `RGSIM`, a fictional service code.
- `ChrgBr` is `SLEV`, and the UETR is always present.

**Q1 (answered by Anirud on 30 Nov 2026).** A zero amount goes to the DLQ as `PARSE_ERROR` with the detail "zero amount". `amounts.jsonl` holds `{"text": "0.00", "error_code": "PARSE_ERROR"}`, and `payment_event.v1` requires `amount_cents >= 1`.

## Review Focus

1. **Hostile XML.** A DOCTYPE with an internal entity ("billion laughs"), an external-entity reference, and a 10 MB message must each go to the DLQ as `PARSE_ERROR` without exhausting memory. Tested in Task 6.
2. **Amounts across languages.** One shared table, `contracts/samples/amounts.jsonl`. Python formatting (Task 2) and Java parsing (Task 6) must both agree with it, including an 18-digit amount that overflows `long` cents.
3. **A duplicate after a scorer restart.** A UETR seen before the restart must still be dropped afterwards, because the dedupe store survives through RocksDB and its changelog. Tested with Testcontainers in Task 8.
4. **Bytes that aren't UTF-8.** They go to the DLQ as `PARSE_ERROR`, with `raw` keeping a lossy decode. The stream must not crash. Tested in Task 6.
5. **Simulated future event times end to end.** Replay produces 2027 timestamps, and the end-to-end run (Task 9) fails if the broker rejects any of them.

---

### Task 1: XSD, schemas, golden samples and the Python models

**Blocked on:** Anirud saving `contracts/iso20022/pacs.008.001.08.xsd`.

**Files:**
- Create:
  - `contracts/iso20022/README.md`
  - `contracts/schemas/{payment_event,decision,dlq_record}.v1.schema.json`
  - `contracts/samples/json/{payment_event,decision,dlq_record}/{valid,invalid}-NN.json`
  - `contracts/rules/rules.v1.yaml`
  - `py/rg_common/src/rg_common/{contracts.py,models.py}`
  - `py/rg_common/tests/test_rg_common_contracts.py`
- Modify: `py/rg_common/pyproject.toml` (add pydantic, pyyaml, lxml; jsonschema in the root dev group)

**Interfaces:**
- Produces:
  - `rg_common.contracts.CONTRACTS_DIR: Path`, plus `load_schema(name: str) -> dict[str, Any]` and `PACS008_XSD: Path`.
  - `rg_common.models.PaymentEvent`, `Decision` and `DlqRecord`: pydantic v2 models with `extra="forbid"`, one field per schema property, using the exact names from spec §6.2.
  - `rules.v1.yaml` contains `rules: [{id: R000, outcome: HOLD, code: AMOUNT_HIGH, amount_cents_gte: 1000000}]`.

- [ ] **Step 1: Check the XSD and write its README**

Record the file size and sha256. Check that `targetNamespace` is `urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08`, and write down the `UUIDv4Identifier` pattern.

The README holds the source URL (`https://www.iso20022.org/message/14231/download`), the download date, the message set ("Payments Clearing and Settlement V09", archived 1 Feb 2019), and the licence sentence from iso20022.org/intellectual-property-rights. Add the note that redistribution isn't explicitly granted, so it needs checking before the repo goes public.

- [ ] **Step 2: Write the failing contract tests**

`test_rg_common_contracts.py` has three tests:

- `test_valid_json_samples_pass_schema_and_round_trip`: for each schema and each `valid-*.json`, `jsonschema.Draft202012Validator(schema).validate(sample)` passes, and `Model.model_validate(sample).model_dump(mode="json") == sample`.
- `test_invalid_json_samples_fail_schema_and_model`: each `invalid-*.json` raises `jsonschema.ValidationError` and `pydantic.ValidationError`.
- `test_schemas_forbid_extra_properties`: every schema has `additionalProperties: false` at the top level.

The invalid samples must include, at least:

- a `payment_event` with `amount_cents` as a float, one with an uppercase UETR, and one with an extra property
- a `decision` with `mode: "MODEL"` and `score: null`
- a `dlq_record` with an unknown `error_code`

- [ ] **Step 3: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_common -v`

Expected: an error, because `rg_common.models` doesn't exist yet.

- [ ] **Step 4: Write the schemas, samples and models**

The schemas use JSON Schema draft 2020-12 with `additionalProperties: false`.

`payment_event.v1`:
- `uetr` matches `^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`
- `amount_cents` is an integer of at least 1
- `currency` is the constant `"CAD"`
- account IDs match `^CA-9(0[1-9]|1[0-5])-\d{12}$`
- agents match `^9(0[1-9]|1[0-5])$`
- `remittance_text` is a nullable string of at most 140 characters
- `created_at` is an ISO 8601 UTC string with milliseconds

`decision.v1`: implements D2. The model fields (`score`, `model_name`, `model_version`, `features`, `feature_spec_version`) are nullable, with an `if mode == "MODEL" then` block that requires them non-null and `features` to have exactly 25 items.

`dlq_record.v1`:
- `error_code` is one of the five codes in spec §6.2
- `error_detail` is at most 500 characters
- `raw` is at most 65,536 characters
- `kafka_partition` and `kafka_offset` are integers of at least 0

- [ ] **Step 5: Run the tests to confirm they pass, then run the checks**

Run: `uv run pytest py/rg_common -v`

Expected: 3 passed.

Then run `uv run ruff check . && uv run mypy py`. Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add contracts py/rg_common pyproject.toml uv.lock
git commit -m "feat(contracts): add pacs.008 xsd, json schemas, golden samples and python models"
```

### Task 2: Python pacs.008 writer and golden XML samples

**Files:**
- Create:
  - `py/rg_common/src/rg_common/pacs008.py`
  - `py/rg_common/tests/test_rg_common_pacs008.py`
  - `contracts/samples/pacs008/{valid-01..05.xml, invalid-*.xml, expected.json}`
  - `contracts/samples/amounts.jsonl`
  - `scripts/make-golden-samples.py`, a one-off generator that stays committed so the samples can be regenerated

**Interfaces:**
- Consumes: `PaymentEvent` and `PACS008_XSD` (Task 1).
- Produces:
  - `format_amount(cents: int) -> str`, for example 125000 → `"1250.00"`. It raises `ValueError` if cents < 1.
  - `render_pacs008(event: PaymentEvent, msg_id: str) -> bytes`. Its output is UTF-8 with an XML declaration, follows D5, and is deterministic for a given input.
  - `xsd_validate(xml: bytes) -> list[str]`, which returns the error messages, or an empty list when the XML is valid.
  - `expected.json` maps each sample file name to either `{"outcome": "OK", "payment_event": {...}}` or `{"outcome": "DLQ", "error_code": "..."}`. The duplicate pair entry is `{"outcome": "OK", "duplicate_of": "valid-01.xml"}`.

- [ ] **Step 1: Write the failing tests**

`test_rg_common_pacs008.py` has these tests:

- `test_format_amount_matches_shared_table`: for every row in `amounts.jsonl` that has a `"cents"` field and isn't `"pending"`, `format_amount(row["cents"])` equals `row["canonical"]`.
- `test_rendered_valid_samples_are_byte_identical`: for each `OK` entry, `render_pacs008(PaymentEvent(**entry["payment_event"]), msg_id=...)` equals the committed file's bytes.
- `test_valid_samples_pass_xsd`: `xsd_validate` returns `[]` for every `OK` sample.
- `test_xsd_invalid_samples_fail_xsd`: `xsd_validate` returns at least one error for every sample whose `error_code` is `XSD_INVALID`.
- `test_parser_never_resolves_entities`: an XML string declaring `<!ENTITY x SYSTEM "file:///etc/passwd">` and using `&x;` gives an `xsd_validate` error, and the result contains no file content.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_common -v -k pacs008`

Expected: an error, because `rg_common.pacs008` doesn't exist yet.

- [ ] **Step 3: Implement `pacs008.py` and generate the samples**

`render_pacs008` builds the tree with `lxml.etree.ElementMaker` in the spec §6.4 element order, adding the elements D5 requires.

`amounts.jsonl` rows look like `{"text": "1.50", "cents": 150, "canonical": "1.50"}` or `{"text": "1.234", "error_code": "PARSE_ERROR"}`. It covers these inputs:

- `"1"`, `"1.5"`, `"1.50"`, `"0.01"` and `"99999.99"`
- `"1.234"` (PARSE_ERROR)
- `"-1.00"` (XSD_INVALID)
- `"99999999999999999"`, the 18-digit overflow (PARSE_ERROR)
- `"0.00"` (PARSE_ERROR, Q1)

The invalid samples are:

- one per DLQ code
- a wrong namespace
- truncated XML
- a negative amount
- an amount with 3 decimals
- a currency of `USD`
- `NbOfTxs=2`
- a DOCTYPE with an entity
- the duplicate-pair second message

- [ ] **Step 4: Run the tests to confirm they pass**

Run: `uv run pytest py/rg_common -v`

Expected: every test passes.

- [ ] **Step 5: Commit**

```bash
git add contracts/samples py/rg_common scripts/make-golden-samples.py
git commit -m "feat(contracts): add pacs.008 writer and golden xml samples"
```

### Task 3: Minimal simulator (`rg-sim generate`)

**Files:**
- Create:
  - `sim/configs/dev.yaml` (2 days) and `sim/configs/e2e.yaml` (3 days)
  - `py/rg_sim/src/rg_sim/{config.py,generate.py,cli.py}`
  - `py/rg_sim/tests/test_rg_sim_generate.py`
- Modify: `py/rg_sim/pyproject.toml`, adding numpy, polars and typer, plus the scripts `rg-sim = "rg_sim.cli:sim_app"` and `rg-load = "rg_sim.cli:load_app"`

**Interfaces:**
- Produces:
  - `SimConfig` (pydantic, `extra="forbid"`) with the fields `seed`, `start`, `days`, `accounts.retail`, `accounts.institutions`, `behaviour.retail_payments_per_day_mean` and `behaviour.timezone_for_diurnal`. M2 adds the rest of spec §7.2.
  - `generate(config: SimConfig, out_dir: Path) -> dict[str, Any]`, which writes `accounts.parquet`, `payments.parquet` and `manifest.json` and returns the manifest.
- Behaviour:
  - Retail accounts only.
  - Each account makes Poisson(mean) payments a day to a fixed set of 3 to 8 payees, drawn once.
  - Amounts are lognormal in cents and never below 100.
  - Hours follow a fixed diurnal weight table in America/Toronto local time.
  - UETRs come from the seeded generator as UUID v4.
  - `payments.parquet` is sorted by `(created_at, uetr)`.

- [ ] **Step 1: Write the failing tests**

Each test uses a 200-account, 2-day config in `tmp_path`:

- `test_same_seed_gives_identical_file_hashes`
- `test_payments_validate_against_payment_event_schema`: checks every row.
- `test_payments_sorted_by_created_at_then_uetr`
- `test_uetrs_unique_and_v4`
- `test_amounts_are_positive_integer_cents`
- `test_events_fall_inside_configured_days`
- `test_manifest_lists_sha256_of_every_output`

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_sim -v`

Expected: an error, because the module doesn't exist yet.

- [ ] **Step 3: Implement it, vectorised per day with numpy**

The manifest holds the run ID (`<config-name>-<seed>-<config-sha256[:8]>`), the config hash, the seed, library versions, `git rev-parse HEAD` (or `"unknown"`), row counts and file hashes.

- [ ] **Step 4: Run the tests to confirm they pass**

Run: `uv run pytest py/rg_sim -v`. Then run `rg-sim generate --config sim/configs/dev.yaml --out data/runs/dev` and record the payment count and the time it took.

- [ ] **Step 5: Commit**

```bash
git add sim py/rg_sim uv.lock
git commit -m "feat(sim): add minimal deterministic retail payment generator"
```

### Task 4: Replay, inject, tail and the counting collector

**Files:**
- Create:
  - `py/rg_sim/src/rg_sim/{replay.py,inject.py,tail.py,collect.py}`
  - `py/rg_sim/tests/test_rg_sim_replay.py`
- Modify:
  - `py/rg_sim/src/rg_sim/cli.py`
  - `py/rg_sim/pyproject.toml`, adding confluent-kafka
  - `deploy/compose/docker-compose.yml`, adding a Kafka `EXTERNAL` listener on `127.0.0.1:9094`

**Interfaces:**
- Consumes: `render_pacs008` and `xsd_validate` (Task 2), and the run directory from Task 3.
- Produces:
  - `plan_schedule(event_ms: list[int], speed: float | None, rate: float | None) -> list[float]`, a pure function that returns the wall-clock offset in seconds for each send. `speed=None` means as fast as possible.
  - `replay(run_dir, bootstrap, speed, rate, from_day, to_day, validate_fraction=0.01) -> dict`, which returns `{"produced": n, "errors": n, "validated": n}`.
  - `inject(run_dir, bootstrap, duplicates, malformed) -> dict`, which returns `{"duplicates": n, "malformed": n, "malformed_by_code": {...}}`.
  - `collect(bootstrap, run_id, expect_unique, idle_s=10, timeout_s=300) -> dict`, which returns `decisions_total`, `unique_uetrs`, `duplicate_decisions`, `dlq_total`, `dlq_by_code` and `latency_ms` (p50, p95, p99 from `rg-sent-at` to `decided_at_wall`).
- Producer settings: `enable.idempotence=True`, `acks=all`, `compression.type=zstd`, the debtor as key, the record timestamp set to `created_at`, and the headers `rg-sent-at` (ASCII milliseconds) and `rg-run-id`.

- [ ] **Step 1: Write the failing unit tests (no Kafka needed)**

- `test_schedule_respects_speed`: events 0, 60,000 and 120,000 ms at speed 60 give offsets 0, 1 and 2 seconds.
- `test_schedule_rate_cap_spaces_sends`: 5 events with the same timestamp at rate 2 give offsets 0, 0.5, 1, 1.5 and 2.
- `test_schedule_max_speed_is_all_zero`
- `test_inject_cycles_invalid_samples_with_expected_codes`: `malformed=12` uses every DLQ sample at least once, and the code counts add up to 12.
- `test_collect_summary_counts_duplicates_and_latency`: a pure `summarise(records)` given fixed records returns the expected counts and percentiles.

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `uv run pytest py/rg_sim -v -k "schedule or inject or collect"`

Expected: an error, because the modules don't exist yet.

- [ ] **Step 3: Implement the modules and the compose listener**

Replay validates against the XSD a seeded `validate_fraction` sample of the messages it renders, and fails the run on the first invalid one. `tail` prints one line per decision:

```text
2027-01-04 08:15 8a1f7c3e HOLD $12,500.00 R000 AMOUNT_HIGH RULES_ONLY
```

- [ ] **Step 4: Run the tests to confirm they pass, then lint**

Run: `uv run pytest py/rg_sim -v` and `uv run ruff check . && uv run mypy py`

Expected: everything passes and both checks are clean.

- [ ] **Step 5: Commit**

```bash
git add py/rg_sim deploy/compose/docker-compose.yml uv.lock
git commit -m "feat(sim): add replay, fault injection, tail and decision collector"
```

### Task 5: Java contract records and the R000 rule

**Files:**
- Create:
  - `java/scorer/src/main/java/com/railguard/scorer/ingest/{PaymentEvent.java,DlqRecord.java,ErrorCode.java}`
  - `.../decision/Decision.java`
  - `.../rules/{Rule.java,RuleSet.java}`
  - `.../config/ScorerProperties.java`
  - tests `ContractRecordsTest.java` and `RuleSetTest.java`
- Modify:
  - `java/gradle/libs.versions.toml`, adding the M1 libraries
  - `java/scorer/build.gradle.kts`, adding `processResources { from("../../contracts") { into("contracts") } }`

**Interfaces:**
- Produces:
  - `record PaymentEvent(String uetr, String msgId, String endToEndId, String instrId, String txId, Instant createdAt, long amountCents, String currency, String debtorAccount, String debtorAgent, String debtorName, String creditorAccount, String creditorAgent, String creditorName, String remittanceText)`, serialised in snake_case with Jackson.
  - `record Decision(...)` with D2's fields and the static factory `Decision.rulesOnly(PaymentEvent e, List<Rule> fired, long decidedAtWall)`.
  - `record DlqRecord(long receivedAtWall, ErrorCode errorCode, String errorDetail, String raw, int kafkaPartition, long kafkaOffset)`. Its factory truncates `errorDetail` to 500 characters and `raw` to 65,536.
  - `RuleSet.load(InputStream yaml)` and `List<Rule> RuleSet.evaluate(PaymentEvent e)`.

- [ ] **Step 1: Write the failing tests**

`ContractRecordsTest`:
- every `valid-*.json` sample for the three schemas deserialises into its record, serialises back to the same JSON tree, and validates against its schema (`com.networknt` 3.0.9, loaded from `classpath:contracts/schemas/`)
- `DlqRecord` truncates a 600-character detail to 500

`RuleSetTest`:
- R000 fires at 1,000,000 cents
- R000 doesn't fire at 999,999 cents
- `rulesOnly` gives `HOLD` with `["R000"]` and `["AMOUNT_HIGH"]` when it fires, and `ALLOW` with empty lists when it doesn't

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `cd java && ./gradlew :scorer:test`

Expected: a compile failure, because the records don't exist yet.

- [ ] **Step 3: Implement it**

- [ ] **Step 4: Run the checks to confirm they pass**

Run: `cd java && ./gradlew check`

Expected: BUILD SUCCESSFUL.

- [ ] **Step 5: Commit**

```bash
git add java
git commit -m "feat(scorer): add contract records and r000 rule set"
```

### Task 6: Java ingest (size, StAX, UETR, XSD, currency, amount)

**Files:**
- Create:
  - `.../ingest/{Amounts.java,Pacs008Parser.java,XsdValidator.java,IngestService.java,IngestResult.java}`
  - tests `AmountsTest.java`, `IngestServiceGoldenTest.java` and `HostileXmlTest.java`

**Interfaces:**
- Consumes: `ErrorCode` and `PaymentEvent` (Task 5), plus the `classpath:contracts/` samples.
- Produces:
  - `sealed interface IngestResult permits IngestResult.Ok, IngestResult.Rejected`, with `record Ok(PaymentEvent event)` and `record Rejected(ErrorCode code, String detail, String rawLossy)`.
  - `IngestService.ingest(byte[] value): IngestResult`, which implements D1 exactly. It's thread-safe: one cached `Schema`, a `ThreadLocal<Validator>`, and one `XMLInputFactory`.
  - `Amounts.parseCents(String text): long`, which throws `AmountException(ErrorCode, String)`.

- [ ] **Step 1: Write the failing tests**

`AmountsTest`: a parameterised test over `contracts/samples/amounts.jsonl` (skipping pending rows).
- Rows with `cents` parse to that value.
- Rows with `PARSE_ERROR` throw with that code.
- Rows with `XSD_INVALID` aren't tested here, because the XSD catches them first.

`IngestServiceGoldenTest`: a parameterised test over `expected.json`.
- `OK` entries give `Ok` with the expected `PaymentEvent`.
- `DLQ` entries give `Rejected` with the expected code.

`HostileXmlTest`:
- a billion-laughs document gives `Rejected(PARSE_ERROR)` within 2 seconds
- a `SYSTEM "file:///etc/passwd"` entity gives `Rejected(PARSE_ERROR)` and its detail doesn't contain `root:`
- 10 MB of bytes gives `Rejected(PARSE_ERROR)` with a detail mentioning `65536`
- bytes `0xC3 0x28` inside a valid message give `Rejected(PARSE_ERROR)` with a non-empty `rawLossy`

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `cd java && ./gradlew :scorer:test --tests '*Amounts*' --tests '*Ingest*' --tests '*Hostile*'`

Expected: a compile failure.

- [ ] **Step 3: Implement it, following the XML lockdown in Global Constraints**

- [ ] **Step 4: Run the checks to confirm they pass**

Run: `cd java && ./gradlew check`

Expected: BUILD SUCCESSFUL, with every golden sample and amount row covered.

- [ ] **Step 5: Commit**

```bash
git add java
git commit -m "feat(scorer): add pacs.008 ingest with xsd validation, stax parsing and dlq codes"
```

### Task 7: Kafka Streams topology (ingest, dedupe, R000, decisions)

**Files:**
- Create:
  - `.../dedupe/UetrDedupeProcessor.java`
  - `.../topology/ScorerTopology.java`
  - `.../config/StreamsConfig.java` (a spring-kafka `KafkaStreamsConfiguration` bean, exactly-once v2, application ID `railguard-scorer`)
  - `.../metrics/StreamsHealthIndicator.java`
  - test `ScorerTopologyTest.java`, using `TopologyTestDriver`
- Modify: `application.yml` (topics, `scorer.streams.commit-interval-ms: 100`, `scorer.streams.threads: 3`, and `logging.structured.format.console: ecs` for JSON logs)

**Interfaces:**
- Consumes: `IngestService` (Task 6) and `RuleSet` and `Decision` (Task 5).
- Produces:
  - `ScorerTopology.build(ScorerProperties props, IngestService ingest, RuleSet rules, LongSupplier wallClock): Topology`. The source reads `payments.inbound.v1` as String keys and byte-array values. Sinks write `payments.decisions.v1` (key UETR, JSON value) and `payments.dlq.v1` (key debtor or `unknown`, JSON value).
  - The store `uetr-seen` is a persistent key-value store from UETR to event-time milliseconds. A punctuator running on stream time every simulated hour deletes entries more than `scorer.dedupe-retention` (7 days) older than stream time. There are no windowed stores (G5).
  - Records keep their headers, so `rg-sent-at` and `rg-run-id` reach the decisions and the DLQ.
  - Metric `railguard_duplicates_dropped_total`.

- [ ] **Step 1: Write the failing tests (TopologyTestDriver, one partition)**

- `validPaymentProducesOneAllowDecision`: checks the key, the `decision.v1` fields, `mode=RULES_ONLY`, `decided_at_wall` from the fake clock, and that both headers are copied.
- `largePaymentIsHeldByR000`
- `duplicateUetrProducesNoSecondDecision`
- `everyDlqGoldenSampleLandsOnDlqWithItsCode`: also checks `kafka_partition` and `kafka_offset`.
- `dedupeEntryExpiresAfterRetention`: advancing stream time 8 days lets the same UETR through again.
- `decisionTimestampIsEventTime`

- [ ] **Step 2: Run the tests to confirm they fail**

Run: `cd java && ./gradlew :scorer:test --tests '*ScorerTopologyTest*'`

Expected: a compile failure.

- [ ] **Step 3: Implement it**

`/actuator/health` reports `DOWN` until Kafka Streams is `RUNNING`, so the compose healthcheck now waits for the stream.

- [ ] **Step 4: Run the checks to confirm they pass**

Run: `cd java && ./gradlew check`

Expected: BUILD SUCCESSFUL.

- [ ] **Step 5: Commit**

```bash
git add java
git commit -m "feat(scorer): add exactly-once streams topology with uetr dedupe and r000 decisions"
```

### Task 8: Testcontainers integration (exactly-once on, restart)

**Files:**
- Create: test `ScorerKafkaIntegrationTest.java`, using `org.testcontainers.kafka.KafkaContainer` with `apache/kafka:4.4.0` pinned by the same digest as compose

**Interfaces:**
- Consumes: `ScorerTopology.build` (Task 7).

- [ ] **Step 1: Write the failing tests**

- `endToEndWithExactlyOnce`: create the topics; produce 50 valid payments, 5 duplicates and 3 malformed; start `KafkaStreams` with exactly-once v2. With Awaitility (60 s), a `read_committed` consumer sees exactly 50 decisions with 50 unique UETRs, and 3 DLQ records.
- `duplicateAfterRestartIsStillDropped` (Review Focus 3): process one payment, close the streams instance, start a new one with the same application ID and state directory, re-send the payment, and confirm there's still exactly 1 decision.

- [ ] **Step 2: Run the tests to confirm they fail, then implement whatever is missing**

These tests mostly exercise existing code. If they pass at once, check that each one fails when its behaviour is broken: remove the dedupe step and the restart test must fail. Restore the step afterwards.

- [ ] **Step 3: Run the checks to confirm they pass**

Run: `cd java && ./gradlew check`

Expected: BUILD SUCCESSFUL, with Docker in use.

- [ ] **Step 4: Commit**

```bash
git add java
git commit -m "test(scorer): add testcontainers exactly-once and restart dedupe tests"
```

### Task 9: End-to-end test, demo-m1, ADRs, CI, measurement and clean-clone run

**Files:**
- Create:
  - `scripts/e2e.sh` and `scripts/demo-m1.sh`
  - `docs/adr/002-json-on-kafka.md` and `docs/adr/008-exactly-once-and-uetr-dedupe.md`
  - `.github/workflows/e2e.yml`, run manually and nightly at 07:00 UTC, with uv and Java set up as in the other workflows
- Modify:
  - `Makefile`, adding `sim`, `replay`, `tail`, `e2e` and `demo-m1`
  - `deploy/compose/docker-compose.yml`, passing `SPRING_KAFKA_BOOTSTRAP_SERVERS=kafka:9092` and `SCORER_STREAMS_COMMIT_INTERVAL_MS` to the scorer
  - `PROGRESS.md` and `README.md`

**Interfaces:**
- Consumes: every earlier task's CLI.

- [ ] **Step 1: Write `scripts/e2e.sh` (the failing check) and run it**

The script:

1. runs `make up`
2. runs `rg-sim generate` with `e2e.yaml`
3. runs `rg-sim replay --speed max`
4. runs `rg-sim inject` with 1% duplicates and 0.1% malformed messages
5. runs `rg-load collect --expect <payments>`

It then asserts:

- `decisions_total == unique_uetrs == payments`
- `duplicate_decisions == 0`
- `dlq_total == malformed`
- `dlq_by_code` matches inject's `malformed_by_code`

It exits 1 on any mismatch.

Run: `make e2e`

Expected: it fails until the Makefile and compose wiring are done.

- [ ] **Step 2: Wire the Makefile and compose, then re-run**

Run: `make e2e`

Expected: every assertion passes. Paste the counts into PROGRESS.

- [ ] **Step 3: Write `scripts/demo-m1.sh` and run it**

The demo:

1. generates `dev.yaml`
2. replays it at `--speed 600` in the background while `rg-sim tail` shows decisions arriving
3. waits for the replay to finish
4. runs `inject --duplicates 100 --malformed 10`
5. collects and prints "re-sent 100 payments → 0 new decisions" and "sent 10 malformed → 10 DLQ records"

It exits 1 if either count is wrong.

Run: `CI=1 make demo-m1`

Expected: both lines print, and the script exits 0.

- [ ] **Step 4: Measure the exactly-once latency (G4)**

Replay one dev sim-day at `--rate 200` twice, with `SCORER_STREAMS_COMMIT_INTERVAL_MS` set to 100 and then 10. Record the collector's p50, p95 and p99 latency and the hardware in PROGRESS and in ADR-008, marked "single sub-topology, M1, not a claim".

- [ ] **Step 5: Write the ADRs**

- ADR-002: JSON with JSON Schema on Kafka; size-based retention for the simulation topics (G5); D4.
- ADR-008: exactly-once v2 plus UETR dedupe; D1; the limit that dedupe is per partition and keyed by debtor, so a reused UETR from a different debtor isn't caught; why the byte-array value serde means deserialization can't fail, so every error goes to the DLQ inside the topology; the G4 numbers.

- [ ] **Step 6: Run the demo from a clean clone and commit**

Commit first, because a clone only sees committed files. Run `make reset`, then clone into a fresh folder under `$HOME` and run `CI=1 make bootstrap up demo-m1`. Paste the output into PROGRESS.

Update PROGRESS's "Stubs in place": R000 (removed in M4), the minimal simulator (M2), the registry-api stub (M6), and RULES_ONLY without R005 (M6). The scorer stub is gone.

```bash
git add scripts Makefile deploy .github docs/adr PROGRESS.md README.md
git commit -m "feat: add m1 end-to-end test, demo and adrs 002 and 008"
```

- [ ] **Step 7: Push, open a PR and check CI**

After Anirud asks for it: push, open a PR into `main`, read CI with `get_status`, and merge locally with `git merge --no-ff` once he approves.

---

## Self-review notes

- **Coverage of spec M1:**
  - minimal simulator: Task 3
  - pacs.008 writer and XSD validation: Task 2
  - replay: Task 4
  - scorer ingest, XSD, StAX, DLQ and dedupe: Tasks 6 and 7
  - R000: Task 5
  - decisions topic: Task 7
  - `rg-sim tail`: Task 4
  - the three schemas and golden samples: Tasks 1 and 2
  - ADR-002 and ADR-008: Task 9
  - the demo: Task 9
  - the spec §13.1 end-to-end counts: Task 9
  - contract tests in both languages: Tasks 1 and 5
- **Roadmap M1 items:**
  - amounts: Tasks 2 and 6
  - hostile XML: Task 6
  - dedupe limits: ADR-008
  - G4 measurement: Task 9
  - the counting collector (G10): Task 4
  - the Kafka host listener: Task 4
  - the behavioural timestamp check: Task 9's end-to-end run
- **Deliberate gaps:**
  - The labels topic and `label.v1` start in M2.
  - `contracts.yml` is folded into the existing workflows (D4).
  - Logs use Spring Boot's built-in ECS JSON format instead of a separate Logback encoder. The fields are the same, and it's one property.
