# M9 Kubernetes and Final Polish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run Railguard on a local kind cluster through a Helm chart, prove a scorer rolling update loses and duplicates no decision, make CI green on `main`, and write the README, runbook, threat model and experience points that close the definition of done (spec §1.3).

**Architecture:** One Helm chart, `deploy/helm/railguard`, holds minimal StatefulSets for Kafka (KRaft, one node), Postgres and SeaweedFS, hook Jobs for topic and bucket creation, and Deployments for registry-api, the scorer (2 replicas), the monitor and a render-only trainer worker. `make k8s-up` creates a two-node kind cluster, loads locally built images, installs the infrastructure on the first run, migrates the inventory from the host through a port-forward (as `make up` does for compose), then installs or upgrades the applications. `make k8s-demo` replays a dev-world slice from the host, rolls the scorer to a new image tag while the replay runs, and checks the collector's counts.

**Tech Stack:** kind, Helm 3, kubectl (installed only after Anirud's OK, Task 1); the existing images (`railguard/scorer`, `railguard/registry-api`, `railguard/monitor`, `railguard/trainer`) and the pinned upstream images from `deploy/compose/docker-compose.yml`; a pinned `kindest/node` image; Spring Boot 4.2 Actuator health groups; GitHub Actions.

**Spec:** `RAILGUARD_SPEC.md` §1.3, §5.4, §10.2, §12.5, §12.6, §13.2, §14 M9, §15. The roadmap entry is `docs/superpowers/plans/2026-11-30-railguard.md` "M9 Kubernetes and final polish".

## Global Constraints

Every rule in the roadmap plan's Global Constraints applies. The ones this milestone touches most:

- Install only from Maven Central, PyPI and official Docker images; anything else needs Anirud's OK first, with the name, source and size (§2.4). kind, Helm, kubectl, cloc and the `kindest/node` image are outside that list.
- Pin every image by digest, the kind node image included. Reuse the digests already in `deploy/compose/docker-compose.yml`.
- Don't use Bitnami charts. Don't use operators unless the minimal StatefulSets prove unworkable, and record any change in an ADR (§12.5).
- Never push, open a PR or make anything public without Anirud's OK (§2.4). CI only runs on pushed commits.
- Never delete data without Anirud's OK (§2.4). The compose volumes `railguard_*` are shared by every clone on this machine, and `make e2e`, `make e2e-kill`, `make demo-smoke` and `make demo` delete some of them first (`inventory-reset`, `kafka-reset`). Task 1's Q5 settles this.
- All host ports bind to `127.0.0.1`. Credentials come from `.env` and reach the cluster only through a mode-600 temporary values file passed with `-f`, never `--set`.
- Never report a number that wasn't run. Every number names the hardware, the profile or world, and the commit (§2.6, §15.2). A missed target is reported with its real number.
- Docs follow the `deslop-writing` skill and the Apple Style Guide for technical writing.
- Commits as the repo's configured identity (AnirudIye with the Gmail address, Anirud's decision of 3 Dec 2026), with no AI attribution of any kind. Work on the branch `m9-k8s` in a worktree; Anirud merges it locally with `git merge --no-ff` at the end, as M6 to M8.
- GNU Make 3.81: no `.ONESHELL`, `!=` or `undefine`. Add a Makefile target only in the task where it first works.
- Cite the Spring Boot 4.2, Helm 3 and kind documentation pages for every property name, hook rule and config key used, in ADR-015 (§2.2).
- The laptop: Apple M5 Pro, Colima 8 CPUs, 10 GiB (Docker sees 9.7 GiB). The kind node containers run inside that VM, and the compose stack and the kind cluster never run at the same time.

## Decisions needed from Anirud before Task 2

Task 1 asks these and records the answers in `PROGRESS.md`. Each has a recommendation.

- **Q1. Tools and the node image.** `brew install kind helm@3 kubernetes-cli cloc` (kind 0.33.0, Helm 3.22.2, kubectl 1.37.4, cloc 2.12 per `brew info` on 20 Dec 2026). Plain `helm` is Helm 4.3.3, but the spec names Helm 3. `helm@3` is keg-only, so the scripts call it through `$(brew --prefix helm@3)/bin/helm`. kind also pulls `kindest/node:<the version kind 0.33.0 pins>@sha256:…`, about 1 GB and not a Docker Official Image; Task 1 reads its digest and size from kind's release notes before asking. If kind fails with "too many open files", raising `fs.inotify.max_user_instances` and `max_user_watches` inside the Colima VM is a system setting change that also needs his OK. Recommendation: yes to all, with Helm 3.
- **Q2. Pushes.** `main` is 48 commits ahead of `origin/main` (last pushed 747b7f3, 11 Dec). §1.3 item 5 needs every CI job green on the default branch. Recommendation: allow pushes of the branch `m9-ci` and `gh workflow run e2e.yml --ref m9-ci` while Task 2 diagnoses CI, and pushes of `main` after each local merge.
- **Q3. A champion in the Kubernetes demo.** §12.5 asks only for zero lost or duplicate decisions during the rollout. Recommendation: rules only (empty inventory), as `make e2e-kill` does. A champion needs a training run and the workbench against the cluster, and the readiness rule already covers both states ("a model or rules-only mode is active").
- **Q4. Monitoring inside the cluster.** §12.5 lists no Prometheus or Grafana for Kubernetes. Recommendation: leave them out; the compose stack keeps the dashboards.
- **Q5. Deleting data.** M9 runs `make e2e`, `make e2e-kill` and `make demo-smoke` (Task 3, Task 10), which delete the Postgres, object-store, Kafka and scorer-state volumes of compose project `railguard`. Today those hold the 19 Dec demo's inventory (champion v2, findings, audit log), which no doc depends on. It also runs `make k8s-down` (deletes the kind cluster) and removes its clean-clone folder after Task 10. Recommendation: a standing OK for exactly these, each announced in the log before it runs.
- **Q6. Definition of done, item 1.** Task 3 changes the scorer and the compose healthcheck that `make up` waits on, so the 19 Dec full-demo run at 9141cf0 no longer covers the final commit. Recommendation: rerun the full `make demo` from a clean clone at the final commit (about 3.3 hours, about 61 GB of Docker volume, on AC power).
- **Q7. `rg-wb due`.** §10.2 lists it; it was never built (PROGRESS Open 12). Recommendation: build it in M9 (Task 9); it is small now that the monitor knows the sim day.
- **Q8. `contracts.yml`.** §13.2 lists it; ADR-002 folded the contract tests into `python.yml` and `java.yml`, and PROGRESS has no record of Anirud agreeing. Recommendation: add a short `contracts.yml` that runs only the contract and parity tests, so the job list matches §13.2.
- **Q9. Scorer memory in the cluster.** Compose gives the scorer 2 GiB, Anirud's approved deviation after a 1.5 GiB OOM (ADR-010 "Scorer memory"; `BoundedRocksDbConfig`'s budget assumes it). With 2 GiB, the limits during a surge add up to about 10.25 GiB (Kafka 1.5, Postgres 1, SeaweedFS 0.5, registry-api 0.5, monitor 0.75, three scorers × 2) plus the kind control plane, which is more than the VM's 9.7 GiB. Limits aren't usage; Task 6 measures the real peak. Recommendation: 2 GiB limits with a 1 GiB request, measure, and if the node runs out of memory, ask him again before changing anything (raising Colima's memory, or `maxSurge 0 / maxUnavailable 1`).
- **Q10. The trainer worker in the cluster.** Compose's worker mounts `data/runs` and `artifacts` from the host, and full-world training doesn't fit the VM even under compose (ADR-011, R3). Recommendation: the chart renders it (`trainerWorker.enabled`, default false) with `hostPath` volumes documented in the runbook, and the demo never enables it.

## Facts this plan relies on (checked 20 Dec 2026 by the author and an independent reviewer)

- The scorer's `StreamsHealthIndicator` (contributor `streams`) is UP only while Kafka Streams is RUNNING, and is `@ConditionalOnBean(ScorerStreams.class)`. `ScorerApplicationTest` runs with `scorer.streams.enabled=false`, so it has no `streams` contributor, and Spring Boot validates health group members by default. There are no liveness or readiness groups yet; health details aren't shown (`show-details` defaults to `never`).
- `ModelSync.start()` is a bean init method (`ScorerConfig.java:50`), so the champion or rules-only state is settled before `ScorerStreams` (a `SmartLifecycle`) starts and before the web server answers. No `StreamsUncaughtExceptionHandler` is set, so a fatal Streams error leaves the client in ERROR.
- `ScorerStreams.stop()` closes with `LEAVE_GROUP` and a 30 s timeout. `ModelHolder.close()` shuts its closer down at once; the 30 s model drain applies only to a model swapped out of a slot.
- The reorder buffers and dedupe store are changelogged stores, so an `emptyDir` state directory loses nothing when a task moves; the new pod restores from the changelogs.
- The inventory's migrations live in `rg_wb` (`rg-wb db upgrade`). No image contains `rg_wb`. `make up` migrates from the host. `Settings.postgres_port` and `Settings.rg_kafka_bootstrap` (default `127.0.0.1:9094`) can be overridden by environment variables.
- `rg-load collect` (in `rg_sim.collect`) counts decisions per UETR against the produced count and reports lost and duplicates. `decided_around` and `vm_clock_skew` (which runs `docker exec <container> date`) exist; `scripts/e2e-kill.sh` uses all three. The dev world's days 1 to 3 hold about 56,500 payments, about 19,000 a day.
- Compose's object store is SeaweedFS `chrislusf/seaweedfs:4.56`: S3 on 8333; `objectstore-init` runs `weed shell -master=objectstore:9333`, which also needs the master's gRPC port 19333 and the filer's 8888 and 18888. The compose healthcheck waits for a raft leader on 9333.
- Compose memory limits: Kafka 1536m, Postgres 1g, scorer 2048m, monitor 768m, the rest 512m or less.
- CI on `origin` at 747b7f3: `java` and `secrets` pass. `python` has failed on every push since 9 Dec: `test_run_command_prints_the_summary` builds `Settings()`, which needs `.env`, and CI has none. 9141cf0 added `test_run_command_trains_on_the_chosen_feature_spec`, with the same need. The nightly `e2e` passed on GitHub's runner image 20261129.15.1 and has failed since 16 Dec, on 20261214.36.1, with the same commit: `botocore ClientError: InternalError when calling the PutObject operation` in `scripts/plant-version.py:91`, the first upload to the bucket. `e2e.yml`'s failure step logs only `scorer` and `kafka`, so no SeaweedFS log exists.
- There is no `contracts.yml`, `docs/runbook.md`, `docs/threat-model.md` or `docs/experience-points.md`, and no `demo-m8`; `make demo` is M8's demo.
- The repo is private (`AnirudIye/railguard`), first commit 30 Nov 2026. PROGRESS "Answers" item 8 still says commits use the GitHub noreply email; Anirud changed it to his Gmail address on 3 Dec 2026, and every commit since uses it.

## File structure

- `java/scorer/src/main/java/com/railguard/scorer/metrics/StreamsHealthIndicator.java` (registered always), `StreamsLivenessIndicator.java`, `ModelReadinessIndicator.java`; `registry/ModelSync.java` (`started()`); `resources/application.yml` (probe groups).
- `deploy/helm/railguard/`: `Chart.yaml`, `values.yaml`, `files/create-topics.sh` (a copy of the compose script, checked identical), `templates/_helpers.tpl`, `secret.yaml`, `kafka.yaml`, `kafka-topics-job.yaml`, `postgres.yaml`, `objectstore.yaml`, `objectstore-bucket-job.yaml`, `registry-api.yaml`, `scorer.yaml`, `monitor.yaml`, `trainer-worker.yaml`.
- `deploy/kind/cluster.yaml`; `scripts/k8s-chart-check.sh`, `scripts/k8s-up.sh`, `scripts/k8s-demo.sh`, `scripts/k8s-down.sh`; Makefile targets `k8s-up`, `k8s-demo`, `k8s-down`, `demo-m9` (an alias of `k8s-demo`).
- `py/rg_wb/src/rg_wb/` for `rg-wb due` (Task 9).
- `.github/workflows/python.yml`, `e2e.yml`, and `contracts.yml` (if Q8 is yes).
- `docs/adr/015-kubernetes.md`, `docs/runbook.md`, `docs/threat-model.md`, `docs/experience-points.md`; `README.md` and `PROGRESS.md` updates.

## Review Focus

The input classes and failure modes most likely to hurt someone using this, that no task's main test exercises. Each one's test is added to the task named.

1. **Liveness restarts pods during a rebalance, or never restarts a dead one.** Expected: liveness is UP through CREATED, REBALANCING and RUNNING, and DOWN only in ERROR, PENDING_ERROR, or NOT_RUNNING after a start. Tests in Task 3 (both directions) and Task 7 (no scorer pod restarts during the demo).
2. **The rollout ends before the load does, or never happens**, so the demo passes without testing anything. Expected: the replay is running when the rollout starts and still running when the last old pod is gone; the old ReplicaSet ends at 0 pods; decisions exist before the rollout starts and after it ends. Test in Task 7.
3. **`make k8s-up` while the compose stack runs** (port 9094 taken, and both stacks won't fit in the VM). Expected: a clear error naming `make down`, before anything is created. Test in Task 6.
4. **A rerun of `make k8s-up` or `make k8s-demo` on an existing cluster**, as after a failed run. Expected: k8s-up keeps the running application pods (same names, no restarts), and k8s-demo uses a fresh seed and run id so earlier decisions aren't counted. Tests in Task 6 and Task 7.
5. **Credentials leaking into the chart, the repo or `ps` output.** Expected: they come from `.env` through a mode-600 temporary values file into a Secret; no credential literal appears outside the Secret in the rendered chart. Test in Task 4 (`k8s-chart-check.sh`) and Task 6 (the script never passes a credential on a command line).

---

### Task 1: Decisions, tool installs and the branch (gate)

**Files:**
- Modify: `PROGRESS.md` (an "M9 decisions" block under "Answers to open questions"; correct item 8's email to the Gmail address with the 3 Dec date)
- Create: `docs/adr/015-kubernetes.md` (status Proposed; tool and node-image versions and digests; Q1 to Q10)

**Interfaces:**
- Produces: installed `kind`, Helm 3, `kubectl`, `cloc`; the `kindest/node` digest that Task 6's `deploy/kind/cluster.yaml` pins; the worktree and branch `m9-k8s`.

- [ ] **Step 1:** Look up the `kindest/node` image kind 0.33.0 pins, its digest and size, from kind's release notes (read the page; download nothing).
- [ ] **Step 2:** Ask Anirud Q1 to Q10, each with its recommendation, and wait. Install and push nothing before the matching yes.
- [ ] **Step 3:** With Q1's yes: `brew install kind helm@3 kubernetes-cli cloc`, then `kind version`, `$(brew --prefix helm@3)/bin/helm version --short`, `kubectl version --client`, `cloc --version`. Expected: four version lines, Helm `v3.x`.
- [ ] **Step 4:** Create the worktree and branch `m9-k8s` from `main`. Record the answers and versions; commit: `docs(m9): record M9 decisions and tool versions (ADR-015)`.

If Q1 is no, stop and report: Tasks 4 to 7 and Task 10 need the tools.

### Task 2: CI green (needs Q2)

Runs first, so every later commit gets CI, and the task with the most unknowns starts early.

**Files:**
- Modify: `py/rg_train/tests/test_rg_train_export.py` (the two `run` command tests set the `Settings` environment with `monkeypatch.setenv`, so they don't read a developer's `.env`)
- Modify: `.github/workflows/e2e.yml` (the `always()` log step also dumps `objectstore` and `registry-api`, and prints `df -h` and `docker system df`)
- Create: `.github/workflows/contracts.yml` (if Q8 is yes)
- Modify: whatever the e2e diagnosis points to

- [ ] **Step 1:** In a clean clone with no `.env`, run `uv run pytest py/rg_train/tests/test_rg_train_export.py -k run_command`. Expected: 2 failures on missing `Settings` fields.
- [ ] **Step 2:** Make the two tests set `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` and `RG_DEVELOPER_IDENTITY` (check `Settings` for the full required set) with `monkeypatch.setenv`. Rerun in the clean clone. Expected: pass.
- [ ] **Step 3:** If Q8 is yes, add `contracts.yml` on push: the Python contract and parity tests (find them with `grep -rl "golden\|schema\|parity" py/*/tests`) and `./gradlew :scorer:test --tests` for the Java contract, parity and `HostileXml` tests. List in its header which §13.2 checks it runs.
- [ ] **Step 4:** Add the log lines to `e2e.yml`. Commit, push to `m9-ci` (Q2), and run `gh workflow run e2e.yml --ref m9-ci`.
- [ ] **Step 5:** Diagnose with superpowers:systematic-debugging, starting from that run's SeaweedFS log. First hypothesis: the newer runner image has less free disk or changed something SeaweedFS's volume allocation depends on (`-volume.max`, its free-space minimum), since the failure is the first write. Reproduce locally if the cause allows it, write a test where one can exist, and fix the root cause. If the cause is the runner and can't be fixed from the repo, report it to Anirud with the evidence; don't add retries around it.
- [ ] **Step 6:** When `python`, `java`, `secrets`, `contracts` (if added) and a manual `e2e` all pass on `m9-ci`, merge `m9-ci` into `m9-k8s`. Record the run ids, and each package's coverage from the `python` log and JaCoCo's from `java`, against §13.1's 85% and 80% floors, in `PROGRESS.md`. Report any package under its floor with the real number.
- [ ] **Step 7:** Commit: `ci: hermetic run-command tests; e2e logs the object store; <e2e fix>`.

### Task 3: Scorer liveness and readiness

**Files:**
- Modify: `java/scorer/src/main/java/com/railguard/scorer/metrics/StreamsHealthIndicator.java` (registered always; with Streams disabled it reports DOWN with detail `state=DISABLED`)
- Create: `java/scorer/src/main/java/com/railguard/scorer/metrics/StreamsLivenessIndicator.java`, `ModelReadinessIndicator.java`
- Modify: `java/scorer/src/main/java/com/railguard/scorer/registry/ModelSync.java` (`boolean started()`, true once `start()` returns)
- Modify: `java/scorer/src/main/resources/application.yml`, `deploy/compose/docker-compose.yml` (the scorer healthcheck path)
- Test: `java/scorer/src/test/java/com/railguard/scorer/metrics/StreamsLivenessIndicatorTest.java`, `ModelReadinessIndicatorTest.java`, and `ScorerApplicationTest.java`

**Interfaces:**
- Produces: `GET /actuator/health/liveness` (`livenessState` and `streamsLiveness`) and `GET /actuator/health/readiness` (`readinessState`, `streams` and `modelReadiness`, details always shown). Task 5 points the probes at these; Task 6 reads readiness's `modelReadiness` detail.

- [ ] **Step 1: Write the failing tests.**
  - `StreamsLivenessIndicatorTest`: UP for `CREATED`, `REBALANCING` and `RUNNING`; DOWN for `ERROR` and `PENDING_ERROR`; DOWN for `NOT_RUNNING` only after `ScorerStreams.start()` was called. Feed the states through a stubbed `ScorerStreams` state supplier.
  - `ModelReadinessIndicatorTest`: DOWN with detail `model=pending` before `start()`; UP with `model=rules-only` after a `start()` whose registry always throws `RegistryUnavailableException` (`startupAttempts` 1); UP with `model=fraud_gbm v<N>` after a `start()` that loads a champion. (Over HTTP only the UP states are visible, because `start()` finishes before the web server answers; ADR-015 says the readiness rule rests on that order plus `streams`.)
  - `ScorerApplicationTest` (Streams disabled): the context starts; `/actuator/health/liveness` returns 200; `/actuator/health/readiness` returns 503 with `streams` DOWN `state=DISABLED` and `modelReadiness` in its components, which shows the group's membership and details.
- [ ] **Step 2:** `cd java && ./gradlew :scorer:test --tests '*Liveness*' --tests '*ModelReadiness*' --tests '*ScorerApplicationTest*'`. Expected: FAIL.
- [ ] **Step 3:** Implement. In `application.yml`: `management.endpoint.health.probes.enabled: true`; group `liveness` includes `livenessState,streamsLiveness`; group `readiness` includes `readinessState,streams,modelReadiness` with `show-details: always` (the details hold no secrets). Check each property name against the Spring Boot 4.2 reference and cite it in ADR-015. If a fatal Streams error should also stop the JVM, don't add that here: liveness DOWN makes Kubernetes restart the pod.
- [ ] **Step 4:** Change the compose scorer healthcheck to `/actuator/health/readiness`.
- [ ] **Step 5:** With Q5's OK: `make java-test`, then `make e2e` and `make e2e-kill`. Expected: 0 failures; both scripts pass.
- [ ] **Step 6:** Commit: `feat(scorer): liveness and readiness groups; ready once Streams runs and the model sync settles`.

### Task 4: Helm chart, infrastructure

**Files:**
- Create: `deploy/helm/railguard/Chart.yaml`, `values.yaml`, `files/create-topics.sh`, `templates/_helpers.tpl`, `templates/secret.yaml`, `templates/kafka.yaml`, `templates/kafka-topics-job.yaml`, `templates/postgres.yaml`, `templates/objectstore.yaml`, `templates/objectstore-bucket-job.yaml`
- Create: `scripts/k8s-chart-check.sh`
- Modify: `Makefile` (`check` runs `scripts/k8s-chart-check.sh` when Helm 3 is installed, and prints that it skipped otherwise; no CI job runs `make check`, so the chart is checked locally only, and ADR-015 says so)

**Interfaces:**
- Produces: values `apps.enabled` (default true), `images.<name>.repository` and `.tag`, `kafka.partitions.*`, `kafka.externalNodePort` (30094), `secret.*` (from Task 6's values file). Services in namespace `railguard`: `kafka` (ClusterIP 9092), `kafka-external` (NodePort 30094 → 9094), `postgres` (5432), `objectstore` (8333, 9333, 19333, 8888, 18888).

- [ ] **Step 1: Write the failing check.** `scripts/k8s-chart-check.sh` runs `helm lint` and `helm template` with a test values file, then parses the YAML with `uv run python` and asserts:
  - every image contains `@sha256:` or is one of the four `railguard/*` images;
  - `railguard-local-only` (`.env.example`'s password) appears only inside the `kind: Secret`;
  - with `apps.enabled=false` no Deployment renders, and the StatefulSets and Jobs do;
  - Kafka: `KAFKA_CONTROLLER_QUORUM_VOTERS` is `1@localhost:9093`; listeners `PLAINTEXT://:9092,CONTROLLER://:9093,EXTERNAL://:9094`; advertised `PLAINTEXT://kafka:9092,EXTERNAL://127.0.0.1:9094`; every other `KAFKA_*` variable equals compose's (read `deploy/compose/docker-compose.yml` in the script); a readiness probe running `kafka-broker-api-versions.sh` with `KAFKA_HEAP_OPTS=-Xmx128m`;
  - every pod spec sets `enableServiceLinks: false` (Kubernetes would otherwise inject `KAFKA_*` service variables, which the `apache/kafka` image reads as broker settings);
  - the `objectstore` Service lists the five ports above, and its readiness probe checks for a raft leader as compose's healthcheck does;
  - memory limits: Kafka 1536Mi, Postgres 1Gi, SeaweedFS 512Mi;
  - `files/create-topics.sh` is identical to `deploy/compose/kafka/create-topics.sh`.
- [ ] **Step 2:** Run it. Expected: FAIL, chart missing.
- [ ] **Step 3:** Write the templates. Mirror compose: images, digests, environment, memory limits; PVCs from kind's default `standard` StorageClass; the topic and bucket Jobs as Helm hooks (`post-install,post-upgrade`, `hook-delete-policy: before-hook-creation`) with `backoffLimit` 6. Read Helm 3's hook documentation for how hooks interact with `--wait`, and cite it in ADR-015.
- [ ] **Step 4:** Run the check and `make check`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(k8s): Helm chart for Kafka, Postgres and SeaweedFS`.

### Task 5: Helm chart, applications

**Files:**
- Create: `deploy/helm/railguard/templates/registry-api.yaml`, `scorer.yaml`, `monitor.yaml`, `trainer-worker.yaml`
- Modify: `scripts/k8s-chart-check.sh`, `values.yaml`

**Interfaces:**
- Consumes: Task 3's probe paths; Task 4's Services, Secret and values.
- Produces: Deployments `registry-api`, `scorer` (2 replicas), `monitor`; `trainer-worker` only with `trainerWorker.enabled=true` (default false, Q10).

- [ ] **Step 1: Extend the check:**
  - scorer: `replicas: 2`; `strategy.rollingUpdate` `maxUnavailable: 0`, `maxSurge: 1`; `minReadySeconds: 10` (a pod that reaches RUNNING and drops into a rebalance isn't counted available at once); readiness on `/actuator/health/readiness`, liveness on `/actuator/health/liveness` with a `failureThreshold` and `periodSeconds` giving at least 60 s before a restart; `terminationGracePeriodSeconds` at least 45 (Streams' 30 s close plus margin); memory limit 2Gi and request 1Gi (Q9); state directory an `emptyDir`;
  - registry-api and monitor: readiness probes on their `/healthz`; memory 512Mi and 768Mi;
  - trainer-worker: renders only when enabled; exempt from the probe rule (it has no HTTP endpoint, as in compose); `hostPath` volumes for `data/runs` and `artifacts`;
  - every image of a `railguard/*` repository has `imagePullPolicy: Never`.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Write the templates; environment mirrors compose (`SCORER_KAFKA_BOOTSTRAPSERVERS: kafka:9092`, `SCORER_REGISTRY_URL: http://registry-api:8081`, `RG_KAFKA_BOOTSTRAP: kafka:9092`, the Secret's credentials).
- [ ] **Step 4:** Run the check and `make check`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(k8s): Helm templates for registry-api, scorer, monitor and the trainer worker`.

### Task 6: kind cluster and `make k8s-up` / `make k8s-down`

**Files:**
- Create: `deploy/kind/cluster.yaml`, `scripts/k8s-up.sh`, `scripts/k8s-down.sh`
- Modify: `Makefile` (`k8s-up`, `k8s-down`)

**Interfaces:**
- Consumes: the chart, Task 1's node-image digest.
- Produces: cluster `railguard`, namespace `railguard`, every pod Ready, Kafka reachable from the host at `127.0.0.1:9094`. Images tagged `railguard/scorer:k8s-1` and `:k8s-2` (the same image under two tags, both loaded), and `railguard/<other>:k8s`. ADR-015 gets the measured `k8s-up` time and the measured time of one scorer rollout, which Task 7 sizes its replay from.

- [ ] **Step 1:** `deploy/kind/cluster.yaml`: one control plane and one worker, both `image: kindest/node:<v>@sha256:<digest>`; `extraPortMappings` on the worker from container port 30094 to `listenAddress: 127.0.0.1`, `hostPort: 9094`.
- [ ] **Step 2:** `scripts/k8s-up.sh`, failing fast with a message at each step:
  1. Refuse if any container of compose project `railguard` is running: "run make down first: the compose stack and the cluster don't both fit in the VM, and both use port 9094".
  2. Create the cluster unless `kind get clusters` lists `railguard`.
  3. `cd java && ./gradlew :scorer:bootJar`; `docker build` each image with the exact commands (`docker build -t railguard/scorer:k8s-1 java/scorer`, and `docker build -f py/<pkg>/Dockerfile -t railguard/<name>:k8s .` for registry-api, monitor and trainer); `docker tag railguard/scorer:k8s-1 railguard/scorer:k8s-2`; `kind load docker-image --name railguard --nodes railguard-worker` for each, both scorer tags included.
  4. Write the Secret values from `.env` to a `mktemp` file with mode 600, removed on exit by a `trap`.
  5. If `helm status railguard -n railguard` fails (first install): `helm upgrade --install railguard deploy/helm/railguard -n railguard --create-namespace -f <values> --set apps.enabled=false --wait --timeout 10m`.
  6. `kubectl port-forward -n railguard svc/postgres 15432:5432` in the background; wait until `127.0.0.1:15432` accepts a connection (up to 30 s); `POSTGRES_PORT=15432 uv run rg-wb db upgrade` (idempotent); stop the port-forward.
  7. `helm upgrade --install railguard ... -f <values> --set apps.enabled=true --wait --timeout 10m`. On a rerun this changes nothing, so the running pods stay.
  8. Print `kubectl get pods -n railguard` and each scorer pod's readiness body, read with `kubectl get --raw /api/v1/namespaces/railguard/pods/<pod>:8080/proxy/actuator/health/readiness`. Expected: `UP`, with `modelReadiness` detail `model=rules-only`.
- [ ] **Step 3:** `scripts/k8s-down.sh`: `kind delete cluster --name railguard`, after printing that it deletes the cluster and its volumes (Q5).
- [ ] **Step 4:** Verify on the laptop, on AC power, compose stack down:
  - `make k8s-up`. Expected: exit 0, every pod Running and Ready, both readiness bodies as above. Record the time taken.
  - Record the scorer pod names and restart counts; run `make k8s-up` again. Expected: exit 0, the same pod names, restart counts unchanged.
  - Time one rollout by hand: `helm upgrade --reuse-values --set images.scorer.tag=k8s-2`, from the command to the moment the last old pod is deleted (`kubectl wait --for=delete pod -l pod-template-hash=<old>`). Then roll back to `k8s-1` the same way.
  - Record per-container memory with `docker exec railguard-worker crictl stats` during the rollout, and the node's allocatable memory. If a pod is OOM-killed or unschedulable, stop and ask Anirud (Q9).
  - `make k8s-down`; start one compose container (`docker compose --env-file .env -f deploy/compose/docker-compose.yml up -d postgres`); `make k8s-up`. Expected: the refusal message, and `kind get clusters` lists nothing. Stop that container.
- [ ] **Step 5:** Record the times and memory in ADR-015 with hardware and commit.
- [ ] **Step 6:** Commit: `feat(k8s): kind cluster and make k8s-up, k8s-down`.

### Task 7: Rolling-update demo, `make k8s-demo`

**Files:**
- Create: `scripts/k8s-demo.sh`
- Modify: `Makefile` (`k8s-demo: k8s-up`, `demo-m9: k8s-demo`)

**Interfaces:**
- Consumes: `make k8s-up`; Task 6's measured rollout time; `rg-sim generate`, `rg-sim replay --run-id`, `rg-load collect --run-id --expect`, `rg_sim.collect.decided_around` and `vm_clock_skew`, as `scripts/e2e-kill.sh` uses them.

- [ ] **Step 1:** Write `scripts/k8s-demo.sh`, modelled on `scripts/e2e-kill.sh`, with the synthetic-data notice first:
  1. Read the deployed scorer tag from `helm get values`; the next tag is the other of `k8s-1` and `k8s-2` (override with `K8S_DEMO_NEXT_TAG`).
  2. Generate a dev world with seed `K8S_DEMO_SEED` (default the time) into `data/runs/k8s-demo-<seed>`. Replay enough sim days at 1,000 a second that the replay lasts at least 3 times Task 6's measured rollout time plus 30 s (about 19,000 payments a day; `K8S_DEMO_DAYS` overrides, and the script prints the planned duration).
  3. Record the scorer's current `pod-template-hash` and pod names.
  4. Start the replay with `--run-id k8s-demo-<seed>` in the background. After 20 s, check it is running, record the start time, and run `helm upgrade --reuse-values --set images.scorer.tag=<next>` (the image is already loaded).
  5. The rollout's end: `kubectl rollout status deployment/scorer` returns, and `kubectl wait --for=delete pod -l pod-template-hash=<old> --timeout 10m` returns. Record the end time and whether the replay is still running (`kill -0`).
  6. Wait for the replay, then `rg-load collect --run-id ... --expect <produced> --idle 20 --timeout 900`.
  7. Fail unless all hold, printing each with its value: lost 0; duplicates 0; DLQ 0; the replay was running at the rollout's start and at its end; no pod with the old hash remains and 2 pods with the new hash are Ready; every scorer pod's restart count is 0; decisions exist with `decided_at_wall` before the start and after the end (`decided_around`, with `vm_clock_skew` on the `railguard-worker` node container).
- [ ] **Step 2:** Show the checks can fail: run with `K8S_DEMO_NEXT_TAG` set to the deployed tag (Helm changes nothing, no rollout). Expected: FAIL naming the rollout check. Then run with `K8S_DEMO_DAYS=1` if Task 6's rollout time exceeds 30 s. Expected: FAIL on "replay still running at the rollout's end".
- [ ] **Step 3:** Run `make k8s-demo` three times, on AC power, nothing else running. Expected: three passes. If a run fails, use superpowers:systematic-debugging; don't loosen a check. Note in ADR-015 the two unverified behaviours that affect rollout time: whether `LEAVE_GROUP` takes effect for the scorer's dynamic members in Kafka 4.4, and the task assignor keeping active tasks on old pods while warm-up replicas catch up. This is the scorer's first run as two instances.
- [ ] **Step 4:** Record the three runs in `PROGRESS.md` (command, the printed checks, date, commit, hardware) and in ADR-015 (status Accepted). Say that `k8s-1` and `k8s-2` are the same image under two tags: the demo proves the rollout, not a code change.
- [ ] **Step 5:** Commit: `feat(k8s): make k8s-demo, a scorer rolling update with the collector's counts`.

### Task 8: Runbook, threat model, README

**Files:**
- Create: `docs/runbook.md`, `docs/threat-model.md`
- Modify: `README.md`

- [ ] **Step 1:** `docs/threat-model.md`, §12.6's seven threats (tampered artifact, unapproved model, replayed or duplicated payments, hostile XML, poisoned labels, secrets in the repo, self-approval), plus the cluster's Secret. Each: the threat, the control, the test that proves it (file and test name, found with `grep` and checked to exist), and the residual risk.
- [ ] **Step 2:** `docs/runbook.md`: start, stop and reset for compose and kind, `inventory-reset` and `kafka-reset` (which volumes each deletes); the trainer worker's `hostPath` setup; common failures already logged (Colima mounts only `$HOME`; Kafka's 1 GiB retention; the disk filling with changelogs; the laptop sleeping on battery; WeasyPrint without pango or `UV_ENV_FILE`; registry-api's 503 before migrations; kind's inotify limits; port 9094 taken). Each: symptom, cause, fix, and the PROGRESS or ADR reference.
- [ ] **Step 3:** `README.md` per §14 M9: what it is, the synthetic-data notice, architecture, how to run (compose and kind), results, limitations. Results carry §15.1's README rows explicitly: world size, champion PR-AUC with its 95% CI against both baselines, the feature parity results and the 6-partition mismatch rate, the drift timeline and recall before and after, throughput and latency with links to `bench/` files, the rollout demo. Limitations give each missed target with its real number: p99 end-to-end latency against the 100 ms target (Open 9), the step profile's "no knee" (Open 10), EXPL-002's reason-code agreement against its 60% bar (Open 13). Every number keeps its hardware, profile and commit. Update the Status section.
- [ ] **Step 4:** Check every link and file reference in the three files resolves: a short script that extracts `](path)` links and tests each path. Expected: none missing.
- [ ] **Step 5:** Commit: `docs: runbook, threat model and the M9 README`.

### Task 9: `rg-wb due` (if Q7 is yes)

**Files:**
- Modify: `py/rg_wb/src/rg_wb/cli.py` and the module that holds tier rules (find `revalidate` with `grep -rn "revalidate" py/rg_wb/src`)
- Test: `py/rg_wb/tests/test_rg_wb_due.py`

**Interfaces:**
- Consumes: §10.2's definition of `due`, the approval conditions' revalidation sim day (for example "revalidate by sim-day 205"), and the monitor's current sim day (PROGRESS Open 12 says where it is read).
- Produces: `rg-wb due [--as-of-day N]`, listing each approved version whose revalidation is due or overdue, with model, version, tier, due sim day and days overdue.

- [ ] **Step 1: Write the failing tests** with the inventory fixture the other `rg_wb` tests use: a version due before the monitor's sim day is listed as overdue; one due later isn't; a retired version isn't; with no monitor day, `--as-of-day` is required and its absence exits non-zero with a message.
- [ ] **Step 2:** `uv run pytest py/rg_wb/tests/test_rg_wb_due.py`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `make py-test`. Expected: all pass. Close Open 12 in `PROGRESS.md`.
- [ ] **Step 5:** Commit: `feat(wb): rg-wb due lists versions due for revalidation (spec 10.2)`.

### Task 10: Experience points, the definition-of-done check and the final summary

**Files:**
- Create: `docs/experience-points.md`
- Modify: `PROGRESS.md` (M9 entry, the §15.3 summary)

- [ ] **Step 1:** At the final commit: `cloc --vcs=git --include-lang=Java,Python .` and `git rev-list --count HEAD`. Record each command with its commit.
- [ ] **Step 2:** The definition-of-done check, with Q5's OK, on AC power: `make k8s-down`, `make down`; a clean clone under `$HOME`; there, `make bootstrap check test`, `make demo-smoke`, `make k8s-demo`, `make k8s-down`, and (Q6) the full `make demo` under `caffeinate -is`. Record each command, its output summary, the date and commit. Remove the clone afterwards (Q5).
- [ ] **Step 3:** Write `docs/experience-points.md` in §15.4's exact format. Every line is backed by a PROGRESS or `bench/` entry; list those sources in the commit message, not the file. Leave out any line whose number doesn't exist. Detection numbers are out-of-time test numbers or the monitor's live numbers, on synthetic data. The latency line gives the real p99 and says the 100 ms target was missed.
- [ ] **Step 4:** Write the §15.3 summary in `PROGRESS.md`:
  - what was built;
  - every §15.1 number with its source file and commit;
  - every missed target with its real number (Open 9, 10, 13, and any coverage floor missed in Task 2);
  - every stub, and every `shortcut:` comment in the code (`grep -rn "shortcut:" java py scripts`), each with its limit;
  - every Open item still open (at least 1, 2, 3, 14, 15, 18, 20 today), one line each;
  - the ADR list;
  - a table of §14's acceptance checks M0 to M9, each with the PROGRESS entry and commit holding its evidence. M10 is listed as not done (optional, needs Anirud's download).
- [ ] **Step 5:** Commit: `docs: experience points, definition-of-done check and the final summary`.
- [ ] **Step 6:** Ask Anirud to merge `m9-k8s` into `main` locally and whether to push.

## Self-review notes

- §12.5: kind with a control plane and a worker (Task 6); the chart's components and the scorer's readiness rule (Tasks 3 to 5); no Bitnami or operators (Task 4); images loaded with `kind load` (Task 6); the rollout demo (Task 7).
- §14 M9's tasks: Tasks 4 to 8 and 10. Its acceptance, §1.3: item 1 (Task 10 step 2), item 2 (Task 10 step 4), item 3 (Tasks 2 and 10), item 4 (Task 10 step 3), item 5 (Task 2).
- §5.4's `k8s-up`, `k8s-demo`, `k8s-down` (Tasks 6 and 7); `demo-m9` aliases `k8s-demo`, and `make demo` is M8's demo.
- Revised after an independent review on 20 Dec 2026 (1 Critical, 16 Important, 15 Minor findings, all addressed here or turned into Q1 to Q10).
- Open item 3 (the XSD licence) matters only if the repo goes public; this plan makes nothing public.
