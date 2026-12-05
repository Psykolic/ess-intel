# AGENTS.md — eve-intel

> Este arquivo é lido em **toda** tarefa. Cada linha aqui é reenviada a cada turno:
> mantenha curto e estável (é o prefixo do prompt, o que o cache aproveita).

## O que é

Painel pessoal e local (Windows 11) de intel de EVE Online: lê os chatlogs dos canais de
intel, resolve sistemas pelo SDE, mostra no mapa de stargates e toca um alerta por
distância do home; integra kills do zKillboard (R2Z2) e contexto do DOTLAN.

## Stack

Python 3.10+ · pip/venv (`pyproject.toml`) · PySide6 (Qt) + SQLite (WAL) · testes `unittest` rodados por pytest

## Comandos

| Ação | Comando | Tempo típico |
|---|---|---|
| instalar (dev) | `pip install -e .[dev]` (no worktree do hub, não: o verify usa venv de cache) | ~60s |
| lint | `ruff check .` | ~1s |
| testes | `QT_QPA_PLATFORM=offscreen python -m pytest -q` | ~20s |
| smoke | `EVE_INTEL_HOME=$(mktemp -d) python -m eve_intel --print-config` e `--init-db` | ~2s |
| verificação completa | `./scripts/verify.sh` (`FAST=1` = só lint) | ~25s |

## ⭐ Regra de atuação da pasta-mãe (paridade Claude/OpenCode, 05/12/2026)

> Regra permanente do dono — completa em `../../CLAUDE.md` e `../../AGENTS.md`
> (raiz de `agentic-projects/`), espelhada em `../CLAUDE.md`. Ao executar da
> pasta-mãe: **(1) assumir a gestão** (verificar → planejar → executar →
> verificar com `./scripts/verify.sh` → atualizar bastão → reportar) ou
> **(2) verificar o andamento e apontar soluções** sem implementar. Declare a
> postura numa frase. Não-negociáveis abaixo continuam mandando.

## Não-negociáveis

O revisor confere estes itens primeiro. Se a mudança viola um deles, ela está errada,
mesmo que os testes passem.

1. `EVE_Intel_Documentacao_Final.md` manda. Em dúvida, a especificação vence o código.
2. **Um som por evento, nunca repetido.** Ambíguo, fora da faixa, sem rota ou expirado não
   soa; retomada e releitura são silenciosas; `record_alert` → `None` = não tocar.
3. **Uma transação por linha processada** (evento + observações + menções + offset).
   Dedup = `canal|autor|horário EVE|texto normalizado`; sete contas = um evento.
4. **DOTLAN e kills nunca são presença:** não alteram `system_states`, pulso nem som.
5. **Local apenas:** sem servidor web, WebSocket, nuvem ou telemetria. Dados do usuário
   (`intel.db`, `prefs.json`, chatlogs) nunca entram no repo.
6. Horário EVE é UTC ingênuo: compare com `logs.discover.eve_clock_now()`, nunca `datetime.now()`.
7. Módulos marcados **Qt-free** (`*_model.py`, `map/boxlayout.py`, `map/route.py`, `intel/live.py`, `eve_intel.audio`)
   continuam importáveis sem PySide6.

## Mapa

| Caminho | Contém |
|---|---|
| `eve_intel/sde/`, `eve_intel/map/` | import do SDE, grafo de gates, distâncias BFS, layout/rótulos do mapa |
| `eve_intel/logs/`, `eve_intel/intel/` | descoberta/tail de chatlogs, parser, classificador, alertas, pipeline ao vivo |
| `eve_intel/db/` | `schema.sql`, `migrations.py`, conexão e repositórios |
| `eve_intel/zkill/`, `eve_intel/dotlan/` | fontes externas (R2Z2, RSS) |
| `eve_intel/ui/` | janela PySide6, faixa de radar, configuração, tema |
| `tests/` | suíte (`factories.py` = SDE sintético; `chatlog_factories.py` = chatlogs UTF-16) |
| `HANDOFF.md` | estado detalhado, convenções (seção 5) e armadilhas (seção 7) |

## Armadilhas conhecidas

- Testes nunca abrem o áudio real: `QSoundEffect` (PipeWire) trava a suíte para sempre.
  O `tests/conftest.py` troca o player; subprocesso de teste precisa do mesmo guarda.
- `__init__` de `sde`, `map`, `logs`, `intel`, `ui` é preguiçoso de propósito: não mova imports
  para o topo (`intel/parser.py` importa `classifier` dentro da função).
- Coluna nova em tabela existente: em `db/migrations.py` **e** em `schema.sql`; sem índice
  em coluna nova no `schema.sql`.
- Testes com expiração: injete `now=lambda: ...`; horário fixo contra o relógio real quebra.
- Testes Qt precisam de `QT_QPA_PLATFORM=offscreen`; sem PySide6 eles são pulados (não falham).
- Sem `EVE_INTEL_HOME`, a CLI escreve no banco real do usuário.

## Como trabalhar aqui

- A menor mudança que resolve a tarefa. Não refatore de passagem.
- Rode `./scripts/verify.sh` antes de dizer que terminou. "Passou no meu teste" não vale.
- Se o mesmo erro repetir três vezes, pare e escreva o diagnóstico em
  `.agent-task/blocked.md` em vez de tentar uma quarta variação.
- Nunca `git push`, nunca tag, nunca `.github/workflows/` nem `.forgejo/workflows/`.
- Não adicione dependência sem justificar no PR.
- Código, docstrings e mensagens em português com acentuação; `.py` em UTF-8.

## Fora de escopo (não faça sem issue específica)

- Empacotamento/instalador, `iniciar.pyw` e a pasta de dados do usuário.
- ESI, score de ameaça, jump drive, painel compartilhado (limites da especificação, seção 5).
