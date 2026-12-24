#!/bin/bash
# Lints and renders the Helm chart, then checks the rendered manifests against compose and the
# rules in ADR-015. Needs Helm 3 (helm@3) and no cluster. Run from the repo root (make check).
set -euo pipefail

HELM=${HELM:-$(brew --prefix helm@3)/bin/helm}
CHART=deploy/helm/railguard
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

[ -f "$CHART/Chart.yaml" ] || { echo "k8s-chart-check: $CHART/Chart.yaml is missing" >&2; exit 1; }

# The credentials k8s-up passes in come from .env; .env.example's stand in for them here.
values=$tmp/secret-values.yaml
(
  umask 077
  set -a
  # shellcheck source=/dev/null
  . ./.env.example
  set +a
  # JSON is valid YAML and escapes any quote or backslash in a credential.
  uv run python -c 'import json, os
keys = {"postgresUser": "POSTGRES_USER", "postgresPassword": "POSTGRES_PASSWORD",
        "postgresDb": "POSTGRES_DB", "s3AccessKey": "S3_ACCESS_KEY", "s3SecretKey": "S3_SECRET_KEY"}
print(json.dumps({"secret": {k: os.environ[v] for k, v in keys.items()}}))' > "$values"
)

"$HELM" lint --strict "$CHART" -f "$values"
render() { "$HELM" template railguard "$CHART" --namespace railguard -f "$values" "$@"; }
render > "$tmp/all.yaml"
render --set apps.enabled=false > "$tmp/infra.yaml"
render --set trainerWorker.enabled=true > "$tmp/worker.yaml"
if render --set secret.postgresPassword= > /dev/null 2>&1; then
  echo "k8s-chart-check: the chart renders without a Postgres password" >&2
  exit 1
fi

cmp "$CHART/files/create-topics.sh" deploy/compose/kafka/create-topics.sh \
  || { echo "k8s-chart-check: files/create-topics.sh differs from compose's" >&2; exit 1; }

uv run python - "$tmp" <<'PY'
import sys
from pathlib import Path

import yaml

tmp = Path(sys.argv[1])
compose = yaml.safe_load(Path("deploy/compose/docker-compose.yml").read_text())["services"]
PASSWORD = "railguard-local-only"
LOCAL = ("railguard/scorer:", "railguard/registry-api:", "railguard/monitor:", "railguard/trainer:")
failures: list[str] = []


def check(ok: bool, message: str) -> None:
    if not ok:
        failures.append(message)


def load(name: str) -> list[dict]:
    return [d for d in yaml.safe_load_all((tmp / name).read_text()) if d]


def pod_spec(doc: dict) -> dict | None:
    if doc["kind"] in ("Deployment", "StatefulSet", "Job"):
        return doc["spec"]["template"]["spec"]
    return None


def find(docs: list[dict], kind: str, name: str) -> dict:
    for d in docs:
        if d["kind"] == kind and d["metadata"]["name"] == name:
            return d
    raise SystemExit(f"k8s-chart-check: no {kind} {name} rendered")


def container(doc: dict) -> dict:
    return pod_spec(doc)["containers"][0]


def env(doc: dict) -> dict:
    return {e["name"]: e.get("value", e.get("valueFrom")) for e in container(doc).get("env", [])}


def memory_limit(doc: dict) -> str:
    return container(doc)["resources"]["limits"]["memory"]


everything = load("all.yaml")
infra = load("infra.yaml")

for name, docs in (("default", everything), ("apps off", infra), ("worker on", load("worker.yaml"))):
    for d in docs:
        label = f"{d['kind']}/{d['metadata']['name']} ({name})"
        if d["kind"] != "Secret":
            check(PASSWORD not in yaml.safe_dump(d), f"{label}: a credential outside the Secret")
        spec = pod_spec(d)
        if spec is None:
            continue
        check(spec.get("enableServiceLinks") is False, f"{label}: enableServiceLinks is not false")
        check(spec.get("automountServiceAccountToken") is False, f"{label}: service account token mounted")
        for c in spec.get("initContainers", []) + spec["containers"]:
            image = c["image"]
            check("@sha256:" in image or image.startswith(LOCAL), f"{label}: image {image} unpinned")

kinds = {d["kind"] for d in infra}
check("Deployment" not in kinds, "apps.enabled=false still renders a Deployment")
for kind, name in (
    ("StatefulSet", "kafka"),
    ("StatefulSet", "postgres"),
    ("StatefulSet", "objectstore"),
    ("Job", "kafka-topics"),
    ("Job", "objectstore-bucket"),
):
    find(infra, kind, name)

# Kafka: compose's broker, except the quorum voter, which the pod reaches on localhost.
kafka = find(everything, "StatefulSet", "kafka")
check(container(kafka)["image"] == compose["kafka"]["image"], "kafka image differs from compose")
kenv = env(kafka)
expected = {k: str(v) for k, v in compose["kafka"]["environment"].items()}
expected["KAFKA_CONTROLLER_QUORUM_VOTERS"] = "1@localhost:9093"
check(kenv == expected, f"kafka env differs from compose: {sorted(set(kenv.items()) ^ set(expected.items()))}")
check(kenv.get("KAFKA_LISTENERS") == "PLAINTEXT://:9092,CONTROLLER://:9093,EXTERNAL://:9094", "kafka listeners")
check(
    kenv.get("KAFKA_ADVERTISED_LISTENERS") == "PLAINTEXT://kafka:9092,EXTERNAL://127.0.0.1:9094",
    "kafka advertised listeners",
)
probe = " ".join(container(kafka).get("readinessProbe", {}).get("exec", {}).get("command", []))
check(
    "kafka-broker-api-versions.sh" in probe and "KAFKA_HEAP_OPTS=-Xmx128m" in probe,
    "kafka readiness probe is not compose's small-heap kafka-broker-api-versions.sh",
)

services = {d["metadata"]["name"]: d for d in everything if d["kind"] == "Service"}
for name in ("kafka", "kafka-external", "postgres", "objectstore"):
    check(name in services, f"no Service {name}")
    check(services.get(name, {}).get("metadata", {}).get("namespace") == "railguard", f"Service {name} namespace")
ports = lambda name: {p["port"]: p for p in services.get(name, {}).get("spec", {}).get("ports", [])}  # noqa: E731
check(services.get("kafka", {}).get("spec", {}).get("type", "ClusterIP") == "ClusterIP", "kafka is not ClusterIP")
check(set(ports("kafka")) == {9092}, "kafka Service ports")
external = services.get("kafka-external", {}).get("spec", {})
check(external.get("type") == "NodePort", "kafka-external is not a NodePort")
check(
    [(p.get("nodePort"), p.get("targetPort")) for p in external.get("ports", [])] == [(30094, 9094)],
    "kafka-external is not NodePort 30094 to 9094",
)
check(set(ports("postgres")) == {5432}, "postgres Service ports")
check(set(ports("objectstore")) == {8333, 9333, 19333, 8888, 18888}, "objectstore Service ports")

store_probe = " ".join(container(find(everything, "StatefulSet", "objectstore"))["readinessProbe"]["exec"]["command"])
check("cluster/status" in store_probe and "IsLeader" in store_probe, "objectstore readiness ignores the raft leader")

for name, limit in (("kafka", "1536Mi"), ("postgres", "1Gi"), ("objectstore", "512Mi")):
    check(memory_limit(find(everything, "StatefulSet", name)) == limit, f"{name} memory limit is not {limit}")

for name in ("kafka-topics", "objectstore-bucket"):
    job = find(everything, "Job", name)
    notes = job["metadata"].get("annotations", {})
    check(notes.get("helm.sh/hook") == "post-install,post-upgrade", f"{name} is not a post-install,post-upgrade hook")
    check(notes.get("helm.sh/hook-delete-policy") == "before-hook-creation", f"{name} hook-delete-policy")
    check(job["spec"].get("backoffLimit") == 6, f"{name} backoffLimit is not 6")

# Applications (Task 5).
worker_docs = load("worker.yaml")
deployments = {d["metadata"]["name"]: d for d in everything if d["kind"] == "Deployment"}
check(set(deployments) == {"registry-api", "scorer", "monitor"}, f"Deployments rendered: {sorted(deployments)}")
check(not any(d["kind"] == "Deployment" and d["metadata"]["name"] == "trainer-worker" for d in everything),
      "trainer-worker renders while trainerWorker.enabled is false")
check(set(ports("registry-api")) == {8081}, "registry-api Service ports")

for docs in (everything, worker_docs):
    for d in docs:
        spec = pod_spec(d)
        for c in (spec or {}).get("containers", []):
            if c["image"].startswith(LOCAL):
                check(c.get("imagePullPolicy") == "Never", f"{d['metadata']['name']}: imagePullPolicy is not Never")


def resolve(value: object) -> object:
    """Compose's value with its ${X:-default} resolved; None for a ${X:?...} credential."""
    text = str(value)
    if text.startswith("${") and ":?" in text:
        return None
    if text.startswith("${") and ":-" in text:
        return text[text.index(":-") + 2 : -1]
    return text


def check_env(deployment: dict, service: str) -> None:
    chart = env(deployment)
    want = {k: resolve(v) for k, v in compose[service]["environment"].items()}
    check(set(chart) == set(want), f"{service} env names differ from compose: {sorted(set(chart) ^ set(want))}")
    for k, v in want.items():
        got = chart.get(k)
        if v is None:
            check(isinstance(got, dict) and "secretKeyRef" in got, f"{service} {k} is not read from the Secret")
        else:
            check(got == v, f"{service} {k} is {got!r}, compose has {v!r}")


def http_probe(doc: dict, kind: str) -> dict:
    return container(doc).get(kind, {})


for name, port, limit in (("registry-api", 8081, "512Mi"), ("monitor", 9102, "768Mi")):
    d = deployments.get(name)
    if d is None:
        continue
    check_env(d, name)
    get = http_probe(d, "readinessProbe").get("httpGet", {})
    check(get.get("path") == "/healthz" and get.get("port") == port, f"{name} readiness is not /healthz on {port}")
    check(memory_limit(d) == limit, f"{name} memory limit is not {limit}")

scorer = deployments.get("scorer")
if scorer is not None:
    check_env(scorer, "scorer")
    spec = scorer["spec"]
    check(spec.get("replicas") == 2, "scorer replicas is not 2")
    rolling = spec.get("strategy", {}).get("rollingUpdate", {})
    check(rolling.get("maxUnavailable") == 0 and rolling.get("maxSurge") == 1, "scorer rollingUpdate is not 0/1")
    check(spec.get("minReadySeconds") == 10, "scorer minReadySeconds is not 10")
    ready = http_probe(scorer, "readinessProbe")
    live = http_probe(scorer, "livenessProbe")
    check(ready.get("httpGet", {}).get("path") == "/actuator/health/readiness", "scorer readiness path")
    check(live.get("httpGet", {}).get("path") == "/actuator/health/liveness", "scorer liveness path")
    check(
        live.get("failureThreshold", 3) * live.get("periodSeconds", 10) >= 60,
        "scorer liveness restarts a pod in under 60 s",
    )
    check(pod_spec(scorer).get("terminationGracePeriodSeconds", 30) >= 45, "scorer grace period under 45 s")
    resources = container(scorer).get("resources", {})
    check(resources.get("limits", {}).get("memory") == "2Gi", "scorer memory limit is not 2Gi")
    check(resources.get("requests", {}).get("memory") == "1Gi", "scorer memory request is not 1Gi")
    state_dir = env(scorer).get("SCORER_STREAMS_STATEDIR")
    mounts = {m["mountPath"]: m["name"] for m in container(scorer).get("volumeMounts", [])}
    volumes = {v["name"]: v for v in pod_spec(scorer).get("volumes", [])}
    check("emptyDir" in volumes.get(mounts.get(state_dir, ""), {}), "scorer state directory is not an emptyDir")

trainer = [d for d in worker_docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "trainer-worker"]
check(len(trainer) == 1, "trainerWorker.enabled=true does not render trainer-worker")
if trainer:
    check_env(trainer[0], "trainer-worker")
    mounts = {m["name"]: m["mountPath"] for m in container(trainer[0]).get("volumeMounts", [])}
    host = {v["name"] for v in pod_spec(trainer[0]).get("volumes", []) if "hostPath" in v}
    check(
        {mounts.get(n) for n in host} == {"/data/runs", "/app/artifacts"},
        "trainer-worker lacks hostPath volumes for data/runs and artifacts",
    )

for d in deployments.values():
    check("readinessProbe" in container(d), f"{d['metadata']['name']} has no readiness probe")

if failures:
    print("k8s-chart-check: FAIL", *failures, sep="\n  ", file=sys.stderr)
    sys.exit(1)
print("k8s-chart-check: OK")
PY
