#!/bin/bash
# Creates the Railguard topics (spec 6.1). Safe to re-run.
# Simulation topics use size-based retention: their record timestamps are simulated event times,
# so time-based retention would delete them once the wall clock passes the sim dates (plan gap G5).
set -euo pipefail

create() {
  local topic=$1 partitions=$2
  shift 2
  /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists \
    --topic "$topic" --partitions "$partitions" --replication-factor 1 "$@"
}

by_size=(--config retention.ms=-1 --config "retention.bytes=$SIM_TOPIC_RETENTION_BYTES")
create payments.inbound.v1 "$INBOUND_PARTITIONS" "${by_size[@]}"
create payments.dlq.v1 "$DLQ_PARTITIONS" "${by_size[@]}"
create payments.decisions.v1 "$DECISIONS_PARTITIONS" "${by_size[@]}"
create payments.shadow.v1 "$SHADOW_PARTITIONS" "${by_size[@]}"
# The scorer's two feature hops (M4 plan D1), partitioned like the inbound topic.
create scorer.hop1.v1 "$INBOUND_PARTITIONS" "${by_size[@]}"
create scorer.hop2.v1 "$INBOUND_PARTITIONS" "${by_size[@]}"
create payments.labels.v1 "$LABELS_PARTITIONS" "${by_size[@]}"
create models.lifecycle.v1 1 --config cleanup.policy=compact
