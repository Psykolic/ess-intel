# CLAUDE.md — ESS-Intel (gestão pelo Claude)

> Este arquivo é lido pelo Claude (Claude Code) ao abrir a pasta `ess-intel/`.
> Ele é o **briefing de entrada**: onde o projeto está, o que já foi decidido e
> qual é o próximo passo. As regras detalhadas vivem nos `AGENTS.md` — leia os
> três antes de qualquer mudança:
>
> - `AGENTS.md` (raiz) — regras do app conjunto e não-negociáveis gerais
> - `ess/AGENTS.md` — ESS EVE Timer (motor do ciclo, Tk legado)
> - `intel/AGENTS.md` — EVE Intel (painel PySide6 + SQLite avulso, dentro do monorepo)
>
> **Foto do estado: 05/12/2026.** Ao iniciar uma sessão, confirme com
> `git status` e `git log --oneline -10` antes de agir; em caso de divergência,
> o git manda — e atualize a seção "Estado atual" deste arquivo.

## ⭐ Regra de atuação da pasta-mãe (05/12/2026)

> Regra permanente do dono — texto completo em `../CLAUDE.md` (raiz de
> `agentic-projects/`). Sempre que um trabalho for executado a partir da
> pasta-mãe, quem assume é o **Claude (cockpit)** numa de duas posturas:
> **(1) assumir a gestão** do projeto (verificar estado → planejar →
> executar/delegar → verificar → atualizar bastão → reportar), ou
> **(2) verificar o andamento e apontar soluções** priorizadas sem
> implementar. Comece verificando sempre (este arquivo + `git status`) e
> declare a postura numa frase. Não-negociáveis deste projeto continuam
> mandando (nunca push/tag/`.forgejo/`; intel nunca mexe no ciclo).

## Como este projeto é gerenciado

- O **Claude faz a gestão** (cockpit): planeja, escreve a spec, revisa PR e
  resolve erros da esteira. O dono aprova design, pacote e release.
- A **execução** é sempre delegada à esteira (regra do dono, 05/12/2026)
  do `agent-hub` (registrada em `../agent-hub/projects.yaml`, projeto
  `ess-intel`, executor `opencode-go/deepseek-v4.1-flash`).
- Nunca `git push`, nunca tag, nunca mexer em `.forgejo/` (o dispatch recusa
  o diff). PRs nascem de branches de fase (`f2/…`, `f3a/…`) para o Forgejo
  `ess/ess-intel`; CI tem 5 checks com proteção no `main`.

## O que é

App único para Windows (desktop): **cronômetro do ciclo ESS + painel de intel
do EVE Online**, tudo em **Qt (PySide6 ≥ 6.7)**, pacote único, versão alvo
**9.0.0**. O cronômetro é uma janela pequena separada, sempre no topo; a
janela principal reúne Dashboard, Intel e Configuração. Design novo unificado
já **aprovado pelo dono**, com temas **claro (padrão) e escuro**.

| Pasta | Conteúdo |
|---|---|
| `ess/` | ESS EVE Timer **8.3.0** (stdlib puro): motor do ciclo, Gamelog, Wallet ESI, dashboard Tk legado. Histórico completo do repo `ess-eve-timer`. |
| `intel/` | EVE Intel **1.0.0.0**: PySide6 + SQLite (chatlogs, mapa, radar, zKill, DOTLAN). Histórico completo do repo `eve-intel`. |
| `app/` | App Qt conjunto (`ess_intel`, `9.0.0.dev0`): cronômetro, janela principal/Dashboard e Contas ESI em migração. |

Os avulsos `ess-eve-timer` 8.3.0 e `eve-intel` 1.0.0.0 **seguem em uso até o
corte da F5** — não quebre o Tk nem o intel standalone durante a migração.

## Estado atual (05/12/2026)

- **`main` = `d4fb677`** (PR #9: itens 1–3 da F3b). Docs de estado chegam
  pelo PR #8 (`docs/f3-estado`). Implementação nova sai sempre da esteira
  (branches `agent/ess-intel-…`), a partir da `main`.
- Árvore limpa. Remote: `https://192.168.18.24:3000/ess/ess-intel.git`.

| Fase | Entrega | Situação |
|---|---|---|
| F0 | Monorepo `ess/` + `intel/` (subtree, históricos preservados), verify e CI conjuntos, proteção do `main` | **Feita** — CI 5/5 verde |
| F1 | Protocolo `CycleHost`: motor do ciclo sem importar tkinter (`core/`/`services/` Qt-free) | **Feita** (PR #1) |
| F1b | `TimerEngineMixin`: cronômetro sem toolkit, `FakeHost` para testes | **Feita** (PR #2) |
| D | Design unificado (timer, janela principal, dashboard, intel) | **Aprovado pelo dono** |
| F2 | Cronômetro Qt completo (normal/compacto/ultra, sempre no topo, F4/F8/F9/Esc) | **Feita** (PR #3) |
| F2b | Temas claro (padrão) e escuro no cronômetro Qt | **Feita** (PR #4) |
| F3a | Janela principal + Dashboard Qt (períodos 1h/6h/24h/Sessão/3d, 4 cartões, tabela + Fleet, barras 20 min) | **Feita** (PR #5) |
| F3b | Contas ESI Qt; Copiar relatório e Exportar CSV no Dashboard | **Feita** (PRs #6 e #7) |
| F3b (resto) | Ver checklist abaixo | **Em andamento** |
| F4 | Shell único: 1 QApplication, timer + janela principal + aba Intel (alertas em memória via `IntelMonitor`, sem arquivo-ponte) | Pendente |
| F5 | Empacotamento final e release **9.0.0** (gate: pacote validado + teste do dono + autorização) | Pendente |

Hoje a janela principal já tem o cabeçalho com chips de estado e a aba
Dashboard ativa; as abas **Intel** e **Configuração** estão desabilitadas com
tooltip ("chega na F4" / "em breve").

### Falta fechar a F3b (nessa ordem de prioridade)

1. ~~Layout a 800×560~~, 2. ~~rótulo do Copiar relatório~~ e 3. ~~texto do
   estado vazio com Contas ESI~~ — **feitos** (PR #9, `d4fb677`).
4. Abas de detalhe do Dashboard: **Economia / Wallet ESI / Combate** (as seções
   que existiam nos "Detalhes" do dashboard Tk). Dividido na esteira:
   **4a** modelo sem toolkit `ess/evetimer/services/dashboard_details.py` +
   unittest (enfileirada 05/12); **4b** tela Qt + testes do app (depois da 4a).
5. Heatmap de atividade.
6. Adicionar personagem à Fleet pela tela nova.
7. Fixar a janela principal no topo (opção, igual ao espírito do timer).
8. Nova prévia no painel `/dev/` e teste do dono na VM abrindo o Dashboard.

Artefato atual: `app/tools/build_preview.py` monta o zip de prévia pelo grafo
de imports (base do empacotador da F5). A prévia F2 já foi publicada no painel.

## Decisões do dono já tomadas (não reabrir sem perguntar)

- Tudo em **Qt (PySide6)**; timer em janela pequena separada **sempre no topo**;
  janela principal com Dashboard e Intel. Nome/versão: **ESS-Intel 9.0.0**.
- **Intel nunca mexe no ciclo**: alerta de intel só gera aviso (texto/beep);
  timer, payout e Wallet não mudam.
- Regras do ciclo fixas: 60/40 (bounty → payout/ESS), taxa de 10% sobre o
  payout (recebido = 54% do bruto), saque do ESS = 70%. Wallet ESI é
  **observacional**: nunca se soma ao Gamelog nem reancora o ciclo.
- `ess/` continua **só stdlib**; PySide6 vive em `intel/` e `app/`.
- Intel: um som por evento; uma transação por linha; DOTLAN/kills nunca são
  presença; local apenas (sem servidor/nuvem/telemetria); horário EVE é UTC
  ingênuo; **um único log por canal**.
- **Pacotes e arquivos de teste com o usuário** vão sempre para o painel
  **http://192.168.18.24/dev/** (`/var/www/ess-panel/pacotes/`, com descrição
  em `descricoes.json`). Nunca entregar só caminho local.
- **Conteúdo de pacote/release**: só arquivos indispensáveis ao programa +
  README. Nada de `tests/`, `verify.sh`, `AGENTS.md`, handoffs, `CHANGELOG`,
  `Makefile`, workflows ou roteiros internos. Montar por lista de inclusão
  (nunca `git archive`), conferir com `unzip -l`.

## Como rodar (desenvolvimento)

Pré-requisito: Python com PySide6 ≥ 6.7 (o venv do `intel/` serve).

```bash
cd app && python -m ess_intel                    # personagem = Gamelog mais recente
cd app && python -m ess_intel --char NOME        # personagem específico
cd app && python -m ess_intel --sem-personagem   # cronômetro manual, sem Gamelog/Wallet
```

F4 no cronômetro abre/traz a janela principal (uma só; fechar só esconde —
o app termina com o cronômetro). F8/F9/Esc: partida/parada e compacto.

## Como verificar (antes de dizer que terminou)

| Escopo | Comando |
|---|---|
| Completa (ess + intel + app) | `./scripts/verify.sh` |
| Só ESS (unittest + GUI Xvfb) | `cd ess && ./scripts/verify.sh` |
| Só intel (ruff + pytest offscreen + smoke) | `cd intel && ./scripts/verify.sh` |
| Só app Qt (ruff + pytest offscreen) | `cd app && ./scripts/verify.sh` |

`FAST=1` roda só o lint. O app usa o Python do intel (`EVE_INTEL_PY` ou
`intel/.venv`); testes do app rodam offscreen, sem rede e sem cofre real
(`tests/conftest.py` isola o HOME).

## Mapa rápido do `app/`

| Arquivo | Papel |
|---|---|
| `app/ess_intel/__main__.py` | Entrada provisória: cronômetro + abre a janela principal (shell único é a F4) |
| `app/ess_intel/timer_window.py` | Cronômetro Qt (host do `TimerEngineMixin`/`TimerSyncMixin`) |
| `app/ess_intel/main_window.py` | Janela principal: cabeçalho, abas, chips de estado, botão Contas ESI |
| `app/ess_intel/dashboard_page.py` | Dashboard Qt (dados de `evetimer.services.dashboard_model`) |
| `app/ess_intel/esi_accounts.py` | Contas ESI (SSO no navegador, Wallet somente-leitura) |
| `app/ess_intel/qt_host.py`, `palette.py`, `paths.py` | Agenda Qt×threads, temas/fontes, caminhos do repo |
| `app/tools/build_preview.py` | Prévia por grafo de imports (não reutilizar `ess/tools/build_release.py` como está) |

## Armadilhas (não reaprender do zero)

- `ess/evetimer/core` e `services` **não importam** PySide6/tkinter nem
  `evetimer.ui`; a UI fala com o motor pelo protocolo `CycleHost`
  (`after`/`_status`/`_show_confidence`…) e papéis de cor. Nenhuma regra do
  ciclo é reescrita em `app/`.
- Teste de arquitetura proíbe **nome duplicado** em `evetimer` (por isso
  `summarize_dashboard`) e `services` importar `evetimer.ui`.
- Qt: trabalho lento (Gamelog, ESI, SSO) roda em thread e volta pela agenda
  (`QtScheduleMixin.after` + fila + contador de geração); widget nunca é
  tocado fora da thread da interface.
- Janela fechável com closures de thread (ex.: dialog de Contas ESI) se
  destrói com `deleteLater` ao fechar — senão o GC coleta numa thread de
  trabalho e derruba o processo.
- Testes do ESS rodam de dentro de `ess/`; sem `EVE_INTEL_HOME`, a CLI do
  intel escreve no banco real do usuário (use sempre diretório temporário).
- Clone Windows é CRLF: garanta **LF** antes de commitar.
- Dependências de sistema do verify completo (instaladas em 05/12 na máquina
  do dono): `xvfb` (etapa `make gui` do ESS) e `python3.12-venv` (venv de
  cache do intel/app). Faltou alguma? Instale (regra da pasta-mãe) — não
  pule etapa.
- Todo comportamento novo vem com teste novo que **falha na main** sem a
  mudança; toda mudança de comportamento ganha linha no `CHANGELOG.md` do
  subprojeto em `[Não lançado]`.

## Documentação de referência

| Documento | Onde |
|---|---|
| Regras do app conjunto | `AGENTS.md` (raiz) |
| Regras do ESS (Tk/motor) | `ess/AGENTS.md`, `ess/CHANGELOG.md` |
| Regras e estado do intel | `intel/AGENTS.md`, `intel/HANDOFF.md` |
| Plano de fases e decisões | `../agent-hub/docs/handoff/2026-12-05-ess-intel-plano.md` |
| Registro do projeto no hub | `../agent-hub/projects.yaml` → `ess-intel` |

## Prompt de abertura sugerido (para a primeira mensagem ao Claude)

```text
Leia o CLAUDE.md e os três AGENTS.md do ess-intel. Confira git status/log
e me confirme em poucas linhas: branch atual, onde paramos na F3b e qual é
o próximo item da checklist. Não comece a implementar ainda.
```
