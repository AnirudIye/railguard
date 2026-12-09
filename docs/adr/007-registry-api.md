# ADR-007: A registry API in front of Postgres and the object store

Status: accepted, 8 Dec 2026 (M6)

## Context

The scorer needs three things from the model inventory: which version is the champion and which the shadow, each version's `model_meta.json`, and the `model.onnx` bytes. The inventory lives in Postgres (the `model_versions` and `deployments` tables) and the artifacts in the object store, under `s3://railguard/models/<name>/<N>/`. The workbench writes both. Spec §4.1 gives the scorer a read-only HTTP service, `registry-api`, rather than credentials for either store, and §4.3 says a promotion publishes a `models.lifecycle.v1` event that tells the scorer to look again.

Four questions were left open: who publishes the event, what the event carries, which side checks the artifact's hash, and how the scorer tells "no champion" apart from "registry down".

## Decision

registry-api is a FastAPI service with five read-only endpoints:

| Endpoint | Answer |
| --- | --- |
| `GET /healthz` | 200 once the process is up |
| `GET /models/{name}/champion`, `/shadow` | the open deployment of that mode: `model_name`, `version`, `status`, `artifact_sha256`, `deployed_at`; 404 if there is none |
| `GET /models/{name}/versions/{v}/meta` | the version's status, `artifact_sha256` and the stored `model_meta.json` |
| `GET /models/{name}/versions/{v}/artifact` | the `model.onnx` bytes exactly as stored |

A database or object store that can't answer, and a schema that isn't migrated yet, return 503. The scorer reads 503, any other 5xx, a timeout or a body that isn't JSON as "registry unavailable" and keeps the models it has. Only a 404 on the champion means there is no champion (ADR-012).

Three of the M6 plan's decisions (`docs/superpowers/plans/2026-12-07-railguard-m6.md`) settle the open questions.

### D1: lifecycle events go through an outbox

`rg-wb promote` and `retire` insert a `lifecycle_events` row in the same transaction as the deployment change. A publisher thread in registry-api sends unpublished rows to `models.lifecycle.v1` once a second, in id order, then sets `published_at`. An event therefore exists exactly when its change committed, a crash between sending and marking sends the row again, and `rg-wb` needs no Kafka producer. Spec §4.1 already says registry-api publishes on the workbench's behalf.

### D3: registry-api passes artifact bytes through unverified, and the scorer is the gate

The scorer's `ArtifactVerifier` refuses a status other than `APPROVED` or `DEPLOYED`, recomputes the sha256 and compares it with both the deployment's and the version's `artifact_sha256`, loads the metadata and runs the 100 golden vectors (spec §4.3 step 5). Each refusal logs one WARN line and adds 1 to `railguard_model_refused_total{reason}`, with reason `status`, `sha256`, `meta` or `smoke_test`. The check sits in one place, and `make demo-m6` can show the scorer refusing a tampered artifact that registry-api served without complaint.

### D4: events trigger a sync and carry no state

On a lifecycle event keyed by its model name, at startup, and every `scorer.model.retry` (30 s), the scorer asks for the champion and the shadow and makes its two slots match. Event order and duplicates don't matter, and a lost event costs at most 30 s. The spec asks for the 30 s retry only while rules-only; running it always also covers lost events with no extra code.

## Alternatives considered

- A scorer that read Postgres and the object store directly would need database and S3 credentials, a JDBC driver and the AWS SDK, and it would break whenever the inventory schema changed. Through registry-api the scorer knows one URL, and a schema change touches only Python.
- If `rg-wb promote` produced the event itself, the event and the database change would commit separately: a crash between them leaves either a promotion with no event or an event for a promotion that rolled back (M6 Review Focus 4). The outbox costs one table and one thread.
- If events carried the new champion and the scorer applied them, out-of-order or duplicated events could load the wrong version, and a missed one would leave the scorer stale until a restart. A sync that asks for the current state can't go wrong that way.
- If registry-api verified the hash before serving, two components would decide, the scorer would still have to check what arrived over the network, and the demo couldn't show the scorer's own refusal.

## Consequences

- One more service runs, and the scorer can't change models while registry-api is down. It keeps serving the champion and shadow it has, and a scorer that starts while registry-api is down decides by rules only (ADR-012).
- `lifecycle_events` and `shadow_comparisons` (plan D2) are tables that spec §10.3 doesn't list.
- A promotion reaches the scorer in the outbox's poll interval plus one sync. In `make demo-m6` on 8 Dec 2026 the scorer logged its new shadow, and later its new champion, about a second after each promotion's audit row.
- registry-api going down doesn't change what the scorer serves. The script retires the planted copy and stops registry-api straight after, while the publisher sends once a second, so whether the scorer syncs before the stop is a matter of timing. In the recorded run on 8 Dec 2026 its sync came after the stop and logged "registry-api unavailable, keeping the current models". Review Focus 2 is backed by the test `keepsTheChampionWhileTheRegistryIsDown`, not by the demo.
- registry-api reads each artifact into memory before sending it. At about 1.4 MB per `model.onnx` that doesn't matter yet.
- Delivery is at least once. Duplicate events cause extra syncs, which change nothing.
