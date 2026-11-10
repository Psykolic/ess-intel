# Arquitetura e migração incremental

Base: `main@34a3b9921a34ad11c561fb94788a258965548364`.

## Organização

| Diretório | Responsabilidade |
|---|---|
| `evetimer/core/` | Regras de ciclo monotônico, horários UTC, confiança e cálculos de métricas, sem imports de UI ou serviços |
| `evetimer/services/` | Gamelogs, relógio EVE, persistência de payouts, Fleet, análise de logs, alertas, integração Windows e coordenação da sincronização |
| `evetimer/ui/` | Telas Tkinter, três visuais do timer, dashboard, diálogos e widgets |
| `evetimer/config/` | Constantes, tema e armazenamento das configurações existentes |
| `tests/` | Testes comportamentais e de integridade da migração |
| `EVETimer_Dashboard_Melhorado.py` | Entrada compatível com o comando anterior |

`TimerFrame` combina `TimerCycleMixin` e `TimerSyncMixin`. O núcleo chama callbacks de renderização, agendamento e som implementados pelo controlador Tkinter; não cria janelas. A coordenação da sincronização ainda usa callbacks e estado do controlador, preservando o fluxo anterior. Não é uma reescrita para um novo motor independente.

## Etapas

1. Extrair configurações, regras e serviços de leitura/persistência, mantendo a entrada monolítica funcional.
2. Mover a coordenação de sincronização e as telas; substituir a entrada por um launcher fino.
3. Validar contratos e preservar os corpos das funções/métodos originais com comparação de AST. Quatro métodos do motor trocam apenas chamadas de apresentação/som por callbacks equivalentes.

A publicação contém dois commits: extração dos módulos de base e integração das telas com regressões/documentação.

## Contratos preservados

- F6 registra payout e inicia 20 minutos; F11 foi descontinuado por falta dos segundos no horário exibido na Wallet.
- Primeiro bounty novo inicia uma única vez; eventos posteriores não alteram a âncora.
- O prazo usa `time.monotonic()` e avança de 1.200 em 1.200 segundos; vencimento não cria payout.
- Inatividade/confiança informam o usuário sem alterar a contagem.
- Pausar/continuar, F8/F9/F12, alertas, três visuais, dashboard e Fleet mantêm seus métodos.
- `~/.evetimer/`, formato dos arquivos JSON e descoberta dos Gamelogs permanecem iguais.

## Validação

```console
python -m compileall -q evetimer tests EVETimer_Dashboard_Melhorado.py
python -m unittest discover -s tests -v
```

18 testes locais passam, abrangendo F6 e detecção automática, UTC/meia-noite, primeiro bounty e tolerância, linhas parciais de Gamelog, continuidade sem deriva, pausa/retomada, confiança/inatividade, métricas/Fleet, dependências importadas e preservação estrutural das funções e dos três visuais.

Os fingerprints em `tests/migration_fingerprints.json` derivam do código original, não de uma cópia executada do monolito. São uma proteção da extração; alterações funcionais futuras devem atualizar conscientemente esses contratos.

Não foi possível executar o Tkinter neste ambiente sem display. Os testes não substituem uma sessão real no Windows/EVE; CI Windows/Linux valida sintaxe e lógica sem abrir janelas.
\n## F7 removido e F12 corrigido\n\nF7 e F11 foram descontinuados. F12 marca payout irregular e inicia um ciclo excepcional com 900 segundos; o ciclo seguinte retorna automaticamente a 1.200 segundos. F8 e F9 permanecem inalterados.\n