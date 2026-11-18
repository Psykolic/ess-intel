---
name: Tarefa para o agente
about: Tarefa pequena que o ess-agent pode implementar e testar sozinho
title: ""
labels: ess-agent
assignees: ""
---

## Objetivo

<!-- uma frase clara do que deve mudar -->

## Critérios de aceite

- [ ] ...
- [ ] `make check` verde

## Aceite automatizado (opcional)

O agente roda `make check` sempre. Para comandos extras (ex.: empacotar e validar o pacote),
coloque-os entre os marcadores `<!-- aceite -->` e `<!-- /aceite -->`, em bloco de código:

    python3 tools/build_release.py --out /tmp/aceite

Comandos com `sudo`, rede (`curl`/`wget`), `git push`, `gh`, `docker` ou `rm -rf /` são recusados
por segurança. Se algum comando falhar, o agente não abre PR e marca `agent-blocked`.

## Escopo

- **Pode alterar:** <!-- ex.: evetimer/services/economy.py, tests/ -->
- **Não alterar:** `.github/`, `Makefile`, `pyproject.toml`, segredos
- **Testes:** <!-- novo teste? ajuste? -->
