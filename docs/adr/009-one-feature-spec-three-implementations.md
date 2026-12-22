# ADR-009: One feature spec, three implementations

Status: accepted, 2 Dec 2026 (M3)

## Context

The model's 25 features are computed in three places: a slow, readable reference (`rg_features.reference`), a fast batch version for building training tables (`rg_features.offline`), and the scorer's Kafka Streams topology (M4). If any two disagree, the model is trained on one thing and scored on another, and nothing crashes to say so. Spec §8.1–§8.3 make `contracts/features/features.v1.yaml` the single definition and require parity tests.

## Decision

- **The spec is the contract.** `features.v1.yaml` defines each feature's name, index, window, definition, missing value, direction and, from M3, `reason_code`: the decision.v1 reason a feature raised when it was unusual. Since ADR-017, `reason-codes.v1.yaml` decides the reasons, and this field no longer reaches a decision. It may change until the end of M4; after that a change means `features.v2.yaml`.
- **The reference is the source of truth.** It's checked against a brute-force oracle on random streams. The other two are checked against it.
- **The offline algorithm.** Each payment is an outgoing event of its debtor, an incoming event of its creditor and an event of its (debtor, creditor) pair. Within an account or pair, events are in payment order, so a window `[t - W, t)` runs from the first event at or after `t - W` (the lower edge counts) to the payment's own position. `searchsorted` finds both ends, counts are the gap, and sums come from cumulative sums in integer cents.
- **Distinct counts without expansion.** The plan first expanded each payment's 24-hour window into rows. The full world has a creditor with 35,258 payments in one day, which would mean about 38 billion rows. Instead, a distinct count is the window count minus the earlier events whose previous payment on the same pair is also inside the window. Each such event adds 1 to a contiguous range of later payments, so a difference array and one cumulative sum give every count exactly. New payees in a 24-hour window always have different creditors, because a second payment to the same creditor within 90 days isn't new, so `dbt_new_payees_24h` is a plain count.
- **Parity tolerances.** The 15 count, flag and hour features must match exactly. The 10 others must match within a relative error of 1e-9 (absolute 1e-12 near zero).
- **Parity fixtures.** 200 hypothesis streams with equal timestamps and window edges at exactly 1 hour, 24 hours and 90 days; the 50,000 dev-world payments from sim-day 15 with their warm-up; every dev-world payment touching 300 seeded accounts across 30 days (long gaps, 30-day caps, 50-payment medians); and self-payments with a null remittance column.
- **Prefix invariance.** A payment's features depend only on earlier payments, so features computed on the payments up to day 20 equal the same rows computed on all 30 days. A test checks it. That's what lets the dataset compute features only up to the maturity cutoff.
- **Online (M4).** The topology must reproduce the reference on the same fixtures with Kafka Streams' `TopologyTestDriver`, under the same tolerances. The multi-partition mismatch rate is measured separately (§8.3, ADR-010).

## Alternatives considered

- **Training on the reference features.** Exact by definition, but it rescans each window for every payment. That's about 33,700 payments a second on the dev world, and quadratic for busy accounts: the busiest full-world creditor receives about 35,000 payments a day, so the 10.5 million payments up to day 55 would take hours, every time the dataset is built.
- **Polars rolling windows per account.** `rolling` by time handles counts and sums, but not distinct counterparties, the uetr tie-break at equal timestamps, or the inclusive lower edge as the spec defines them without the same care.
- **Exploding windows for every feature.** Simple, and too large for busy creditors at full-world scale.

## Consequences

- The offline features run on the full world up to day 55 (10,500,656 payments) in 27 seconds at 7.9 GB peak memory, inside the 12 GB budget.
- Any change to a feature definition means changing the YAML, the reference, the offline code and (from M4) the Java topology, with the parity tests run on each.
- A new feature needs its reason codes too: in `reason-codes.v1.yaml` since ADR-017, in `reason_code` before.
