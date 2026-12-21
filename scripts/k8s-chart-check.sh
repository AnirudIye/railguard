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
  cat > "$values" <<EOF
secret:
  postgresUser: "$POSTGRES_USER"
  postgresPassword: "$POSTGRES_PASSWORD"
  postgresDb: "$POSTGRES_DB"
  s3AccessKey: "$S3_ACCESS_KEY"
  s3SecretKey: "$S3_SECRET_KEY"
EOF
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

if failures:
    print("k8s-chart-check: FAIL", *failures, sep="\n  ", file=sys.stderr)
    sys.exit(1)
print("k8s-chart-check: OK")
PY
