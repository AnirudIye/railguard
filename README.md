# Railguard

Railguard is a portfolio project with two halves. The first is a simulated real-time fraud scorer for Canadian instant payments, the bank's first line of defence. The second is a model validation workbench, the second line, which must approve every model version before the scorer will load it. Everything runs on one laptop.

**All data in this project is synthetic.** Railguard has never used real bank data or real customers, and it is not used in production.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/) and Java 21 (Eclipse Temurin). With Colima, keep the repo under your home folder, because Colima only shares that folder with Docker.

```bash
make bootstrap
make demo-m1
```

`make demo-m1` takes about 5 minutes:

1. It generates 2 sim-days of synthetic retail payments.
2. It replays them through Kafka into the Java scorer while decisions print as they arrive.
3. It shows that re-sent payments add no decisions and malformed messages land on the dead-letter topic.

`make e2e` runs the end-to-end count checks on a fresh 3-day world. `make down` stops the stack, and `make reset` also deletes its data.

## Status

Milestones M0 (bootstrap) and M1 (walking skeleton) are done. The scorer applies a single placeholder rule until the fraud model arrives in M4. See [PROGRESS.md](PROGRESS.md) for the build log.
