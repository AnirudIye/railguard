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
