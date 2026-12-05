# AGENTS.md — ess-eve-timer

> Este arquivo é lido em **toda** tarefa. Cada linha aqui é reenviada a cada turno:
> mantenha curto e estável (é o prefixo do prompt, o que o cache aproveita).

## O que é

Cronômetro do ciclo ESS do EVE Online (Windows desktop, Tkinter) com Gamelog, Wallet ESI e dashboard analítico.

## Stack

Python puro (stdlib, >=3.10) · Tkinter · unittest (sem pytest) · sem dependência obrigatória

## Comandos

| Ação | Comando | Tempo típico |
|---|---|---|
| lint (byte-compile) | `make lint` | ~5s |
| testes headless | `make test` | ~60s |
| smoke de GUI (Xvfb) | `make gui` | ~30s |
| verificação completa | `./scripts/verify.sh` | ~2min |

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

1. Python stdlib primeiro: nenhuma dependência nova sem justificar no PR (requirements-esi.txt é opcional e separado).
2. A Wallet ESI é observacional: NUNCA se soma às estimativas do Gamelog, NUNCA reancora o ciclo.
3. Regras de negócio fixas: 60/40 (bounty → payout/ESS); taxa de 10% sobre o payout (recebido = 54% do bruto); taxa de saque do ESS = 70%.
4. Todo comportamento novo vem com teste novo em tests/ — e o teste novo falha na main (o revisor prova).
5. Toda mudança de comportamento tem linha no CHANGELOG.md em [Não lançado]; nunca reescrever entradas antigas.

## Mapa

| Caminho | Contém |
|---|---|
| `evetimer/core/` | ciclo, retomada, UTC, confiança, métricas |
| `evetimer/services/` | gamelogs, relógio, payout, ESI (wallet/fleet), histórico, analytics, report, alerts |
| `evetimer/platform/` | fronteira com o SO — única camada que importa ctypes/winreg |
| `evetimer/ui/` | telas Tkinter (timer, dashboard, widgets, esi_accounts) |
| `evetimer/config/` | constants, theme, storage (JSON atômico + backup) |
| `tests/` | suíte unittest (headless + gui com ESS_GUI=1/Xvfb) |
| `tools/` | build_release.py (empacotamento — FORA do escopo do agente) |

## Armadilhas conhecidas

- `teste_*` não roda no unittest: métodos de teste começam com `test_`.
- Tkinter: `PanedWindow.panes()` não serve para saber se um painel está visível; usar flag de estado.
- Em Sessão (`hours == 0`), `since=None` é o arquivo atual no Gamelog, mas histórico completo na Wallet.
- Teste escrito contra formato imaginado esconde bug; teste que repete a fórmula do código não testa produção.
- Modelos gratuitos gravam `??` no lugar de `·`/`—`: revisar caracteres em textos do app.
- Clone Windows é CRLF: garantir LF antes de commitar.

## Como trabalhar aqui

- A menor mudança que resolve a tarefa. Não refatore de passagem.
- Rode `./scripts/verify.sh` antes de dizer que terminou. "Passou no meu teste" não vale.
- Se o mesmo erro repetir três vezes, pare e escreva o diagnóstico em `.agent-task/blocked.md`
  em vez de tentar uma quarta variação.
- Nunca `git push`, nunca tag, nunca mexer em `.forgejo/workflows/`.
- Não adicione dependência sem justificar no PR.

## Fora de escopo (não faça sem issue específica)

- `tools/build_release.py` e qualquer tag (release é do dono).
- `.forgejo/workflows/` (CI) sem issue específica.
