# ADR-015: Kubernetes on kind with a minimal Helm chart

Status: accepted, 20 Dec 2026

## Context

Spec §12.5 asks for a kind cluster with one control plane and one worker, a Helm chart `deploy/helm/railguard` with the scorer as a 2-replica Deployment whose readiness is true only when Kafka Streams is RUNNING and a model or rules-only mode is active, minimal StatefulSets for Kafka, Postgres and the object store (no Bitnami charts, no operators), images loaded with `kind load docker-image`, and `make k8s-demo`, which rolls the scorer to a new image tag while a replay runs and shows no lost or duplicate decision. The plan is `docs/superpowers/plans/2026-12-20-railguard-m9.md`.

## Decision

Anirud answered the plan's Q1 to Q10 on 20 Dec 2026 (PROGRESS, "M9 decisions").

- D1. Tools, installed with Homebrew on 20 Dec 2026: kind 0.33.0, Helm 3.22.2 (`helm@3`, keg-only, called as `$(brew --prefix helm@3)/bin/helm`), kubectl 1.38.0, cloc 2.12. Homebrew's plain `helm` is Helm 4.3.3; the spec names Helm 3.
- D2. Node image: `kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5`, kind 0.33.0's default (its release notes), 355 MB compressed for arm64 (Docker Hub).
- D3. The rollout demo runs rules only, from an empty inventory (Q3). No Prometheus or Grafana in the cluster (Q4).
- D4. The scorer's memory limit in the cluster is 2 GiB with a 1 GiB request, as compose's approved deviation (ADR-010 "Scorer memory"), measured during a rollout (Q9).
- D5. The trainer worker is rendered but off by default (Q10).

The chart's design, the measured times and memory, and the citations for each Spring Boot, Helm and kind setting are added as the plan's tasks land.

## Chart

The chart is `deploy/helm/railguard`. It mirrors `deploy/compose/docker-compose.yml`: the same images and digests, environment, memory limits and probe commands. `scripts/k8s-chart-check.sh` renders it with `helm template` and checks it against compose, so the two can't drift silently. `make check` runs the script when `helm@3` is installed and prints that it skipped it otherwise. No CI job runs `make check`, so the chart is checked locally only.

### Services and release layout

All objects go in the release namespace, `railguard`.

| Service | Type | Ports | Backs |
| --- | --- | --- | --- |
| `kafka` | ClusterIP | 9092 | Kafka StatefulSet, PLAINTEXT listener |
| `kafka-external` | NodePort 30094 | 9094 | Kafka EXTERNAL listener, for the host through kind's port mapping `127.0.0.1:9094` |
| `postgres` | ClusterIP | 5432 | Postgres StatefulSet |
| `objectstore` | ClusterIP | 8333, 9333, 19333, 8888, 18888 | SeaweedFS StatefulSet: S3, master and its gRPC, filer and its gRPC |
| `registry-api` | ClusterIP | 8081 | registry-api Deployment |

- `apps.enabled=false` renders only the infrastructure: the Secret, the three StatefulSets, their Services and the two hook Jobs. Task 6 installs that first, migrates the inventory from the host through a port-forward, then upgrades with `apps.enabled=true`, as `make up` migrates before registry-api and the scorer start.
- The Deployments are `registry-api`, `scorer` (2 replicas) and `monitor`. `trainer-worker` renders only with `trainerWorker.enabled=true` (D5); its `hostPath` volumes point inside the kind node, so enabling it also needs `extraMounts` in the kind config.
- Every pod sets `enableServiceLinks: false`. Without it, Kubernetes injects `KAFKA_SERVICE_HOST`, `KAFKA_PORT` and similar variables for the `kafka` Service, and the `apache/kafka` image reads every `KAFKA_*` variable as a broker setting.
- Credentials come only from the Secret `railguard`, filled from the values `secret.*`. Each uses Helm's `required`, so the chart doesn't render without them. The check renders the chart with `.env.example`'s values and fails if `railguard-local-only` appears in any object other than the Secret.
- Upstream images carry compose's digests. The four `railguard/*` images carry a tag and `imagePullPolicy: Never`, because they exist only in the node after `kind load docker-image`.
- Persistent volumes come from kind's default `standard` StorageClass. Postgres keeps its data in a `pgdata` subdirectory of the volume.

### Kafka listeners and quorum

One KRaft node with both roles and compose's environment, except one variable. `KAFKA_CONTROLLER_QUORUM_VOTERS` is `1@localhost:9093` instead of `1@kafka:9093`: the only voter is the pod itself, and no Service publishes the controller port. The listeners are `PLAINTEXT://:9092,CONTROLLER://:9093,EXTERNAL://:9094`, advertised as `PLAINTEXT://kafka:9092,EXTERNAL://127.0.0.1:9094`. Pods reach the broker through the `kafka` Service; the host reaches EXTERNAL through NodePort 30094 and kind's port mapping on the worker.

The `kafka` Service sets `publishNotReadyAddresses: true`. The readiness probe, compose's `kafka-broker-api-versions.sh` with `KAFKA_HEAP_OPTS=-Xmx128m`, bootstraps on `localhost:9092`, then follows the advertised `kafka:9092`. Without the flag, that name has no endpoint until the pod is Ready, and the pod can't become Ready.

### Hook Jobs

`kafka-topics` runs `files/create-topics.sh`, an exact copy of compose's script (the check compares them), from a ConfigMap. `objectstore-bucket` runs compose's `weed shell` bucket command. Both are `post-install,post-upgrade` hooks with `hook-delete-policy: before-hook-creation` and `backoffLimit: 6`, and both are idempotent.

Helm's hook documentation says that with `--wait`, Helm waits until every release resource is ready and only then runs the `post-install` hooks, and that it waits for a hook Job to complete, failing the release if the Job fails. So under `helm upgrade --install --wait`, the Jobs start only after Kafka and SeaweedFS are Ready, which replaces compose's `depends_on: service_healthy`. The consequence: every `helm upgrade`, the scorer's image change in the rollout demo included, reruns both Jobs after the upgraded resources are Ready. The scripts make that harmless.

### Scorer

- `replicas: 2`, `RollingUpdate` with `maxUnavailable: 0` and `maxSurge: 1`, and `minReadySeconds: 10`, so a pod that reaches RUNNING and drops straight into a rebalance isn't counted available at once.
- Readiness on `/actuator/health/readiness` every 5 s. Liveness on `/actuator/health/liveness` every 10 s with `failureThreshold: 6`, so a restart needs 60 s of failures. A startup probe on the liveness path allows 240 s (48 × 5 s). The first registry sync runs before the web server answers: 6 attempts with about 31 s of backoff, and an attempt can wait out up to three 10 s registry timeouts if registry-api accepts connections but hangs, about 211 s at worst plus JVM start. 120 s, the first setting, covered only the backoff (found by the final M9 review).
- `terminationGracePeriodSeconds: 60`: `ScorerStreams.stop()` closes with `LEAVE_GROUP` and a 30 s timeout.
- Memory: request 1 GiB, limit 2 GiB (D4). The state directory is an `emptyDir`; every store is changelogged, so a new pod restores from Kafka.

### Helm 3 documentation used

- Chart hooks: the hook types, the `--wait` ordering, waiting for hook Jobs, `hook-delete-policy`. https://helm.sh/docs/v3/topics/charts_hooks/ (read 20 Dec 2026, page version 3.22.2).
- The `required` and `include` functions. https://helm.sh/docs/v3/howto/charts_tips_and_tricks/
- `.Files.Get`, for the topics script in a ConfigMap. https://helm.sh/docs/v3/chart_template_guide/accessing_files/

The Kubernetes fields (`enableServiceLinks`, `publishNotReadyAddresses`, probes, `minReadySeconds`) aren't yet cited from the Kubernetes documentation; the values used were checked on the cluster (below), not against the reference pages.

## Probes

Liveness is `livenessState` plus `streamsLiveness`: UP through CREATED, REBALANCING, RUNNING and PENDING_SHUTDOWN, and DOWN in ERROR, PENDING_ERROR, or NOT_RUNNING after a start. So Kubernetes restarts a dead Streams client and leaves a rebalancing or stopping one alone. Readiness is `readinessState`, `streams` (RUNNING only) and `modelReadiness` (UP once the first model sync has settled on a champion or rules only), with details always shown. Over HTTP, `modelReadiness` is UP in practice: `ModelSync.start()` is a bean init method that finishes before the web server answers, so the rule rests on that order plus `streams`. With Streams off, `streams` reports DOWN `state=DISABLED`, because Spring Boot fails startup on a missing group member (13bd12f).

Spring Boot 4.2 reference pages relied on:

- Kubernetes probes: https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes
- Adding indicators to a probe group: https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes.external-state
- Health groups, membership validation and `show-details`: https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.health.groups
- Contributor names (the bean name less a `HealthIndicator` suffix): https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.health.writing-custom-health-indicators

## Cluster: `make k8s-up` and `make k8s-down`

- `deploy/kind/cluster.yaml`: cluster `railguard`, one control plane and one worker, both on D2's node image. The worker maps container port 30094 (the `kafka-external` NodePort) to `127.0.0.1:9094` on the host, so `rg-sim` and `rg-load` use the same address as with compose. Keys from kind's configuration page: per-node `image`, `extraPortMappings` with `listenAddress`. https://kind.sigs.k8s.io/docs/user/configuration/
- `scripts/k8s-up.sh` refuses to start while any container of this repo's compose file runs, whatever its project name ("run make down first ..."), before it creates anything. It creates the cluster if `kind get clusters` doesn't list it, builds the four images (`railguard/scorer:k8s-1`, tagged again as `k8s-2`, and `railguard/{registry-api,monitor,trainer}:k8s`) and loads them into the worker with `kind load docker-image`.
- Upstream images are loaded too, so the node never pulls from Docker Hub. `kind load docker-image` fails for them: Docker 29.5.2 on Colima uses the containerd image store, holds only the arm64 content of each multi-arch image, and kind imports with `ctr images import --all-platforms` ("content digest ... not found"). The script saves each image by its tag (an untagged image, like the digest-pulled `postgres`, imports without a name, so it tags the pinned digest first), imports it into the worker with `ctr -n k8s.io images import` for the local platform only, which keeps the original index digest, and tags `docker.io/<repo>@sha256:<digest>` so CRI resolves the pod's `repo:tag@digest` reference. Every pod event read "already present on machine"; no image was pulled.
- Credentials reach the cluster through a `mktemp` values file with mode 600, removed on exit, and `-f`. Nothing passes them with `--set` or on a command line. Rollouts use `--reuse-values`.
- First run: install with `apps.enabled=false --wait`, migrate through `kubectl port-forward svc/postgres 15432:5432` with `POSTGRES_PORT=15432 uv run rg-wb db upgrade`, then upgrade with `apps.enabled=true --wait`. A rerun skips the infrastructure install, keeps the deployed scorer tag (read with `helm get values -a`), and changes no pod.
- `make k8s-down` runs `kind delete cluster --name railguard`, which deletes the cluster's volumes (Q5).

### Measured (20 Dec 2026, Apple M5 Pro, Colima 8 CPUs, 10 GiB, Docker sees 9.7 GiB; branch commit 4404fdb)

- `make k8s-up` from no cluster: 142 s, exit 0, every pod Running and Ready, both scorer readiness bodies `UP` with `streams` `RUNNING` and `modelReadiness` `model=rules-only`. Docker's image cache and Gradle's build cache were warm.
- `make k8s-up` on the running cluster: 46 s and 47 s, exit 0; the same seven pod names and restart counts (all 0) before and after.
- One scorer rollout with no load, from `helm upgrade --reuse-values --set images.scorer.tag=k8s-2` to the last old pod deleted: 38.8 s. Rolling back to `k8s-1`: 33.8 s. `helm upgrade` itself returns after about 15 s, because it waits for the two hook Jobs (`kafka-topics` takes 13 to 14 s).
- Refusal: after `make k8s-down` and `docker compose ... up -d postgres`, `make k8s-up` printed the refusal and exited 2; `kind get clusters` listed nothing. `make down` stopped that container.
- Memory: the worker node's allocatable memory is 10,160,756 KiB (the whole VM; kind doesn't reserve any). During the idle rollback the worker node container peaked at 2,376 MiB and the control plane at 848 MiB. During the three passing demo rollouts under load, the worker node peaked at 4,161, 4,086 and 4,311 MiB, the control plane at 929 to 949 MiB. Per pod, working set peaks were Kafka 1,286 to 1,326 MiB (limit 1,536 MiB), each scorer 776 to 1,051 MiB (request 1 GiB, limit 2 GiB), Postgres 311 MiB, monitor 96 MiB, registry-api 75 MiB, SeaweedFS 73 MiB. No pod was OOM-killed, evicted or unschedulable, so D4 stands. Sampled every 2 s with `docker stats` on the node containers and `crictl stats` in the worker.

## Rolling-update demo: `make k8s-demo`

`make k8s-demo` (alias `demo-m9`) runs `make k8s-up`, then `scripts/k8s-demo.sh`. It generates a dev world with a fresh seed (`K8S_DEMO_SEED`, default the time) and replays days 1 to 8 at 1,000 a second (about 145,000 payments and 152 s, sized as three idle rollouts of 40 s plus 30 s; `K8S_DEMO_DAYS` overrides). 20 s in, it runs `helm upgrade --reuse-values --set images.scorer.tag=<the other tag>`, waits for `kubectl rollout status` and for every pod with the old `pod-template-hash` to be deleted, then collects with `rg-load collect --run-id k8s-demo-<seed>`. It fails unless a rollout happened, the replay was running at its start and still running at its end, no old pod remains, two new pods are Ready, no scorer pod restarted, decisions exist before and after the rollout (`decided_around` with `vm_clock_skew` on `railguard-worker`), nothing was lost or duplicated, the DLQ is empty, and the collector didn't time out.

`k8s-1` and `k8s-2` are the same image under two tags: the demo proves the rollout, not a code change. Rules only, from an empty inventory (D3). Synthetic data.

### Runs (20 Dec 2026, same hardware, on AC power; branch commit 4404fdb plus `scripts/k8s-demo.sh` as committed with this section)

| Run | Seed | Rollout | Rollout time | Payments | Lost | Duplicates | DLQ | Longest decision gap | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Check 1: `K8S_DEMO_NEXT_TAG` = deployed tag | 1797824268 | none | 16.9 s (hook Jobs only) | 145,623 | 0 | 0 | 0 | 159 ms | FAIL: "a rollout happened", "no pod with the old hash remains (2)" |
| Check 2: `K8S_DEMO_DAYS=2` | 1797824447 | k8s-1 → k8s-2 | 39.9 s | 38,271 | 0 | 0 | 0 | 223 ms | FAIL: "replay still running at the rollout's end", "decisions exist from after the rollout" |
| 1 | 1797824591 | k8s-2 → k8s-1 | 37.7 s | 145,306 | 0 | 0 | 0 | 2,834 ms | FAIL, a script bug: a rollback reuses the old ReplicaSet, and the script took the newest-created ReplicaSet as the new one, so "a rollout happened" and "2 pods with the new hash are Ready (0)" failed although two new pods were Ready. Fixed to read the ReplicaSet with `spec.replicas > 0`; no check changed. |
| 2 | 1797824830 | k8s-1 → k8s-2 | 41.6 s | 145,078 | 0 | 0 | 0 | 2,917 ms | pass |
| 3 | 1797825061 | k8s-2 → k8s-1 | 43.7 s | 145,808 | 0 | 0 | 0 | 2,902 ms | pass |
| 4 | 1797825288 | k8s-1 → k8s-2 | 37.9 s | 145,461 | 0 | 0 | 0 | 3,737 ms | pass |

Background load: ten stray `yes` processes, left by the M9 CI session, held 10 of the laptop's 15 cores from 21:55 EST on 20 Dec until 21 Dec, so these runs were taken under that load, as were the times in "Measured" above. The pass and fail results and the lost, duplicate and DLQ counts don't depend on load. The clean rerun in M9 Task 10 (21 Dec 2026, `main` at 01eb125, load average about 2.5, seed 1797834655) passed with 145,946 payments, a 37.8 s rollout, 0 lost, 0 duplicates, an empty DLQ, no restarts and a longest pause of 3.1 s, so the load changed these numbers little; that run took 346 s from no cluster.

After the final review's chart changes (startup probe 240 s, no service account token), `make k8s-demo` passed again on 21 Dec 2026 at 1239d35: seed 1797871682, 145,767 payments, rollout 47.4 s, 0 lost, 0 duplicates, an empty DLQ, no restarts, longest pause 2.9 s, 342 s from no cluster (load average about 7 at the start).

Each `make k8s-demo` took 224 to 227 s, its `make k8s-up` rerun included. In every pass the scorer pods' restart counts were 0, and the `k8s-up` rerun at the start kept the pods the previous run left.

Decisions paused for about 3 s during these rollouts (the longest gap between consecutive decisions; 159 to 223 ms without a rollout). That figure hid longer waits: the partitions whose tasks were moving stood still, and the others carried on with wrong features (ADR-018).

Update, 22 Dec 2026: every payment now waits for a moving task, and the scorer's heartbeat and session timeout are shorter so that tasks move faster (ADR-018). `make k8s-demo` at 723b221 passed with 145,844 payments, a rollout of 32.3 s and a longest pause of 1.5 s; with the default timeouts the pause was 27.6 s (d2344db). Killing one of the two scorers during 50,000 payments at 1,000 a second paused decisions for 10.0 s, against 46.9 s, and left no wrong feature either time.

Logs from a rolling update in plain containers on the same day answer two questions that this ADR had left open. `LEAVE_GROUP` does work for the scorer's dynamic members: the group reassigned a stopping scorer's tasks 0.3 s after its last thread left. And the assignor gives a new scorer only the tasks with little state at first, which are the duplicate check's. It keeps the others on the old scorers and warms up one or two of them on the new one. When an old scorer stops, most of its tasks go to the other old one, so many of them move twice. This was the scorer's first work as two instances.

Not covered: a rollout that changes code, a champion model in the cluster, and Prometheus or Grafana (D3). The trainer worker was never enabled. No CI job runs the chart check or the demo.
