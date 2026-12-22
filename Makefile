# Railguard tasks. Compatible with GNU Make 3.81 (the macOS default).
# Targets are added in the milestone where they first work (spec 5.4).

# Override to run the wrapper elsewhere, e.g. inside a JDK container when no JDK is installed.
GRADLE ?= ./gradlew
COMPOSE = docker compose --env-file .env -f deploy/compose/docker-compose.yml
# COMPOSE_PROJECT_NAME=other make up runs a second stack with volumes of its own, one at a time:
# both use the same ports. The recipe's shell works out the name, because $(shell) in make 3.81
# misses one given after make.
PROJECT = $$($(COMPOSE) config | sed -n 's/^name: //p' | tr -d '"')

# WeasyPrint (PDF validation reports) loads pango from Homebrew (`brew install pango`). macOS drops
# DYLD_* variables when /bin/sh or caffeinate starts, so uv sets the path for Python itself.
ifeq ($(shell uname -s),Darwin)
export UV_ENV_FILE := $(CURDIR)/deploy/macos-uv.env
endif

.PHONY: bootstrap check py-test java-test test up down reset sim replay tail e2e e2e-kill demo-m0 demo-m1 demo-m2 demo-m3 report train fixture parity demo-m4 \
	validate approve promote retire demo-m5 demo-m6 inventory-reset kafka-reset load demo-m7 demo demo-smoke \
	k8s-up k8s-down k8s-demo demo-m9 demo-m10

bootstrap:
	uv sync --all-packages --locked
	cd java && $(GRADLE) --version
	[ -f .env ] || cp .env.example .env

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy py
	cd java && $(GRADLE) spotlessCheck compileJava compileTestJava
	@if [ -x "$$(brew --prefix helm@3 2>/dev/null)/bin/helm" ]; then scripts/k8s-chart-check.sh; \
	else echo "check: skipped the Helm chart check (helm@3 is not installed)"; fi

py-test:
	uv run pytest

java-test:
	cd java && $(GRADLE) test

test: py-test java-test

# The inventory is migrated before registry-api and the scorer start: registry-api answers 503 on an
# unmigrated schema, and a fresh scorer would spend its whole startup retry budget on it.
up:
	cd java && $(GRADLE) :scorer:bootJar
	$(COMPOSE) up -d --wait postgres
	uv run rg-wb db upgrade
	$(COMPOSE) up -d --build --wait

down:
	$(COMPOSE) down

reset:
	$(COMPOSE) down -v

# Empties the inventory (M5 plan D13): deletes only the Postgres and object-store volumes. The
# scorer and registry-api go too, so neither keeps a champion or a connection from the old
# inventory. Run make up after it.
inventory-reset:
	@echo "Deleting the inventory: the Postgres and object-store volumes of compose project $(PROJECT), shared by every clone on this machine."
	$(COMPOSE) rm --stop --force -v postgres objectstore objectstore-init registry-api scorer
	docker volume rm --force $(PROJECT)_postgres-data $(PROJECT)_objectstore-data

# Empties Kafka and the scorer's state (M7 plan D4): deletes only the Kafka and scorer-state volumes,
# synthetic stream data that a replay regenerates. The inventory (Postgres and the object store)
# stays, so the champion does too. Run make up after it.
kafka-reset:
	@echo "Deleting Kafka's topics and the scorer's state: the kafka-data and scorer-state volumes of compose project $(PROJECT), shared by every clone on this machine. The inventory stays."
	$(COMPOSE) rm --stop --force -v kafka kafka-init scorer
	docker volume rm --force $(PROJECT)_kafka-data $(PROJECT)_scorer-state

demo-m0: up
	scripts/demo-m0.sh

sim:
	uv run rg-sim generate --config sim/configs/dev.yaml --out data/runs/dev

replay:
	uv run rg-sim replay --run data/runs/dev --speed 600

tail:
	uv run rg-sim tail

report:
	uv run rg-sim report --run data/runs/dev --open

# From an empty inventory: a champion left by a demo would make the scorer decide with a model.
e2e: inventory-reset up
	scripts/e2e.sh

e2e-kill: inventory-reset up
	scripts/e2e-kill.sh

demo-m1: up
	scripts/demo-m1.sh

# From an empty inventory too: the demo is rules only.
demo-m2: inventory-reset up
	scripts/demo-m2.sh

train:
	uv run rg-train run --run data/runs/full --as-of-day 85

demo-m3:
	scripts/demo-m3.sh

demo-m4:
	scripts/demo-m4.sh

# The workbench as the validator (spec 10.1), whose identity Settings reads from the environment or
# .env. For example: make validate VERSION=6, then make approve VERSION=6 CONDITIONS="...".
MODEL := fraud_gbm
VALIDATOR = uv run python -c "from rg_common.settings import Settings; print(Settings().rg_validator_identity)"

validate:
	$(if $(VERSION),,$(error set VERSION, for example make validate VERSION=6))
	uv run rg-wb --as "$$($(VALIDATOR))" validate $(MODEL) $(VERSION)

# Through the environment, so a quote or a $ in CONDITIONS reaches rg-wb as typed.
approve: export APPROVE_CONDITIONS = $(value CONDITIONS)
approve:
	$(if $(VERSION),,$(error set VERSION, for example make approve VERSION=6 CONDITIONS="..."))
	$(if $(strip $(value CONDITIONS)),,$(error set CONDITIONS, for example CONDITIONS="Daily monitoring"))
	uv run rg-wb --as "$$($(VALIDATOR))" approve $(MODEL) $(VERSION) --conditions "$$APPROVE_CONDITIONS"

# Also as the validator (M6 plan D7): make promote VERSION=6 MODE=shadow, then MODE=champion once a
# shadow comparison covers the tier's shadow days. make retire VERSION=6 ends its deployment.
promote:
	$(if $(VERSION),,$(error set VERSION and MODE, for example make promote VERSION=6 MODE=shadow))
	$(if $(MODE),,$(error set MODE to shadow or champion))
	uv run rg-wb --as "$$($(VALIDATOR))" promote $(MODEL) $(VERSION) --mode $(MODE)

retire:
	$(if $(VERSION),,$(error set VERSION, for example make retire VERSION=6))
	uv run rg-wb --as "$$($(VALIDATOR))" retire $(MODEL) $(VERSION)

demo-m5:
	scripts/demo-m5.sh

demo-m6:
	scripts/demo-m6.sh

demo-m7: up
	scripts/demo-m7.sh

# The drift demo (spec 11.5, M8): from an empty inventory and empty Kafka, one sim day at a time on
# the full world. Hours, unattended: plug the laptop in. demo-smoke tells the same story on a
# 111-day world twice dev.yaml's size in about 35 minutes (docs/demo-script.md).
demo: inventory-reset kafka-reset up
	caffeinate -i uv run python scripts/demo.py --config sim/configs/full.yaml

demo-smoke: inventory-reset kafka-reset up
	caffeinate -i uv run python scripts/demo.py --config sim/configs/dev.yaml --smoke

# The logged load runs (M7 plan D4, D5): about 70 minutes as measured at 2901c1e, up to about 3 hours
# if the step test runs to 5,000/s. Plug the laptop in, close other work and run
# it as caffeinate -i make load; rg-load run refuses to start on battery.
load: kafka-reset up
	[ -f data/runs/full/manifest.json ] || uv run rg-sim generate --config sim/configs/full.yaml --out data/runs/full
	uv run rg-load run --world data/runs/full --profile steady-500 --profile steady-1000 --profile step
	uv run rg-load summary --results bench/results --readme bench/README.md

# The committed parity fixture the Java tests hold the topology to (M4 plan D3).
# Regenerates its dev world each time, so a stale data/runs/dev can't leak in.
fixture:
	uv run rg-sim generate --config sim/configs/dev.yaml --out data/runs/fixture-dev
	uv run rg-features export-fixture --run data/runs/fixture-dev --accounts 40 --seed 7 --edges \
		--gzip --out java/scorer/src/test/resources/fixtures/parity-small

# The 50,000-payment dev-world slice from sim-day 15 against the reference (spec 8.3, M4 plan D3).
parity:
	uv run rg-sim generate --config sim/configs/dev.yaml --out data/runs/fixture-dev
	uv run rg-features export-fixture --run data/runs/fixture-dev --from-day 15 --count 50000 \
		--out java/scorer/build/fixtures/slice-50k
	cd java && $(GRADLE) --console=plain :scorer:parityTest

# Railguard on a local kind cluster (spec 12.5, ADR-015). Stop the compose stack first (make down).
k8s-up:
	scripts/k8s-up.sh

# Deletes the cluster and its volumes.
k8s-down:
	scripts/k8s-down.sh

# Scorer rolling update during a replay; fails on any lost or duplicate decision (spec 12.5).
k8s-demo: k8s-up
	scripts/k8s-demo.sh

demo-m9: k8s-demo

# The batch credit model (M10, ADR-016). Needs the Freddie Mac files in data/freddie/raw.
demo-m10:
	scripts/demo-m10.sh
