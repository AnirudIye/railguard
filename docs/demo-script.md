# The drift demo

Synthetic data only. Railguard is a portfolio project, not a real bank model.

`make demo` tells the story in spec section 11.5 on the full world (`sim/configs/full.yaml`, seed
20270104, 130 days, structuring drift from sim-day 100 with `extra_proceeds_per_day: 16`). It
starts from an empty inventory and empty Kafka, runs for hours unattended, and needs the laptop
plugged in. `make demo-smoke` runs the same script on a smaller world in under 30 minutes, to
check the wiring before a full run.

Both targets run `make inventory-reset kafka-reset up`, then `scripts/demo.py` under
`caffeinate -i`. The script writes `reports/demo/<demo_id>/timeline.json` and prints a timeline
table at the end, also when a day fails.

Open Grafana at http://127.0.0.1:3000 and pick the "Railguard model health" dashboard before you
start. "Railguard runtime" shows the scorer's side.

## 1. Champion v1 (spec 11.5 step 1)

The script generates the world if `data/runs/full` is missing or was built from another config,
trains v1 as of sim-day 85 as the developer identity, and puts it through the gate as the
validator:

```
rg-train run --run data/runs/full --as-of-day 85 --artifacts data/demo/<demo_id>/artifacts
rg-wb --as anirud.dev model register --name fraud_gbm ...
rg-train submit data/demo/<demo_id>/artifacts/v1
rg-wb --as anirud.validator validate fraud_gbm 1
rg-wb --as anirud.validator approve fraud_gbm 1 --conditions "..."
rg-wb --as anirud.validator promote fraud_gbm 1 --mode champion
```

v1 becomes champion under the first-model exemption. The script waits until the scorer logs
`champion is now fraud_gbm v1`. In Grafana, "Champion and shadow" shows v1.

## 2. Warm-up, days 1 to 84

The script restarts the monitor with `RG_MONITOR_AUTO_CLOSE=0`, so the monitor logs payments but
never closes a day; the script closes each day itself, and the two can't race. It replays days 1 to
84 at `--speed max` and waits until `decision_log` plus `dlq_log` hold every payment of each day and
`label_log` every label, checked by SQL. The wait fails after 10 minutes in which no new row
arrives. That is 10 minutes without progress, not 10 minutes in all: logging the full world's 84
warm-up days takes longer.

```
rg-sim replay --run data/runs/full --from-day 1 --to-day 84 --speed max
```

Watch "Monitor lag (records)" fall to 0. No day is closed yet, so the drift panels stay empty.

## 3. Days 85 onward, one day at a time (steps 1 to 6)

For each day `d` from 85 to the world's last day, the script replays the day, waits as above, and
then runs on the host:

```
rg-sim replay --run data/runs/full --from-day d --to-day d --speed max
rg-monitor close-day d --live-start-day 85
rg-train worker --run data/runs/full --once --sim-day d --artifacts data/demo/<demo_id>/artifacts
```

Every workbench step for day `d` finishes before day `d + 1` replays, so the same world gives the
same timeline.

- Days 85 to 99: v1 is champion. "Latest closed sim-day" advances by one per day. "Score PSI"
  stays under 0.10, and "Early recall against test recall" stays near the test line.
- Day 100: structuring starts. Nothing changes on screen yet: early recall covers payments 7 to 13
  days old, and structuring labels arrive about 12 days after the payment.
- First HIGH breach: `close-day` opens a HIGH finding ("Open findings by severity") and queues a
  retrain request. The script prints `finding #<id> opened: HIGH <metric>`.
- Release: the worker holds the request until 50 fraud labels have arrived for payments after the
  breach day, or 10 sim-days pass. On the release day it prints `released:labels` or
  `released:max_wait`, then trains v2 on the same sim day and submits it (`done:v2`).
- Shadow: on the day v2 is SUBMITTED, the script validates, approves and promotes it to shadow as
  `anirud.validator`. "Champion and shadow" shows v2 as shadow.
- Champion: once v2 has 3 closed shadow days (Tier 1), the script runs
  `rg-wb --as anirud.validator compare-shadow fraud_gbm 2`, prints the summary, and promotes v2 to
  champion, as the validator would. The comparison is reported, not gated: no agreement, score PSI
  or early-recall value in it stops the promotion. The promotion closes v1's monitoring findings.

## 4. The timeline (step 7)

After the last day, the script reads the decisions for the swap day and the day after from Kafka
with `rg-load collect`'s gap block, and fails if any payment lacks a decision, has two, or got a
rules-only decision between two model decisions. It then prints:

- the first HIGH breach (day, metric), the finding that queued the request and its open day, the
  release day and condition, and the days v2 was submitted, shadowed and made champion, each with
  the sim-days since the drift started;
- early recall before and after the swap, as the monitor observed it in `monitoring_runs`: v1's
  last champion day up to the swap, and v2's last champion day. A line under them says whether v2
  lifted early recall, or which value is missing;
- the shadow comparison from the promotion day: sim-days compared, agreement, score PSI, and the
  champion's and challenger's early recall with their label count. `timeline.json` keeps the whole
  summary under `shadow_comparison`;
- the honesty appendix: ground-truth recall of STRUCTURING payments by the champion before and
  after the swap (`rg_wb.report.honesty.structuring_recall`). The monitor never sees these labels.

The script exits non-zero, naming the reason, if a step fails, if no HIGH finding opens, or if v2
never becomes champion. In full mode it also exits non-zero if v2's post-swap early recall is not
above v1's pre-swap value, or if either value is missing (no champion run, or too few labels by the
last day to compute it), and says which. Smoke mode prints that comparison but never fails on it.

## The smoke world

`make demo-smoke` builds a 111-day world from `sim/configs/dev.yaml` (10,000 accounts, 10 times the
fraud rates), with the full world's drift strength from sim-day 81, live start (and v1's as-of day)
80, and the same script. A 66-day as-of left v1 eight training days, and v1 failed CAL-001, so the
smoke world starts at 80. The smoke world never plants a finding.

## Measured so far

One smoke run, synthetic data, measured on one laptop (Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB
(Docker sees 9.7 GiB)), at commit 61eea02 plus this change, on battery power:

- Generating the world, training v1 and passing its validation, and replaying and logging days 1 to
  79 (1,514,921 payments, 4,058 labels) took 459 s from the script's start.
- Each live day after that (about 20,000 payments) took 13 to 20 s.
- v1's test recall at `t_hold` was 0.593. Early recall on sim-day 80, the day before the drift, was
  0.320, a HIGH breach. So in the smoke world the first HIGH finding opens on the first live day and
  says nothing about the drift.
- The worker released the request on sim-day 87 by the 50-label rule and submitted v2 the same day.
- v2 failed validation: DATA-002 (789 rows after the as-of day minus maturity), DATA-003, CAL-001
  (slope 1.382) and STAB-001 (6.609). DATA-002 and DATA-003 count the labelled recent fraud that the
  M8 training rule (A3) adds to the train split. The gate refused v2, and the run stopped there.

The full run is not measured yet.
