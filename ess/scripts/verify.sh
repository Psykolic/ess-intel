#!/usr/bin/env bash
# scripts/verify.sh — gate do agent-hub para o ess-eve-timer
# NÃO inclui empacotamento/release de propósito: packaging é do dono.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."

step() { printf '\n=== %s ===\n' "$*"; }
CURRENT=""
trap 'printf "\nFALHOU: %s\n" "$CURRENT"; exit 1' ERR
run() { CURRENT="$*"; step "$CURRENT"; "$@"; }

FAST="${FAST:-0}"

run make lint

if [[ "$FAST" == "1" ]]; then
  echo "FAST=1: lint apenas"
  exit 0
fi

run make test
run make gui

step "verify OK (ess-eve-timer)"
