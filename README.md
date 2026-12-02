# Railguard

Railguard is a portfolio project with two halves. The first is a simulated real-time fraud scorer for Canadian instant payments, the bank's first line of defence. The second is a model validation workbench, the second line, which must approve every model version before the scorer will load it. Everything runs on one laptop.

**All data in this project is synthetic.** Railguard has never used real bank data or real customers, and it is not used in production.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/) and Java 21 (Eclipse Temurin). With Colima, keep the repo under your home folder, because Colima only shares that folder with Docker.

```bash
make bootstrap
make demo-m2
```

`make demo-m2` takes about a minute once the Docker images are pulled:

1. It generates a 30-day synthetic world of 10,000 retail and business accounts, with account takeover, APP scams and mule rings injected, and fraud reports that arrive late or never.
2. It writes the data report (`report.html`) and opens it.
3. It prints the rules-only baseline (rules R001 to R004) on payments whose labels have had 30 days to arrive. Next to it, and labelled as ground truth, it prints what those labels miss.
4. It replays two sim-days of payments and fraud reports through Kafka into the Java scorer and checks that every payment gets a decision.

`make demo-m3` trains the fraud model and needs no Docker. It generates the full 120-day world (about 23 million payments; skipped if `data/runs/full` already matches `sim/configs/full.yaml`), then runs `rg-train run` as of sim-day 85. That builds the dataset from payments whose labels have had 30 days to arrive, runs a seeded 30-trial search, calibrates the model and sets its hold and block thresholds on the validation days, scores both baselines, and evaluates all three on the test days. It exports the model to ONNX, checks that onnxruntime and scikit-learn agree within 1e-5, writes everything to a new `artifacts/v<N>/` and opens the evaluation report. It takes about 7 minutes and 9 GB of memory once the world exists. `make train` does the same without opening the report.

`make demo-m1` replays two sim-days at 600x while decisions print as they arrive, then shows that re-sent payments add no decisions and malformed messages land on the dead-letter topic. `make e2e` runs the end-to-end count checks on a fresh 3-day world. `make down` stops the stack, and `make reset` also deletes its data.

## Status

Milestones M0 (bootstrap), M1 (walking skeleton), M2 (realistic synthetic world) and M3 (fraud model v1, offline) are done. The scorer still decides with rules only: a placeholder rule until the model is wired in during M4, and the R005 fail-safe, which holds every payment of $3,000 or more while no model is loaded.

Model v1 results, out-of-time on the test days (sim-days 49 to 55) of the synthetic full world, with 95% day-block bootstrap intervals:

| Model | PR-AUC | Recall at its hold threshold | Precision | Hold rate |
| --- | --- | --- | --- | --- |
| Gradient-boosted trees (champion) | 0.440 [0.319, 0.487] | 95.7% | 13.7% | 0.21% |
| Logistic regression | 0.096 [0.018, 0.219] | 80.8% | 9.0% | 0.27% |
| Rules only (R001 to R004) | 0.0005 [0.0001, 0.004] | 7.4% | 0.24% | 0.92% |

These are results on synthetic data, and the fraud follows the simulator's injectors. Most fraud in the test days is mule-ring forwarding (893 of 948 true fraud payments), which in this world moves money within minutes of receiving it, so a model can learn it far more easily than real fraud. The numbers show the pipeline works and that the champion beats both baselines on the same days; they say nothing about performance on real payments. [ADR-006](docs/adr/006-synthetic-data-only.md) explains why all data is synthetic and what that limits. See [PROGRESS.md](PROGRESS.md) for the build log.
