#!/bin/bash
# End-to-end test (spec 13.1). make e2e starts it on an empty inventory, so the scorer is rules
# only. A fresh 3-sim-day world goes through the running stack at max speed, followed by 1%
# duplicates and 0.1% malformed messages. Fails unless decisions equal unique valid payments,
# duplicates add no decisions, and the DLQ count equals the malformed count with the expected error
# codes. Then the gate: a tampered artifact and an unapproved version, planted as champions, must
# each be refused, counted and logged by the scorer, which stays rules only. A passing run ends by
# emptying the inventory again, so no planted champion is left open. Synthetic data only.
# Set E2E_SEED to reproduce a run; the default is a fresh seed so earlier runs can't collide.
set -euo pipefail
cd "$(dirname "$0")/.."

seed=${E2E_SEED:-$(date +%s)}
run=data/runs/e2e-$seed
echo "e2e: seed $seed, run folder $run"

uv run rg-sim generate --config sim/configs/e2e.yaml --seed "$seed" --out "$run" > /dev/null
payments=$(uv run python -c "import json; print(json.load(open('$run/manifest.json'))['counts']['payments'])")
duplicates=$((payments / 100))
malformed=$((payments / 1000 > 0 ? payments / 1000 : 1))

echo "e2e: replaying $payments payments at max speed"
uv run rg-sim replay --run "$run" --speed max > "$run/replay.json"
echo "e2e: injecting $duplicates duplicates and $malformed malformed messages"
uv run rg-sim inject --run "$run" --duplicates "$duplicates" --malformed "$malformed" > "$run/inject.json"
echo "e2e: collecting decisions and DLQ records"
uv run rg-load collect --run-id "$(basename "$run")" --expect "$payments" --idle 10 --timeout 600 \
  > "$run/collect.json"

uv run python - "$run" "$payments" "$duplicates" "$malformed" <<'PY'
import json
import sys
from pathlib import Path

run, payments, duplicates, malformed = Path(sys.argv[1]), *map(int, sys.argv[2:])
replay = json.loads((run / "replay.json").read_text())
inject = json.loads((run / "inject.json").read_text())
collect = json.loads((run / "collect.json").read_text())
checks = [
    ("replay produced every payment", replay["produced"] == payments and replay["errors"] == 0),
    ("inject sent every fault", inject["duplicates"] == duplicates
     and inject["malformed"] == malformed and inject["errors"] == 0),
    ("one decision per unique payment", collect["decisions_total"] == payments
     and collect["unique_uetrs"] == payments),
    ("duplicates added no decisions", collect["duplicate_decisions"] == 0),
    ("no payment lost", collect["lost"] == 0),
    ("DLQ count equals malformed count", collect["dlq_total"] == malformed),
    ("DLQ codes match the samples sent", collect["dlq_by_code"] == inject["malformed_by_code"]),
    ("collector finished before its timeout", not collect["timed_out"]),
]
for name, ok in checks:
    print(f"{'ok  ' if ok else 'FAIL'} {name}")
print(json.dumps({k: collect[k] for k in ("decisions_total", "unique_uetrs", "duplicate_decisions",
      "lost", "decisions_by_outcome", "dlq_total", "dlq_by_code", "latency_ms")}, indent=2))
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY

# The gate (spec 13.1): the scorer refuses a tampered artifact and an unapproved version. Each is
# planted straight into the inventory, as a write that skipped the workbench would (M6 plan D10).
echo
echo "e2e: the gate: planting a tampered artifact, then an unapproved version"
compose="docker compose --env-file .env -f deploy/compose/docker-compose.yml"
uv run python scripts/make-test-model.py --out "$run/test-model" \
  --fixture java/scorer/src/test/resources/fixtures/parity-small > /dev/null
prometheus() { curl -sf 127.0.0.1:8080/actuator/prometheus; }
# A reason not counted yet isn't exported, so it reads 0.
refused() {
  prometheus | awk -v r="reason=\"$1\"" '/^railguard_model_refused_total\{/ && index($1, r) {v = $2}
    END {print v + 0}'
}
rules_only() { prometheus | awk '/^railguard_rules_only / {print $2 + 0}'; }

# Plants test-model version $2 as the champion with the plant flags after it, then waits up to 35 s
# for the scorer to refuse it for reason $1: counted, still rules only, and logged.
gate() {
  local reason=$1 version=$2 before after="" now only line
  shift 2
  before=$(refused "$reason") || { echo "FAIL can't read the scorer's metrics"; exit 1; }
  uv run python scripts/plant-version.py --from "$run/test-model" --version "$version" \
    --mode champion "$@"
  for _ in $(seq 35); do
    sleep 1
    now=$(refused "$reason") || continue # a failed scrape, as while the scorer restarts: poll again
    after=$now
    if [ "$after" -gt "$before" ]; then break; fi
  done
  only=$(rules_only) || only=unreadable
  line=$($compose logs --no-log-prefix scorer \
    | grep -o "refused fraud_gbm v$version: $reason: [^\"]*" | tail -1 || true)
  echo "railguard_model_refused_total{reason=\"$reason\"} $before -> ${after:-unreadable}," \
    "railguard_rules_only $only"
  echo "scorer log: ${line:-no refused line}"
  if [ -n "$after" ] && [ "$after" -gt "$before" ] && [ "$only" = 1 ] && [ -n "$line" ]; then
    echo "ok   the scorer refused v$version ($reason) and stayed rules only"
  else
    echo "FAIL the scorer did not refuse v$version for $reason within 35 s"
    exit 1
  fi
}
gate sha256 1 --status APPROVED --corrupt-byte
gate status 2 --status SUBMITTED

echo
echo "e2e: emptying the inventory, so no planted champion is left open"
make inventory-reset up > "$run/reset.log" 2>&1 || { cat "$run/reset.log"; exit 1; }
echo "e2e passed."
