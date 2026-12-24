# Railguard

**Project page:** [anirudiye.github.io/railguard](https://anirudiye.github.io/railguard/)

[![python](https://github.com/AnirudIye/railguard/actions/workflows/python.yml/badge.svg)](https://github.com/AnirudIye/railguard/actions/workflows/python.yml)
[![java](https://github.com/AnirudIye/railguard/actions/workflows/java.yml/badge.svg)](https://github.com/AnirudIye/railguard/actions/workflows/java.yml)
[![contracts](https://github.com/AnirudIye/railguard/actions/workflows/contracts.yml/badge.svg)](https://github.com/AnirudIye/railguard/actions/workflows/contracts.yml)
[![e2e](https://github.com/AnirudIye/railguard/actions/workflows/e2e.yml/badge.svg)](https://github.com/AnirudIye/railguard/actions/workflows/e2e.yml)

Railguard scores simulated Canadian instant payments for fraud in real time, and it won't load a model until someone other than its developer has validated and approved it.

It has the two halves that a bank keeps apart. The first is a streaming scorer in Java, built on Kafka Streams and ONNX, that computes 25 features for each payment and then allows, holds, or blocks it. The second is a validation workbench in Python that rebuilds the developer's evidence, runs 22 tests, and records every decision in an append-only log. A monitor connects the two: when the scorer catches less of the fraud that people report, it asks for a new model, which has to pass validation and a spell in shadow mode, where it scores payments without deciding them, before it replaces the old one.

**All the payments are synthetic.** They come from a simulator whose fraud follows rules written for this project, so the results show that the pipeline works, not how a model would do on real payments. Railguard is a portfolio project that runs on one laptop. Its workflow is modelled on guideline E-23, in which OSFI, Canada's banking regulator, says what it expects of model risk management. No bank or regulator has reviewed it.

![The first page of a validation report. The result is PASS, with two open findings, and a table compares the model with logistic regression and with rules alone.](assets/validation-report.png)

*The first page of the report that the workbench wrote for the model that `make demo-m3` trains.*

## Results at a glance

| Measure | Result |
| --- | --- |
| Reported fraud caught in the test week | All 234 payments, with the model alone holding 0.39% of traffic. By holding 0.83%, as the four fraud rules do, logistic regression caught 87.6% and the rules 18.4%. |
| A new kind of fraud caught, before and after retraining | 20.0% before, 98.2% after, counting unreported fraud |
| Time from sending a payment to its decision, 99th percentile, at 1,000 payments a second on one laptop | 75 ms on Kafka 4.4.0 (commit 57d83b2). The current version, on Kafka 4.2.2, took 87 ms (commit caef2f8), and one of its three runs missed the 100 ms target, with 101 ms. |
| Decisions lost or repeated when the scorer is killed mid-run | 0 of 57,064 |
| Live features that differ from the Python reference's | 0 of 50,000 payments sent in order, and 0 of 50,000 sent over six partitions |

[Results](#results) has the conditions behind each number, and [Known limits](#known-limits) says what Railguard doesn't do well.

## How it works

```mermaid
flowchart TB
    subgraph live["Live payments, over Kafka"]
        direction LR
        sim["rg-sim<br>synthetic payments"] -->|pacs.008 XML| scorer["Scorer<br>Kafka Streams, ONNX"]
        scorer -->|decisions| monitor["rg-monitor<br>drift and recall"]
    end
    subgraph models["Model life cycle, in the inventory"]
        direction LR
        train["rg-train<br>the developer"] -->|submit| workbench["rg-wb<br>the validator"]
        workbench -->|approve, promote| api["registry-api<br>approved models only"]
    end
    live -->|retrain requests| models
    models -->|models| live
```

| Component | What it does |
| --- | --- |
| `rg-sim` | Generates accounts and payments with four kinds of fraud (account takeover, authorized push payment scams, mule rings, and structuring), and fraud reports that arrive late or never. Sends the payments to Kafka as ISO 20022 pacs.008 messages. |
| Scorer | Checks each message against the pacs.008 schema, drops duplicates, computes the features, scores the payment, and applies four fraud rules. Gives up to three reasons for a payment it holds or blocks. With no approved model, it decides by rules alone and holds every payment of $3,000 or more. |
| `rg-monitor` | Logs decisions and fraud reports, and checks each simulated day for drift and falling recall. |
| `rg-train` | Trains, calibrates, and exports a gradient-boosted model, with two baselines to beat. |
| `rg-wb` | Validates, approves, promotes, and retires models. |
| `registry-api` | Gives the scorer only the models that the workbench approved and promoted. |

### How a model reaches the scorer

1. The developer trains a model and submits it to the inventory.
2. The validator runs `rg-wb validate`, which rebuilds the dataset, recomputes every number the developer reported, runs the tests, and writes a report.
3. The validator approves or rejects the version. The workbench refuses developers who try to validate or approve their own model.
4. The approved version runs in shadow mode for three simulated days: it scores live payments but doesn't decide them.
5. The validator compares it with the current model and promotes it. The scorer checks the file's hash and 100 known scores, then switches models without stopping.

A first model has nothing to be compared with, so it skips step 4.

## Get started

You need Docker, [uv](https://docs.astral.sh/uv/), and Java 21. Railguard was built on macOS with 24 GB of memory, of which Docker had 10. CI runs the tests on Linux, but `make demo`, `make demo-smoke`, and the Kubernetes targets don't run there as they are, because they use macOS's `caffeinate` and Homebrew. If you use Colima, keep the clone in your home folder. For PDF validation reports, also install pango (`brew install pango`).

The stack uses ports 3000, 5432, 8080, 8081, 8333, 9090, 9091, 9094, and 9102, and only the machine it runs on can reach them.

```bash
make bootstrap
make up
make demo-m2
```

`make bootstrap` installs the Python workspace and copies `.env.example` to `.env`. `make up` builds and starts the stack, and `make down` stops it and keeps its data. Grafana is at http://127.0.0.1:3000, with the user name and password from `.env`.

### Demos

| Command | What it shows | Time |
| --- | --- | --- |
| `make demo-m2` | A 30-day world, its data report, and the rules-only baseline | 2 minutes |
| `make demo-m3` | Training on the 130-day world, both baselines, and the ONNX export | 10 minutes |
| `make demo-m4` | The model scoring live payments | 10 minutes |
| `make demo-m5` | Validation, a refused self-approval, approval, and the audit trail | 9 minutes |
| `make demo-m6` | Shadow mode, a model switch under load, and a tampered model refused | 28 minutes |
| `make demo-smoke` | The whole drift story on a small world | about 35 minutes |
| `make demo` | The whole drift story on the full world | 2.9 hours |

The times are from the laptop described under [Results](#results), with the packages and container images already downloaded and the demos run in this order. For `make demo`, plug the laptop in and leave 70 GB of Docker's disk free. After `make demo-m3`, the next three demos reuse the model it trained. Without one, they train it themselves first. Except for `make demo-m3`, every demo in the table empties the model inventory first: all the models, reports, approvals, and the audit log. The last three empty Kafka too. To keep your own, run the demo on a separate stack:

```bash
make down
COMPOSE_PROJECT_NAME=railguard-lab RG_REPORTS_DIR=data/lab-reports make demo-m5
COMPOSE_PROJECT_NAME=railguard-lab make reset
make up
```

The third command deletes the separate stack with its data. Without the variable, `make reset` deletes yours.

`make demo-m4` and `make demo-m6` replay the first days of a new world. No account has any history there, so the scorer holds far more payments than in the results below, for example 9% on day 7.

### Tests

`make check` runs the linters and type checks, and `make test` runs the unit and integration tests. `make e2e` and `make e2e-kill` test the running stack, and both empty the model inventory first. `make load` runs the logged benchmarks ([bench/README.md](bench/README.md)). It empties Kafka, adds its results to the repository, and takes 2.5 hours on AC power, with 55 GB of Docker's disk free.

### Kubernetes

The same services run on a local kind cluster from a Helm chart. You also need kind, kubectl, and Helm 3 (`brew install kind kubernetes-cli helm@3`).

```bash
make down
make k8s-demo
make k8s-down
```

`make k8s-demo` replays about 145,000 payments at 1,000 a second, replaces both scorers one at a time partway through, and fails if any decision is lost or made twice. The new scorers run the same image under another tag, so this tests the rollout, not an upgrade. `make k8s-down` deletes the cluster and its data.

## Results

Everything here is on synthetic data. The performance numbers come from one Apple M5 Pro laptop (15 cores, 24 GB) that runs Docker in a Colima virtual machine with 8 CPUs and 10 GiB, and say nothing about production hardware. Each result names the commit it was measured at, and [PROGRESS.md](PROGRESS.md) has the full log.

### Fraud detection

`make demo-m3` trains the model as of simulated day 85. Fraud reports arrive late, so it learns only from payments that are at least 30 days old. The test covers the last week of those, days 49 to 55: 1,388,624 payments, 234 of them reported as fraud (commit 1afad34, in a world of 105,200 accounts and 25,002,012 payments). PR-AUC is the area under the precision-recall curve, where random guessing would score about 0.0002. Brackets hold 95% intervals, from resampling the week's seven days.

| Model | PR-AUC | Recall | Value caught | Precision | Payments held |
| --- | --- | --- | --- | --- | --- |
| Gradient-boosted trees | 0.411 [0.387, 0.444] | 100.0% | 100.0% | 4.4% [2.1, 6.0] | 0.39% |
| Logistic regression | 0.091 [0.019, 0.170] | 75.6% [50.0, 90.8] | 62.8% [44.5, 86.4] | 6.5% [2.2, 11.0] | 0.20% |
| The four fraud rules | 0.0008 [0.0001, 0.0141] | 18.4% [2.5, 33.0] | 16.1% [0.4, 40.7] | 0.4% [0.1, 4.7] | 0.83% |

Each row is one model alone. The first two hold every payment whose score reaches a threshold, which is set so that they held at most 0.5% of the week before the test week. This model never blocks a payment, because blocking needs 90% precision and no score reached it. The live scorer applies the rules as well, so it holds more than its model alone. With the drift demo's first model, it held 0.75% of payments on days 85 to 99, when the four fraud rules alone would have held 0.31%.

The 100% comes from one simulated week and one random seed, and it has no interval because there was no miss to resample. With the next seed, which `make demo-m6` trains, the model caught 98.7% [97.7, 100.0] of the same week's fraud (commit 1afad34). An earlier model, tested on a shorter world, caught 95.7% [87.8, 98.0] (commit 0d52bdf).

The simulator also knows about the 327 fraud payments of that week that nobody had reported by day 85. Counting those too, the model caught 99.5% of 561. Its lead comes partly from the simulator: 525 of the 561 are mule-ring transfers, and mules in this world move money on within 90 minutes. Over its 130 days, the world has four kinds of fraud:

| Kind of fraud | Payments | Ever reported |
| --- | --- | --- |
| Structuring, from day 100 | 16,115 | 50.2% |
| Mule rings, up to day 101 | 13,473 | 49.6% |
| Account takeover | 710 | 91.1% |
| Authorized push payment scams | 340 | 71.8% |

### The drift demo

On day 100, two new mule rings take over from the simulator's old ones. They use structuring, which means that they split the money into payments just under the amount that a rule would hold. The first model has never seen that pattern. `make demo` runs what follows from start to finish without help (commit a5e0e99):

| Day | What happens |
| --- | --- |
| 100 | Structuring starts. |
| 110 | The monitor opens its first finding of high severity, because recall on reported fraud has fallen. |
| 116 | Enough fraud reports have arrived, so a second model is trained, passes validation, and goes into shadow mode. |
| 119 | The second model replaces the first. No decision is lost or repeated across the switch. |

The scorer caught 20.0% of the structuring payments from day 100 to day 119, and 98.2% from day 120 to day 130. Those figures count every such payment, reported or not. A bank could count only reported fraud. Over reported fraud of every type, on payments 7 to 13 days old that the model itself decided, the monitor saw 17.2% for the first model on its last day and 98.5% for the second on day 130.

On the three shadow days, the second model would have held or blocked 1.32% of payments, rules included, and the first model held 1.06%. The difference is the new pattern. Both stopped almost the same number of legitimate payments (5,426 and 5,445), but the second model caught 1,467 structuring payments and the first caught 118.

The share held or blocked then fell from 1.13% on days 100 to 119 to 0.90% after the switch, because the rules hold thousands of salaries on big paydays. Days 100 to 119 had five of those, and days 120 to 130 had one. Without them, the share rose from 0.59% to 0.78%. The second model also blocked 3,631 payments outright, all of them fraud. The first model never reached the precision that blocking needs.

The world was tuned for this demo. Its new rings carry the smallest of the volumes tried that the monitor caught by day 110 in a dry run, so the demo shows that the loop works, not how soon it would notice a real change. The second model also learned from reported payments of the same two rings, so the 98.2% doesn't say how it would do on new ones. A script plays the validator, and it promotes the second model whatever the comparison shows.

Retraining alone wasn't enough. The first model uses the project's first set of features, and in an earlier run that retrained on the same set, recall on structuring only rose from 15.7% to 18.8% (commit 0729937). That retraining also had to count every recent unreported payment as legitimate, thousands of structuring payments among them. The second model now uses a revised set that caps account ages, as `make demo-m3` does, so its training can leave those payments out.

### Latency and throughput

`make load` sends payments to the scorer at a steady rate for 10 minutes and times each one from the moment it's sent until its decision arrives. The runs in the table were on Kafka 4.4.0. The project has gone back to 4.2.2 since then ([Known limits](#known-limits) says why), and the figures for that version come after the table.

The runs used the full world, with a promoted model deciding, which `make load` doesn't set up itself. One scorer with three threads read six partitions from a single broker, and the payments were evenly spaced. The six runs covered the world's first 17 days, starting from an empty state. Each rate runs three times (profiles `steady-500` and `steady-1000`, commit 57d83b2). The table shows the run with the middle 99th percentile, and the last column counts all three.

| Payments a second | Median | 95th percentile | 99th percentile | 99th percentile, decision alone | Lost or repeated |
| --- | --- | --- | --- | --- | --- |
| 500 | 57 ms | 85 ms | 107 ms | 0.2 ms | 0 of 900,000 |
| 1,000 | 45 ms | 61 ms | 75 ms | 0.2 ms | 0 of 1,800,000 |

The targets are 100 ms for the 99th percentile at 1,000 payments a second, and 5 ms for the decision alone, which runs from a payment's features to its decision. Every run on 4.4.0 met both. The three at 1,000 a second gave 72, 75, and 77 ms. In the middle one, one payment in a thousand took more than 176 ms, and the slowest took 372.

On Kafka 4.2.2, which the project runs now, the same test gave a 99th percentile of 87 ms at 1,000 payments a second and 134 ms at 500 (commit caef2f8). Its three runs at 1,000 gave 76, 87, and 101 ms, so one of them missed the target, and those at 500 gave 111, 134, and 221. None of its 2,700,000 payments was lost or decided twice. The two tests don't show which version of Kafka is faster. Other programs kept the laptop busier during the second one, and the deployed model and some of the scorer's code had changed. The busier laptop doesn't explain it all, because the busiest of the three runs at 1,000 was the fastest ([PROGRESS.md](PROGRESS.md), 24 December 2026).

A second test, the profile `step`, starts at 250 payments a second and adds 250 every two minutes until the 99th percentile passes 250 ms, which is 2.5 times the target. On both versions, the scorer passed at 3,250 a second in two of its three runs. The third run passed at 3,000 on 4.4.0. On 4.2.2 it got no further than 1,750, because the 99th percentile at 2,000 was 802 ms. Those two third runs sent different days of the simulated world. None of the 9,033,216 payments on 4.4.0 (commits 57d83b2 and 295fb0c) or the 7,382,784 on 4.2.2 (commit caef2f8) was lost or decided twice.

An earlier version of the scorer took 341 ms at 1,000 a second (commit 97cb5df, on Kafka 4.4.0), because each payment waited 100 ms at two points in case an earlier one was still on its way. The scorer now tracks how far each of its tasks has read, so it knows when nothing earlier can arrive.

### Correctness

`make e2e` sent 56,645 payments, then 566 duplicates and 56 malformed messages. Every payment got exactly one decision, and every malformed message went to the dead-letter topic, which keeps what the scorer can't read. `make e2e-kill` stopped the scorer with SIGKILL partway through 57,064 payments and started it again five seconds later. No decision was lost or repeated. Decisions paused for 18 seconds, because Kafka waits 10 seconds before it gives up on a missing scorer.

On the kind cluster, replacing both scorers one at a time during 145,131 payments lost and repeated nothing either, with a pause of 2.1 seconds. Killing one of two scorers holds up the other one too: for 15 seconds on the cluster, and for 12 outside it. The runs on the cluster used commit 7b0ffd3 and the others 4ee71a9, all with Kafka 4.2.2.

Kafka can also be the part that stops. In 54 runs it was frozen for 5 seconds to 5.5 minutes, or killed and started again, while the scorer worked through 3,394 payments. Each time, every payment got one decision, with the right features. In the 46 runs that were timed, the scorer had caught up within 31 seconds of Kafka's return (commits 257a907 and 4ee71a9). On the whole stack, four outages of 30 to 90 seconds, each in the middle of about 57,000 payments, lost and repeated nothing either. An earlier version of the scorer often stopped when Kafka was away for more than 10 seconds, and could lose payments for good after more than a minute.

The live features also match a separate Python reference, which the training code is tested against too. `make parity` runs 50,000 payments through the scorer's code in order, without Kafka, and none of the 25 features differ (commit 4ee71a9). On the running stack, with six partitions, the scorer can meet payments out of order, so it holds each one until nothing earlier can still be on its way, or until a time limit passes. Nine comparisons of 50,000 payments there found no wrong feature (commits e964ec3, 5d4715a, and 5276c11). Neither did the tests that restarted or killed the scorer partway through, or sent all 50,000 at once (two runs each, commits 723b221 and 4ee71a9).

### Reason codes

To explain a held payment, the scorer scores it again with one feature at a time set to a typical legitimate value, and names the features that raised the score most. The workbench compares those reasons with SHAP, a standard but slower way to explain a score. On 2,000 held test payments, 98.9% of the reasons given were also among SHAP's top three, and no payment went without one (commit 1afad34). That figure is easy to reach: giving every payment the same reason, `QUIET_PAYEE` (the payee rarely receives money), would score 99.45%. The overlap between the two lists, which also counts the reasons that the scorer missed, is 88.1%. The method was chosen while looking at this same test week, so these aren't blind results.

## Known limits

- The simulator's fraud is simpler than real fraud, so none of the detection results predict how a model would do at a bank.
- About one in 23 payments that the model holds is reported fraud. The rest would be reviews of legitimate payments, or of fraud that nobody reported.
- The model passed validation with two warnings still open ([PROGRESS.md](PROGRESS.md), Open 13). A risky word in a payment's message raises its score sharply. Adding one to every test payment would change nearly 15 times as many decisions as there were holds, though only about two payments in 100,000 have one. And for four features, the score moves on average the opposite way from what was expected. Two of them matter most to the model: how many people paid the payee that day, and the amount.
- The monitor asks for a new model only once fraud reports show the loss. In the drift demo that took 10 simulated days, and the new model took over after 19. The monitor's check on the model's scores never reached its limit there. Its check on the features was over its limit on all 35 days that the first model was live, 15 of them before the new fraud began, because some features grow with the age of the simulated world and others differ at weekends. Those findings don't start a retraining.
- The scorer expects each Kafka partition's payments in time order, as the simulator sends them. With several senders, a late payment could get wrong features.
- The latency target is met over 10 minutes at 1,000 payments a second by the middle of three runs, but not everywhere. On Kafka 4.2.2, which the project runs now, one of those three runs missed it by 1 ms. The step test's two-minute stretches at that rate gave 72 to 113 ms on 4.4.0 and 82 to 111 ms on 4.2.2. Slower rates miss it on both versions, because a payment waits until all of the scorer's tasks have read past it, and that takes longer when payments are further apart. At 500 a second the 99th percentile was 107 ms on 4.4.0 and 134 ms on 4.2.2. In the step test's two minutes at 250, the slowest rate measured, it was 135 to 147 ms on 4.4.0 and 135 to 236 ms on 4.2.2. (The runs on 4.4.0 are from commits 57d83b2 and 295fb0c, and those on 4.2.2 from caef2f8.) A busy laptop is worse: with an Android emulator running beside the scorer, the 99th percentile once reached 15 seconds (commit e964ec3, on Kafka 4.4.0).
- When a scorer dies, payments wait 10 to 20 seconds for a decision, which is long for an instant payment, and nothing decides them in the meantime.
- While Kafka doesn't answer, nothing is decided, and the scorer's health check still says it's up. The same happens if a topic that it writes to is missing.
- The stack stays on Kafka 4.2.2, because Kafka 4.3 and 4.4 have a fault ([KAFKA-20734](https://issues.apache.org/jira/browse/KAFKA-20734)). On 4.4.0, one freeze of 30 seconds made the scorer hang, and two of 40,931 payments were decided twice.
- Kafka runs as one broker with one copy of each topic, so the latencies include no replication, and nothing here shows what happens when a broker is lost. The runs also don't show how latency changes as the scorer's state grows.
- The kind cluster runs the rules without a model, and it has no Prometheus or Grafana.
- An identity is a name on the command line, and nothing checks who typed it. Kafka, `registry-api`, and the scorer accept any caller on the laptop. One person played every role in this project.

## A second model, on real loan data

The workbench also validates `credit_default`, a mortgage default model at a lower risk tier. It never scores live. It's trained on Freddie Mac's public loan sample, the only real data in the project. You have to download the files yourself, because Freddie Mac asks for a sign-in and for its terms to be accepted. Get the yearly sample files, `sample_1999.zip` to `sample_2024.zip`, from the [Single-Family Loan-Level Dataset](https://www.freddiemac.com/research/datasets/sf-loanlevel-dataset) and put them in `data/freddie/raw`. Then `make demo-m10` trains and validates the model. This README leaves out its results, including whether the model passed. [PROGRESS.md](PROGRESS.md) has them.

## Repository layout

| Path | Contents |
| --- | --- |
| `java/scorer` | The scorer: Spring Boot, Kafka Streams, and ONNX Runtime |
| `py` | The Python workspace: simulator, features, training, workbench, monitor, and registry API |
| `contracts` | JSON schemas, the pacs.008 schema, features, rules, reason codes, and samples that both languages test against |
| `deploy` | Docker Compose, the Helm chart, and the kind cluster |
| `sim/configs` | The simulated worlds |
| `scripts`, `bench` | Demos, end-to-end tests, load tests, and their results |
| `site` | The project's web page, [published here](https://anirudiye.github.io/railguard/). In that folder, `npm ci` and then `npm run dev` starts it |

## Documentation

- [RAILGUARD_SPEC.md](RAILGUARD_SPEC.md) is the specification the project was built to.
- [PROGRESS.md](PROGRESS.md) is the build log: what was done, measured, and left open.
- [bench/README.md](bench/README.md) has every logged load test.

Comments in the code cite design notes and plans by number, such as ADR-018 or plan D5. Those aren't in this repository.

## Licence and data

The code is under the [MIT licence](LICENSE), except for what others made: SWIFT's pacs.008 schema has its own [terms](contracts/iso20022/README.md#licence), the Gradle wrapper is under the Apache License 2.0, and the React Bits components in `site/src/reactbits` have [their own licence](site/src/reactbits/LICENSE.md). The repository holds no loan data and no model trained on it.
