#!/bin/bash
# M6 MVP demo (spec 14): the approval gate, live. Model v1 is the newest artifacts/v<N> with
# model.joblib and a monitoring reference, and v1b a retrain of its data with the next seed, reused
# if one exists (M6 plan D12). Both are submitted, validated on the full world and approved, and v1 is promoted to
# champion with the first-model exemption. The scorer decides dev-world days 1 to 3 with v1, runs
# v1b in shadow over days 4 to 6 (D11: Tier 1's 3 sim-days), which the monitor logs and the demo
# closes before compare-shadow reads them (ruling T8a), and takes v1b as champion during a
# 1,000-a-second replay of days 7 to 9 with no lost decision and no rules-only gap. A copy of v1b
# with one corrupted byte, planted as an approved shadow (D10), is refused on its sha256. With
# registry-api stopped, a restarted scorer goes rules-only after its 6 startup attempts and R005
# holds every payment of $3,000 or more on day 10; once registry-api is back, v1b serves again.
# Starts from an empty inventory and empty Kafka (M5 plan D13, M7 plan D4).
# Trains at most two models and validates two, each near 9 GB at peak, one at a time. Exits
# non-zero on any unexpected outcome. Synthetic data only. Set DEMO_SEED to reproduce a run.
set -euo pipefail
cd "$(dirname "$0")/.."

seed=${DEMO_SEED:-$(date +%s)}
compose="docker compose --env-file .env -f deploy/compose/docker-compose.yml"
tmp=$(mktemp -d)
replay=
trap '[ -z "$replay" ] || kill "$replay" 2>/dev/null; rm -rf "$tmp"' EXIT
fail() { echo "M6 demo FAILED: $1"; exit 1; }
field() { uv run python -c "import json,sys; d=json.load(open('$1')); print(eval(sys.argv[1]))" "$2"; }
# The newest artifacts/v<N> with model.joblib and a monitoring reference, or nothing. Without the
# reference (R2) the monitor skips a version, so its shadow would have no closed sim-days (R8).
latest() {
  uv run python -c "import json; from pathlib import Path
print(max((int(p.parent.name[1:]) for p in Path('artifacts').glob('v*/model.joblib')
           if 'monitoring_reference' in json.loads((p.parent / 'model_meta.json').read_text())),
          default=''))"
}
setting() { uv run python -c "from rg_common.settings import Settings; print(Settings().$1)"; }
meta() { field "artifacts/v$1/model_meta.json" "$2"; }
# D12: the newest artifact with model.joblib built from v$1's dataset with another seed, or nothing.
retrain_of() {
  uv run python - "$1" <<'PY'
import json, sys
from pathlib import Path

def meta(n):
    return json.loads(Path(f"artifacts/v{n}/model_meta.json").read_text())

v1 = meta(int(sys.argv[1]))
found = [
    n for n in (int(p.parent.name[1:]) for p in Path("artifacts").glob("v*/model.joblib"))
    if "monitoring_reference" in meta(n)
    and meta(n)["dataset_sha256"] == v1["dataset_sha256"]
    and meta(n)["hyperparameters"]["random_state"] != v1["hyperparameters"]["random_state"]
]
print(max(found, default=""))
PY
}
prometheus() { curl -sf 127.0.0.1:8080/actuator/prometheus; }
# A reason not counted yet isn't exported, so it reads 0.
refused() {
  prometheus | awk -v r="reason=\"$1\"" '/^railguard_model_refused_total\{/ && index($1, r) {v = $2}
    END {print v + 0}'
}
rules_only() { prometheus | awk '/^railguard_rules_only / {print $2 + 0}'; }
monitor_lag() { curl -sf 127.0.0.1:9102/metrics | awk '/^railguard_monitor_lag_records / {print ($2 == "NaN" ? $2 : $2 + 0)}'; }
# Waits up to $1 s for the monitor to have consumed everything on its topics. The gauge refreshes
# every 15 s and takes about 1 s, so the first 17 s pass before any reading counts.
await_monitor() {
  local now=""
  sleep 17
  for _ in $(seq "$1"); do
    now=$(monitor_lag) && [ "$now" = 0 ] && echo "railguard_monitor_lag_records 0" && return 0
    sleep 1
  done
  fail "railguard_monitor_lag_records reads ${now:-nothing}, not 0, after $1 s"
}
# How many scorer log lines contain $1. A restarted container keeps its earlier lines, so the
# waits below compare counts rather than look for a line.
logged() { $compose logs --no-log-prefix scorer | grep -c "$1" || true; }
# Waits up to $3 s for the scorer to log $1 more often than the $2 times counted before; prints it.
await_log() {
  for _ in $(seq "$3"); do
    if [ "$(logged "$1")" -gt "$2" ]; then
      echo "scorer log: $($compose logs --no-log-prefix scorer | grep -o "$1[^\"]*" | tail -1)"
      return 0
    fi
    sleep 1
  done
  fail "the scorer did not log \"$1\" within $3 s"
}
# Waits up to $2 s for railguard_rules_only to read $1. A failed scrape, as while the scorer
# restarts, isn't an answer: poll again.
await_gauge() {
  local now=""
  for _ in $(seq "$2"); do
    now=$(rules_only) && [ "$now" = "$1" ] && echo "railguard_rules_only $now" && return 0
    sleep 1
  done
  fail "railguard_rules_only reads ${now:-nothing}, not $1, after $2 s"
}
# One folder per step, all the same world (one seed), so rg-load collect can pick out a step's
# records by its run id. The dev world takes about 2 s to generate.
world() {
  uv run rg-sim generate --config sim/configs/dev.yaml --seed "$seed" \
    --out "data/runs/demo-m6-$seed-$1" > /dev/null
  echo "data/runs/demo-m6-$seed-$1"
}
# Collects a step's decisions and checks that every payment got exactly one, that no rules-only
# decision fell between two model decisions, and that the versions deciding were exactly $2
# ("rules_only" when no model decided).
check() {
  local expect
  expect=$(field "$1/replay.json" "d['produced']")
  uv run rg-load collect --run-id "$(basename "$1")" --expect "$expect" --idle 15 --timeout 900 \
    > "$1/collect.json"
  uv run python - "$1/collect.json" "$2" <<'PY'
import json, sys

c, want = json.load(open(sys.argv[1])), set(sys.argv[2].split())
g = c["gaps"]
print(f"decisions: {c['decisions_total']} for {c['expected_unique']} payments, lost {c['lost']},"
      f" duplicates {c['duplicate_decisions']}, by model version {g['by_model_version']}")
if (c["lost"] != 0 or c["duplicate_decisions"] != 0 or c["timed_out"]
        or g["rules_only_between_models"] != 0 or set(g["by_model_version"]) != want):
    sys.exit(f"M6 demo FAILED: expected one decision per payment, all from {sorted(want)}")
PY
}

echo "Synthetic data. Portfolio project. Not a real bank model."
echo
echo "== 1. The models: v1 is the newest artifacts/v<N> with model.joblib and a monitoring reference, v1b a retrain of its data"
v1=$(latest)
if [ -z "$v1" ]; then
  echo "None yet, so train one first (make demo-m3, without opening its report)."
  DEMO_NO_OPEN=1 scripts/demo-m3.sh
  v1=$(latest)
fi
v1b=$(retrain_of "$v1")
if [ -z "$v1b" ]; then
  next_seed=$(($(meta "$v1" "d['hyperparameters']['random_state']") + 1))
  echo "No retrain of v$v1's data yet, so train one with seed $next_seed. This takes a while."
  uv run rg-train run --run "data/runs/$(meta "$v1" "d['run_id']")" \
    --as-of-day "$(meta "$v1" "d['label_as_of_day']")" --seed "$next_seed"
  v1b=$(retrain_of "$v1")
  [ "$v1b" = "$(latest)" ] || fail "the retrain did not rebuild v$v1's dataset"
fi
for v in "$v1" "$v1b"; do
  meta "$v" "f\"v{d['version']}: dataset {d['dataset_sha256'][:12]}..., seed \
{d['hyperparameters']['random_state']}, model.onnx {d['onnx_sha256'][:12]}...\""
done
dev=$(setting rg_developer_identity)
validator=$(setting rg_validator_identity)

echo
echo "== 2. Empty the inventory and Kafka, start the stack and serve v$v1 through the gate"
# The demo closes its own sim days (ruling T8a), so the monitor doesn't close any itself.
$compose rm --stop --force monitor
RG_MONITOR_AUTO_CLOSE=0 make kafka-reset inventory-reset up
scripts/serve-model.sh "$v1"

echo
echo "== 3. As $dev, submit v$v1b. As $validator, validate it on the full world and approve it."
uv run rg-train submit "artifacts/v$v1b"
started=$SECONDS
uv run rg-wb --as "$validator" validate fraud_gbm "$v1b" | tee "$tmp/validate"
grep -qx "result: PASS" "$tmp/validate" || fail "v$v1b's validation did not pass"
echo "validated in $((SECONDS - started)) s"
due=$(($(meta "$v1b" "d['label_as_of_day']") + $(uv run python -c \
  "from rg_wb.tiers import TIER_RULES; print(TIER_RULES[1].revalidate_days)")))
uv run rg-wb --as "$validator" approve fraud_gbm "$v1b" \
  --conditions "Daily monitoring (Tier 1); revalidate by sim-day $due."

echo
echo "== 4. Dev world (seed $seed): the scorer decides sim-days 1 to 3 with v$v1"
run=$(world v1)
uv run rg-sim replay --run "$run" --to-day 3 --speed max > "$run/replay.json"
check "$run" "$v1"

echo
echo "== 5. As $validator: promote v$v1b to shadow, replay days 4 to 6 and compare (Tier 1: 3 sim-days)"
before=$(logged "shadow is now fraud_gbm v$v1b")
uv run rg-wb --as "$validator" promote fraud_gbm "$v1b" --mode shadow
await_log "shadow is now fraud_gbm v$v1b" "$before" 60
shadow=$(world shadow)
uv run rg-sim replay --run "$shadow" --from-day 4 --to-day 6 --speed max > "$shadow/replay.json"
check "$shadow" "$v1"
echo "-- Wait for the monitor to log every record, then close days 4 to 6 (before live_start_day 85, so by hand)"
await_monitor 120
for d in 4 5 6; do
  uv run rg-monitor close-day "$d" --live-start-day 1
done
uv run rg-wb --as "$validator" compare-shadow fraud_gbm "$v1b" > "$tmp/compare"
uv run python - "$tmp/compare" <<'PY'
import json, sys

lines = open(sys.argv[1]).read().splitlines()
summary, report = json.loads("\n".join(lines[:-1])), lines[-1]
top = summary.pop("top_disagreements")
print(json.dumps(summary, indent=2))
print(f"top_disagreements: {len(top)} listed, the largest score gap first:")
for d in top[:3]:
    print(f"  {json.dumps(d)}")
print(report)
if summary["sim_days"] != 3:
    sys.exit(f"M6 demo FAILED: the shadow covered {summary['sim_days']} sim-days, not 3")
PY

echo
echo "== 6. Replay days 7 to 9 at 1,000 payments a second; promote v$v1b to champion 10 s in"
swap=$(world swap)
uv run rg-sim replay --run "$swap" --from-day 7 --to-day 9 --speed max --rate 1000 \
  > "$swap/replay.json" &
replay=$!
sleep 10
before=$(logged "champion is now fraud_gbm v$v1b")
uv run rg-wb --as "$validator" promote fraud_gbm "$v1b" --mode champion \
  || { kill "$replay"; fail "the champion promotion was refused"; }
await_log "champion is now fraud_gbm v$v1b" "$before" 30
wait "$replay" || fail "the replay failed"
replay=
check "$swap" "$v1 $v1b"
echo "The gap report (rg-load collect, decided_at_wall order):"
field "$swap/collect.json" "json.dumps(d['gaps'], indent=2)"

echo
echo "== 7. Plant a copy of v$v1b with one corrupted byte as an approved shadow (plan D10)"
planted=$(((v1 > v1b ? v1 : v1b) + 1))
before=$(refused sha256) || fail "can't read the scorer's metrics"
lines=$(logged "refused fraud_gbm v$planted: sha256")
uv run python scripts/plant-version.py --from "artifacts/v$v1b" --version "$planted" \
  --status APPROVED --mode shadow --corrupt-byte
await_log "refused fraud_gbm v$planted: sha256" "$lines" 35
after=$(refused sha256)
echo "railguard_model_refused_total{reason=\"sha256\"} $before -> $after"
[ "$after" -gt "$before" ] || fail "the refusal was not counted"
await_gauge 0 5
last=$($compose logs --no-log-prefix scorer | grep -o "champion is now [^\"]*" | tail -1)
echo "The last champion the scorer took: $last"
[ "$last" = "champion is now fraud_gbm v$v1b" ] || fail "v$v1b is not the scorer's champion after the refusal"
echo "-- As $validator: retire the planted copy, so the scorer stops downloading it"
uv run rg-wb --as "$validator" retire fraud_gbm "$planted"

echo
echo "== 8. Stop registry-api and restart the scorer: rules only after its 6 startup attempts"
$compose stop registry-api
before=$(logged "registry-api unavailable after")
started=$SECONDS
$compose restart --no-deps scorer
await_log "registry-api unavailable after" "$before" 120
await_gauge 1 60
echo "rules only $((SECONDS - started)) s after the restart"
failsafe=$(world rules-only)
uv run rg-sim replay --run "$failsafe" --from-day 10 --to-day 10 --speed max \
  > "$failsafe/replay.json"
check "$failsafe" rules_only
uv run python - "$(basename "$failsafe")" "$(field "$failsafe/replay.json" "d['produced']")" <<'PY'
import json, sys, uuid
from collections import Counter

from confluent_kafka import Consumer

run_id, expected = sys.argv[1], int(sys.argv[2])
consumer = Consumer({"bootstrap.servers": "127.0.0.1:9094", "group.id": f"demo-{uuid.uuid4()}",
                     "auto.offset.reset": "earliest", "isolation.level": "read_committed"})
consumer.subscribe(["payments.decisions.v1"])
decisions, idle = {}, 0
while len(decisions) < expected and idle < 20:
    m = consumer.poll(1.0)
    if m is None or m.error():
        idle += 1
        continue
    idle = 0
    if dict(m.headers() or []).get("rg-run-id", b"").decode() == run_id:
        d = json.loads(m.value())
        decisions[d["uetr"]] = d
consumer.close()
ds = list(decisions.values())
large = [d for d in ds if d["amount_cents"] >= 300_000]
held = [d for d in large if d["decision"] == "HOLD" and "R005" in d["rules_fired"]]
small = [d for d in ds if d["amount_cents"] < 300_000 and "R005" in d["rules_fired"]]
print(f"day 10: {len(ds)} decisions, modes {dict(Counter(d['mode'] for d in ds))},"
      f" {dict(Counter(d['decision'] for d in ds))}")
print(f"R005 held {len(held)} of the {len(large)} payments of $3,000 or more,"
      f" and fired on {len(small)} smaller ones")
if (len(ds) != expected or any(d["mode"] != "RULES_ONLY" for d in ds) or not large
        or len(held) != len(large) or small):
    sys.exit("M6 demo FAILED: the rules-only fail-safe did not hold as specified")
PY

echo
echo "== 9. Start registry-api again: the scorer's first sync after it answers serves v$v1b"
before=$(logged "champion is now fraud_gbm v$v1b")
started=$SECONDS
$compose up -d --no-deps registry-api
await_log "champion is now fraud_gbm v$v1b" "$before" 90
await_gauge 0 10
echo "serving v$v1b again $((SECONDS - started)) s after registry-api started"

echo
echo "== 10. The versions and the audit trail"
for v in "$v1" "$v1b"; do
  uv run rg-wb version show fraud_gbm "$v"
done
uv run rg-wb audit tail -n 25
echo "M6 demo passed."
