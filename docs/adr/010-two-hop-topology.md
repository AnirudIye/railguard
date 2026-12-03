# ADR-010: Two-hop topology for creditor features, and putting each hop back in event-time order

Status: accepted, 2 Dec 2026 (M4)

## Context

A payment's 25 features need both sides of it: the debtor's recent payments out and in (features 6 to 17), the creditor's payments in and out (18 to 22), and the pair's history (23, 24). `payments.inbound.v1` is keyed by debtor, and Kafka Streams keeps state per key and partition, so one task never sees both accounts' state at once. The features must equal the Python reference (spec §8.3): exactly on one partition, and with the 6-partition mismatch measured against a target of under 0.1% of payments.

## Decision

- **Two hops, each keyed by the account whose state it reads** (spec §9.3):
  1. After ingest and dedupe, a fan-out writes the payment to `scorer.hop1.v1` keyed by creditor, then an OUTFLOW record keyed by debtor.
  2. Hop 1 keeps each account's incoming payments, and its outgoing ones from OUTFLOW records, so it can compute the creditor features, including `cdt_out_count_1h` and the creditor's first appearance as either party. It records the inflow, then writes the payment with its creditor features to `scorer.hop2.v1` keyed by debtor, then an INFLOW record keyed by creditor.
  3. Hop 2 keeps each account's outgoing payments, its incoming ones from INFLOW records, and the pair state. It computes the remaining features and scores the payment.

  Writing the payment before its own activity record means a payment to oneself never counts itself.
- **Explicit hop topics.** The topology uses the Processor API, where only the DSL creates internal repartition topics. So `scorer.hop1.v1` and `scorer.hop2.v1` are created by `create-topics.sh`, partitioned like the inbound topic.
- **State: sliding totals, one small key per event.** Each account role keeps a 48-byte summary of its 1-hour and 24-hour windows: counts, sums, distinct counterparties and new payees. Each event is stored under its own key. Advancing a role to a payment's time subtracts each event once as it leaves a window, and deletes it when it leaves the day. This costs the same per event for a creditor with 35,258 payments a day as for a quiet one, and no stored value comes near Kafka's 1 MB limit. Per-account values hold first seen, last in and out, and the last 50 amounts.
- **Pairs are never deleted.** The reference keeps every pair's last payment time and caps `pair_secs_since_last` at 90 days. Deleting a quiet pair would turn its next feature from the cap into -1, so spec §9.3's 90-day payee eviction applies only to each pair's time list, pruned whenever the pair is touched. Events leave the store as windows slide, so no punctuator is needed for them either.
- **A reorder buffer in front of each hop** (Anirud's decision, 2 Dec). Several upstream tasks write to each hop partition, and under exactly-once each task's records become visible only when it commits. Payments to a busy account therefore arrived out of event-time order. With no buffer, 15–47% of payments had at least one feature different from the reference at 200 to 1,000 payments a second, though only 0.04–0.33% of hold decisions changed.

  Each hop now writes its input to a state store keyed by (event time, UETR, kind), with a payment ahead of its own activity record. A wall-clock punctuator releases records in that order once the earliest has waited the grace (`scorer.reorder.grace-ms`). A record that still arrives after later ones have left is processed anyway, uses the window totals as they stand, and is counted in `railguard_feature_late_events_total`. Grace 0 turns the buffer off. Kafka Streams' `poll.ms` follows the punctuation tick, so idle polls don't delay the release.

## Measured

Synthetic data. 50,000 dev-world payments from sim-day 15 on 6 partitions, a fresh stack each run, model v4. The first table counts payments with any of the 25 features different from the reference's. The latency table is from the host clock (receipt minus `rg-sent-at`) at a steady 1,000 payments a second for one dev sim-day.

MEASUREMENTS

## Alternatives considered

- **A GlobalKTable of creditor state that hop 1 updates** (spec §16.1's fallback). Every task reads the same creditor state, but updates still land in an order no task controls, so the busy-creditor reordering stays. It also replicates all creditor state to every instance.
- **One partition.** Exact by construction, but it gives up the parallelism that §9.7's 1,000 payments a second over 6 partitions assumes.
- **Accepting the mismatch** (option 1). The hold decisions barely moved, but the features the model sees online would differ from the ones it was trained on far more than §8.3 allows.

## Consequences

- Each hop adds up to its grace (plus a punctuation tick) to every payment's latency, on top of the exactly-once commit intervals. The grace and the commit interval are set together: the buffer must outwait the commit that makes an upstream record visible.
- A scorer started on a world partway through sees every account as new (gap G1). The live demo therefore replays from day 1, and decisions on early days hold more than a warm scorer would.
- The late-event metric is the live signal that the grace is too short for the load. M7's monitor can alert on it.
