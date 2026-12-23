# ADR-014: Stationary account age (features.v2)

Status: accepted, 16 Dec 2026

## Context

`dbt_age_days` and `cdt_age_days` count days since the run first saw an account. Every account in the starting population appears around day 0, so its age is the sim day, and v1's 365-day cap never applies in a 130-day world. A model trained on matured payments plus recent labelled fraud (ADR-011 A3) sees old accounts only in fraud rows and learns that age means fraud: it failed CAL-001 and STAB-001 (A6, A7). M8 worked around this by adding every recent payment without a fraud label as a legitimate row (A8). That put 7,849 ground-truth structuring payments into training as legitimate, and the challenger caught 2.95% of structuring offline on days 117 to 130 (PROGRESS Open 23, A12).

## Decision

Anirud approved the design (`docs/superpowers/specs/2026-12-16-stationary-age-design.md`) and the training rule on 16 Dec 2026.

- D1. `contracts/features/features.v2.yaml` is v1 with both ages capped at 14 days, through a new optional `cap` key. v1 stays byte for byte as it was.
- D2. The cap is 14 because training rows start on day 15, after the 14-day warm-up. Every starting account sits at 14 on every day a model trains or scores on. Accounts opened during the run, among them half the mule ring members and the structuring rings opened 7 days before the drift, count up from 0 for their first two weeks. Rule R003 (`dbt_age_days < 2`) is unaffected.
- D3. Each model scores on its own spec version. The scorer and the offline code compute the v1 vector and run the rules on it; a model whose `feature_spec_version` is v2 gets that vector with the caps applied. The decision records the deciding model's vector and version. A meta without a version means v1, and the scorer refuses a model whose version it has no spec for.
- D4. `rg-train run` and the retrain worker train on v2. The worker trains A3 alone (`recent_positives`, recency weight 14) and no longer adds A8's recent negatives.

The monitor needed no change. Against a v2 reference every bin edge sits below 14, the reference's maximum, so a raw age above 14 lands in the same open top bin as 14 and the CSI is the same (`test_a_v2_reference_bins_raw_ages_as_capped`).

## Measurement

Full world, seed 20270104, as of sim-day 116, both challengers scored offline as the scorer would on days 117 to 130: 2,681,352 payments, 6,886 of them structuring. Synthetic data, measured on one laptop (Apple M5 Pro, AC power), `scripts/measure-age.py` at commit 1159c66.

| | M8 challenger (v1, A3 + A8, 3bccc2f) | v2, A3 alone |
|---|---|---|
| Structuring held, model alone | 0.0295 | 0.9816 |
| ATO and APP scam held | 0.882 and 0.952 | 0.985 and 1.000 |
| Legitimate held, model alone | 0.000003 | 0.0036 |
| Legitimate held, model and rules | 0.0038 | 0.0073 |
| CAL-001 slope and intercept | 0.997 and -0.072 | 0.997 and -0.073 |
| STAB-001 | 0.082 | 0.011 |
| Structuring trained as legitimate | 7,849 | 0 |

ADR-011's figures count the model alone (score at or above `t_hold`). The script reproduced them before measuring anything new: 0.0295 for the M8 challenger, 0.0093 for the M8 v1 (`artifacts/v9`) and 7,849 trained as legitimate. CAL-001 comes from the training run's `eval.json`, which `rg-wb validate` recomputes within tolerance; STAB-001 was recomputed offline with the suite's bins and floor. The full suite hasn't run on the v2 challenger, because that would write a test version into the demo's inventory. Training took 1,086 s with a 13.2 GB peak.

The model's legitimate hold rate ranged from 0.0028 to 0.0059 by day, highest on two days a week, with no upward trend across the 14 days. A model leaning on `pair_count_90d`, which still grows with world age until day 90, would drift up. The rules hold about 0.0037 of legitimate payments under both models.

## Alternatives considered

- Edit v1 in place and retrain every model. The smallest diff, but it breaks the rule that v1 is frozen after M4 and invalidates v1 to v9's recorded results.
- Bucketed age. A coarser cap: the trees already split age into ranges, so buckets lose detail for nothing.
- Age relative to a rolling reference such as world age. It still shifts in the early days and needs state across the whole world in the scorer.
- A3 with A8 on v2 features. Not trained: the plan trained it only if A3 alone failed CAL-001 or STAB-001.

## Consequences

- Models v1 to v9 keep scoring exactly as before; a v1 champion and a v2 shadow run side by side.
- A v2 model logs capped ages, so its STAB-002 and the monitor's age CSI should stop reporting the calendar drift that v1 models show.
- After a rollback to a v1 shadow under a v2 champion, the monitor compares the v1 model's reference with capped ages. Its age CSI is then wrong for ages above 14.
- The full `make demo` reran on 19 Dec 2026 with v1 on v1 features and the worker's challenger on v2 (9141cf0). Ground-truth structuring recall rose from 0.152 before the swap to 0.972 after it, against 0.157 to 0.188 in the M8 run. On 23 Dec 2026, with the scorer that ADR-018 fixed, it rose from 0.200 to 0.982 (a5e0e99). `docs/demo-script.md` has both runs. Synthetic data, measured on one laptop (Apple M5 Pro).
