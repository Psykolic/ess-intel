# EVE Intel — Painel pessoal de intel

Aplicativo local (Windows 11) que acompanha os canais de intel das suas contas de EVE Online,
mostra um mapa de stargates com alerta sonoro por distancia do home system e integra
kills do zKillboard e contexto do DOTLAN.

Baseado na especificacao em `EVE_Intel_Documentacao_Final.md`; o plano de implementacao
esta em `PROPOSTA_IMPLEMENTACAO.md`.

## Estado atual — Fases 0 a 4 (esqueleto, SDE/grafo, mapa, chatlogs, parser, alertas, feed, kills, DOTLAN e configuração)

Entregue nestas fases:

- estrutura do pacote `eve_intel/` (config, db, sde, map, logs, intel, audio, ui, utils)
- preferencias locais (`prefs.json`) criadas na primeira execucao
- banco SQLite com o schema versionado (sistemas, gates, distâncias, logs, eventos, alertas, kills, ...)
- importacao do SDE (zip oficial ou pasta extraida) em transacao unica, com versao identificada
  (formato atual da CCP conferido no build 3772124: dicionário por ID, `position2D`)
- grafo de stargates permanentes + distâncias por BFS (recalculadas na troca de home/SDE)
- mapa interativo: nós/arestas, estrela do home, pulso de avistamento, zoom na roda,
  pan, modos **proximidade** e **região**, menu de contexto (definir home, DOTLAN,
  copiar nome), animações reduzidas, LOD por zoom
- painel de detalhe do sistema (dados do SDE + distância + faixa sonora)
- descoberta e leitura de chatlogs: encoding (BOM UTF-16 LE/BE, UTF-8, fallback),
  cabecalho de sessao, linha parcial, truncamento/rotação, offsets persistidos e
  políticas de início (fim do histórico na 1ª execução, cabeçalho para sessão nova)
- **parser/classificador de intel (2B)**: linha do cliente → evento (avistamento,
  pergunta, clear, direção, ambiguidade) com resolução de nomes e abreviações pelo
  SDE + `vocabulary.yaml`; dedup cross-client (7 arquivos = 1 evento, 7 observações);
  persistência de evento/observações/menções/offset em uma única transação
- **alerta sonoro (2C)**: faixa de jumps inclusiva (home = 0), **um som por evento**
  (o mais próximo quando vários sistemas são citados), silencioso na retomada e
  nas releituras; ambíguo/fora da faixa/sem rota nunca soam; estado de presença
  por sistema (pergunta mantém, clear encerra, expiração configuravel)
- **feed de eventos (2D)**: tabela cronológica na janela (hora EVE, sistemas,
  relato, idade, nº de contas), seleção sincronizada com o mapa nos dois
  sentidos, duplo clique abre o arquivo de chatlog observado, pulso apenas de
  eventos novos (vistos depois que a janela abriu), barra de status com o estado
  de cada fonte (SDE, chatlogs, eventos, alertas, vocabulário)
- **DOTLAN (3B)**: RSS do sistema validado contra feeds reais, associado a
  sistema/região pelos IDs do SDE, dedupe por item, estado da fonte e seção
  "Contexto DOTLAN" no painel de detalhe (contexto, nunca presença/som)
- **configuração (4)**: botão "Configurar…" com abas Geral (home com
  autocompletar, faixa, som .wav + Testar), Canais (pasta, escanear canais dos
  chatlogs recentes, marcar; nenhum marcado = todos), Mapa, Vocabulário
  (abreviações e gírias → `vocabulary.yaml`) e Avançado (expiração, nível de
  log); validação contra o SDE antes de gravar; Cancelar não muda nada. Os
  canais marcados agora **filtram** o `--process-logs`
- **faixa de radar (4.1)**: overlay compacto e futurista (860×104) que só
  aparece quando nasce um alerta — painel escuro translúcido com cantos
  chanfrados, trilha de jumps a partir do home, blips com brilho/pulso por
  classe (vermelho = hostil, âmbar = em rota) e o último relato à direita.
  Sempre no topo, **nunca rouba o foco**, cliques atravessam para o jogo
  (opcional), some sozinha após N segundos e não gasta CPU escondida.
  Configurável na aba Mapa (posição topo/base × centro/esquerda/direita, tempo, opacidade,
  click-through, monitor, botão "Testar faixa"). Requer o EVE em janela ou
  janela sem bordas (tela cheia exclusiva cobre qualquer overlay)
- **mapa e detalhe (4.3)**: paleta marinho/ciano da faixa de radar, grade
  sutil, nós com brilho; rótulos em pixels de tela (legíveis em qualquer
  zoom) numa camada acima dos nós, com fundo (as linhas passam por trás) e
  posição sem colisão (direita → esquerda → cima → baixo; sem espaço, aparece
  no hover/seleção); nome do home depois da estrela. Painel: nome da região,
  relatos recentes do sistema, kills do zKill, DOTLAN — tudo rolável
- **tema da janela (4.4)**: escuro marinho/ciano (padrão) ou claro, em
  Configurar → Mapa; vale na hora e na abertura. O mapa e a faixa de radar
  são sempre escuros
- **pipeline ao vivo (4.2)**: a janela processa os chatlogs sozinha, numa
  thread própria (rodada de 1 s): segue só arquivos com escrita nas últimas
  24 h, acha clientes que logam depois (mtime da pasta + varredura de 60 s),
  toca o som e acende a faixa na hora (medido: 0,2–1 s da linha à faixa).
  Estado na barra ("ao vivo: seguindo N arquivo(s) com escrita recente" / pasta não encontrada /
  erro). O `--process-logs` continua existindo, mas não precisa mais rodar
  ao lado da janela
- **ponte de alertas**: o pipeline ao vivo exporta os alertas ativos em `ess-bridge.json` (schema 1, JSON compacto, escrita atômica) no diretório de dados, para o ESS EVE Timer ler — arquivo local, sem rede
- CLI de manutencao (nao requer Qt): `--print-config`, `--init-db`, `--import-sde`,
  `--set-home`, `--distance`, `--scan-logs [pasta]`, `--process-logs [pasta]`
  (`--dry-run`), `--poll-killboard`, `--kills [sistema]`, `--dotlan-check`,
  `--dotlan-import`, `--dotlan-file`, `--dotlan [sistema]`, `--reset-config`,
  `--version`
- testes (stdlib `unittest`, compativeis com pytest): 479 testes (os de Qt rodam
  apenas com PySide6 instalado)

Ainda nao implementado: importação DOTLAN periódica dentro da janela, marcador de kill no mapa (3A, parte
gráfica) e o piloto (5).

## Requisitos

- Python >= 3.10 (desenvolvido e testado com 3.12)
- PySide6 >= 6.6 para a interface; sem Qt o app ainda permite as tarefas de CLI

## Instalacao

```bash
# na raiz do projeto (intel/)
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -e .          # runtime
pip install -e .[dev]     # + pytest, pytest-qt, ruff
```

## Windows (piloto)

1. Instale o Python 3.12 (python.org), marcando "Add python.exe to PATH".
2. Extraia o pacote (`EVE-Intel/` com `intel\` e `dados\` lado a lado) e dê
   dois cliques em `intel\iniciar.pyw`
   (sem console). Na primeira vez — e sempre que o `pyproject.toml` mudar —
   uma janelinha mostra a criação do `.venv` e a instalação (PySide6 leva
   alguns minutos); depois só abre o app. Erros aparecem em caixa de
   diálogo, com detalhe em `instalacao.log` ou `erro_ao_abrir.log` na pasta.
   `python iniciar.pyw --verificar` (num terminal) só mostra o que faria.
3. Dados ficam em `%APPDATA%\EVE-Intel` (banco, `prefs.json`, logs). Se o
   pacote traz a pasta `dados\` (ao lado de `intel\`) com `intel.db` e
   `prefs.json`, o `iniciar.pyw` copia cada um para lá sozinho na abertura —
   só se ainda não existir (nunca sobrescreve o banco de quem já usa).
4. Durante o piloto o app grava em `%APPDATA%\EVE-Intel\logs`:
   `latencia.csv` (do append da linha à tela, por evento; resumo p95 na barra
   de status) e `mensagens_sem_sistema.txt` (mensagens dos canais escolhidos
   que não viraram evento — para calibrar o vocabulário).
5. No cliente EVE: Settings → Chat → **Log Chat to File** ligado; jogo em
   janela ou janela sem bordas (a faixa de radar não aparece sobre tela cheia
   exclusiva).

## Uso

```bash
python -m eve_intel                    # abre a janela (requer PySide6)
python -m eve_intel --print-config     # paths, prefs, SDE aplicado e tabelas (sem GUI)
python -m eve_intel --init-db          # cria/atualiza o schema do banco
python -m eve_intel --version
eve-intel                              # apos pip install (entry point)
```

### SDE e distâncias (fase 1A)

```bash
# importar o SDE (arquivo local ou URL http/https)
python -m eve_intel --import-sde C:\Downloads\sde-2249080.zip
python -m eve_intel --import-sde "https://.../sde-2249080.zip"

# trocar o home (validado contra o SDE) e recalcular distâncias
python -m eve_intel --set-home JZV-F4

# distância por gates até o home atual ("sem rota por gates" para desconexos)
python -m eve_intel --distance 7RM-N0
```

Onde obter o SDE: pagina de dados de mapa da CCP (link em
`EVE_Intel_Documentacao_Final.md`, secao de referências) — "Static Data Export".
Um zip/pasta com `mapSolarSystems.yaml`, `mapRegions.yaml`, `mapStargates.yaml`
(opcionalmente `mapSolarSystemSecurity.yaml`/`.csv`) serve. A versão aplicada
fica em `--print-config` (campo `sde`).

Notas de importacao:

- uma transação por importação (nada de banco pela metade);
- com dados dependentes no banco (menções, kills, alertas, DOTLAN) a importação
  é bloqueada; `--force` substitui a topologia e apaga esses dados;
- sistemas desconectados (sem stargates) ficam com distância nula
  ("sem rota por gates") e continuam visíveis no mapa.

### Chatlogs (fase 2A)

```bash
# relata canal/ouvinte/sessão/encoding de cada arquivo .txt da pasta
python -m eve_intel --scan-logs C:\Users\<voce>\Documents\EVE\logs\Chatlogs

# sem argumento: usa prefs.log_folder ou a pasta padrão do cliente EVE
python -m eve_intel --scan-logs
```

Notas de leitura:

- **primeira execucao**: arquivos existentes comecam no fim (não varre histórico);
- **sessao criada durante a execucao**: lida desde o cabecalho;
- **retomada**: continua do último byte completo confirmado (linha parcial é
  relida quando a quebra de linha chega);
- **truncamento/rotacao**: detectado e relido do início, com sinalização;
- pasta compartilhada entre contas: todos os arquivos são identificados por
  cabecalho (canal, ouvinte, sessao) — o nome do arquivo apenas sugere.

O pipeline que transforma essas linhas em eventos (parser/classificador desta
fase; sons e feed na janela nas fases 2C/2D) já grava eventos, observações e
menções no banco — veja abaixo.

### Parser de intel (fase 2B)

```bash
# uma rodada do pipeline: watcher → parser → classificador → banco
python -m eve_intel --process-logs C:\Users\<voce>\Documents\EVE\logs\Chatlogs

# análise sem gravar nada e sem avançar offsets (seguro a qualquer momento)
python -m eve_intel --process-logs --dry-run
```

Regras implementadas (especificação seção 3, passos 2-4):

- **normalização** sem perda: minúsculas, espaços colapsados, setas canônicas —
  números, `?` e a direção são preservados;
- **classes**: avistamento (`JZV-F4 +3 neuts`), pergunta (`JZV-F4 clear?` — a
  pergunta mantém o estado), clear (`JZV-F4 clr`), direção (`A -> B` adjacentes
  com seta) e **ambiguidade** (abreviação que bate com 2+ sistemas: evidência
  mantida, som suprimido — o som chega na 2C);
- **resolução** de nomes e abreviações: nome exato (SDE) → prefixo inequívoco →
  `vocabulary.yaml` (veja abaixo); token sem candidato não cria evento e é
  registrado para revisão do vocabulário;
- **dedup cross-client**: chave canais+autor+horário+texto normalizado — a mesma
  linha em 7 contas vira 1 evento com 7 observações;
- **transação única**: evento + observações + menções + offset do arquivo; falha
  no meio deixa a linha para releitura (nunca duplica nem perde intel).

Regras do som (2C):

- soa **depois do commit**, uma vez por evento — sete contas, um som;
- elegíveis: avistamento e direção com sistema resolvido, com rota por gates e
  dentro de `min_jumps`–`max_jumps` (inclusive; home = 0); pergunta e clear não
  alertam; ambíguo, fora da faixa, sem rota ou expirado ficam no histórico sem som;
- na retomada, eventos já no banco ficam **silenciosos** (o alerta nasce com o
  evento novo; a chave `(evento, sistema)` no banco jamais duplica a linha);
- o pulso no mapa atinge todos os sistemas citados do evento novo (a cena
  destaca só os visíveis no recorte atual).

Vocabulário configurável em `vocabulary.yaml` (criado automaticamente se as
preferências antigas tiverem conteúdo):

```yaml
systems:
  f4: JZV-F4        # abreviação → nome canônico do sistema
  jita: Jita
aliases:
  red: hostil       # gíria → palavra canônica (documentação do canal)
```

### Kills do zKillboard (fase 3A)

```bash
# uma rodada do feed R2Z2: cursor → pacotes → kills do escopo local
python -m eve_intel --poll-killboard

# kills recentes por horário do combate (todas ou de um sistema)
python -m eve_intel --kills
python -m eve_intel --kills JZV-F4
```

Regras do feed (especificação, seção 2):

- **primeira execução** começa na ponta da sequência (não varre histórico);
- **cursor + kills na mesma transação** — inclusive ao descartar itens fora do
  escopo (sistema fora do SDE local);
- **404 na ponta**: pacote ainda não publicado; cursor mantido e cooldown de
  6 s antes de tentar de novo;
- **lacuna no meio** (pacote ausente): sinaliza `gap_detected`, sonda até 3
  sequências à frente, retoma no disponível e **suprime destaques de
  recuperação**;
- **falha de rede**: recua sem avançar o cursor; kills continuam ordenadas por
  **horário do combate** (não pelo recebimento) — kill publicada após um clear
  posiciona pelo combate e não altera o estado de presença reportada;
- `User-Agent` identificado (`eve-intel/<versão> (painel pessoal de intel)`),
  intervalo mínimo de 1 s entre pacotes.

### DOTLAN — RSS do sistema (fase 3B)

```bash
# validação: baixa, interpreta e mostra a associação SEM gravar (padrão: o home)
python -m eve_intel --dotlan-check
python -m eve_intel --dotlan-check P-UCRP

# importação (repetir não duplica; item sem associação é promovido depois do SDE)
python -m eve_intel --dotlan-import P-UCRP

# reproduzir um feed capturado, sem rede
python -m eve_intel --dotlan-import P-UCRP --dotlan-file tests/fixtures/dotlan_feed_p-ucrp.xml

# itens gravados do sistema + itens só da região dele
python -m eve_intel --dotlan P-UCRP
```

O que o feed **é** (validado em 2026-12-04 contra os feeds reais de P-UCRP/Tenal
e JZV-F4): um "Live Ticker" de **contexto regional lento** — soberania (Gain,
Lost, Transfer, Upgrade) e incursões (AttackStart, State, Boss, AttackEnd),
50 itens por feed, com meses entre eventos. **Não é intel de presença**: nunca
pulsa, nunca soa, nunca muda o estado do sistema; aparece só no painel de
detalhe ("Contexto DOTLAN") e na barra de status.

- associação pelos IDs do EVE nos spans da descrição (`link-5-<sistema>`,
  `link-3-<região>`), conferidos contra o SDE local **com o mesmo nome**;
  incursão (cita constelação) associa à região; divergência ou ID fora do SDE
  = "sem associação confiável" (o item fica guardado com o link);
- dedupe pelo número do ticker (`/ticker/<n>`); `pubDate` gravado em UTC;
- estado da fonte: desabilitado · RSS indisponível · sem associação confiável ·
  ok com a última consulta bem-sucedida;
- a janela não consulta a rede: a importação é feita pela CLI (como o zKill).

## Paths padrao

| Item | Windows | Linux |
|---|---|---|
| diretorio de dados | `%APPDATA%\EVE-Intel` | `~/.config/eve-intel` |
| banco | `%APPDATA%\EVE-Intel\intel.db` | `~/.config/eve-intel/intel.db` |
| prefs | `%APPDATA%\EVE-Intel\prefs.json` | `~/.config/eve-intel/prefs.json` |
| vocabulario | `%APPDATA%\EVE-Intel\vocabulary.yaml` | `~/.config/eve-intel/vocabulary.yaml` |
| logs do app | `%APPDATA%\EVE-Intel\logs\` | `~/.config/eve-intel/logs/` |

Sobrescreva com as variaveis de ambiente `EVE_INTEL_HOME` (diretorio de dados) e
`EVE_INTEL_DB` (caminho do banco).

## Testes e lint

```bash
python -m unittest discover -s tests -v   # ou: python -m pytest -q
ruff check .
```

## Estrutura

```
eve_intel/
  __main__.py          # python -m eve_intel
  app.py               # bootstrap: prefs, banco, comandos SDE/logs/intel, Qt
  config/              # preferencias (defaults, load/save, validacao)
  db/                  # schema.sql, conexao, repositorios (sde/systems/logfiles/events)
  sde/                 # leitura do SDE, parsers, grafo BFS, home/distâncias
  map/                 # layout/LOD (Qt-free), itens, cena e view do mapa
  logs/                # descoberta, tailer (encoding/parcial/truncamento), watcher
  intel/               # parser, classificador, vocabulario, alertas e processador
  audio/               # som de alerta (Null para headless, QtSoundEffect no app)
  zkill/               # feed R2Z2 do zKillboard (cliente, modelos, processador)
  ui/                  # MainWindow, feed de eventos, painel de detalhe do sistema
  utils/               # paths de plataforma, logging, links externos
tests/                 # unittest: prefs, paths, schema, SDE, grafo, mapa, logs, intel, CLI
```