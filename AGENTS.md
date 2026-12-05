# AGENTS.md — ess-intel

> Lido em **toda** tarefa. Curto e estável. Cada subprojeto tem o seu `AGENTS.md`
> (`ess/AGENTS.md`, `intel/AGENTS.md`); as regras deles continuam valendo dentro de cada pasta.

## O que é

ESS-Intel: app conjunto (Windows desktop) — cronômetro do ciclo ESS + painel de intel do EVE Online.
Em migração (decisões do dono, 05/12/2026): tudo em **Qt (PySide6)**, pacote único, versão **9.0.0**,
timer em janela pequena separada sempre no topo, **design novo unificado** (aprovado pelo dono antes da UI).

| pasta | conteúdo |
|---|---|
| `ess/` | ESS EVE Timer 8.3.0 (motor do ciclo, Gamelog, Wallet ESI, dashboard Tk legado) |
| `intel/` | EVE Intel 1.0.0.0 (PySide6 + SQLite: chatlogs, mapa, radar, zKill, DOTLAN) |
| `app/` | app Qt conjunto (`ess_intel`): cronômetro (F2), janela principal + Dashboard (F3); Intel e shell na F4. Prévia: `app/tools/build_preview.py` (pacote pelo grafo de imports). Roda com `python -m ess_intel` a partir de `app/` |

## Comandos

| Ação | Comando |
|---|---|
| verificação completa | `./scripts/verify.sh` |
| só ESS | `cd ess && ./scripts/verify.sh` |
| só intel | `cd intel && ./scripts/verify.sh` |
| só app Qt | `cd app && ./scripts/verify.sh` (usa o Python do intel) |

## Não-negociáveis

1. Regras do ciclo/payout do ESS são fixas: 60/40 (bounty → payout/ESS); taxa de 10% sobre o payout
   (recebido = 54% do bruto); taxa de saque do ESS = 70%. A Wallet ESI é observacional: nunca se soma
   ao Gamelog nem reancora o ciclo.
2. **O intel nunca mexe no ciclo**: alerta de intel só gera aviso (texto/beep); timer, payout e Wallet não mudam.
3. Intel: um som por evento; uma transação por linha; DOTLAN e kills nunca são presença; local apenas
   (sem servidor/nuvem/telemetria); horário EVE é UTC ingênuo; **um único log por canal** (decisão 05/12).
4. `ess/` continua só stdlib: PySide6 vive em `intel/` e `app/`. `ess/evetimer/core` e `ess/evetimer/services` e os módulos Qt-free do intel não importam PySide6/tkinter
   (o motor do ciclo fala com a UI pelo protocolo `CycleHost` + `TimerEngineMixin`; nenhuma regra do ciclo é
   reescrita em `app/`).
5. Todo comportamento novo vem com teste novo — e o teste falha no main sem a mudança.
6. Toda mudança de comportamento tem linha no `CHANGELOG.md` do subprojeto em [Não lançado].
7. Nunca `git push`, nunca tag, nunca mexer em `.forgejo/` (o dispatch recusa o diff).
