# ADR-003: Kafka Streams inside the scorer, rather than Flink

Status: accepted. The choice was made in M1 (30 Nov 2026) and written down in M7 (10 Dec 2026), when spec §4.4 turned up the missing record.

## Context

The scorer keeps state per account: a debtor's and a creditor's recent payments feed 25 features, and a UETR store drops repeats. It must read payments from Kafka, write decisions to Kafka, and neither lose nor duplicate a decision (ADR-008). Everything runs on one laptop, in Docker with about 10 GiB.

The project also has an audience in mind: the Java postings Anirud is aiming at name Kafka and Spring, so the scorer is a Spring Boot service, and a reviewer should be able to read it without learning a separate cluster framework.

## Decision

The scorer is a Spring Boot application that embeds a Kafka Streams topology (`org.apache.kafka:kafka-streams`, with the Spring Boot BOM managing versions). It runs as one container, with one stream instance and 3 stream threads over 6 partitions. State lives in RocksDB stores inside that container, each backed by a Kafka changelog topic. Exactly-once comes from `processing.guarantee=exactly_once_v2` (ADR-008).

## Alternatives considered

- Apache Flink. Flink has richer event-time tooling, savepoints and its own exactly-once sinks. It also needs a JobManager and at least one TaskManager, a job submission step and a second checkpoint store next to Kafka. On one laptop that is two or three more containers to size and keep healthy, for features the scorer doesn't use: its windows are hand-built in the reorder buffer, because simulated timestamps break time-retained changelogs (ADR-002, ADR-008).
- A plain Kafka consumer and producer with a local store. It removes the framework, but then the project owns transactions, changelog restore after a crash, partition rebalancing and store compaction. Those are the parts ADR-008 relies on Kafka Streams to get right.
- Spark Structured Streaming. Micro-batches add latency by design, which fits badly with a target stated in milliseconds (spec §9.7).

## Consequences

- One service to build, start and kill in tests (`make e2e-kill` SIGKILLs the scorer and restarts it). There is no cluster to keep up beside Kafka.
- State is RocksDB inside the scorer's memory budget, and that bit: 72 store instances with default settings got the scorer OOM-killed in M7. ADR-010's "Scorer memory" section records the shared block cache and write budget that replaced the defaults.
- Parallelism is capped by the partition count, 6 here.
- Cross-partition ordering is the application's problem. Kafka Streams guarantees order within a partition only, so the creditor-side features need the second hop and the reorder buffer of ADR-010. Waiting out the buffer's grace at both hops held p50 at about 240 ms (239 to 248 ms; Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, `steady-500` and `step` profiles, commit 2901c1e). Since ADR-018, a payment leaves a hop as soon as every task before it has passed it.
- Moving to Flink later would mean rewriting the topology and the stores, though not the contracts, the feature spec or the registry.
