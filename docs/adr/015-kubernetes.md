# ADR-015: Kubernetes on kind with a minimal Helm chart

Status: proposed, 20 Dec 2026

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
- Readiness on `/actuator/health/readiness` every 5 s. Liveness on `/actuator/health/liveness` every 10 s with `failureThreshold: 6`, so a restart needs 60 s of failures. A startup probe on the liveness path allows 120 s, which covers the first registry sync's retries (about 31 s of backoff) before the web server answers.
- `terminationGracePeriodSeconds: 60`: `ScorerStreams.stop()` closes with `LEAVE_GROUP` and a 30 s timeout.
- Memory: request 1 GiB, limit 2 GiB (D4). The state directory is an `emptyDir`; every store is changelogged, so a new pod restores from Kafka.

### Helm 3 documentation used

- Chart hooks: the hook types, the `--wait` ordering, waiting for hook Jobs, `hook-delete-policy`. https://helm.sh/docs/v3/topics/charts_hooks/ (read 20 Dec 2026, page version 3.22.2).
- The `required` and `include` functions. https://helm.sh/docs/v3/howto/charts_tips_and_tricks/
- `.Files.Get`, for the topics script in a ConfigMap. https://helm.sh/docs/v3/chart_template_guide/accessing_files/

The Kubernetes fields (`enableServiceLinks`, `publishNotReadyAddresses`, probes, `minReadySeconds`) still need their Kubernetes documentation citations; Task 6 adds them with the kind settings.

## Probes

Liveness is `livenessState` plus `streamsLiveness`: UP through CREATED, REBALANCING, RUNNING and PENDING_SHUTDOWN, and DOWN in ERROR, PENDING_ERROR, or NOT_RUNNING after a start. So Kubernetes restarts a dead Streams client and leaves a rebalancing or stopping one alone. Readiness is `readinessState`, `streams` (RUNNING only) and `modelReadiness` (UP once the first model sync has settled on a champion or rules only), with details always shown. Over HTTP, `modelReadiness` is UP in practice: `ModelSync.start()` is a bean init method that finishes before the web server answers, so the rule rests on that order plus `streams`. With Streams off, `streams` reports DOWN `state=DISABLED`, because Spring Boot fails startup on a missing group member (13bd12f).

Spring Boot 4.2 reference pages relied on:

- Kubernetes probes: https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes
- Adding indicators to a probe group: https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes.external-state
- Health groups, membership validation and `show-details`: https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.health.groups
- Contributor names (the bean name less a `HealthIndicator` suffix): https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.health.writing-custom-health-indicators
