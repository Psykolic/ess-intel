# Alvos de desenvolvimento. Requer o venv ativo: python -m venv .venv && pip install -e .[dev]

.PHONY: help install dev test lint smoke run clean

help:
	@echo "install  - instala o pacote (runtime)"
	@echo "dev      - instala com dependencias de desenvolvimento"
	@echo "test     - roda os testes (pytest; unittest tambem serve)"
	@echo "lint     - ruff check ."
	@echo "smoke    - verifica CLI/schema sem abrir GUI"
	@echo "run      - abre a aplicacao"
	@echo "clean    - remove artefatos locais"

install:
	pip install -e .

dev:
	pip install -e .[dev]

test:
	pytest -q

lint:
	ruff check .

smoke:
	python -m eve_intel --print-config
	python -m eve_intel --init-db

run:
	python -m eve_intel

clean:
	rm -rf .pytest_cache .ruff_cache dist build
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +