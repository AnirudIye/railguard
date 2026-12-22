# ADR-017: Reason codes by swapping one value at a time

Status: accepted on the `open-items` branch, 21 Dec 2026. It changes spec §9.5, so it needs Anirud's yes before the merge.

## Problem

EXPL-002 measured how often the scorer's reason codes matched SHAP's top 3 features on held test payments: 12.8% on v6, 13.35% on v7, against the 60% the spec asks for. On `fraud_gbm` v9 (2,000 held test payments, synthetic data) the old rule scored 21.0%, for two reasons:

- Most held payments had no reason. A feature gave its code only past its 1st or 99th percentile on legitimate payments. A few very busy payees push the 99th percentile of the payee counts to 1,798 payments an hour and 17,412 senders a day, far beyond where the model reacts. 51.6% of the held payments got no code at all.
- The model mostly reacts to the other side. The commonest top SHAP feature is `cdt_distinct_senders_24h` at 0 to 5 senders, where the legitimate median is 51. The only code for it was `PAYEE_FAN_IN`, "many senders", which would be false. For 57.6% of the coded features in SHAP's top 3, the code would have said something untrue about the payment.

## Decision

The scorer scores a held payment again once per feature, with that one value at its median on legitimate training payments. The drop in the raw score is the feature's contribution, and the 3 largest positive ones give the codes. When only rules held the payment, the model gives none.

`contracts/features/reason-codes.v1.yaml` names a code for each side of the median, with a further bound where the name claims more ("new", "young", "many"). It adds `QUIET_PAYEE` and `AMOUNT_LOW`. Java and Python read the same file, and the Java tests compare the scorer's codes with Python's on 3,394 payments.

EXPL-002 keeps its formula and its 60% threshold, but both lists now name values with the new table. Its result also carries the overlap of the two lists (shared codes over all codes) and what one constant code would score.

The feature files stay frozen, though their `reason_code` fields no longer reach a decision.

## Result

`fraud_gbm` v9, synthetic data. The held test payments were looked at while the rule was chosen, so these aren't blind results. On 5,000 held validation payments the new rule gave 98.1% agreement and 87.2% overlap, close to the test figures. The workbench validated a second model, v8's, on 22 Dec 2026 (0ee7649), and it gave 99.1% and 89.3%. The test week was the same, so that isn't a fresh sample either. Timings are from one Apple M5 Pro laptop, on battery.

| Held test payments | Agreement (EXPL-002) | Overlap | No reason given |
| --- | --- | --- | --- |
| Old rule | 21.0% | not measured | 51.6% |
| New rule | 98.3% | 86.8% | 0% |
| `QUIET_PAYEE` for every payment | 99.95% | 43.7% | 0% |

Read the last row before quoting 98.3%. SHAP gives almost every held payment `QUIET_PAYEE`, so the agreement is easy to reach, and the overlap is the number that shows the scorer does better than a constant answer. The first row used the old code names, the other two the new table, so the rows show the change in what a decision says, not only in how features are picked.

Cost: 26 scores instead of 1, a median of 0.041 ms and a p99 of 0.054 ms against 0.005 ms and 0.009 ms for one score (onnxruntime from Python, one thread). Only payments the model holds pay it: 5,892 of 1,388,624 test payments.

## Alternatives

- Swapping in 20 or 50 legitimate payments' values and averaging picked SHAP's features slightly more often (78% against 76%) for 20 or 50 times the scoring.
- Filling up to 3 codes from lower features cut the agreement to 78%, and the extra codes named features that didn't matter much.
- Computing exact SHAP values in the service isn't possible through ONNX, which has no operator for them, and a second model format in Java would have to be kept in step with the first.
- Lowering the 60% threshold was never an option: the thresholds stay as they are (spec §2.6).

## Limits

- One value at a time misses pairs of values that matter only together.
- A code means "compared with a typical legitimate payment", not "suspicious by itself".
- "Typical" is the median over payments, and a few busy payees receive most of them, so `QUIET_PAYEE` fits most ordinary people's accounts. Spec §9.5 says what each code claims.
- Decisions logged before this change keep their old codes.
- Upgrade the monitor before the scorer. An older monitor refuses the two new codes and drops those decisions. On an existing kind cluster, run `make k8s-down`, then `make k8s-up`, because a rerun replaces only the scorer.
