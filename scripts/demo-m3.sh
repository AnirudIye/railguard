#!/bin/bash
# M3 MVP demo (spec 14): model v1, offline. Generates the full 130-day world unless the one in
# data/runs/full already matches sim/configs/full.yaml, then runs rg-train run as of sim-day 85:
# the dataset, a seeded search, calibration and thresholds, both baselines, the out-of-time
# evaluation and the ONNX export checked against scikit-learn (PAR-001), into a new
# artifacts/v<N>/. Opens the evaluation report (set DEMO_NO_OPEN=1 to skip). No Docker needed.
# Exits non-zero if training fails, PAR-001 is above 1e-5 or model_meta.json misses a field.
# Synthetic data only.
set -euo pipefail
cd "$(dirname "$0")/.."

run=data/runs/full
want=$(uv run python -c "
import hashlib; from pathlib import Path; from rg_sim.config import load_config
print(hashlib.sha256(load_config(Path('sim/configs/full.yaml')).model_dump_json().encode()).hexdigest())")
have=$(uv run python -c "import json; print(json.load(open('$run/manifest.json'))['config_sha256'])" 2>/dev/null || true)
open_flag=--open
[ "${DEMO_NO_OPEN:-0}" = 1 ] && open_flag=--no-open

echo "All data in this demo is synthetic. Railguard never sees real bank data."
echo
if [ "$want" = "$have" ]; then
  echo "== 1. Full world: $run already matches sim/configs/full.yaml, so it is reused"
else
  echo "== 1. Generate the full world: 130 sim-days, about 105,000 accounts and 25 million payments"
  uv run rg-sim generate --config sim/configs/full.yaml --out "$run"
fi

echo
echo "== 2. Train and evaluate the fraud model as of sim-day 85 (train days 15-41, validation 42-48, test 49-55)"
echo "A 30-trial seeded search, then both baselines and the evaluation. This takes a while."
uv run rg-train run --run "$run" --as-of-day 85 "$open_flag"

echo
echo "== 3. Check the newest model version: PAR-001 and the model_meta.json fields (DOC-001)"
uv run python - <<'PY'
import json, re, sys
from pathlib import Path
from rg_train.export import missing_meta_fields
latest = max((p for p in Path("artifacts").iterdir() if re.fullmatch(r"v\d+", p.name)),
             key=lambda p: int(p.name[1:]))
meta = json.loads((latest / "model_meta.json").read_text())
missing, parity = missing_meta_fields(meta), meta["onnx_parity_max_abs_diff"]
print(f"{latest}: PAR-001 max difference {parity:.3g}, missing metadata fields: {missing or 'none'}")
sys.exit(1 if missing or parity > 1e-5 else 0)
PY
echo "M3 demo passed."
