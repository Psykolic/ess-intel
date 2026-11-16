PY ?= python3

.PHONY: help test gui lint check zip venv clean

help:
	@echo "make test   - suite de unidade (headless, inclui GUI como skip)"
	@echo "make gui    - smoke de GUI sob Xvfb (ESS_GUI=1)"
	@echo "make lint   - byte-compile de tudo"
	@echo "make check  - lint + test + gui (o que a CI chama)"
	@echo "make venv   - cria .venv com os extras opcionais"
	@echo "make zip    - pacote portatil (F4)"

test:
	$(PY) -B -m unittest discover -s tests -q

gui:
	@if [ ! -d tests/gui ]; then \
		echo "tests/gui nao existe"; exit 1; \
	fi
	@command -v xvfb-run >/dev/null 2>&1 || { echo "xvfb-run ausente (apt install xvfb)"; exit 1; }
	ESS_GUI=1 xvfb-run -a $(PY) -B -m unittest discover -s tests/gui -t . -q

lint:
	$(PY) -B -m compileall -q evetimer tests EVETimer_Dashboard_Melhorado.py
	@echo "lint ok"

check: lint test gui

zip:
	@echo "F4: tools/build_release.py ainda nao existe"

venv:
	$(PY) -m venv .venv
	. .venv/bin/activate && python -m pip install -U pip
	@echo "extras opcionais: pip install -r requirements-esi.txt"

clean:
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
	find . -name '*.pyc' -delete
	rm -rf dist build .ruff_cache .pytest_cache
