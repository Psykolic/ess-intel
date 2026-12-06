# HANDOFF — EVE Intel (painel pessoal de intel)

> **⏳ HISTÓRICO (06/12/2026):** este handoff foi escrito em 04/12 (pré-piloto)
> e não descreve o estado atual. O estado vigente do monorepo está em
> `../CLAUDE.md`, `../AGENTS.md` e `../CHANGELOG.md`; o changelog do intel fica
> em `CHANGELOG.md` desta pasta.

> Documento de passagem de bastão. Atualizado em 2026-12-04, **pronto para o piloto (fase 5)**; fases 4.1–4.4 (faixa de radar, pipeline ao vivo, visual do mapa, tema) e o inicializador `iniciar.pyw` (com cópia automática dos dados iniciais) concluídos.
> Para a sessão que continuar: leia este arquivo, verifique o estado com os
> comandos da seção 3 e siga o roteiro do piloto na seção 6.

## 1. O que é o projeto

Aplicativo **local** (Windows 11, uso pessoal) que acompanha os canais de intel
das contas de EVE Online do usuário e responde numa olhada de segundo monitor:
**o que foi reportado, em qual sistema, a quantos jumps do home e há quanto tempo**.

- Stack: **Python 3.10+ / PySide6 / SQLite (WAL)**; sem servidor, sem nuvem.
- Fontes: chatlogs locais (UTF-16 LE), SDE da CCP (mapa/stargates), zKillboard
  (R2Z2), DOTLAN (links/RSS opcional).
- Especificação completa: `EVE_Intel_Documentacao_Final.md` (manda sobre qualquer
  rascunho), proposta original em `Proposta_Painel_Intel_EVE.md` e o plano de
  implementação em `PROPOSTA_IMPLEMENTACAO.md`.
- Repositório: git desde 2026-12-04 (`git init` autorizado pelo dono; `main` =
  snapshot inicial). Destino canônico: `ess/eve-intel` no Forgejo, na esteira do
  agent-hub (contrato `AGENTS.md` + `scripts/verify.sh`). CI em `.github/workflows/ci.yml`.

## 2. Estado atual — o que está pronto e verificado

Fases 0, 1A, 1B, 2A, 2B, 2C, 2D, 3A, 3B, **4**, **4.1 (faixa de radar)**, **4.2 (pipeline ao vivo)**, **4.3 (visual do mapa)** e **4.4 (tema da janela)** concluídas; inicializador `iniciar.pyw` pronto. **Próximo: piloto no Windows (seção 6).**
**484 testes** no venv (`.venv/bin/python -m unittest discover -s tests`, 1 pulado);
sem PySide6 os testes Qt são pulados. `ruff check .` limpo.

**Home do usuário: P-UCRP (Tenal)** — definido em 2026-12-04 a pedido dele
(`prefs.json` do usuário). O `defaults.py` continua JZV-F4 (perfil inicial da
especificação) e as fixtures/testes seguem usando JZV-F4.

**SDE real importado** no banco do usuário (build 3772124, de
`developers.eveonline.com/static-data/`, zip em
`~/.config/eve-intel/sde-cache/`): 114 regiões, 8.490 sistemas, 6.991 ligações.
O primeiro contato com o SDE real **quebrou o parser** (feito contra um formato
suposto): o arquivo atual é dicionário por ID, nome localizado, `position2D`,
`securityStatus` no sistema e `destination: {solarSystemID, stargateID}`.
`sde/parsers.py` agora aceita os dois formatos (lista das fixtures e dicionário
da CCP), usa `CSafeLoader` (parse ~8 s) e `position2D` para o mapa;
teste `CcpCurrentFormatTest` em `tests/test_sde_parsers.py`. Distâncias
conferidas contra a rota da ESI: P-UCRP→Jita 33, P-UCRP→JZV-F4 22 (iguais).
Faixa 0–5 a partir de P-UCRP: 14 sistemas. Backups do banco:
`intel.db.bak-pre3b` (antes da 3B) e `intel.db.bak-pre-sde` (antes do SDE).

### Fase 4.4 — tema da janela — nova

- `ui/theme.py`: `apply_theme(app, theme)` — `dark` = estilo Fusion + paleta
  marinho/ciano (`dark_palette`) + `DARK_QSS` (group boxes com título ciano,
  botões de contorno fino, cabeçalhos de tabela, abas, barra de status,
  scrollbars finas, tooltips) + caixas de seleção com contorno ciano e ✓ em
  `ui/assets/check.svg` (incluído no package-data). `light` = estilo de
  fábrica (lembrado na 1ª chamada) + paleta padrão + sem folha de estilo.
  Valor desconhecido = escuro.
- Combos e spinboxes **sem** QSS de propósito (o Qt troca o desenho e as
  setas somem); com folha de estilo ativa `app.style().name()` volta vazio
  (proxy) — por isso o estilo original só é capturado sem QSS.
- `theme` saiu de `EXCLUDED_FIELDS` → combo "Tema da janela" na aba Mapa;
  `_run_gui` aplica antes de abrir a janela; `apply_config` reaplica se mudou.
  Mapa e faixa de radar se pintam sozinhos (sempre escuros).
- Testes: `tests/test_theme.py` (3; o cleanup volta ao claro para não vazar
  o tema para outros testes).

### Fase 4.3 — pendências visuais do mapa e do detalhe

- **Rótulos**: saíram do `SystemNodeItem` para `SystemLabelItem` (camada
  z=5, acima dos nós; `ItemIgnoresTransformations` = tamanho fixo em px:
  11 px, home 12 px negrito dourado). Antes eram desenhados em unidades de
  cena e no fit padrão (~0,6) viravam ~4 px. Fundo escuro translúcido — as
  linhas de gate passam por trás. `map/labels.py` (**Qt-free**):
  `place_labels` por prioridade (home → distância → nome), lados direita →
  esquerda → cima → baixo, sem cruzar rótulo posto nem círculo de nó; sem
  lado livre = oculto, mas aparece no hover e na seleção; home sempre.
  Recalculado em cada `set_zoom` (ms para ~100 nós). Home: rótulo depois da
  estrela (offset ≥ `HOME_STAR_SIZE`). Conferido com o SDE real: região
  Tenal (68 sistemas) sem sobreposição no fit padrão.
- **Paleta** alinhada à faixa de radar: fundo marinho (7,12,20), grade ciano
  quase invisível (`drawBackground`, some quando densa), arestas
  azul-acinzentadas, nós com brilho radial e contorno fino, "· Nj" em ciano.
- **Painel de detalhe**: região pelo nome (`LayoutNode.region_name`, já vinha
  no SELECT de `MapData.from_db`); placeholders "chega na fase 2D/3A"
  substituídos por dados reais — `feed_model.system_reports` (últimos relatos
  que citam o sistema, um por evento, com classe) e `system_kills` (kills do
  zKill com link); conteúdo numa `QScrollArea` com quebra de linha (DOTLAN
  não corta mais). O painel aberto se atualiza quando chega evento novo.
- Testes: `tests/test_map_labels.py` (5) e +2 em `test_map_qt` (home sempre
  rotulado depois da estrela; selecionado aparece mesmo sem espaço).
- (O tema do resto da janela veio na 4.4.)

### Fase 4.2 — pipeline ao vivo na janela + monitor da faixa

- `intel/live.py` (**Qt-free**): `LivePipeline.poll()` = uma rodada do
  `--process-logs` (watcher → processor → banco) com conexão de escrita
  **própria** (aberta no 1º poll = na thread do worker). Varre a pasta na
  partida, quando o **mtime da pasta** muda (arquivo novo) ou a cada 60 s;
  segue só arquivos com escrita nas últimas 24 h. Sem som: alertas voltam em
  `LiveRound.alerts` e a thread gráfica toca (um por alerta = um por evento).
  `configure(prefs)` remonta o processor (política, canais, vocabulário
  relido); watcher só é refeito se a pasta mudar. Pasta ausente = estado
  `sem-pasta` (tenta de novo); cada erro distinto é logado uma vez.
- `logs/watcher.py` ganhou opções **opt-in** (CLI inalterada):
  `active_within` (janela de atividade; desconhecido fora dela tem o tamanho
  lembrado em `_dormant` para não perder a 1ª linha quando acordar),
  `auto_discover=False` (rodada vazia não relê a pasta), `refresh()` (só
  acrescenta/remove tailers, nunca refaz os existentes), `isolate_errors`
  (falha fica no arquivo: tailer recriado do offset confirmado do banco, os
  outros seguem). `mark_offset` só quando o offset mudou (vale para a CLI).
  `deactivate_missing` recebe **todos** os arquivos da pasta (o `active` não
  muda de sentido).
- `ui/live_worker.py`: `LiveWorker` na `QThread` (timer criado em `start`),
  `LiveController` na thread gráfica, só sinais enfileirados. `stop()`:
  worker para o timer e fecha a conexão → `quit` → `wait`.
  `MainWindow(live=True)` (só `_run_gui` liga; testes ficam sem thread),
  `live_folder_resolver` para testes (nunca tocar a pasta real do EVE);
  `closeEvent` para a thread **antes** de fechar a conexão de leitura;
  `apply_config`/troca de home reconfiguram; rodada com evento chama
  `_refresh_feed` na hora. Status na barra: "ao vivo: seguindo N arquivo(s) com escrita recente".
- Medido com o banco real (cópia), P-UCRP, chatlog temporário: linha →
  som + faixa em 0,24 / 1,0 / 1,03 s (meta do piloto: 95 % ≤ 2 s).
- Faixa: pref `overlay_screen` (nome da tela do Qt; vazio = principal),
  combo "Monitor" com nome + resolução; tela salva e desconectada aparece
  como "(desconectado)" e não é trocada no OK; `place()` cai na principal.
- Testes: `tests/test_live.py` (9: rodadas, cliente que loga depois, arquivo
  que acorda, pasta ausente, reconfiguração, offsets sem reescrita + falha
  isolada, thread real, janela com som único e faixa, sessão de 1 h atrás em UTC-3) e +1 em `test_radar`.
- **Fuso horário (bug corrigido):** "Session started" do log é hora do EVE
  (UTC); CLI e pipeline comparavam com `datetime.now()` local. Neste box
  (UTC-3) toda sessão das últimas 3 h parecia posterior ao app e era relida
  do cabeçalho (histórico com som). Agora `logs.discover.eve_clock_now()`
  (UTC ingênuo) nos dois; testes que montam cabeçalho usam UTC.
- **Não confirmado em Windows real**: foco/topo/click-through da faixa e o
  comportamento do watcher com o cliente EVE escrevendo (lock de arquivo,
  mtime da pasta no NTFS) — conferir no piloto.

### Fase 4.1 — faixa de radar (overlay só em alerta)

Pedido do usuário: o mapa parecia "atrasado"; ele quer algo compacto, que só
apareça nos alertas e não atrapalhe a gameplay, com visual futurista "como o
jogo". Escolheu o conceito 2 (faixa de radar) entre três propostas.

- `ui/radar_model.py` (**Qt-free**): `RadarBlip` (alerta + sistema, distância,
  classe/quantidade da menção, autor, texto), `RadarFrame` (blips sem repetir
  id, mais novo primeiro, teto `MAX_BLIPS=8`), `last_alert_id`,
  `new_blips_since` (classe e quantidade por **subconsulta** — várias menções
  do mesmo evento/sistema nunca duplicam o blip; avistamento > direção >
  pergunta > clear; `MAX(quantity)`), `track_fraction` (presa a 0..máximo: a
  faixa pode encolher depois do alerta), `lane_offsets` (empilha blips na
  mesma distância), `format_age`.
- `ui/radar_strip.py`: `RadarStrip` pinta tudo com `QPainter` (sem fonte nem
  arte da CCP — só geometria e cor). Janela **sem pai** (ao minimizar a
  principal para jogar ela continua viva; `MainWindow.closeEvent` a fecha),
  `Tool | Frameless | StaysOnTop | WindowDoesNotAcceptFocus`,
  `WA_ShowWithoutActivating`, `WA_TranslucentBackground`; click-through via
  `WindowTransparentForInput` (só vale depois de novo `show()` —
  `_apply_flags` refaz). Um timer de esconder reiniciado a cada alerta;
  animação ~30 fps **só visível**; movimento reduzido = sem timer de animação,
  só idade a cada 1 s; escondida = nenhum timer. `phase` fixa a animação
  (testes/capturas). Posição: centro da tela principal, topo ou base.
- Prefs novas (todas na aba Mapa): `overlay_enabled`, `overlay_position`
  (top/bottom), `overlay_hide_seconds` (3–120), `overlay_opacity` (30–100 %,
  inteiro), `overlay_click_through`. "Testar faixa" mostra um alerta de
  exemplo com os valores do rascunho, sem salvar.
- `MainWindow`: `_last_seen_alert = MAX(alert_id)` na abertura (alertas
  antigos nunca acendem a faixa); `_poll_alerts` no `_refresh_feed` (1 s);
  `apply_config`, troca de home e o botão de animações sincronizam a faixa;
  desligar esconde na hora.
- (Resolvido na 4.2: a janela agora processa os chatlogs sozinha.)
- Testes: `tests/test_radar.py` (14: modelo, prefs, overlay offscreen e
  integração com a janela). Renders conferidos com o banco real (P-UCRP:
  7D-PAT 2j, C-XNUA 3j, 6-AOLS 4j).

### Fase 4 — janela de configuração

- `ui/config_model.py` (**Qt-free**): `ConfigDraft` (cópia **profunda** das
  prefs + linhas do vocabulário), `validate_draft` (erros bloqueantes e avisos
  contra o SDE: home existe — gravado com o nome canônico; faixa; expiração;
  som existe e é `.wav`; pasta existe; vocabulário: alvo existe no SDE, chave
  de uma palavra, sem duplicata (case-insensitive), não é palavra de clear do
  classificador, não esconde outro sistema real), `apply_draft` (ordem:
  valida → troca o home no banco → `prefs.json` → `vocabulary.yaml`; não muta
  as prefs vivas) e `discover_channels` (N chatlogs mais recentes pela data do
  nome, agrupados por canal com as contas).
- `CONTROLLED_FIELDS` + `EXCLUDED_FIELDS` (com motivo) cobrem **todos** os
  campos de `Preferences` — teste garante. Fora da janela: `dotlan_auto_import` (não há importação automática),
  `vocabulary` (legado: a fonte é o `vocabulary.yaml`).
- `ui/config_dialog.py`: abas Geral/Canais/Mapa/Vocabulário/Avançado;
  varredura de canais em `QThreadPool`; botão Testar usa o mesmo player dos
  alertas. `MainWindow`: botão "Configurar…", `open_config_dialog`,
  `apply_config` (atualiza título, faixa, animações, modo, feed; troca de home
  reaproveita `_reload_world_for_home`, extraído de `_on_set_home`).
- **Filtro de canais ligado**: `--process-logs` passa `prefs.channels`
  (vazio = todos) ao `IntelProcessor`; mensagens descartadas aparecem como
  "N de canais não escolhidos" (`stats.other_channel`); o offset avança.
- `Vocabulary.save` agora é atômico (tmp + `os.replace`).
- `apply_config` refaz o layout quando muda modo **ou faixa** (o recorte de
  proximidade depende de `max_jumps`) e atualiza o detalhe do sistema
  selecionado. Avisos (ex.: canal marcado sem log ativo com esse nome exato —
  o filtro diferencia maiúsculas) aparecem no 1º OK; o 2º OK salva.
- **Gírias** (`aliases`) são guardadas mas **nada as usa** na interpretação —
  a aba diz isso; ligar ao parser é trabalho futuro.
- **Mapa com o SDE real (achado ao renderizar a janela offscreen):** o 1º
  enquadramento rodava com a área do mapa em 98×28 px (zoom 0,024) e só a
  estrela aparecia. `MapView.auto_fit` reenquadra no `resizeEvent` até o
  usuário dar zoom/arrastar ("Ajustar" religa); margem de 5 % no fit; nomes a
  partir do zoom 0,5 (antes 0,85 — o fit padrão fica ~0,6).
- Testes: `tests/test_config_model.py` (14, inclui filtro de canais pela CLI)
  e `tests/test_config_dialog.py` (8, Qt offscreen); `test_map_qt` ganhou o
  teste do auto-fit.
- Pendências vistas na janela real (corrigidas na 4.3): painel de detalhe mostra
  a região como `#10000045` em vez do nome; placeholders "chega na fase 2D/3A"
  desatualizados; a caixa "Contexto DOTLAN" corta o texto; rótulos pequenos
  no zoom padrão e a estrela cobre o nome do home; no modo região (Tenal, 68
  sistemas) linhas de gate passam sobre rótulos.

### Fase 3B — DOTLAN (RSS do sistema)

- **Feed real validado** (2026-12-04, rede acessível neste box): `/feed/P-UCRP`
  e `/feed/JZV-F4` → RSS 2.0 "Live Ticker", 50 itens, **só soberania
  (Gain/Lost/Transfer/Upgrade) e incursões (AttackStart/State/Boss/AttackEnd)**,
  meses entre itens. É contexto regional lento, **não intel de presença**.
  Fixtures reais cortadas a um item por categoria:
  `tests/fixtures/dotlan_feed_p-ucrp.xml` (P-UCRP=30003674, Tenal=10000045) e
  `tests/fixtures/dotlan_feed_jzv-f4.xml`.
- `dotlan/models.py` (puro): `parse_feed`/`parse_item`; refs dos spans
  `igb link-<typeID>-<id>` (5 sistema, 4 constelação, 3 região; 2 corp e
  16159 aliança ignorados); `source_id` = nº de `/ticker/<n>`; `pubDate` → UTC ISO.
- `dotlan/client.py`: `DotlanClient` (UA identificado, intervalo mínimo 2 s,
  transporte injetável, httpx preguiçoso); `DotlanHTTPError` = RSS indisponível.
- `dotlan/importer.py`: `associate` (1 sistema no SDE **com mesmo nome** →
  `sistema`; senão 1 região com mesmo nome → `regiao`; senão `nenhuma` com
  motivo), `check_feed` (não grava) e `import_feed` (grava).
- `db/repositories/dotlan.py`: `record_feed` (itens + estado do feed em uma
  transação, `INSERT OR IGNORE` por `source_id`, **promove** `nenhuma` →
  sistema/região na reimportação, nunca rebaixa), `record_failure` (só estado),
  `list_dotlan_events`, `feed_statuses`.
- **Schema 3** + `db/migrations.py`: colunas novas em `dotlan_events`
  (`category`, `constellation_id`, `association`, `feed_key`) via `ALTER TABLE`
  guardado por `PRAGMA table_info`; tabela nova `dotlan_feeds`. `init_schema`
  chama `apply_migrations` sempre.
- UI: `feed_model.dotlan_status` (4 estados: ausente/desabilitado, erro=RSS
  indisponível, atenção=sem associação confiável, ok + última consulta) entra em
  `source_statuses`; `feed_model.dotlan_context` + seção "Contexto DOTLAN" no
  `SystemDetailPanel` (links da fonte clicáveis).
- CLI: `--dotlan-check [SISTEMA]`, `--dotlan-import [SISTEMA]` (padrão: home),
  `--dotlan-file ARQUIVO` (reprodução sem rede), `--dotlan [SISTEMA]`.
- Aceite ao vivo (pasta temporária, não no banco do usuário): P-UCRP e JZV-F4 →
  50/50 associados; segunda importação = 0 novos, 50 duplicados.
- `db/repositories/sde.py`: item DOTLAN **sem associação** (IDs nulos) não conta
  como dependente do SDE nem é apagado no `--force` — importar o RSS antes do SDE
  não trava o `--import-sde`, e a reimportação depois promove.
- Testes: `tests/test_dotlan.py` (29) — parse, associação (com/sem SDE, nome
  divergente, fallback de região), import duplo, promoção, falha preserva itens,
  isolamento (sem chat_events/menções/alertas/pulso), 4 estados, migração de
  banco antigo, CLI e painel Qt.

### Fase 3A — kills do zKillboard (R2Z2) — nova

- `zkill/models.py` (puro): `Killmail`/`Victim`/`Attacker` + parsing tolerante
  (`parse_killmail`/`parse_package`; item ruim é ignorado, kill sem
  `solar_system_id` não é localizável) e `ZKillCursor`.
- `zkill/client.py`: `ZKillClient` — sequência em
  `/ephemeral/sequence.json`, pacotes `<n>.json`, `User-Agent` identificado,
  intervalo mínimo de 1 s e **cooldown de 6 s após 404 na ponta**; transporte
  injetável (`fetcher`) — testes sem rede; real usa `httpx` (import preguiçoso).
- `db/repositories/kills.py`: `record_package` grava **kills + cursor na mesma
  transação** (inclusive descartando fora do escopo); dedupe por `killmail_id`;
  consultas por `combat_at` (horário do combate, não do recebimento).
- `zkill/processor.py`: `ZKillProcessor.poll_once` — primeira execução nasce na
  ponta; 404 na ponta mantém o cursor; **lacuna no meio** sinaliza
  `gap_detected`, sonda até 3 sequências à frente e retoma no disponível;
  `stats.recovered_kills` marca kills de recuperação (suprimir destaque/som);
  falha de rede recua sem avançar o cursor.
- CLI: `--poll-killboard` (uma rodada real; precisa de `httpx`) e
  `--kills [sistema]` (lista por horário do combate, com link da fonte).
- **Rede ainda não exercitada**: o endpoint real não foi consultado neste box
  (permissão de rede barrada no teste); o formato do pacote segue a
  especificação e a proposta — **confirmar na máquina do usuário**.
- Testes: `tests/zkill_factories.py` (+`FakeClient`), `test_zkill_parse.py` (15),
  `test_zkill_client.py` (17), `test_zkill_repo.py` (13), `test_zkill_processor.py`
  (15) e `test_zkill_cli.py` (5).

### Fase 2D — feed de eventos e janela viva (anterior)

- `ui/feed_model.py` (**Qt-free**): `FeedRow`/`feed_rows` (uma query para o
  feed inteiro — sem consulta por linha), idade pela hora EVE (`format_age`),
  cursor de pulso (`last_event_id`/`events_since`/`systems_to_pulse`: só
  avistamento/direção, por evento novo depois do último visto) e
  `source_statuses` (SDE/chatlogs/eventos/alertas/vocabulário para a barra).
- `ui/feed_widget.py` (Qt): `FeedTableModel` + `FeedWidget` — colunas
  (hora EVE, sistemas, relato, idade, contas), tooltip por linha, cores
  (expirado acinzentado, alerta âmbar), sinais `event_selected`/`event_activated`.
- `ui/main_window.py`: feed abaixo do mapa+detalhe (splitter vertical),
  seleção nos **dois sentidos** (feed→mapa/detalhe; mapa→último evento do
  sistema), duplo clique abre o chatlog observado (`QDesktopServices`),
  `QTimer` de 1 s relê o banco e **pulsa só eventos novos** (a janela nasce
  silenciosa para o que já estava no banco), barra de status com as fontes.
- `ui/__init__.py` agora é **preguiçoso**: `ui.feed_model` importa sem
  PySide6 (testes e CLI dependem disso).
- Testes: `tests/test_feed_model.py` (15) + integração em
  `tests/test_intel_cli.py` (pipeline real pelo CLI → feed/pulso/status).

### Fase 2C — alerta, som e estado de presença (anterior)

- `intel/alerts.py` (puro): `AlertPolicy` (vem das prefs), `plan_alerts`
  (elegíveis: avistamento/direção, resolvido, com rota, dentro da faixa
  inclusiva, não expirado) e `choose_sound` (**um som por evento**: o sistema
  elegível mais próximo — empate por nome).
- `db/repositories/alerts.py`: `record_alert` (`INSERT OR IGNORE` na chave
  (evento, sistema)), leituras para feed/status.
- `audio/`: `NullSoundPlayer` (headless/CLI — conta as chamadas) e
  `QtSoundPlayer` (QSoundEffect, beep do sistema sem arquivo; import preguiçoso).
- `IntelProcessor`: após o commit de um **evento novo** planeja/grava/toca; o som
  toca depois do commit e falha de áudio **nunca** interrompe o pipeline;
  `on_pulse` é chamado por sistema citado (o feed/mapa liga em 2D);
  `policy=None` mantém o comportamento da 2B (sem alertas).
- `intel/state.py`: `system_states`/`SystemIntelState` — pergunta mantém,
  clear encerra (mantendo horário/autor), expiração por idade, ordem pelo
  horário da ocorrência; `system_states_from_db` para o feed.
- `ui/main_window.pulse_system()`: hook da GUI (a cena devolve False quando o
  nó não está no recorte; **não pôde ser exercitado** — ver seção 4).
- Testes: `tests/test_intel_alerts.py` (35): limites da faixa (0 incluso, 5
  incluso, 6 fora, min>distância fora), pergunta/clear sem som, ambíguo sem som,
  sem rota sem som, expirado sem som, multi-sistema = 1 som pelo mais próximo,
  sete contas = 1 som, releitura/restart silenciosos, falha de player não quebra
  o pipeline.

### Fase 2B — parser e classificador de intel

- `intel/models.py`: `ChatMessage`, `DraftMention`, `ResolvedMention`,
  `IntelEvent` (dedup_key = canal|autor|horário EVE|texto normalizado),
  classes `SIGHTING`/`QUESTION`/`CLEAR`/`DIRECTION`. Tudo dataclass puro.
- `intel/parser.py`: linha do cliente `[ ts ] autor > texto` → mensagem
  (linha sem ` > ` — ex.: canal `notify` — é descartada), normalização
  (minúsculas, espaços, setas canônicas; números/`?`/direção preservados),
  extração de tokens (forma EVE + palavras do vocabulário), quantidade com
  sinal, snippet com janela de 3 palavras para cada lado.
- `intel/classifier.py`: pergunta (`?` no fim) > clear (`clear|clr|clean`) >
  avistamento; direção só com seta entre **dois tokens**.
- `intel/vocabulary.py`: `Vocabulary` (YAML em `<dados>/vocabulary.yaml`,
  migração única a partir do `prefs.vocabulary` anterior) e `SystemResolver`
  (nome exato → prefixo inequívoco; 2+ candidatos = **ambíguo**, evidência
  mantida; 0 candidatos = **não resolvido**, sem evento e token registrado para
  revisão).
- `intel/processor.py`: `IntelProcessor` — `analyze_line` (identify+interpret,
  sem banco) e `process_line` (identify+interpret+persist); stats honestos;
  canal vem do `log_files` (cabeçalho manda); sem SDE importado não cria evento.
- `db/repositories/events.py`: `record_event` — evento/observações/menções/
  offset em **uma transação** (`INSERT OR IGNORE` nas observações; offset só
  avança com `MAX`); leituras para CLI/feed (`list_events`, `mentions_of`, ...).
- `logs/watcher.py`: campo `persist_offsets` (dry-run não consome offsets).
- CLI: `--process-logs [pasta]` (uma rodada completa, gravando) e `--dry-run`.
- Testes novos: `tests/test_intel_parse.py`, `test_intel_classify.py`,
  `test_intel_vocab.py`, `test_intel_processor.py` (inclui o aceite: mesma linha
  em 7 arquivos = 1 evento/7 observações, pergunta/clear/ambiguidade/direção,
  linha parcial completada após reinício, processamento único, restart sem
  reprocessar) e `test_intel_cli.py` (`--process-logs`, `--dry-run`, sem SDE,
  pasta inexistente).

### Fases anteriores (resumo do que já era verdade)

- Fase 0/1A/1B/2A permanecem como estavam (SDE+grafo, mapa headless-testável,
  chatlogs com offsets/linha parcial/truncamento). Nada foi regredido: os 167
  testes antigos continuam verdes dentro dos 259.

### Inicializador do Windows (`iniciar.pyw`)

Duplo clique (pythonw, sem console): fora do `.venv` confere se precisa
instalar (`.venv` sem Python/pip, ou hash do `pyproject.toml` diferente do
gravado em `.venv/eve-intel-instalado.txt`) → instala com janelinha tkinter
de progresso (`venv --clear`, pip, `pip install -e .`; log em
`instalacao.log`; criação interrompida apaga o `.venv` parcial) → reabre a
si mesmo com o `pythonw` do `.venv`, que roda `eve_intel.app.main([])`;
exceção vira caixa de diálogo + `erro_ao_abrir.log`. Testado neste box:
instalação do zero (pip + PySide6 do cache em 13 s, marca gravada) e o
relançamento abrindo a janela. **Não testado no Windows.** Este Linux não
tem `ensurepip` (falta `python3.12-venv`); o caminho de erro foi exercitado.

**Dados iniciais (`seed_data`)**: já dentro do `.venv`, antes de `main()`, o
`run_app` procura `dados/` ao lado de `intel/` (layout do pacote) ou dentro
dele e copia `intel.db` e `prefs.json` para `user_data_dir()` — cada um só
se ainda não existir; o banco é pulado se houver `intel.db-*` sobrando no
destino; cópia em `<nome>.copiando` + `os.replace`. Roda em toda abertura
(no-op depois da 1ª). `--verificar` mostra a pasta `dados` encontrada.
Testes: `tests/test_launcher_seed.py` (5) + simulação do pacote extraído
com `EVE_INTEL_HOME` temporário (1ª abertura copia, banco idêntico; 2ª nada).

## 3. Como verificar (comandos)

```bash
cd /home/asdrubous/agentic-projects/intel
PYTHONPATH=. python3 -m unittest discover -s tests     # headless (Qt pulado)
python3 -m compileall -q eve_intel tests
PYTHONPATH=. python3 -m eve_intel --print-config       # JSON: paths/prefs/SDE/tabelas
```

Desde a 3A o box tem venv próprio (`intel/.venv`, com PySide6, httpx, pytest,
ruff) — com ele os 23 testes Qt e o lint finalmente rodam (ver seção 4):

```bash
.venv/bin/python -m unittest discover -s tests         # inclui Qt (offscreen)
.venv/bin/ruff check .
```

Na máquina do usuário (Windows): abrir com duplo clique em `iniciar.pyw`
(seção 6.2). CLI com o Python do `.venv`, na pasta `intel`:

```bash
.venv\Scripts\python -m eve_intel --print-config
python -m eve_intel --import-sde C:\Downloads\sde-2249080.zip
python -m eve_intel --process-logs "C:\Users\<voce>\Documents\EVE\logs\Chatlogs"
python -m eve_intel --process-logs --dry-run           # análise sem gravar
python -m eve_intel --poll-killboard                    # feed R2Z2 (precisa de rede)
python -m eve_intel --kills JZV-F4
python -m eve_intel --dotlan-check P-UCRP            # valida o RSS sem gravar
python -m eve_intel --dotlan-import P-UCRP
```

**Não commitar** nada (o usuário não pediu). Não há git nesta pasta.

## 4. Ambiente deste box de desenvolvimento (importante)

- Linux. O `python3` do sistema **não tem pip nem PySide6**; desde a 3A existe
  `intel/.venv` (criado com `--without-pip` + get-pip.py, por pedido do usuário)
  com PySide6, watchdog, httpx, PyYAML, pytest, pytest-qt e ruff instalados.
  Use `.venv/bin/python` para testes/lint; o `python3` do sistema ainda serve
  para o headless (`PYTHONPATH=. python3 -m unittest ...`).
- **Testes Qt**: `tests/test_ui.py` e `test_map_qt.py` são
  `skipUnless(HAS_Qt)`; rodam no venv (QT_QPA_PLATFORM=offscreen). A janela
  ainda **não foi vista por um humano** — offscreen prova que constrói.
- **Lint**: ruff disponível no venv; CI (`.github/workflows/ci.yml`) garante
  quando o projeto for para um repo.
- **Rede**: PyPI e DOTLAN acessíveis (curl/httpx funcionaram em 2026-12-04).
  zKillboard **ainda não** foi exercitado ao vivo — como a rede agora responde,
  vale tentar `--poll-killboard` numa pasta temporária (`EVE_INTEL_HOME`).
- Portanto: o que depende de aparência/interação real (threads da GUI, som,
  mapa com kills) continua **não verificado** sem a máquina do usuário. Com o
  SDE real, o mapa usa `position2D` da CCP — orientação/escala **não vistas**.

## 5. Convenções e decisões a preservar

1. **Especificação manda** (`EVE_Intel_Documentacao_Final.md`); em dúvida, o doc
   vence qualquer escolha de código anterior.
2. **Pacotes com ciclo de import** (`sde`, `map`, `logs`, `intel`) usam
   `__init__` preguiçoso via `__getattr__` + `_LAZY`; só módulos sem dependência
   de banco entram eager (ex.: `sde.models`, `intel.models`, `map.styles`).
   Atenção: `intel/parser.py` importa `intel/classifier.py` **dentro da função**
   (classifier importa `parser.ARROW_WORD`) — não "arrumar" isto para o topo.
3. **Testes stdlib `unittest`** (rodam com `python -m unittest` e sob `pytest`);
   imports absolutos (`from tests.factories import ...`).
4. **Fixtures sintéticas** em `tests/factories.py` (SDE),
   `tests/chatlog_factories.py` (chatlogs UTF-16 LE com BOM); `test_intel_*`
   insere sistemas direto no banco (`insert_systems` do arquivo de teste).
5. **Uma transação por linha processada** (evento + observações + menções +
   offset): falha no meio ⇒ linha relida; nunca duplica nem perde.
6. **Dedup** = `canal|autor|horário EVE|texto normalizado`. Sete contas, um
   evento, sete observações; menções só no evento novo.
7. **Normalização** só nivela representação: minúsculas, espaços colapsados,
   setas canônicas (`->` com espaços). Números, `?` e a direção ficam intactos.
8. **Token de sistema** = forma `X-Y` (1-9 alnum de cada lado) **ou** palavra
   do `vocabulary.yaml`. Sem dash e sem vocabulário, `f4`/`vinteum` não resolvem
   (é o comportamento esperado: complete o vocabulário).
9. **Ambigo ≠ não resolvido**: ambíguo (2+ candidatos) mantém evidência e
   menciona `ambiguous=1` sem `system_id` (som suprimido); não resolvido
   (0 candidatos) não cria evento — só entra em `stats.unresolved_tokens`.
10. **Som (2C)**: um por evento — `choose_sound` pega o elegível mais próximo;
    elegíveis são avistamento/direção, com rota, na faixa inclusiva, não
    expirados; o som toca **depois** do commit e falha de áudio **nunca**
    interrompe o pipeline (perder um som é aceitável; repetir não);
    `policy=None` no processador = comportamento da 2B, sem alertas.
11. **Relógio nos testes**: fixtures datadas ≠ wall-clock. Sempre injetar
    `now=lambda: <datetime>` no `IntelProcessor`/`plan_alerts`/`system_states`
    (a expiração é calculada contra o relógio real por padrão).
12. **Feed (2D)**: a regra vive em `ui/feed_model.py` (Qt-free); o widget só
    desenha. O cursor de pulso (`_last_seen_event`) começa em 0 e sobe com o
    que aparecer **depois** da abertura da janela — evento já no banco nunca
    pulsa nem soa de novo (reconstrução silenciosa da tela).
13. Código em português (nomes, docstrings, mensagens) com acentuação normal;
    arquivos `.py` salvos em UTF-8.
14. **Feed R2Z2 (3A)**: cursor = última sequência **processada**; primeira
    execução nasce na ponta (não varre histórico); `last_success`/`last_attempt`
    são NOT NULL no schema (o repositório preenche com o instante atual quando
    não informados); escopo = sistemas do SDE local (fora = descartado, mas o
    cursor avança); falha de rede **nunca** avança o cursor.
15. Cada fase termina com: suíte completa verde, `compileall`, smoke de CLI,
    README atualizado, e um recap honesto do que **não** foi verificado.

## 6. Próxima fase: 5 — piloto no Windows (roteiro)

Tudo até a 4.4 foi verificado **só neste Linux** (testes offscreen, renders,
cópia do banco real). O piloto é a primeira execução na máquina do usuário:
Windows 11, sete clientes EVE, painel no segundo monitor.

### 6.1 Objetivo e aceite (especificação, seção 5 e "Piloto — segundo monitor")

- **Desempenho:** CPU, RAM e tempo de quadro dos clientes com o painel
  **fechado**, **em repouso** e **durante rajadas** de intel.
- **Latência:** do append da linha completa no chatlog até a exibição.
  Meta: **≥ 95 % dos reports visíveis em ≤ 2 s** com sete clientes. No Linux,
  com o banco real, foram 0,25–1,04 s (`live_e2e.py`, 3 linhas).
- **Calibração:** vocabulário dos canais reais (abreviações e gírias) e idade
  de expiração (`expiry_minutes`, hoje 30).
- **Práticas pendentes da especificação:** RSS DOTLAN, recuperação do R2Z2
  (zKill ao vivo nunca exercitado) e conferir uma kill contra a página de
  origem (aceite 2B).

### 6.2 Preparação (feita com o usuário em 2026-12-04)

**Atual:** um zip só, `EVE-Intel-pacote-completo.zip` = pasta `EVE-Intel/`
com `intel/` (projeto, mesmas exclusões abaixo), `dados/` (`intel.db` +
`prefs.json`, os mesmos do zip de dados) e `LEIA-ME.txt`. O `iniciar.pyw`
copia `dados/*` para `%APPDATA%\EVE-Intel` na abertura (`seed_data`: só o
que não existe lá; pula o banco se houver `intel.db-*` sobrando; cópia via
arquivo `.copiando` + `os.replace`). Teste: `tests/test_launcher_seed.py`.
Passos do usuário: Python 3.12 com "Add to PATH" → extrair → duplo clique em
`intel\iniciar.pyw`. Instalar o Python continua manual (pendente: instalador
`.cmd` ou exe via PyInstaller no CI windows-latest).

Histórico — antes foram entregues dois zips (gerados no scratchpad da sessão,
**não** guardados no projeto — refazer se preciso):

- `eve-intel-projeto.zip` = pasta `intel/` sem `.venv`, caches, `.github` e
  logs. Recriar:
  `cd .. && zip -qr eve-intel-projeto.zip intel -x 'intel/.venv/*' 'intel/.ruff_cache/*' '*/__pycache__/*' 'intel/.github/*' 'intel/*.log'`
- `eve-intel-dados.zip` = `intel.db` (cópia consistente via `sqlite3.backup`,
  com `journal_mode=DELETE`; SDE 3772124 + home P-UCRP + distâncias + 50
  itens DOTLAN) e `prefs.json` (sem as chaves `overlay_*`, que entram com o
  default).

Passos do usuário: Python 3.12 do python.org com "Add to PATH" → extrair o
projeto → extrair os dados em `%APPDATA%\EVE-Intel` **antes** da 1ª abertura
→ EVE com **Log Chat to File** ligado e em janela/janela sem bordas → duplo
clique em `iniciar.pyw` (ver "Inicializador do Windows" na seção 2).

### 6.3 Roteiro (marcar o que o usuário confirmar)

**Instalação e abertura**
- [ ] `iniciar.pyw`: janelinha de progresso aparece; ao fim a janela abre
      sem console piscando. Se falhar: `instalacao.log` / `erro_ao_abrir.log`.
- [ ] Dados copiados sozinhos: `%APPDATA%\EVE-Intel` tem `intel.db` e
      `prefs.json` após a 1ª abertura; o app abre já com home P-UCRP e o
      mapa preenchido (sem pedir importação do SDE).
- [ ] Tema escuro aplicado no Windows (Fusion + QSS); caixas de seleção com ✓.
- [ ] Mapa com o SDE real: orientação/escala de `position2D` parecem certas
      (P-UCRP ao lado de 3-QYVE/V-LDEJ, como nos renders).

**Leitura ao vivo**
- [ ] Barra de status: "ao vivo: seguindo N arquivo(s) com escrita recente",
      N ≈ número de canais × clientes abertos. Se aparecer "pasta não
      encontrada" (Documentos no OneDrive), escolher a pasta em Canais.
- [ ] **Primeira abertura não relê histórico** (correção de fuso da 4.2:
      sessões do dia não podem tocar som nem acender a faixa ao abrir).
- [ ] Cliente que loga **depois** da janela é seguido (mtime da pasta no NTFS
      ou varredura de 60 s — anotar quanto demorou).
- [ ] Leitura com o cliente segurando o arquivo aberto (lock do Windows): sem
      "ao vivo: erro" na barra.
- [ ] Canais: "Escanear canais" lista os canais reais; marcar só os de intel.

**Faixa de radar** (Configurar → Mapa → "Testar faixa", com o EVE em foco)
- [ ] Aparece **por cima** do jogo.
- [ ] O jogo **não perde o foco** (teclado continua no EVE).
- [ ] Cliques **atravessam** a faixa.
- [ ] Monitor e posição certos (2 monitores: escolher em "Monitor").
- [ ] Alerta real: som uma vez + faixa; some após 12 s.

**Medições**
- [ ] Latência: a barra mostra "latência p95 … · …% ≤ 2 s (n=…)"; ao fim,
      trazer `logs\latencia.csv` (ver 6.5). Meta: ≥ 95 % ≤ 2 s.
- [ ] Gerenciador de Tarefas: CPU/RAM do `pythonw.exe` em repouso e em
      rajada; FPS dos clientes com o painel fechado × aberto.

**Calibração**
- [ ] Reports reais que não viraram evento: ver `logs\mensagens_sem_sistema.txt`
      e "Vocabulário: … não resolvido(s)" na barra → adicionar abreviações em
      Configurar → Vocabulário.
- [ ] `expiry_minutes`: depois de quanto tempo um report deixa de ser útil.
- [ ] Opcional: `--dotlan-check P-UCRP`, `--poll-killboard` e `--kills` pela
      CLI (`.venv\Scripts\python -m eve_intel ...` na pasta `intel`).

### 6.4 O que trazer de volta do piloto

Para cada item acima: ok / falhou + o que apareceu (texto da barra de status,
print, conteúdo de `instalacao.log`, `erro_ao_abrir.log` ou
`%APPDATA%\EVE-Intel\logs\*.log`). **Arquivos do piloto:**
`logs\latencia.csv` e `logs\mensagens_sem_sistema.txt`. Números: latências medidas, CPU/RAM,
FPS com e sem painel, N de arquivos seguidos, quantos clientes.

### 6.5 Instrumentação do piloto (`intel/pilot_log.py`) e lacunas restantes

Corrigidas antes do piloto (2026-12-04):

- **Latência medida pelo app.** A `LiveRound` traz um `EventTiming` por
  evento novo (`written_at` = mtime do chatlog na leitura; `read_at`); a
  janela, depois de atualizar o feed, chama `PilotLog.record_shown` →
  linha em `%APPDATA%\EVE-Intel\logs\latencia.csv`
  (`exibido_utc, arquivo, latencia_s, espera_leitura_s`) e resumo na barra:
  "latência p95 X s · Y% ≤ 2 s (n=N)" (p95 por posto mais próximo). Acima de
  2 s também vai para o log INFO. Limite: várias linhas na mesma rodada usam
  o mtime da última escrita → as anteriores saem subestimadas. Conferido com
  o banco real: app 0,14/0,90/0,96 s × medição externa 0,16/0,91/0,97 s; quase
  tudo é espera da rodada de 1 s (`espera_leitura_s`).
- **Vocabulário na barra de status.** `LiveRound.unresolved_tokens` (tokens
  X-Y/vocabulário sem sistema, acumulados desde a última configuração) vai
  para `source_statuses` → "Vocabulário: N token(s) não resolvido(s): …".
  Salvar a configuração remonta o processor e zera a lista.
- **Mensagens sem sistema.** Mensagens de chat dos canais escolhidos que não
  viraram evento (ex.: "pucrp +3", abreviação sem traço — nem chega a ser
  token) vão para `logs\mensagens_sem_sistema.txt` (hora UTC + linha). É a
  fonte principal para calibrar o vocabulário: o usuário traz esse arquivo.

Lacunas que continuam:

1. Faixa, `iniciar.pyw` (incl. cópia dos dados), watcher com lock de
   arquivo e mtime de pasta no NTFS: **nunca rodaram no Windows**.
1b. Instalar o Python ainda é manual ("Add to PATH"). Opções: `INSTALAR.cmd`
   de uso único (winget → instalador python.org 3.12.10 per-user `/quiet`,
   atalhos via PowerShell) ou exe PyInstaller no CI `windows-latest` (exige
   repositório no GitHub; exe sem assinatura → SmartScreen/antivírus).
2. DOTLAN só importa pela CLI (sem importação periódica na janela); kills
   não têm marcador no mapa (só no painel de detalhe).

### 6.6 Depois do piloto

Ajustar vocabulário/expiração com os dados; corrigir o que falhar no
Windows; então (fora do MVP inicial) marcador de kill no mapa, importação
DOTLAN periódica na janela e a camada ESI opcional (especificação, seção 2).

## 7. Armadilhas conhecidas

- `eve-gamelogs-notify-775.txt` na raiz é amostra do canal **notify** (sem
  ` > `): não é chat de jogador e não gera evento — confirma o formato
  `[ timestamp ] origem texto` e o encoding UTF-16 LE.
- O tailer emite o **bloco de cabeçalho inteiro como UMA `ChatLine`** (com
  `header` preenchido; separadores são descartados). Nos testes, filtre
  `line.header is None` para achar as mensagens; o header também conta como
  "ruído" no `stats.noise`.
- `group_concat(DISTINCT a, b)` não existe em SQLite — `DISTINCT` aceita um
  argumento só (usado em `list_events`).
- `SystemResolver` guarda o nome como está no SDE em `_display`: devolva o nome
  canônico (não o token em minúsculas) nas menções.
- `iter_log_files` ordena por **nome** (o nome já termina em timestamp);
  ordenar por mtime é instável.
- Horário EVE é **UTC ingênuo** (sem tzinfo): `parse_eve_timestamp` devolve
  naive, e quem compara com "agora" usa `logs.discover.eve_clock_now()` (UTC
  naive) — **nunca** `datetime.now()` local (bug da 4.2: no UTC-3 do usuário
  o histórico das últimas 3 h seria relido com som). Testes que montam
  cabeçalho "Session started" usam UTC.
- `logs/__init__.py`, `sde/__init__.py`, `map/__init__.py` e `intel/__init__.py`
  são preguiçosos: se um import circular aparecer, o suspeito é um import eager
  novo.
- `--process-logs --dry-run` analisa com o banco real (registra arquivos
  descobertos) mas **não grava eventos nem avança offsets** — rode sem medo;
  a rodada real depois ainda vê as linhas.
- `plan_alerts`/`system_states` comparam horários "na hora do cliente" (EVE
  ingênua): `now` é reduzido a naive antes da comparação; ocorrência no futuro
  (relógio adiantado) conta como recente, nunca como expirada.
- Em `system_states`, clear com horário **igual** ao último avistamento encerra
  (`cleared >= last_sighting`) — empate favorece o clear.
- `QtSoundPlayer` precisa de `QApplication` viva (e toca por `beep()` quando
  `sound_file` é None); `eve_intel.audio` importa sem Qt (import preguiçoso
  dentro do método) — headless usa `NullSoundPlayer`.
- A CLI imprime `SOM:` **depois** da linha do evento: o callback do processador
  acumula em `pending_alerts` e o `handle` imprime na ordem — não "simplificar"
  isso para imprimir direto no callback (inverte a ordem da saída).
- `record_alert` devolve `None` quando a chave (evento, sistema) já existe: o
  som **não** deve tocar nesse caso (regra de nunca repetir).
- `eve_intel/ui/__init__.py` é preguiçoso de propósito: importar
  `eve_intel.ui.feed_model` sem PySide6 precisa funcionar (testes/CLI) — não
  voltar o import de `MainWindow` para o topo.
- `feed_model.systems` usa `group_concat` (ordem de leitura, separada por
  vírgula) e `_join_names` formata com ` | `; os **ids** são reordenados em
  Python (`_system_ids`) — `system_ids` é determinístico, `systems` segue a
  ordem da citação.
- O `QTimer` do feed (1 s) precisa de `stop()` no `closeEvent` (a conexão de
  leitura fecha logo depois).
- `MainWindow.pulse_system` devolve False quando o nó não está no recorte
  atual (proximidade/região) — pulso fora do recorte é silencioso de propósito.
- **O relógio deste box salta horas**: fixture de teste com horário fixo em
  regra de expiração virou bom-relógio (já quebrou `test_intel_cli`). Horários
  de linha em fixtures de CLI são gerados a partir de `datetime.now()`; o som
  não é afirmado por testes de CLI — só pelos de relógio injetado.
- `save_cursor` preenche `last_success`/`last_attempt` NOT NULL a partir de
  `_now()` quando omitidos; `record_package` passa `gap_detected` do estado de
  recuperação — a bandeira só baixa no fechamento limpo (ponta alcançada sem
  lacuna).
- O venv do projeto (`intel/.venv`) tem PySide6/httpx/pytest/ruff desde a 3A
  (bootstrap via get-pip.py: este box não tinha pip/ensurepip). O `python3` do
  sistema **não** tem essas dependências — rode o projeto com
  `.venv/bin/python`.- **DOTLAN não é presença**: nunca ligar itens do RSS a `system_states`,
  pulso ou som. O feed traz soberania/incursões de meses atrás.
- `CREATE TABLE IF NOT EXISTS` não adiciona colunas: coluna nova em tabela
  existente vai em `db/migrations.py` (guardada por `PRAGMA table_info`) **e**
  no `schema.sql`; não criar índice em coluna nova dentro do `schema.sql`
  (o `executescript` roda antes da migração e quebraria em banco antigo).
- Associação DOTLAN exige ID **e** nome iguais ao SDE; sem SDE tudo fica
  `nenhuma` (status "sem associação confiável") — reimportar depois do SDE
  promove. `--import-sde --force` apaga só os `dotlan_events` **associados**
  (`_DEPENDENT_FILTER` em `db/repositories/sde.py`); os sem associação ficam.
- O marcador `schema_meta.schema_version` ficou em '1' em bancos antigos (o
  `INSERT OR IGNORE` do schema.sql nunca o subia); conferido em 2026-12-04 que
  esses bancos só diferiam nas mudanças da 3B. Agora `apply_migrations` o mantém.
- Backup do banco do usuário antes da migração 3B:
  `~/.config/eve-intel/intel.db.bak-pre3b`.


## 05/12/2026 — CPU, pulso do mapa e log único por canal

- **Log único por canal** (decisão do dono): `ChatlogWatcher(one_per_channel=True)` no
  `LivePipeline`; troca de arquivo só com o atual `SWITCH_LAG_S` (15 s, checado por rodada) atrás do mais
  recente do mesmo canal. Arquivos fora de `prefs.channels` não ganham tailer. Ver nota na Documentação Final (tabela de casos).
- **Pulso do mapa**: a animação com `DeleteWhenStopped` quebrava no 2º pulso do mesmo
  sistema e travava o refresh do feed (pulsos repetidos a cada segundo). Agora reaproveita.
- **CPU**: radar com fundo em `QPixmap` e 15 fps; feed sem `beginResetModel` a cada 1 s;
  ponte pré-filtra `alerts` por data. Offscreen com intel a cada 2 s: 42% → 23% de um núcleo.
- `test_live::test_window_plays_once_and_lights_the_strip` era intermitente (corrida som × radar);
  agora espera o som.
