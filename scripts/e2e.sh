#!/bin/bash
# End-to-end test (spec 13.1, M1 slice). A fresh 3-sim-day world goes through the running stack
# at max speed, followed by 1% duplicates and 0.1% malformed messages. Fails unless decisions
# equal unique valid payments, duplicates add no decisions, and the DLQ count equals the
# malformed count with the expected error codes. Synthetic data only.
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
