#!/bin/bash
# M1 MVP demo (spec 14): synthetic payments flow from the simulator through Kafka into the Java
# scorer and come out as decisions. Then re-sent payments add no decisions and malformed messages
# land on the DLQ. Exits non-zero if either count is wrong. Synthetic data only.
# Set DEMO_SEED to reproduce a run; the default is a fresh seed so earlier runs can't collide.
set -euo pipefail
cd "$(dirname "$0")/.."

seed=${DEMO_SEED:-$(date +%s)}
run=data/runs/demo-m1-$seed
run_id=$(basename "$run")
field() { uv run python -c "import json,sys; d=json.load(open('$1')); print(eval(sys.argv[1]))" "$2"; }

echo "All data in this demo is synthetic. Railguard never sees real bank data."
echo
echo "== 1. Generate 2 sim-days of retail payments (seed $seed)"
uv run rg-sim generate --config sim/configs/dev.yaml --seed "$seed" --out "$run"
payments=$(field "$run/manifest.json" "d['counts']['payments']")

echo
echo "== 2. Replay at 600x (one sim-day every 2.4 minutes); the first 15 decisions as they arrive:"
uv run rg-sim tail --max 15 &
tail_pid=$!
sleep 3 # let tail join before the first decision
uv run rg-sim replay --run "$run" --speed 600 > "$run/replay.json"
wait "$tail_pid" || true
echo "replayed $(field "$run/replay.json" "d['produced']") payments"

echo
echo "== 3. Count what the scorer decided"
uv run rg-load collect --run-id "$run_id" --expect "$payments" --idle 10 > "$run/before.json"
echo "decisions: $(field "$run/before.json" "d['decisions_total']") for $payments payments," \
  "outcomes $(field "$run/before.json" "d['decisions_by_outcome']")," \
  "lost $(field "$run/before.json" "d['lost']")"

echo
echo "== 4. Re-send 100 payments and send 10 malformed messages"
uv run rg-sim inject --run "$run" --duplicates 100 --malformed 10 > "$run/inject.json"
uv run rg-load collect --run-id "$run_id" --expect "$payments" --idle 10 > "$run/after.json"

before=$(field "$run/before.json" "d['decisions_total']")
after=$(field "$run/after.json" "d['decisions_total']")
dlq=$(field "$run/after.json" "d['dlq_total']")
echo "re-sent 100 payments -> $((after - before)) new decisions"
echo "sent 10 malformed -> $dlq DLQ records $(field "$run/after.json" "d['dlq_by_code']")"

if [ "$before" -ne "$payments" ] || [ "$after" -ne "$before" ] || [ "$dlq" -ne 10 ]; then
  echo "M1 demo FAILED"
  exit 1
fi
echo "M1 demo passed."
