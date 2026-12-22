#!/bin/bash
# M5 MVP demo (spec 14): the second line on the full world. Starts from an empty inventory (M5
# plan D13: stops Postgres and the object store and deletes only their two volumes), registers
# fraud_gbm and submits the newest artifacts/v<N> that has model.joblib, training one first if there
# is none. The validator validates it, the developer's approval is refused (spec 10.1), and the
# validator approves it. Opens the validation report (set DEMO_NO_OPEN=1 to skip). Exits non-zero on
# any unexpected outcome. Synthetic data only.
set -euo pipefail
cd "$(dirname "$0")/.."

compose="docker compose --env-file .env -f deploy/compose/docker-compose.yml"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "M5 demo FAILED: $1"; exit 1; }
# With pipefail, ls finding nothing would end the script here instead of training a model.
latest() { ls artifacts/v*/model.joblib 2>/dev/null | sed 's|artifacts/v||; s|/model.joblib||' | sort -n | tail -1 || true; }
setting() { uv run python -c "from rg_common.settings import Settings; print(Settings().$1)"; }

echo "All data in this demo is synthetic. Railguard never sees real bank data."
echo
echo "== 1. The model: the newest artifacts/v<N> with model.joblib"
version=$(latest)
if [ -z "$version" ]; then
  echo "None yet, so train one first (make demo-m3, without opening its report)."
  DEMO_NO_OPEN=1 scripts/demo-m3.sh
  version=$(latest)
fi
echo "submitting artifacts/v$version"
dev=$(setting rg_developer_identity)
validator=$(setting rg_validator_identity)
due=$(uv run python -c "import json; from rg_wb.tiers import TIER_RULES
print(json.load(open('artifacts/v$version/model_meta.json'))['label_as_of_day'] + TIER_RULES[1].revalidate_days)")

echo
echo "== 2. Empty the inventory: stop Postgres and the object store, delete their volumes, migrate"
$compose rm --stop --force -v postgres objectstore objectstore-init
project=$($compose config | sed -n 's/^name: //p' | tr -d '"')
docker volume rm --force "${project}_postgres-data" "${project}_objectstore-data"
$compose up -d --wait postgres objectstore
$compose run --rm -T objectstore-init  # one-shot: with --wait, its clean exit counts as a failure
uv run rg-wb db upgrade
echo "Build scorer.jar: PAR-002, OPS-001 and EXPL-002 run it"
(cd java && ${GRADLE:-./gradlew} --console=plain -q :scorer:bootJar)

echo
echo "== 3. As $dev: register the model and submit the version"
uv run rg-wb --as "$dev" model register --name fraud_gbm \
  --purpose "Hold or block suspected fraud on simulated instant payments" \
  --materiality HIGH --complexity HIGH
uv run rg-train submit "artifacts/v$version"

echo
echo "== 4. As $validator: validate v$version on the full world (the 22 tests). This takes a while."
uv run rg-wb --as "$validator" validate fraud_gbm "$version" | tee "$tmp/validate"
grep -qx "result: PASS" "$tmp/validate" || fail "the validation did not pass"
echo "Findings it opened (a WARN opens a MEDIUM one, which doesn't block approval):"
uv run rg-wb finding list --model fraud_gbm --version "$version"
[ "${DEMO_NO_OPEN:-0}" = 1 ] || uv run rg-wb report open fraud_gbm "$version"

echo
echo "== 5. As $dev: approve my own version. The workbench must refuse."
conditions="Daily monitoring (Tier 1); revalidate by sim-day $due."
code=0
uv run rg-wb --as "$dev" approve fraud_gbm "$version" --conditions "$conditions" 2> "$tmp/refused" \
  || code=$?
cat "$tmp/refused"
[ "$code" = 1 ] && grep -q "must be independent" "$tmp/refused" \
  || fail "the developer's approval was not refused (exit $code)"

echo
echo "== 6. As $validator: approve, with conditions"
uv run rg-wb --as "$validator" approve fraud_gbm "$version" --conditions "$conditions" \
  | tee "$tmp/approve"
grep -q "; revalidate by sim-day $due$" "$tmp/approve" || fail "the stored revalidation day isn't $due"

echo
echo "== 7. The version and the audit trail"
uv run rg-wb version show fraud_gbm "$version" | tee "$tmp/show"
head -1 "$tmp/show" | grep -q " APPROVED$" || fail "v$version is not APPROVED"
uv run rg-wb audit tail -n 50 | tee "$tmp/audit"
for step in "$dev  model.register" "$dev  version.submit" "$validator  validation.start" \
  "$validator  approval.APPROVE"; do
  grep -qF "  $step  " "$tmp/audit" || fail "the audit trail doesn't have: $step"
done
echo "M5 demo passed."
