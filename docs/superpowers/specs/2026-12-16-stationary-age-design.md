# Stationary account age: features.v2 (design)

Status: draft for Anirud's approval, 16 Dec 2026. It changes spec values, so nothing is built until he approves it.

## Why

`dbt_age_days` and `cdt_age_days` count days since an account was first seen in the run. All 100,000 starting accounts are first seen around day 0, so their age is the sim day, and the 365-day cap never applies in a 130-day world. A training set whose newest days hold only labelled fraud (M8 A3) teaches "older account means fraud". The rows fail CAL-001 and STAB-001 (ADR-011 A6, A7). M8 worked around this by training every recent payment with no fraud label as legitimate (A8, `recent_negatives`). That put 7,849 structuring payments into training as legitimate and kept the challenger's offline structuring recall at 2.95% (0.188 ground truth in the demo). PROGRESS Open 23 and ADR-011 A12 propose stationary age features as the follow-up.

## Goals

- Account age means the same thing on every day the model trains or scores on.
- The challenger can train with A3's labelled recent fraud and no A8 recent negatives, and still pass CAL-001 and STAB-001.
- Models trained on v1 features keep scoring exactly as they do today.
- A measured answer: ground-truth structuring recall on full-world days 117 to 130, compared with the M8 challenger's 2.95%.

## Non-goals

- No change to `features.v1.yaml`, `rules.v1.yaml`, any threshold, the maturity rule, the splits or the 14-day warm-up.
- No retraining of the registry's existing models (v1 to v7) and no change to their recorded results.
- No rerun of the full `make demo`. The offline measurement is the deliverable. A demo rerun is a separate, hours-long job for Anirud to schedule.

## Anti-goals

- A v1 model scored on capped ages, in the scorer, the workbench or the monitor. That would change scores without anyone seeing it.
- Dropping A8 when the measurement says the v2 challenger without it fails CAL-001 or STAB-001.

## Decisions (Anirud, 16 Dec 2026)

- D1. A new spec, `contracts/features/features.v2.yaml`. It is v1 with `dbt_age_days` and `cdt_age_days` capped at 14 days instead of 365. Same 25 names, indexes, directions and reason codes.
- D2. Cap at 14. Training rows start on day 15 (the 14-day warm-up), so every starting account sits at 14 in every train, validation, test and live row. Accounts opened during the run (40 a day, about half of the mule ring members and the structuring rings opened 7 days before day 100) count up from 0 for their first two weeks. Rule R003 (`dbt_age_days < 2`) is unaffected.
- D3. Scored per model. The scorer still computes the v1 vector, and runs the rules on it as today. Each model gets the vector for its own `feature_spec_version`: v2 applies the caps. A v1 champion and a v2 shadow run side by side, which is the demo's setup.

## Approaches considered

- Chosen: a 14-day cap in features.v2, applied per model (D1 to D3).
- features.v1 edited in place, everything retrained. The smallest diff, but it breaks the frozen-spec rule (spec header: frozen after M4) and leaves v1 to v7's recorded numbers and the current champion invalid. Rejected.
- Bucketed age. The same as a cap with less resolution. The trees already split age into ranges, so it loses detail for no gain. Dropped.
- Age relative to a rolling reference (world age or a percentile). Still shifts in the early days, and the scorer would need state across the whole world. Dropped.

## How it works

### The spec

`features.v2.yaml` is a full copy of v1 with `version: v2`, a header saying what changed and why, and on the two age features a new optional key `cap: 14` with the definition rewritten to say "capped at 14". v1 has no `cap` key and stays byte-for-byte the same. The loaders (`rg_common.features`, Java `FeatureSpec`) read `cap` as optional. DATA-001's declared ranges for the two age features stay as they are (null rate 0, no sentinel).

One derivation, written once in each language: v2's vector is v1's vector with `min(value, cap)` on every feature that declares a cap. The reference and polars implementations keep computing v1 and don't change. Parity between them is unaffected.

### Python

- `rg_common.features`: `FeatureDef.cap: float | None`, and a function that applies a spec's caps to a v1 matrix or frame (polars and numpy as needed).
- `rg_train`: `rg-train run` and the worker train on v2 by default, with a `--feature-spec` option for v1. `build_dataset` takes the spec version and applies its caps after `run_features`. `model_meta.json`'s `feature_spec_version` records it, and golden vectors come from the capped matrix, so the scorer's smoke test and PAR-001/PAR-002 work as they do now.
- Every place that uses a model's features reads the model's version, not the default: `rg_wb` evidence (`build_dataset` from `meta`), the DATA, STAB, EXPL and ROB suites, the reason reference (`reasons.py`) and the monitoring reference (`run.py`). Metas without `feature_spec_version` mean v1 (P3 style).
- `rg_monitor`: before comparing a day's stored vectors with a version's reference, it applies that version's caps. The cap is idempotent, so it doesn't matter whether the stored vector came from a v1 or a v2 champion. One limit: a v1 model compared on vectors that a v2 champion logged sees ages capped at 14. That only happens after a v2 champion with a v1 shadow (a rollback), and the monitor logs the case.

### Java scorer

- `FeatureSpec` loads both specs from the classpath and exposes the caps by version.
- `LoadedModel` (or `ModelHolder` at load time) records its spec version and (my call) refuses to load a model whose `feature_spec_version` the scorer doesn't know (a `ModelRefusedException`, as for a bad sha256). A meta without the field means v1.
- `DecisionProcessor` builds each model's vector from the v1 vector before scoring. The decision record carries the vector and the `feature_spec_version` of the model that decided: the champion's, or v1 in rules-only mode. Shadow scores use the shadow's own vector. Reason codes use the deciding model's vector and reference.
- The feature processors (`DebtorFeatureProcessor`, `CreditorFeatureProcessor`) keep computing v1. Their 365 caps stay.

### Training rule

The M8 rule stays available. The measurement decides the default:

1. v2 features, A3 only (`recent_positives`, no `recent_negatives`), `recency_weight_days` 14 as in M8.
2. If 1 fails CAL-001 or STAB-001: v2 features, A3 plus A8, `recency_weight_days` 14.
3. The M8 challenger (v1 features, A3 plus A8, commit 3bccc2f) is the baseline: 2.95%. Its artifacts are still on disk in `data/demo/t10b-full/artifacts/v1` (as of 116, `t_hold` 0.00417), next to the A3-only v1 model from the A6 diagnosis in `data/demo/a6-full`.

My call, for Anirud to check: the worker's default becomes the v2 rule that passes CAL-001 and STAB-001 with the better structuring recall. If neither beats 2.95%, the worker keeps the M8 rule on v1 features, and the docs say so. Either way the result goes to Anirud before the default changes.

## Measurement

Full world, seed 20270104, as of sim-day 116, offline, one training at a time on AC power (about 25 minutes and 12.4 GB peak each). For each rule above: CAL-001 slope and intercept, STAB-001 PSI, the challenger's hold rate, and ground-truth structuring recall on days 117 to 130 at its `t_hold` (held, blocked or rules-held), counted the same way as ADR-011's 2.95%. The script that produced 2.95% wasn't committed, so the new script (committed under `scripts/`, writing nothing but its own output to `reports/`) first recounts the t10b-full model and v1 (`artifacts/v1`) and must reproduce 2.95% and 0.93%. If it can't, the definition is settled with Anirud before any new model is measured. Also the number of structuring payments the rule trains as legitimate (7,849 under M8). PROGRESS and the ADR record the numbers as produced, labelled synthetic and measured on one laptop.

## Tests and checks

- Python: the v2 loader reads `cap`; the cap helper; a v2 dataset has every starting account's age at 14 from day 15; `build_dataset` for a v1 meta is unchanged (dataset hash of an existing fixture); monitor CSI applies the version's caps.
- Java: a v2 model scores on capped ages and a v1 model on raw ages in the same topology test; the decision record carries the deciding model's version and vector; an unknown spec version is refused; a v2 test model's golden vectors pass the smoke test.
- `make check`, `make py-test` and the Java tests green.

## Docs

A new ADR-014 (stationary age, features.v2) records D1 to D3, the approaches, the measurement and the chosen training rule. ADR-011's A12 and Consequences, PROGRESS Open 23 (closed or updated with the result), the README's feature section, and the RAILGUARD_SPEC feature section's pointer to v2, worded as a recorded deviation.

## Left to the builder

- Exact class and function names, and whether the cap is applied in `LoadedModel` or in `DecisionProcessor`.
- How the measurement script is organised, as long as it counts recall the way ADR-011's number was counted.
- Commit order.
