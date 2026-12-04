#!/usr/bin/env bash
# scripts/verify.sh — eve-intel
#
# Contrato com o agent-hub: exit 0 = pode abrir PR. Espelha o CI
# (.github/workflows/ci.yml): ruff, pytest, smoke da CLI e banco isolado.
#
# Regras:
#  - sem efeito colateral: dados do app vão para um diretório temporário
#    (EVE_INTEL_HOME), nunca para ~/.config/eve-intel nem %APPDATA%;
#  - nada de `pip install -e` no worktree: as dependências ficam num venv
#    de cache fora da árvore, reaproveitado entre tarefas;
#  - FAST=1 roda só o lint.
#
# Python usado (o primeiro que existir):
#   1. $EVE_INTEL_PY            (ex.: /home/agent/venvs/eve-intel/bin/python)
#   2. ./.venv/bin/python       (máquina de desenvolvimento)
#   3. venv de cache em ${XDG_CACHE_HOME:-~/.cache}/eve-intel-verify,
#      criado/atualizado a partir do pyproject.toml (precisa de PyPI na 1ª vez)
set -Eeuo pipefail   # -E: o trap de ERR vale dentro de run()

cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
ROOT="$PWD"

step() { printf '\n=== %s ===\n' "$*"; }
trap 'printf "\nFALHOU em: %s\n" "$CURRENT"; exit 1' ERR
CURRENT=""
run() { CURRENT="$*"; step "$CURRENT"; "$@"; }

FAST="${FAST:-0}"

# --- escolher o Python ------------------------------------------------------
if [[ -n "${EVE_INTEL_PY:-}" ]]; then
  PY="$EVE_INTEL_PY"
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  PY="$ROOT/.venv/bin/python"
else
  CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/eve-intel-verify"
  STAMP="$(sha256sum pyproject.toml | cut -c1-16)"
  PY="$CACHE/venv/bin/python"
  if [[ ! -f "$CACHE/venv/.stamp-$STAMP" ]]; then
    CURRENT="preparar venv de cache ($CACHE)"; step "$CURRENT"
    rm -rf "$CACHE/venv"
    mkdir -p "$CACHE"
    python3 -m venv "$CACHE/venv"
    # só as dependências (runtime + dev), sem instalar o pacote do worktree
    "$PY" - <<'EOF' > "$CACHE/reqs.txt"
import tomllib
p = tomllib.load(open("pyproject.toml", "rb"))["project"]
print("\n".join(p["dependencies"] + p["optional-dependencies"]["dev"]))
EOF
    "$PY" -m pip install -q --upgrade pip
    "$PY" -m pip install -q -r "$CACHE/reqs.txt"
    touch "$CACHE/venv/.stamp-$STAMP"
  fi
fi
echo "python: $PY"

# --- ambiente isolado ---------------------------------------------------------
TMP_HOME="$(mktemp -d)"
trap 'rm -rf "$TMP_HOME"' EXIT
export EVE_INTEL_HOME="$TMP_HOME/eve-intel-home"
export QT_QPA_PLATFORM=offscreen
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

run "$PY" -m ruff check .
if [[ "$FAST" == "1" ]]; then echo "FAST=1: lint apenas"; exit 0; fi

run "$PY" -m pytest -q -p no:cacheprovider
run "$PY" -m eve_intel --print-config
run "$PY" -m eve_intel --init-db

step "verify OK (eve-intel)"
