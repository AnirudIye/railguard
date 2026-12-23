# Runbook

How to start, stop and reset Railguard on the compose stack and on kind, and how to fix the failures this project has already hit. Run every command from the repo root. The payments data is synthetic. `make demo-m10` uses Freddie Mac loan data that you download yourself.

## Before you start

- Docker comes from Colima on this laptop. If `docker ps` fails, run `colima start`.
- Keep the clone under your home folder, because Colima shares only `$HOME` with Docker.
- Run `make bootstrap` once per clone. It installs the Python workspace and copies `.env.example` to `.env`, which every service reads.
- Plug the laptop in for anything longer than a few minutes; see [The laptop sleeps on battery](#the-laptop-sleeps-on-battery).
- The compose stack and the kind cluster can't run at the same time: both need most of the VM's 9.7 GiB and both publish Kafka on `127.0.0.1:9094`. Stop one before you start the other.

## Compose

### Start and stop the stack

```bash
make up
```

`make up` builds the scorer jar, starts Postgres, migrates the model inventory from the host with `rg-wb db upgrade`, then starts every other service and waits until each reports healthy. The scorer is healthy only when its readiness endpoint answers UP: Kafka Streams is RUNNING and it has settled on a champion model or rules-only mode.

```bash
make down
```

`make down` stops and removes the containers and keeps every volume, so the next `make up` finds the same inventory, topics and scorer state.

### Reset data

Each reset deletes Docker volumes of compose project `railguard`, without asking. Every clone on this laptop shares that project, so a reset in one clone empties the stack of all of them. To keep your data, [use a separate stack](#use-a-separate-stack). Run `make up` after any reset.

| Command | Deletes | Keeps |
| --- | --- | --- |
| `make inventory-reset` | `railguard_postgres-data` and `railguard_objectstore-data`: every model, validation report, approval, finding, monitoring row and the audit log. It also removes the `scorer` and `registry-api` containers, so neither keeps a champion or a connection from the old inventory. | Kafka's topics and the scorer's state |
| `make kafka-reset` | `railguard_kafka-data` and `railguard_scorer-state`: every topic and the scorer's local state stores. A replay regenerates both. | The inventory, so the champion stays deployed |
| `make reset` | Every volume of the project (`docker compose down -v`): the four above plus `prometheus-data` and `grafana-data` | Nothing |

Several targets reset on their own. `make e2e`, `make e2e-kill`, `make demo-m2`, `make demo-m4`, and `make demo-m5` empty the inventory first; `make demo-m6` empties the inventory and Kafka; `make load` empties Kafka; `make demo` and `make demo-smoke` empty both.

### Use a separate stack

Set `COMPOSE_PROJECT_NAME` to give a command its own containers and volumes, so that a demo or test that empties the inventory leaves yours alone. Both stacks use the same ports, so stop yours first.

Don't do this in a checkout from before commit 7889149. Its resets delete the `railguard` volumes whatever name you give, so they would empty your own inventory.

```bash
make down
COMPOSE_PROJECT_NAME=railguard-lab RG_REPORTS_DIR=data/lab-reports make demo-m5
COMPOSE_PROJECT_NAME=railguard-lab make reset
make up
```

The third command deletes the separate stack and its volumes. Without the variable, it deletes yours.

The two stacks still share the folders `artifacts/`, `data/runs/` and `reports/`. A new inventory numbers its validation runs from 1 again, so it would write over older reports of the same version. `RG_REPORTS_DIR` sends its reports to another folder.

### Run the demos and tests

[README.md](../README.md) lists every demo. The long ones:

| Command | Time on this laptop | Notes |
| --- | --- | --- |
| `make e2e` | about 3 minutes, and up to 10 when the images have to be built | Count checks on a fresh 3-day world, then the approval gate |
| `make e2e-kill` | the same | Kills the scorer mid-replay and checks for lost or duplicate decisions |
| `caffeinate -i make load` | about 2.5 hours at 57d83b2 | The logged load profiles; refuses to start on battery, and needs 55 GB of Docker's disk free ([bench/README.md](../bench/README.md)) |
| `make demo-m10` | about 5 minutes (Apple M5 Pro) | The batch credit model at Tier 2; needs the Freddie Mac files in `data/freddie/raw/` and deletes nothing |
| `make demo-smoke` | 35 to 45 minutes (2,090 s at 1239d35, 2,538 s at 0ee7649) | The drift story on a small world |
| `caffeinate -is make demo` | 2 hours 53 minutes at a5e0e99 | The full drift story; needs 70 GB of Docker's disk free, or 55 GB with half of Kafka's default limit ("The disk fills with changelogs", below) ([demo-script.md](demo-script.md)) |

## Kind

The cluster runs the same images as compose from the Helm chart `deploy/helm/railguard`, on a kind cluster with one control plane and one worker ([ADR-015](adr/015-kubernetes.md)). It needs kind, kubectl and Helm 3. The scripts call Helm as `$(brew --prefix helm@3)/bin/helm`, because Homebrew's plain `helm` is Helm 4.

### Start the cluster

```bash
make down
make k8s-up
```

`make k8s-up` refuses to start while any compose container runs. On the first run it creates the cluster `railguard` from `deploy/kind/cluster.yaml`, builds the four Railguard images and loads them and the upstream images into the worker node, so no pod pulls from Docker Hub. It then installs the chart's infrastructure (Kafka, Postgres, SeaweedFS and their hook jobs), migrates the inventory from the host through `kubectl port-forward svc/postgres 15432:5432`, and upgrades the release with the applications. Don't install the chart in one step with the applications on: `kafka-topics` is a post-install hook, so `helm install --wait` waits for a scorer that can't become Ready without its topics. It took 142 s from no cluster on this laptop (ADR-015, branch commit 4404fdb, measured while stray processes held most of the CPU, so an upper figure).

Run again on a running cluster, `make k8s-up` rebuilds and reloads the images and changes no pod; it took 46 to 47 s. The rebuilt images keep the tags `k8s-1` and `k8s-2`, so the running pods keep the old code, and the next pod restart (a liveness failure, an eviction) starts the new code. After a code change, run `make k8s-down` before `make k8s-up`, or the two scorer pods can run different code. A scorer from before [ADR-018](adr/018-release-on-progress.md) stops when it reads a newer one's progress records. Everything lives in the namespace `railguard` and the kubectl context `kind-railguard`:

```bash
kubectl --context kind-railguard -n railguard get pods
```

The host reaches Kafka on `127.0.0.1:9094`, as with compose, so `rg-sim` and `rg-load` work unchanged. The cluster has no Prometheus or Grafana.

### Run the rolling-update demo

```bash
make k8s-demo
```

`make k8s-demo` (alias `make demo-m9`) runs `make k8s-up`, generates a dev world with a fresh seed, and replays days 1 to 8 (about 145,000 payments) at 1,000 a second. 20 s in, it rolls the scorer to its other image tag (`k8s-1` and `k8s-2` are the same image) and waits for the rollout to finish. It fails unless a rollout happened while the replay ran, no scorer pod restarted, and no decision was lost or duplicated. It takes about 4 minutes on a running cluster and about 6 from no cluster (346 s at 01eb125). Set `K8S_DEMO_SEED` to replay a known world and `K8S_DEMO_DAYS` to change the length; a replay shorter than the rollout fails on purpose.

### Stop and delete the cluster

```bash
make k8s-down
```

`make k8s-down` deletes the cluster and every volume in it: Kafka's topics, the inventory in Postgres and the object store. There is no stop that keeps the data. Run `make up` afterwards to go back to compose.

### Turn on the trainer worker

The chart renders the trainer worker but leaves it off (`trainerWorker.enabled: false`), and no demo turns it on. The steps below follow from the chart and haven't been run. Full-world training needs more memory than the VM has even under compose ([ADR-011](adr/011-postgres-retrain-queue.md)), so expect to train only on a smaller world.

The worker reads worlds from `/railguard/data/runs` and writes models to `/railguard/artifacts`. Those `hostPath` volumes are paths on the kind worker node, not on the Mac, so the node must mount them from the host:

1. Add `extraMounts` to the worker node in `deploy/kind/cluster.yaml`, with this clone's absolute paths, which must be under `$HOME` for Colima to share them:

   ```yaml
   extraMounts:
     - hostPath: /Users/<you>/railguard/data/runs
       containerPath: /railguard/data/runs
       readOnly: true
     - hostPath: /Users/<you>/railguard/artifacts
       containerPath: /railguard/artifacts
   ```

2. Recreate the cluster, because kind reads mounts only when it creates a node: `make k8s-down`, then `make k8s-up`.

3. Generate a world small enough to train in the VM, for example the smoke world in `data/runs/demo-smoke` (`make demo-smoke` writes it). The worker's runs volume has `type: Directory`, so its pod doesn't start until the folder exists.

4. Turn the worker on:

   ```bash
   "$(brew --prefix helm@3)/bin/helm" --kube-context kind-railguard -n railguard \
     upgrade railguard deploy/helm/railguard --reuse-values --set trainerWorker.enabled=true \
     --set trainerWorker.run=demo-smoke --wait
   ```

`trainerWorker.run` names the folder under `data/runs`. `make k8s-up` upgrades the release from the chart's defaults plus `.env`'s credentials, not with `--reuse-values`, so a rerun of `make k8s-up` or `make k8s-demo` turns the worker off again. Repeat step 4 after either.

## Common failures

Each failure below happened at least once on this laptop, except the inotify one, which the M9 plan expects but nobody has seen.

### A clone outside the home folder

- Symptom: containers start but can't see files from the repo, or a bind mount comes up empty.
- Cause: Colima shares only `$HOME` with the Docker VM.
- Fix: clone under `/Users/<you>`.
- Reference: PROGRESS Open 1.

### Kafka deletes records before the scorer reads them

- Symptom: after a large replay, `rg-load collect` reports lost payments, and the scorer is far behind on `scorer.hop1.v1`.
- Cause: simulation topics keep data by size, 1 GiB per partition (`retention.bytes` in `.env`), because their record timestamps are simulated event times. A replay that outruns the scorer pushes old segments past the cap before hop 1 reads them. The full demo's first run lost 4,771,967 of 16,069,859 payments this way.
- Fix: replay in chunks the scorer can keep up with, as `scripts/demo.py` does with its paced warm-up (three sim-days at a time). Don't raise the cap without checking disk space.
- Reference: PROGRESS Open 22, [ADR-002](adr/002-json-on-kafka.md), [ADR-011](adr/011-postgres-retrain-queue.md).

### The disk fills with changelogs

- Symptom: Kafka stops with "No space left on device".
- Cause: Kafka never compacts the segment it's writing. At Kafka's default 1 GiB segment, most changelog partitions were one uncompacted segment, and a full replay's changelogs took about 40 GB of Colima's 98 GB disk.
- Fix: the scorer's changelogs now use 64 MiB segments and 1-hour tombstone retention (`ScorerTopology.CHANGELOG_CONFIG`), but Streams applies those settings only when it creates a changelog. On a stack older than that change, run `make kafka-reset`, then `make up`. A full demo needs about 61 GB of Docker volume. With `SIM_TOPIC_RETENTION_BYTES=536870912` in `.env` before `make up`, half the default, it used about 50 GB (a5e0e99). Don't go much lower: Kafka deletes payments that the scorer hasn't read once a partition holds more than the limit, and three days of the full world take about 170 MB of a hop partition.
- Reference: PROGRESS Open 22, [ADR-002](adr/002-json-on-kafka.md).

### The laptop sleeps on battery

- Symptom: a long run stalls for minutes or stops partway. Postgres test fixtures once took 300 to 1,025 s, and one full-demo run stopped on sim-day 95.
- Cause: on battery, macOS sleeps the laptop, which pauses the Colima VM.
- Fix: plug in and run long targets under `caffeinate -i` (`caffeinate -is` for the full demo). Check the power source with `pmset -g batt`. `rg-load run` refuses to start on battery.
- Reference: PROGRESS M5 entry, PROGRESS M8 entry, [ADR-013](adr/013-load-measurement.md).

### Features are wrong after an upgrade

- Symptom: after you move from a commit before 38e62e2 in the middle of a replay, features that look at a payee's money in, such as `dbt_in_sum_log_1h`, are wrong, most of them for the next simulated day.
- Cause: the newer scorer expects records that the older one didn't send for the payments it was still working on. No decision is lost or repeated.
- Fix: stop the replay and wait until every payment has a decision before you start the newer scorer. If it already happened, run `make kafka-reset`, then `make up`, and replay from the start.
- Reference: [ADR-018](adr/018-release-on-progress.md).

### No PDF validation report

- Symptom: `rg-wb validate` writes `report.html` but no `report.pdf`, or importing WeasyPrint raises `OSError`.
- Cause: WeasyPrint needs pango, and uv finds Homebrew's libraries only through `UV_ENV_FILE`.
- Fix: `brew install pango`, then run `rg-wb` through `make`, which sets `UV_ENV_FILE=deploy/macos-uv.env` on macOS, or set that variable yourself. A bare `uv run` still writes HTML only.
- Reference: PROGRESS Open 11, [ADR-001](adr/001-monorepo.md).

### A version stays in validation

- Symptom: `rg-wb validate` stops with an error, and `rg-wb version show` says `IN_VALIDATION`.
- Cause: the run couldn't finish, for example because the model's files changed or its world folder is gone. `rg-wb audit tail` shows the reason in a `validation.error` row.
- Fix: put the files back and run `rg-wb --as anirud.validator validate <model> <version>` again, or give up on the version with `rg-wb --as anirud.validator reject <model> <version> --reason "..."`.
- Reference: spec §10.4.

### Decisions pause after a scorer is killed

- Symptom: a scorer is killed instead of stopped, and decisions stop for 10 to 20 seconds.
- Cause: Kafka waits 10 seconds before it gives a missing scorer's partitions to another one, which then has to load their state. No scorer in the group can commit until then, so a second scorer stops deciding too.
- Fix: wait. The scorer catches up and loses nothing. To shorten the pause, stop a scorer with `docker stop` or `make down`, which hands its partitions over at once. If decisions stay slow and the scorer logs `can't see what is unread`, it can't reach Kafka, so check the broker.
- Reference: [ADR-008](adr/008-exactly-once-and-uetr-dedupe.md), [ADR-018](adr/018-release-on-progress.md).

### An older scorer stops on the hop topics

- Symptom: after you go back to a commit before 38e62e2, the scorer turns unhealthy and logs a deserialization error or a `BufferUnderflowException`.
- Cause: newer scorers send kinds of records to the hop topics that older ones can't read.
- Fix: start the newer scorer again, and it carries on without losing a payment. An older checkout can't open the inventory either, as the next entry says.
- Reference: [ADR-018](adr/018-release-on-progress.md).

### An older checkout can't open the inventory

- Symptom: `make up` stops with `Can't locate revision identified by '0004'`.
- Cause: a newer checkout migrated the inventory. Every clone on the laptop shares its volumes, and an older one doesn't know the new migration.
- Fix: go back to the newer checkout. Don't run the older one under another project name, because [its resets would still delete your inventory](#use-a-separate-stack).

### registry-api answers 503 and the scorer starts rules-only

- Symptom: on a fresh Postgres volume, `registry-api` answers 503 on the model endpoints, and the scorer starts in rules-only mode after about 31 s of retries.
- Cause: the inventory schema doesn't exist yet. No image contains `rg_wb`, so the migration runs from the host, and `registry-api` reads a missing schema as "not ready".
- Fix: start the stack with `make up`, which migrates before `registry-api` and the scorer start. If you started services another way, run `uv run rg-wb db upgrade`, then restart the scorer. On kind, `make k8s-up` migrates through a port-forward.
- Reference: PROGRESS M6 entry (ruling R6), [ADR-007](adr/007-registry-api.md).

### Port 9094 is taken

- Symptom: `make k8s-up` exits with "run make down first (with the stack's COMPOSE_PROJECT_NAME, if it has one): the compose stack and the cluster don't both fit in the VM, and both use port 9094".
- Cause: compose's Kafka and the cluster's NodePort mapping both publish `127.0.0.1:9094`, and the VM can't hold both stacks.
- Fix: `make down` before `make k8s-up`, or `make k8s-down` before `make up`.
- Reference: [ADR-015](adr/015-kubernetes.md), "Cluster".

### Kind fails with "too many open files"

- Symptom: kind can't create the cluster, or pods fail with "too many open files". Not seen on this laptop.
- Cause: the inotify limits inside the Colima VM.
- Fix: raising `fs.inotify.max_user_instances` and `fs.inotify.max_user_watches` inside the VM is a system setting change, and Anirud hasn't approved it yet. Ask first.
- Reference: PROGRESS "M9 decisions" (Q1), the M9 plan's Q1.
