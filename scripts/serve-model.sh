#!/bin/bash
# Serves artifacts/v<N> through the whole approval gate (M6 plan D8, spec 4.3). As the developer:
# registers fraud_gbm if needed and submits the version. As the validator: validates it on the full
# world (the 22 tests; about 4 minutes and 9 GB), approves it, and promotes it to champion with the
# first-model exemption. Then waits for the scorer to load it. Needs the stack up (make up, which
# also builds the scorer.jar that validation runs). Exits non-zero on any refusal, the workbench's
# or the scorer's. Synthetic data only.
set -euo pipefail
cd "$(dirname "$0")/.."

version=${1:?usage: scripts/serve-model.sh <N>, which serves artifacts/v<N>}
setting() { uv run python -c "from rg_common.settings import Settings; print(Settings().$1)"; }
prometheus() { curl -sf 127.0.0.1:8080/actuator/prometheus; }
refused() { prometheus | awk '/^railguard_model_refused_total\{/ {n += $2} END {print n + 0}'; }
rules_only() { prometheus | awk '/^railguard_rules_only / {print $2 + 0}'; }
dev=$(setting rg_developer_identity)
validator=$(setting rg_validator_identity)
due=$(uv run python -c "import json; from rg_wb.tiers import TIER_RULES
meta = json.load(open('artifacts/v$version/model_meta.json'))
print(meta['label_as_of_day'] + TIER_RULES[1].revalidate_days)")

echo "-- As $dev: register fraud_gbm if needed, and submit v$version"
models=$(uv run rg-wb model list)  # on its own line, so a failure (no database, say) stops here
if ! grep -q "^fraud_gbm  " <<< "$models"; then
  uv run rg-wb --as "$dev" model register --name fraud_gbm \
    --purpose "Hold or block suspected fraud on simulated instant payments" \
    --materiality HIGH --complexity HIGH
fi
uv run rg-train submit "artifacts/v$version"

echo "-- As $validator: validate v$version on the full world, approve it, promote it to champion"
started=$SECONDS
uv run rg-wb --as "$validator" validate fraud_gbm "$version"
echo "validated in $((SECONDS - started)) s"
uv run rg-wb --as "$validator" approve fraud_gbm "$version" \
  --conditions "Daily monitoring (Tier 1); revalidate by sim-day $due."
before=$(refused) || { echo "Can't read the scorer's metrics: is the stack up (make up)?"; exit 1; }
uv run rg-wb --as "$validator" promote fraud_gbm "$version" --mode champion

# The first-model exemption means no other champion, so a champion loaded now is this one.
echo "-- The scorer: waiting up to 60 s for it to verify and load v$version"
only=""
for _ in $(seq 60); do
  sleep 1
  # A failed scrape, as while the scorer restarts, isn't an answer: poll again.
  count=$(refused) && only=$(rules_only) || continue
  if [ "$count" -gt "$before" ]; then
    echo "The scorer refused v$version: see its WARN line (docker compose logs scorer)."
    exit 1
  fi
  if [ "$only" = 0 ]; then
    echo "serving fraud_gbm v$version"
    exit 0
  fi
done
echo "The scorer did not load v$version within 60 s (railguard_rules_only ${only:-unreadable})."
exit 1
