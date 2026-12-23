# Threat model

This document covers the eight threats Railguard defends against: the seven in spec §12.6 and the Kubernetes Secret that M9 added. For each one it names the control, the tests that prove the control works, and the risk that remains. The last section covers the loan files that M10 added. Every test named here exists in the repo at the commit that adds this file; a control with no automated test says so.

Railguard is a portfolio project that runs on one laptop. Its payments are synthetic, and its only real data is Freddie Mac's public loan sample, which names no borrower. Its controls are modelled on what a bank would need, but nothing here has faced a real attacker, and no one has run a penetration test. Every service listens on `127.0.0.1` or inside the Docker or kind network. Postgres, the object store and Grafana ask for the passwords in `.env`, and the other services accept any caller. The residual risks below assume an attacker who can reach those ports or the files on the laptop.

## A tampered model artifact

| | |
| --- | --- |
| Threat | Someone changes `model.onnx` in the object store after the validator approved it, so the scorer would decide with a model nobody validated. |
| Control | The scorer downloads the model from `registry-api`, hashes it and refuses it unless the sha256 matches the inventory's `onnx_sha256` and the deployment's hash. It then scores the model's 100 golden vectors and refuses it if any raw score is more than 1e-5 off, or any calibrated score more than 1e-12. A refusal logs one WARN line, counts in `railguard_model_refused_total{reason="sha256"}` and leaves the current model serving. The workbench checks a version's file hashes before it loads anything and never unpickles a `model.joblib` whose hash differs. |
| Tests | `java/scorer/src/test/java/com/railguard/scorer/registry/ArtifactVerifierTest.java`: `oneFlippedByteIsRefusedForSha256`, `aDeploymentHashThatDisagreesWithTheInventoryIsRefused`, `aMetaHashThatDisagreesWithTheDeploymentIsRefused`, `wrongGoldenVectorIsRefusedBySmokeTest`. `ModelSyncTest.java`: `refusedChampionLeavesTheCurrentOneServing`. `py/rg_wb/tests/test_rg_wb_evidence.py`: `test_tampered_artifact_is_never_unpickled`. `py/rg_wb/tests/test_rg_wb_validate.py`: `test_a_model_joblib_changed_after_submit_stops_validate`. End to end, `scripts/e2e.sh` (`make e2e`) plants a champion with a tampered artifact and fails unless the scorer refuses it. |
| Residual risk | The inventory's hash is the root of trust. Anyone who can write to Postgres can replace the artifact and its hash together, and the scorer will load the result. `registry-api` passes the artifact through without checking it (`test_artifact_is_passed_through_unverified` pins that design), so the scorer is the only check on the live path. The workbench would notice at the next validation, because it checks the files against the append-only `version.submit` audit row as well. A refused champion is downloaded again on every sync. |

## An unapproved model reaching the scorer

| | |
| --- | --- |
| Threat | A model goes live without passing validation and approval: a developer skips the workbench, or a version that failed is promoted anyway. |
| Control | Only `rg-wb promote` opens a deployment, and it accepts only an APPROVED version or the current shadow. Approval needs a passed validation. `registry-api` serves only open deployments. The scorer refuses any version whose status isn't APPROVED or DEPLOYED, and it checks status before it checks the hash. |
| Tests | `ArtifactVerifierTest.java`: `submittedStatusIsRefused` (SUBMITTED, REJECTED and RETIRED), `aStatusRefusalComesBeforeASha256One`. `py/rg_wb/tests/test_rg_wb_promote.py`: `test_submitted_and_retired_versions_cannot_be_promoted`. `py/rg_wb/tests/test_rg_wb_approve.py`: `test_approve_before_validation_is_refused`. End to end, `scripts/e2e.sh` plants an unapproved version as champion straight into the inventory, as a write that skipped the workbench would, and fails unless the scorer refuses it. |
| Residual risk | The scorer trusts the status in the inventory. A direct database write that sets a version to APPROVED and opens a deployment gets past every check above. The database allows a model only one open deployment of each mode (`test_a_model_has_one_open_deployment_of_each_mode`), so such a write has to end the real champion's deployment first. |

## Replayed or duplicated payments

| | |
| --- | --- |
| Threat | The same payment arrives twice, from a client retry, a replay or a scorer restart, and gets two decisions. |
| Control | The scorer drops any payment whose UETR it has seen in the last 7 days of event time, using a RocksDB store backed by a changelog topic. Kafka Streams runs with exactly-once, so a decision, its state change and its input offset commit together ([ADR-008](adr/008-exactly-once-and-uetr-dedupe.md)). The monitor also ignores a redelivered batch. |
| Tests | `java/scorer/src/test/java/com/railguard/scorer/topology/ScorerTopologyTest.java`: `duplicateUetrProducesNoSecondDecision`, `dedupeEntryIsKeptWithinRetention`, `aPaymentDatedFarAheadDoesNotMakeTheScorerForgetTheOthers`. `UetrDedupeProcessorTest.java`: `aPaymentIsForgottenAfterSevenDaysAndNotBefore`, `wildDatesNeitherEmptyTheStoreNorStopTheScans`. `ScorerKafkaIntegrationTest.java` (Testcontainers Kafka): `endToEndWithExactlyOnce`, `duplicateAfterRestartIsStillDroppedEvenWithEmptyLocalState`. `py/rg_monitor/tests/test_rg_monitor_consumer.py`: `test_redelivered_batch_adds_nothing`, `test_same_uetr_new_offset_counts_duplicate`. End to end: `make e2e` sends 1% duplicates and checks they add no decisions, `make e2e-kill` kills the scorer mid-replay and checks for no lost or duplicate decision, and `make k8s-demo` checks the same across a rolling update. |
| Residual risk | A duplicate that arrives more than 7 to 8 days of event time after the original gets a second decision: old entries leave once a simulated day. If most of a thousand payments in a row on one partition are dated far ahead, the partition forgets the ones before them. The scan reads the whole store, and its cost above about 1.2 million entries wasn't measured ([ADR-008](adr/008-exactly-once-and-uetr-dedupe.md)). |

## Malformed or hostile XML

| | |
| --- | --- |
| Threat | A pacs.008 message that exhausts the scorer's memory or CPU (a billion-laughs payload, a huge message) or reads local files through an external entity. |
| Control | The scorer rejects any message over 65,536 bytes before it parses anything. Its parser disallows a DOCTYPE and allows no external DTD or schema, and every message must pass the pacs.008 XSD. A rejected message goes to the dead-letter topic with an error code. The Python side only renders messages and parses its own samples, with an `lxml` parser that resolves no entities, loads no DTD and has no network access. |
| Tests | `java/scorer/src/test/java/com/railguard/scorer/ingest/HostileXmlTest.java`: `deepBillionLaughsIsRejectedQuickly`, `externalEntityIsNeverRead`, `oversizeMessageIsRejectedBeforeParsing`, `plainTextAndEmptyAreParseErrors`. `ScorerTopologyTest.java`: `everyDlqGoldenSampleLandsOnDlqWithItsCode`. `py/rg_common/tests/test_rg_common_pacs008.py`: `test_parser_never_resolves_entities`. End to end, `make e2e` sends 0.1% malformed messages and checks that the DLQ count equals the malformed count. |
| Residual risk | A message under 64 KiB that passes the XSD reaches the feature code, which trusts its fields after validation. The date is the riskiest of them. A payment dated years ago makes a new account look old, so the young-account rule (R003) no longer applies to it. One dated far ahead freezes the counts of its payer and its payee until later payments pass that date, and its own decision can take 12 minutes, because every payment before that date goes first. Two payments of more than $46 quadrillion from one account in a day overflow its daily total, and the monitor then refuses the account's next decision, so that one is never logged. A bank would compare the date with its own clock, but Railguard's payments carry simulated dates, so it can't. |

## Poisoned labels

| | |
| --- | --- |
| Threat | False fraud labels teach a model to miss fraud or flag good payments, or make the monitor's numbers lie. |
| Control | Training reads labels only from the simulator's `labels.parquet` in the world folder. The workbench doesn't trust the developer: it rebuilds the dataset from the world, checks its sha256 against the one training recorded, rescores the test days with the ONNX model and recomputes every number in `eval.json`, which must match to 1e-6. Ground-truth `gt_` columns exist only in the simulator and the honesty modules, so no model can train on them. |
| Tests | `py/rg_wb/tests/test_rg_wb_evidence.py`: `test_dataset_hash_mismatch_is_reported`, `test_a_changed_eval_number_is_a_mismatch`, `test_an_eval_json_changed_after_submit_is_all_mismatches`, `test_recomputation_matches_the_developer_on_the_small_model`. `py/rg_wb/tests/test_rg_wb_validate.py`: `test_mismatches_and_a_changed_dataset_open_high_findings_but_do_not_fail`. `py/rg_common/tests/test_rg_common_gt_isolation.py`: `test_gt_columns_only_in_allowed_modules`. |
| Residual risk | A changed dataset or a mismatched number opens a HIGH finding but doesn't fail the version on its own (that test's name says so); the validator has to act on the finding. The hash check catches labels changed after training, not labels poisoned before it, because the workbench rebuilds from the same world folder. The monitor reads labels from the `payments.labels.v1` Kafka topic, which has no authentication: a forged label there could open a monitoring finding, release a retrain request (the worker counts labels in `label_log`) or skew `compare-shadow`'s early recall. It can't change a training set. No test forges a label on the topic. |

## Secrets in the repo

| | |
| --- | --- |
| Threat | A password or key gets committed and pushed. |
| Control | `make bootstrap` copies `.env.example` to `.env`, which `.gitignore` excludes, and every service reads its credentials from `.env`. The example values are placeholders for a local stack (the Postgres password is `railguard-local-only`). The `secrets` CI job runs gitleaks 8.30.1, pinned by digest, over the full history on every push. |
| Tests | No unit test. The CI job `.github/workflows/secrets.yml` is the check; it passed at b1000f0 (run 50722903128, PROGRESS M9 entry). Nothing tests `.gitignore` itself. |
| Residual risk | gitleaks runs with its default rules, so a secret in a format they don't know gets through. The placeholder credentials are public, so anyone who can reach a port on the laptop can sign in to Postgres or the object store. Every process running as the user can read `.env`. |

## Self-approval

| | |
| --- | --- |
| Threat | The person who built a model also validates and approves it, which removes the second line. |
| Control | The workbench accepts only the two configured identities, `anirud.dev` and `anirud.validator`, spelled exactly. It refuses to let a version's developer validate, approve, reject, promote, retire or compare it. `rg-train submit` refuses a meta whose developer isn't the configured one. Every inventory change writes an audit row in the same transaction, and a Postgres trigger makes the audit log append-only. |
| Tests | `py/rg_wb/tests/test_rg_wb_identity.py`: `test_identity_must_match_exactly`, `test_developer_is_refused`. `test_rg_wb_approve.py`: `test_developer_cannot_approve`. `test_rg_wb_validate.py`: `test_validate_refuses_the_developer`. `test_rg_wb_promote.py`: `test_developer_cannot_promote_or_retire`. `test_rg_wb_shadow.py`: `test_compare_shadow_refuses_the_developer`. `py/rg_train/tests/test_rg_train_submit.py`: `test_submit_command_refuses_a_developer_other_than_the_configured_one`. `py/rg_wb/tests/test_rg_wb_schema.py`: `test_audit_log_is_append_only`, `test_a_change_and_its_audit_row_roll_back_together`. |
| Residual risk | An identity is a name passed with `--as` or `RG_IDENTITY`, not an authenticated user, and one person holds both roles in this project. A Postgres superuser can drop the trigger. |

## The cluster's Secret

| | |
| --- | --- |
| Threat | On kind, database and object-store credentials leak into a rendered manifest, a command line or shell history. |
| Control | The chart takes every credential from the Secret `railguard`, filled from the values `secret.*`, and refuses to render without them. `scripts/k8s-up.sh` writes those values to a `mktemp` file with mode 600, passes it with `-f` and removes it on exit; nothing passes a credential with `--set`. |
| Tests | No unit test. `scripts/k8s-chart-check.sh` renders the chart with `.env.example`'s values and fails if `railguard-local-only` appears in any object other than the Secret. `make check` runs it when Helm 3 is installed; no CI job does ([ADR-015](adr/015-kubernetes.md)). |
| Residual risk | `deploy/kind/cluster.yaml` turns on no encryption at rest, so the Secret is stored base64-encoded, and anyone with access to the `kind-railguard` context can read it. Helm keeps the release's values, credentials included, in its own release record, and `helm get values` prints them. Every pod sets `automountServiceAccountToken: false` (checked by `k8s-chart-check.sh`), but no pod sets a `securityContext` (non-root, no privilege escalation, dropped capabilities), the upstream images run as their own default users, and there are no NetworkPolicies: acceptable for a single-user local cluster, not for a shared one. |

## Loan data leaving the laptop

| | |
| --- | --- |
| Threat | A Freddie Mac loan record, a loan ID or a credit model trained on them ends up in git, a log or a published report. That would break the data's terms, and someone could try to match a loan to a borrower. |
| Control | The files stay in `data/`, which git ignores along with `*.parquet`, `*.onnx`, `*.joblib` and `sample_*.zip`. The loader's errors name a file and a count, never a value. The golden vectors stored with a credit model are generated, not real loans. The build summary and the validation report show a count from 1 to 9 as "<10". `model_meta.json` lists the scorecard's bins with no counts and with rounded weights of evidence, because exact ones would give a small count back. `rg-wb promote` refuses to deploy a credit version. |
| Tests | `test_artifacts_hold_no_real_loan`, `test_scorecard_bins_hold_no_counts`, `test_promote_refuses_a_batch_model`. |
| Residual risk | Nothing scans a commit for loan IDs automatically; the M10 branch was searched by hand. The loan files and trained models aren't encrypted on the laptop, and `model.joblib` and `eval.json` hold small counts. The report's recall by quarter is exact enough to work out how many defaults were referred in a quarter. Someone with the source files could look up a loan from its features. |
