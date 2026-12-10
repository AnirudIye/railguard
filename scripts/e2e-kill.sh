#!/bin/bash
# Kill test (M7 plan D11). make e2e-kill starts it on an empty inventory, so the scorer is rules
# only. A fresh dev world's days 1 to 3 replay at 1,000 a second; about 20 s in, the scorer is
# SIGKILLed, and 5 s later restarted. Fails unless no decision was lost or duplicated, the DLQ is
# empty, the replay was still running at the kill, the container really restarted, and decisions
# exist from before the kill and after the restart (a kill that proves nothing must not pass).
# Synthetic data only. Set E2E_SEED to reproduce a run.
set -euo pipefail
cd "$(dirname "$0")/.."

seed=${E2E_SEED:-$(date +%s)}
run=data/runs/e2e-kill-$seed
compose="docker compose --env-file .env -f deploy/compose/docker-compose.yml"
now_ms() { uv run python -c "import time; print(int(time.time() * 1000))"; }
started() { docker inspect -f '{{.State.StartedAt}}' "$($compose ps -q scorer)"; }
# decided_at_wall is the VM's clock, the kill and restart times the host's (plan D1): bound the skew.
vm_skew() {
  uv run python -c "from rg_sim.collect import vm_clock_skew; print(*vm_clock_skew('$1'))"
}
replay=
trap '[ -z "$replay" ] || kill "$replay" 2>/dev/null || true' EXIT
echo "e2e-kill: synthetic data, seed $seed, run folder $run"

uv run rg-sim generate --config sim/configs/dev.yaml --seed "$seed" --out "$run" > /dev/null
started_before=$(started)
skew_before=$(vm_skew "$($compose ps -q scorer)")
uv run rg-sim replay --run "$run" --from-day 1 --to-day 3 --speed max --rate 1000 \
  --run-id "$(basename "$run")" > "$run/replay.json" &
replay=$!
sleep 20
still_running=0
kill -0 "$replay" 2>/dev/null && still_running=1
kill_ms=$(now_ms)
docker kill "$($compose ps -q scorer)" > /dev/null
echo "e2e-kill: SIGKILLed the scorer at $kill_ms"
sleep 5
$compose up -d --wait scorer
restart_ms=$(now_ms)
echo "e2e-kill: scorer healthy again at $restart_ms"
started_after=$(started)
wait "$replay" || { echo "FAIL the replay failed"; exit 1; }
replay=
produced=$(uv run python -c "import json; print(json.load(open('$run/replay.json'))['produced'])")
echo "e2e-kill: replay produced $produced payments; collecting"
uv run rg-load collect --run-id "$(basename "$run")" --expect "$produced" --idle 20 --timeout 900 \
  > "$run/collect.json"
skew_after=$(vm_skew "$($compose ps -q scorer)")

# Unquoted: each skew is two numbers, low and high.
uv run python - "$run" "$still_running" "$kill_ms" "$restart_ms" "$started_before" "$started_after" \
  $skew_before $skew_after <<'PY'
import json
import sys
from pathlib import Path

from rg_sim.collect import decided_around

run = Path(sys.argv[1])
running, kill_ms, restart_ms = (int(a) for a in sys.argv[2:5])
before, after = sys.argv[5:7]
low1, high1, low2, high2 = (int(a) for a in sys.argv[7:11])
skew = (min(low1, low2), max(high1, high2))  # VM minus host, ms, over the whole test
collect = json.loads((run / "collect.json").read_text())
gaps = collect["gaps"]
decided_before, decided_after = decided_around(gaps, kill_ms, restart_ms, skew)
print(f"VM clock minus host clock: {skew[0]} to {skew[1]} ms")
checks = [
    ("the replay was still running at the kill", running == 1),
    ("the scorer container restarted", before != after),
    ("decisions exist from before the kill", decided_before),
    ("decisions exist from after the restart", decided_after),
    ("no payment lost", collect["lost"] == 0),
    ("no duplicate decision", collect["duplicate_decisions"] == 0),
    ("DLQ is empty", collect["dlq_total"] == 0),
    ("collector finished before its timeout", not collect["timed_out"]),
]
for name, ok in checks:
    print(f"{'ok  ' if ok else 'FAIL'} {name}")
print(f"max_gap_ms (the outage seen from the decisions): {gaps['max_gap_ms']}")
print(json.dumps({k: collect[k] for k in ("decisions_total", "unique_uetrs", "duplicate_decisions",
      "lost", "dlq_total")}, indent=2))
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
echo "e2e-kill passed."
