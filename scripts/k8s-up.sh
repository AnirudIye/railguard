#!/bin/bash
# Railguard on a local kind cluster (spec 12.5, ADR-015). Creates the cluster if it's missing,
# builds and loads the images, installs the infrastructure on the first run, migrates the inventory
# from the host through a port-forward (as make up does), then installs or upgrades the
# applications. A rerun changes nothing that is running. Synthetic data only.
set -euo pipefail
cd "$(dirname "$0")/.."

HELM=${HELM:-$(brew --prefix helm@3)/bin/helm}
CLUSTER=railguard
NS=railguard
CTX=kind-$CLUSTER
kc() { kubectl --context "$CTX" -n "$NS" "$@"; }
helm_() { "$HELM" --kube-context "$CTX" -n "$NS" "$@"; }
step() { echo "k8s-up: $*"; }
fail() { echo "k8s-up: $*" >&2; exit 1; }

[ -f .env ] || fail "no .env: run make bootstrap first"

# 1. The compose stack and the cluster don't both fit in the VM, and both use port 9094.
# Found by its compose file, because a second stack has another project name. Not grep -q: it would
# close the pipe early, and pipefail would then hide the match.
if docker ps --format '{{.Label "com.docker.compose.project.config_files"}}' \
  | grep '/deploy/compose/docker-compose\.yml' > /dev/null; then
  fail "run make down first (with the stack's COMPOSE_PROJECT_NAME, if it has one): the compose stack and the cluster don't both fit in the VM, and both use port 9094"
fi

# 2. The cluster.
if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  step "cluster $CLUSTER exists"
else
  step "creating cluster $CLUSTER"
  kind create cluster --config deploy/kind/cluster.yaml --wait 120s || fail "kind create cluster failed"
fi

# 3. Images. k8s-1 and k8s-2 are the same scorer image under two tags, for the rollout demo.
step "building images"
(cd java && ${GRADLE:-./gradlew} -q :scorer:bootJar) || fail "the scorer jar didn't build"
docker build -q -t railguard/scorer:k8s-1 java/scorer > /dev/null || fail "scorer image build failed"
docker tag railguard/scorer:k8s-1 railguard/scorer:k8s-2
for pair in registry_api:registry-api rg_monitor:monitor rg_train:trainer; do
  docker build -q -f "py/${pair%%:*}/Dockerfile" -t "railguard/${pair##*:}:k8s" . > /dev/null \
    || fail "railguard/${pair##*:} image build failed"
done
for ref in railguard/scorer:k8s-1 railguard/scorer:k8s-2 railguard/registry-api:k8s railguard/monitor:k8s \
  railguard/trainer:k8s; do
  kind load docker-image --name "$CLUSTER" --nodes "$CLUSTER-worker" "$ref" > /dev/null \
    || fail "kind load docker-image $ref failed"
done
# The upstream images too, so the node never pulls them from Docker Hub. kind load imports with
# --all-platforms, which fails for a multi-arch image Docker holds only for arm64; importing the
# local platform keeps the original index digest, and two tags let CRI resolve the pod's reference.
node() { docker exec -i "$CLUSTER-worker" "$@"; }
upstream=$(uv run python - <<'PY'
import yaml
images = yaml.safe_load(open("deploy/helm/railguard/values.yaml"))["images"]
for name in ("kafka", "postgres", "seaweedfs"):
    i = images[name]
    print(f"{i['repository']}:{i['tag']}")
PY
)
for ref in $upstream; do
  node crictl inspecti "$ref" > /dev/null 2>&1 && continue
  docker image inspect "$ref" > /dev/null 2>&1 || docker pull -q "$ref" > /dev/null || fail "can't get $ref"
  repo=${ref%%:*}
  [[ $repo == */* ]] || repo=library/$repo
  digest=${ref#*@}
  # Saved by tag, so the archive names the image (an untagged image imports without a name).
  tagged=${ref%@*}
  named=docker.io/$repo:${tagged#*:}
  docker tag "$ref" "$tagged"
  docker save "$tagged" | node ctr -n k8s.io images import --snapshotter=overlayfs - > /dev/null \
    || fail "importing $ref into the node failed"
  node ctr -n k8s.io images tag --force "$named" "docker.io/$repo@$digest" > /dev/null
  node crictl inspecti "$ref" > /dev/null || fail "the node can't resolve $ref after the import"
done

# 4. Credentials from .env reach the cluster only through this file (never --set or argv).
values=$(mktemp)
trap 'rm -f "$values"; [ -z "${pf:-}" ] || kill "$pf" 2>/dev/null || true' EXIT
chmod 600 "$values"
(
  set -a
  # shellcheck source=/dev/null
  . ./.env
  set +a
  # JSON is valid YAML and escapes any quote or backslash in a credential.
  uv run python -c 'import json, os
keys = {"postgresUser": "POSTGRES_USER", "postgresPassword": "POSTGRES_PASSWORD",
        "postgresDb": "POSTGRES_DB", "s3AccessKey": "S3_ACCESS_KEY", "s3SecretKey": "S3_SECRET_KEY"}
print(json.dumps({"secret": {k: os.environ[v] for k, v in keys.items()}}))' > "$values"
)

# 5. First install: the infrastructure only, so the inventory is migrated before the apps start.
scorer_tag=k8s-1
if helm_ status railguard > /dev/null 2>&1; then
  # Keep the deployed scorer tag (the demo may have rolled to k8s-2), so a rerun restarts nothing.
  scorer_tag=$(helm_ get values railguard -a -o json \
    | uv run python -c "import json,sys; print(json.load(sys.stdin)['images']['scorer']['tag'])")
  step "release exists; scorer tag $scorer_tag"
else
  step "installing the infrastructure"
  helm_ upgrade --install railguard deploy/helm/railguard --create-namespace -f "$values" \
    --set apps.enabled=false --wait --timeout 10m || fail "the infrastructure install failed"
fi

# 6. Migrate the inventory from the host (idempotent).
step "migrating the inventory through a port-forward"
kc port-forward svc/postgres 15432:5432 > /dev/null 2>&1 &
pf=$!
for _ in $(seq 30); do nc -z 127.0.0.1 15432 2> /dev/null && break; sleep 1; done
nc -z 127.0.0.1 15432 2> /dev/null || fail "the Postgres port-forward didn't open in 30 s"
# Another listener on 15432 (an orphaned port-forward) would answer nc while ours failed to bind.
kill -0 "$pf" 2> /dev/null || fail "the port-forward exited: is 127.0.0.1:15432 already in use?"
POSTGRES_PORT=15432 uv run rg-wb db upgrade || fail "rg-wb db upgrade failed"
kill "$pf" 2> /dev/null || true
wait "$pf" 2> /dev/null || true
pf=

# 7. The applications.
step "installing or upgrading the applications"
helm_ upgrade --install railguard deploy/helm/railguard -f "$values" --set apps.enabled=true \
  --set "images.scorer.tag=$scorer_tag" --wait --timeout 10m || fail "the application install failed"

# 8. What runs, and each scorer's readiness.
kc get pods -o wide
for pod in $(kc get pods -l app.kubernetes.io/name=scorer -o name); do
  echo "$pod readiness: $(kubectl --context "$CTX" get --raw \
    "/api/v1/namespaces/$NS/pods/${pod#pod/}:8080/proxy/actuator/health/readiness")"
done
step "done; Kafka is at 127.0.0.1:9094"
