#!/bin/bash
# M10 demo (spec 14, ADR-016): a second, lower-tier model through the same workbench. Trains a
# scorecard (champion) and a gradient boosting model (challenger) on Freddie Mac loan data, submits
# both as credit_default at Tier 2, validates each, and approves or rejects it on its result. Deletes
# nothing: every run adds two versions. A model that fails validation is a result, not an error; the
# script exits non-zero only when a step breaks. DEMO_NO_OPEN=1 skips opening the report.
# You download the data yourself: docs/adr/016-credit-default-model.md says how.
set -euo pipefail
cd "$(dirname "$0")/.."

compose="docker compose --env-file .env -f deploy/compose/docker-compose.yml"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail() { echo "M10 demo FAILED: $1"; exit 1; }
setting() { uv run python -c "from rg_common.settings import Settings; print(Settings().$1)"; }
raw=data/freddie/raw
loans=data/runs/freddie-r48

echo "Freddie Mac loan data, for non-commercial research. Batch only: these models never score live."
echo
echo "== 1. The data"
ls "$raw"/sample_*.zip > /dev/null 2>&1 \
  || fail "$raw has no sample files. Download them from Freddie Mac: docs/adr/016-credit-default-model.md"
[ -f "$loans/manifest.json" ] || uv run rg-credit build --raw "$raw" --out "$loans"
echo "using $loans"
dev=$(setting rg_developer_identity)
validator=$(setting rg_validator_identity)

echo
echo "== 2. The inventory: start Postgres and the object store, keep what's in them, migrate"
$compose up -d --wait postgres objectstore
$compose run --rm -T objectstore-init  # one-shot: with --wait, its clean exit counts as a failure
uv run rg-wb db upgrade
register() { # name, materiality, complexity, purpose
  uv run rg-wb model list | grep "^$1  " > /dev/null \
    || uv run rg-wb --as "$dev" model register --name "$1" --materiality "$2" --complexity "$3" --purpose "$4"
}
register fraud_gbm HIGH HIGH "Hold or block suspected fraud on simulated instant payments"
register credit_default MEDIUM MEDIUM "Refer new mortgages likely to default within 12 months to manual review"

failed_tests() { awk '$2 == "FAIL" {print $1}' "$1" | paste -sd ' ' -; }
for kind in scorecard gbm; do
  echo
  echo "== 3. As $dev: train the $kind and submit it"
  uv run rg-credit train --kind "$kind" | tee "$tmp/train"
  folder=$(sed -n 's/^artifacts: //p' "$tmp/train")
  [ -f "$folder/model.onnx" ] || fail "training the $kind wrote no model"
  uv run rg-train submit "$folder"
  version=${folder##*/v}
  echo "$version" > "$tmp/$kind.version"
  echo "$folder" > "$tmp/$kind.folder"

  echo
  echo "== 4. As $validator: validate credit_default v$version ($kind) at Tier 2, then decide"
  uv run rg-wb --as "$validator" validate credit_default "$version" | tee "$tmp/validate"
  if grep -qx "result: PASS" "$tmp/validate"; then
    uv run rg-wb --as "$validator" approve credit_default "$version" \
      --conditions "Batch use only. Weekly monitoring (Tier 2)."
  else
    grep -qx "result: FAIL" "$tmp/validate" || fail "the validation of v$version gave no result"
    uv run rg-wb --as "$validator" reject credit_default "$version" \
      --reason "Failed: $(failed_tests "$tmp/validate")"
  fi
  uv run rg-wb finding list --model credit_default --version "$version"
done

echo
echo "== 5. Champion and challenger on the test years, and what Tier 2 skips"
uv run python - "$(cat "$tmp/scorecard.folder")" "$(cat "$tmp/gbm.folder")" <<'PY'
import json
import sys
from pathlib import Path

from rg_wb.suite import CATALOGUE_ORDER
from rg_wb.tiers import required

for folder in sys.argv[1:]:
    e = json.loads((Path(folder) / "eval.json").read_text())
    m, ci = e["models"]["champion"], e["models"]["champion"]["pr_auc_ci"]
    name = f"{e['run']['kind']} ({e['run']['role']})"
    print(f"{name:<24} PR-AUC {m['pr_auc']:.4f} [{ci['low']:.4f}, {ci['high']:.4f}]  "
          f"ROC-AUC {m['roc_auc']:.4f}")
print("Tier 1 requires and Tier 2 doesn't:",
      ", ".join(t for t in CATALOGUE_ORDER if required(t, 1) and not required(t, 2)))
PY

echo
echo "== 6. Two models, two tiers"
uv run rg-wb model list
uv run rg-wb version list credit_default
[ "${DEMO_NO_OPEN:-0}" = 1 ] || uv run rg-wb report open credit_default "$(cat "$tmp/scorecard.version")"
echo "M10 demo finished."
