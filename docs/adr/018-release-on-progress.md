# ADR-018: Payments leave a hop when every task before it has passed them

Status: accepted on the `open-items` branch, 22 Dec 2026. It adds two kinds of record to the hop topics and changes four defaults, so it needs Anirud's yes before the merge.

## Problem

Each hop keeps every record for a 100 ms grace, in case another task is still sending an earlier one (ADR-010). Two hops make 200 ms, and `steady-1000` at 97cb5df gave p99s of 314, 341 and 353 ms against the 100 ms of spec §9.7. A shorter grace isn't the answer: ADR-010's sweeps found more than 0.1% of payments with a wrong feature at 50 ms and below.

The grace is a guess at how far behind the slowest task before the hop can be. The hop can't see how far that task has got, so every payment waits for the worst case. When payments queue up, the guess is also wrong: tasks fall further behind than 100 ms, and later payments go through first.

## Decision

The fan-out, which reads each inbound partition and feeds both hops, now tells them how far it has got and what to expect.

- On each reorder tick, a fan-out task sends every partition of both hops a PROGRESS record with an event time T: whatever this task sends from now on is at or after T. Payments in an inbound partition are in event-time order, so T is the time of the task's last payment. It sends one only when T has changed.
- A hop releases a record when all the fan-out tasks have reported a later time than the record's.
- Payments reach hop 2 through hop 1, and the fan-out's reports don't say where they are on the way. So the fan-out also sends hop 2 an EXPECTED record for each payment it gives hop 1. The record keeps the payment's place at hop 2, and nothing later leaves before the payment itself has come. INFLOW records don't need hop 1, so they now go straight from the fan-out to hop 2.
- When a task has nothing to send, the 100 ms grace decides, as before. It counts only once the scorer has read everything that was waiting in its topics when the record arrived (see the next section).
- A hop releases at most 1,000 records a tick. After a long queue everything can be free to leave at once, and Kafka cancels a transaction that takes more than 10 seconds.

Exactly-once makes the reports safe. A task sends its records and its reports through one producer, and a `read_committed` consumer reads them in the order they were sent, without the ones from an aborted transaction. A report can't overtake a record it covers. An EXPECTED record can't come after its payment either, because the fan-out writes it in the same transaction as the payment, and hop 1 sees the payment only when that has committed.

The reports aren't stored, so after a restart every task has to report again. The EXPECTED records are, in the hop's state store with everything else that waits there, so a restart or a move doesn't lose them.

The reorder tick and the commit interval both drop from 10 ms to 5 ms. A payment now waits for a few ticks and commits instead of the grace, so those two set the latency.

## A late task isn't a quiet one

A silent task may have nothing to send. It may also be starting, moving to another scorer or working through a queue, and the grace alone can't tell which. So while a payment waits, the scorer asks the broker how far its own consumer group has read the inbound and hop topics, and asks again 20 ms after each answer (`Backlog`). The answer has to come from the broker, because the late task may belong to another scorer. An idle scorer doesn't ask.

The table counts the payments with a wrong feature (synthetic data; the dev world's 50,000-payment slice, or its first 30,000).

| Test | `main` (0aafc92) | Reports only (57e9341) | Now (723b221) |
| --- | --- | --- | --- |
| 1,000 a second, with a clean restart partway | not run | 694 | 0 |
| 1,000 a second, with a kill partway | not run | 16,606 | 0 |
| All 50,000 at once | 33,297 | 32,360 | 0 |
| 30,000 at once, stopped as soon as they were read, started again: payments decided after the start | 2,554 to 3,875 (4 runs) | 1,769 to 4,759 (4 runs) | 0 (10 runs) |

Most of the demos replay at full speed, including every day of the full drift demo, so they must have had wrong features on `main` too. Nobody measured how many. At a steady 1,000 a second without a restart, 4 to 22 of the 50,000 were wrong there (ADR-010).

- Once a record is the next one in the order, it waits 60 seconds at most, because a task can be down for good. That has to outlast the move of a killed scorer's tasks, which the next section shortens.
- Hop 2 gives up an expected payment after 10 minutes. After a long queue, a payment can take much longer than 60 seconds with nothing wrong, first at hop 1 and then unread in hop 2's topic. With a million payments queued and one partition quiet, hop 2 waited up to 132 seconds for one, and a first version that gave up after 120 let 32 places go too early (one run). On this laptop the wait should reach 10 minutes at about 5 million queued payments, which is an estimate from smaller queues.
- A payment dated far ahead is never the next one in the order while others arrive, so on `main` it got no decision until they stopped. Each hop now looks through everything it holds once a minute, and releases what has waited 10 minutes if nothing from before it is still unread. Without that condition, a queue so long that ordinary payments wait 10 minutes would leave out of order. Both limits start again when the hop's task does.
- Each task sends one record to every partition of the next hop when it starts. A crash can leave a partition ending in records from an aborted transaction, and a task commits past those only after it reads something newer. Until then the partition looks unread, and a payment on a quiet system would wait out the 60 seconds.

A queue of 600,000 payments is about what one step of the drift demo's warm-up sends. With every partition busy, they were all decided after 101 s. With one partition quiet, hop 1 lets nothing go until the queue has been read or the 60 seconds are up, and the last decision came after 115 s. Nothing was released out of order in either run (one run each just before 38e62e2 was committed, with 3 CPUs and a 512 MB heap; a second run with one partition quiet, at 38e62e2, took 115 s too). Before the limit of 1,000 a tick, the second case never finished: Kafka cancelled the transaction, and the scorer tried the same release again.

## Moving tasks between scorers

When a scorer joins or leaves, Kafka Streams moves tasks between scorers in a series of rebalances, and it commits nothing on any of them until each rebalance ends. Under exactly-once, the next hop can't see uncommitted records. So every decision waits, whatever the release rule is. Two of Kafka's defaults made those waits long, and `ScorerStreams` now sets both.

- `heartbeat.interval.ms` is 300 ms instead of 3 seconds. The other threads join a rebalance at their next heartbeat, and the rolling updates in the test below took 7 to 12 rebalances.
- `session.timeout.ms` is 10 seconds instead of 45. A rebalance waits for a killed scorer until its session ends. The value matches the producers' transaction timeout. With 45 seconds, the broker timed out the healthy scorer's transactions during the wait, and all three of its threads had to give up their tasks and load them again.

The test ran two scorers in plain containers and sent the 50,000 payments at 800 a second (synthetic data, one run each, the first two columns on battery). In the rolling update, both scorers were replaced one after the other. In the kill, one was stopped with SIGKILL and started again at once.

| | Reports only (57e9341) | Asking the broker too (c94186f) | Now (723b221) |
| --- | --- | --- | --- |
| Rolling update: payments with a wrong feature | 10,913 | 0 | 0 |
| Rolling update: wait for a decision, p99 and longest | 18.7 s, 21.4 s | 15.8 s, 19.4 s | 3.2 s, 3.7 s |
| Rolling update: longest time without any decision | 2.9 s | 6.4 s | 1.9 s |
| Kill: payments with a wrong feature | 33,310 | 0 | 0 |
| Kill: wait for a decision, p99 and longest | 51.7 s, 54.5 s | 51.0 s, 52.4 s | 11.9 s, 12.8 s |
| Kill: longest time without any decision | 45.7 s | 48.6 s | 10.8 s |

The longest time without any decision is what `make k8s-demo` reports. In the first column it looks short because a few decisions got through between rebalances, some with wrong features. Most payments waited about as long as they do in the second column.

A scorer that stalls for 10 seconds, for example on an overloaded laptop, now loses its tasks and has to take them back. That costs a pause, but exactly-once still holds, so no decision is lost or repeated.

## Result

Two sweeps sent 1,000 payments a second for 3 minutes with each setting, the second time in reverse order. They ran on synthetic data on one Apple M5 Pro laptop (15 cores, 24 GB; Colima with 8 CPUs and 10 GiB), plugged in and with no other busy program (`bench/results/2026-12-22-5d4715a-latency-sweep.json` and `2026-12-22-5276c11-latency-sweep.json`).

| Commit and tick | p50 | p99 | Longest |
| --- | --- | --- | --- |
| 10 ms and 10 ms, the old defaults | 61 and 62 ms | 88 and 88 ms | 151 and 140 ms |
| 10 ms and 5 ms | 57 and 57 ms | 82 and 82 ms | 148 and 145 ms |
| 5 ms and 5 ms, the new defaults | 46 and 46 ms | 72 and 74 ms | 173 and 171 ms |

`make load` then ran on the full world with a promoted features.v1 model deciding (57d83b2). Three 10-minute runs at 1,000 payments a second gave p99s of 72, 75 and 77 ms, so spec §9.7's target of 100 ms is met. At 500 a second they were 106, 107 and 111 ms, and the step test's first two minutes, at 250 a second, gave 135, 145 and 147 ms. The step test has a knee for the first time: p99 stayed within 250 ms up to 3,250 a second in two runs, and up to 3,000 in the third (295fb0c). The scorer still kept up there, and no payment waited longer than 0.71 s. The two-minute steps vary more than the long runs, with p99s of 72 to 113 ms at 1,000 a second. Nothing was lost or repeated in 11,733,216 payments.

With the old release rule and the old defaults, the sweeps gave p99s of 265 to 279 ms (ADR-010), although those runs decided by rules only and these had a model deciding. In a 60-second run on the same evening and the same stack, `main` (0aafc92) gave 259 ms.

Up to about 2,000 a second, latency falls as the rate rises, because every partition has something new to report more often. When a partition is quiet, a payment waits out one grace. Before, it waited out one at each hop.

Each run also compares the same 50,000 payments, sent over six partitions, with the Python reference. None of these six comparisons found a wrong feature. Three with the old rule found 4, 6 and 20 payments with one (ADR-010).

Two tests use graces of ten minutes and an hour, so that only reports can release a payment: every feature is still exact, on one partition and on three.

The reports and the EXPECTED records have a cost. While 60,000 payments went through in a minute, the scorer used 68 CPU seconds instead of 53, and Kafka used 57 instead of 48. The hop topics took in 895,582 records and transaction markers instead of 330,726 (723b221 with its defaults against 0aafc92, one run each). A queue also clears more slowly: 600,000 payments with every partition busy took 101 s, against 83 s for the version without EXPECTED records (c94186f), in one run each.

## Alternatives

- A shorter grace trades exact features for latency, and ADR-010 measured the price.
- A longer grace also covers a restart: at 60 seconds, the kill left no wrong feature. But every payment behind a quiet partition would then wait that long.
- Kafka Streams' own `max.task.idle.ms` waits for every input partition and takes the earliest record. It would need a topic for each task that writes to a hop, 12 instead of 2, and it would still have to wait out a task with nothing to send.
- Hop 1 could tell hop 2 how far it has got, as the first version of this change did. But a restart can leave payments at hop 1 while hop 2 holds later ones, and hop 1 can't say so before it has read them. In the test that stops 30,000 payments partway, that version still got up to 863 wrong (11 runs, one of them with none).
- A hop could release records as soon as a report arrives, not on the next tick. That saves about half a tick a hop and adds a second place that releases records.
- A task could treat a partition with nothing to read as up to date. It can't tell an idle partition from one whose fetch is late, so it would release payments too early when the broker is slow. The broker can tell, which is why `Backlog` asks there.

## Limits

- Inbound partitions have to be in event-time order, as the replayer writes them. With several producers, a payment can arrive after a later one, and the grace would no longer give it 100 ms to catch up. The fan-out would have to hold its reports back by how late a payment can be.
- At low rates some partition is usually quiet, and the grace decides more often.
- A busy laptop can hold everything up. In the first sweep of the day, an Android emulator and Spotlight's indexing shared the laptop with the last two settings (`2026-12-22-e964ec3-latency-sweep.json`). With the new defaults the scorer fell behind for about 50 seconds, and the p99 was 15.2 s. It then caught up, with nothing lost and no wrong feature. The old defaults ran before the emulator started, so that sweep doesn't show which setting copes better.
- With two scorers, as the Helm chart runs, killing one still stops the other for 10 to 13 seconds. A second copy of each task's state (`num.standby.replicas`) would save the time to load it, but not the 10 seconds until the session ends.
- A payment producer that uses transactions could leave an aborted one at the end of an inbound partition. After a restart that partition looks unread until its next payment, and other payments wait up to 60 seconds. The replayer and the load test don't use transactions.
- The waiting times use the clock of the scorer that stored the record. If a task moves to a scorer whose clock is ahead, the records it brings along can skip the grace and the check for unread payments. If that clock is behind, they wait longer, by as much as the clocks differ. Every test here ran on one computer, so the clocks agreed.
- Hop 1's topic needs as many partitions as `payments.inbound.v1`, which `create-topics.sh` gives it. With fewer, the scorer stops with an error, because a hop would count too few tasks. With more, every payment waits for the grace.
- A scorer from before this change can't read the new records. If you replace two scorers one at a time, the old ones stop at the first new record. Decisions paused for 48.9 s in a test of that from `main`, and every payment was still decided once. Moving back, the old scorer stopped too. The new scorer then picked up where it had left off and decided all 31,091 payments once. Going back for good means emptying the topics, and undoing the inventory's migration 0004 as well.
- Before you move to this version, stop the replay and wait until every payment has a decision. Moving in the middle of one loses and repeats nothing, but nobody sends hop 2 the INFLOW records of the payments that are inside the hops at that moment. The features that look at a payee's money in are then wrong, most of them for the next simulated day. In a test that moved from d2344db in the middle of a burst, 710 of the next 5,145 payments had a wrong feature (synthetic data).
