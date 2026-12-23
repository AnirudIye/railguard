# ADR-013: How M7 measures load and latency

Status: accepted, 10 Dec 2026 (M7)

## Context

Spec §9.7 sets three targets: an in-service p99 of at most 5 ms, an end-to-end p99 of at most 100 ms at a sustained 1,000 payments a second for 10 minutes, and zero lost or duplicate decisions. §12.4 asks for a load harness and §15.2 says every latency number names its hardware and profile. M2 and M4 had already shown that the obvious way to measure was wrong in places: M2 read a negative p50 by subtracting a host timestamp from the Colima VM's clock, and M4's numbers came from a one-off script.

M7 needed one measurement that a later reader can repeat, a record of the conditions of each run, and numbers that can't flatter the scorer. This ADR records the decisions that shape those numbers: D1 to D7 and D10 of the M7 plan. D8 (the dashboards) and D9 (latency tuning inside exactly-once, whose results are in ADR-010) are recorded in PROGRESS and ADR-010.

## Decision

Latency uses one clock (D1). End-to-end latency is the host time at which a `read_committed` consumer receives a decision, minus the `rg-sent-at` header the replayer stamped, also host time. Spec §12.4 says to subtract from `decided_at_wall`, but that is the VM's clock. Receipt time also includes the decisions commit and the consumer fetch, so it spans at least what the spec describes. If this is wrong, it over-reports by a few milliseconds and never under-reports. The after-the-fact `rg-load collect` no longer prints a `latency_ms` block, since it would cross clocks.

Percentiles are exact (D2). The live collector keeps every latency as an integer millisecond: up to 6.3 million per run (the step test's cap), about 25 MB. They are nearest-rank values (`numpy.percentile` with `method="inverted_cdf"`), and a results file stores a sparse histogram of counts per millisecond. That gives §12.4's HDR histogram its purpose without a new dependency and without its 3-digit rounding.

The collector pushes a histogram to a Pushgateway (D3). Every 5 s it pushes `rg_load_e2e_latency_seconds`, with buckets at 5, 10, 25, 50, 75, 100, 150, 250, 500, 1000, 2500 and 5000 ms, to `127.0.0.1:9091` under the grouping key `run_id`. That feeds the runtime dashboard's end-to-end panel while a run is going. The group is deleted when the run ends, even after a failure, and a failed push logs one warning and never stops collection. The Pushgateway is the one new host port in M7, and the image is pinned by digest.

Load runs move forward through the world (D4). A day cursor gives each run the next unused sim-days, so no UETR repeats (the scorer drops a repeat as a duplicate, which would look like lost decisions) and event time never runs backwards. The runner refuses a world too small for its profiles. The stack stays up and warm between runs, and `make load` starts with `make kafka-reset`, which empties Kafka and the scorer's state but keeps the inventory, so the champion stays. The scorer's state therefore grows across runs as it would in service, which is how the dedupe store's eviction cost (PROGRESS Open 2) got measured at full-world scale.

D5 fixes the profiles. Each is fixed in code and in `bench/README.md`:

| Profile | Rate | Length | Runs | World |
| --- | --- | --- | --- | --- |
| `steady-500` | 500/s | 600 s | 3 | full |
| `steady-1000` | 1,000/s | 600 s | 3 | full |
| `step` | 250/s, plus 250/s every 120 s, up to 5,000/s | until it stops | 3 | full |
| `sweep` | 1,000/s | 180 s | 1 | dev, fixed seed |
| `demo` | 1,000/s | 120 s | 1 | dev, fresh seed |

The step test stops at the first step whose p99 passes 250 ms, at any producer error or DLQ record, when the replayer falls more than 2 s behind its schedule, or at 5,000/s. A table reports each profile's median run (for steady profiles the run with the middle p99, for the step test the middle knee) and the minimum and maximum across the three.

D6 sets how a step is judged. A payment belongs to the step its `rg-sent-at` falls in. Step k is judged once the host clock passes the step's end plus 250 ms, and a payment of that step not yet received by then counts as slower than 250 ms. If more than 1% of a step is still missing, its p99 has therefore passed, so a backlog can't make a step look good because its slowest decisions haven't arrived. The knee is the highest rate whose step passed before the first failure, and `stop_reason` says what ended the test: `p99`, `driver`, `errors`, `max_rate` or `end`. When the Python replayer can't hold a rate, the test stops and names the driver as the limit, never the scorer, and a steady run that achieves under 98% of its rate is flagged `driver_limited`.

D7 gives in-service latency its own stage. §9.7's in-service span runs from the feature vector to the decision: rules, score, policy and reason codes. None of the earlier stage timers covered exactly that, so the scorer gained a `decide` stage. All stage timers are now bucketed from 1 µs to 10 s, because scoring takes about 0.01 ms (OPS-001) and Micrometer's default buckets start at 1 ms. The run's in-service p99 is read from Prometheus, which estimates it from those buckets over the run's window.

D10 records the conditions of every run. `rg-load run` refuses to start on battery unless `--allow-battery` is passed, and then records the flag. It checks the power source again before each run, records it and `pmset -g therm` before and after every run, and checks the scorer's health before each run and after it, so a dead scorer stops the sequence. A results file holds the commit and whether the tree was dirty, the hardware, the scorer's settings and the runs. It holds no hostname, user name or serial number.

The load generator connects to Kafka before it sends (added 21 Dec 2026). A cold producer took about 510 ms to get its first payment acknowledged, so the first half second of a run showed latencies of 400 to 700 ms that the scorer didn't cause. In a 10-minute run at 1,000 payments a second, that's under 0.1% of the payments: it raised p99.9 and the maximum, not p99.

A scorer that has just started is slow at first too, and that delay is its own. In trials on 21 Dec 2026 with the producer already connected, the first payments still had a median of about 590 ms on the dev world, which fell to normal within a second. On the full world with a model it was 1.2 to 1.4 s, and took 2 s to fall. `make load` starts with a fresh scorer, so its first run includes this.

## Alternatives considered

- Subtract `decided_at_wall`, as §12.4 words it. It mixes two clocks, so any VM drift ends up in the result. M2's negative p50 shows it happening.
- An HDR histogram library. A new dependency to store about 25 MB less, at the price of rounding. Exact values are cheap at this volume.
- Prometheus alone, with no Pushgateway. The collector isn't a long-lived service Prometheus could scrape, and a run lasts minutes. Pushing keeps the dashboard live without writing a scrape target.
- A fresh world and an emptied scorer for every run. It would hide how state growth affects latency and eviction. It would also make `make load` several hours longer.
- Judging a step only by the decisions received. A backlog of undecided payments would flatter the step's p99. D6 counts them as slow.
- Trusting that the laptop is idle. Earlier numbers did, and a thermal limit or an unplugged charger would have been invisible in them. D10 writes the conditions into the file.

## Consequences

- Every latency number in PROGRESS and `bench/README.md` names its commit, profile and hardware, and every one of them is "synthetic data, measured on one laptop".
- The in-service target is met (0.075, 0.083 and 0.092 ms at the median runs of `steady-1000`, `steady-500` and `step`; 5 ms allowed; Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, commit 2901c1e). The end-to-end target was missed: the median `steady-1000` run's p99 was 4,240 ms, with three runs from 590 to 11,646 ms (Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, `steady-1000` at commit 2901c1e, `bench/results/2026-12-10-2901c1e-steady-1000.json`). ADR-010 records what was tried and what the remaining tail is not known to be.
- Receipt time may over-report by a few milliseconds, and the 250 ms p99 step limit is below the p99 the two-hop reorder floor gives, 260 to 282 ms at `steady-500` (Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB, commit 2901c1e; ADR-010). With that limit, `step` found no knee. Anirud decided on 10 Dec 2026 to keep the spec's 250 ms limit and record "no knee" (PROGRESS Open 10).
- The results are one laptop's. Nothing here supports a claim about other hardware or production load.
- `make load` needs the laptop plugged in and otherwise idle. It took about 70 minutes at 2901c1e. Now that the step test climbs past 3,000 a second, it takes about 2.5 hours and 50 GB of Docker's disk (57d83b2).
- Since ADR-018 (22 Dec 2026), the end-to-end target is met too: the median `steady-1000` run's p99 is 75 ms at 57d83b2. Payments no longer wait out two graces, so `step` finds a knee under the same 250 ms limit: 3,250 a second in two runs (57d83b2) and 3,000 in the third (295fb0c).
