# Railguard M7 (observability and load) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Railguard measures itself honestly.
- The scorer and registry-api export every metric spec §12.2 lists, and two provisioned Grafana dashboards show them.
- `rg-load run` drives §12.4's three load profiles, three times each, on the full world. It times each decision on one clock, records the hardware, and writes `bench/results/` and `bench/README.md`.
- `make e2e-kill` proves that a SIGKILLed scorer loses and duplicates nothing.
- A latency sweep sets the reorder grace and commit interval defaults.
- `make demo-m7` shows a 2-minute 1,000/s run with Grafana open.

**Architecture:**
- **Scorer:** new metrics:
  - a decision counter;
  - champion and shadow version gauges;
  - a `decide` stage timer, with every stage timer bucketed from 1 µs;
  - Kafka Streams client metrics, which include consumer lag;
  - a dedupe eviction timer and the store's size.

  Plus one config knob, `fetch-max-wait-ms`.
- **registry-api:** `/metrics`, reporting open findings by severity and the outbox backlog. It reads them from the inventory at scrape time.
- **Compose:** a Pushgateway. Prometheus scrapes the scorer, registry-api and the Pushgateway every 5 s.
- **`rg-sim replay`:**
  - reads only the selected days;
  - stops after `--duration`;
  - steps its rate up;
  - takes a run id;
  - reports how far it fell behind its schedule.
- **Collector:** a live child process times each decision on the host clock and keeps every latency exactly. It judges each step of the step test and pushes a histogram for Grafana. `rg-load collect` still counts decisions for e2e and the demos, but no longer reports latency.
- **`rg-load run`, `rg-load summary` and `rg-load hwinfo`.**
- **Make targets:** `make load`, `make kafka-reset`, `make e2e-kill` and `make demo-m7`.

**Tech Stack:** Python 3.12 and Java 21, as before.
- One new Python package: `prometheus-client==0.26.0` from PyPI, for `registry_api` and `rg_sim`.
- One new image: `prom/pushgateway:v1.11.5`, from the Prometheus project (the same publisher as `prom/prometheus`), pinned by digest.
- No new Java library: Micrometer's `KafkaStreamsMetrics` ships in micrometer-core.

**Spec:** `RAILGUARD_SPEC.md`:
- §9.7: targets and stage timers.
- §12.1 to §12.4: compose, metrics and dashboards, logs, load testing.
- §13.1: the chaos row.
- §14 M7.
- §15.1 and §15.2: numbers to log and claim rules.

Read it with the roadmap (`docs/superpowers/plans/2026-11-30-railguard.md`): its M7 section and gap G4. PROGRESS Open items 2, 9 and 10 land in this milestone.

## Global Constraints

Everything in the roadmap's and M1 to M6's Global Constraints still applies.

- **Branch and merge.** Work on `m7-load`. Merge locally with `git merge --no-ff`, push only when Anirud asks, and add no AI attribution. Author and commit with the identity already in this repo's git config; don't change it.
- **Dependencies.** Python packages from PyPI only, pinned `==` and recorded in ADR-001's version table. Images pinned by digest. No new Java library.
- **Targets never move.** §9.7's targets stay as written: in-service p99 at most 5 ms; end-to-end p99 at most 100 ms at a sustained 1,000/s for 10 minutes; zero lost and zero duplicate decisions. If one is missed, log the real number with its hardware, profile and commit, and the controller tells Anirud (§2.4, §14 M7 acceptance).
- **Exactly-once stays.** No change to the processing guarantee or the dedupe (ADR-008). The 6-partition feature mismatch rate stays under 0.1% (ADR-010).
- **Honesty.** Every performance number names the hardware, the load profile and the commit (§2.6). Results files, `bench/README.md` and both dashboards say "Synthetic data". Numbers are "measured on one laptop" and never extrapolated (§15.2).
- **Privacy.** Results files hold no hostname, user name or serial number.
- **Ports.** One new host port: `127.0.0.1:9091` for the Pushgateway.
- **Feature spec v1 is frozen.** `features.v1.yaml`, thresholds and tier rules stay as they are.
- **Earlier demos keep working.** `make e2e`, `demo-m2`, `demo-m4` and `demo-m6` must pass. `rg-load collect` loses its latency block; update every script that prints it.
- **Measurement conditions (Tasks 8 and 9).** The laptop is plugged in and otherwise idle; `rg-load run` refuses to start on battery. Run one heavy job at a time, under `caffeinate -i`. If the runner refuses, stop and report it; don't pass `--allow-battery` for logged results.
- **Coverage.** At least 85% of lines in `rg_sim` and `registry_api`; the scorer stays at 80% or more (JaCoCo). Log the numbers.
- **Clean clone.** M7 ends with `make bootstrap` then `make demo-m7` in a fresh clone under `$HOME` (Colima shares only `$HOME`), with the output pasted into PROGRESS. Stop this checkout's stack first: both use compose project `railguard`.

## Metric names

Every task uses these names. Micrometer adds `_seconds` to timers and `_total` to counters.

| Prometheus name | Type | Labels | From |
| --- | --- | --- | --- |
| `railguard_stage_seconds` | histogram | `stage`: parse, dedupe, hop1, hop2, decide, score, rules, emit | scorer (exists; `decide` and the 1 µs to 10 s range are new) |
| `railguard_decisions_total` | counter | `outcome`, `mode` | scorer (new) |
| `railguard_model_version` | gauge | `slot`: champion, shadow; 0 means none | scorer (new) |
| `railguard_rules_only` | gauge | none | scorer (exists) |
| `railguard_dlq_records_total` | counter | `code` | scorer (exists) |
| `railguard_duplicates_dropped_total` | counter | none | scorer (exists) |
| `railguard_feature_late_events_total` | counter | `hop` | scorer (exists) |
| `railguard_model_refused_total` | counter | `reason` | scorer (exists) |
| `railguard_dedupe_eviction_seconds` | histogram | none | scorer (new) |
| `railguard_dedupe_entries` | gauge | none; entries kept after the last eviction scan | scorer (new) |
| `kafka_consumer_fetch_manager_records_lag_max` | gauge | the binder's client tags | scorer, via `KafkaStreamsMetrics` (new; Task 1 confirms the exported name) |
| `railguard_open_findings` | gauge | `severity`: HIGH, MEDIUM, LOW | registry-api (new) |
| `railguard_lifecycle_outbox_pending` | gauge | none | registry-api (new) |
| `railguard_inventory_up` | gauge | none; 0 when the inventory queries failed | registry-api (new) |
| `rg_load_e2e_latency_seconds` | histogram | `run_id` (Pushgateway grouping key) | collector (new) |

## Decisions taken in this plan

PROGRESS records all of these. ADR-013 (Task 10) holds D1 to D7 and D10; ADR-010 and ADR-008 hold D9's results (Task 8).

**D1. Latency is measured on one clock.** End-to-end latency is the host time at which a `read_committed` consumer receives the decision, minus `rg-sent-at`, also host time. §12.4 says "to `decided_at_wall`", but that subtracts a host time from the Colima VM's clock. M2 saw a negative p50 that way, and ADR-010's M4 numbers already used receipt time. Receipt also includes the decisions commit and the consumer fetch, so it's at least the spec's span. *Cost if wrong:* a few milliseconds over-reported, never under. The after-the-fact `rg-load collect` drops its cross-clock `latency_ms`.

**D2. Exact latencies instead of an HDR histogram.** The live collector keeps every latency as integer milliseconds: at most about 3 million per run, about 12 MB. Percentiles are exact nearest-rank (`numpy.percentile(..., method="inverted_cdf")`), and results files store a sparse histogram of counts per millisecond. That's §12.4's purpose with no new dependency and no 3-significant-digit rounding. *Cost if wrong:* swapping in `hdrhistogram`.

**D3. The collector pushes a histogram to a Pushgateway** (§12.2's "the load collector's pushed histogram"). Every 5 s it pushes `rg_load_e2e_latency_seconds`, with buckets 5, 10, 25, 50, 75, 100, 150, 250, 500, 1000, 2500 and 5000 ms, to `127.0.0.1:9091` under grouping key `run_id`. It deletes the group when the run ends, even after a failure. A failed push logs one warning and never stops collection. *Cost if wrong:* one container of about 20 MB.

**D4. Load runs move forward through the full world.**
- A day cursor gives each run the next unused sim-days, so no UETR repeats (the scorer would drop it as a duplicate) and event time never goes backwards.
- The stack stays up and warm across runs.
- `make load` starts with `make kafka-reset`, which empties Kafka and the scorer's state but keeps the inventory, so the champion stays.

The scorer's state grows across runs as it would in service, and that is how Open 2 gets measured at full-world scale.

**D5. Profiles.** The step test's 5,000/s cap bounds its run time and the world days it uses.

| Profile | Rate | Length | Repeats | World |
| --- | --- | --- | --- | --- |
| `steady-500` | 500/s | 600 s | 3 | full |
| `steady-1000` | 1,000/s | 600 s | 3 | full |
| `step` | 250/s, plus 250/s every 120 s, at most 5,000/s | until it stops | 3 | full |
| `sweep` (Task 8) | 1,000/s | 180 s | 1 | dev, fixed seed |
| `demo` (Task 10) | 1,000/s | 120 s | 1 | dev, fresh seed |

- **The step test stops** at the first step whose p99 passes 250 ms, at any producer error or DLQ record, when the replayer falls more than 2 s behind its schedule, or at the cap.
- **Median run:** for steady profiles, the run with the middle p99; for the step test, the run with the middle knee.
- **Spread:** the minimum and maximum across the three runs.

**D6. How a step is judged.** Payments belong to the step their `rg-sent-at` falls in. Step k is judged once the host clock passes the step's end plus 250 ms. A payment of step k not yet received by then counts as slower than 250 ms. If more than 1% of the step is missing, its p99 has therefore passed. The knee is the highest rate whose step passed before the first failure, and `stop_reason` names what ended the test: `p99`, `driver`, `errors`, `max_rate` or `end`.

**D7. In-service latency gets its own `decide` stage.** §9.7's in-service step runs from the feature vector to the decision: rules, score, policy and reason codes. None of the existing stage timers spans exactly that. Stage timers are bucketed from 1 µs to 10 s, because scoring takes about 0.01 ms (OPS-001) and Micrometer's default buckets start at 1 ms.

**D8. The model health dashboard shows what exists now:**
- hold rate;
- open findings by severity;
- the champion and shadow the scorer serves;
- models refused.

PSI, CSI and early recall need M8's monitor. The dashboard's text panel says so, and PROGRESS logs it under Open.

**D9. Latency tuning stays inside exactly-once.** Task 8 sweeps the reorder grace, the commit interval and the consumer's `fetch.max.wait.ms`. It picks the lowest p99 whose 6-partition mismatch rate stays under 0.1%. If no setting reaches p99 ≤ 100 ms, the target stays, the real numbers go into ADR-010 and PROGRESS, and Anirud is told.

**D10. Bench conditions are recorded, not assumed.** `rg-load run` refuses to start on battery unless `--allow-battery` is passed, and records that flag. It records the power source and `pmset -g therm`'s output before and after each run.

**D11. The kill test runs rules-only.** From an empty inventory, on a fresh dev world, at 1,000/s, the scorer is SIGKILLed about 20 s in and restarted. The model plays no part in exactly-once recovery, and an empty inventory makes the run deterministic.

## Review Focus

1. **The replayer's ceiling reported as the scorer's knee.** When the Python replayer can't hold a step's rate, the step test stops and names the driver as the limit. A steady run that achieves less than 98% of its rate is flagged `driver_limited`. *Tests:* `test_falling_behind_stops_the_replay` (Task 4), `test_runner_names_the_driver_limit` (Task 6).
2. **Decisions still in flight when a step is judged.** A step's p99 must not look good just because its slowest decisions haven't arrived. *Test:* `test_unreceived_payments_count_as_slow` (Task 5).
3. **A sim-day replayed twice, or a world too small for the profiles.** A repeated day looks like lost decisions, because the scorer drops repeated UETRs. A world that runs out mid-run gives a short run. *Tests:* `test_day_cursor_never_reuses_a_day`, `test_refuses_a_world_too_small_for_the_profiles` (Task 6).
4. **A dashboard panel that stays empty** because a metric name is wrong. *Tests:* `test_dashboard_queries_use_known_metrics` (Task 3), and `demo-m7`'s check that each runtime panel's query returns data from Prometheus (Task 10).
5. **A kill test that proves nothing.** If the kill lands before the scorer decides anything, or after the replay has ended, a passing test means nothing. *Test:* `scripts/e2e-kill.sh` asserts that the replay was still running at the kill, that decisions exist from before the kill and after the restart, and that the container's start time changed (Task 7).

---

### Task 1: Scorer metrics

**Files:**
- Modify:
  - in `java/scorer/src/main/java/com/railguard/scorer/`: `topology/StageTimers.java`, `topology/DecisionProcessor.java`, `model/ModelHolder.java`, `dedupe/UetrDedupeProcessor.java`, `config/ScorerStreams.java`, `config/ScorerProperties.java`, `config/ScorerConfig.java`;
  - `java/scorer/src/main/resources/application.yaml`.
- Test: `topology/ScorerTopologyTest.java` (or `ModelDecisionsTest.java`, whichever already drives the topology with a `SimpleMeterRegistry`), `model/ModelHolderTest.java`, a dedupe test next to the existing ones, and a new `config/ScorerStreamsTest.java`.

**Interfaces:**
- Produces the scorer rows of the metric table.
- `ScorerProperties.Streams` gains `fetchMaxWaitMs` (`scorer.streams.fetch-max-wait-ms`, default 500, Kafka's own default made explicit), applied as the main consumer's `fetch.max.wait.ms`.
- `ScorerStreams` takes the `MeterRegistry`, binds `KafkaStreamsMetrics` and closes the binder in `stop()`. Its properties come from a package-private `static Properties config(ScorerProperties props)`.

- [ ] **Step 1: Write the failing tests**

```java
@Test
void countsDecisionsByOutcomeAndMode() { // rules only: one payment of $3,000 or more, two small
  // ... pipe three payments through the topology driver
  assertThat(meters.get("railguard_decisions").tags("outcome", "HOLD", "mode", "RULES_ONLY").counter().count()).isEqualTo(1);
  assertThat(meters.get("railguard_decisions").tags("outcome", "ALLOW", "mode", "RULES_ONLY").counter().count()).isEqualTo(2);
}

@Test
void timesTheDecideStageFromOneMicrosecond() {
  Timer decide = meters.get("railguard_stage").tag("stage", "decide").timer();
  assertThat(decide.count()).isEqualTo(3);
  assertThat(decide.takeSnapshot().histogramCounts()[0].bucket(TimeUnit.NANOSECONDS)).isLessThanOrEqualTo(1_000.0);
}

@Test
void exportsTheChampionAndShadowVersions() { // ModelHolderTest
  assertThat(gauge("champion")).isZero();
  holder.swapChampion(modelVersion(7));
  holder.swapShadow(modelVersion(8));
  assertThat(gauge("champion")).isEqualTo(7);
  assertThat(gauge("shadow")).isEqualTo(8);
  holder.swapShadow(null); // or the holder's existing way of emptying a slot
  assertThat(gauge("shadow")).isZero();
}

@Test
void timesEachEvictionScanAndReportsTheEntriesKept() {
  // five UETRs, then advance stream time past the scan interval and the retention of two of them
  assertThat(meters.get("railguard_dedupe_eviction").timer().count()).isGreaterThanOrEqualTo(1);
  assertThat(meters.get("railguard_dedupe_entries").gauge().value()).isEqualTo(3);
}

@Test
void passesFetchMaxWaitToTheMainConsumer() {
  assertThat(ScorerStreams.config(props).get(StreamsConfig.mainConsumerPrefix(ConsumerConfig.FETCH_MAX_WAIT_MS_CONFIG))).isEqualTo(500);
}

@Test
void bindsKafkaStreamsClientMetrics() { // construct, don't start
  assertThat(meters.getMeters()).anyMatch(m -> m.getId().getName().startsWith("kafka."));
}
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd java && ./gradlew :scorer:test --tests '*ScorerTopologyTest' --tests '*ModelHolderTest' --tests '*ScorerStreamsTest'` (plus the dedupe test's class)
Expected: FAIL. No `railguard_decisions` meter, no `decide` stage, no version gauge, no `config` method.

- [ ] **Step 3: Implement**

- `StageTimers`: add `minimumExpectedValue(Duration.ofNanos(1_000))` and `maximumExpectedValue(Duration.ofSeconds(10))`.
- `DecisionProcessor`: time rules and scoring together as `decide`, ending at the built `Decision` and excluding emit. Count each decision by outcome and mode; cache the counters, so the hot path does no registry lookup.
- `ModelHolder`: two `railguard_model_version` gauges that read the slots' versions, or 0 when a slot is empty.
- `UetrDedupeProcessor`: wrap the eviction punctuation in `railguard_dedupe_eviction`, and set `railguard_dedupe_entries` from the scan's count of entries kept.
- `ScorerStreams`: the `config` method, the knob, and `new KafkaStreamsMetrics(streams).bindTo(meters)`.
- Scrape `/actuator/prometheus` once from a test or a local run to confirm the consumer-lag metric's exported name. If it differs from the table, correct the table in this plan in the same commit, because Task 3 builds on it.

- [ ] **Step 4: Run the scorer's tests and checks**

Run: `make java-test && make check`
Expected: PASS, and JaCoCo at 80% or more.

- [ ] **Step 5: Commit**

```bash
git commit -am "feat(scorer): export decisions, model versions, the decide stage, dedupe eviction and Kafka client metrics"
```

### Task 2: registry-api `/metrics`, the Pushgateway and Prometheus

**Files:**
- Modify: `py/registry_api/pyproject.toml`, `py/registry_api/src/registry_api/app.py`, `deploy/compose/docker-compose.yml`, `deploy/compose/prometheus/prometheus.yml`, `docs/adr/001-monorepo.md` (version table), `uv.lock`
- Test: `py/registry_api/tests/test_registry_api_metrics.py`

**Interfaces:**
- Produces `GET /metrics` on registry-api, in Prometheus text format. Each scrape runs two short queries in a fresh session and exports:
  - `railguard_open_findings{severity}`, one sample for every `Severity` member, 0 when there are none;
  - `railguard_lifecycle_outbox_pending`;
  - `railguard_inventory_up`.

  If the queries fail, it exports `railguard_inventory_up 0` and still answers 200. Use a `prometheus_client` custom collector on a registry of its own.
- Produces compose service `pushgateway`: image `prom/pushgateway:v1.11.5@sha256:<digest from docker pull>`, port `127.0.0.1:9091:9091`, memory limit 64m, and a healthcheck on `/-/healthy`.
- Prometheus: `scrape_interval: 5s`, and jobs `scorer` (unchanged), `registry-api` (`registry-api:8081`, `/metrics`) and `pushgateway` (`pushgateway:9091`, `honor_labels: true`).

- [ ] **Step 1: Write the failing tests** with the `api` and `session` fixtures `test_registry_api_models.py` uses, and an inventory helper that adds findings.

```python
def test_metrics_count_open_findings_by_severity(api, session, registered) -> None:
    add_finding(session, registered, Severity.HIGH)
    add_finding(session, registered, Severity.LOW)
    add_finding(session, registered, Severity.HIGH, status=FindingStatus.CLOSED)
    body = api.get("/metrics").text
    assert 'railguard_open_findings{severity="HIGH"} 1.0' in body
    assert 'railguard_open_findings{severity="LOW"} 1.0' in body
    assert 'railguard_open_findings{severity="MEDIUM"} 0.0' in body
    assert "railguard_inventory_up 1.0" in body

def test_metrics_count_unpublished_outbox_rows(api, session, champion_v1) -> None:
    assert "railguard_lifecycle_outbox_pending 1.0" in api.get("/metrics").text  # champion_v1's event

def test_metrics_answer_while_the_inventory_is_down(unmigrated_api) -> None:
    response = unmigrated_api.get("/metrics")
    assert response.status_code == 200
    assert "railguard_inventory_up 0.0" in response.text
```

(Match the outbox count to whatever the fixture actually leaves unpublished.)

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/registry_api/tests/test_registry_api_metrics.py -q`
Expected: FAIL with 404 on `/metrics`.

- [ ] **Step 3: Implement** the endpoint, the dependency (`prometheus-client==0.26.0` in `registry_api`, then `uv lock`), the compose service, the scrape config and the ADR-001 rows.

- [ ] **Step 4: Verify**

Run: `uv run pytest py/registry_api -q --cov=registry_api`, then `make up`, then `curl -s 127.0.0.1:9090/api/v1/targets | uv run python -c "import json,sys; print(sorted((t['labels']['job'], t['health']) for t in json.load(sys.stdin)['data']['activeTargets']))"`
Expected: tests pass, with `registry_api` coverage at 85% or more. Targets: `[('pushgateway', 'up'), ('registry-api', 'up'), ('scorer', 'up')]`.

- [ ] **Step 5: Commit**

```bash
git commit -am "feat(registry): expose /metrics, and add a Pushgateway and 5 s scrapes of every service"
```

### Task 3: The two dashboards

**Files:**
- Modify: `deploy/compose/grafana/dashboards/railguard-runtime.json`
- Create: `deploy/compose/grafana/dashboards/railguard-model-health.json`, `py/rg_sim/tests/test_rg_sim_dashboards.py`

**Interfaces:**
- Consumes the metric table.
- Produces two dashboards, `railguard-runtime` and `railguard-model-health`. Both have a 5 s refresh and the provisioned Prometheus datasource on every panel.
  - **Runtime panels:**
    - "Synthetic data" (the text panel kept);
    - "Input rate" (`railguard_stage_seconds_count{stage="parse"}`);
    - "Decisions by outcome";
    - "End-to-end latency" (p50, p95, p99 from `rg_load_e2e_latency_seconds_bucket`);
    - "Stage timers (p99)";
    - "DLQ rate";
    - "Duplicates dropped";
    - "Model version in use";
    - "Rules-only mode";
    - "Consumer lag".
  - **Model-health panels:**
    - a text panel: "**Synthetic data.** Portfolio project. Not a real bank system. PSI, CSI and early recall arrive with M8's monitor." (D8);
    - "Hold rate";
    - "Open findings by severity";
    - "Champion and shadow";
    - "Models refused".

- [ ] **Step 1: Write the failing tests**

```python
DASHBOARDS = Path("deploy/compose/grafana/dashboards")
KNOWN = {...}  # the metric table's names, plus _bucket, _count and _sum for the two histograms

@pytest.mark.parametrize("uid", ["railguard-runtime", "railguard-model-health"])
def test_dashboard_says_synthetic_data(uid: str) -> None:
    assert any("Synthetic data" in p.get("options", {}).get("content", "") for p in panels(uid))

def test_runtime_dashboard_has_every_spec_panel() -> None:
    assert {"Input rate", "Decisions by outcome", "End-to-end latency", "Stage timers (p99)", "DLQ rate",
            "Duplicates dropped", "Model version in use", "Rules-only mode", "Consumer lag"} <= titles("railguard-runtime")

def test_model_health_dashboard_has_the_panels_m7_can_fill() -> None:
    assert {"Hold rate", "Open findings by severity", "Champion and shadow", "Models refused"} <= titles("railguard-model-health")

@pytest.mark.parametrize("uid", ["railguard-runtime", "railguard-model-health"])
def test_dashboard_queries_use_known_metrics(uid: str) -> None:
    for expr in exprs(uid):
        assert set(re.findall(r"\b(?:railguard|rg_load|kafka)_[a-z_]+", expr)) <= KNOWN, expr
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_sim/tests/test_rg_sim_dashboards.py -q`
Expected: FAIL, because the model-health file is missing and the runtime panels don't exist yet.

- [ ] **Step 3: Write both JSON files.** Use stat panels for the version, rules-only and findings panels, and time series for the rest. Use 30 s rate windows, and 5 m for the hold rate.

- [ ] **Step 4: Verify**

Run: the tests, then `make up` and `curl -sf -u admin:$GRAFANA_ADMIN_PASSWORD 127.0.0.1:3000/api/dashboards/uid/railguard-model-health` (or however `demo-m0.sh` authenticates).
Expected: tests pass; the API returns 200 for both uids.

- [ ] **Step 5: Commit**

```bash
git commit -am "feat(grafana): fill the runtime dashboard and add the model health dashboard"
```

### Task 4: Replay for load profiles

**Files:**
- Modify: `py/rg_sim/src/rg_sim/replay.py`, `py/rg_sim/src/rg_sim/cli.py`
- Test: `py/rg_sim/tests/test_rg_sim_replay.py`

**Interfaces:** existing callers, including `scripts/measure-m4.py`, keep working unchanged.
- `load_run(run_dir: Path, from_day: int | None = None, to_day: int | None = None) -> Run`: reads only those days' payments and labels. Use a lazy `scan_parquet` and a filter, so a 3-day full-world slice never loads the other 117 days.
- `day_counts(run_dir: Path) -> dict[int, int]`: payments per sim-day (day 1 is the first), reading only `created_at`.
- `plan_schedule(event_ms, speed, rate, *, rate_step: float | None = None, step_s: float | None = None, max_rate: float | None = None) -> NDArray[float64]`: with `rate_step`, step k covers `[k*step_s, (k+1)*step_s)` at rate `min(rate + k*rate_step, max_rate)`. Stepping requires `speed=None` and raises `ValueError` otherwise.
- `replay(...)` adds the keyword arguments below. Payments whose schedule time is at least `duration_s` aren't sent.

  | Argument | Type, default |
  | --- | --- |
  | `duration_s` | `float \| None = None` |
  | `run_id` | `str \| None = None` (the `rg-run-id` header; defaults to the manifest's) |
  | `rate_step`, `step_s`, `max_rate` | as `plan_schedule`'s |
  | `max_behind_s` | `float \| None = None` |
  | `stop` | `Callable[[], bool] \| None = None`, checked every 256 sends |
  | `on_start` | `Callable[[int], None] \| None = None`, called once with the host wall-clock ms of schedule time 0 |
  | `labels` | `bool = True`; `False` sends payments only, so a load profile's rate is payments per second |

  The result gains these fields:

  | Field | Meaning |
  | --- | --- |
  | `run_id` | the header value used |
  | `started_wall_ms` | host wall-clock ms of schedule time 0 |
  | `elapsed_s` | wall time from the first send to the last |
  | `achieved_rate` | payments sent per second |
  | `max_behind_s` | the most the sender fell behind its schedule |
  | `last_day` | sim-day of the last payment sent, or `None` |
  | `stopped_by` | `"end"`, `"duration"`, `"signal"` or `"driver"` |
- CLI `rg-sim replay` gains `--duration` (`90`, `120s` or `10m`), `--run-id`, `--rate-step`, `--step-every` (seconds), `--max-rate`, `--max-behind` and `--no-labels`.

- [ ] **Step 1: Write the failing tests.** Fake the producer the way the file's existing tests do.

```python
def test_step_schedule_adds_rate_every_step() -> None:
    t = plan_schedule(np.zeros(1500, dtype=np.int64), None, 250, rate_step=250, step_s=2)
    assert t[499] == pytest.approx(1.996) and t[500] == pytest.approx(2.0)
    assert t[1499] == pytest.approx(3.998)
    assert np.allclose(np.diff(t[500:1500]), 1 / 500)

def test_step_schedule_caps_at_max_rate() -> None:
    t = plan_schedule(np.zeros(3000, dtype=np.int64), None, 250, rate_step=250, step_s=2, max_rate=500)
    assert np.allclose(np.diff(t[1500:]), 1 / 500)

def test_step_schedule_needs_max_speed() -> None:
    with pytest.raises(ValueError):
        plan_schedule(np.arange(5, dtype=np.int64), 60.0, 250, rate_step=250, step_s=2)

def test_duration_stops_sending(fake_sender) -> None:
    result = replay(run, "x", speed=None, rate=1000, duration_s=0.05)
    assert result["produced"] == 50 and result["stopped_by"] == "duration"

def test_stop_signal_ends_the_replay(fake_sender) -> None:
    calls = iter(range(10**9))
    result = replay(run, "x", speed=None, rate=None, stop=lambda: next(calls) >= 1)
    assert result["stopped_by"] == "signal" and result["produced"] <= 512

def test_falling_behind_stops_the_replay(slow_fake_sender) -> None:  # 2 ms per send at a 2,000/s schedule
    result = replay(run, "x", speed=None, rate=2000, max_behind_s=0.05)
    assert result["stopped_by"] == "driver" and result["max_behind_s"] > 0.05

def test_run_id_overrides_the_header(fake_sender) -> None: ...
def test_no_labels_sends_only_payments(fake_sender) -> None: ...  # labels_produced 0, produced == selected
def test_load_run_reads_only_the_selected_days(small_run_dir) -> None: ...  # payments and labels
def test_day_counts_sum_to_the_manifest(small_run_dir) -> None: ...
def test_last_day_is_the_day_of_the_last_payment_sent(fake_sender) -> None: ...
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_sim/tests/test_rg_sim_replay.py -q`
Expected: the new tests FAIL with unexpected keyword arguments; the old ones pass.

- [ ] **Step 3: Implement.** For the stepped schedule, use `searchsorted` on the cumulative step counts, not a Python loop. Track the lag as `(monotonic() - started) - schedule[i]` just before each send.

- [ ] **Step 4: Verify**

Run: `uv run pytest py/rg_sim -q`, then `/usr/bin/time -l uv run python -c "from pathlib import Path; from rg_sim.replay import load_run; print(load_run(Path('data/runs/full'), 10, 12).payments.height)"`
Expected: all tests pass. About 575,000 rows (3 full-world days), with maximum resident set size under 2 GB. Log the number in the task report.

- [ ] **Step 5: Commit**

```bash
git commit -am "feat(sim): replay selected days lazily, with a duration, stepped rates, a run id and a behind-schedule limit"
```

### Task 5: The live collector

**Files:**
- Modify: `py/rg_sim/src/rg_sim/collect.py`, `py/rg_sim/pyproject.toml` (`prometheus-client==0.26.0`), `scripts/e2e.sh` (drop `latency_ms` from its printout), `uv.lock`
- Test: `py/rg_sim/tests/test_rg_sim_collect.py` (new)

**Interfaces:**
- `class LatencyBook` (pure; holds what one run received):
  - `__init__(step_s: float | None = None, step_rates: Sequence[float] = ())`
  - `start(wall_ms: int) -> None`: schedule time 0 on the host clock.
  - `add(uetr: str, sent_ms: int, receipt_ms: int, label: str) -> None`: `label` is the model version, or `"rules_only"`.
  - `judge(k: int, now_ms: int, threshold_ms: float) -> bool | None`: `None` until `now_ms` passes the end of step k plus `threshold_ms`. After that it returns `True` when the step failed (D6, where step k's expected count is `round(step_rates[k] * step_s)`), and `False` when it passed.
  - `summary() -> dict[str, Any]`, with these keys:

    | Key | Contents |
    | --- | --- |
    | `decisions` | decisions received |
    | `unique_uetrs` | distinct UETRs among them |
    | `duplicate_decisions` | `decisions` minus `unique_uetrs` |
    | `by_label` | decisions per model version or `rules_only` |
    | `latency_ms` | `count`, `p50`, `p90`, `p95`, `p99`, `p999`, `max` and `histogram` (`{ms: count}`) |
    | `steps` | one entry per step: `{rate, expected, received, p50, p99, verdict}`, where `verdict` is `passed`, `failed`, `partial` or `unjudged` |
    | `knee_rate` | the highest rate whose step passed before the first failure |
- `class LiveCollector` (the parent side; a context manager):
  - `__init__(bootstrap: str, run_id: str, *, step_s=None, step_rates=(), stop_p99_ms=None, push_url: str | None = "127.0.0.1:9091")`
  - `__enter__`: starts a `spawn` child process and returns once the child has assigned every partition of `payments.decisions.v1` and `payments.dlq.v1` at their current end, which may take up to 30 s.
  - `mark_start(wall_ms: int) -> None`: pass it as replay's `on_start`.
  - `should_stop() -> bool`: pass it as replay's `stop`. It turns true once the child judges a step failed.
  - `finish(expect: int, idle_s: float, timeout_s: float) -> dict[str, Any]`: returns the `LatencyBook` summary, plus `dlq_total`, `dlq_by_code`, `lost` (`expect` minus `unique_uetrs`) and `timed_out`.
  - `__exit__`: stops the child and deletes the Pushgateway group, even after an error.
- The child consumes `read_committed` and stamps receipt with `time.time_ns() // 1_000_000` as each batch returns. It skips records whose `rg-run-id` isn't the run's, and pushes the D3 histogram every 5 s.
- `summarise()`, the after-the-fact counter behind `rg-load collect`, no longer returns `latency_ms`.

- [ ] **Step 1: Write the failing tests**

```python
def test_latency_is_receipt_minus_sent() -> None:
    book = LatencyBook(); book.start(1_000)
    book.add("u1", sent_ms=1_000, receipt_ms=1_042, label="7")
    assert book.summary()["latency_ms"]["p50"] == 42

def test_percentiles_are_exact_nearest_rank() -> None:
    book = LatencyBook(); book.start(0)
    for i in range(1, 1001):
        book.add(f"u{i}", sent_ms=0, receipt_ms=i, label="rules_only")
    lat = book.summary()["latency_ms"]
    assert (lat["p50"], lat["p99"], lat["max"]) == (500, 990, 1000)

def test_counts_duplicates_by_uetr() -> None: ...  # u1 twice: duplicate_decisions 1, unique_uetrs 1
def test_histogram_is_counts_per_ms() -> None: ...  # latencies 5, 5, 7 → {5: 2, 7: 1}

def test_unreceived_payments_count_as_slow() -> None:
    book = LatencyBook(step_s=1.0, step_rates=[100]); book.start(0)
    for i in range(98):  # 98 of 100 arrive, all in 5 ms
        book.add(f"u{i}", sent_ms=i * 10, receipt_ms=i * 10 + 5, label="rules_only")
    assert book.judge(0, now_ms=1_100, threshold_ms=250) is None
    assert book.judge(0, now_ms=1_250, threshold_ms=250) is True

def test_a_step_passes_when_its_p99_is_under_the_threshold() -> None: ...  # 100 of 100 in 5 ms → False
def test_knee_is_the_last_step_that_passed() -> None: ...  # steps 250 and 500 pass, 750 fails → 500
def test_push_failure_does_not_stop_collection(monkeypatch) -> None: ...  # push_to_gateway raises; collection continues; one warning
def test_after_the_fact_summary_has_no_latency() -> None:
    assert "latency_ms" not in summarise([], [], None)
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_sim/tests/test_rg_sim_collect.py -q`
Expected: FAIL; `LatencyBook` doesn't exist.

- [ ] **Step 3: Implement.** Keep latencies, sent times and step indexes in `array.array` buffers, not per-record dicts.

- [ ] **Step 4: Verify against the stack**

Run `make up`, generate a dev world with a fresh seed, then this script, with `SEED` set to that seed:

```bash
uv run python - <<'PY'
from pathlib import Path
from rg_sim.collect import LiveCollector
from rg_sim.replay import load_run, replay

run = load_run(Path("data/runs/t5-SEED"), 1, 1)
with LiveCollector("127.0.0.1:9094", "t5-check") as c:
    r = replay(run, "127.0.0.1:9094", speed=None, rate=200, duration_s=10, run_id="t5-check",
               labels=False, on_start=c.mark_start)
    s = c.finish(r["produced"], idle_s=10, timeout_s=120)
print(r["produced"], s["lost"], s["duplicate_decisions"], s["latency_ms"]["p50"], s["latency_ms"]["p99"])
PY
```

Expected: 2,000 produced, 0 lost, 0 duplicates, and a positive p50. Then run `uv run pytest py/rg_sim -q --cov=rg_sim` and `make e2e`. Expected: tests pass with `rg_sim` coverage at 85% or more; e2e reports every check ok.

- [ ] **Step 5: Commit**

```bash
git commit -am "feat(load): time decisions on the host clock in a live collector that judges steps and pushes a histogram"
```

### Task 6: `rg-load run`, `hwinfo`, results and `make load`

**Files:**
- Create: `py/rg_sim/src/rg_sim/bench.py`, `py/rg_sim/src/rg_sim/hwinfo.py`, `py/rg_sim/tests/test_rg_sim_bench.py`, `py/rg_sim/tests/test_rg_sim_hwinfo.py`, `bench/README.md` (the prose and empty result markers; Task 9 fills the table)
- Modify: `py/rg_sim/src/rg_sim/cli.py`, `Makefile`

**Interfaces:**
- `Profile` (a frozen dataclass): `name`, `rate`, `duration_s`, `rate_step=None`, `step_s=None`, `max_rate=None`, `stop_p99_ms=None`, `max_behind_s=None`, `repeat=3`. `PROFILES` holds D5's five profiles. For `step`, `duration_s` is 20 × 120 s, the time to reach the cap.
- `needed_payments(profile: Profile) -> int`: the most payments one run can send.
- `DayCursor(day_counts: Mapping[int, int], first_day: int = 1)`:
  - `take(n: int) -> tuple[int, int]`: the smallest consecutive day range from the cursor holding at least n payments. Raises `WorldTooSmall` if the world can't supply it.
  - `advance_past(day: int) -> None`.
- `hwinfo() -> dict[str, Any]`:
  - **Fields:**
    - `cpu_model`;
    - `physical_cores` and `logical_cores`;
    - `ram_bytes`;
    - `os`;
    - `docker`: `{ncpu, mem_bytes, server_version}`;
    - `scorer_java`: the first line of `java -version` inside the scorer container;
    - `python`;
    - `power_source`: from `pmset -g batt`;
    - `thermal`: `pmset -g therm`'s output.
  - **Failures:** a probe that fails gives `None`, never an exception.
  - **Privacy:** no hostname, user or serial.
- `run_profile(profile: Profile, world: Path, cursor: DayCursor, *, bootstrap: str, prometheus: str = "http://127.0.0.1:9090", push_url: str | None = "127.0.0.1:9091") -> dict[str, Any]`:
  - Runs one repetition. It takes days from the cursor, opens a `LiveCollector`, replays with the profile's pacing (passing `labels=False`, `stop=collector.should_stop`, `on_start=collector.mark_start` and `run_id=<world run_id>-<profile>-<n>`), finishes, then advances the cursor past `last_day`.
  - Snapshots Prometheus over the run's window:

    | Key | Contents |
    | --- | --- |
    | `in_service_p99_ms` | the `decide` stage |
    | `stage_p99_ms` | per stage |
    | `dedupe` | `{eviction_p99_ms, eviction_max_ms, scans, entries}` |
    | `consumer_lag_max` | the most the scorer's consumers lagged |
  - **Returned fields:** the collector summary, the replay's pacing fields, `from_day` and `to_day`, `power_source`, `thermal_before`, `thermal_after`, and two flags:
    - `driver_limited`: true when `achieved_rate` is below 98% of the target, or the replay stopped because it fell behind;
    - `stop_reason`, from D6.
- `results_path(out: Path, profile: str, commit: str, day: date) -> Path`: `<out>/<YYYY-MM-DD>-<commit7>-<profile>.json`.
- **A results file** holds:

  | Key | Contents |
  | --- | --- |
  | `synthetic_data` | "Synthetic data. Measured on one laptop; not a production claim." |
  | `profile` | the profile's fields |
  | `commit`, `dirty`, `date` | where and when it ran |
  | `hardware` | `hwinfo()` |
  | `world` | `{run_id, path}` |
  | `settings` | `{partitions, stream_threads, commit_interval_ms, reorder_grace_ms, fetch_max_wait_ms}`: partitions from Kafka metadata, the rest from `application.yaml` |
  | `allow_battery` | whether the battery check was skipped |
  | `runs` | one entry per repetition |
  | `median_run` | the index of D5's median run |
  | `spread` | `{p50_ms, p99_ms, achieved_rate}` as `[min, max]`, plus `knee_rate` for `step` |
- `render_table(results: Sequence[dict[str, Any]]) -> str`, and `update_readme(readme: Path, table: str) -> None`, which replaces the text between `<!-- results:start -->` and `<!-- results:end -->`.
- **CLI:**
  - `rg-load run --world PATH --profile NAME [--profile NAME ...] [--repeat N] [--from-day D] [--out bench/results] [--allow-battery]`: one cursor across all the profiles given.
  - `rg-load summary --results bench/results --readme bench/README.md`.
  - `rg-load hwinfo`.
- **Makefile:**
  - `kafka-reset`: prints a notice, then removes the `kafka`, `kafka-init` and `scorer` containers and the `railguard_kafka-data` and `railguard_scorer-state` volumes. Run `make up` after it.
  - `load: kafka-reset up`: generates `data/runs/full` from `sim/configs/full.yaml` if its `manifest.json` is missing, then runs `rg-load run` with the three spec profiles, then `rg-load summary`.

- [ ] **Step 1: Write the failing tests** with fake replay and collector seams.

```python
def test_cursor_hands_out_consecutive_days() -> None:
    cursor = DayCursor({1: 100, 2: 100, 3: 100, 4: 100})
    assert cursor.take(150) == (1, 2)
    cursor.advance_past(2)
    assert cursor.take(50) == (3, 3)

def test_day_cursor_never_reuses_a_day() -> None: ...  # after advance_past(2), every take starts at 3 or later
def test_refuses_a_world_too_small_for_the_profiles() -> None:
    with pytest.raises(WorldTooSmall):
        DayCursor({1: 100}).take(101)

def test_needed_payments_for_the_step_profile() -> None:
    assert needed_payments(PROFILES["step"]) == 250 * 120 * sum(range(1, 21))  # 6,300,000

def test_steady_median_is_the_middle_p99_and_spread_is_min_max() -> None: ...  # p99s 120, 90, 300 → median 120, spread [90, 300]
def test_step_median_is_the_middle_knee() -> None: ...
def test_runner_names_the_driver_limit(fake_replay) -> None: ...  # stopped_by "driver" at step 9 → stop_reason "driver", knee = step 8's rate
def test_refuses_on_battery_unless_allowed(monkeypatch) -> None: ...  # exit 1 with a message; --allow-battery runs and records it
def test_results_file_name() -> None:
    assert results_path(Path("b"), "steady-1000", "abc1234def", date(2026, 12, 9)).name == "2026-12-09-abc1234-steady-1000.json"
def test_results_name_hardware_profile_and_commit(fake_run) -> None: ...
def test_readme_table_is_replaced_between_markers(tmp_path) -> None: ...  # text outside the markers survives

def test_hwinfo_never_raises_when_probes_fail(monkeypatch) -> None: ...  # subprocess.run raises → None fields
def test_hwinfo_records_no_hostname_or_user() -> None:
    text = json.dumps(hwinfo())
    assert socket.gethostname() not in text and getpass.getuser() not in text
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_sim/tests/test_rg_sim_bench.py py/rg_sim/tests/test_rg_sim_hwinfo.py -q`
Expected: FAIL; the modules don't exist.

- [ ] **Step 3: Implement.** Query Prometheus over HTTP with `urllib.request` (`/api/v1/query` with `time=<run end>` and `increase(...[<run length>s])`); add no HTTP library. Print a short table at the end of `rg-load run`.

- [ ] **Step 4: Verify**

Run: the tests, `uv run pytest py/rg_sim -q --cov=rg_sim`, then `make kafka-reset up`, generate a fresh-seed dev world and run `uv run rg-load run --world <it> --profile demo --out bench/tmp`.
Expected: tests pass with coverage at 85% or more. The demo run prints 120,000 produced, 0 lost and 0 duplicates, plus its latency percentiles and in-service p99. `bench/tmp/` holds its results file, which `git status` ignores.

- [ ] **Step 5: Commit**

```bash
git commit -am "feat(load): add rg-load run, summary and hwinfo, the load profiles, make load and make kafka-reset"
```

### Task 7: The kill test

**Files:**
- Create: `scripts/e2e-kill.sh`
- Modify: `Makefile` (`e2e-kill: inventory-reset up`), `py/rg_sim/src/rg_sim/collect.py` (`_gaps` gains `first_decided_at_wall` and `last_decided_at_wall`), `.github/workflows/e2e.yml` (the nightly job runs `make e2e-kill` after `make e2e`)
- Test: `py/rg_sim/tests/test_rg_sim_collect.py` gains `test_gaps_report_the_first_and_last_decision`.

**Interfaces:** `scripts/e2e-kill.sh` exits non-zero on any failed check, prints every check as `ok` or `FAIL`, and labels its output as synthetic data.

- [ ] **Step 1: Write the failing collector test**, run it, and watch it fail on the missing keys. Then add the two keys.

- [ ] **Step 2: Write the script**

1. Generate a dev world with a fresh seed into `data/runs/e2e-kill-<seed>`.
2. Note the scorer container's `StartedAt`.
3. Replay days 1 to 3 at 1,000/s in the background. Clean up with an exit trap, as `demo-m6.sh` does.
4. Sleep 20 s. Check with `kill -0` that the replay is still running, record `kill_ms`, then `docker kill` the scorer (SIGKILL).
5. Sleep 5 s, run `$(COMPOSE) up -d --wait scorer`, and record `restart_ms`.
6. Wait for the replay, then run `rg-load collect --run-id <run> --expect <produced> --idle 20 --timeout 900`.
7. Check:
   - lost is 0;
   - duplicate decisions are 0;
   - DLQ is 0;
   - the collect didn't time out;
   - `StartedAt` changed;
   - `first_decided_at_wall < kill_ms` and `last_decided_at_wall > restart_ms`.

   The VM's clock skew is tens of milliseconds against margins of seconds.
8. Print `max_gap_ms` as the outage seen from the decisions.

- [ ] **Step 3: Run it**

Run: `make e2e-kill`
Expected: every check `ok`, in about 4 minutes. Put the output in the task report.

- [ ] **Step 4: Commit**

```bash
git add scripts/e2e-kill.sh && git commit -am "test(e2e): kill the scorer mid-replay and prove no lost or duplicate decisions"
```

### Task 8: The latency sweep and the scorer's defaults

**Files:**
- Create: `scripts/latency-sweep.py`, `bench/results/<date>-<commit7>-latency-sweep.json`
- Modify: `java/scorer/src/main/resources/application.yaml` (the chosen defaults), `docs/adr/010-two-hop-topology.md` and `docs/adr/008-exactly-once-and-uetr-dedupe.md` (the sweep table and the decision), `PROGRESS.md` (Open 9)

**Interfaces:**
- Consumes `make kafka-reset`, `rg-load run --profile sweep`, `scripts/measure-m4.py partitions`, and the knobs `scorer.reorder.grace-ms`, `scorer.streams.commit-interval-ms` and `scorer.streams.fetch-max-wait-ms`, set through environment variables in a compose override file under `bench/tmp/`. Confirm the relaxed-binding names before using them.

| Setting | Grace (ms) | Commit (ms) | `fetch.max.wait.ms` |
| --- | --- | --- | --- |
| A (current) | 100 | 10 | 500 |
| B | 50 | 10 | 500 |
| C | 30 | 10 | 500 |
| D | 20 | 10 | 500 |
| E (no wait, the floor) | 0 | 10 | 500 |
| F | the best of B to D | 10 | 50 |

- [ ] **Step 1: Write the sweep script.** For each setting:
  1. `make kafka-reset up`, with the override file.
  2. The 6-partition mismatch rate on the 50,000-payment slice, from `measure-m4.py partitions`, which needs empty scorer state.
  3. `rg-load run --profile sweep` on one dev world. Generate that world once for all settings, with a seed different from the parity fixture's, so its UETRs never collide with the slice.

  Write every setting's mismatch rate, p50, p95, p99, max, achieved rate and in-service p99 to the results file, with `hwinfo()` and the commit. Check that grace 0 means "no wait" in `ReorderBuffer`; if it doesn't, record what E measured instead.

- [ ] **Step 2: Run it** under the measurement conditions, with the laptop plugged in and idle: `caffeinate -i uv run python scripts/latency-sweep.py`
Expected: about 45 minutes, and one results file with six rows.

- [ ] **Step 3: Choose** the setting with the lowest p99 among those under 0.1% mismatch; on a tie, take the lower mismatch. Make it the default in `application.yaml`. Add the table and the reasoning to ADR-010, and the commit-interval line to ADR-008. Update Open 9 with the real numbers. If p99 is still over 100 ms, say so plainly in Open 9 and the task report; the controller tells Anirud.

- [ ] **Step 4: Verify**

Run: `make java-test`, then `make kafka-reset up e2e-kill`.
Expected: PASS with the new defaults.

- [ ] **Step 5: Commit**

```bash
git add scripts/latency-sweep.py bench/results/*latency-sweep.json
git commit -am "perf(scorer): set the reorder grace and consumer settings from the M7 latency sweep"
```

### Task 9: The load profiles

**Files:**
- Create: `bench/results/<date>-<commit7>-{steady-500,steady-1000,step}.json`
- Modify: `bench/README.md` (the generated table), `PROGRESS.md` (Open 2, 9 and 10)

- [ ] **Step 1: Make sure a champion is loaded.** If `curl -s 127.0.0.1:8080/actuator/prometheus | grep 'railguard_model_version{slot="champion"'` reads 0, serve the newest artifact with `model.joblib` through the gate: `scripts/serve-model.sh <N>` (about 4 minutes and 9 GB).

- [ ] **Step 2: Run the profiles** under the measurement conditions: `caffeinate -i make load 2>&1 | tee bench/tmp/load.log`
Expected: about 3 hours; three results files, each with three runs, hardware info and a median. If the runner refuses because of the battery, stop and report it.

- [ ] **Step 3: Read the numbers.** Check each run's `driver_limited`, `stop_reason` and thermal fields. Then update PROGRESS:
  - **Open 2:** dedupe eviction p99, max and entries at full-world scale.
  - **Open 9:** `steady-1000`'s median p99 against the 100 ms target, met or missed.
  - **Open 10:** the sustained rates, and the step test's knee and which limit set it.

  Each number names the profile, the commit and "Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB".

- [ ] **Step 4: Commit**

```bash
git add bench/results/*.json bench/README.md PROGRESS.md
git commit -m "bench: record the three M7 load profiles on the dev laptop"
```

### Task 10: `demo-m7`, the ADRs, PROGRESS and the clean clone

**Files:**
- Create: `scripts/demo-m7.sh`, `docs/adr/013-load-measurement.md`, `docs/adr/003-kafka-streams.md` (spec §4.4 requires it, and it's missing)
- Modify: `Makefile` (`demo-m7: up`), `README.md` (load testing and a link to `bench/README.md`), `bench/README.md` (prose), `PROGRESS.md` (the M7 entry)

**Interfaces:** `demo-m7.sh` exits non-zero on any failed check and labels its output as synthetic data.

- [ ] **Step 1: Write `demo-m7.sh`:**
  1. Generate a fresh-seed dev world.
  2. Open the runtime dashboard (`open http://127.0.0.1:3000/d/railguard-runtime`, unless `CI` is set).
  3. Run `rg-load run --world <it> --profile demo --out bench/tmp`.
  4. Print the latency summary next to §9.7's targets, each marked `met` or `missed`, and the lost and duplicate counts.
  5. Assert 0 lost and 0 duplicates.
  6. For each runtime panel, run the first query in the dashboard JSON against Prometheus and assert that it returned data. "DLQ rate" and "Duplicates dropped" are exempt, because a clean run has none.

- [ ] **Step 2: Write the docs** with deslop-writing.
  - **ADR-013:** Context, Decision, Alternatives and Consequences, covering D1 to D7 and D10.
  - **ADR-003:** Kafka Streams inside the scorer rather than Flink, per spec §4.4.
  - **`bench/README.md`:** what each profile does; how to run it (`make load`, plugged in and idle); how latency is measured (D1); the hardware; and the claim rules from §15.2.
  - **PROGRESS:** the M7 entry in §2.2's format:
    - every number from Tasks 8 and 9 with its file;
    - the targets met or missed;
    - Stubs in place: none;
    - D8's M8 panels under Open.

- [ ] **Step 3: Run the checks on this checkout**

Run: `make check test`, `make e2e`, `make e2e-kill`, `make demo-m7`, then `make demo-m6` (its replay and collector changed underneath it).
Expected: all pass. Log Python and Java test counts and coverage.

- [ ] **Step 4: Run the clean clone.** Run `make down`, clone this branch to a fresh folder under `$HOME`, and run `caffeinate -i make bootstrap up demo-m7` there. Paste the output into PROGRESS, then `make down` there and delete the clone.
Expected: exit 0, with 0 lost and 0 duplicates.

- [ ] **Step 5: Commit**

```bash
git add scripts/demo-m7.sh docs/adr/013-load-measurement.md docs/adr/003-kafka-streams.md
git commit -am "docs: record M7's demo, load results, measurement decisions and ADR-003"
```
