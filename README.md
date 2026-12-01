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

`make demo-m1` replays two sim-days at 600x while decisions print as they arrive, then shows that re-sent payments add no decisions and malformed messages land on the dead-letter topic. `make e2e` runs the end-to-end count checks on a fresh 3-day world. `make down` stops the stack, and `make reset` also deletes its data.

## Status

Milestones M0 (bootstrap), M1 (walking skeleton) and M2 (realistic synthetic world) are done. The scorer still decides with rules only: a placeholder rule until the fraud model arrives in M4, and the R005 fail-safe, which holds every payment of $3,000 or more while no model is loaded. [ADR-006](docs/adr/006-synthetic-data-only.md) explains why all data is synthetic and what that limits. See [PROGRESS.md](PROGRESS.md) for the build log.
