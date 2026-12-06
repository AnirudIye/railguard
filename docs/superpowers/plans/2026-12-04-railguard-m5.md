# Railguard M5 (validation workbench) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The second line exists. A model version that `rg-train` submits lands in a Postgres inventory with its artifacts in the object store. `rg-wb validate` reruns the numbers from the artifacts instead of trusting `eval.json`, runs the 22-test catalogue for the model's tier, opens findings and writes the validation report. `rg-wb approve` succeeds only for an independent validator on a passing version with no open HIGH finding. Every state change is in an append-only audit log. `make demo-m5` shows all of it.

**Architecture:**
- **Inventory:** SQLAlchemy 2 tables in `rg_common.inventory`, with Alembic migrations in `rg_wb` (D1). The status machine is one `transition()` function that writes the audit row in the same transaction. A Postgres trigger makes `audit_log` append-only.
- **Artifacts:** `rg-train submit` uploads a version's files to `s3://railguard/models/<name>/<version>/` (SeaweedFS, boto3) and inserts the version as `SUBMITTED`. Every later read checks the sha256 first.
- **Evidence:** `validate` rebuilds the dataset from the world and checks its hash (G6). It rescores the test split with the ONNX model and the meta calibration table, rebuilds both baselines, and recomputes every compared number (D7).
- **Suite:** a registry of 22 test functions, each with an ID and a status rule. Thresholds are in `thresholds.yaml`, and the tier decides which tests run (D9).
- **Report:** Jinja2 HTML with matplotlib charts, plus PDF when WeasyPrint loads. It is stored in the object store with its sha256 in `validation_runs`, and re-rendered with the sign-off block after the decision (D11).

**Tech Stack:** Python 3.12. New libraries, all from PyPI: SQLAlchemy 2, psycopg 3, Alembic, boto3, pydantic-settings and WeasyPrint (optional). New dev tools: testcontainers (Postgres) and moto (S3). Already in use: typer, jinja2, matplotlib, shap, onnxruntime and scikit-learn. On the Java side, one change to `scorer.jar parity` (Task 8).

**Spec:** `RAILGUARD_SPEC.md`:
- §4.3 (the approval gate, steps 1 to 3)
- §8.7 and §8.8 (what `eval.json` and `model_meta.json` hold, and what `rg-train submit` uploads)
- §10.1 to §10.7 (the workbench)
- §13.1 (Postgres integration tests through Testcontainers)
- §14 M5, §15.1 and §16.1 (the WeasyPrint fallback)

Read it with the roadmap (`docs/superpowers/plans/2026-11-30-railguard.md`): its M5 section and gaps G6 and G8.

## Global Constraints

Everything in the roadmap's and M1 to M4's Global Constraints still applies.

- **Branch and merge.** Work on `m5-workbench`. Merge locally with `git merge --no-ff`, push only when Anirud asks, and add no AI attribution. Author and commit with the identity already in this repo's git config (`AnirudIye`); don't change it.
- **New dependencies come from PyPI only**, pinned to exact versions (`==`) at the release that is current when Task 1 starts, and recorded in ADR-001's version table. WeasyPrint's system libraries (pango) aren't on this laptop, and Homebrew is outside §2.4's allowed sources. Ask Anirud before installing them. Until he says yes, reports are HTML only, as §16.1 allows, and PROGRESS says so.
- **Feature spec v1 is frozen.** M5 reads `features.v1.yaml` and never edits it.
- **Postgres is published on `127.0.0.1:5432` only**, with credentials from `.env`. No other new port.
- **Ground truth (G8).** `gt_` may appear only in the modules on the allowlist in `test_rg_common_gt_isolation.py`. M5 adds two entries: `rg_wb/src/rg_wb/suite/data.py` (DATA-005 searches for the string) and `rg_wb/src/rg_wb/report/honesty.py`.
- **Honesty.** Every report and every `validate` printout carries the banner "Synthetic data. Portfolio project. Not a real bank model." Never write "E-23 compliant". Write "modelled on OSFI E-23's expectations".
- **Scoring is single-threaded.** Every onnxruntime session in `rg_wb` sets `intra_op_num_threads=1` and `inter_op_num_threads=1`, as `rg_train` does. Multi-threaded scores changed with batch size in M4, and recomputation must match to 1e-6.
- **Earlier demos keep working.** `make demo-m2`, `demo-m3`, `demo-m4` and `e2e` must still pass. `make up` now also runs the migrations.
- **Memory.** Run one heavy job at a time: a full-world validation peaks near the 7.4 GB that `demo-m3` did. Measure and log the peak.
- **Coverage.** At least 85% of lines in `rg_wb`, and `rg_common` and `rg_train` stay at 85% or more (§13.1). Log the numbers.
- **Clean clone.** M5 ends with `make bootstrap` then `make demo-m5` in a fresh clone, with the output pasted into PROGRESS.

## Decisions taken in this plan

PROGRESS records all of these. None needs an ADR: §4.4 assigns no ADR to M5.

**D1. The inventory models live in `rg_common`, and the migrations in `rg_wb`.** `rg_wb` depends on `rg_train`, for the dataset builder and the baselines. `rg-train submit` and M6's registry-api need the inventory too. If the models lived in `rg_wb`, the dependencies would form a cycle, and registry-api would install all of `rg_wb`'s ML libraries. Spec §5.2 puts "inventory models" under `rg_wb`, so this is a deliberate deviation. *Cost if wrong:* moving one module.

**D2. M5 creates only the tables it uses:** `models`, `model_versions`, `validation_runs`, `test_results`, `findings`, `approvals` and `audit_log`. `deployments` comes in M6's migration. `monitoring_runs`, `retrain_requests` and `decision_log` come in M8's.

**D3. The status machine (§10.4).** The 8 statuses are `SUBMITTED`, `IN_VALIDATION`, `VALIDATED_PASS`, `VALIDATED_FAIL`, `APPROVED`, `REJECTED`, `DEPLOYED` and `RETIRED`. These are the only allowed transitions:

| From | To |
| --- | --- |
| SUBMITTED | IN_VALIDATION |
| IN_VALIDATION | VALIDATED_PASS, VALIDATED_FAIL |
| VALIDATED_PASS | APPROVED, REJECTED |
| VALIDATED_FAIL | REJECTED |
| APPROVED | DEPLOYED, RETIRED |
| DEPLOYED | RETIRED |

The other 55 of the 64 pairs raise `TransitionError`, including staying put. `validate` also accepts a version left in `IN_VALIDATION` by a crashed run, without writing a transition (Review Focus 1). Shadow and champion are both `DEPLOYED`, so the mode lives in M6's `deployments`.

**D4. Identities (§10.1).** The actor comes from `--as`, else `RG_IDENTITY`. It must equal `RG_DEVELOPER_IDENTITY` or `RG_VALIDATOR_IDENTITY` exactly, with no case folding or trimming, so a typo is refused rather than becoming a new actor. Four actions refuse the version's developer: `validate`, `approve`, `reject`, and closing a finding on that version. The spec names only `approve`; the other three follow from the independence it requires. For a model-level finding, closing refuses the model's owner. *Cost if wrong:* removing one check from three places.

**D5. `rg-train` also saves the fitted scikit-learn model** as `model.joblib`, with its sha256 in the meta field `sklearn_sha256` (added to `META_FIELDS`), and `submit` uploads it. Two parts of the workbench need it:
- PAR-001 recomputed, because the workbench can't compare ONNX with scikit-learn without the scikit-learn model.
- The exact SHAP values that §9.5 says EXPL-002 compares against.

The workbench unpickles the file only after its bytes match `sklearn_sha256`, from a version whose ONNX hash also matched the inventory. Artifacts v1 to v5 have no `model.joblib`, so `submit` refuses them and the demo trains a new version. *Rejected alternatives:* model-agnostic SHAP on the ONNX function (approximate, while the spec says exact), and parsing the ONNX trees into SHAP's tree format (large and fragile).

**D6. The inventory version is the artifact's own number**, the `version` field in `model_meta.json`, which is the N in `artifacts/v<N>`. The scorer stamps that number on every decision, so a decision traces back to its validation report (§4.3 step 6). `submit` refuses a version that already exists.

**D7. Recomputation (§10.5).** `validate` doesn't read any number from `eval.json` except to compare against it.
- **Dataset.** Rebuild it with `rg_train.dataset.build_dataset(runs_dir / meta["run_id"], meta["label_as_of_day"])` and compare its sha256 with `dataset_sha256` (G6).
- **Champion scores.** Score the test and train splits with onnxruntime and the meta calibration table, through `rg_train.calibration.calibrate`. That is the shared interpolation path §8.5 requires.
- **Baselines.** Rebuild them with `rg_train.baseline.fit_logistic(dataset, seed)` and `rules_only(test)`, where `seed = meta["hyperparameters"]["random_state"]`.
- **Point metrics.** `rg_wb` computes them with its own code on `sklearn.metrics`, independent of `rg_train.evaluate`: PR-AUC, ROC-AUC, log-loss, Brier, calibration slope and intercept, rates at `t_hold`, and recall at the rules-only hold rate.
- **Bootstrap intervals.** These reuse `rg_train.evaluate.day_block_bootstrap` with `eval.json`'s seed, so the same method on the workbench's own scores gives comparable bounds. Reimplementing 1,000 seeded resamples would only re-derive the RNG draw order. `_sorted_ap` becomes the public `sorted_ap`, so `rg_wb` doesn't import a private name.
- **Comparison.** Each path in `COMPARED` (Task 6), for each of the three models, is compared with `eval.json` to 1e-6 absolute. Two `None`s match, and a `None` against a number is a mismatch. Any mismatch opens one HIGH finding that lists every mismatched path. A dataset hash mismatch opens its own HIGH finding. Neither fails the run on its own, but approval stays blocked until the finding is closed.

**D8. PERF-004 uses daily recall.** The test window is one week (days 49 to 55), so weekly recall would have a single value and could never warn. It warns if any test day's recall at `t_hold` is below half the mean of the daily recalls. A day with no fraud is NA and stays out of the mean, never counted as 0.

**D9. Test definitions the spec leaves open.** `thresholds.yaml` holds every number below.
- **Tier filter (§10.5).** Tier 1 runs everything. Tier 2 skips ROB and OPS. Tier 3 runs DATA, PERF-001, CAL-001 and PAR-001. A skipped test is NA with the detail "not required at Tier N".
- **"Held" means flagged:** `calibrated >= t_hold`, so blocks count as held.
- **STAB-001 and STAB-002** use 10 bins from the train split's deciles (unique edges only, so binary features get 2 bins) and floor each share at 1e-4. STAB-001 bins the champion's raw score, and STAB-002 bins each feature.
- **ROB-001.** Multiply each continuous feature by 0.9 and by 1.1, and flip each 0/1 feature once. Values at their sentinel stay put. A feature's flip share is the number of test rows whose held status changes, divided by the number held before. Its value is the larger share of the two perturbations, and the test reports the maximum over features.
- **ROB-002.** Partial dependence on 2,000 seeded test rows. The grid is the 9 deciles (p10 to p90) of the feature's non-sentinel values, deduplicated. The observed direction is the sign of the mean raw score at the last grid point minus the first. A mismatch is "up" observed as down, or "down" observed as up. A flat line is not a mismatch. Features with direction `none`, or with fewer than 2 grid points, are left out and listed in the details.
- **EXPL-001.** Mean absolute SHAP value per feature (`shap.TreeExplainer` on the D5 model, raw log-odds) on 2,000 seeded test rows. The status is always PASS, and its value is the top feature's share of the total.
- **EXPL-002.** Use up to 2,000 seeded held test payments.
  - R is the scorer's own model reason codes for the payment, from `scorer.jar parity` (Task 8).
  - S is the reason codes of the payment's 3 features with the largest positive SHAP values, leaving out features with no code.
  - A payment's agreement is |R ∩ S| / |R|, and an empty R scores 0. The value is the mean agreement.
- **PAR-002 and OPS-001** run the jar through `settings.rg_scorer_cmd` (default `java -jar java/scorer/build/libs/scorer.jar`), so tests can substitute a fake. PAR-002 uses `parity --golden`, and its value is `max_raw_diff`. OPS-001 uses `bench --vectors 100000`, and its value is `p99_ms`.
- **DOC-001** requires every name in `META_FIELDS` to be present and non-empty. `None`, `""`, `[]` and `{}` are empty; `0` and `False` aren't.

**D10. Findings.** At the end of a run, each FAIL opens a HIGH finding and each WARN a MEDIUM one (source `VALIDATION`), in the same transaction as the results. A crashed run opens none. Closing a finding needs a non-empty resolution, and the closer can't be the version's developer (D4).

**D11. The report is re-rendered at the decision.** `validate` stores the report context (every value and chart, as JSON) next to the report. `approve` and `reject` render it again with the decision, conditions and date in the sign-off block. The signed report goes to `report-signed.html`, and `validation_runs.report_uri` and `report_sha256` move to it, with the old and new hashes in the audit row. The pre-decision report stays where it was.
- **Hashes.** `validation_runs` has one report hash column, for the HTML. The PDF's sha256, when there is a PDF, goes in `summary.report_pdf_sha256`. The appendix lists the artifact, `model.joblib` and dataset hashes. A report can't hold its own hash, so it says where the hash is recorded: `validation_runs`.
- **Ground truth.** The honesty numbers come from `rg_train.honesty.test_split_summary`, under the label "ground truth: information a real bank would not have".

**D12. Migrations run from the host.** `rg-wb db upgrade` runs Alembic to head, and `make up` and the demo call it. The roadmap's compose `migrate` service would need an image holding `rg_wb`'s whole ML stack just to run migrations. M6 revisits this if registry-api needs the schema before the host has migrated it.

**D13. Revalidation and the demo inventory.**
- **Due day.** An approval's `revalidate_by_sim_day` is `label_as_of_day` plus the tier's revalidation period: 90, 180 or 365 sim-days. `rg-wb due` needs the monitor's current sim-day, so it waits for M8. `promote`, `retire` and `compare-shadow` wait for M6 and M8.
- **Demo inventory.** `make demo-m5` starts from an empty inventory. It stops Postgres and the object store and removes only their two volumes. They hold nothing but synthetic demo data before M5. `make reset` already deletes every volume.

## Review Focus

1. **A validation that crashes partway** (missing world folder, missing jar, out of memory). The version stays `IN_VALIDATION`, the run row has no result, and no finding opens. Running `validate` again succeeds and writes exactly one result set. *Test:* `test_validate_after_a_crash_resumes` in Task 9.
2. **Identity spellings.** `Anirud.Dev`, ` anirud.dev` and an unset identity must not get past the developer check, or become new actors. *Test:* `test_identity_must_match_exactly` in Task 3.
3. **An artifact changed in the object store after submit.** A changed `model.onnx` or `model.joblib` must stop `validate` with an `IntegrityError` before anything is unpickled or scored. The version stays `IN_VALIDATION`, and the run row has no result. *Test:* `test_tampered_joblib_is_never_unpickled` in Task 6.
4. **Missing numbers.** `eval.json` holds nulls (the rules-only Brier score), and a recomputed metric can be undefined. Comparison and status rules must handle `None` without crashing and without calling a missing number a pass. *Test:* `test_compare_handles_none` in Task 6.
5. **Text that isn't safe in HTML**, such as a finding title with `<script>` or conditions with quotes and ampersands. It must render escaped in the report. *Test:* `test_report_escapes_user_text` in Task 9.

---

### Task 1: Settings, object store and test infrastructure

**Files:**
- Create: `py/rg_common/src/rg_common/settings.py`, `py/rg_common/src/rg_common/objectstore.py`, `py/rg_common/tests/test_rg_common_objectstore.py`, `py/rg_common/tests/test_rg_common_settings.py`
- Modify: `py/rg_common/pyproject.toml`, `pyproject.toml` (dev group: `testcontainers[postgres]`, `moto[s3]`; mypy overrides for `boto3.*`, `botocore.*`, `moto.*`, `joblib.*`, `testcontainers.*`), `py/conftest.py`, `deploy/compose/docker-compose.yml` (Postgres port `127.0.0.1:5432:5432`), `.env.example` (`RG_DEVELOPER_IDENTITY=anirud.dev`, `RG_VALIDATOR_IDENTITY=anirud.validator`), `docs/adr/001-monorepo.md` (version rows), `uv.lock`

**Interfaces:**
- Produces:
  - `Settings` (pydantic-settings, `.env`, extra ignored), with these fields:
    - `postgres_user: str`, `postgres_password: str`, `postgres_db: str`
    - `postgres_host = "127.0.0.1"`, `postgres_port = 5432`
    - `rg_database_url: str | None = None` (overrides the URL built from the fields above)
    - `s3_endpoint = "http://127.0.0.1:8333"`, `s3_access_key: str`, `s3_secret_key: str`, `s3_bucket = "railguard"`
    - `rg_identity: str | None = None`, `rg_developer_identity = "anirud.dev"`, `rg_validator_identity = "anirud.validator"`
    - `rg_runs_dir = Path("data/runs")`, `rg_reports_dir = Path("reports")`, `rg_scorer_cmd = "java -jar java/scorer/build/libs/scorer.jar"`
    - the property `database_url -> str`, of the form `postgresql+psycopg://…`
  - In `objectstore`:
    - `s3_client(settings: Settings) -> Any` (boto3, path-style)
    - `put_bytes(client, bucket, key, data: bytes) -> str` (returns the sha256 hex)
    - `get_verified(client, bucket, key, sha256: str) -> bytes` (raises `IntegrityError` on a mismatch)
    - `s3_uri(bucket, key) -> str` and `parse_s3_uri(uri) -> tuple[str, str]`
  - Fixtures in `py/conftest.py`:
    - `small_run`, moved from `test_rg_train_export.py` with the same world, now session-scoped.
    - `pg_template` (session): a Testcontainers `postgres:17.12@sha256:97fb5337…` container (the compose digest) with a database `rg_template`. When `~/.colima/default/docker.sock` exists and `DOCKER_HOST` is unset, set `DOCKER_HOST` and `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock`, exactly as `java/scorer/build.gradle.kts` does.
    - `db_url` (function): `CREATE DATABASE rg_<uuid> TEMPLATE rg_template`, then dropped after the test.
    - `s3` (function): moto `mock_aws` with the bucket `railguard` created.
    - `settings` (function): built from `db_url`, `small_run.parent`, `tmp_path` and test values.

- [ ] **Step 1: Write the failing tests**

```python
def test_put_then_get_verified_round_trips(s3) -> None:
    sha = put_bytes(s3, "railguard", "models/m/1/model.onnx", b"onnx")
    assert sha == hashlib.sha256(b"onnx").hexdigest()
    assert get_verified(s3, "railguard", "models/m/1/model.onnx", sha) == b"onnx"

def test_get_verified_refuses_changed_bytes(s3) -> None:
    sha = put_bytes(s3, "railguard", "k", b"a")
    s3.put_object(Bucket="railguard", Key="k", Body=b"b")
    with pytest.raises(IntegrityError, match="k"):
        get_verified(s3, "railguard", "k", sha)

def test_s3_uri_round_trips() -> None:
    assert parse_s3_uri(s3_uri("railguard", "models/m/1/x")) == ("railguard", "models/m/1/x")

def test_settings_builds_the_database_url(monkeypatch) -> None:
    for k, v in {"POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p", "POSTGRES_DB": "d",
                 "S3_ACCESS_KEY": "a", "S3_SECRET_KEY": "s"}.items():
        monkeypatch.setenv(k, v)
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://u:p@127.0.0.1:5432/d"
    monkeypatch.setenv("RG_DATABASE_URL", "postgresql+psycopg://x")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://x"

def test_db_url_fixture_gives_a_fresh_database(db_url: str) -> None:
    with create_engine(db_url).connect() as c:
        assert c.execute(text("select 1")).scalar() == 1
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_common/tests/test_rg_common_objectstore.py py/rg_common/tests/test_rg_common_settings.py -q`
Expected: FAIL with `ModuleNotFoundError: rg_common.settings`.

- [ ] **Step 3: Add the dependencies and implement**

`uv add --package rg-common "sqlalchemy==<latest>" "psycopg[binary]==<latest>" "pydantic-settings==<latest>" "boto3==<latest>"`, then `uv add --dev` for testcontainers and moto. Pin `==`, write the versions into ADR-001, and implement the two modules.

- [ ] **Step 4: Run the tests, the whole suite and the checks**

Run: `make check py-test`
Expected: all pass. The `small_run` move leaves `rg_train`'s tests green.

- [ ] **Step 5: Commit**

`git commit -m "feat(common): add settings, a hash-checked object store client and Postgres test fixtures"`

---

### Task 2: Inventory schema, migrations and the append-only audit log

**Files:**
- Create: `py/rg_common/src/rg_common/inventory.py`, `py/rg_wb/src/rg_wb/db.py`, `py/rg_wb/src/rg_wb/migrations/{env.py,script.py.mako,versions/0001_inventory.py}`, `py/rg_wb/src/rg_wb/cli.py` (with `db upgrade` only), `py/rg_wb/tests/test_rg_wb_schema.py`
- Modify: `py/rg_wb/pyproject.toml` (dependencies; `[project.scripts] rg-wb = "rg_wb.cli:app"`), `py/conftest.py` (`pg_template` runs `upgrade`), `Makefile` (`up` runs `uv run rg-wb db upgrade` after compose is up)

**Interfaces:**
- Consumes: `Settings.database_url` and the `pg_template` and `db_url` fixtures (Task 1).
- Produces:
  - `rg_common.inventory`:
    - `Base`, plus the enums `Level`, `Status` (D3's 8), `RunResult`, `TestStatus` (`PASS`/`WARN`/`FAIL`/`NA`), `Severity`, `FindingSource`, `FindingStatus` and `ApprovalDecision`.
    - ORM classes `Model`, `ModelVersion`, `ValidationRun`, `TestResult`, `Finding`, `Approval` and `AuditLog`, with exactly §10.3's columns. `meta`, `summary`, `details` and `payload` are `jsonb`, and timestamps are `timestamptz`.
    - `make_engine(url: str) -> Engine`.
    - `audit(session, *, actor: str, action: str, entity: str, entity_id: int, payload: dict[str, Any]) -> None`, which adds the row without committing.
  - `rg_wb.db.alembic_config(url: str) -> alembic.config.Config`, with `script_location` set to the package's `migrations` folder, and `rg_wb.db.upgrade(url: str) -> None`, which runs Alembic to head with it.

- [ ] **Step 1: Write the failing tests**

```python
def test_upgrade_creates_the_m5_tables(db_url) -> None:
    names = set(inspect(create_engine(db_url)).get_table_names())
    assert {"models", "model_versions", "validation_runs", "test_results", "findings",
            "approvals", "audit_log"} <= names
    assert not {"deployments", "monitoring_runs", "retrain_requests", "decision_log"} & names  # D2

@pytest.mark.parametrize("sql", ["update audit_log set actor = 'x'", "delete from audit_log",
                                 "truncate audit_log"])
def test_audit_log_is_append_only(db_url, sql) -> None:
    eng = make_engine(db_url)
    with Session(eng) as s, s.begin():
        audit(s, actor="anirud.dev", action="test", entity="models", entity_id=1, payload={})
    with pytest.raises(DBAPIError, match="append-only"), eng.begin() as c:
        c.execute(text(sql))
    with eng.connect() as c:
        assert c.execute(text("select count(*) from audit_log")).scalar() == 1

def test_a_change_and_its_audit_row_roll_back_together(db_url) -> None:
    eng = make_engine(db_url)
    with pytest.raises(RuntimeError), Session(eng) as s, s.begin():
        s.add(Model(name="m", purpose="p", owner="anirud.dev", materiality=Level.HIGH,
                    complexity=Level.HIGH, risk_tier=1))
        audit(s, actor="anirud.dev", action="model.register", entity="models", entity_id=0, payload={})
        raise RuntimeError
    with eng.connect() as c:
        assert c.execute(text("select count(*) from models")).scalar() == 0
        assert c.execute(text("select count(*) from audit_log")).scalar() == 0

def test_orm_matches_the_migrations(db_url) -> None:
    alembic.command.check(alembic_config(db_url))  # raises if autogenerate finds a difference
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_schema.py -q`
Expected: FAIL with `ModuleNotFoundError: rg_common.inventory`.

- [ ] **Step 3: Implement the models, `db.upgrade` and migration 0001**

The trigger is the one piece of SQL the migration writes by hand:

```sql
CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'audit_log is append-only: % refused', TG_OP; END $$;
CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only();
```

Unique constraints: `models.name`, and `model_versions (model_id, version)`.

- [ ] **Step 4: Run the tests and the checks**

Run: `make check py-test`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): add the inventory schema, its migration and the append-only audit log"`

---

### Task 3: Status machine, identities and tiers

**Files:**
- Modify: `py/rg_common/src/rg_common/inventory.py`
- Create: `py/rg_wb/src/rg_wb/identity.py`, `py/rg_wb/src/rg_wb/tiers.py`, `py/rg_wb/tests/test_rg_wb_status.py`, `py/rg_wb/tests/test_rg_wb_identity.py`

**Interfaces:**
- Produces:
  - `rg_common.inventory`:
    - `ALLOWED: Mapping[Status, frozenset[Status]]` (D3) and `TransitionError(Exception)`.
    - `transition(session, version: ModelVersion, to: Status, *, actor: str, payload: dict[str, Any] | None = None) -> None`. It checks the table, sets the status, and writes the audit row `version.transition` with `{"from", "to", **payload}`. It raises before changing anything.
  - `rg_wb.identity`:
    - `IdentityError(Exception)`.
    - `resolve(as_: str | None, settings: Settings) -> str`.
    - `refuse_developer(actor: str, developer: str, action: str) -> None`. Its message names the action, the actor and "spec 10.1".
  - `rg_wb.tiers`:
    - `tier_for(materiality: Level, complexity: Level) -> int`.
    - `TierRules(families: frozenset[str] | None, extra_tests: frozenset[str], shadow_days: int, revalidate_days: int, monitoring: str)`, where `families=None` means every family.
    - `TIER_RULES: dict[int, TierRules]` and `required(test_id: str, tier: int) -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
PAIRS = [(a, b) for a in Status for b in Status]

@pytest.mark.parametrize(("start", "to"), PAIRS)
def test_every_transition_is_allowed_or_refused(session, version_in, start, to) -> None:
    v = version_in(start)  # fixture: a ModelVersion row with that status, committed
    before = audit_count(session)
    if to in ALLOWED[start]:
        transition(session, v, to, actor="anirud.validator")
        assert v.status is to and audit_count(session) == before + 1
    else:
        with pytest.raises(TransitionError, match=f"{start.value} -> {to.value}"):
            transition(session, v, to, actor="anirud.validator")
        assert v.status is start and audit_count(session) == before

def test_allowed_table_is_d3() -> None:
    assert sum(len(t) for t in ALLOWED.values()) == 9
    assert Status.REJECTED not in ALLOWED[Status.APPROVED]

@given(st.lists(st.sampled_from(list(Status)), max_size=12))
def test_random_walks_only_take_allowed_steps(steps) -> None:  # pure: an in-memory ModelVersion
    ...  # apply each step that ALLOWED permits; assert every accepted step is in ALLOWED

@pytest.mark.parametrize(("mat", "cx", "tier"), [("HIGH", "HIGH", 1), ("HIGH", "MEDIUM", 1),
    ("HIGH", "LOW", 2), ("MEDIUM", "HIGH", 1), ("MEDIUM", "MEDIUM", 2), ("MEDIUM", "LOW", 3),
    ("LOW", "HIGH", 2), ("LOW", "MEDIUM", 3), ("LOW", "LOW", 3)])
def test_tier_matrix(mat, cx, tier) -> None:
    assert tier_for(Level[mat], Level[cx]) == tier

def test_tier_test_selection() -> None:
    assert required("ROB-001", 1) and not required("ROB-001", 2) and not required("OPS-001", 2)
    assert required("PERF-001", 3) and required("PAR-001", 3) and not required("PERF-002", 3)
    assert TIER_RULES[1].revalidate_days == 90 and TIER_RULES[1].shadow_days == 3

@pytest.mark.parametrize("given", ["Anirud.Dev", " anirud.dev", "anirud.dev ", "someone", None])
def test_identity_must_match_exactly(settings, monkeypatch, given) -> None:  # Review Focus 2
    monkeypatch.delenv("RG_IDENTITY", raising=False)
    with pytest.raises(IdentityError):
        resolve(given, settings)

def test_developer_is_refused(settings) -> None:
    with pytest.raises(IdentityError, match="approve.*anirud.dev.*spec 10.1"):
        refuse_developer("anirud.dev", "anirud.dev", "approve")
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_status.py py/rg_wb/tests/test_rg_wb_identity.py -q`
Expected: FAIL with `ImportError: cannot import name 'transition'`.

- [ ] **Step 3: Implement `transition`, `identity` and `tiers`**

- [ ] **Step 4: Run the tests and the checks**

Run: `make check py-test`
Expected: all pass. The parametrised test runs 64 cases.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): add the status machine, identity checks and risk tiers"`

---

### Task 4: `rg-train` saves the scikit-learn model and submits versions

**Files:**
- Create: `py/rg_train/src/rg_train/submit.py`, `py/rg_train/tests/test_rg_train_submit.py`
- Modify:
  - `py/rg_train/src/rg_train/run.py`: write `model.joblib` and `sklearn_sha256`. The developer comes from a `developer: str` parameter, which the CLI fills from `Settings().rg_developer_identity`.
  - `py/rg_train/src/rg_train/export.py`: add `"sklearn_sha256"` to `META_FIELDS`.
  - `py/rg_train/src/rg_train/cli.py`: the `submit` command.
  - `py/rg_train/pyproject.toml`: add `rg-common` and `joblib`.
  - `py/rg_train/tests/test_rg_train_export.py`: `FILES` gains `model.joblib`, and the run test checks the hash.
  - `scripts/make-test-model.py`: set `sklearn_sha256` if the meta it writes is checked against `META_FIELDS`.

**Interfaces:**
- Consumes: Task 1's object store and Task 2's inventory.
- Produces: `submit(artifact_dir: Path, session: Session, client: Any, bucket: str) -> ModelVersion`.
  - **Uploads:** `model.onnx`, `model.joblib`, `model_meta.json`, `eval.json` and `eval.html` to `models/<name>/<version>/`.
  - **Inserts** a `ModelVersion` with status `SUBMITTED`, `artifact_uri` and `artifact_sha256` for `model.onnx`, `meta` set to the parsed meta, and `developer`, `git_commit`, `dataset_sha256` and `feature_spec_version` copied from the meta.
  - **Audits** `version.submit` with the version number and every file's sha256.
  - **Raises `SubmitError`** when the model isn't registered, when the version already exists (D6), when a file is missing, or when a file's sha256 differs from `onnx_sha256` or `sklearn_sha256` in the meta.
  - **CLI:** `rg-train submit <artifact_dir>` prints the version and its S3 prefix.

- [ ] **Step 1: Write the failing tests**

```python
def test_run_saves_the_fitted_model(small_artifacts) -> None:  # session fixture: run(...) once
    meta = json.loads((small_artifacts / "model_meta.json").read_text())
    blob = (small_artifacts / "model.joblib").read_bytes()
    assert hashlib.sha256(blob).hexdigest() == meta["sklearn_sha256"]
    model = joblib.load(io.BytesIO(blob))
    x = np.asarray([g["features"] for g in meta["golden_vectors"]], dtype=np.float32)
    assert np.max(np.abs(model.predict_proba(x)[:, 1] - [g["raw"] for g in meta["golden_vectors"]])) <= 1e-5

def test_submit_uploads_and_inserts(session, s3, registered, small_artifacts) -> None:
    v = submit(small_artifacts, session, s3, "railguard")
    assert v.status is Status.SUBMITTED and v.version == 1 and v.developer == "anirud.dev"
    assert v.artifact_uri == "s3://railguard/models/fraud_gbm/1/model.onnx"
    keys = {o["Key"] for o in s3.list_objects_v2(Bucket="railguard")["Contents"]}
    assert {f"models/fraud_gbm/1/{n}" for n in SUBMITTED_FILES} == keys
    assert last_audit(session).action == "version.submit"

def test_submit_refuses_a_second_copy(session, s3, registered, small_artifacts) -> None:
    submit(small_artifacts, session, s3, "railguard")
    with pytest.raises(SubmitError, match="version 1 .* exists"):
        submit(small_artifacts, session, s3, "railguard")

def test_submit_refuses_an_unregistered_model(session, s3, small_artifacts) -> None: ...
def test_submit_refuses_a_folder_without_model_joblib(session, s3, registered, tmp_path) -> None: ...
def test_submit_refuses_a_changed_onnx(session, s3, registered, small_artifacts, tmp_path) -> None: ...
```

`registered` is a fixture that inserts `fraud_gbm` (HIGH/HIGH, owner `anirud.dev`). `small_artifacts` is a session fixture that calls `rg_train.run.run(small_run, 70, seed=5, trials=2, artifacts_dir=…)` once and returns `v1`. Later tasks reuse it.

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_train/tests/test_rg_train_submit.py -q`
Expected: FAIL with `ModuleNotFoundError: rg_train.submit`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `make check test`
Expected: all pass, Java included, because `make-test-model.py` still writes a valid meta.

- [ ] **Step 5: Commit**

`git commit -m "feat(train): save the fitted model next to the ONNX graph and submit versions to the inventory"`

---

### Task 5: `rg-wb` commands for models, versions, findings and the audit log

**Files:**
- Create: `py/rg_wb/src/rg_wb/actions.py`, `py/rg_wb/tests/test_rg_wb_cli.py`
- Modify: `py/rg_wb/src/rg_wb/cli.py`

**Interfaces:**
- Consumes: `resolve` and `refuse_developer`, `tier_for`, `audit` and `transition`.
- Produces:
  - In `actions`:
    - `register_model(session, *, actor, name, purpose, materiality, complexity) -> Model`
    - `open_finding(session, *, actor, model, version: int | None, severity, title, detail, source=FindingSource.VALIDATION) -> Finding`
    - `close_finding(session, *, actor, finding_id, resolution) -> Finding`
    - `ActionError(Exception)` for every refusal.
  - CLI. A global `--as` option goes in the typer callback. Every refusal prints its message to stderr and exits 1.
    - `model register --name --purpose --materiality --complexity`
    - `version list <name>` and `version show <name> <version>`. Show prints the status, developer, hashes, the latest run's result, open findings by severity, and any approval.
    - `finding list [--model] [--version] [--status]`
    - `finding open --model --version --severity --title --detail`
    - `finding close <id> --resolution`
    - `audit tail [-n 20]`

- [ ] **Step 1: Write the failing tests** (typer `CliRunner`, with `RG_DATABASE_URL` set to `db_url`)

```python
def test_register_sets_tier_and_audits(cli) -> None:
    r = cli("--as", "anirud.dev", "model", "register", "--name", "fraud_gbm", "--purpose", "p",
            "--materiality", "HIGH", "--complexity", "HIGH")
    assert r.exit_code == 0 and "Tier 1" in r.stdout
    assert "model.register" in cli("audit", "tail").stdout

def test_register_twice_is_refused(cli) -> None: ...  # exit 1, "already registered"

def test_finding_close_needs_a_resolution_and_an_independent_closer(cli, submitted) -> None:
    fid = open_finding_via_cli(cli, severity="MEDIUM")
    assert cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "").exit_code == 1
    r = cli("--as", "anirud.dev", "finding", "close", fid, "--resolution", "fixed")
    assert r.exit_code == 1 and "spec 10.1" in r.stderr
    assert cli("--as", "anirud.validator", "finding", "close", fid, "--resolution", "fixed").exit_code == 0

def test_version_list_and_show(cli, submitted) -> None:
    assert "SUBMITTED" in cli("version", "list", "fraud_gbm").stdout
    assert submitted.artifact_sha256[:12] in cli("version", "show", "fraud_gbm", "1").stdout

def test_unknown_identity_exits_1(cli) -> None:
    assert cli("--as", "mallory", "model", "register", ...).exit_code == 1
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_cli.py -q`
Expected: FAIL with "No such command 'model'".

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `make check py-test`
Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): register models and list versions, findings and the audit log"`

---

### Task 6: Evidence: hash-checked artifacts, the rebuilt dataset and recomputation

**Files:**
- Create: `py/rg_wb/src/rg_wb/evidence.py`, `py/rg_wb/src/rg_wb/metrics.py`, `py/rg_wb/tests/test_rg_wb_evidence.py`
- Modify: `py/rg_train/src/rg_train/evaluate.py` (rename `_sorted_ap` to `sorted_ap`, D7)

**Interfaces:**
- Consumes: `get_verified`, `ModelVersion`, and from `rg_train`: `build_dataset`, `calibrate` and `CalibrationTable`, `fit_logistic`, `rules_only`, `day_block_bootstrap` and `sorted_ap`.
- Produces:
  - `Artifacts(onnx: bytes, model: Any, meta: dict, eval: dict)`
  - `load_artifacts(version: ModelVersion, client, bucket) -> Artifacts`. It checks `model.onnx` against `artifact_sha256`, takes the meta from the version row (the inventory's copy, never the object store's), and checks `model.joblib` against `meta["sklearn_sha256"]` before calling `joblib.load`. A mismatch raises `IntegrityError` before any unpickling. `eval.json` isn't hash-checked: it is only compared against, so changing it can only add mismatch findings.
  - `Evidence`:
    - `artifacts`, `dataset: Dataset`, `run_dir: Path`
    - `raw: dict[str, Floats]` (keys `"train"` and `"test"`), `calibrated: Floats` (test)
    - `held: Bools` (test, `calibrated >= t_hold`)
    - `baselines: dict[str, ScoredModel]` (keys `"logistic_regression"` and `"rules_only"`)
    - `recomputed: dict[str, dict[str, Any]]` (keyed like `eval["models"]`)
    - `mismatches: list[str]`, `dataset_sha256: str` (the rebuilt dataset's), `dataset_matches: bool`
  - `gather(version, client, settings) -> Evidence`
  - `metrics.model_metrics(y, cents, days, score, *, t_hold, t_block, rules_hold_rate, seed) -> dict[str, Any]`. Its keys are the `COMPARED` paths plus `reliability` and `curves` for the charts.
  - `COMPARED = ("pr_auc", "pr_auc_ci.low", "pr_auc_ci.high", "roc_auc", "log_loss", "brier", "calibration_slope", "calibration_intercept", "at_t_hold.hold_rate", "at_t_hold.recall", "at_t_hold.precision", "at_t_hold.value_detection_rate", "recall_at_rules_hold_rate.recall")`
  - `compare(developer: dict, recomputed: dict, tol: float) -> list[str]`. It returns paths like `"champion.brier: 0.0001967 vs 0.0001968"`.

The definitions must match `rg_train.evaluate`'s documented ones: read its docstrings and `_rates`, `_ranked_recall`, `calibration_line` and `reliability`. The point metrics use `sklearn.metrics` and numpy in `rg_wb` (D7).

- [ ] **Step 1: Write the failing tests**

```python
def test_recomputation_matches_the_developer_on_the_small_model(settings, session, s3, submitted) -> None:
    ev = gather(submitted, s3, settings)
    assert ev.dataset_sha256 == submitted.dataset_sha256
    assert ev.mismatches == []
    assert set(ev.recomputed) == {"champion", "logistic_regression", "rules_only"}

def test_a_changed_eval_number_is_a_mismatch(settings, session, s3, submitted) -> None:
    tamper_eval(s3, submitted, ["models", "champion", "brier"], lambda b: b + 1e-5)
    assert [m.split(":")[0] for m in gather(submitted, s3, settings).mismatches] == ["champion.brier"]

def test_compare_handles_none() -> None:  # Review Focus 4
    dev = {"rules_only": {"brier": None, "pr_auc": 0.1}}
    assert compare(dev, {"rules_only": {"brier": None, "pr_auc": 0.1}}, 1e-6) == []
    assert compare(dev, {"rules_only": {"brier": 0.2, "pr_auc": 0.1}}, 1e-6) == ["rules_only.brier: None vs 0.2"]

def test_tampered_joblib_is_never_unpickled(settings, s3, submitted, monkeypatch) -> None:  # Review Focus 3
    s3.put_object(Bucket="railguard", Key="models/fraud_gbm/1/model.joblib", Body=b"not the model")
    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("unpickled"))
    with pytest.raises(IntegrityError, match="model.joblib"):
        load_artifacts(submitted, s3, "railguard")

def test_dataset_hash_mismatch_is_reported(settings, s3, submitted, session) -> None:
    submitted.meta = submitted.meta | {"dataset_sha256": "0" * 64}  # the inventory's copy, committed
    session.commit()
    assert gather(submitted, s3, settings).dataset_matches is False
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_evidence.py -q`
Expected: FAIL with `ModuleNotFoundError: rg_wb.evidence`.

- [ ] **Step 3: Implement `metrics`, `load_artifacts`, `gather` and `compare`**

- [ ] **Step 4: Run the tests and the checks**

Run: `make check py-test`
Expected: all pass. If the first test shows a mismatch, the cause is a definition, not a tolerance. Find the definition that differs, and don't loosen 1e-6.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): recompute the developer's numbers from the artifacts and the rebuilt dataset"`

---

### Task 7: Suite registry and the DATA, PERF, CAL and STAB tests

**Files:**
- Create:
  - `py/rg_wb/src/rg_wb/suite/{__init__.py,registry.py,thresholds.yaml,data.py,perf.py,cal.py,stab.py}`
  - `py/rg_wb/tests/test_rg_wb_suite_data.py`, `py/rg_wb/tests/test_rg_wb_suite_scores.py`
- Modify: `py/rg_common/tests/test_rg_common_gt_isolation.py` (add `rg_wb/src/rg_wb/suite/data.py` to `ALLOWED`)

**Interfaces:**
- Consumes: `Evidence` and `required`.
- Produces:
  - `Outcome(status: TestStatus, value: float | None, threshold: str | None, details: dict[str, Any])`
  - `SuiteTest(id: str, title: str, run: Callable[[Evidence, Mapping[str, Any]], Outcome])`
  - `TESTS: dict[str, SuiteTest]`, filled by `@suite_test("DATA-002", "Label maturity")` in each family module.
  - `load_thresholds() -> dict[str, Any]` and `SUITE_VERSION` (the `suite_version` in the yaml, `"1"`).
  - `run_suite(evidence: Evidence, tier: int, thresholds: Mapping[str, Any]) -> dict[str, Outcome]`, in catalogue order. A test that isn't required for the tier is NA.
  - The data tests take a frame, so a fixture can call them without a full `Evidence`. For example: `data_002(frame: pl.DataFrame, as_of_ms: int, maturity_days: int) -> Outcome`.

`thresholds.yaml` keys:
- `recompute_tolerance: 1.0e-6`
- `PERF-004: {warn_below_share_of_mean: 0.5}`
- `CAL-001: {slope: [0.8, 1.2], intercept_abs_max: 0.5}`
- `STAB-001: {warn: 0.10, fail: 0.25, bins: 10, floor: 1.0e-4}`
- `STAB-002: {warn: 0.25, bins: 10, floor: 1.0e-4}`
- the ROB, EXPL, PAR and OPS entries listed in Task 8

- [ ] **Step 1: Write the failing tests**

```python
def test_leaky_fixture_fails_data_002(dev_dataset) -> None:  # the §14 M5 acceptance check
    as_of_ms, maturity = dev_dataset.as_of_ms, dev_dataset.maturity_days
    leaky = dev_dataset.frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 0).then(as_of_ms).otherwise(pl.col("event_ms")).alias("event_ms"))
    assert data_002(dev_dataset.frame, as_of_ms, maturity).status is TestStatus.PASS
    out = data_002(leaky, as_of_ms, maturity)
    assert out.status is TestStatus.FAIL and out.value == 1

def test_data_001_flags_a_rate_outside_the_declared_range(dev_dataset) -> None: ...
def test_data_003_flags_overlapping_windows() -> None: ...       # Splits with valid overlapping train
def test_data_004_counts_duplicate_uetrs(dev_dataset) -> None: ...
def test_data_005_finds_gt_in_training_code_and_columns(tmp_path) -> None: ...  # a planted file and column

def test_perf_rules_on_known_numbers() -> None:
    ev = fake_evidence(champion={"pr_auc_ci.low": 0.3, "pr_auc_ci.high": 0.5, "recall_at_rules_hold_rate.recall": 0.9},
                       rules={"pr_auc": 0.001, "at_t_hold.recall": 0.07}, logistic={"pr_auc": 0.6})
    assert run_one("PERF-001", ev).status is TestStatus.PASS
    assert run_one("PERF-002", ev).status is TestStatus.PASS
    assert run_one("PERF-003", ev).status is TestStatus.FAIL   # 0.5 < 0.6: CI entirely below

def test_perf_004_skips_days_without_fraud() -> None:  # D8
    out = perf_004(days=[49, 49, 50, 50, 51], y=[1, 0, 0, 0, 1], held=[1, 0, 0, 0, 0], share=0.5)
    assert out.details["daily_recall"] == {49: 1.0, 50: None, 51: 0.0} and out.status is TestStatus.WARN

@pytest.mark.parametrize(("slope", "intercept", "status"), [(1.0, 0.0, "PASS"), (0.79, 0.0, "FAIL"),
    (1.2, 0.5, "PASS"), (1.0, -0.51, "FAIL")])
def test_cal_001_bounds(slope, intercept, status) -> None: ...

def test_psi_of_identical_samples_is_zero_and_of_shifted_ones_fails() -> None:
    rng = np.random.default_rng(1); a = rng.normal(size=50_000)
    assert psi(a, a, bins=10, floor=1e-4) == pytest.approx(0.0, abs=1e-12)
    assert psi(a, a + 1.0, bins=10, floor=1e-4) > 0.25

def test_csi_bins_a_binary_feature_in_two() -> None: ...

def test_tier_3_marks_rob_na(small_evidence) -> None:
    out = run_suite(small_evidence, 3, load_thresholds())
    assert list(out) == CATALOGUE_ORDER and out["ROB-001"].status is TestStatus.NA
    assert "not required at Tier 3" in out["ROB-001"].details["reason"]
```

`dev_dataset` builds `build_dataset(small_run, 70)` once per session. `fake_evidence` builds an `Evidence` whose `recomputed` holds only the given values. `small_evidence` is `gather()` on the submitted small model (session scope, from Task 6).

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_suite_data.py py/rg_wb/tests/test_rg_wb_suite_scores.py -q`
Expected: FAIL with `ModuleNotFoundError: rg_wb.suite`.

- [ ] **Step 3: Implement the registry, the thresholds file and the four families**

Read DATA-001's ranges from `null_rate_max` and `sentinel_rate` in `features.v1.yaml`.

- [ ] **Step 4: Run the tests and the checks**

Run: `make check py-test`
Expected: all pass, the `gt_` isolation test included.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): add the test registry with the data, performance, calibration and stability tests"`

---

### Task 8: ROB, EXPL, PAR, OPS, FAIR and DOC, and reasons in `scorer.jar parity`

**Files:**
- Create:
  - `py/rg_wb/src/rg_wb/suite/{rob.py,expl.py,par.py,ops.py,doc.py}`, `py/rg_wb/src/rg_wb/scorer_jar.py`
  - `py/rg_wb/tests/fake_scorer.py`, `py/rg_wb/tests/test_rg_wb_suite_model.py`
- Modify:
  - `java/scorer/src/main/java/com/railguard/scorer/cli/Cli.java`: each `parity` output line gains `"reasons"`, the result of `ReasonCodes.from(List.of(), vector, meta.reasonReference(), spec)`. These are model reasons only, at most 3.
  - `java/scorer/src/test/java/com/railguard/scorer/cli/CliTest.java`
  - `py/rg_wb/src/rg_wb/suite/thresholds.yaml`

**Interfaces:**
- Consumes: `Evidence` (`artifacts.model` is the D5 model) and `Settings.rg_scorer_cmd`.
- Produces:
  - `scorer_jar.parity(cmd: str, onnx: Path, meta: Path, *, golden: bool = False, fixture: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]`. It returns the stdout lines and the stderr summary. Exit code 1 means a parity failure and still returns the data. Any other non-zero exit raises `ScorerJarError`.
  - `scorer_jar.bench(cmd: str, onnx: Path, meta: Path, vectors: int) -> dict[str, Any]`.
  - The fake (`fake_scorer.py`) reproduces the jar's argument handling and output format. It scores with onnxruntime in Python and gives reasons with a 15-line Python version of §9.5. Tests point `rg_scorer_cmd` at `f"{sys.executable} {fake}"`.

Thresholds:
- `ROB-001: {perturbation: 0.10, warn_flip_share: 0.05}`
- `ROB-002: {rows: 2000, grid: 9, seed: 7}`
- `EXPL-001: {rows: 2000, seed: 7}`
- `EXPL-002: {warn_below: 0.60, max_payments: 2000, seed: 7}`
- `PAR-001: {fail_above: 1.0e-5}`, `PAR-002: {fail_above: 1.0e-5}`
- `OPS-001: {warn_p99_ms: 2.0, vectors: 100000}`

- [ ] **Step 1: Write the failing tests**

Java (`CliTest`):

```java
@Test void parityLinesCarryModelReasons() {
  // run parity --golden on the test model; every line has "reasons", a list of at most 3 codes
  // from contracts' reason-code enum, equal to ReasonCodes.from(List.of(), v, refs, spec)
}
```

Python:

```python
def test_rob_001_counts_flips_over_held_rows() -> None:
    ev = toy_evidence(threshold_feature=0)  # a stub model that holds when feature 0 > 1.0
    out = rob_001(ev, perturbation=0.10)
    assert out.details["flip_share"]["amount_log"] == pytest.approx(expected_share)  # from the toy data
    assert out.status is TestStatus.WARN

def test_rob_001_leaves_sentinels_alone() -> None: ...
def test_rob_002_detects_a_reversed_direction() -> None: ...  # stub model decreasing in an "up" feature

def test_expl_002_agreement_formula() -> None:
    assert agreement([["NEW_PAYEE", "YOUNG_ACCOUNT"], []], [["NEW_PAYEE", "AMOUNT_HIGH"], ["AMOUNT_HIGH"]]) == 0.25

def test_model_tests_on_the_small_model(small_evidence, settings) -> None:
    out = run_suite(small_evidence, 1, load_thresholds())
    assert out["PAR-001"].status is TestStatus.PASS and out["PAR-001"].value <= 1e-5
    assert out["PAR-002"].status is TestStatus.PASS
    assert out["EXPL-001"].status is TestStatus.PASS and len(out["EXPL-001"].details["importance"]) == 25
    assert 0.0 <= out["EXPL-002"].value <= 1.0
    assert out["FAIR-001"].status is TestStatus.NA and "no protected attributes" in out["FAIR-001"].details["reason"]
    assert out["DOC-001"].status is TestStatus.PASS

def test_doc_001_counts_empty_values() -> None:
    assert doc_001({**full_meta(), "git_commit": ""}).status is TestStatus.FAIL
    assert doc_001({**full_meta(), "t_block": 0.0}).status is TestStatus.PASS

def test_scorer_jar_error_is_raised_on_a_crash(tmp_path) -> None: ...  # a cmd that exits 2
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_suite_model.py -q`, then `cd java && ./gradlew :scorer:test --tests '*CliTest*'`
Expected: Python fails on the import; Java fails because the parity line has no `reasons`.

- [ ] **Step 3: Implement the six families, `scorer_jar`, the fake and the Java change**

- [ ] **Step 4: Run the tests and the checks**

Run: `make check test`
Expected: all pass, Java included. Every catalogue ID from §10.6 is now in `TESTS`: `test_catalogue_is_complete` asserts the exact list of 22.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): add the robustness, explainability, parity, latency, fairness and model card tests"`

---

### Task 9: `rg-wb validate`, automatic findings and the report

**Files:**
- Create:
  - `py/rg_wb/src/rg_wb/validate.py`
  - `py/rg_wb/src/rg_wb/report/{__init__.py,charts.py,render.py,honesty.py}`, `py/rg_wb/src/rg_wb/report/templates/report.html.j2`
  - `py/rg_wb/tests/test_rg_wb_validate.py`, `py/rg_wb/tests/test_rg_wb_report.py`
- Modify:
  - `py/rg_wb/src/rg_wb/cli.py`: `validate` and `report open`
  - `py/rg_common/tests/test_rg_common_gt_isolation.py`: add `rg_wb/src/rg_wb/report/honesty.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `validate(session, client, settings, *, name: str, version: int, actor: str, thresholds: Mapping[str, Any] | None = None) -> ValidationRun`. `thresholds` defaults to `load_thresholds()`, and tests pass an override. The steps, in order:
    1. Refuse the developer (D4). Accept `SUBMITTED`, transitioning it to `IN_VALIDATION` and committing; also accept `IN_VALIDATION` (D3).
    2. Insert the run row with `validator`, `suite_version` and `started_at`, and commit.
    3. `gather`, then `run_suite`.
    4. Write all the results in one transaction: the `test_results` rows; `finished_at`, `result` and `summary` on the run (counts by status, key metrics with their intervals, mismatches, seconds per step); D10's findings plus D7's HIGH findings; the report upload; and `transition` to `VALIDATED_PASS` or `VALIDATED_FAIL`.
  - `render.build_context(evidence, outcomes, run, version, model, findings) -> dict[str, Any]`, which is JSON-serialisable and holds the charts as base64 PNGs.
  - `render.render_html(context: dict[str, Any], decision: dict[str, Any] | None = None) -> str`.
  - `render.render_pdf(html: str) -> bytes | None`, which returns `None` when `weasyprint` can't load its system libraries (`ImportError` or `OSError`).
  - The report keys are `reports/<name>/<version>/run-<id>/report.html`, `report.pdf` (when there is one) and `context.json`. A copy goes to `settings.rg_reports_dir`, and `report open` downloads the latest run's report, checks its sha256 and opens it with `webbrowser`.
  - The template has §10.7's 11 sections, in order, under these exact `<h2>` titles: Cover, Summary, Model description, Data, Test results, Charts, Findings, Limitations, Conditions of approval, Sign-off, Appendix. The Limitations section cites the measured EXPL-002 agreement and ADR-010's 6-partition mismatch rate (10 of 50,000 payments, 0.02%). Jinja autoescape is on.

- [ ] **Step 1: Write the failing tests**

```python
def test_validate_passes_the_small_model(settings, session, s3, submitted) -> None:
    run = validate(session, s3, settings, name="fraud_gbm", version=1, actor="anirud.validator")
    assert run.result is RunResult.PASS and submitted.status is Status.VALIDATED_PASS
    assert count(session, TestResult, run_id=run.id) == 22
    html = get_verified(s3, *parse_s3_uri(run.report_uri), run.report_sha256).decode()
    assert BANNER in html and all(f"<h2>{t}</h2>" in html for t in SECTIONS)
    assert [a.action for a in audits(session)][-1] == "version.transition"

def test_a_fail_opens_a_high_finding_and_fails_the_version(settings, session, s3, submitted, monkeypatch) -> None:
    strict = load_thresholds() | {"CAL-001": {"slope": [5.0, 6.0], "intercept_abs_max": 0.5}}
    run = validate(session, s3, settings, name="fraud_gbm", version=1, actor="anirud.validator", thresholds=strict)
    assert run.result is RunResult.FAIL and submitted.status is Status.VALIDATED_FAIL
    assert [(f.severity, f.title[:7]) for f in open_findings(session)] == [(Severity.HIGH, "CAL-001")]

def test_a_warn_opens_a_medium_finding(...) -> None: ...  # STAB-001 warn threshold lowered to 0
def test_validate_refuses_the_developer(...) -> None: ...  # IdentityError; status stays SUBMITTED; no run row

def test_validate_after_a_crash_resumes(settings, session, s3, submitted, monkeypatch) -> None:  # Review Focus 1
    monkeypatch.setattr(validate_module, "gather", boom)
    with pytest.raises(RuntimeError):
        validate(...)
    assert submitted.status is Status.IN_VALIDATION and count(session, Finding) == 0
    monkeypatch.undo()
    run = validate(...)
    assert run.result is RunResult.PASS and count(session, TestResult) == 22

def test_report_escapes_user_text() -> None:  # Review Focus 5
    html = render_html(minimal_context(finding_title="<script>x</script>", conditions='a & "b"'))
    assert "<script>x" not in html and "&lt;script&gt;" in html and "&amp;" in html

def test_report_says_what_it_does_not_hold() -> None:
    html = render_html(minimal_context())
    assert "validation_runs" in html and "ground truth: information a real bank would not have" in html

def test_pdf_is_skipped_without_system_libraries(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "weasyprint", None)  # import raises ImportError
    assert render_pdf("<html></html>") is None
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_validate.py py/rg_wb/tests/test_rg_wb_report.py -q`
Expected: FAIL with `ModuleNotFoundError: rg_wb.validate`.

- [ ] **Step 3: Implement `validate`, the charts, the template and the two commands**

The charts are the six in §10.7: PR curves for the champion and both baselines, the reliability diagram, score distributions for train and test, CSI by feature, daily recall (D8) and SHAP importance.

- [ ] **Step 4: Run the tests and the checks**

Run: `make check py-test`
Expected: all pass. Open one rendered report and check it by eye: every section, every chart, and the banner.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): validate versions, open findings automatically and write the validation report"`

---

### Task 10: `approve` and `reject`

**Files:**
- Modify: `py/rg_wb/src/rg_wb/actions.py`, `py/rg_wb/src/rg_wb/cli.py`
- Create: `py/rg_wb/tests/test_rg_wb_approve.py`

**Interfaces:**
- Consumes: `transition`, `refuse_developer`, `TIER_RULES`, `render_html` and `context.json` (D11).
- Produces:
  - `approve(session, client, settings, *, name, version, actor, conditions: str) -> Approval`. The checks run in this order, and each has its own message:
    1. The approver isn't the developer. The message ends with "approval must be independent (spec 10.1)". This check comes first, so who acts is settled before what state the version is in.
    2. The status is `VALIDATED_PASS`. The message names the current status.
    3. No HIGH finding on the version is open. The message lists the finding IDs.

    On success it writes the `approvals` row (`APPROVE`, conditions, `revalidate_by_sim_day` from D13), transitions to `APPROVED`, uploads `report-signed.html` and moves the run's report fields to it (D11). All of that is one transaction.
  - `reject(..., reason: str) -> Approval` works the same way, from `VALIDATED_PASS` or `VALIDATED_FAIL` to `REJECTED`, with a non-empty reason stored in `conditions`.
  - CLI: `approve <name> <version> --conditions "..."` and `reject <name> <version> --reason "..."`, with exit code 1 and the message on any refusal.

- [ ] **Step 1: Write the failing tests**

```python
def test_developer_cannot_approve(cli, validated) -> None:
    r = cli("--as", "anirud.dev", "approve", "fraud_gbm", "1", "--conditions", "")
    assert r.exit_code == 1 and "approval must be independent (spec 10.1)" in r.stderr
    assert status_of(validated) is Status.VALIDATED_PASS

def test_open_high_finding_blocks_approval(cli, validated) -> None:
    fid = open_finding_via_cli(cli, severity="HIGH")
    r = cli("--as", "anirud.validator", "approve", "fraud_gbm", "1", "--conditions", "c")
    assert r.exit_code == 1 and f"#{fid}" in r.stderr

def test_validator_approves_and_the_report_is_signed(cli, validated, s3, session) -> None:
    r = cli("--as", "anirud.validator", "approve", "fraud_gbm", "1", "--conditions", "Monitor daily")
    assert r.exit_code == 0 and status_of(validated) is Status.APPROVED
    a = only(session, Approval)
    assert a.revalidate_by_sim_day == validated.meta["label_as_of_day"] + 90
    run = latest_run(session)
    assert run.report_uri.endswith("report-signed.html")
    signed = get_verified(s3, *parse_s3_uri(run.report_uri), run.report_sha256).decode()
    assert "anirud.validator" in signed and "APPROVE" in signed and "Monitor daily" in signed

def test_approving_twice_is_refused(cli, validated) -> None: ...      # second: "status is APPROVED"
def test_approve_before_validation_is_refused(cli, submitted) -> None: ...
def test_reject_needs_a_reason_and_ends_in_rejected(cli, validated) -> None: ...
def test_rejecting_an_approved_version_is_refused(cli, validated) -> None: ...   # D3: use RETIRED
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest py/rg_wb/tests/test_rg_wb_approve.py -q`
Expected: FAIL with "No such command 'approve'".

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run the tests and the checks**

Run: `make check py-test`
Expected: all pass, with `rg_wb` line coverage at 85% or more in the coverage report.

- [ ] **Step 5: Commit**

`git commit -m "feat(wb): approve and reject versions, with independence and open-finding checks"`

---

### Task 11: `make demo-m5`, the full-world validation, docs and the clean clone

**Files:**
- Create: `scripts/demo-m5.sh`
- Modify: `Makefile` (`validate`, `approve` and `demo-m5`), `README.md`, `PROGRESS.md`, `docs/adr/001-monorepo.md`

**Interfaces:**
- Consumes: the `rg-train submit` and `rg-wb` commands.
- Produces:
  - `make validate VERSION=<n>` and `make approve VERSION=<n> CONDITIONS="..."` default to model `fraud_gbm` and act as `RG_VALIDATOR_IDENTITY`. Without `VERSION`, make exits with an error.
  - `make demo-m5` does the following and exits non-zero on any unexpected outcome:
    1. Print the synthetic-data notice.
    2. Pick the newest `artifacts/v<N>` that has `model.joblib`. If there is none, run `DEMO_NO_OPEN=1 scripts/demo-m3.sh`, which trains a new one.
    3. Reset the inventory (D13). Bring up `postgres`, `objectstore` and `objectstore-init`, then run `rg-wb db upgrade`. Build `scorer.jar`.
    4. As `anirud.dev`: `rg-wb model register --name fraud_gbm --purpose "Hold or block suspected fraud on simulated instant payments" --materiality HIGH --complexity HIGH`, then `rg-train submit artifacts/v<N>`.
    5. As `anirud.validator`: `rg-wb validate fraud_gbm <N>`, which prints the 22 results. Then `rg-wb report open fraud_gbm <N>`, skipped when `DEMO_NO_OPEN` is set.
    6. As `anirud.dev`: `rg-wb approve …`. It must exit 1, and the demo prints the message.
    7. As `anirud.validator`: `rg-wb approve fraud_gbm <N> --conditions "Daily monitoring (Tier 1); revalidate by sim-day <due>."`.
    8. `rg-wb version show fraud_gbm <N>`, then `rg-wb audit tail -n 20`.

- [ ] **Step 1: Write `demo-m5.sh` and the make targets, and run them**

Run: `make demo-m5 2>&1 | tee <scratchpad>/demo-m5.log`. Record the wall time and the peak memory of `validate` with `/usr/bin/time -l`.
Expected: "M5 demo passed.", with the result `PASS`, the developer's refusal printed, `APPROVED`, and an audit trail of `model.register`, `version.submit`, `version.transition` ×3 (IN_VALIDATION, VALIDATED_PASS, APPROVED) and `approval.decide`. Plus the `validation.findings` rows if any test warned.

If the full-world run fails a test, don't touch a threshold. Report the test, its value and its threshold to Anirud, because that is a real finding about the model (§2.6).

- [ ] **Step 2: Run the earlier demos once more, one at a time**

Run: `make demo-m2`, then `make e2e`, then `make demo-m4`.
Expected: each passes as in M4. `make up` now also migrates.

- [ ] **Step 3: Update README, PROGRESS and ADR-001**

- **README:**
  - The workbench and `make demo-m5`.
  - A paragraph saying plainly that one person plays both roles in this project, and that the point is the mechanism: the code enforces the separation a bank would require (§10.1).
  - The validation results from the report, each with its source: the key metrics with their intervals, calibration slope and intercept, PAR-001 and PAR-002, OPS-001 p99, the EXPL-002 agreement and the findings.
  - Status: M5 done.
- **PROGRESS:** the M5 entry, with the done items, D1 to D13 and every ledger ruling, the tests (Python and Java counts), coverage per package, the demo output and timings, the peak memory, the stubs (the file model source, until M6) and Open. Open covers: PDF reports waiting on pango, and `promote`, `retire`, `due` and `compare-shadow` (M6 and M8).

- [ ] **Step 4: Clean clone**

Run: `git clone /Users/anirud/railguard <scratchpad>/m5-clean && cd <scratchpad>/m5-clean && make bootstrap && make demo-m5`
Expected: "M5 demo passed." Paste the output into PROGRESS. This trains a model and may generate the full world, so expect roughly 15 to 25 minutes and up to 9 GB of memory. Run nothing else at the same time.

- [ ] **Step 5: Commit**

`git commit -m "docs: record M5's demo, validation results and decisions"`

---

## Self-review notes

- **Spec coverage.** Every M5 item in §14 has a task:

  | §14 item | Task |
  | --- | --- |
  | Inventory schema and migrations | 2 |
  | Audit trigger | 2 |
  | Status machine | 3 |
  | Identities | 3 |
  | The full test catalogue | 7, 8 |
  | Independent recomputation | 6 |
  | Findings | 5, 9 |
  | Report (HTML, PDF if WeasyPrint works) | 9 |
  | Approve, reject | 10 |
  | Tier rules | 3, 7 |
  | `rg-train submit` (§8.8) | 4 |

  The acceptance checks are covered:
  - every transition: `test_every_transition_is_allowed_or_refused`
  - the audit trigger: `test_audit_log_is_append_only`
  - the leaky fixture failing DATA-002: `test_leaky_fixture_fails_data_002`
  - every report section: `test_validate_passes_the_small_model`

  `promote`, `retire`, `compare-shadow` and `due` are §10.2 commands that §14 assigns to M6 and M8 (D13).
- **Types.** `Status`, `TestStatus` and `Outcome` keep one spelling throughout. Task 6 defines `Evidence`, and Tasks 7 to 9 use those field names. Task 4 adds `sklearn_sha256` to `META_FIELDS`, and Task 8's DOC-001 checks the same tuple.
- **The fixtures, in one place.** Task 1 puts `small_run`, `pg_template`, `db_url`, `s3` and `settings` in `py/conftest.py`. Task 4 adds `small_artifacts` and `registered`. `submitted` (a function fixture: `registered` plus `submit(small_artifacts)`), `small_evidence` and `validated` (a function fixture: `submitted` plus `validate`) go in `py/rg_wb/tests/conftest.py` as Tasks 6 and 9 first need them.
