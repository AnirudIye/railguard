# ADR-010: Two-hop topology for creditor features, and putting each hop back in event-time order

Status: accepted, 2 Dec 2026 (M4). ADR-018 (22 Dec 2026) changed how long a payment waits: most payments leave a hop as soon as the fan-out has passed them, and the grace now only covers a task that has nothing to send. INFLOW records now go straight from the fan-out to hop 2, and with a grace of 0 the features are no longer exact, even on one partition. The latencies here are from before that change, and so are the defaults of a 10 ms commit and tick. ADR-018 meets the latency target that this one reports as missed.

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

| Commit interval | Reorder grace | Pace | Payments with a feature off | Hold decisions changed |
| --- | --- | --- | --- | --- |
| 100 ms | none | 200/s | 15–25% | 0.04% |
| 100 ms | none | 1,000/s | 46–47% | 0.33% |
| 100 ms | none (after the order fix below) | 1,000/s | 29.1% | 0.29% |
| 100 ms | 100 ms | 200/s | 0.04% | 2 payments |
| 100 ms | 100 ms | 1,000/s | 1.41% | 3 payments |
| 100 ms | 300 ms | 1,000/s | 0 | 0 |
| 10 ms | 50 ms | 1,000/s | 0.23% | 14 payments |
| **10 ms** | **100 ms** (the defaults) | **1,000/s** | **0.02%** (10 of 50,000) | **0** |

| Commit interval | Reorder grace | p50 | p95 | p99 | max |
| --- | --- | --- | --- | --- | --- |
| 100 ms | none | 216 ms | 321 ms | 594 ms | 791 ms |
| 100 ms | 100 ms | 469 ms | 573 ms | 696 ms | 882 ms |
| 100 ms | 300 ms | 726 ms | 849 ms | 1,119 ms | 1,327 ms |
| 20 ms | 100 ms | 266 ms | 577 ms | 1,251 ms | 1,471 ms |
| 10 ms | 50 ms | 143 ms | 570 ms | 1,179 ms | 1,386 ms |
| **10 ms** | **100 ms** (the defaults) | **245 ms** | **686 ms** | **1,317 ms** | **1,503 ms** |

**The defaults are a 10 ms commit interval and a 100 ms grace (M4); M7's sweeps below kept them.** Two measured settings stay under the 0.1% target at §9.7's 1,000 payments a second: a 300 ms grace at a 100 ms commit, and a 100 ms grace at a 10 ms commit. The second has a third of the first's p50 (245 against 726 ms) and a lower p95. Its p99 was higher in this run (1,317 against 1,119 ms), but each latency row is one run, and p99 at one setting varies widely between runs: the defaults measured 795 ms and 1,371 ms in two earlier runs. The §9.7 latency target (p99 at most 100 ms) is missed with or without the buffer: three exactly-once sub-topologies, plus the decisions commit the reader waits for, cost about 600 ms at p99 with no buffer at all.

Throughput falls a little. `make demo-m4` replayed 127,483 payments at max speed, and the scorer decided 3,445 a second end to end, against 4,112 at a 100 ms commit with no buffer. M7's 10-minute load test settled it: `steady-1000` was sustained with 0 lost at commit 2901c1e (PROGRESS Open 10), although not within 100 ms.

**An order fix found while measuring.** Accounts' first-seen times took whichever record arrived first, and their last-payment times the latest arrival. One reordering of an account's first records then put its age off for every later payment, without counting as late (25.9% of payments at one setting, with only 116 late events). First seen is now a minimum, and the last times maxima, so they don't depend on arrival order.

**A drain fix found while re-running the earlier demos.** Each drain looked for the earliest waiting record from the store's first key. RocksDB keeps a tombstone for every released record until compaction, so every 10 ms tick walked all of them. An idle scorer whose state had seen a few hundred thousand payments used 2.4 cores, and `make demo-m2` and `make e2e` lost payments to their collectors' timeouts. A drain now seeks from the earliest key still waiting, and an idle scorer uses under a tenth of a core. Both tables were measured after this fix, except the rows without a buffer, which never drain.

## M7 latency sweeps (9 and 10 Dec 2026)

M7 plan D9 asks for the lowest end-to-end p99 whose 6-partition mismatch stays under 0.1%, with exactly-once unchanged, over the reorder grace, the commit interval and the main consumer's `fetch.max.wait.ms` (Kafka's default, 500 ms, is now an explicit setting). Three runs of the sweep script measured it. The first held the commit interval at 10 ms. The second measured commit intervals below 10 ms and a 75 ms grace, and reran A. The third repeated A and G, because G had won on one run.

Synthetic data, measured on one laptop:

- **Hardware:** Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB), plugged in. macOS recorded no thermal or performance limit before or after any run.
- **Runs:** `scripts/latency-sweep.py`, each from a clean tree:
  - commit d2faa87 (9 Dec, settings A to F): `bench/results/2026-12-09-d2faa87-latency-sweep.json`;
  - commit d0e6dcb (10 Dec, `--settings A,G,H,I,J`): `bench/results/2026-12-10-d0e6dcb-latency-sweep.json`;
  - commit f2f6ace (10 Dec, `--settings A,G`): `bench/results/2026-12-10-f2f6ace-latency-sweep.json`.
- **Steps for each setting:**
  1. Empty Kafka and the scorer's state (`make kafka-reset up`).
  2. Measure the mismatch with `measure-m4.py partitions` on the 50,000-payment slice from sim-day 15 above, sent at 1,000 payments a second. The d0e6dcb and f2f6ace runs recorded the slice's send rate: 1,000 a second for every setting (50,000 payments in 49.999 s). The d2faa87 run didn't record it.
  3. Run rg-load's `sweep` profile: 1,000 payments a second for 180 s (180,000 payments) from sim-day 18 of a dev world with seed 20270105.
- **Setup:** 6 partitions and 3 stream threads. The inventory was empty, so every decision was rules only. All three sweeps (d2faa87, d0e6dcb and f2f6ace) ran before the scorer's memory change (9ef23d9): no RocksDB config setter, a 1,536 MiB limit and `MaxRAMPercentage=75`. The mismatch was re-measured at HEAD with the memory change (below).
- **Latency:** host-clock receipt minus `rg-sent-at`, exact nearest-rank, `sweep` profile.
- **Repeats:** one run per setting, except A (three runs) and G (two).

| Setting | Commit of the run | Grace | Commit interval | Fetch wait | Payments with a feature off | p50 | p95 | p99 | p99.9 | max |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **A (the defaults)** | **d2faa87** | **100 ms** | **10 ms** | **500 ms** | **0.012% (6)** | **242 ms** | **260 ms** | **279 ms** | **399 ms** | **514 ms** |
| **A (the defaults)** | **d0e6dcb** | **100 ms** | **10 ms** | **500 ms** | **0.040% (20)** | **241 ms** | **257 ms** | **265 ms** | **307 ms** | **477 ms** |
| **A (the defaults)** | **f2f6ace** | **100 ms** | **10 ms** | **500 ms** | **0.008% (4)** | **242 ms** | **259 ms** | **268 ms** | **285 ms** | **326 ms** |
| B | d2faa87 | 50 ms | 10 ms | 500 ms | 0.128% (64) | 141 ms | 159 ms | 170 ms | 543 ms | 717 ms |
| C | d2faa87 | 30 ms | 10 ms | 500 ms | 0.326% (163) | 103 ms | 120 ms | 132 ms | 495 ms | 677 ms |
| D | d2faa87 | 20 ms | 10 ms | 500 ms | 0.404% (202) | 80 ms | 97 ms | 108 ms | 473 ms | 647 ms |
| E (no wait) | d2faa87 | 0 | 10 ms | 500 ms | 12.2% (6,116) | 38 ms | 51 ms | 56 ms | 429 ms | 621 ms |
| F | d2faa87 | 100 ms | 10 ms | 50 ms | 0.002% (1) | 242 ms | 258 ms | 268 ms | 643 ms | 816 ms |
| G | d0e6dcb | 50 ms | 5 ms | 500 ms | 0.032% (16) | 133 ms | 146 ms | 156 ms | 532 ms | 712 ms |
| G | f2f6ace | 50 ms | 5 ms | 500 ms | 0.198% (99) | 133 ms | 148 ms | 157 ms | 544 ms | 724 ms |
| H | d0e6dcb | 30 ms | 5 ms | 500 ms | 0.274% (137) | 94 ms | 109 ms | 122 ms | 500 ms | 670 ms |
| I | d0e6dcb | 50 ms | 2 ms | 500 ms | 0.300% (150) | 129 ms | 140 ms | 152 ms | 533 ms | 713 ms |
| J | d0e6dcb | 75 ms | 10 ms | 500 ms | 0.032% (16) | 191 ms | 209 ms | 221 ms | 594 ms | 767 ms |

Every row had 0 lost, 0 duplicate and 0 DLQ records, and every load run achieved 1,000 payments a second, so none was driver-limited. In-service p99 (the `decide` stage) was 0.009 to 0.011 ms in every row. At grace 0 the hops skip the reorder buffer entirely, so E is the floor without it: two hops, three exactly-once sub-topologies and the decision commit. At a 10 ms commit, each millisecond of grace added about 2 ms to p50, one for each hop (d2faa87 and d0e6dcb).

What was measured, exactly: graces of 0, 20, 30, 50, 75 and 100 ms at a 10 ms commit; a 5 ms commit at graces of 30 and 50 ms; a 2 ms commit at a 50 ms grace; and a 50 ms fetch wait only at a 100 ms grace and a 10 ms commit. Every other row used a 500 ms fetch wait.

**The defaults stay at A: a 100 ms grace, a 10 ms commit interval and a 500 ms fetch wait.**

- **Re-measured after the memory change.** At commit 7f7a97e (scorer code as at 2901c1e, shipped defaults A, 2 GiB limit, RocksDB bounded to a 512 MiB cache and 256 MiB write budget), after `make kafka-reset` and `make up`, `measure-m4.py partitions` on the same 50,000-payment slice left 11 of 50,000 payments with a feature off (0.022%, under the 0.1% limit), sent at 1,000 payments a second (50.0 s, achieved 999.99). The three features were `cdt_in_count_1h` (11), `cdt_in_count_24h` (11) and `cdt_distinct_senders_24h` (9). Synthetic data, measured on one Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, plugged in.

- **G doesn't hold the limit.** In its first run (d0e6dcb), G (a 50 ms grace with a 5 ms commit) left 16 of 50,000 payments with a feature off (0.032%). Its repeat (f2f6ace) left 99 (0.198%), over the 0.1% limit. Its latency barely moved between the two runs: p99 156 and 157 ms, p99.9 532 and 544 ms, max 712 and 724 ms. G was the default for one commit (f2f6ace) and was set back to A when its repeat failed.
- **The mismatch moves far more between runs than the latency does.** Over A's three runs, p99 ranged from 265 to 279 ms (14 ms), p99.9 from 285 to 399 ms and max from 326 to 514 ms, while the payments with a feature off ranged from 4 to 20. G's count went from 16 to 99. One run under the limit therefore doesn't show that a setting stays under it.
- **Under the limit in every run it had:** A (three runs, at most 20 payments off, p99 265 to 279 ms), F (one run, d2faa87, p99 268 ms) and J (one run, d0e6dcb, p99 221 ms). B, C, D, E, H and I were over the limit, and G was over it in one of its two runs.
- **Why not J:** J's p99 was 44 ms below A's lowest, outside A's 14 ms drift, but J ran once, and its 16 payments off match what G showed before its repeat gave 99. Its p99.9 (594 ms) and max (767 ms) were also worse than any run of A. J isn't the default without a repeat that stays under the limit.
- **A against F:** F's p99 (268 ms, d2faa87) is inside A's own range (265 to 279 ms). Its p99.9 (643 ms) and max (816 ms) were worse than any run of A, so F wouldn't have replaced A. A 50 ms fetch wait at any other grace or commit wasn't measured.
- Each results file's `chosen` field applies the rule within that file alone: F at d2faa87, G at d0e6dcb, A at f2f6ace.

**§9.7's latency target was still missed, and ADR-018 has met it since.** With the defaults, p99 was 265 to 279 ms over A's three runs in the `sweep` profile (d2faa87, d0e6dcb, f2f6ace), against a target of 100 ms. No measured setting reaches 100 ms while keeping the mismatch under 0.1%. Only E, with no grace at all, came under 100 ms (56 ms with 12.2% of payments off, d2faa87). The closest of the rest was D, at 108 ms with 0.404% off (d2faa87). These weren't measured:
- graces between 50 and 100 ms other than 75;
- graces under 50 ms at commit intervals other than 5 and 10 ms;
- a 5 ms commit at graces other than 30 and 50 ms;
- a 2 ms commit at any other grace, and commit intervals below 2 ms or between 5 and 10 ms;
- a 50 ms fetch wait anywhere but A's grace and commit;
- repeat runs of anything but A and G, J included;
- model-mode decisions;
- the 10-minute `steady-1000` profile.

The target stays as written (M7 plan D9, PROGRESS Open 9).

These p99s are far lower than M4's for the same settings as A (795 to 1,371 ms). M4's runs differed in world, length and model, and these sweeps didn't isolate the cause.

## Scorer memory (10 Dec 2026)

Synthetic data, measured on one Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB). The scorer's 2 GiB limit departs from spec §12.1, which sets "scorer 1.5 GB"; Anirud approved the deviation on 10 Dec 2026.

**The OOM at 9555248.** `make load` ran steady-500, and the scorer container was OOM-killed (exit 137) 222 s into run 3, about 24 minutes and 700,000 payments after it started. The container limit was 1,536 MiB. The JVM was not the cause: heap used about 100 MiB, non-heap about 135 MiB, direct buffers about 1 MiB. The scorer had 72 RocksDB instances (12 stores times 6 partitions) and no RocksDB config setter, so each took Kafka Streams' defaults. Their block-cache capacities summed to 3,600 MiB (50 MiB each), memtables grew from 312 MiB to about 600 MiB, and block-cache usage rose in a line from 0 to 277 MiB over 20 minutes with nothing below 3.6 GiB to stop it. The runner also kept going and ran six more runs against the dead scorer (run 3 itself started with a live one), which M7 now prevents at 27c2201 (`rg-load run` checks `/actuator/health` before each run and the scorer's `process_start_time_seconds` before and after it).

**Attempt 1 (9ef23d9, measured at 27c2201, which includes it).** All stores shared one 256 MiB block cache and a 64 MiB write buffer manager, and the heap cap fell to 40% of the limit. At steady-1000 the container grew from 784 MiB at 94 s to 1,321 MiB at 664 s, and decisions fell to about 800 a second from minute 6 (p99 112,246 ms). Throughput collapsed because 64 MiB shared by 72 stores forced flushes of about 1 MiB, so level-0 files piled up (55 of the 72 stores had a compaction pending) and reads slowed. The memory growth was glibc malloc arenas holding freed RocksDB memory: after the run about 921 MiB of anonymous memory sat in 121 regions of 1 to 64 MiB across 63 threads.

**Attempt 2 (796af88).** The cache is 512 MiB with a 256 MiB write buffer manager inside it, `MaxRAMPercentage` is 25, `MALLOC_ARENA_MAX` is 2, and the scorer's limit is 2 GiB. In a 10-minute steady-1000 soak, container anonymous memory peaked at 995 MiB, block-cache usage reached 511.9 MiB, decisions ran at 996 to 1,002 a second, consumer lag stayed at 4 records or fewer, and no payment was lost or duplicated (p50 244 ms, p99 566 ms). A 30-minute soak at the same commit, three steady-1000 runs, 1.8 million payments, 0 lost and 0 duplicates, showed anonymous memory plateau at 985 to 1,006 MiB from about minute 15 (peak 1,008 MiB). The latency tail was worse and varied: end-to-end p99 was 491, 2,172 and 620 ms across the three runs, and consumer lag reached 783 records in run 2. Stage p99s stayed small, and compactions pending across the stores ranged from 0 to 18 in the soak's samples. Prometheus readings over the soak's 30 minutes at 796af88 show the reorder drain slowing: `kafka_stream_thread_punctuate_latency_max` peaked at 516 ms and `kafka_stream_thread_punctuate_ratio` at 0.5. The old settings (9555248's defaults) were read over the d0e6dcb and f2f6ace sweep windows at 1,000 a second, 06:20 to 06:48 UTC on 10 Dec, on the dev world: punctuate latency maximum 12 to 34 ms, ratio at or under 0.23, and those runs' p99 was 265 and 268 ms (180 s each).

What this shows is only that p99 at 1,000 a second on the full world at 796af88 is higher than the sweeps' 1,000 a second runs on the dev world, and that the reorder drain's latency grew during the soak runs. It does not show why. No old-configuration steady-1000 run exists on the full world, the sweeps used a different world and a 180 s length, and soak3's three runs of the same settings spread from 491 to 2,172 ms at p99. Two untested suspects: tombstone build-up in the reorder stores, and the reorder stores' range scans crossing more level-0 files under the shared write budget. An untested follow-up would be to keep the reorder stores in memory with changelogs.

**A larger budget did not help (796af88 with a 768 MiB cache and a 512 MiB write buffer manager, not committed).** One 10-minute steady-1000 run gave anonymous memory peaking at 1,193 MiB, punctuate latency up to 129 ms, a punctuate ratio up to 0.7 and p99 of 822 ms, with 0 lost and 0 duplicates. The larger write buffer budget did not stop the drain's latency from growing, so the settings stay at 512 MiB and 256 MiB. This is one run, and run-to-run p99 spread is wide.

**Reorder stores in memory did not help (e3bd24e, an experiment, not merged).** hop1-reorder and hop2-reorder became Kafka Streams in-memory stores with their changelogs kept; the other ten stores stayed in RocksDB under the 512 MiB and 256 MiB budget. `make java-test` passed (202 tests), `make e2e-kill` lost and duplicated nothing (56,884 payments, DLQ empty, a 43.8 s outage against 43.3 s at 8eb2a69), and the 50,000-payment slice left 35 payments off on battery and 22 on AC (0.07% and 0.044%, under the 0.1% limit, above 7f7a97e's 11). A 30-minute soak on fresh state with v7 as champion, three steady-1000 runs on AC under `caffeinate -i`, gave p50 246, 253 and 248 ms and p99 946, 7,414 and 468 ms (soak3 at 796af88: p50 244, 270 and 248 ms; p99 491, 2,172 and 620 ms), with 0 lost and 0 duplicates in 1.8 million payments and consumer lag up to 59, 1,738 and 962 records. Punctuation, as the maximum over stream threads from Prometheus at 5 s steps, leaving out each run's first 120 s, where the previous run's maximum still shows: `punctuate_latency_max` peaked at 114, 1,003 and 39 ms and `punctuate_ratio` at 0.75, 0.93 and 0.45 (796af88: 42, 516 and 49 ms, ratios 0.55, 0.61 and 0.56; 2901c1e: 614, 52 and 1,214 ms, ratios 0.89, 0.61 and 0.97). Container anonymous memory peaked at 1,009 MiB and sat at 934 to 1,009 MiB from minute 15 (soak3: 1,008 MiB and 985 to 1,008 MiB); heap stayed under 159 MiB, and the longest GC pause was 17 ms. The reorder stores' RocksDB, tombstones included, is therefore not what makes the drain slow down.

The drain calls each released record's hop logic inside the punctuation, so the punctuation's time includes hop 1's feature work, whose stage p99 was 2.4 to 4.6 ms in this soak (hop 2: 0.24 to 0.30 ms) and 2.3 to 7.0 ms in the earlier ones. In the first run of both fresh-state soaks the drain stayed fast until the shared block cache neared full and peaked after it filled: here the ratio was about 0.1 until the cache passed 430 MiB at about 330 s into the run, reached 0.38 by 420 s, when the cache held 501 MiB, and peaked at 0.75 at 595 s, with the punctuation maximum at 114 ms at 590 s; in soak3 the cache filled at about 360 to 390 s and the run peaked at 42 ms and 0.55 at 420 to 430 s. The cache also holds the write buffer manager's reservation for memtables, 213 to 223 MiB in every sample after the first minute. The 2901c1e runs followed 30 minutes of steady-500 on the same scorer, so their cache was likely full from the start, and they peaked early, at 120 to 255 s. This is a correlation across six runs, not a cause: the next suspect is hop 1's RocksDB reads once the shared cache is full, which the RocksDB statistics metrics (block-cache hit ratios, recorded at the DEBUG metrics level) could confirm or rule out.

**The block cache isn't the cause either (4820864, a diagnostic run, not merged).** Kafka Streams recorded its metrics at DEBUG, which adds RocksDB statistics and the latency of every store call; Spring had to drop the `number-open-files` meter, because Kafka Streams 4.4 reports it as a counter of -1, which fails every Prometheus scrape. The soak followed the same procedure (fresh state, v7, AC, `caffeinate -i`, three steady-1000 runs): p50 249, 253 and 249 ms, p99 552, 1,934 and 402 ms, 0 lost and 0 duplicates in 1.8 million payments, consumer lag up to 8, 422 and 193 records, punctuation maximum 70, 270 and 34 ms at ratios up to 0.55, 0.82 and 0.39, and anonymous memory up to 1,043 MiB. DEBUG recording costs CPU and memory, so these numbers aren't a baseline. Once the cache was full, the hop 1 stores read most still found nearly every block in it (data-block hit ratios 0.98 to 0.99 for hop1-events, 0.94 to 0.98 for hop1-counterparties and 0.79 to 0.95 for hop1-roles; index and filter blocks 0.95 to 1.0), and store calls averaged microseconds: 3 to 6 µs for a get, 2 to 9 µs for a put, 1 to 5 µs for a range. Summed over hop 1's stores, rate times average latency came to 0.06 to 0.15 s of timed store calls per second in all three runs, while hop 1's `handle()` took 0.08 to 0.83 s per second, so its time outside timed store calls went from 10 µs a call at the start of run 1 to peaks of 245, 368 and 160 µs a call in the three runs; hop 2's stayed at 31 to 54 µs. The stream threads' summed punctuation ratio followed hop 1's `handle()` time (0.19 to 0.86 against 0.08 to 0.64 in run 1). In run 1, hop 1's median call stayed at 0.03 to 0.09 ms while the share over 1 ms rose from about 0.1% to 6 to 7% between 330 and 420 s. The producer didn't wait (no buffer-pool or metadata waits, steady flush and commit times), GC took under 8 ms a second (longest pause 15 ms), the scorer's cgroup had recorded 2 ms of memory stall, 0.2 s of IO stall and CPU pressure under 1% by the start of run 2, and the scorer logged a few lines a minute. The timed store calls leave out one cost: Kafka Streams times a range from when `MeteredKeyValueStore` wraps the iterator, after the inner store's `range()` has already seeked, so neither the range latency nor the iterator duration includes the seek. The profile below found the time there.

**The time goes to seeks over deleted keys in hop1-events (profiled at b8699db, whose scorer code is m7-load's 4a272e6, 11 Dec 2026).** One steady-1000 run on fresh state with v7 as champion (p50 245 ms, p99 399 ms, consumer lag up to 3 records) ran under a Java Flight Recorder recording: Java stacks every 5 ms, native stacks every 20 ms, and parks and monitor waits of 1 ms or more. A compose override under `bench/tmp` started it; nothing was committed. hop 1 slowed in stretches as before: the share of its calls over 1 ms rose from about 0.1% to 6 to 8% at 300 to 440 s and again from 515 s. In those stretches the stream threads' samples inside RocksDB under hop 1 rose 4.4 times (2.12 a second against 0.48), and nearly all of the rise was one call: `RocksIterator.seek` in `WindowedRole.between` (`WindowedRole.java:197`), for the 1-hour window (`WindowedRole.java:129`) of `roles.advance(creditor, Role.OUT, t)` (`CreditorFeatureProcessor.java:124`), at 1.67 samples a second against 0.13. No other store call changed, and parks and monitor waits were the same in slow and fast stretches, almost all of them in the exactly-once commit. The key layout explains the call site. hop1-events keys run account, role (OUT 0, IN 1), time, so a creditor's OUT events sit just before its IN events, and the oldest of a busy creditor's IN keys are deletions left by the 24-hour eviction. When the creditor has paid nothing out in the last hour, the seek finds no live OUT key and steps over those deletions until it reaches a live key, because Kafka Streams 4.4 sets no iterator upper bound; RocksDB keeps deletions until compaction drops them, which fits a drain that slows in stretches and recovers. The 24-hour seek stops at any outgoing payment from the past day, and hop 2, keyed by debtor, puts the busy role (OUT) first, so its empty-window seeks run into the next account's keys instead. The number of deleted keys each seek crossed wasn't measured; the call site was.

**The fix removes the tail (2525c17).** `WindowedRole.advance` now skips a window's range when the window holds no events (`count1h` or `count24h` is 0). Every stored event in a window is counted, so an empty window has nothing to evict and no feature changes. A new test, `anEmptyWindowIsNotScanned`, failed before the change with two range calls; after it `make java-test` passed (203 tests, the online-reference parity tests included), and the 50,000-payment slice left 22 payments off at 1,000 a second (0.044%, creditor counts only, as before). A 30-minute soak on fresh state with v7 as champion, three steady-1000 runs on AC under `caffeinate -i`, gave p50 241, 243 and 244 ms, p99 278, 324 and 344 ms, p99.9 568, 862 and 754 ms and a maximum of 1,445 ms, with 0 lost and 0 duplicates in 1.8 million payments and consumer lag up to 6, 11 and 3 records. Against soak3 at 796af88 (p99 491, 2,172 and 620 ms) and 2901c1e's logged runs (4,240, 590 and 11,646 ms), the tail and most of the spread between runs are gone. hop 1's stage p99 fell to 0.19 to 0.25 ms from 2.3 to 7.0 ms, its share of calls over 1 ms stayed at or under 0.17%, the punctuation ratio stayed at or under 0.17 and the punctuation maximum at or under 78 ms. Container anonymous memory peaked at 990 MiB (974 to 990 MiB from minute 15). `make load` at 97cb5df, which includes the fix, logged `steady-1000` p99s of 314, 341 and 353 ms and `steady-500` p99s of 260, 261 and 265 ms, with 0 lost and 0 duplicates in all nine runs (`bench/README.md`).

Memory is now bounded, but §9.7's end-to-end p99 target of 100 ms was still missed until ADR-018. Until 2525c17 the tail at 1,000 a second on the full world was far above the sweeps'; the hop 1 seek above caused it, and after the fix p99 sits 35 to 100 ms above a p50 of about 243 ms, which the two 100 ms graces set. These are laptop numbers on synthetic data and are not extrapolated.

## Alternatives considered

- **A GlobalKTable of creditor state that hop 1 updates** (spec §16.1's fallback). Every task reads the same creditor state, but updates still land in an order no task controls, so the busy-creditor reordering stays. It also replicates all creditor state to every instance.
- **One partition.** Exact by construction, but it gives up the parallelism that §9.7's 1,000 payments a second over 6 partitions assumes.
- **Accepting the mismatch** (option 1). The hold decisions barely moved, but the features the model sees online would differ from the ones it was trained on far more than §8.3 allows.

## Consequences

- Until ADR-018, each hop added up to its grace (plus a punctuation tick) to every payment's latency, on top of the exactly-once commit intervals. The grace and the commit interval are set together: the buffer must outwait the commit that makes an upstream record visible.
- A scorer started on a world partway through sees every account as new (gap G1). The live demo therefore replays from day 1, and decisions on early days hold more than a warm scorer would.
- The late-event metric is the live signal that the grace is too short for the load. M7's monitor can alert on it.
