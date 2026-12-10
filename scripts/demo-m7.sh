#!/bin/bash
# M7 MVP demo (spec 14): the load harness and the runtime dashboard, live. Generates a fresh-seed dev
# world, opens the runtime dashboard (unless CI is set), runs rg-load's `demo` profile (1,000
# payments a second for 120 s) into the stack that is already up, prints the latency next to spec
# 9.7's targets, and asserts that nothing was lost or duplicated and that each runtime panel's first
# query returned data from Prometheus (the DLQ and dropped-duplicates panels are
# exempt). Prometheus and Grafana are recreated first, so they run this checkout's config on a stack
# that was started earlier. The scorer decides with whatever
# model the inventory serves (rules only when it is empty). Exits non-zero on any failed check.
# Synthetic data, measured on one laptop. Set DEMO_SEED to reproduce a run.
set -euo pipefail
cd "$(dirname "$0")/.."

seed=${DEMO_SEED:-$(date +%s)}
world=data/runs/demo-m7-$seed
out=bench/tmp/demo-m7-$seed # one folder per run: rg-load never overwrites a results file
compose="docker compose --env-file .env -f deploy/compose/docker-compose.yml"
fail() { echo "M7 demo FAILED: $1"; exit 1; }

echo "Synthetic data. Portfolio project. Measured on one laptop, not a production claim."
# DEMO_M7_RESULTS=<file> skips steps 1 to 4 and checks that results file (used to test the checks).
if [ -n "${DEMO_M7_RESULTS:-}" ]; then
  results=$DEMO_M7_RESULTS
else
  echo
  echo "== 1. Prometheus and Grafana run this checkout's config"
  $compose up -d --force-recreate --no-deps --wait prometheus grafana

  echo
  echo "== 2. A fresh dev world (seed $seed)"
  uv run rg-sim generate --config sim/configs/dev.yaml --seed "$seed" --out "$world" > /dev/null
  echo "$world"

  echo
  echo "== 3. The runtime dashboard"
  if [ -z "${CI:-}" ]; then
    open http://127.0.0.1:3000/d/railguard-runtime || echo "(could not open a browser; the URL is above)"
  else
    echo "CI is set, so it stays closed: http://127.0.0.1:3000/d/railguard-runtime"
  fi

  echo
  echo "== 4. rg-load run, profile demo: 1,000 payments a second for 120 s"
  uv run rg-load run --world "$world" --profile demo --out "$out"
  results=$(ls "$out"/*-demo.json 2>/dev/null) || fail "rg-load wrote no results file in $out"
fi

echo
echo "== 5. Latency against spec 9.7's targets, then lost and duplicates"
uv run python - "$results" <<'PY' || exit 1  # the check prints its own "M7 demo FAILED" line
import json
import sys

d = json.load(open(sys.argv[1]))
r = d["runs"][0]
hw = d["hardware"]
print(f"Synthetic data, measured on one laptop, profile {d['profile']['name']}, commit {d['commit'][:7]}"
      f"{' (working tree had changes)' if d['dirty'] else ''}")
p99, svc = r["latency_ms"]["p99"], r["in_service_p99_ms"]
lat = r["latency_ms"]
print(f"end-to-end ms: p50 {lat['p50']}, p99 {p99}, p99.9 {lat['p999']}, max {lat['max']}"
      f" ({r['decisions']} decisions, {r['achieved_rate']:.0f}/s achieved)")
print(f"in-service p99 (decide stage): {svc} ms")
print(f"in-service p99 <= 5 ms:   {'no measurement' if svc is None else 'met' if svc <= 5 else 'missed'}")
print(f"end-to-end p99 <= 100 ms: {'met' if p99 <= 100 else 'missed'}"
      " (the target is for 1,000/s held for 10 min; this run is 120 s)")
print(f"lost {r['lost']}, duplicates {r['duplicate_decisions']}, DLQ {r['dlq_total']},"
      f" timed out {r['timed_out']}, scorer died {r['scorer_died']}")
bad = [name for name, ok in {
    "lost decisions": r["lost"] == 0,
    "duplicate decisions": r["duplicate_decisions"] == 0,
    "DLQ records": r["dlq_total"] == 0,
    "no in-service p99 measured": svc is not None,
    "the scorer died": not r["scorer_died"],
    "the collector timed out": not r["timed_out"],
}.items() if not ok]
sys.exit(f"M7 demo FAILED: {', '.join(bad)}") if bad else print("0 lost, 0 duplicates and 0 DLQ: met")
PY

echo
echo "== 6. Each runtime panel's first query returns data from Prometheus"
# The run's window, so the e2e histogram counts although its Pushgateway group is deleted at the end.
sleep 10 # one scrape interval after the last push
uv run python - "$results" <<'PY' || exit 1  # the check prints its own "M7 demo FAILED" line
import json
import sys
import urllib.parse
import urllib.request

r = json.load(open(sys.argv[1]))["runs"][0]
start = r["started_wall_ms"] / 1000
end = start + r["elapsed_s"]
# A clean run has no DLQ records or dropped duplicates, so those two panels may be empty.
exempt = {"DLQ rate", "Duplicates dropped"}
dash = json.load(open("deploy/compose/grafana/dashboards/railguard-runtime.json"))
empty = []
for panel in dash["panels"]:
    targets = panel.get("targets") or []
    if not targets:
        continue
    expr = targets[0]["expr"]
    qs = urllib.parse.urlencode({"query": expr, "start": start, "end": end, "step": 5})
    with urllib.request.urlopen(f"http://127.0.0.1:9090/api/v1/query_range?{qs}", timeout=20) as resp:
        body = json.load(resp)
    series = body["data"]["result"] if body["status"] == "success" else []
    points = sum(len(s["values"]) for s in series)
    note = " (exempt)" if panel["title"] in exempt else ""
    print(f"{panel['title']}: {len(series)} series, {points} points{note}")
    if not series and panel["title"] not in exempt:
        empty.append(panel["title"])
if empty:
    sys.exit(f"M7 demo FAILED: no data for {', '.join(empty)}")
PY

echo
echo "M7 demo passed."
