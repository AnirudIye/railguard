#!/bin/bash
# M4 MVP demo (spec 14): live model scoring. Starts from an empty inventory (M5 plan D13: deletes
# only the Postgres and object-store volumes) and serves the newest artifacts/v<N> with model.joblib
# through the approval gate (scripts/serve-model.sh, M6 plan D8: one full-world validation, about
# 4 minutes and 9 GB). The scorer computes the 25 features live in its two-hop Kafka Streams
# topology and decides with the model's calibrated score and thresholds, rules R001 to R004 and
# reason codes. It replays dev-world sim-days 1 to 7 at max speed: days 1 to 6 build up each
# account's state (gap G1), and day 7 is the one to read. Exits non-zero on any failure.
# Synthetic data only. Set DEMO_SEED to reproduce a run.
set -euo pipefail
cd "$(dirname "$0")/.."

seed=${DEMO_SEED:-$(date +%s)}
run=data/runs/demo-m4-$seed
run_id=$(basename "$run")
field() { uv run python -c "import json,sys; d=json.load(open('$1')); print(eval(sys.argv[1]))" "$2"; }
# With pipefail, ls finding nothing would end the script here instead of training a model.
latest() { ls artifacts/v*/model.joblib 2>/dev/null | sed 's|artifacts/v||; s|/model.joblib||' | sort -n | tail -1 || true; }

echo "All data in this demo is synthetic. Railguard never sees real bank data."
echo
echo "== 1. The model: the newest artifacts/v<N> with model.joblib (submit needs it)"
version=$(latest)
if [ -z "$version" ]; then
  echo "None yet, so train one first (make demo-m3, without opening its report)."
  DEMO_NO_OPEN=1 scripts/demo-m3.sh
  version=$(latest)
fi
echo "serving artifacts/v$version"

echo
echo "== 2. Empty the inventory, start the stack and serve v$version through the gate"
make inventory-reset up
scripts/serve-model.sh "$version"

echo
echo "== 3. Generate the dev world (seed $seed) and replay sim-days 1 to 7 at max speed"
uv run rg-sim generate --config sim/configs/dev.yaml --seed "$seed" --out "$run" > /dev/null
started=$(date +%s)
uv run rg-sim replay --run "$run" --to-day 7 --speed max > "$run/replay.json"
payments=$(field "$run/replay.json" "d['produced']")

echo
echo "== 4. Count what the scorer decided"
uv run rg-load collect --run-id "$run_id" --expect "$payments" --idle 15 --timeout 1800 \
  > "$run/collect.json"
seconds=$(($(date +%s) - started))
decisions=$(field "$run/collect.json" "d['decisions_total']")
lost=$(field "$run/collect.json" "d['lost']")
echo "decisions: $decisions for $payments payments, lost $lost," \
  "$((payments / (seconds > 0 ? seconds : 1))) payments a second end to end"

echo
echo "== 5. Day 7: 20 decisions and the decision mix"
uv run python - "$run_id" "$version" "$payments" <<'PY'
import json, sys, uuid
from collections import Counter
from confluent_kafka import Consumer
from rg_sim.tail import format_decision

run_id, version, expected = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
consumer = Consumer({"bootstrap.servers": "127.0.0.1:9094", "group.id": f"demo-{uuid.uuid4()}",
                     "auto.offset.reset": "earliest", "isolation.level": "read_committed"})
consumer.subscribe(["payments.decisions.v1"])
decisions, idle = [], 0
while len(decisions) < expected and idle < 20:
    m = consumer.poll(1.0)
    if m is None or m.error():
        idle += 1
        continue
    idle = 0
    if dict(m.headers() or []).get("rg-run-id", b"").decode() == run_id:
        decisions.append(json.loads(m.value()))
consumer.close()
days = sorted({d["event_time"][:10] for d in decisions})
day7 = [d for d in decisions if d["event_time"][:10] == days[-1]]
held = [d for d in day7 if d["decision"] != "ALLOW"]
for d in held[:12] + [d for d in day7 if d["decision"] == "ALLOW"][:8]:
    print(format_decision(d))
mix = lambda ds: {k: f"{v} ({v / len(ds):.2%})" for k, v in sorted(Counter(d["decision"] for d in ds).items())}
print(f"\nday 7 ({days[-1]}): {len(day7)} decisions, {mix(day7)}")
print(f"days 1-7: {len(decisions)} decisions, {mix(decisions)}")
print("rules fired on day 7:", dict(Counter(r for d in day7 for r in d["rules_fired"])))
print("reasons on day 7:", dict(Counter(r for d in day7 for r in d["reasons"]).most_common()))
modes = Counter((d["mode"], d.get("model_version")) for d in decisions)
print("mode and model version:", dict(modes))
if modes != Counter({("MODEL", version): len(decisions)}) or len(decisions) != expected:
    sys.exit(f"expected {expected} MODEL decisions from model v{version}")
PY

if [ "$decisions" -ne "$payments" ] || [ "$lost" -ne 0 ]; then
  echo "M4 demo FAILED"
  exit 1
fi
echo "M4 demo passed."
