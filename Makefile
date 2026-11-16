PY ?= python3

.PHONY: help test gui lint check zip venv clean

help:
	@echo "make test   - suite de unidade (headless)"
	@echo "make gui    - smoke de Tkinter sob Xvfb (F3)"
	@echo "make lint   - byte-compile de tudo"
	@echo "make check  - lint + test + gui (o que a CI chama)"
	@echo "make venv   - cria .venv com os extras opcionais"
	@echo "make zip    - pacote portatil (F4)"

test:
	$(PY) -B -m unittest discover -s tests -q

gui:
	@if [ -d tests/gui ]; then \
		xvfb-run -a $(PY) -B -m unittest discover -s tests/gui -q; \
	else \
		echo "tests/gui ainda nao existe (chega no F3)"; \
	fi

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
