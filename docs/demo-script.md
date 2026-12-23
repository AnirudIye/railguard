# The drift demo

Synthetic data only. Railguard is a portfolio project, not a real bank model.

`make demo` tells the story in spec section 11.5 on the full world (`sim/configs/full.yaml`, seed
20270104, 130 days, structuring drift from sim-day 100 with `extra_proceeds_per_day: 16`). It
starts from an empty inventory and empty Kafka, runs for hours unattended, and needs the laptop
plugged in. `make demo-smoke` runs the same script on a smaller world in about 35 minutes, to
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
84 at `--speed max`, 3 days at a time, and after each chunk waits until `decision_log` plus
`dlq_log` hold every payment of each day and `label_log` every label, checked by SQL. Replaying all
84 days at once outran the scorer, and Kafka's 1 GiB cap per hop-1 partition deleted records it
hadn't read (see below). The wait fails after 10 minutes in which no new row
arrives. That is 10 minutes without progress, not 10 minutes in all: logging the full world's 84
warm-up days takes longer.

```
rg-sim replay --run data/runs/full --from-day 1 --to-day 3 --speed max
# ...then days 4 to 6, and so on to day 84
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
  days old, and fraud labels arrive days to weeks after the payment. In the full world as of
  sim-day 116, the median delay from payment to fraud label was 18 days, over all matured
  labelled fraud of every type (synthetic data, measured offline on one laptop).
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

`make demo-smoke` builds a 111-day world from `sim/configs/dev.yaml` (10 times the fraud rates)
at twice its size (20,000 accounts, 12 mule rings), with twice the full world's drift strength
(32 extra proceeds a day) from sim-day 81, live start (and v1's as-of day) 80, and the same
script. At dev.yaml's own size the worker's v2 calibration slope moved between 0.744 and 0.855
with the training seed alone and failed CAL-001 at the demo's seed (0.798, PROGRESS Open 25).
At twice the size, four seeds gave 0.817 to 0.844 as of sim-day 95 and 0.997 as of 99. v1, on
v1 features as of day 80, gives 0.812 at the demo's seed but 0.649 and 0.664 on two other seeds,
so its CAL-001 pass depends on the fixed seed. A 66-day as-of left v1 eight training days, and v1 failed CAL-001, so the
smoke world starts at 80. The smoke world never plants a finding.

## The age limit, and why the challenger needs no recent negatives

The retrain worker trains v2 on matured payments plus the recent payments, still inside the
30-day maturity window, that have a fraud label by the as-of day. Recent payments without a label
stay out of training, so fraud whose label arrives later isn't trained as legitimate.

That works because v2 trains on features.v2 (ADR-014). In this synthetic world, account age
tracks the calendar, and v1's ages taught a model trained on recent fraud alone that older
accounts mean fraud, which failed CAL-001 and STAB-001. M8 added every unlabelled recent payment
as legitimate to remove that shortcut, which trained 7,849 structuring payments as legitimate and
left the challenger catching 2.95% of structuring offline. features.v2 caps both ages at 14 days,
so every starting account looks the same age on every training and scoring day. Offline on the
full world as of sim-day 116, the v2 challenger held 98.2% of structuring on days 117 to 130.
Synthetic data, measured on one laptop.

The demo trains v1 on v1 features (`rg-train run --feature-spec v1`) and the worker trains v2 on
features.v2, so the champion and the challenger run side by side, each on its own spec. The latest
full run below shows the change live: structuring recall rose from 0.200 to 0.982 across the swap.
The dev-sized smoke run and the M8 full run predate it; their v2 trained on v1 features with the recent
negatives.

## Measured so far

The demos replay payments faster than the scorer can take them. At commits before 723b221 the scorer
could compute wrong features while payments queued up (ADR-018), so read the recall and hold rates of
those runs with that in mind.

### Full run, with the queue fix

One full run (`caffeinate -is make demo` in a separate clone, `~/railguard-check`, at commit
a5e0e99), synthetic data, measured on one laptop (Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB
(Docker sees 9.7 GiB)), on AC power, 23 Dec 2026. The images, the packages and the world were
already there, and `.env` had `SIM_TOPIC_RETENTION_BYTES=536870912`, half the default, to save disk:

- `make` exited 0 after 10,354 s, the script after 10,290 s.
- v1 (v1 features, as of sim-day 85) passed validation with 18 PASS, 3 WARN, 0 FAIL and 1 NA: WARN on
  STAB-002, ROB-001, ROB-002.
- Training and validating v1 and the paced warm-up took 4,902 s. Each live day then took 62 to
  109 s, except sim-day 116, which took 1,789 s, because the worker trained v2 and the
  validator ran.
- Drift starts on sim-day 100. The first HIGH breach (early recall) and its finding came on 110. The
  worker released the request by the label rule and submitted v2 on 116. v2 passed validation with
  19 PASS, 2 WARN, 0 FAIL and 1 NA: WARN on ROB-001, ROB-002, CAL-001 0.997,
  STAB-001 0.011 and STAB-002 0.228.
- After 3 shadow days the comparison covered 526,356 payments: agreement 0.9939, score PSI
  0.004, and a hold rate of 1.06% for v1 and 1.32% for v2. v2 became champion on
  sim-day 119, 19 days after the drift started.
- Days 119 and 120 had 402,055 decisions, one for each payment, and no rules-only decision between
  the models. The longest pause between two decisions was 52 s, between the two days' replays, while
  the monitor, the comparison and the promotion ran.
- Early recall rose from 0.172 (v1, sim-day 119, 723 labels) to 0.985 (v2, sim-day 130, 337
  labels). The ground-truth structuring recall, information a real bank would not have, rose from
  0.200 (2,143 of 10,724, days 100 to 119) to 0.982 (5,292 of 5,391, days 120 to 130). v2 learned
  from 1,380 reported payments of the same two rings, and the same 10 accounts received the money
  before and after the switch, so this isn't a test on new rings.
- Share of payments held or blocked, rules included, from the decision log: 0.753% on days 85
  to 99, 1.135% on days 100 to 119 (v1, drift) and 0.900% on days 120 to 130 (v2). The
  champion's score PSI never passed its limit. The highest was 0.007, on sim-day 125.
- The check on the features (CSI) was over its limit on all 35 of v1's live days, 15 of them before
  the drift. Both account ages and `pair_count_90d` grow with the world's age, and four or five more
  features differ at weekends. As champion, v2 was over it on days 120, 121, 125 and 126. These
  findings are MEDIUM, and they don't start a retraining.
- On the three shadow days both models held about the same number of legitimate payments (v1 5,445 and
  v2 5,426). v2 held 1,467 structuring payments and v1 held 118. The live share fell after the swap
  because R002 holds salaries on the big paydays, and days 100 to 119 had five of those against one
  on days 120 to 130.
- v2 blocked 3,631 payments on days 120 to 130: 3,615 structuring, 16 other fraud and none
  legitimate. v1 has no blocking threshold.
- Peak memory: 8.95 GB for the largest host process (`/usr/bin/time -l`). The demo used 47 GiB of
  Docker's disk, sampled every minute.

A first try at the same commit was stopped after sim-day 60's payments, because it started with 50
GiB of Docker's disk free and Kafka's default size limit.

### Full run, features.v2 challenger

One full run (`caffeinate -is make bootstrap demo` in a clean clone, `~/railguard-v2-demo2`, commit
1f6cb86 with the `--feature-spec` change that became 9141cf0), synthetic data, measured on one
laptop (Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB)), on AC power, nothing
else running, 19 Dec 2026:

- `make` exited 0 after 11,775 s, the script after 11,670 s. Its last line was `Demo passed.`
- Generating the world (25,002,012 payments), training v1 on v1 features as of sim-day 85 (test
  PR-AUC 0.420 [0.385, 0.460]), validating it (PASS; WARN on STAB-002, ROB-001, ROB-002 and
  EXPL-002), and the paced warm-up took 5,114 s.
- Each live day took 68 to 117 s, except sim-day 115, which took 2,694 s: the worker trained v2,
  then the validator ran and v2 started its shadow.
- Drift starts on sim-day 100. The first HIGH breach (early recall) came on sim-day 109 and
  opened finding #16 and retrain request #1, which waited for labels.
- The worker released the request on sim-day 115 by the label rule and submitted v2 the same day.
  v2 passed validation with WARN on ROB-001, ROB-002 and EXPL-002: CAL-001 0.997, STAB-001 0.012,
  STAB-002 0.231 (PASS). DATA-002 and DATA-003 allowed 2,085 recent fraud rows and no recent
  legitimate rows.
- After 3 shadow days the comparison on sim-day 118 covered 572,851 payments: agreement 0.9940,
  score PSI 0.000, hold rate 1.05% for v1 and 1.31% for v2, early recall 0.000 and 1.000 on a
  single label. v2 became champion on sim-day 118, 18 days after the drift started.
- Days 118 and 119 had 322,157 decisions for 322,157 payments: none lost, no duplicate, no
  rules-only decision between the models.
- Early recall rose from 0.124 (v1, sim-day 118, 727 labels) to 0.983 (v2, sim-day 130, 479
  labels). The ground-truth structuring recall, information a real bank would not have, rose from
  0.152 (1,555 of 10,229, days 100 to 118) to 0.972 (5,721 of 5,886, days 119 to 130).
- Share of payments held or blocked, rules included, from the decision log: 0.742% on days 85 to
  99, 1.114% on days 100 to 118 (v1, drift) and 0.917% on days 119 to 130 (v2).
- Peak memory: 9.28 GB for the largest host process (`/usr/bin/time -l`). Docker volumes peaked
  at 61.4 GB in samples every 5 minutes.

### Full run, M8 challenger

One full run (`caffeinate -is make bootstrap demo` in a clean clone, `~/railguard-m8-clean4`,
branch `m8-monitoring` at commit 0729937), synthetic data, measured on one laptop (Apple M5 Pro
laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB)), on AC power, nothing else running,
15 Dec 2026:

- `make` exited 0 after 11,159 s, the script after 11,067 s. Its last line was `Demo passed.`
- Generating the world (25,002,012 payments), training v1 as of sim-day 85 (test PR-AUC 0.420
  [0.385, 0.460]), validating it (PASS; WARN on STAB-002, ROB-001, ROB-002 and EXPL-002), and
  replaying and logging days 1 to 84 three days at a time took 4,878 s from the script's start.
  The monitor logged every warm-up payment.
- Each live day took 73 to 107 s, except sim-day 115, which took 2,388 s: the worker trained v2,
  then the validator ran and v2 started its shadow.
- Drift starts on sim-day 100. The first HIGH breach (early recall) came on sim-day 109, 9 days
  later, and opened finding #15 and retrain request #1, which waited for labels.
- The worker released the request on sim-day 115 by the label rule and submitted v2 the same day.
  v2 passed validation with WARN on STAB-001 (0.227), STAB-002, ROB-001, ROB-002 and EXPL-002.
  DATA-002 and DATA-003 allowed 2,085 recent fraud rows and 5,859,874 recent legitimate rows, as
  its training rule declares.
- After 3 shadow days the comparison on sim-day 118 covered 572,851 payments: agreement 0.9949,
  score PSI 0.057, hold rate 1.03% for v1 and 0.67% for v2, early recall NA for both (0 labels).
  v2 became champion on sim-day 118, 18 days after the drift started.
- Days 118 and 119 had 322,157 decisions for 322,157 payments: none lost, no duplicate, no
  rules-only decision between the models.
- Early recall rose from 0.133 (v1, sim-day 118, 727 labels) to 0.261 (v2, sim-day 130, 479
  labels), so full mode's check passed. The ground-truth structuring recall, information a real
  bank would not have, rose from 0.157 (1,608 of 10,229, days 100 to 118) to 0.188 (1,104 of
  5,886, days 119 to 130).
- Peak memory: 9.12 GB for the largest host process (`/usr/bin/time -l`). Docker's disk peaked at
  65 GB used of 98 GB in samples every 5 minutes.

Three earlier full runs failed. At 3a3be98 the scorer fell behind the warm-up replay and Kafka's
1 GiB per-partition cap deleted 4,771,967 payments it hadn't read; the demo now replays the
warm-up 3 days at a time. At 34e1e6b Kafka filled Docker's disk with uncompacted state-store
changelogs; the changelogs now use 64 MiB segments. At 0729937 the laptop ran on battery and slept
on sim-day 95. PROGRESS Open 22 has the details.

### Smoke run, doubled world

One smoke run on the doubled world (`make demo-smoke`), synthetic data, measured on one laptop
(Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB)), at commit 1239d35, on AC
power, 21 Dec 2026:

- The script printed `Demo passed.` after 2,019 s; `make demo-smoke` took 2,090 s.
- v1 (v1 features, as of sim-day 80) passed validation with CAL-001 0.8124 and WARN on STAB-002,
  ROB-001, ROB-002 and EXPL-002.
- Drift began on sim-day 81. The first HIGH breach (early recall) and finding #14 came on 90.
  The worker released the request by labels and submitted v2 on 95. v2 passed validation with
  CAL-001 0.8261 and went to shadow on 95. The shadow comparison over 3 sim-days gave agreement
  0.9714 and score PSI 0.034. v2 became champion on 98.
- Days 98 and 99 had 70,511 decisions for 70,511 payments (v1 30,764, v2 39,747), 0 lost,
  0 duplicates and no rules-only decision between the models.
- Early recall rose from 0.005 (v1, sim-day 98, 1,535 labels) to 0.925 (v2, sim-day 111,
  1,170 labels). Ground-truth structuring recall rose from 0.049 (901 of 18,512, days 81 to 98)
  to 0.929 (11,627 of 12,517, days 99 to 111).

The same run at 2a795fd (23 Dec 2026), with the final scorer, gave the same days. The script took
1,979 s and `make demo-smoke` 2,042 s. Ground-truth structuring recall rose from 0.049 (904 of
18,512) to 0.940 (11,767 of 12,517), and early recall from 0.005 to 0.944. At 0ee7649 (22 Dec 2026),
whose scorer still had the fault described above, structuring recall had risen to 0.932.

### Smoke run, dev-sized world (superseded)


These are smoke-world numbers.

One smoke run (`make demo-smoke`, the profile in "The smoke world" above), synthetic data,
measured on one laptop (Apple M5 Pro laptop, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB)), at
commit 3bccc2f, on AC power:

- The script exited 0 after 1,491 s.
- Generating the world, training and validating v1, and replaying and logging days 1 to 79
  (1,514,921 payments, 4,058 labels) took 472 s from the script's start.
- Each live day from 80 to 110 (15,107 to 30,497 payments) took 12 to 23 s. Days when the
  worker trained a model took longer: 258 s on sim-day 87 (v2, then its validation and shadow)
  and 245 s on sim-day 104 (v3). The last day, 111, took 34 s with the swap-gap check and the
  timeline.
- v1's test recall at `t_hold` was 0.593. The first HIGH breach (early recall) came on sim-day 80,
  the day before the drift. So in the smoke world the first HIGH finding says nothing about the
  drift.
- The worker released the request on sim-day 87 by the 50-label rule and submitted v2 the same
  day. v2 passed validation. DATA-002 and DATA-003 allowed 789 recent fraud rows and 576,046
  recent legitimate rows in train, as its training rule declares.
- After 3 shadow days, the shadow comparison on sim-day 90 covered 3 sim-days: agreement 0.9997,
  score PSI 1.763, early recall NA for both models (0 labels). v2 became champion on sim-day 90.
- The decisions on days 90 and 91 had no lost payment and no duplicate.
- Early recall fell from 0.461 (v1, sim-day 90, 206 labels) to 0.006 (v2, sim-day 111, 798
  labels). The ground-truth structuring recall fell from 0.089 (423 of 4,736, days 81 to 90) to
  0.000 (0 of 10,560, days 91 to 111).
- The worker trained and submitted v3 on sim-day 104. The demo does not validate or promote it.
- This run predates the early-recall check, so it does not show full mode's exit on it.
