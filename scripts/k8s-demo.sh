#!/bin/bash
# Rolling-update demo (spec 12.5, M9 plan Task 7). make k8s-demo runs make k8s-up first. A fresh
# dev world replays at 1,000 a second; 20 s in, the scorer Deployment rolls to the other image tag
# (k8s-1 and k8s-2 are the same image: this proves the rollout, not a code change). Fails unless
# no decision was lost or duplicated, the DLQ is empty, the replay ran through the whole rollout,
# every old pod is gone and two new ones are Ready, no scorer pod restarted, and decisions exist
# from before the rollout and after it (a rollout that proves nothing must not pass).
# Synthetic data only. K8S_DEMO_SEED reproduces a run; K8S_DEMO_NEXT_TAG and K8S_DEMO_DAYS override.
set -euo pipefail
cd "$(dirname "$0")/.."

HELM=${HELM:-$(brew --prefix helm@3)/bin/helm}
NS=railguard
CTX=kind-railguard
kc() { kubectl --context "$CTX" -n "$NS" "$@"; }
helm_() { "$HELM" --kube-context "$CTX" -n "$NS" "$@"; }
now_ms() { uv run python -c "import time; print(int(time.time() * 1000))"; }
vm_skew() { uv run python -c "from rg_sim.collect import vm_clock_skew; print(*vm_clock_skew('railguard-worker'))"; }
scorer_pods() { kc get pods -l app.kubernetes.io/name=scorer -o jsonpath="$1"; }

# One scorer rollout took 34 to 39 s idle (ADR-015); the replay must outlast three plus 30 s.
ROLLOUT_S=${K8S_DEMO_ROLLOUT_S:-40}
PER_DAY=19000 # dev world payments per sim day, about
seed=${K8S_DEMO_SEED:-$(date +%s)}
run=data/runs/k8s-demo-$seed
replay=
trap '[ -z "$replay" ] || kill "$replay" 2>/dev/null || true' EXIT
echo "k8s-demo: synthetic data, seed $seed, run folder $run"

current=$(helm_ get values railguard -a -o json \
  | uv run python -c "import json,sys; print(json.load(sys.stdin)['images']['scorer']['tag'])")
default_next=k8s-2
[ "$current" = k8s-2 ] && default_next=k8s-1
next=${K8S_DEMO_NEXT_TAG:-$default_next}
need_s=$((3 * ROLLOUT_S + 30))
days=${K8S_DEMO_DAYS:-$(((need_s * 1000 + PER_DAY - 1) / PER_DAY))}
echo "k8s-demo: scorer $current -> $next; replaying $days sim days, about $((days * PER_DAY / 1000)) s at 1,000/s (need $need_s s)"

uv run rg-sim generate --config sim/configs/dev.yaml --seed "$seed" --out "$run" > /dev/null
old_hash=$(scorer_pods '{.items[0].metadata.labels.pod-template-hash}')
old_restarts=$(scorer_pods '{range .items[*]}{.status.containerStatuses[0].restartCount}{" "}{end}')
echo "k8s-demo: old pod-template-hash $old_hash, pods $(scorer_pods '{.items[*].metadata.name}'), restarts $old_restarts"
skew_before=$(vm_skew)

uv run rg-sim replay --run "$run" --from-day 1 --to-day "$days" --speed max --rate 1000 \
  --run-id "$(basename "$run")" > "$run/replay.json" &
replay=$!
sleep 20
running_at_start=0
kill -0 "$replay" 2>/dev/null && running_at_start=1
start_ms=$(now_ms)
echo "k8s-demo: rolling the scorer to $next at $start_ms"
# --reuse-values keeps the release's Secret values, so no credential is passed here.
helm_ upgrade railguard deploy/helm/railguard --reuse-values --set "images.scorer.tag=$next" > /dev/null
kc rollout status deployment/scorer --timeout 10m
# The ReplicaSet the Deployment now scales up; a rollback reuses an older one, so not the newest.
new_hash=$(kc get rs -l app.kubernetes.io/name=scorer \
  -o jsonpath='{.items[?(@.spec.replicas>0)].metadata.labels.pod-template-hash}')
rolled=0
if [ "$new_hash" != "$old_hash" ]; then
  rolled=1
  # || true: kubectl wait exits 1 when no pod matches; the old_left check below catches a real failure.
  kc wait --for=delete pod -l "pod-template-hash=$old_hash" --timeout 10m || true
fi
end_ms=$(now_ms)
running_at_end=0
kill -0 "$replay" 2>/dev/null && running_at_end=1
echo "k8s-demo: rollout ended at $end_ms ($(((end_ms - start_ms) / 1000)) s)"
kc get jobs

wait "$replay" || { echo "FAIL the replay failed"; exit 1; }
replay=
produced=$(uv run python -c "import json,sys; print(json.load(open(sys.argv[1]))['produced'])" "$run/replay.json")
echo "k8s-demo: replay produced $produced payments; collecting"
uv run rg-load collect --run-id "$(basename "$run")" --expect "$produced" --idle 20 --timeout 900 \
  > "$run/collect.json"
skew_after=$(vm_skew)
old_left=$(kc get pods -l "pod-template-hash=$old_hash" -o name | wc -l | tr -d ' ')
new_ready=$(kc get pods -l "pod-template-hash=$new_hash" \
  -o jsonpath='{range .items[*]}{.status.conditions[?(@.type=="Ready")].status}{"\n"}{end}' | grep -c True || true)
restarts=$(scorer_pods '{range .items[*]}{.status.containerStatuses[0].restartCount}{" "}{end}')
kc get pods -l app.kubernetes.io/name=scorer

# Unquoted: each skew is two numbers, low and high; each restart list is space-separated.
uv run python - "$run" "$rolled" "$running_at_start" "$running_at_end" "$start_ms" "$end_ms" \
  "$old_left" "$new_ready" "$old_restarts $restarts" $skew_before $skew_after <<'PY'
import json
import sys
from pathlib import Path

from rg_sim.collect import decided_around

run = Path(sys.argv[1])
rolled, at_start, at_end, start_ms, end_ms, old_left, new_ready = (int(a) for a in sys.argv[2:9])
restarts = [int(r) for r in sys.argv[9].split()]
low1, high1, low2, high2 = (int(a) for a in sys.argv[10:14])
skew = (min(low1, low2), max(high1, high2))  # VM minus host, ms, over the whole run
collect = json.loads((run / "collect.json").read_text())
gaps = collect["gaps"]
decided_before, decided_after = decided_around(gaps, start_ms, end_ms, skew)
print(f"VM clock minus host clock: {skew[0]} to {skew[1]} ms; rollout {(end_ms - start_ms) / 1000:.1f} s")
checks = [
    ("a rollout happened (new pod-template-hash)", rolled == 1),
    ("the replay was running at the rollout's start", at_start == 1),
    ("the replay was still running at the rollout's end", at_end == 1),
    (f"no pod with the old hash remains ({old_left})", old_left == 0),
    (f"2 pods with the new hash are Ready ({new_ready})", new_ready == 2),
    (f"no scorer pod restarted ({restarts})", all(r == 0 for r in restarts)),
    ("decisions exist from before the rollout", decided_before),
    ("decisions exist from after the rollout", decided_after),
    ("no payment lost", collect["lost"] == 0),
    ("no duplicate decision", collect["duplicate_decisions"] == 0),
    ("DLQ is empty", collect["dlq_total"] == 0),
    ("collector finished before its timeout", not collect["timed_out"]),
]
for name, ok in checks:
    print(f"{'ok  ' if ok else 'FAIL'} {name}")
print(f"max_gap_ms (the longest pause seen in the decisions): {gaps['max_gap_ms']}")
print(json.dumps({k: collect[k] for k in ("decisions_total", "unique_uetrs", "duplicate_decisions",
      "lost", "dlq_total")}, indent=2))
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
echo "k8s-demo passed."
