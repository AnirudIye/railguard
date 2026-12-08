# Railguard M6 (approval gate and registry) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The scorer serves only models the second line approved. `rg-wb promote` records a deployment and a lifecycle event. registry-api serves the champion and the shadow from the inventory and publishes those events. The scorer fetches each model through registry-api, recomputes its sha256, checks its status, runs the golden smoke test and swaps it in with no gap in decisions. It refuses anything else, and with no approved champion it decides by rules alone. The file model source is gone, so "Stubs in place" is empty. `make demo-m6` shows all of it.

**Architecture:**
- **Inventory:** migration 0002 adds `deployments` (spec §10.3), a `lifecycle_events` outbox and `shadow_comparisons` (D1, D2).
- **Workbench:** `rg-wb promote`, `retire` and a minimal `compare-shadow` (roadmap G3). Each writes its inventory rows, its audit rows and its outbox events in one transaction.
- **registry-api:** FastAPI endpoints over the inventory and the object store, plus a publisher thread that moves outbox rows to `models.lifecycle.v1` (D1).
- **Scorer:** a `registry` package with `RegistryClient`, `ArtifactVerifier`, `ModelSync` and `LifecycleListener`. Events only trigger a sync; registry-api is the source of truth (D4).
- **Collector:** `rg-load collect` gains the decision-gap report (roadmap G10).

**Tech Stack:** Python 3.12 and Java 21, as before. One new Python dependency edge: `confluent-kafka==2.16.2` (already pinned in `rg_sim`) for `registry_api` and `rg_wb`. No new Java library: `java.net.http.HttpClient`, Jackson and `kafka-clients` are already on the classpath.

**Spec:** `RAILGUARD_SPEC.md`:
- §4.1 and §4.3 (the approval gate, steps 4 to 6)
- §6.1 and §6.2 (`models.lifecycle.v1`, `lifecycle_event.v1`)
- §9.1 and §9.4 (the scorer's registry package, model holder and hot swap)
- §10.2 to §10.5 (`promote`, `retire`, `compare-shadow`, `deployments`, the status machine, shadow days per tier)
- §11.4 (shadow and promotion), §13.1 (the gate tests in `make e2e`), §14 M6

Read it with the roadmap (`docs/superpowers/plans/2026-11-30-railguard.md`): its M6 section, gaps G3 and G10, and Review Focus 3.

## Global Constraints

Everything in the roadmap's and M1 to M5's Global Constraints still applies.

- **Branch and merge.** Work on `m6-registry`. Merge locally with `git merge --no-ff`, push only when Anirud asks, and add no AI attribution. Author and commit with the identity already in this repo's git config; don't change it.
- **Dependencies.** Python packages from PyPI only, pinned `==` and recorded in ADR-001's version table. No new Java library.
- **Feature spec v1 is frozen.** Thresholds, tier rules and `features.v1.yaml` stay as they are (spec §2.6).
- **Ports.** No new host port. registry-api keeps `127.0.0.1:8081`.
- **Ground truth (G8).** No new module may mention `gt_`.
- **Honesty.** Every report and printout carries "Synthetic data. Portfolio project. Not a real bank model." Never "E-23 compliant"; write "modelled on OSFI E-23's expectations".
- **Earlier demos keep working.** `make demo-m2`, `demo-m3`, `demo-m4`, `demo-m5` and `e2e` must pass. `demo-m4` changes from a model folder to the gate (D8).
- **Memory.** One heavy job at a time. Training and a full-world validation each peak near 9 GB. Run long commands under `caffeinate -i`.
- **Coverage.** At least 85% of lines in `rg_wb`, `rg_common`, `rg_train` and `registry_api`; the scorer stays at 80% or more (JaCoCo). Log the numbers.
- **Clean clone.** M6 ends with `make bootstrap` then `make demo-m6` in a fresh clone, with the output pasted into PROGRESS. Stop this checkout's stack first: both use compose project `railguard`.

## Decisions taken in this plan

PROGRESS records all of these. ADR-007 and ADR-012 are written in Task 10.

**D1. Lifecycle events go through an outbox.** Spec §4.3 says `rg-wb promote` publishes the event, and §4.1 and §6.1 say registry-api publishes it on the workbench's behalf. `promote` and `retire` insert a `lifecycle_events` row in the same transaction as the deployment change. A publisher thread in registry-api sends unpublished rows to `models.lifecycle.v1` in id order and then sets `published_at`. So an event exists exactly when its change committed, and `rg-wb` needs no Kafka producer. Delivery is at least once; D4 makes duplicates harmless. `lifecycle_events` isn't in §10.3, so this is a deliberate deviation. *Cost if wrong:* one table and one thread.

**D2. Shadow comparisons get their own table.** Champion promotion needs "a shadow comparison report" (§4.3 step 4, §11.4). `shadow_comparisons` holds `id`, `version_id`, `champion_version_id`, `sim_days`, `metrics` (jsonb), `report_uri`, `report_sha256`, `created_by` and `created_at`. The report itself is JSON in the object store. Not in §10.3, so a deviation. *Cost if wrong:* one table.

**D3. registry-api passes artifact bytes through unverified, and the scorer is the gate.** `GET …/artifact` streams the object-store bytes as stored. The scorer recomputes sha256 and compares it with the inventory's `artifact_sha256`. One place makes the decision, and the M6 demo can show the scorer refusing a tampered artifact (§4.3 step 5). *Cost if wrong:* adding a check in registry-api.

**D4. Events trigger a sync; they carry no state.** On a lifecycle event for its model, on startup and every `scorer.model.retry` (30 s), the scorer asks registry-api for the champion and the shadow and makes its two slots match. Event order and duplicates therefore don't matter (roadmap Review Focus 3), and a missed event costs at most 30 s. The spec asks for the 30 s retry only while rules-only; running it always is the smallest code that also covers lost events.

**D5. Shadow time is counted in sim-days of shadow records.** `compare-shadow` reads `payments.shadow.v1` for the challenger and counts the distinct sim days (UTC dates of `event_time`) its records cover. Champion promotion needs a comparison whose `sim_days` is at least the tier's `shadow_days` (3 for Tier 1, 1 for Tier 2, 0 for Tier 3). `deployments.started_at` stays a wall-clock timestamp as §10.3 says. The workbench has no sim clock of its own until M8.

**D6. One shadow at a time.** `promote --mode shadow` refuses while the model has a shadow, naming it. Retire it first. *Cost if wrong:* letting promotion replace the shadow instead.

**D7. Promotion and retirement rules.**
- `promote --mode shadow`: status `APPROVED`, no open HIGH finding on the version, no current shadow (D6). Transition to `DEPLOYED`, insert a `SHADOW` deployment, event `PROMOTED_SHADOW`.
- `promote --mode champion`, normal case: the version is the current shadow; its latest comparison against the current champion has `sim_days >= shadow_days`; no open HIGH finding. End its shadow deployment (event `SHADOW_ENDED`), insert a `CHAMPION` deployment (event `PROMOTED_CHAMPION`), end the old champion's deployment and retire it (event `RETIRED`).
- `promote --mode champion`, first model: allowed from `APPROVED` with no shadow or comparison only when the model has never had a champion deployment. The audit row `promotion.first_model_exemption` records it (§4.3 step 4). A model whose champion was retired gets no second exemption.
- `retire`: from `APPROVED` or `DEPLOYED`; ends any open deployment of the version, transitions to `RETIRED`, event `RETIRED`. Retiring the champion with no successor leaves the scorer rules-only (ADR-012).
- Every check refuses the version's developer as the actor (D4 of M5).
- Closing the monitoring finding on promotion (§11.4 step 4) waits for M8's monitor.

**D8. Every demo serves models through the gate.** `scripts/serve-model.sh <N>` registers `fraud_gbm` if needed, submits `artifacts/v<N>`, validates and approves it as the validator, and promotes it to champion with the first-model exemption. `demo-m4` uses it instead of `SCORER_MODEL_DIR`, so it now includes one full-world validation (about 4 minutes, about 9 GB). `demo-m2` and `e2e` run with no champion, so the scorer is rules-only as before.

**D9. Migrations still run from the host** (M5 D12). Until the schema exists, registry-api answers the model endpoints with 503, and the publisher logs and retries. The scorer treats 503 as "registry unavailable", never as "no champion".

**D10. A planting tool simulates a bypassed write.** `scripts/plant-version.py` inserts a version, its deployment and its outbox event directly, as a write that skipped the workbench would. It can corrupt one byte of the uploaded `model.onnx`, and it writes the audit row `test.plant_version`, so the bypass is visible. The e2e gate tests use it for "a tampered artifact and an unapproved version" (§13.1), and `demo-m6` uses it for the corrupted copy (§14 M6). Never used in normal flows.

**D11. The demo's shadow lasts 3 sim-days.** §14's demo text says 1 sim-day, but Tier 1 requires 3 (§10.5) and changing that is a threshold change (roadmap G3). The demo replays three dev-world days in shadow, about 54,000 payments.

**D12. The demo's "v1b" is a retrain of the full world with a different seed.** v1 is the newest `artifacts/v<N>` with `model.joblib`; v1b is `rg-train run` on the same `run_id` and `as_of_day` with `--seed` one higher. If an artifact with the same data and a different seed already exists, the demo reuses it. Each version is validated, so the demo takes about 25 minutes and peaks near 9 GB.

## Review Focus

1. **The shadow promoted to champion.** For a moment the same version is in both slots. Ending the shadow must not close the session the champion uses, and the scorer must not load the version twice. *Test:* `promotesTheShadowWithEventsInEitherOrder` in Task 7 (both event orders, the champion still scores after the drain, no shadow records afterwards, one load).
2. **registry-api unavailable after startup** (stopped, 5xx, or a body that isn't JSON). The scorer keeps its current champion and shadow and never reads an error as "no champion". *Test:* `keepsTheChampionWhileTheRegistryIsDown` in Task 7.
3. **A refused new champion** (tampered bytes, wrong status, failed smoke test). The current champion keeps serving, the refusal is logged and counted once per sync, and the scorer never drops to rules-only because of it. *Test:* `refusedChampionLeavesTheCurrentOneServing` in Task 7.
4. **An event for a change that rolled back, or a crash between sending and marking.** No event may exist for a rolled-back promotion, and an event sent but not marked is sent again. *Tests:* `test_refused_promotion_writes_no_event` in Task 2, `test_publisher_resends_rows_it_did_not_mark` in Task 5.
5. **Retiring the champion with no successor.** Within one sync the scorer is rules-only: `railguard_rules_only` reads 1, decisions say `RULES_ONLY`, and R005 holds $3,000 or more. *Tests:* `retiringTheChampionMeansRulesOnly` in Task 7, and `demo-m6`'s last step.

---

### Task 1: Migration 0002, the lifecycle event contract and its ORM

**Files:**
- Create: `py/rg_wb/src/rg_wb/migrations/versions/0002_deployments.py`, `contracts/schemas/lifecycle_event.v1.schema.json`, `contracts/samples/json/lifecycle_event.v1/{valid,invalid}/*.json` (follow the existing sample layout), `py/rg_wb/tests/test_rg_wb_deployments_schema.py`
- Modify: `py/rg_common/src/rg_common/inventory.py`, `py/rg_common/src/rg_common/contracts.py` (if schemas are registered by name), the Python and Java contract tests that iterate over schemas (`ContractRecordsTest` and its Python peer)

**Interfaces:**
- Consumes: M5's inventory (`Base`, `ModelVersion`, `audit`, `transition`).
- Produces in `rg_common.inventory`:
  - `DeploymentMode` (`CHAMPION`, `SHADOW`) and `LifecycleAction` (`PROMOTED_SHADOW`, `PROMOTED_CHAMPION`, `RETIRED`, `SHADOW_ENDED`).
  - `Deployment` with §10.3's columns: `id`, `version_id`, `mode`, `started_at`, `ended_at`, `promoted_by`.
  - `LifecycleEvent(id, event: dict (jsonb), created_at, published_at)`.
  - `ShadowComparison` with D2's columns.
  - `lifecycle_event(session, *, version: ModelVersion, action: LifecycleAction, actor: str) -> dict[str, Any]`: adds the outbox row and returns the event, which has exactly the schema's fields: `event_id` (uuid4), `model_name`, `model_version`, `action`, `artifact_sha256`, `at_wall` (ISO 8601 UTC), `actor`. Adds and flushes; never commits.

- [ ] **Step 1: Write the failing tests**

```python
def test_upgrade_adds_the_m6_tables(db_url) -> None:
    names = set(inspect(create_engine(db_url)).get_table_names())
    assert {"deployments", "lifecycle_events", "shadow_comparisons"} <= names
    assert not {"monitoring_runs", "retrain_requests", "decision_log"} & names

def test_lifecycle_event_matches_its_schema(session, version_in) -> None:
    v = version_in(Status.APPROVED)
    event = lifecycle_event(session, version=v, action=LifecycleAction.PROMOTED_SHADOW, actor="anirud.validator")
    validate_json(event, load_schema("lifecycle_event.v1"))
    assert session.scalars(select(LifecycleEvent)).one().published_at is None

def test_orm_matches_the_migrations(db_url) -> None:  # the M5 test, now covering 0002
    alembic.command.check(alembic_config(db_url))
```

Java: `ContractRecordsTest` validates the new valid and invalid samples against the new schema, as it does for the others.

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_deployments_schema.py -q`
Expected: FAIL with `ImportError: cannot import name 'Deployment'`.

- [ ] **Step 3: Implement the ORM, migration 0002 and the schema**

The schema's `action` is the four-value enum, `model_version` an integer of at least 1, `artifact_sha256` 64 lowercase hex characters, and `additionalProperties: false`.

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check test`
Expected: all pass, Java contract tests included.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): add deployments, the lifecycle outbox and shadow comparisons to the inventory"`

---

### Task 2: `rg-wb promote` and `retire`

**Files:**
- Modify: `py/rg_wb/src/rg_wb/actions.py`, `py/rg_wb/src/rg_wb/cli.py`
- Create: `py/rg_wb/tests/test_rg_wb_promote.py`

**Interfaces:**
- Consumes: Task 1's ORM and `lifecycle_event`; M5's `transition`, `refuse_developer`, `TIER_RULES`, `ActionError`.
- Produces in `rg_wb.actions` (add and flush, never commit; M5 ruling R1):
  - `current_deployment(session, model: Model, mode: DeploymentMode) -> Deployment | None`
  - `promote(session, *, name: str, version: int, actor: str, mode: DeploymentMode) -> Deployment`
  - `retire(session, *, name: str, version: int, actor: str) -> ModelVersion`
- CLI: `rg-wb promote <name> <version> --mode shadow|champion` and `rg-wb retire <name> <version>`. A refusal prints its message to stderr and exits 1. `version show` adds the current deployment and the latest shadow comparison.

- [ ] **Step 1: Write the failing tests** (`validated` and `approved` fixtures as in M5's tests; `approved` is `validated` plus `approve`)

```python
def test_first_champion_is_exempt_and_says_so(session, approved) -> None:
    d = promote(session, name="fraud_gbm", version=1, actor="anirud.validator", mode=DeploymentMode.CHAMPION)
    assert d.mode is DeploymentMode.CHAMPION and approved.status is Status.DEPLOYED
    assert "promotion.first_model_exemption" in [a.action for a in audits(session)]
    assert [e.event["action"] for e in outbox(session)] == ["PROMOTED_CHAMPION"]

def test_champion_needs_shadow_days_from_a_comparison(session, champion_v1, approved_v2) -> None:
    promote(session, name="fraud_gbm", version=2, actor="anirud.validator", mode=DeploymentMode.SHADOW)
    with pytest.raises(ActionError, match="shadow comparison"):
        promote(session, name="fraud_gbm", version=2, actor="anirud.validator", mode=DeploymentMode.CHAMPION)
    add_comparison(session, version=2, sim_days=2)
    with pytest.raises(ActionError, match="2 of 3 sim-days"):
        promote(session, name="fraud_gbm", version=2, actor="anirud.validator", mode=DeploymentMode.CHAMPION)
    add_comparison(session, version=2, sim_days=3)
    promote(session, name="fraud_gbm", version=2, actor="anirud.validator", mode=DeploymentMode.CHAMPION)
    assert status_of(1) is Status.RETIRED and current_champion_version(session) == 2
    assert [e.event["action"] for e in outbox(session)][-3:] == ["SHADOW_ENDED", "PROMOTED_CHAMPION", "RETIRED"]

def test_second_shadow_is_refused(...) -> None: ...         # D6: message names the current shadow
def test_no_second_exemption_after_retiring_the_champion(...) -> None: ...  # D7
def test_open_high_finding_blocks_promotion(...) -> None: ...
def test_developer_cannot_promote_or_retire(...) -> None: ...  # "spec 10.1"
def test_retiring_the_champion_leaves_no_champion(...) -> None: ...  # event RETIRED, no CHAMPION deployment open

def test_refused_promotion_writes_no_event(cli, approved_v2_with_open_high) -> None:  # Review Focus 4
    r = cli("--as", "anirud.validator", "promote", "fraud_gbm", "2", "--mode", "shadow")
    assert r.exit_code == 1 and outbox_count() == 0 and deployments_count() == 0
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_promote.py -q`
Expected: FAIL with `ImportError: cannot import name 'promote'`.

- [ ] **Step 3: Implement D6 and D7**

Order the checks as M5's `approve` does: who acts first, then status, then the rest. Comparisons count only when `champion_version_id` is the current champion's version.

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check py-test`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): promote versions to shadow or champion and retire them, with lifecycle events"`

---

### Task 3: Minimal `rg-wb compare-shadow` (roadmap G3)

**Files:**
- Create: `py/rg_wb/src/rg_wb/shadow.py`, `py/rg_wb/tests/test_rg_wb_shadow.py`
- Modify: `py/rg_wb/src/rg_wb/cli.py`, `py/rg_wb/pyproject.toml` (`confluent-kafka==2.16.2`), `py/rg_common/src/rg_common/settings.py` (`rg_kafka_bootstrap = "127.0.0.1:9094"`, the host listener `rg-sim` already uses)

**Interfaces:**
- Consumes: `rg_wb.suite.stab.psi(expected, actual, bins, floor)`; Task 1's `ShadowComparison`; `put_bytes`, `s3_uri`.
- Produces:
  - `summarise(shadow: Sequence[Mapping], decisions: Mapping[str, Mapping]) -> dict[str, Any]`, pure. `shadow` holds the challenger's `shadow_score.v1` records; `decisions` maps UETR to that payment's `decision.v1` record. Keys:
    - `payments` (shadow records that have a champion decision), `sim_days` (distinct UTC dates of their `event_time`, D5)
    - `agreement` (share where `would_decide == champion_decision`)
    - `hold_rate.champion` and `hold_rate.challenger` (share of HOLD or BLOCK)
    - `score_psi` (`psi(champion scores, challenger scores, bins=10, floor=1e-4)`)
    - `top_disagreements` (the 20 largest `|challenger - champion|` among payments whose decisions differ: UETR, both scores, both decisions)
    - Early recall waits for M8's label log and is written as `null` with that reason.
  - `read_shadow(bootstrap, run_id, version, idle_s, timeout_s) -> tuple[list, dict]`, reading both topics from the start, filtered by the `rg-run-id` header, the way `rg_sim.collect` does.
  - `compare_shadow(session, client, settings, *, name, version, actor, run_id) -> ShadowComparison`: refuses unless the version is the current shadow; stores the JSON report at `reports/<name>/<version>/shadow-<id>.json` with the banner, and the row (add and flush).
  - CLI: `rg-wb compare-shadow <name> <challenger> --run-id <id>` prints the summary.

- [ ] **Step 1: Write the failing tests**

```python
def test_summary_on_known_records() -> None:
    shadow = [rec("u1", "2027-01-07T10:00:00Z", 0.9, "HOLD", 1, "HOLD"),
              rec("u2", "2027-01-08T10:00:00Z", 0.1, "ALLOW", 1, "HOLD"),
              rec("u3", "2027-01-09T10:00:00Z", 0.2, "ALLOW", 1, "ALLOW")]
    decisions = {"u1": dec(0.8, "HOLD"), "u2": dec(0.7, "HOLD"), "u3": dec(0.2, "ALLOW")}
    s = summarise(shadow, decisions)
    assert s["payments"] == 3 and s["sim_days"] == 3 and s["agreement"] == pytest.approx(2 / 3)
    assert s["hold_rate"] == {"champion": pytest.approx(2 / 3), "challenger": pytest.approx(1 / 3)}
    assert [d["uetr"] for d in s["top_disagreements"]] == ["u2"]

def test_shadow_records_without_a_champion_decision_are_left_out() -> None: ...
def test_no_records_gives_zero_days_and_null_rates() -> None: ...   # never 0 for an undefined rate
def test_compare_shadow_refuses_a_version_that_is_not_the_shadow(...) -> None: ...
def test_compare_shadow_stores_its_report_and_row(..., monkeypatch) -> None: ...  # read_shadow stubbed
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_shadow.py -q`
Expected: FAIL with `ModuleNotFoundError: rg_wb.shadow`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check py-test`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): compare a shadow model with the champion over the sim-days it ran"`

---

### Task 4: registry-api endpoints

**Files:**
- Modify: `py/registry_api/src/registry_api/app.py`, `py/registry_api/pyproject.toml` (`rg-common`), `py/registry_api/Dockerfile` (only if the workspace dependency needs it), `deploy/compose/docker-compose.yml` (registry-api: Postgres and object-store settings from `.env`, `depends_on` postgres and objectstore-init)
- Create: `py/registry_api/tests/test_registry_api_models.py`

**Interfaces:**
- Consumes: `Settings`, `make_engine`, the inventory ORM, `s3_client`, `parse_s3_uri`.
- Produces (all read-only; a missing model, version or deployment is 404; a database or object store it can't reach, or a missing schema (D9), is 503 with a JSON `detail`):
  - `GET /models/{name}/champion` and `GET /models/{name}/shadow`: `{"model_name", "version", "status", "artifact_sha256", "deployed_at"}` for the open deployment of that mode, or 404.
  - `GET /models/{name}/versions/{v}/meta`: `{"model_name", "version", "status", "artifact_sha256", "meta"}`, where `meta` is the inventory's copy of `model_meta.json`.
  - `GET /models/{name}/versions/{v}/artifact`: the `model.onnx` bytes as stored, `application/octet-stream`, unverified (D3).
  - `GET /healthz`: unchanged, no database.
  - `create_app(settings: Settings | None = None) -> FastAPI`, so tests build an app on `db_url` and moto; `app = create_app()` for uvicorn.

- [ ] **Step 1: Write the failing tests**

```python
def test_champion_and_shadow(api, champion_v1_shadow_v2) -> None:
    assert api.get("/models/fraud_gbm/champion").json()["version"] == 1
    assert api.get("/models/fraud_gbm/shadow").json()["version"] == 2
    assert api.get("/models/nope/champion").status_code == 404

def test_meta_and_artifact(api, champion_v1, s3) -> None:
    m = api.get("/models/fraud_gbm/versions/1/meta").json()
    body = api.get("/models/fraud_gbm/versions/1/artifact").content
    assert hashlib.sha256(body).hexdigest() == m["artifact_sha256"] == m["meta"]["onnx_sha256"]

def test_artifact_is_passed_through_unverified(api, champion_v1, s3) -> None:  # D3
    s3.put_object(Bucket="railguard", Key="models/fraud_gbm/1/model.onnx", Body=b"tampered")
    assert api.get("/models/fraud_gbm/versions/1/artifact").content == b"tampered"

def test_no_schema_is_503(unmigrated_api) -> None:  # D9
    assert unmigrated_api.get("/models/fraud_gbm/champion").status_code == 503
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/registry_api -q`
Expected: FAIL with 404 from the missing routes.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check py-test`, then `make up` and `curl -s 127.0.0.1:8081/models/fraud_gbm/champion` (expect 404 on an empty inventory).
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(registry): serve the champion, the shadow, their metadata and their artifacts"`

---

### Task 5: The lifecycle publisher

**Files:**
- Create: `py/registry_api/src/registry_api/publisher.py`, `py/registry_api/tests/test_registry_api_publisher.py`
- Modify: `py/registry_api/src/registry_api/app.py` (start and stop the thread in the FastAPI lifespan when `RG_PUBLISHER=1`), `py/registry_api/pyproject.toml` (`confluent-kafka==2.16.2`), compose (`RG_PUBLISHER=1`, `RG_KAFKA_BOOTSTRAP=kafka:9092`, `depends_on` kafka-init)

**Interfaces:**
- Consumes: Task 1's `LifecycleEvent`.
- Produces:
  - `publish_pending(session, produce: Callable[[str, bytes], None], flush: Callable[[], None], limit: int = 100) -> int`: selects unpublished rows in id order with `FOR UPDATE SKIP LOCKED`, produces each (key `model_name`, value the event's JSON), flushes, then sets `published_at` and commits. Returns the count. If `produce` or `flush` raises, nothing is marked.
  - `Publisher(settings, interval_s=1.0)` with `start()` and `stop()`: a daemon thread calling `publish_pending` with a confluent-kafka producer (`enable.idempotence=true`). Errors are logged and retried on the next tick.

- [ ] **Step 1: Write the failing tests** (a fake producer that records calls and can be told to fail)

```python
def test_publishes_in_order_and_marks(session, three_events) -> None:
    sent = []
    assert publish_pending(session, lambda k, v: sent.append((k, json.loads(v))), lambda: None) == 3
    assert [e["action"] for _, e in sent] == ["PROMOTED_SHADOW", "PROMOTED_CHAMPION", "RETIRED"]
    assert publish_pending(session, fail_if_called, lambda: None) == 0

def test_publisher_resends_rows_it_did_not_mark(session, one_event) -> None:  # Review Focus 4
    with pytest.raises(KafkaException):
        publish_pending(session, lambda k, v: None, raise_kafka_exception)   # sent, flush failed
    sent = []
    publish_pending(session, lambda k, v: sent.append(k), lambda: None)
    assert sent == ["fraud_gbm"]
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/registry_api/tests/test_registry_api_publisher.py -q`
Expected: FAIL with `ModuleNotFoundError: registry_api.publisher`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check py-test`; then `make up`, insert one `lifecycle_events` row with `psql`, and read the event with `kafka-console-consumer` on `models.lifecycle.v1`.
Expected: all pass, and the event arrives within 2 s.

- [ ] **Step 5: Commit**

`git commit -m "feat(registry): publish the lifecycle outbox to models.lifecycle.v1"`

---

### Task 6: The scorer's `RegistryClient` and `ArtifactVerifier`

**Files:**
- Create: `java/scorer/src/main/java/com/railguard/scorer/registry/{RegistryClient,RegistryUnavailableException,Deployment,VersionMeta,ArtifactVerifier,ModelRefusedException}.java`, `java/scorer/src/test/java/com/railguard/scorer/registry/{RegistryClientTest,ArtifactVerifierTest}.java`
- Modify: `java/scorer/src/main/java/com/railguard/scorer/model/LoadedModel.java` (a bytes overload; the path overloads read the files and call it, so `parity` and `bench` are unchanged)

**Interfaces:**
- Consumes: registry-api's JSON from Task 4; `LoadedModel`, `GoldenSmokeTest`, `FeatureSpec`.
- Produces:
  - `record Deployment(String modelName, int version, String status, String artifactSha256)` and `record VersionMeta(String modelName, int version, String status, String artifactSha256, byte[] metaJson)`.
  - `RegistryClient(URI base, String modelName, Duration timeout)`: `Optional<Deployment> champion()`, `Optional<Deployment> shadow()`, `VersionMeta meta(int version)`, `byte[] artifact(int version)`. 404 is `Optional.empty()` for the two deployment calls. Any connection failure, timeout, 5xx or unparsable body throws `RegistryUnavailableException` (Review Focus 2). Built on `java.net.http.HttpClient`.
  - `LoadedModel.load(byte[] onnx, byte[] metaJson, FeatureSpec spec)`, which runs the golden smoke test as the path overload does.
  - `ArtifactVerifier(FeatureSpec spec, MeterRegistry meters)`: `LoadedModel verify(Deployment d, VersionMeta m, byte[] onnx) throws ModelRefusedException`. It refuses, in this order, with reasons `status`, `sha256`, `meta` and `smoke_test`:
    1. `m.status()` isn't `APPROVED` or `DEPLOYED`.
    2. sha256 of `onnx` differs from `d.artifactSha256()` or `m.artifactSha256()`.
    3. The meta won't load or its `onnx_sha256` differs.
    4. The golden smoke test fails.

    Each refusal increments `railguard_model_refused_total{reason}` and logs one WARN line `refused <name> v<version>: <reason>: <detail>`.

- [ ] **Step 1: Write the failing tests** (a JDK `com.sun.net.httpserver.HttpServer` stub serving canned responses; the test model from `scripts/make-test-model.py`)

```java
@Test void championIsEmptyOn404AndUnavailableOn503() { … }
@Test void garbageBodyIsUnavailableNotEmpty() { … }          // Review Focus 2
@Test void verifiesAndLoadsAGoodModel() { … }
@Test void oneFlippedByteIsRefusedForSha256() {
  byte[] bad = onnx.clone(); bad[bad.length / 2] ^= 1;
  assertThatThrownBy(() -> verifier.verify(dep, meta, bad)).hasMessageContaining("sha256");
  assertThat(meters.counter("railguard_model_refused_total", "reason", "sha256").count()).isEqualTo(1);
}
@Test void submittedStatusIsRefused() { … }                  // §4.3 step 5
@Test void wrongGoldenVectorIsRefusedBySmokeTest() { … }
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd java && ./gradlew :scorer:test --tests '*registry*'`
Expected: compilation fails on the missing classes.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check test`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(scorer): fetch models from registry-api and verify status, sha256 and golden vectors"`

---

### Task 7: `ModelSync`, `LifecycleListener` and the end of the file model source

**Files:**
- Create: `java/scorer/src/main/java/com/railguard/scorer/registry/{ModelSync,LifecycleListener}.java`, `java/scorer/src/test/java/com/railguard/scorer/registry/{ModelSyncTest,LifecycleListenerIntegrationTest}.java`
- Delete: `java/scorer/src/main/java/com/railguard/scorer/model/FileModelSource.java`
- Modify: `ScorerProperties` (`Model(Duration drain, boolean requireModel, Duration retry, int startupAttempts, Duration startupBackoff)`, a new `Registry(String url, String modelName, Duration timeout)`, the lifecycle topic in `Topics`), `ScorerConfig`, `application.yml`, `deploy/compose/docker-compose.yml` (scorer: `SCORER_REGISTRY_URL=http://registry-api:8081`; drop `SCORER_MODEL_DIR` and the `artifacts` mount; `depends_on` registry-api healthy), `Makefile` (drop the `artifacts` mount comment), `ModelHolder` (only if `swapChampion(null)` needs a name)

**Interfaces:**
- Consumes: Task 6's classes; `ModelHolder`.
- Produces:
  - `ModelSync(RegistryClient, ArtifactVerifier, ModelHolder, ScorerProperties.Model)`:
    - `start()`: up to `startupAttempts` (5) tries with doubling backoff from `startupBackoff` (1 s). If every try throws `RegistryUnavailableException`, the scorer runs rules-only, or with `require-model` refuses to start (§9.4).
    - Then `syncNow()` every `retry` (30 s, D4).
    - `syncNow()` (synchronized) makes each slot match registry-api:
      - **Absent:** clear the slot. A cleared champion means rules-only.
      - **Same version and sha256 as loaded:** keep it.
      - **Held by the other slot:** reuse that `LoadedModel`, never load it twice (Review Focus 1).
      - **Otherwise:** download, `verify` and swap.
    - A `ModelRefusedException` leaves the slot as it was (Review Focus 3). A `RegistryUnavailableException` leaves both slots as they were (Review Focus 2).
  - `LifecycleListener(String bootstrap, String topic, String modelName, Runnable onEvent)`: a `KafkaConsumer` on its own thread, assigned partition 0 of `models.lifecycle.v1` and seeked to the end at start (startup already synced). Each record keyed `modelName` calls `onEvent` on a single-thread executor, so a slow sync never blocks polling. No consumer group (every scorer instance hears every event).

- [ ] **Step 1: Write the failing tests** (`ModelSyncTest` with a fake `RegistryClient`, a 200 ms drain, and a counting verifier)

```java
@ParameterizedTest @ValueSource(booleans = {true, false})
void promotesTheShadowWithEventsInEitherOrder(boolean championFirst) { // Review Focus 1
  registry.champion(v1).shadow(v2); sync.syncNow();
  if (championFirst) { registry.champion(v2); sync.syncNow(); registry.shadow(null); sync.syncNow(); }
  else { registry.shadow(null).champion(v2); sync.syncNow(); }
  Thread.sleep(500); // past the drain
  assertThat(holder.champion()).get().extracting(m -> m.meta().version()).isEqualTo(2);
  assertThat(holder.champion().get().raw(golden)).isCloseTo(expected, within(1e-6)); // session still open
  assertThat(holder.shadow()).isEmpty();
  assertThat(verifier.loads(2)).isEqualTo(1);
}
@Test void keepsTheChampionWhileTheRegistryIsDown() { … }          // Review Focus 2
@Test void refusedChampionLeavesTheCurrentOneServing() { … }       // Review Focus 3
@Test void retiringTheChampionMeansRulesOnly() { … }               // Review Focus 5: gauge reads 1
@Test void startsRulesOnlyAfterFiveFailedAttemptsAndRecovers() { … }
@Test void requireModelRefusesToStartWithoutAChampion() { … }
```

`LifecycleListenerIntegrationTest` (Testcontainers Kafka, the image `ScorerKafkaIntegrationTest` already uses): an event produced after start calls `onEvent` once within 5 s, and an event for another model name doesn't.

- [ ] **Step 2: Run them and watch them fail**

Run: `cd java && ./gradlew :scorer:test --tests '*ModelSync*' --tests '*LifecycleListener*'`
Expected: compilation fails on the missing classes.

- [ ] **Step 3: Implement, then delete `FileModelSource`**

`grep -rn 'FileModelSource\|scorer.model.dir\|shadow-dir\|SCORER_MODEL_DIR' java deploy scripts Makefile` must come back empty, apart from `demo-m4.sh`, which Task 9 rewrites.

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check test`, then `make up` with no champion: the scorer log says rules-only within one sync and `railguard_rules_only` reads 1.
Expected: all pass. `demo-m2` and `e2e` still pass, rules-only.

- [ ] **Step 5: Commit**

`git commit -m "feat(scorer): load models only through registry-api, swap them on lifecycle events, and drop the file source"`

---

### Task 8: Decision-gap detection in `rg-load collect` (roadmap G10)

**Files:**
- Modify: `py/rg_sim/src/rg_sim/collect.py`, `py/rg_sim/tests/test_rg_sim_collect.py` (or the existing collect test file)

**Interfaces:**
- Produces: `summarise` gains `gaps`:
  - `by_model_version`: decision counts keyed by version, with `"rules_only"` for `RULES_ONLY`.
  - `rules_only_between_models`: the number of `RULES_ONLY` decisions whose `decided_at_wall` lies between the first and the last `MODEL` decision.
  - `max_gap_ms`: the largest gap between consecutive `decided_at_wall` values, in milliseconds.
  - `version_switches`: how many times, in `decided_at_wall` order, the version differs from the one before.

  The M6 swap passes when `lost == 0`, `duplicate_decisions == 0`, `rules_only_between_models == 0` and both versions appear.

- [ ] **Step 1: Write the failing tests**

```python
def test_gaps_on_known_decisions() -> None:
    ds = [d(1000, "MODEL", 1), d(1010, "MODEL", 1), d(1020, "MODEL", 2), d(1500, "MODEL", 2)]
    g = summarise(ds, [], expect_unique=4)["gaps"]
    assert g == {"by_model_version": {"1": 2, "2": 2}, "rules_only_between_models": 0,
                 "max_gap_ms": 480, "version_switches": 1}

def test_rules_only_inside_the_model_window_is_counted() -> None: ...
def test_no_decisions_gives_none_not_zero() -> None: ...   # max_gap_ms is None
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_sim -q -k collect`
Expected: FAIL with `KeyError: 'gaps'`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `caffeinate -i make check py-test`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(load): report decision gaps and model versions in rg-load collect"`

---

### Task 9: The gate in `make e2e`, the planting tool and `demo-m4` through the gate

**Files:**
- Create: `scripts/plant-version.py` (D10), `scripts/serve-model.sh` (D8)
- Modify: `scripts/e2e.sh`, `scripts/demo-m4.sh`

**Interfaces:**
- Consumes: the inventory, `put_bytes`, `lifecycle_event`, the `rg-wb` and `rg-train` CLIs, `/actuator/prometheus`.
- Produces:
  - `scripts/plant-version.py --from <artifact_dir> --version <N> --status <STATUS> --mode shadow|champion [--corrupt-byte]`. It does all of this in one transaction:
    1. Registers `fraud_gbm` if missing.
    2. Uploads the artifact files under `models/fraud_gbm/<N>/`, with one byte of `model.onnx` flipped after its sha256 was taken when `--corrupt-byte` is set.
    3. Inserts the version with the true sha256 and the given status, plus a deployment and an outbox event.
    4. Writes the audit row `test.plant_version`.

    It prints a warning that this skips the workbench and exists only for gate tests.
  - `scripts/serve-model.sh <N>`: D8's steps, exiting non-zero on any refusal.
  - `make e2e` adds two gate checks after its rules-only run, using the test model from `scripts/make-test-model.py`:
    - **Tampered artifact:** plant it as an `APPROVED` champion with `--corrupt-byte`. Within 35 s `railguard_model_refused_total{reason="sha256"}` rises by 1, `railguard_rules_only` still reads 1, and the log has the `refused` line.
    - **Unapproved version:** plant it with status `SUBMITTED`. `reason="status"` rises by 1.
  - `demo-m4` serves its model with `serve-model.sh` and otherwise checks what it checked before.

- [ ] **Step 1: Add the two e2e checks first and run `make e2e`**

Expected: FAIL. The checks can't plant yet (`plant-version.py` is missing).

- [ ] **Step 2: Write `plant-version.py` and `serve-model.sh`, then rewrite `demo-m4`**

- [ ] **Step 3: Run `caffeinate -i make e2e`, then `caffeinate -i make demo-m4`, then `make demo-m2` and `make demo-m5`, one at a time**

Expected: each passes. e2e prints both refusals with their reasons. Record demo-m4's validation time and peak memory.

- [ ] **Step 4: Commit**

`git commit -m "test(e2e): prove the scorer refuses a tampered artifact and an unapproved version; serve demo-m4 through the gate"`

---

### Task 10: `make demo-m6`, ADR-007, ADR-012, docs and the clean clone

**Files:**
- Create: `scripts/demo-m6.sh`, `docs/adr/007-registry-api.md`, `docs/adr/012-rules-only-fail-safe.md`
- Modify: `Makefile` (`demo-m6`, `promote`, `retire`), `README.md`, `PROGRESS.md`, `docs/adr/001-monorepo.md` (any new version rows)

**Interfaces:**
- Consumes: everything above.
- Produces `make demo-m6`, which exits non-zero on any unexpected outcome:
  1. Print the synthetic-data notice. Reset the inventory (M5 D13), bring the stack up, migrate.
  2. Pick v1 and v1b (D12), training v1b if needed. As `anirud.dev`, submit both. As `anirud.validator`, validate and approve both, then promote v1 to champion with the first-model exemption.
  3. Generate the dev world and replay sim-days 1 to 3. The scorer serves v1 (decisions say `model_version` v1).
  4. Promote v1b to shadow. Replay days 4 to 6 (D11), then run `compare-shadow` and print it (3 sim-days).
  5. Replay days 7 to 9 at `--rate 1000` in the background, and promote v1b to champion about 10 s in. `rg-load collect` must show `lost == 0`, no duplicates, `rules_only_between_models == 0`, both versions and the scorer log's swap line. Print the gap report.
  6. Plant a copy of v1b with one corrupted byte as an approved shadow (D10). Show the scorer's `refused … sha256` log line and the metric, and that v1b still decides.
  7. Stop registry-api and restart the scorer. Within its 5 startup attempts it goes rules-only: `railguard_rules_only` is 1, a day-10 replay shows `mode: RULES_ONLY`, and R005 holds every payment of $3,000 or more.
  8. Start registry-api again. Within one sync the scorer serves v1b. Print `rg-wb version show` and `rg-wb audit tail -n 25`.

- [ ] **Step 1: Write `demo-m6.sh` and the make targets, and run `caffeinate -i make demo-m6`**

Expected: "M6 demo passed." Record its wall time, its peak memory, the gap report and the refusal line.

- [ ] **Step 2: Write ADR-007 and ADR-012**

ADR-007 (registry API in front of Postgres and the object store) includes D1, D3 and D4. ADR-012 (rules-only fail-safe) includes R005, the gauge, the startup attempts and Review Focus 2, 3 and 5.

- [ ] **Step 3: Update README, PROGRESS and ADR-001**

- **README:** the gate end to end, and `make demo-m6`.
- **PROGRESS:** the M6 entry with D1 to D12 and every ruling, the test counts (Python and Java), coverage per package with JaCoCo for the scorer, the demo output and timings, and the peak memory. "Stubs in place" says none. Open adds the monitoring finding that promotion should close (M8) and early recall in `compare-shadow` (M8).

- [ ] **Step 4: Clean clone**

Run: `make down`, then `git clone /Users/anirud/railguard <scratchpad>/m6-clean && cd <scratchpad>/m6-clean && caffeinate -i make bootstrap demo-m6`, then stop the clone's stack.
Expected: "M6 demo passed." Paste the output into PROGRESS. It generates the full world, trains twice and validates twice: expect about 40 minutes and about 9 GB at peak. Run nothing else at the same time.

- [ ] **Step 5: Commit**

`git commit -m "docs: record M6's demo, the approval gate and decisions"`

---

## Self-review notes

- **Spec coverage.**

  | §14 M6 item | Task |
  | --- | --- |
  | registry-api endpoints (champion, shadow, meta, artifact, healthz) | 4 |
  | Lifecycle events | 1, 2, 5 |
  | Scorer registry client, artifact verifier, smoke test | 6 |
  | Hot swap with the drain | 7 |
  | Rules-only fail-safe with R005 | 7 (R005, the gauge and rules-only mode exist since M4) |
  | Remove the file model source | 7, 9 |
  | ADR-007, ADR-012 | 10 |
  | Demo: v1 live, v1b via shadow to champion with no gap, a corrupted copy refused, rules-only without registry-api | 10 |
  | Acceptance: "Stubs in place" empty; §13.1 gate tests; no decision gap (collector) | 7, 9, 8 and 10 |

  The roadmap's M6 order is covered: `compare-shadow` (G3) in Task 3, promotion rules and the first-model exemption in Task 2, gap detection (G10) in Task 8, and Review Focus 3 in Task 7.
- **Types.** `DeploymentMode`, `LifecycleAction` and the event's field names come from Task 1 and are used unchanged in Tasks 2, 5 and 9. The JSON from Task 4 is what Task 6's records parse. `Deployment` in Java and in Python share a name but nothing else; the Java one is a record of the API response.
- **Fixtures.** Task 2 adds `approved`, `champion_v1`, `approved_v2` and the outbox and audit helpers to `py/rg_wb/tests/conftest.py`. Task 4 reuses them through `py/conftest.py` if registry-api's tests need them (M5 ruling R4). `api` and `unmigrated_api` build `create_app` on `db_url` and moto.
- **Heaviest steps.** Task 9's `demo-m4` (one validation), Task 10's `demo-m6` (up to one training and two validations) and the clean clone (the full world, two trainings, two validations). Each runs alone.
