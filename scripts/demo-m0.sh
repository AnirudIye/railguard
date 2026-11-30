#!/bin/bash
# M0 MVP demo (spec section 14): prints every service's health, then checks that the stack
# matches the plan. Exits non-zero on the first failed check.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a && . ./.env && set +a
dc() { docker compose --env-file .env -f deploy/compose/docker-compose.yml "$@"; }
kafka() { dc exec -T -e KAFKA_HEAP_OPTS=-Xmx128m kafka /opt/kafka/bin/"$@" --bootstrap-server localhost:9092; }
fail() { echo "FAIL: $*" >&2; exit 1; }

echo "Service         Health URL                                   Status"
while read -r svc url; do
  status=$(dc ps -a --format '{{.Health}}{{if not .Health}}{{.State}} (exit {{.ExitCode}}){{end}}' "$svc" 2>/dev/null)
  printf '%-15s %-44s %s\n' "$svc" "$url" "${status:-missing}"
done <<'SERVICES'
kafka           kafka:9092 (inside the compose network)
kafka-init      (one-shot: creates topics)
postgres        postgres:5432 (inside the compose network)
objectstore     http://127.0.0.1:8333/healthz
objectstore-init (one-shot: creates the railguard bucket)
registry-api    http://127.0.0.1:8081/healthz
scorer          http://127.0.0.1:8080/actuator/health
prometheus      http://127.0.0.1:9090/-/healthy
grafana         http://127.0.0.1:3000/api/health
SERVICES
echo

for svc in kafka postgres objectstore registry-api scorer prometheus grafana; do
  [ "$(dc ps --format '{{.Health}}' "$svc")" = healthy ] || fail "$svc is not healthy"
done
for svc in kafka-init objectstore-init; do
  [ "$(dc ps -a --format '{{.State}} {{.ExitCode}}' "$svc")" = "exited 0" ] || fail "$svc did not exit 0"
done
echo "ok   all services healthy, init jobs exited 0"

while read -r topic parts; do
  count=$(kafka kafka-topics.sh --describe --topic "$topic" | sed -n 's/.*PartitionCount: \([0-9]*\).*/\1/p')
  [ "$count" = "$parts" ] || fail "$topic has '$count' partitions, want $parts"
  configs=$(kafka kafka-configs.sh --entity-type topics --entity-name "$topic" --describe)
  if [ "$topic" = models.lifecycle.v1 ]; then
    grep -q 'cleanup.policy=compact' <<<"$configs" || fail "$topic is not compacted"
  else
    grep -q 'retention.ms=-1' <<<"$configs" || fail "$topic still has time-based retention"
    grep -q "retention.bytes=$SIM_TOPIC_RETENTION_BYTES" <<<"$configs" || fail "$topic has no size cap"
  fi
done <<TOPICS
payments.inbound.v1 $INBOUND_PARTITIONS
payments.dlq.v1 $DLQ_PARTITIONS
payments.decisions.v1 $DECISIONS_PARTITIONS
payments.shadow.v1 $SHADOW_PARTITIONS
payments.labels.v1 $LABELS_PARTITIONS
models.lifecycle.v1 1
TOPICS
echo "ok   6 topics with the configured partitions and retention"

# Capture before grepping: grep -q closing the pipe early would fail the pipeline under pipefail.
broker=$(kafka kafka-configs.sh --entity-type brokers --entity-name 1 --describe --all)
grep -q 'log.message.timestamp.after.max.ms=9223372036854775807' <<<"$broker" \
  || fail "broker still rejects records timestamped in the future (plan gap G5)"
echo "ok   broker accepts simulated future event times"

# Kafka CLI tools read KAFKA_HEAP_OPTS too; without an override every healthcheck JVM would start
# with the broker's 1 GB heap inside the same 1.5 GB container limit.
hc=$(docker inspect --format '{{json .Config.Healthcheck.Test}}' "$(dc ps -q kafka)")
grep -q 'KAFKA_HEAP_OPTS=' <<<"$hc" || fail "kafka healthcheck JVM inherits the broker's 1 GB heap"
echo "ok   kafka healthcheck runs with its own small heap"

[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8333/)" = 403 ] \
  || fail "object store allows anonymous access"
buckets=$(curl -fsS --aws-sigv4 "aws:amz:us-east-1:s3" --user "$S3_ACCESS_KEY:$S3_SECRET_KEY" http://127.0.0.1:8333/)
grep -q '<Name>railguard</Name>' <<<"$buckets" || fail "bucket railguard is missing"
echo "ok   bucket railguard exists, anonymous access denied"

dashboard=$(curl -fsS -u "$GRAFANA_ADMIN_USER:$GRAFANA_ADMIN_PASSWORD" \
  http://127.0.0.1:3000/api/dashboards/uid/railguard-runtime) || fail "dashboard railguard-runtime is missing"
grep -q 'Synthetic data' <<<"$dashboard" || fail "dashboard has no synthetic-data notice"
echo "ok   Grafana dashboard 'Railguard runtime' is provisioned"

if command -v open >/dev/null && [ -z "${CI:-}" ]; then open http://127.0.0.1:3000/d/railguard-runtime; fi
echo "M0 demo passed."
