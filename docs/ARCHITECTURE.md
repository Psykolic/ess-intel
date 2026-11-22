# Arquitetura e migração incremental

Base: `main@34a3b9921a34ad11c561fb94788a258965548364`.

## Organização

| Diretório | Responsabilidade |
|---|---|
| `evetimer/core/` | Máquina de ciclo, retomada de sessão, horários UTC, confiança e cálculos de métricas, sem imports de UI ou serviços |
| `evetimer/services/` | Gamelogs, relógio EVE, estado da sessão, calibração de relógio, payouts ESI, persistência de payouts, Fleet, análise de logs, alertas e coordenação da sincronização |
| `evetimer/platform/` | **Fronteira com o sistema operacional**: descoberta dos Gamelogs, DPI e cantos arredondados. Único pacote que importa `ctypes`, `winreg` ou `USERPROFILE` |
| `evetimer/log.py` | Escritor do `app.log` (`stdout`/`stderr` do `.pyw`) |
| `evetimer/ui/` | Telas Tkinter, três visuais do timer, dashboard, diálogos e widgets |
| `evetimer/config/` | Constantes, tema e armazenamento das configurações existentes |
| `tests/` | Testes comportamentais, de integridade da migração e de fronteira de plataforma |
| `EVETimer_Dashboard_Melhorado.py` | Entrada compatível com o comando anterior |

## Fronteira de plataforma

Tudo que depende do SO passa por `evetimer/platform/`:

| Módulo | Responsabilidade |
|---|---|
| `platform/__init__.py` | API pública: `gamelog_dirs()`, `gamelog_dir()`, `apply_round_corners()`, `prepare_process()`, `NAME` |
| `platform/base.py` | Utilidades sem SO: override `EVE_GAMELOG_DIR` e “primeiro caminho existente” |
| `platform/windows.py` | `SHGetFolderPathW`, `USERPROFILE`/OneDrive, DPI (`shcore`) e DWM/região arredondada |
| `platform/linux.py` | Caminho nativo; DPI e cantos arredondados são no-op |

Duas garantias são testadas (`tests/test_architecture.py`):

1. `ctypes`, `windll`, `winreg` e `USERPROFILE` não aparecem fora de `evetimer/platform/`;
2. todo símbolo com *fingerprint* de migração tem **uma** definição no código — a coleta é por
   nome, e nome duplicado esconderia um dos dois.

`EVE_GAMELOG_DIR` é o override explícito: aponta a pasta de Gamelogs (fixtures em teste, prefixo
Wine/Proton no futuro) sem precisar de detecção. Prefixos Wine/Proton não estão implementados — o
app roda no Windows e o desenvolvimento no Linux usa fixtures (F5 do plano).

`TimerFrame` combina `TimerCycleMixin` e `TimerSyncMixin`. O núcleo chama callbacks de renderização, agendamento e som implementados pelo controlador Tkinter; não cria janelas. A coordenação da sincronização ainda usa callbacks e estado do controlador, preservando o fluxo anterior. Não é uma reescrita para um novo motor independente.

## Etapas

1. Extrair configurações, regras e serviços de leitura/persistência, mantendo a entrada monolítica funcional.
2. Mover a coordenação de sincronização e as telas; substituir a entrada por um launcher fino.
3. Validar contratos e preservar os corpos das funções/métodos originais com comparação de AST. Quatro métodos do motor trocam apenas chamadas de apresentação/som por callbacks equivalentes.

A publicação contém dois commits: extração dos módulos de base e integração das telas com regressões/documentação.

## Contratos preservados

- Reload registra a declaração manual; em fase `ACTIVE` inicia 20 minutos, em `IDLE` aguarda a primeira kill do próximo ciclo. F6 e F11 foram descontinuados.
- A primeira kill ancora o ciclo; kills posteriores não alteram a âncora.
- O prazo usa `time.monotonic()`. No modo `log_wallet`, o vencimento **não** rola cego: aguarda a confirmação da Wallet (`bounty_prizes`) e então ancora na primeira kill posterior ao payout.
- Inatividade/confiança informam o usuário sem alterar a contagem.
- A idade do dado da Wallet vem dos cabeçalhos do ESI: `esi_wallet` expõe `last_modified` (do
  `Last-Modified`) e `expires`; `esi_payouts.summarize` repassa como `data_at`/`refresh_at`;
  `core.metrics.wallet_age_line` monta a linha (tooltip do selo e painel da Fleet) em UTC. Nada disso gera requisição
  extra nem move o cronômetro.
- Pausar/continuar, F8/F9, Reload, alertas, três visuais, dashboard e Fleet mantêm seus métodos.
- A pasta `~/.evetimer/` continua igual; a descoberta dos Gamelogs foi delegada a `evetimer/platform/` (mesmos caminhos, com `EVE_GAMELOG_DIR` como override). Novos arquivos (`timer_state-<personagem>.json`, `log_index.json`) convivem com `config.json`/`payouts.json`, e o estado global antigo é migrado.

## Adições da 8.1

- `core/cycle.py`: máquina `IDLE -> ACTIVE -> WAIT_PAYOUT`, previsão 20/15 min e regra de “primeira kill após o payout”.
- `core/session.py`: decide se um prazo salvo pode ser retomado e quanto falta, avançando ciclos vencidos em 1.200 s (o ciclo excepcional de 900 s é concluído antes).
- `services/esi_payouts.py`: timeline de `bounty_prizes`, intervalo e previsão de ciclo; `character_id_for` liga o nome do Gamelog ao personagem autorizado.
- `services/clock_sync.py`: calibração manual pelo cabeçalho `Date` do ESI, usando a amostra de menor RTT. Nunca é chamada automaticamente.
- `services/session_state.py`: valida e grava `timer_state-<personagem>.json` com fase, prazo em UTC, ciclo, âncora, pausa e **personagem**. Um arquivo por personagem evita que uma segunda instância (ou a troca de personagem) apague o ciclo salvo da outra; o arquivo global de versões anteriores é migrado na primeira leitura.
- `_persist_cycle_state`/`_restore_cycle` no `TimerSyncMixin`: salvam a cada 15 s e ao fechar; restauram antes de armar o watcher. No modo `legacy` uma confirmação de Wallet pendente não é restaurada (o modo não consulta a Wallet e o cronômetro ficaria em 00:00).
- `services/esi_auth.refresh_access_token`: renovação serializada por personagem — duas telas nunca usam o mesmo refresh token ao mesmo tempo (o SSO o rotaciona).
- `_tick` no `TimerSyncMixin`: no modo `log_wallet`, o vencimento **com atividade recente** (`SESSION_ACTIVE_SECONDS`) faz *rollover* — o próximo ciclo começa na hora, ancorado na primeira kill após o prazo (`source="rollover"`, selo `CICLO`), e a confirmação da Wallet só refina a âncora. **Sem** atividade abre `WAIT_PAYOUT` e consulta a Wallet; `_wallet_fallback` rola 20 min apenas se ainda houver atividade, senão para em `IDLE`.
- `_recent_activity` usa **combate com não-capsuleer** (`gamelogs.npc_combat_target`: linha `(combat)` com alvo NPC, o gatilho da causa "Combat with a non-capsuleer" do log-off timer) e, como reserva, a linha de bounty. O combate é ~2,7× mais denso que o bounty e chega ~2 s antes dele.
- `_sync_phase_from_wallet`: durante a sessão ativa, projeta a fase a partir da **primeira kill após o payout** (`first_bounty_after`) e compara com o prazo atual. `|delta| ≤ WALLET_SYNC_TOLERANCE_S` (15 s) aplica o ajuste; acima disso mantém o relógio e registra a divergência (pode ter havido pausa ou ciclo de 15 min). Motivo de existir: o cache do ESI entrega o Wallet Journal com **~1 h** de atraso (`Expires − Last-Modified = 3600 s`), então o payout serve para conferir a fase, não para tempo real.
- Consulta à Wallet com cadência adaptativa (`WALLET_POLL_*`): 1 min perto da virada e em `WAIT_PAYOUT`, 2 min no ciclo ativo, 5 min parado; 3 falhas seguidas reduzem para 5 min. Requisição sem resposta é abandonada em 45 s (`WALLET_REQUEST_TIMEOUT_S`) e o resultado atrasado é descartado pelo número de sequência.
- Um payout da Wallet até 3 min do Reload (`DECLARED_PAYOUT_TOLERANCE_S`) é o mesmo evento: só troca o selo para `WALLET`, sem reancorar o cronômetro.
- `gamelogs.bounty_gross_between` soma o bruto em `(previous, last]`; `esi_payouts.summarize` preserva `last_amount` como `Decimal`. Antes de confirmar ou ajustar fase, `_wallet_value_matches` exige crédito ESI dentro de 2% do líquido esperado (54% do bruto). Base insuficiente ou divergência marca o timestamp para não repetir a avaliação, mas não registra payout nem move o timer.
- `config.storage.update_config`/`mutate_config` fazem lê-modifica-grava sob trava: duas telas salvando ao mesmo tempo não perdem chaves.
- Com `unittest` no processo, `config.storage` desvia config/payouts/estado para uma pasta temporária e desliga o `app.log` — a suíte nunca toca os dados do usuário.

## Fase 2 — dashboard histórico

- `services/history.py`: índice incremental `~/.evetimer/log_index.json` (versão 1). Cada arquivo guarda a assinatura `(tamanho, mtime_ns)` e: listener, início/fim, buckets **horários** `[ISK, kills, segundos com bounty, dano causado, dano recebido, acertos causados, acertos recebidos]`, inimigos, bursts e maior bounty. Arquivo inalterado não é relido; arquivo removido sai do índice.
- Limite de **3 dias** (`HISTORY_MAX_HOURS = 72`): o índice considera só arquivos gravados na janela e descarta os registros antigos (os arquivos do jogo no disco não são tocados). Medição real: **246 arquivos / 26 MB em 2,7 s** e índice de **0,09 MB**, contra 1.084 arquivos / 328 MB em 30 s (0,70 MB) sem limite. Recarga do disco em ~9 ms; F5 incremental em ~0,2 s.
- `member_history`: soma os buckets de todos os arquivos do personagem na janela, separa **sessões** por lacunas > 30 min e calcula ISK/h sobre o tempo efetivamente logado (não sobre o período do calendário).
- `fleet_history`: monta o mesmo formato de `build_dashboard`, para o dashboard não ter dois renderizadores. Onde o caminho ao vivo usa `bounty_timestamps`/`bounty_isk_per_minute`, o histórico entrega `hour_kills`/`hour_isk`; heatmap e timeline aceitam os dois.
- Janelas: **1h/6h/Sessão** leem só o arquivo mais recente (resolução de minuto); **24h/3d** usam o índice (`HISTORY_MIN_HOURS` em `config/constants.py`).
- `_aggregate_fleet` conta `kill_events` quando presente (o histórico não materializa cada evento de 2 s).
- Painel **Acumulado (log) × Pago (Wallet)**: bruto do Gamelog, crédito líquido da ESI, razão em % e diferença contra a projeção de 54%.
- A contagem usa `format_remaining`; abaixo de 10 s o agendamento passa a 100 ms.
- `config.storage` grava com `os.replace` e mantém cache de configuração por `(mtime_ns, size)`.

## Validação

```console
python -m compileall -q evetimer tests EVETimer_Dashboard_Melhorado.py
python -m unittest discover -s tests -v          # 218 testes (9 de GUI são pulados sem ESS_GUI=1)
ESS_GUI=1 xvfb-run -a python -m unittest discover -s tests/gui -t . -q
```

218 testes passam em **3.10, 3.12 e 3.13** (9 deles, de GUI, só rodam com `ESS_GUI=1`), abrangendo detecção automática, UTC/meia-noite, primeiro bounty e tolerância, linhas parciais de Gamelog, continuidade sem deriva, pausa/retomada, retomada entre reinícios, calibração de relógio, gravação atômica, máquina de ciclo (IDLE/ACTIVE/WAIT/15 min/**rollover**), sinal de sessão por **combate com NPC**, **sincronização de fase pela Wallet**, confiança/inatividade, métricas/Fleet, dependências importadas e preservação estrutural das funções e dos três visuais. Os testes de `test_audit.py` cobrem as correções da revisão (estado por personagem, migração do arquivo antigo, retomada em `legacy`, renovação concorrente do token e status no modo ultra), `test_hardening.py` cobre o endurecimento (confirmação do Reload pela Wallet, cadência e watchdog da consulta, prioridade do status, configuração concorrente, ajuste de fase, log sem duplicação e isolamento da suíte) e `test_history.py` cobre o índice incremental (inclusive o **limite de 3 dias**) e a agregação histórica.

Os fingerprints em `tests/migration_fingerprints.json` derivam do código original, não de uma cópia executada do monolito. São uma proteção da extração; alterações funcionais futuras devem atualizar conscientemente esses contratos — `tools/refresh_fingerprints.py` mostra o drift por símbolo e o diff do código normalizado antes de gravar.

O Tkinter agora é exercitado de verdade: `tests/gui/` monta `TimerFrame` nos três modos, liga/pausa o ciclo, troca de status, destrói (verificando que nenhum `after` sobrevive) e abre `StartFrame`/`PickerFrame`. Roda sob `xvfb-run` na CI Linux e fica desligado por padrão para não abrir janelas na máquina de quem desenvolve. O diálogo do dashboard não é automatizado — ele dispara threads com ESI/Wallet; essa parte segue na validação manual do `TESTE.md`.

O pacote dos testers é gerado por `tools/build_release.py`: ZIP com separador `/`, sem `__pycache__`, `MANIFEST.txt` com o sha256 de cada arquivo, e validação automática que extrai o ZIP, confere o MANIFEST e roda a suíte contra o código extraído. O ZIP é enxuto: não leva `tests/` nem os docs internos (só `docs/ESI.md`); os testes do repositório são copiados para a cópia extraída apenas durante a validação (`verify(..., tests_source=)`). Dois builds do mesmo commit produzem o mesmo hash.
## Atalhos descontinuados e ciclos de 15 min

F6, F7, F11 e F12 foram descontinuados (o F12 e o botão `15m` saíram na 8.2.2; a ação manual é o `Reload`). Desde a 8.1, a Wallet também detecta ciclos de 15 min automaticamente (inclusive consecutivos) e o ciclo seguinte volta a 1.200 s quando a sequência termina. F8 e F9 permanecem inalterados.
