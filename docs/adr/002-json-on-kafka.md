# ADR-002: JSON with JSON Schema on Kafka

Status: accepted, 30 Nov 2026 (M1)

## Context

Railguard's Kafka values are produced and consumed by both Python (simulator, collector, later the monitor) and Java (scorer). The inbound topic carries ISO 20022 pacs.008 XML, because that's what a bank receives. Every other value (decisions, DLQ records, and later labels, shadow scores and lifecycle events) needs a contract that both languages check.

## Decision

- **JSON values, one JSON Schema per value type.** Each schema is draft 2020-12 with `additionalProperties: false`, kept in `contracts/schemas/`. No schema registry.
- **One copy of the contracts.** `contracts/` is the only copy. The scorer jar copies it onto its classpath at build time, and Python reads it from the repo root.
- **Golden samples.** `contracts/samples/` holds valid and invalid JSON samples for each schema, golden pacs.008 XML with an `expected.json` that records each sample's outcome, and a shared amounts table.
  - Python checks every JSON sample against the schema and the pydantic model, and checks the XML samples against the XSD.
  - Java round-trips every valid JSON sample through its records and the schema (`com.networknt` 3.0.9), and ingests every XML sample.
- **Contract tests in the existing CI jobs.** They run inside `python.yml` and `java.yml`. The roadmap's separate `contracts.yml` would only repeat them.
- **Simulation topics keep data by size, not age.** They use `retention.ms=-1` and `retention.bytes` (default 1 GiB per partition, set in `.env`), because their record timestamps are simulated event times (plan gap G5).
  - From 4 Jan 2027, the wall clock passes the simulated dates. Time-based retention would then delete records as soon as they were written.
  - Kafka 4.4.0 also rejects timestamps more than an hour ahead by default (`log.message.timestamp.after.max.ms=3600000`, confirmed in M0), so the broker sets it to the maximum.
  - Kafka Streams state uses key-value stores with their own eviction, never windowed stores, so changelogs are compact-only.
  - Changelogs use 64 MiB segments and keep tombstones for 1 hour (`ScorerTopology.CHANGELOG_CONFIG`, M8). The cleaner never compacts the segment being written. At Kafka's default 1 GiB segment, a full replay's changelogs grew to about 40 GB uncompacted and filled the disk. They have no `retention.bytes`, which would delete live keys a restore needs.

## Alternatives considered

- **Avro or Protobuf with a schema registry.** Stronger evolution rules and smaller messages, but one more service to run and secure, and a registry client in both languages. Railguard has six value types and one owner, and the schemas are versioned in the topic name (`.v1`).
- **Generating the schemas from the pydantic models.** That would make Python the source of truth and Java the follower. A hand-written schema checked by both languages keeps neither side in charge.
- **The spec's time-based retention (7 days, 30 days for labels).** Correct for real traffic, wrong for simulated timestamps, as explained above.

## Consequences

- A contract change touches the schema, the samples, the pydantic model and the Java record in one commit, and the tests in both languages catch any drift.
- JSON is larger than Avro. Producers use zstd compression.
- A scorer that falls more than `retention.bytes` per partition behind on the inbound topic loses its oldest input. `rg-load collect` would show that as `lost`. M7 tunes the cap against measured lag. The same holds for the hop topics: in M8's first full demo the warm-up replay outran the scorer on `scorer.hop1.v1`, so `scripts/demo.py` now replays the warm-up 3 days at a time.
