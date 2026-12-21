#!/bin/bash
# Deletes the kind cluster railguard, and with it every volume in it (Kafka, Postgres, SeaweedFS).
set -euo pipefail
echo "k8s-down: deleting the kind cluster railguard and its volumes"
kind delete cluster --name railguard
