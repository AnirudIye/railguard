# Load benchmarks

Synthetic data, measured on one laptop. Each number below comes from a simulated world of payments, so it isn't a production claim, and nothing here extrapolates past the hardware a row names.

## Profiles

`rg-load run` replays a generated world into the local stack at a fixed rate and times every decision. Each profile comes from plan D5:

| Profile | Rate | Length | Runs | World |
| --- | --- | --- | --- | --- |
| `steady-500` | 500/s | 600 s | 3 | full |
| `steady-1000` | 1,000/s | 600 s | 3 | full |
| `step` | 250/s, plus 250/s every 120 s, up to 5,000/s | until it stops | 3 | full |
| `sweep` | 1,000/s | 180 s | 1 | dev, fixed seed |
| `demo` | 1,000/s | 120 s | 1 | dev, fresh seed |

The targets from spec 9.7 are an in-service p99 of 5 ms or less, an end-to-end p99 of 100 ms or less at a sustained 1,000/s for 10 minutes, and zero lost or duplicate decisions.

## Running the logged benchmarks

Plug the laptop in, close other work and run `caffeinate -i make load`, which takes about 2.5 hours and uses about 50 GB of Docker's disk (57d83b2). The target empties Kafka and the scorer's state with `make kafka-reset` but keeps the inventory, so the champion model stays deployed. It generates `data/runs/full` if that world is missing, runs `steady-500`, `steady-1000` and `step` three times each, and then writes the table below with `rg-load summary`.

`rg-load run` refuses to start on battery power and checks again before each run, so unplugging the laptop partway through stops the benchmark before its next run. `--allow-battery` overrides the refusal for trial runs, and the results file records the flag; logged results never use it.

All runs of one `rg-load run` share a day cursor: each run takes the next unused sim-days of the world, so no payment is sent twice and event time only moves forward. The runner checks before it starts that the world holds enough days for every run, counting each run as using all the days it might need.

## How latency is measured

End-to-end latency is the time a `read_committed` consumer on the host receives a decision, minus the `rg-sent-at` header the replayer stamped when it sent the payment. Both times come from the host clock. The collector keeps every latency in whole milliseconds, so its percentiles are exact nearest-rank values rather than histogram estimates.

In-service latency is the scorer's `decide` stage, from the feature vector to the decision. Its p99 comes from Prometheus, which estimates it from the stage's histogram buckets over the run's window.

## How the step test stops

Each step lasts 120 s. Payments belong to the step their `rg-sent-at` falls in, and a step is judged 250 ms after it ends; any payment not yet decided by then counts as slower than 250 ms. The test stops at the first step whose p99 passes 250 ms, at the first producer error or DLQ record, when the replayer falls more than 2 s behind its schedule, or at the end of the 5,000/s step. The knee is the highest rate whose step passed before the first failure; the step a run stopped inside never counts toward it.

Each run's `stop_reason` names what stopped it first: `p99`, `driver`, `errors`, `max_rate`, or `end` (a steady run that ran its full length). Steady runs don't stop on errors. Their producer errors and DLQ records show in the results file's `errors` and `dlq_total` fields, as do any that reach a step test after a failed step has already stopped it.

When the replayer can't hold a step's rate, the step test reports the driver as the limit and not the scorer. A run is flagged `driver_limited` when it achieves less than 98% of the rate its schedule asked for, when the replayer fell more than 2 s behind and stopped, or when a step failed and the replayer's worst lag over the whole run passed 1.2 s (1% of a step). The table's Max behind column shows the median run's worst lag, including lags too small to flag, and each run's `max_behind_s` is in the results file.

## Hardware

Every number here was measured on one Apple M5 Pro laptop (15 cores, 24 GB, macOS 27.2.1, and 27.3 from 22 Dec 2026) running Colima with 8 CPUs and 10 GiB, of which Docker sees 9.7 GiB. The scorer runs in a container limited to 2 GiB, with RocksDB held to a 512 MiB shared cache and a 256 MiB write budget (ADR-010, "Scorer memory"). Each results file records its own hardware, so a row names the machine that produced it.

## Claim rules

These come from spec 15.2 and bind anything written from this folder:

- A latency or throughput number says it was measured on one laptop, names the profile and the commit, and is never extrapolated to production scale.
- Detection numbers are out-of-time test numbers on synthetic data; none appear here.
- A missed target is reported with its real number. Against spec 9.7, the in-service p99 target (5 ms) and the end-to-end p99 target (100 ms at 1,000/s for 10 minutes) are met by every run at 57d83b2, on Kafka 4.4.0. At caef2f8, on Kafka 4.2.2, the median run meets the end-to-end target with 87 ms, and one of its three runs misses it with 101 ms. Zero lost and zero duplicate decisions held in every logged profile run (9 runs at 2901c1e, 9 at 97cb5df, 9 at 57d83b2 and 295fb0c, and 9 at caef2f8).
- Nobody writes "real-time fraud prevention" without "simulated".

## Trying the harness

`make demo-m7` runs the `demo` profile (1,000/s for 120 s, a fresh dev world) against the stack that is up, and prints its latency next to the spec 9.7 targets. It refuses to start on battery power, like `make load`, and it fails if any decision is lost, duplicated or sent to the DLQ, or if no in-service p99 was measured. It is a check that the harness and the dashboard work, and it isn't a logged benchmark: 120 s on the dev world says nothing about the 10-minute full-world profiles.

## Results files

Each profile writes `bench/results/<date>-<commit>-<profile>.json`. A file holds the profile, the commit and whether the working tree had changes, the hardware (CPU, cores, memory, OS, Docker's CPUs and memory, the scorer's Java version, the power source and macOS's thermal notes), the scorer's settings and partitions, and every run with its power source and thermal notes from before and after it. The file is rewritten after each run, so a failure keeps the runs already done, and an existing file is never overwritten: `rg-load run` refuses to start instead. The `median_run` field points at the run with the middle p99, or for `step` the middle knee; `spread` gives the lowest and highest value across the runs. Files record no hostname, user name or serial number.

The table shows each profile's median run. Lost, duplicate and DLQ counts add up all of its runs. A payment that went to the DLQ counts as DLQ, not lost. Timed out counts the runs whose collector stopped waiting before every decision arrived; their lost count can include decisions that were only late. Scorer died counts the runs where the scorer restarted (its `process_start_time_seconds` changed), stopped answering, or reported its stream client not running (health not UP) after the run; the runner stops the sequence at such a run. A run that died is kept in the results file with `scorer_died: true` but is left out of the median and the spread, so the table's latency comes from runs where the scorer lived. If every run of a profile died, the row's latency cells say n/a. `rg-load summary` tables only these profile files; the latency sweep's files are tabled in ADR-010 and, from 22 Dec 2026, in ADR-018.

Don't compare the settings in `2026-12-22-e964ec3-latency-sweep.json`. Setting A had finished before an Android emulator started on the same laptop, and K and L then shared it with the emulator and with Spotlight's indexing (five-minute load average 28 on 15 cores, right after the last run). Their p99s were 932 ms and 15,242 ms, against 136 ms for A. No payment was lost, and the 50,000 compared for each setting had no wrong feature. Two hours later, on a quiet laptop, the same three settings gave 88, 82 and 72 ms (`2026-12-22-5d4715a-latency-sweep.json`), so something probably slowed A's first run too.

The project runs on Kafka 4.2.2 now, and only the rows at caef2f8 were measured on it. All the other rows were measured on Kafka 4.4.0.

<!-- results:start -->
Synthetic data. Measured on one laptop; not a production claim. Each row is a profile's median run (plan D5); lost, duplicates and DLQ add up all of its runs, and the median skips runs where the scorer died. Timed out counts runs whose collector stopped waiting, so their lost may include late decisions.

| Profile | Date | Commit | Hardware | Runs | Produced | Lost | Duplicates | DLQ | Timed out | p50 ms | p95 ms | p99 ms | p99.9 ms | Max ms | In-service p99 ms | Achieved/s | Knee/s | Stop | Max behind s | Driver-limited | Scorer died |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| steady-1000 | 2026-12-10 | 2901c1e | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 600,000 | 0 | 0 | 0 | 0 of 3 | 286 | 2,004 | 4,240 | 5,807 | 6,943 | 0.075 | 1,000 | n/a | end | 0.012 | 0 of 3 | 0 of 3 |
| steady-500 | 2026-12-10 | 2901c1e | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 300,000 | 0 | 0 | 0 | 0 of 3 | 239 | 256 | 266 | 558 | 1,127 | 0.083 | 500 | n/a | end | 0.001 | 0 of 3 | 0 of 3 |
| step | 2026-12-10 | 2901c1e | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 30,208 | 0 | 0 | 0 | 0 of 3 | 247 | 296 | 440 | 1,254 | 1,433 | 0.092 | 251 | n/a | p99 | 0.002 | 0 of 3 | 0 of 3 |
| steady-1000 | 2026-12-10 | 97cb5df | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 600,000 | 0 | 0 | 0 | 0 of 3 | 242 | 262 | 341 | 769 | 1,466 | 0.085 | 1,000 | n/a | end | 0.004 | 0 of 3 | 0 of 3 |
| steady-500 | 2026-12-10 | 97cb5df | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 300,000 | 0 | 0 | 0 | 0 of 3 | 239 | 253 | 261 | 487 | 1,066 | 0.087 | 500 | n/a | end | 0.001 | 0 of 3 | 0 of 3 |
| step | 2026-12-10 | 97cb5df | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 30,208 | 0 | 0 | 0 | 0 of 3 | 237 | 253 | 341 | 1,123 | 1,300 | 0.100 | 251 | n/a | p99 | 0.002 | 0 of 3 | 0 of 3 |
| steady-1000 | 2026-12-22 | 57d83b2 | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 600,000 | 0 | 0 | 0 | 0 of 3 | 45 | 61 | 75 | 176 | 372 | 0.203 | 1,000 | n/a | end | 0.003 | 0 of 3 | 0 of 3 |
| steady-500 | 2026-12-22 | 57d83b2 | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 300,000 | 0 | 0 | 0 | 0 of 3 | 57 | 85 | 107 | 155 | 244 | 0.216 | 500 | n/a | end | 0.002 | 0 of 3 | 0 of 3 |
| step | 2026-12-22 | 57d83b2 | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 2 | 3,151,104 | 0 | 0 | 0 | 0 of 2 | 47 | 87 | 191 | 530 | 710 | 0.105 | 1,875 | 3,250 | p99 | 0.195 | 0 of 2 | 0 of 2 |
| step | 2026-12-23 | 295fb0c | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 1 | 2,731,008 | 0 | 0 | 0 | 0 of 1 | 47 | 80 | 163 | 343 | 559 | 0.207 | 1,750 | 3,000 | p99 | 0.007 | 0 of 1 | 0 of 1 |
| steady-1000 | 2026-12-23 | caef2f8 | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 600,000 | 0 | 0 | 0 | 0 of 3 | 47 | 64 | 87 | 193 | 382 | 0.120 | 1,000 | n/a | end | 0.032 | 0 of 3 | 0 of 3 |
| steady-500 | 2026-12-23 | caef2f8 | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 300,000 | 0 | 0 | 0 | 0 of 3 | 62 | 98 | 134 | 219 | 363 | 0.191 | 500 | n/a | end | 0.015 | 0 of 3 | 0 of 3 |
| step | 2026-12-23 | caef2f8 | Apple M5 Pro; Docker 8 CPUs, 9.7 GiB | 3 | 3,151,104 | 0 | 0 | 0 | 0 of 3 | 49 | 91 | 202 | 423 | 633 | 0.097 | 1,875 | 3,250 | p99 | 0.012 | 0 of 3 | 0 of 3 |
<!-- results:end -->

A `step` row's p99 covers its whole run, so read its knee instead. At 2901c1e and 97cb5df the first step was already over the 250 ms stop limit, because two reorder graces of 100 ms kept p50 near 237 ms, and those runs found no knee. Payments now leave a hop as soon as nothing earlier can arrive (ADR-018), and on Kafka 4.4.0 the knee is 3,250 a second in two runs and 3,000 in the third. That third run has a file of its own (295fb0c). At 57d83b2 it was stopped when Docker's disk was down to 4 GB, before it wrote a result, so nobody checked its payments. The laptop's load shows that its sending had ended seconds earlier, probably because the step at 3,250 a second had just failed. The new run used the same scorer but started from empty Kafka data, so it replayed days 1 to 15 instead of 52 on.

On Kafka 4.2.2 (caef2f8) the knee is also 3,250 in two runs, but the third run got no further than 1,750, because the step at 2,000 a second had a p99 of 802 ms. About five in six of that step's payments slower than 250 ms came in the 15 seconds after the laptop's screen was switched on. That may be the cause, but nothing proves it.

At 2901c1e `steady-1000`'s three runs gave p99s from 590 to 11,646 ms, so its median hides a wide spread. Hop 1's RocksDB seeks over deleted keys caused that tail, and 2525c17 fixed it (ADR-010, "Scorer memory"); at 97cb5df the three runs gave 314, 341 and 353 ms. At 57d83b2 they gave 72, 75 and 77 ms, which meets the 100 ms target. At caef2f8 they gave 76, 87 and 101 ms.

The in-service p99 at `steady-1000` rose from 0.085 to 0.203 ms between 97cb5df and 57d83b2, and is still far under 5 ms. The likely cause is ADR-017: the scorer now scores a held payment 26 times to find its reasons, and a new world has many held payments. On days 14 to 17 it was 0.104 ms. At caef2f8 it was 0.102 to 0.140 ms.

A browser and a few shell commands ran during the first minutes of the first `steady-500` run at 57d83b2, whose p99.9 is 409 ms against 155 and 137 for the other two.

Don't read the rows at 57d83b2 and caef2f8 as a comparison of two Kafka versions. The laptop was busier at caef2f8: in the six steady runs other programs used 39% to 376% of one core on average, against 4% to 37% at 57d83b2. Spotlight and a virus scanner ran during all three `steady-500` runs, and an `npm ci` and a React Native compile for another project during parts of the first two. The first run's p99 is 221 ms, against 134 and 111 for the others, and 97% of its payments slower than 250 ms came in the half minute when the `npm ci` used nearly seven cores. The deployed model and the scorer's Kafka clients had changed too. The busy laptop doesn't explain everything, though. At 1,000 a second, the busiest of the three runs was the fastest. In the `step` runs other programs used 7% to 17%, against 6% to 9% before, and the median p99 was still 3 to 41 ms higher at caef2f8 at 11 of the 13 rates up to 3,250 a second. (Above 2,000 a second it's the median of two runs, because the third had stopped.) PROGRESS's entry of 24 Dec 2026 has every run of both tests.
