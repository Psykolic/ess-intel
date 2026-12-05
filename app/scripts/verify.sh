#!/usr/bin/env bash
# scripts/verify.sh — app/ (ESS-Intel em Qt): ruff + pytest offscreen.
#
# Usa o mesmo Python do intel (PySide6): $EVE_INTEL_PY, ../intel/.venv ou o
# venv de cache que intel/scripts/verify.sh monta (é criado se faltar).
# Config/estado do ESS vão para um HOME temporário (tests/conftest.py).
set -Eeuo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
ROOT="$PWD"
REPO="$(cd .. && pwd)"
CURRENT=""
trap 'printf "\nFALHOU em: %s\n" "$CURRENT"; exit 1' ERR
run() { CURRENT="$*"; printf '\n=== %s ===\n' "$CURRENT"; "$@"; }

if [[ -n "${EVE_INTEL_PY:-}" ]]; then
  PY="$EVE_INTEL_PY"
elif [[ -x "$REPO/intel/.venv/bin/python" ]]; then
  PY="$REPO/intel/.venv/bin/python"
else
  CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/eve-intel-verify"
  STAMP="$(sha256sum "$REPO/intel/pyproject.toml" | cut -c1-16)"
  if [[ ! -f "$CACHE/venv/.stamp-$STAMP" ]]; then
    run env FAST=1 "$REPO/intel/scripts/verify.sh"
  fi
  PY="$CACHE/venv/bin/python"
fi
echo "python: $PY"
export QT_QPA_PLATFORM=offscreen
export PYTHONDONTWRITEBYTECODE=1

run "$PY" -m ruff check .
if [[ "${FAST:-0}" == "1" ]]; then echo "FAST=1: lint apenas"; exit 0; fi
run "$PY" -m pytest -q -p no:cacheprovider
printf '\nverify OK (app)\n'
