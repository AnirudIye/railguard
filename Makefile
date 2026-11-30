# Railguard tasks. Compatible with GNU Make 3.81 (the macOS default).
# Targets are added in the milestone where they first work (spec 5.4).

# Override to run the wrapper elsewhere, e.g. inside a JDK container when no JDK is installed.
GRADLE ?= ./gradlew
COMPOSE = docker compose --env-file .env -f deploy/compose/docker-compose.yml

.PHONY: bootstrap check py-test java-test test up down reset demo-m0

bootstrap:
	uv sync --all-packages --locked
	cd java && $(GRADLE) --version
	[ -f .env ] || cp .env.example .env

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy py
	cd java && $(GRADLE) spotlessCheck compileJava compileTestJava

py-test:
	uv run pytest

java-test:
	cd java && $(GRADLE) test

test: py-test java-test

up:
	cd java && $(GRADLE) :scorer:bootJar
	$(COMPOSE) up -d --build --wait

down:
	$(COMPOSE) down

reset:
	$(COMPOSE) down -v

demo-m0: up
	scripts/demo-m0.sh
