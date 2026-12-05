#!/usr/bin/env bash
# Verificação do ess-intel: roda a verificação de cada subprojeto.
# FAST=1 repassa para todos (lint apenas).
set -Eeuo pipefail
ROOT="$(cd "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
CURRENT=""
trap 'printf "\nFALHOU em: %s\n" "$CURRENT"; exit 1' ERR
run() { CURRENT="$*"; printf '\n##### %s #####\n' "$CURRENT"; "$@"; }

run "$ROOT/ess/scripts/verify.sh"
run "$ROOT/intel/scripts/verify.sh"
run "$ROOT/app/scripts/verify.sh"
printf '\nverify ess-intel: ok\n'
