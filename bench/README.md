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

Plug the laptop in, close other work and run `caffeinate -i make load`, which takes about 3 hours. The target empties Kafka and the scorer's state with `make kafka-reset` but keeps the inventory, so the champion model stays deployed. It generates `data/runs/full` if that world is missing, runs `steady-500`, `steady-1000` and `step` three times each, and then writes the table below with `rg-load summary`.

`rg-load run` refuses to start on battery power. `--allow-battery` overrides that refusal for trial runs, and the results file records the flag; logged results never use it.

All runs of one `rg-load run` share a day cursor: each run takes the next unused sim-days of the world, so no payment is sent twice and event time only moves forward. The runner checks before it starts that the world holds enough days for every run, counting each run as using all the days it might need.

## How latency is measured

End-to-end latency is the time a `read_committed` consumer on the host receives a decision, minus the `rg-sent-at` header the replayer stamped when it sent the payment. Both times come from the host clock. The collector keeps every latency in whole milliseconds, so its percentiles are exact nearest-rank values rather than histogram estimates.

In-service latency is the scorer's `decide` stage, from the feature vector to the decision. Its p99 comes from Prometheus, which estimates it from the stage's histogram buckets over the run's window.

## How the step test stops

Each step lasts 120 s. Payments belong to the step their `rg-sent-at` falls in, and a step is judged 250 ms after it ends; any payment not yet decided by then counts as slower than 250 ms. The test stops at the first step whose p99 passes 250 ms, when the replayer falls more than 2 s behind its schedule, or at the end of the 5,000/s step. The knee is the highest rate whose step passed before the first failure.

Each run's `stop_reason` names what ended it: `p99`, `driver`, `max_rate`, `end` (a steady run that ran its full length), or `errors`. A producer error or DLQ record doesn't stop the replay early; it marks the run `errors`, ahead of `p99` and `max_rate`.

When the replayer can't hold a step's rate, the step test reports the driver as the limit and not the scorer. A steady run that achieves less than 98% of its rate is flagged `driver_limited`, and so is a step test whose replayer fell more than 1.2 s (1% of a step) behind before a step failed.

## Results files

Each profile writes `bench/results/<date>-<commit>-<profile>.json`. A file holds the profile, the commit and whether the working tree had changes, the hardware (CPU, cores, memory, OS, Docker's CPUs and memory, the scorer's Java version, the power source and macOS's thermal notes), the scorer's settings and partitions, and every run. The `median_run` field points at the run with the middle p99, or for `step` the middle knee; `spread` gives the lowest and highest value across the runs. Files record no hostname, user name or serial number.

The table shows each profile's median run. Lost and duplicate decisions add up all of its runs.

<!-- results:start -->
<!-- results:end -->
