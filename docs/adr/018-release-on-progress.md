# ADR-018: Payments leave a hop when every task before it has passed them

Status: accepted on the `open-items` branch, 21 Dec 2026. It adds a kind of record to the hop topics and changes two defaults, so it needs Anirud's yes before the merge.

## Problem

Each hop keeps every record for a 100 ms grace, in case another task is still sending an earlier one (ADR-010). Two hops make 200 ms, and `steady-1000` at 97cb5df gave p99s of 314, 341 and 353 ms against the 100 ms of spec §9.7. A shorter grace isn't the answer: ADR-010's sweeps found more than 0.1% of payments with a wrong feature at 50 ms and below.

The grace is a guess at how far behind the slowest task before the hop can be. The hop can't see how far that task has got, so every payment waits for the worst case.

## Decision

The tasks now say how far they've got. On each reorder tick, a task that writes to a hop sends all of the hop's partitions a PROGRESS record with an event time T: whatever this task sends from now on is at or after T. It sends one only when T has changed.

- The fan-out's T is the time of its last payment, because the payments in an inbound partition are in event-time order.
- Hop 1's T is the lowest T reported to it, once it has released everything earlier.
- A hop releases a record when all the tasks before it have reported a later time than the record's. When a task has nothing to send, the 100 ms grace decides, as before, so the new rule never holds a record longer than the old one did.

Exactly-once makes the reports safe. A task sends its records and its reports through one producer, and a `read_committed` consumer reads them in the order they were sent, without the ones from an aborted transaction. A report can't overtake a record it covers. The reports aren't stored: after a restart, the grace decides until every task has reported again.

The reorder tick and the commit interval both drop from 10 ms to 5 ms. A payment now waits for a few ticks and commits instead of the grace, so those two set the latency.

## Result

These are trial runs on battery, so none of them is a logged result. Synthetic data, the dev world, rules only, 30 s a run with the first 10 s left out, on one Apple M5 Pro laptop (Colima with 8 CPUs and 10 GiB). "Before" is c5fd309.

| Payments a second | Before: p50, p99 | Now: p50, p99 |
| --- | --- | --- |
| 250 | 237, 258 ms | 86, 202 ms |
| 500 | 237, 258 ms | 59, 107 ms |
| 1,000 | 240, 267 ms | 47, 77 ms |
| 2,000 | 246, 271 ms | 43, 79 ms |

Latency falls as the rate rises, because every partition has something new to report more often. With a model deciding on the full world, two minutes at 1,000 a second gave a p50 of 48 ms and a p99 of 74 ms.

On the 50,000-payment slice, 2 payments had a wrong feature (0.004%, one run, against a limit of 0.1%). Two tests use graces of ten minutes and an hour, so that only reports can release a payment: every feature is still exact, on one partition and on three.

The reports cost little CPU. A minute at 1,000 a second took 70 CPU-seconds in the scorer and 56 in Kafka, against 67 and 63 before. The hop topics take 2.3 times as many records, and their size stays capped.

## Alternatives

- A shorter grace trades exact features for latency, and ADR-010 measured the price.
- Kafka Streams' own `max.task.idle.ms` waits for every input partition and takes the earliest record. It would need a topic for each task that writes to a hop, 12 instead of 2, and it would still have to wait out a task with nothing to send.
- A hop could release records as soon as a report arrives, not on the next tick. That saves about half a tick a hop and adds a second place that releases records.
- A task could treat a partition with nothing to read as up to date. It can't tell an idle partition from one whose fetch is late, so it would release payments too early when the broker is slow.

## Limits

- Inbound partitions have to be in event-time order, as the replayer writes them. With several producers, a payment can arrive after a later one, and the grace would no longer give it 100 ms to catch up. The fan-out would have to hold its reports back by how late a payment can be.
- At low rates some partition is usually quiet, and the grace decides more often.
- The hop topics need as many partitions as `payments.inbound.v1`, which `create-topics.sh` gives them. With fewer, the scorer stops with an error, because a hop would count too few tasks. With more, every payment waits for the grace.
- A scorer from before this change can't read PROGRESS records. Moving to this version in the middle of a replay lost and repeated nothing (38,504 payments, 22 Dec 2026). Moving back, the old scorer stopped at the first PROGRESS record. The new one then picked up where it had left off and decided all 31,091 payments once. Going back for good means emptying the topics, and undoing the inventory's migration 0004 as well.
