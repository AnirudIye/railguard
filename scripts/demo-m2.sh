#!/bin/bash
# M2 MVP demo (spec 14): the realistic synthetic world. Generates the 30-day dev world, writes and
# opens its data report, prints the rules-only baseline on matured labels (and, apart from it, the
# ground-truth numbers a real bank wouldn't have), then replays sim-days 14-15, payments and
# labels, through the live pipeline. make demo-m2 starts it on an empty inventory (M5 plan D13), so
# the scorer has no model loaded and decides with the R005 fail-safe: every decision must be
# RULES_ONLY. Exits non-zero on any failure. Synthetic data only.
# Set DEMO_SEED to reproduce a run; the default is a fresh seed so earlier runs can't collide.
set -euo pipefail
cd "$(dirname "$0")/.."

seed=${DEMO_SEED:-$(date +%s)}
run=data/runs/demo-m2-$seed
run_id=$(basename "$run")
field() { uv run python -c "import json,sys; d=json.load(open('$1')); print(eval(sys.argv[1]))" "$2"; }

echo "All data in this demo is synthetic. Railguard never sees real bank data."
echo
echo "== 1. Generate the dev world: 30 sim-days, 10,000 accounts, fraud and labels (seed $seed)"
uv run rg-sim generate --config sim/configs/dev.yaml --seed "$seed" --out "$run"

echo
echo "== 2. Synthetic data report: $run/report.html"
echo "Each check compares an observed rate with the config, within 20%. This world is small (about"
echo "50 ATO incidents), so a check can miss by chance. The acceptance run is the full world:"
echo "rg-sim report --run <full world> --strict."
uv run rg-sim report --run "$run" --open

echo
echo "== 3. Rules-only baseline (R001-R004) on payments matured by sim-day 60, with labels known by then"
uv run rg-train baseline --run "$run" --as-of-day 60 | tee "$run/baseline.json"

echo
echo "== 4. Replay sim-days 14-15 (payments and the labels reported on those days) at max speed"
# Days 14-15, not 1-2: fraud reports lag by days, so the first labels arrive around day 3.
uv run rg-sim replay --run "$run" --from-day 14 --to-day 15 --speed max > "$run/replay.json"
payments=$(field "$run/replay.json" "d['produced']")
labels=$(field "$run/replay.json" "d['labels_produced']")
echo "replayed $payments payments and $labels labels"

echo
echo "== 5. Count what the scorer decided"
uv run rg-load collect --run-id "$run_id" --expect "$payments" --idle 10 --timeout 600 \
  > "$run/collect.json"
decisions=$(field "$run/collect.json" "d['decisions_total']")
lost=$(field "$run/collect.json" "d['lost']")
rules_only=$(field "$run/collect.json" "d['gaps']['by_model_version'].get('rules_only', 0)")
echo "decisions: $decisions for $payments payments, outcomes" \
  "$(field "$run/collect.json" "d['decisions_by_outcome']"), lost $lost, rules only $rules_only"

if [ "$decisions" -ne "$payments" ] || [ "$lost" -ne 0 ] || [ "$labels" -le 0 ] \
  || [ "$rules_only" -ne "$decisions" ]; then
  echo "M2 demo FAILED"
  exit 1
fi
echo "M2 demo passed."
