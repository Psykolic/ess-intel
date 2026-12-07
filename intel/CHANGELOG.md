# Changelog — EVE Intel

Formato inspirado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/). Datas em UTC.

## [Não lançado]

### Adicionado
- **Botões padrão em português e falha do mapa com nova tentativa (ESS-Intel
  9.0):** o diálogo Configurar… mostra "OK" e "Cancelar" (sem um tradutor
  carregado, o Qt usaria "Ok"/"Cancel"); se o cálculo da disposição falhar, o
  aviso "Calculando o mapa…" dá lugar a "Não foi possível calcular o mapa."
  com o motivo e o botão "Tentar de novo", que refaz o cálculo na thread de
  trabalho. Testes novos conferem o texto dos botões e uma falha simulada com
  recuperação pelo botão.
- **Formulários legíveis nos dois temas (pedido do dono, 05/12/2026):**
  `ui/config_dialog.py` deixou de ter cores fixas de texto (`#8a9bb0` nos
  rótulos de ajuda e `#e0a040` nos problemas): os rótulos usam as propriedades
  `hint`/`warning`, pintadas pela folha do tema (no avulso, `DARK_QSS`; no
  app conjunto, a folha do ESS-Intel), e a paleta ativa fornece o contraste.
  Novos ícones próprios em `ui/assets/`: `check-on-accent.svg` (marca escura
  sobre a caixa de seleção preenchida), `arrow-up.svg` e `arrow-down.svg`
  (setas de spinbox/combo, que o Qt deixa de desenhar quando há folha de
  estilo). Os três arquivos entram no pacote de prévia
  (`app/tools/build_preview.py`) e no teste de empacotamento. Mapa,
  cronômetro e cores de destaque não mudam.
- **Baixar os dados do mapa pela aba Intel (primeira execução):** no lugar do
  texto com comandos de terminal, o placeholder agora tem uma explicação curta,
  o campo "Sistema home" (preenchido pelas preferências) e o botão "Baixar dados
  do mapa (~100 MB)" (`ui/sde_setup.py`). O download vem de
  `eve-online-static-data-latest-yaml.zip`, segue o redirecionamento (o nome
  final, com o build, é o nome do cache), grava num temporário e só o renomeia
  depois de conferir o zip; download interrompido ou corrompido não vira cache
  válido. Download, parse e gravação rodam fora da thread da interface, numa
  conexão SQLite própria (`ui/sde_import_worker.py`), com progresso em MB,
  fase "importando" e espera por lock do pipeline ao vivo. Ao terminar, o home
  digitado é validado (nome inexistente mostra só o campo para corrigir, sem
  baixar de novo), as preferências são salvas, as distâncias recalculadas, o
  mapa montado e o rodapé atualizado sem reiniciar; o intel ao vivo também
  passa a interpretar com o SDE novo. Falhas mostram mensagem clara e o botão
  "Tentar de novo"; com SDE já importado e home desconhecido, só o campo de
  home aparece. Testes offline em `tests/test_sde_download.py` e
  `tests/test_sde_ui.py`.
- **Rota destacada do mapa em caixas (tarefa 4/4):** novo
  `eve_intel/map/route.py` (Qt-free) calcula o menor caminho até o home com BFS
  sobre as arestas do layout, com empate determinístico pelo menor `system_id`
  e sem rota quando o alvo está fora do recorte ou desconectado. A cena desenha
  os trechos a 2,6 px de tela (cosméticos), brancos para o sistema selecionado e
  laranja para o último avistamento, acima dos stargates e abaixo das caixas.
  A seleção tem prioridade e desfazer a seleção volta ao avistamento. A rota
  laranja some quando o avistamento passa de `expiry_minutes` (relógio EVE,
  injetável nos testes) ou recebe um `clear`, é substituída por um avistamento
  mais novo e sobrevive a rebuild e a avistamento que chegue antes do layout.
- **Disposição do mapa em caixas, estilo Dotlan (tarefa 1/4, sem Qt):** novo
  `eve_intel/map/boxlayout.py` com `box_layout` (system_id → centro `(x, y)` em
  unidades de cena) e as constantes `BOX_W=92`, `BOX_H=48`, `GAP_W=12`,
  `GAP_H=12`. Parte da posição real do SDE com o norte para cima e afasta as
  caixas sobrepostas por relaxamento de pares, ampliando e repetindo se preciso;
  o resultado nunca tem caixas sobrepostas, é determinístico, independe da ordem
  de `nodes`/`edges` e fica em cache de memória. `ui/map_layout_loader.py` passou
  a aquecer também esse cache na thread de trabalho. O desenho hexagonal foi
  substituído pelas caixas na tarefa 2.
- **Céu estrelado no mapa (etapa 3/3):** o fundo do mapa agora é um céu
  estrelado gerado em código (semente fixa, sem imagem externa) com uma grade
  hexagonal fraca alinhada às células, no lugar da grade quadrada. O mapa
  continua escuro nos dois temas.
- **Disposição do mapa em grade hexagonal (etapa 1/3, sem Qt):** novo
  `eve_intel/map/hexgrid.py` com `hex_distance`, `hex_center` e `hex_layout`
  (system_id → célula axial, home em `(0, 0)`, uma célula por sistema). A
  colocação é em largura a partir do home, orientada pelo SDE, seguida de
  recozimento simulado curto; o resultado é determinístico, independente da
  ordem de `nodes`/`edges`, e fica em cache de memória. Na região real da
  fixture (`tests/fixtures/hex_region.json`, 68 sistemas, 81 ligações): 78
  ligações em células vizinhas e no máximo 1 ligação não vizinha no recorte
  de 5 jumps.
- **Janela embutida no app conjunto (ESS-Intel F4b):** `MainWindow` ganhou
  `write_bridge_file=True` (repassado à `LivePipeline`), `embedded=False` (com
  `True`, nem a criação nem `apply_config` chamam `apply_theme` no
  `QApplication` e o mínimo de 1100×680 é removido para caber na aba) e o sinal
  `live_round`, emitido a cada rodada para o dono do intel no ESS-Intel. Os
  defaults preservam o comportamento do app avulso.
- **Ponte em memória para o app conjunto (ESS-Intel F4a):** `LiveRound` ganhou
  `bridge`, o último dict no schema de `build_bridge` montado pela rodada (regravado
  quando há alerta novo ou no heartbeat de 10 s, como antes; `None` antes da primeira
  montagem). `LivePipeline` ganhou `write_bridge_file: bool = True`; com `False` o dict
  continua sendo montado e entregue na rodada, mas o `ess-bridge.json` não é gravado.
  Falha ao gravar o arquivo não apaga o dict em memória. O modo avulso continua gravando
  o arquivo como hoje e `live.py` segue Qt-free.
- **Faixa de radar com seis posições** (pedido do dono, 05/12): topo/base × centro,
  esquerda e direita (`top`, `top-left`, `top-right`, `bottom`, `bottom-left`,
  `bottom-right`). Os valores antigos `top` e `bottom` continuam no centro, então
  `prefs.json` existente não muda de comportamento. O combo "Posição:" lista as seis
  opções e, em tela mais estreita que a faixa, ela encosta na borda esquerda.

### Corrigido
- **Canal de intel nunca trava (pedido do dono, 06/12/2026):** um nome e o
  prefixo do mesmo sistema (`AB-CDE AB-C`) resolviam para o mesmo
  `system_id` e geravam duas menções iguais; o
  `UNIQUE(event_id, system_id, class, occurrence_at)` estourava e o watcher
  relia a mesma linha para sempre. Agora o processador junta menções do mesmo
  sistema e classe antes de montar o evento (fica a primeira; quantidade e
  direção ausentes vêm da repetida), `record_event` usa `INSERT OR IGNORE` em
  `mentions` como defesa e o watcher não deixa nenhuma linha travar o canal:
  falha determinística é contada por (arquivo, byte inicial) e, na terceira
  rodada, só aquela linha é pulada — offset confirmado depois dela, as demais
  seguem — com WARNING sem texto de chat e contador `lines_skipped` no estado
  ao vivo (inclusive sem SDE) e no rodapé curto. O pulo é atômico: o offset é
  gravado antes de contar e avisar; se o banco travar nessa gravação, o tailer
  rebobina ao último offset confirmado, a contagem de falhas fica em 3 e a
  rodada seguinte tenta de novo — as linhas do lote não se perdem. Falha
  transitória (`OSError`;
  `OperationalError` de
  locked/busy/disk/I-O/readonly) continua sendo relida para sempre. Reprocessar
  um atraso não soa evento mais velho que a validade (relógio EVE). No Windows,
  a pasta de chatlogs também é achada em Documentos redirecionado/localizado
  (known folder via `SHGetKnownFolderPath`) e em `OneDrive\Documentos`.
- **Hora EVE em toda comparação com o horário do chat (pedido do dono,
  05/12/2026):** feed (`ui/feed_model.py`), validade/expiração (`intel/state.py`
  e `intel/alerts.py`), leitura do banco na janela (`ui/main_window.py`) e
  `--scan-logs` (`app.py`) deixaram de usar `datetime.now()` local e passaram a
  usar `logs.discover.eve_clock_now()` (UTC ingênuo). Em UTC-3 um evento de
  3 h 35 aparecia como "35 min" e alertas expirados ainda soavam. Testes com
  relógio injetado e fuso local simulado (`tests/test_eve_clock.py`).
- **Coluna "Idade" sem corte no feed:** largura fixa calculada para o maior
  texto ("23 h 59"), em vez de `ResizeToContents` que a encolhia para "35 ...".
- **Rodapé da aba Intel visível no app conjunto (pedido do dono, 05/12/2026):**
  o `QSizePolicy.Ignored` + `minimumWidth(0)` aplicado aos rótulos da barra de
  status sumia com eles; agora há uma linha curta (`live_status`) com o estado
  do ao vivo (ou o motivo: pasta não encontrada, sem SDE, erro), a pasta de
  chatlogs elidida — mostrada também quando não foi encontrada, com
  "0 arquivo(s)" — o número de arquivos seguidos e a hora EVE da última linha
  lida, com o texto completo no tooltip; a elipse acompanha a largura do
  rótulo. O pipeline registra no log (INFO, sem conteúdo de chat) a
  pasta/arquivos/canais quando a lista muda e um resumo a cada 5 min (linhas
  lidas, mensagens, sem sistema, outro canal, sem SDE), contando desde a
  primeira rodada. Testes offscreen em 800, 1200 e de volta a 800 px (largura
  real da janela), com pasta presente, ausente e caminho longo
  (`app/tests/test_intel_tab.py`); o rótulo encolhe sem sumir e o rodapé
  confere o HH:MM EVE exato de uma linha com horário fixo e a data/hora
  completa no tooltip.
- **Resumo de 5 min preservado ao trocar preferências no meio da janela:**
  `LivePipeline.configure()` e a recriação do processor deixaram de zerar o
  prazo e os contadores; o que o processor anterior contou é acumulado, então
  o resumo seguinte sai no prazo original e inclui as linhas lidas antes da
  troca (teste com relógio injetado em `tests/test_live.py`).
- **Testes de relógio fecham o banco antes da pasta temporária:** o
  `intel.db` era fechado só no `addCleanup`, depois de o `TemporaryDirectory`
  apagar a pasta — no Windows isso falha com `PermissionError [WinError 32]`.
  Agora `Database.close()` roda antes da limpeza, em `try/finally` mesmo se a
  preparação falhar (`tests/test_eve_clock.py` e `LiveWithoutSdeTest` em
  `tests/test_live.py`).
- **Texto da tela de download do SDE sem cortes:** os rótulos com quebra de
  linha da `ui/sde_setup.py` ficavam estreitos e decepados na vertical porque o
  layout os alinhava à força (alignment colapsando o heightForWidth). Agora
  vivem numa coluna central de 560 px que encolhe em janela estreita, com texto
  de progresso em uma linha; teste offscreen confere os estados sem SDE,
  baixando, erro e home inexistente em 1200x800 e 800x600.

### Alterado
- **Fundo do mapa com nebulosa e holograma tático:** o fundo liso deu lugar à
  opção "D" escolhida pelo dono (05/12): nebulosa colorida, 260 estrelas,
  grade de hexágonos ciano e vinheta, com os mesmos tons, alfas, tamanhos e
  sementes do protótipo aprovado. O desenho estático nasce uma vez por tamanho
  de viewport e `devicePixelRatio` num `QPixmap` em cache
  (`eve_intel/map/background.py`), então pan e zoom só copiam a imagem; os
  cinco anéis e as oito linhas radiais continuam centrados na posição de tela
  do home e seguem o arrasto com raio fixo em pixels. A viewport passou a
  repintar por inteiro (`FullViewportUpdate`) para o fundo não deixar rastro
  ao arrastar, e o `MapScene` não pinta mais o fundo. Sem layout/home não há
  anéis. Testes novos em `tests/test_map_background.py`.
- **Clique e hover por proximidade no mapa em caixas (tarefa 3/4):** clique
  esquerdo, hover e menu de contexto valem para a caixa sob o ponteiro ou, sem
  caixa, para o sistema cuja caixa esteja a até 40 px de tela do ponteiro
  (distância ao retângulo, independente do zoom); mais longe, nada. O arrasto
  (pan) não ativa: a ativação vem no release e só se o ponteiro andou menos que
  `QApplication.startDragDistance()`, com um único `system_activated` por
  clique. O hover destaca também o sistema próximo, some ao afastar ou sair do
  mapa e usa cursor de mão apontando quando há alvo. `BOX_JUMPS_FONT` subiu de
  11 para 13 e as duas linhas da caixa foram reposicionadas para caber sem
  elipse em `home · -0.9` e `16j · -1.0`.
- **Mapa em caixas estilo Dotlan (tarefa 2/4):** o desenho hexagonal deu lugar a
  caixas `BOX_W`×`BOX_H` (92×48) centradas em `box_layout`, com cantos
  arredondados, interior azul escuro e borda na cor da segurança (dourada no
  home, cinza sem rota). Dentro da caixa ficam o nome em negrito e, abaixo,
  `{N}j · {segurança}` (ou `home`), com elipse no nome longo. Seleção e hover
  usam borda branca/ciano; o pulso virou um anel que expande em volta da caixa
  e o fundo fica avermelhado durante o avistamento (movimento reduzido
  mantido). Stargates são linhas retas finas entre os centros, por baixo das
  caixas; o fundo é liso, sem céu estrelado nem grade hexagonal. Removidos
  `eve_intel/map/hexgrid.py` e `tests/test_map_hexgrid.py`; `map_layout_loader.py`
  passou a aquecer só o cache de `box_layout`.
- **Zoom do mapa calibrado:** os botões "Zoom +/−" e a roda do mouse passam a multiplicar o zoom atual pelo fator correto (1,25 por clique nos botões; `ZOOM_WHEEL_FACTOR` por notch de 120, proporcional em deltas fracionários), mantendo os limites e `self.zoom` igual à transformação aplicada.
- **Disposição do mapa fora da thread da interface:** `build_layout` + `hex_layout`
  agora rodam numa thread de trabalho (`ui/map_layout_loader.py`) e voltam para a
  interface por um coletor em QTimer; a janela não congela mais na abertura, na
  troca de modo, na troca de home nem ao aplicar a configuração. O mapa anterior
  continua na tela enquanto calcula (na primeira vez, “Calculando o mapa…”); cada
  pedido tem geração e resposta antiga é descartada; seleção, pulso e
  `fit_to_bounds` pedidos no meio do cálculo são aplicados ao mapa novo. A thread
  é daemon e não toca em Qt/sqlite: fechar a janela durante o cálculo não segura
  o processo. `MapScene.set_mode` continua síncrono para os testes e consumidores.
- **Enquadramento legível no mapa (etapa 3/3):** `fit_to_bounds` (inclusive no
  `resizeEvent` com `auto_fit`) nunca reduz abaixo de `styles.MIN_FIT_ZOOM =
  0.75`; quando o mapa não cabe, mantém esse piso e centraliza no home. A roda
  do mouse continua podendo afastar até `MIN_ZOOM`. O home passou a ter uma
  única estrela, dourada e um pouco maior, desenhada no próprio hexágono (o
  `HomeStarItem` sobreposto foi removido). As ligações tracejadas entre não
  vizinhos ganharam largura cosmética de 1,6 px e a cor da face acesa, seguindo
  por baixo das células.
- **Mapa em hexágonos (etapa 2/3):** cada sistema agora é desenhado no
  hexágono inteiro da grade; clique, hover e menu do botão direito valem em
  qualquer ponto dele (a forma do item é o próprio hexágono). Dentro ficam a
  estrela colorida pela segurança (e a estrela dourada no home), o nome em 15
  unidades de cena com contorno escuro e os jumps até o home. Stargate entre
  vizinhos acende a face comum; entre não vizinhos vira linha tracejada por
  baixo das células e dos nomes. O `sceneRect` cobre os hexágonos com uma folga
  de um raio. Removidos `SystemLabelItem`, `map/labels.py` e
  `tests/test_map_labels.py`.

### Interno
- **Testes nunca abrem o áudio real (ESS-Intel F4c revisão 2):** a fixture
  autouse `no_real_audio` troca `QtSoundPlayer` por `NullSoundPlayer` e um
  módulo falso de `PySide6.QtMultimedia` recusa `QSoundEffect`; o travamento
  intermitente do backend PipeWire/ALSA na suíte deixa de existir. Testes que
  contam sons continuam injetando o próprio player.

## [9.0.1] — 2026-12-07

### Corrigido
- **Sistema marcado com `*` volta a virar evento (bug em produção, 07/12/2026):**
  o canal de intel marca o sistema com asterisco (`OE-4HB* Nazgylka`,
  `30-D5G* 9+`, `A1RR-M*`) e o `find_tokens` só aceitava o token puro; a
  mensagem inteira era descartada como sem sistema. O parser agora remove
  marcadores/pontuação colados ao token (`*`, `**`, `!`, `.`, `,`, aspas e
  parênteses) só na hora de reconhecer o sistema, sem mexer no texto
  normalizado, no schema ou no formato do bridge. A classe da linha continua
  vindo do classificador (`OE-4HB* clr` → clear) e a quantidade `9+` continua
  virando `9`. Testes com linhas reais do canal e sem `*` (regressão do
  `JZV-F4 +3 neuts`).

## [1.0.0.0] — 2026-12-05

Primeira versão publicada. Testada pelo dono no Windows 11.

### Adicionado
- Painel local (PySide6 + SQLite) das fases 0 a 4.4: importação do SDE, grafo de stargates e
  distâncias ao home, mapa interativo com pulso de avistamento, leitura de chatlogs (encoding,
  sessão, truncamento, offsets), parser de intel, alerta sonoro por faixa de jumps (um som por
  evento), feed, faixa de radar sobre o jogo, kills do zKillboard e contexto do DOTLAN.
- **Ponte com o ESS EVE Timer:** `ess-bridge.json` (schema 1) no diretório de dados, com os
  alertas ativos, regravado a cada alerta novo e a cada 10 s (#3, #4).
- Contrato do agent-hub: `AGENTS.md` e `scripts/verify.sh` (#1).

### Alterado
- **Um único log por canal** (decisão do dono, 05/12): com vários personagens no mesmo canal, o
  modo ao vivo lê o arquivo de um só e troca para outro em até ~15 s quando ele para de ser
  escrito, sem perder relatos. Só os canais configurados são abertos (#5).
- Faixa de radar a 15 fps com o fundo em cache; feed sem recriar o modelo a cada segundo; ponte
  consulta só os alertas recentes. Menos CPU com intel chegando (#5).
- User-Agent do zKillboard e do DOTLAN passa a usar a versão do pacote.

### Corrigido
- Pulso do mapa: o segundo pulso no mesmo sistema quebrava a animação e travava o feed,
  repetindo os pulsos a cada segundo (#5).
- Teste de esquema `test_distances_table_shape` (#2) e corrida intermitente em `test_live` (#5).
