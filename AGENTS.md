# AGENTS.md — ess-intel

> Lido em **toda** tarefa. Curto e estável. Cada subprojeto tem o seu `AGENTS.md`
> (`ess/AGENTS.md`, `intel/AGENTS.md`); as regras deles continuam valendo dentro de cada pasta.

## O que é

ESS-Intel: app conjunto (Windows desktop) — cronômetro do ciclo ESS + painel de intel do EVE Online.
Decisões do dono (05/12/2026): tudo em **Qt (PySide6)**, pacote único, versão **9.0.0**
(lançada em 06/12/2026), timer em janela pequena separada sempre no topo, **design novo
unificado** (aprovado pelo dono antes da UI).

| pasta | conteúdo |
|---|---|
| `ess/` | ESS EVE Timer 8.3.0 (motor do ciclo, Gamelog, Wallet ESI, dashboard Tk legado) |
| `intel/` | EVE Intel 1.0.0.0 (PySide6 + SQLite: chatlogs, mapa, radar, zKill, DOTLAN) |
| `app/` | app Qt conjunto (`ess_intel`): cronômetro (`timer_window`), janela principal (`main_window`) com Dashboard (`dashboard_page`, dados de `evetimer.services.dashboard_model`) e Contas ESI (`esi_accounts`), escolha de personagem ao iniciar (`character_picker`); Shell (F4): `intel_service.IntelService` nasce na abertura do app com a janela do intel escondida (alerta em memória); a aba Intel de `main_window` embute essa mesma janela, que pertence ao serviço. Prévia: `app/tools/build_preview.py` (pacote pelo grafo de imports). Roda com `python -m ess_intel` a partir de `app/` |

## Estado atual (06/12/2026)

- **F5 fechada: ESS-Intel 9.0.0 lançada em 06/12/2026** (tag `v9.0.0`,
  pacote `ess-intel-9.0.0.zip` no painel `/dev/` e na release do Forgejo);
  F4 aprovada pelo dono.
- README do usuário final: `app/release/LEIA-ME.txt`. Pacote de release:
  `python3 app/tools/build_preview.py SAIDA.zip --release 9.0.0` (pasta
  `ESS-Intel-9.0.0`, lançador `.pyw` na raiz, só indispensáveis + LEIA-ME).
- `ess/` segue **8.3.0** e `intel/` **1.0.0.0** (versões próprias). O avulso
  `ess-eve-timer` publicou a **8.4.0 em 06/12/2026** (tag `v8.4.0` em
  `9265d05`, release no Forgejo, `ess-eve-timer-8.4.0.zip` no painel `/dev/`),
  substituindo a 8.3.0 de 05/12; a ponte do Intel segue como na 8.3.0 (cópia
  integral de `ess/`, lê `ess-bridge.json`, `off` sem o arquivo). Em 06/12/2026
  o avulso `eve-intel` publicou a **1.0.2.0** (tag `v1.0.2.0` em `93decb5`,
  release no Forgejo, `eve-intel-1.0.2.0.zip` no painel), substituindo a
  1.0.1.0: recebeu por cópia integral o motor e a interface do intel do
  ESS-Intel 9.0.0 (canal nunca trava, hora do EVE, botão do mapa, formulários
  legíveis, linha de estado).

## ⭐ Regra de atuação da pasta-mãe (paridade Claude/OpenCode, 05/12/2026)

> Regra permanente do dono — texto completo em `../CLAUDE.md` e `../AGENTS.md`
> (raiz de `agentic-projects/`), espelhada no `../CLAUDE.md` deste projeto.
> Ao executar a partir da pasta-mãe: **(1) assumir a gestão** (verificar
> estado → planejar → executar/delegar → verificar → atualizar bastão →
> reportar) ou **(2) verificar o andamento e apontar soluções** sem
> implementar. Declare a postura numa frase. Os não-negociáveis abaixo
> continuam mandando (nunca push/tag/`.forgejo/`; intel nunca mexe no ciclo).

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
7. Qt: trabalho lento (Gamelog, ESI, SSO) roda em thread e volta pela agenda (`QtScheduleMixin.after` +
   fila + contador de geração); widget nunca é tocado fora da thread da interface. Janela fechável com
   closures de thread se destrói com `deleteLater` ao fechar (senão o GC pode coletá-la numa thread de
   trabalho e derrubar o processo). Testes do app rodam offscreen e não usam rede nem o cofre real.
   **Testes nunca abrem o áudio real** (`QSoundEffect` com PipeWire trava a suíte para sempre; nem SIGINT mata):
   os `conftest.py` barram, e subprocesso de teste precisa do mesmo guarda. Folha de estilo na janela embutida
   do intel faz o Qt parar de propagar a paleta aos filhos: conferir tema por captura (`grab()`).
8. Nunca `git push`, nunca tag, nunca mexer em `.forgejo/` (o dispatch recusa o diff).
9. Lançador de prévia/pacote é sempre `.pyw` (`app/launcher/ESS-Intel.pyw`), nunca `.bat` —
   regra do dono 05/12/2026; um `.bat` quebrou a prévia f3b2.
10. Correção no intel é feita nos **dois repositórios** (`ess-intel/intel` e `eve-intel`); as duas
    árvores de `eve_intel/` ficam sincronizadas por cópia de arquivo (não há sincronização automática).
