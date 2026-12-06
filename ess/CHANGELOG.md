# Changelog — ESS EVE Timer

Formato inspirado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/); versões em SemVer.
Datas em UTC.

## [Não lançado]

### Adicionado
- **Acabamentos do ESS-Intel 9.0 (pedido do dono, 06/12/2026):** a aba
  "Configuração" (que só mostrava "Em breve") deixou de aparecer no cabeçalho
  da janela principal; Dashboard e Intel continuam iguais. Na confirmação de
  desconexão das Contas ESI, os botões passam a "Sim"/"Não" (o Qt sem tradutor
  usava Yes/No) e o padrão continua "Não". Testes novos conferem a ausência da
  aba e o texto dos botões.
- **Prévia: lançador recusa .zip e caminho longo (ESS-Intel):** abrir o
  `ESS-Intel.pyw` de dentro do `.zip` (pasta temporária do Explorer) ou de um
  caminho longo demais para instalar mostra uma caixa em português pedindo
  para extrair em uma pasta curta, como `C:\ESS-Intel`, e sai sem criar
  `.venv`; pasta normal, inclusive com espaço no caminho, continua instalando
  e abrindo. Testes usam `tmp_path` e nunca o disco real do usuário.
- **Formulários legíveis nos temas claro e escuro (pedido do dono,
  05/12/2026):** a paleta unificada ganhou `CONTROL_BORDER`, o contorno dos
  controles interativos (>=3.0:1 contra `BG`, `PANEL` e `BUTTON`), e
  `BORDER`/`BUTTON_BORDER` passaram a >=1.8:1 (separadores e caixas de grupo)
  e >=3.0:1 (borda de botão) nos dois temas; `TEXT`, `TITLE`, `MUTED` e
  `LABEL` seguem >=4.5:1, o texto desabilitado >=3.0:1 e o foco usa `SYNC`.
  A folha da aba Intel embutida desenha campo, combo e spinbox (setas
  próprias), checkbox/radio (caixa desmarcada, preenchimento e marca,
  inclusive desabilitados e com foco), listas, tabelas e abas com o novo
  contorno; Contas ESI (inclusive a confirmação de desconexão), escolha de
  personagem e Dashboard usam o mesmo papel nos campos, linhas clicáveis,
  tabelas e abas. Testes novos medem o
  contraste dos papéis nos dois temas e, por captura offscreen, a caixa
  desmarcada/marcada/desabilitada e as setas do spinbox. Mapa, cronômetro e
  cores de destaque aprovadas não mudam.
- **Botões de iniciar/pausar e reload no visual Ultra do cronômetro Qt
  (ESS-Intel 9.0):** o Ultra deixa de ser só tempo e ponto de confiança e
  ganha os mesmos botões dos outros visuais numa linha só: ▶/❚❚ (chama
  `toggle`, com tooltip e nome acessível de `_set_running_style`) e o reload
  ⟳ (`_reload_timer`, tooltip do payout), este só quando há personagem
  (`sync_info`), sem botão Dashboard. Os botões são compactos (24 px) e sem
  foco de teclado (F8/F9 continuam); a janela continua com
  `ULTRA_HEIGHT` (52 px) e a largura passa de 156 para 220 px, só o necessário
  para o tempo caber com décimos ("00:09.9"), o indicador e os dois botões nos
  dois temas. Trocar visual/tema em tempo de execução mantém o estado
  rodando/pausado. Ciclo, payout, Wallet, Tk e os visuais normal/compacto não
  mudam.
- **Tela de escolha de personagem ao iniciar (ESS-Intel 9.0):** sem `--char`
  e sem `--sem-personagem`, o app abre primeiro a tela de escolha (Qt, no
  lugar do `PickerFrame` do Tk) e só depois o cronômetro; o personagem
  escolhido passa a alimentar o cronômetro e o Dashboard (antes o início
  pegava sozinho o Gamelog mais recente e a Wallet podia ficar sem
  personagem). A lista vem de `scan_listeners()`, lida numa thread e devolvida
  pela agenda Qt (contador de geração descarta leituras antigas), com o nome e
  "Sessão ativa (há X)" quando há âncora ou "Sem sessão ativa no log"; botão de
  atualizar e as mensagens "lendo Gamelogs…" e "Nenhum Gamelog encontrado.".
  "Iniciar" só habilita com um personagem selecionado (duplo clique na linha
  também inicia) e "Continuar sem personagem" equivale a `--sem-personagem`,
  inclusive sem Gamelog. X/Esc na tela encerra o app e desliga o intel (o
  `IntelService` nasce na abertura, sem esperar a escolha); fechar para abrir
  o cronômetro não encerra nada (`quitOnLastWindowClosed` falso). `--char
  NOME` e `--sem-personagem` continuam pulando a tela (nome inválido em
  `--char` sai antes de o intel subir), e a janela some com
  `deleteLater` ao fechar (threads de leitura). O módulo novo entra na prévia
  pelo grafo de imports. Ciclo, payout, Wallet e o Tk não mudam.

### Corrigido
- **Prévia: lançador instala as dependências do login ESI (ESS-Intel):** o
  `.venv` criado por `app/launcher/ESS-Intel.pyw` passou a instalar também
  `PyJWT[crypto]>=2.8,<3` e `keyring>=25,<27`, as mesmas linhas de
  `ess/requirements-esi.txt`; conectar personagem em Contas ESI não pede mais
  "Instale as dependências: pip install -r requirements-esi.txt". O marcador
  do `.venv` já hasheia a lista inteira, então uma prévia existente se refaz
  sozinha. Teste novo exige cada linha de `ess/requirements-esi.txt` no
  `REQUIREMENTS` do lançador (e a comparação com `intel/pyproject.toml`
  continua valendo para o resto). `esi_auth.py` não muda.

### Interno
- **Prévia com o intel dentro (ESS-Intel F4d):** o `app/launcher/ESS-Intel.pyw`
  instala, além de `PySide6>=6.7`, as dependências de runtime do intel
  (`watchdog>=4.0`, `httpx>=0.27`, `PyYAML>=6.0` — a lista é comparada com
  `intel/pyproject.toml` por teste) e o marcador do `.venv` passa a usar o hash
  da lista inteira, então uma prévia criada antes é atualizada. O
  `app/tools/build_preview.py` leva por lista de inclusão os dados lidos em
  runtime por caminho relativo ao módulo (`intel/eve_intel/db/schema.sql` e
  `intel/eve_intel/ui/assets/check.svg`); um teste novo monta o zip, extrai num
  diretório temporário e, em subprocesso isolado (offscreen, sem repositório no
  `sys.path`, sem rede nem áudio real), importa o app, cria o `IntelService`
  com o banco inicializado pelo schema do pacote e encerra o pipeline.
- **F4c revisão 2 — áudio nunca nos testes e setas dos spinboxes (ESS-Intel):** as suítes do app e do intel nunca constroem o `QtSoundPlayer` real (fixture autouse troca por `NullSoundPlayer`; testes que contam sons continuam injetando o seu) e o `PySide6.QtMultimedia` é substituído por um módulo falso que registra/recusa `QSoundEffect` — o backend PipeWire/ALSA não abre mais o dispositivo de áudio nem trava o processo; teste-guarda dispara um alerta ao vivo e falha se algum teste do app chegar ao player real. Na folha de estilo da janela do intel embutida, o `QAbstractSpinBox` saiu da regra de `QLineEdit`: com ela o Qt desenhava as setas ("de 0 jumps até 5 jumps") como um traço quase invisível; sem ela a paleta colore o campo e as setas nativas voltam, nos dois temas (o fundo escuro se mantém no tema escuro). Teste novo mede por grab as setas de cima/baixo do spinbox e a seta do combo "Modo" no claro e no escuro.
- **Tema escuro da aba Intel embutida (ESS-Intel F4c revisão):** com folha de estilo na janela do intel embutida, o Qt deixa de propagar a paleta dela aos filhos (cada um volta à paleta clara do `QApplication`); a folha do ESS agora pinta fundo e texto de base de **todos** os widgets da janela, inclusive o viewport e o conteúdo das scroll areas (painel de detalhe), o feed, o splitter, o combo "Modo", a barra de status, as abas, listas, campos e o diálogo Configurar… (que só nasce depois da embutida). No escuro nenhum contêiner fica com fundo claro e o texto mantém contraste; no claro continua claro. O avulso e o `QApplication` seguem intocados. Teste novo renderiza (grab) a aba a 1240×860 nos dois temas e na troca claro→escuro→claro com a janela aberta, medindo o fundo e o contraste do texto na imagem.
- **Aba Intel na janela principal do app conjunto (ESS-Intel F4c):** a aba Intel deixou de ficar desabilitada e mostra a **própria** `MainWindow` do intel do `IntelService` embutida no `QStackedWidget` (mapa, detalhe, feed, barra de status e Configurar…), sem segunda instância nem segundo pipeline; o shell passa o serviço no `__main__.py`. Dashboard e Intel trocam com o estilo de aba ativa acompanhando a seleção; sem intel (`running` falso), a aba continua habilitada e mostra o `reason` do serviço com a solução (fechar o EVE Intel avulso/outro ESS-Intel e reabrir o ESS-Intel). A janela do intel pertence ao serviço: troca de tema (`MainWindow._build` reconstrói tudo), fechar/esconder a principal e o `shutdown` soltam a janela da árvore antes de recriar/apagar, preservando instância, pipeline e seleção em qualquer ordem de fechamento (sem QThread rodando destruída nem objeto Qt apagado). Esc continua escondendo a principal e F5 só relê o Dashboard quando ele é a aba visível. A janela embutida usa a paleta/folha do ESS só nela (o `QApplication` e o avulso não mudam), com a barra de status encolhível para caber em 800 px; mapa e faixa de radar seguem escuros. Chip "intel" do cabeçalho continua alimentado pela fonte em memória; a aba Configuração segue desabilitada. Ciclo, payout e Wallet não mudam.
- **Intel em memoria no app conjunto (ESS-Intel F4b):** novo `app/ess_intel/intel_service.py`, criado pelo shell na abertura do app, reproduz o bootstrap do EVE Intel (logging, prefs, schema) e sobe a `MainWindow` do intel com `live=True` escondida (`write_bridge_file=False`, modo embutido que nunca chama `apply_theme`), entregando cada `LiveRound` pelo sinal `live_round`. O serviço guarda o último `Bridge` e expõe uma fonte segura entre threads (`parse_bridge` do dict) ao cronômetro e aos chips do Dashboard; antes da primeira montagem, `("off", [], None)` e, com o pipeline parado, o horário envelhece e vira `"stale"`. Com a ponte fresca do avulso ou um `QLockFile` de outro ESS-Intel preso, o intel não sobe e a fonte lê o arquivo; falha de bootstrap só registra o motivo. Com o intel no app o beep do cronômetro fica mudo (`intel_beep` do motor, sem reescrever `intel_bridge_beep`), e o `quit_all` para o `LiveController` (esperando a thread), fecha a faixa e a conexão e solta a trava. Ciclo, payout e Wallet não mudam.
- **Intel em memoria no motor (ESS-Intel F4a):** `services.intel_bridge.parse_bridge(payload, now=None)` interpreta o dict da ponte com as mesmas regras do arquivo (schema 1, stale > 60 s, itens malformados ignorados, nunca levanta excecao); `read_bridge` passou a ser ler o arquivo + `parse_bridge`, com o mesmo comportamento. O motor do cronometro aceita `intel_source` (chamavel sem argumentos que devolve a tripla de `read_bridge`) injetado em `_init_engine_state`; sem injecao continua lendo o arquivo, a fonte roda na thread de trabalho de `_intel_poll` e excecao nela vira `("off", [], None)`. Ciclo, payout, Wallet e beep nao mudam. So stdlib.
- **Lançador da prévia em `.pyw` (regra do dono, 05/12/2026):** novo `app/launcher/ESS-Intel.pyw` (só stdlib; tkinter apenas nas janelas) cria o `.venv` ao lado dele com o Python que o executa, atualiza o pip e instala `PySide6>=6.7` com janelinha de progresso, marcador `.venv/ess-intel-instalado.txt` com o hash do requisito e `.venv` apagado se a criação falhar; depois reabre pelo pythonw do `.venv` e roda `ess_intel` com `ROOT/app` no `sys.path`. Falha de abertura vira `erro_ao_abrir.log` + caixa de erro, falha de instalação vira `instalacao.log` + caixa (nunca sai calado), e Python < 3.10/32-bit pede Python 3.10+ 64-bit. `--verificar` só descreve o que faria. `app/tools/build_preview.py` passou a gravar sempre `ESS-Intel-preview/ESS-Intel.pyw` na raiz do pacote e não aceita mais `--launcher` (nunca `.bat`/`.cmd`).
- **Atalho "+ Adicionar personagem" na Fleet do Dashboard Qt (ESS-Intel F3b 6):** depois do último botão de personagem no seletor dos Detalhes, um botão discreto (borda tracejada, texto `SYNC_TEXT`, não checável e fora do grupo de seleção) emite `add_member_requested`; a janela principal liga o sinal a Contas ESI (uma janela por vez, inclusive depois da troca de tema) e ele aparece também sem personagens nem stats. A Fleet continua formada só por personagens autorizados na ESI (nada de fleet por Gamelog); o ciclo, o Tk e a Wallet não mudam.
- **Heatmap de atividade de bounty no Dashboard Qt (ESS-Intel F3b 5):** logo abaixo da tabela e do gráfico, um quadro "Atividade de bounty" desenha uma linha por personagem e uma célula por bucket de tempo, com os mesmos níveis do `_HeatmapChart` do Tk (vazio = `TRACK`; 1..5 = `CONFIRMED` com opacidade crescente, lidos da paleta ativa ao pintar), ticks de início/meio/fim, legenda Menos/Mais e tooltip por célula; sem stats válidos mostra "Sem atividade no periodo.". O cálculo saiu do Tk para `evetimer.services.activity_heatmap.heatmap_grid` (só stdlib): janela por `since`/`now` ou pelas sessões, contagem de `bounty_timestamps` e `hour_kills` e níveis proporcionais ao maior bucket. O Tk não muda.
- **Janela principal Qt: opção "Fixar no topo" (ESS-Intel F3b 7):** botão checável no cabeçalho, antes de Contas ESI, liga/desliga `WindowStaysOnTopHint` na janela principal (preserva minimizado/maximizado e os demais flags) e guarda a escolha em `main_window_on_top` na config do ESS; desmarcado por padrão, sobrevive à troca de tema. O cronômetro e as regras do ciclo não mudam.
- **Acabamento visual dos Detalhes no Dashboard Qt (ESS-Intel F3b 4c):** os rótulos das linhas dividem a largura com o valor (3:2), então "= RECEBIDO LÍQUIDO · 54%" fica em uma linha a 1240 px e só quebra em janela estreita; a barra das abas Economia / Wallet ESI / Combate usa a paleta ativa (fundo `PANEL`, aba selecionada com fundo `BUTTON`, texto `TITLE` e borda inferior `CYCLE`) nos temas claro e escuro; o botão de personagem sem Gamelog fica na cor `HOSTILE` e traz o erro no tooltip.
- **Detalhes no Dashboard Qt (ESS-Intel F3b 4b):** abaixo da tabela e do gráfico, um quadro Detalhes com seletor Fleet/personagem e as abas Economia, Wallet ESI e Combate, pintando as seções de `evetimer.services.dashboard_details` (`fleet_details` / `member_details`) com os papéis de cor da paleta ativa. Trocar de tema reconstrói o quadro com a seleção de volta em Fleet; valores longos quebram linha e a página continua cabendo em 800 px. O modelo e o dashboard Tk não mudam.
- **Detalhes do dashboard sem toolkit (ESS-Intel F3b 4a):** as abas Economia / Wallet ESI / Combate saem do `show_dashboard_dialog` como dados prontos em `evetimer.services.dashboard_details` (`fleet_details` e `member_details`), sem Tkinter nem `evetimer.ui`. Cada seção traz a aba, o título, o subtítulo, as linhas e a grade de métricas com papéis de cor (`text`, `live`, `sync`...) em vez de cores. A ordem e os textos são os do Tk; o dano por personagem, antes um gráfico de barras, vira linhas. A cascata de Economia continua vindo só do Gamelog: a Wallet ESI aparece apenas nas seções da Wallet. A tela Qt é a tarefa 4b.
- **Motor do ciclo sem toolkit (ESS-Intel F1):** `TimerSyncMixin` não importa mais `tkinter` nem `TEMA`. A interface é chamada pelo protocolo `evetimer.services.cycle_host.CycleHost` (`after`/`after_cancel`, `_status(texto, papel)`, `_set_running_style`, `_show_confidence`, `_show_error`, `_host_alive`, `_host_errors`); cores viram papéis (`fg_sync`, `accent_alert`...) que cada interface traduz. A janela Tk implementa o protocolo e o comportamento não muda. Teste novo garante que `core/`, `services/` e `config/` não importam toolkit nem `evetimer.ui`; `FakeHost` para testes.
- **Cronômetro sem toolkit (ESS-Intel F1b):** estado inicial, partida/parada, agenda do tique, gravação periódica do estado, linha de intel, calibração do relógio e Δ log×PC saíram do `TimerFrame` para `evetimer.services.timer_engine.TimerEngineMixin`, que a janela Tk e a futura janela Qt herdam. Papéis de cor do cronômetro e do status inicial (`timer_role`, `initial_status_role`) passam a ter fonte única. Comportamento da janela Tk inalterado; testes novos rodam o cronômetro inteiro sobre o `FakeHost`.
- **Cronômetro em Qt (ESS-Intel F2):** nova janela `app/ess_intel/timer_window.py` (PySide6), host do mesmo motor, com o design aprovado (modos normal 280 px, compacto 216 px e ultra 156×52; linha de intel que aparece só com alerta; selo de confiança; menu e atalhos F4/F8/F9/Esc). Fontes Inter, Space Grotesk e JetBrains Mono (OFL) empacotadas em `app/ess_intel/assets/fonts`. `wallet_phase_suffix` passa a viver em `timer_engine` (o Tk importa de lá). A janela Tk continua sendo a do pacote 8.x até o corte.
- **Temas claro e escuro no app Qt (decisão do dono, 05/12/2026):** o **claro é o padrão** da 9.0; o escuro é o do design aprovado. Escolha no menu (botão direito › Tema), troca na hora e fica salva na mesma chave `theme` da config do ESS. Cores de texto e selos passam 4.5:1 nos dois temas (teste).
- **Dashboard em Qt (ESS-Intel F3):** janela principal com abas (Dashboard; Intel e Configuração chegam depois) aberta pelo F4/botão do cronômetro. Cartões Recebido líquido, ISK por hora, ESS acumulado e Payout confirmado (ESI), tabela por personagem com linha da Fleet, barras de ISK líquido por 20 min, períodos 1h/6h/24h/Sessão/3d (salvos), F5 atualiza, pílulas de estado (Gamelog, Wallet ESI, intel). Os números saem de `evetimer.services.dashboard_model` (coleta + resumo, sem toolkit), que usa os mesmos helpers do dashboard Tk; `dashboard_text` mudou para `services/` (o `ui/` reexporta) e `_net`, `_wallet_window_since` e `_compact_number` passam a viver no serviço. Sem personagens autorizados na ESI o dashboard explica como autorizar.
- **Dashboard Qt: botões Copiar relatório e Exportar CSV (mesmo comportamento do dashboard Tk).**
- **Contas ESI em Qt (ESS-Intel F3b):** botão Contas ESI na janela principal: conectar personagem (EVE SSO no navegador), consultar Wallet (somente leitura, até 3 páginas) e desconectar, com o mesmo comportamento da tela Tk; conectar ou desconectar relê o dashboard.
- **Janela principal cabe no tamanho mínimo (800×560):** no Dashboard, períodos e ações (Copiar relatório, Exportar CSV, Atualizar) ficam numa 2ª linha abaixo do título — períodos à esquerda, ações à direita; as pílulas de estado do cabeçalho somem abaixo de 1100 px de largura e voltam com o estado mais recente. Teste novo: nenhum widget visível passa da borda direita a 800 px.
- **Dashboard Qt: Copiar relatório rotula o período da leitura exibida** (antes usava o período recém-clicado, mesmo com a leitura nova ainda pendente — rótulo e números podiam divergir).
- **Dashboard Qt: estado vazio aponta o botão Contas ESI do app novo** (antes mandava autorizar no ESS 8.3).

## [8.3.0] — 2026-12-05

### Adicionado
- **Leitor da ponte de alertas do EVE Intel:** `evetimer/services/intel_bridge.py` lê o `ess-bridge.json` (schema 1) gerado pelo EVE Intel, com `event_id` inteiro e alertas malformados ignorados. Estados `ok`/`stale`/`off`, caminho configurável e sem UI ou rede por enquanto.
- **Aviso do EVE Intel na janela do timer e no dashboard:** linha discreta abaixo da pílula de status mostra o alerta mais próximo (`Intel: hostil a N jumps - SISTEMA (ha M min)`, ou `no home` para 0 jumps) e `Intel: sem sinal` quando a ponte está stale; sem sinal (`off`) nada aparece. Leitura a cada 3 s fora da thread do Tk, com beep opcional por `intel_bridge_beep` (padrão `False`), uma vez por leitura com `event_id` novo, e primeira leitura silenciosa. A linha só é empacotada quando há texto: a janela cresce apenas a altura necessária e volta ao tamanho original quando o aviso some; no modo ultra nada muda. Não altera ciclo, payout, timer nem Wallet.

### Removido
- **Notificação por Telegram:** o ESS não envia mais mensagens por Telegram. Saíram `notify_telegram` de `alerts.py`, o item "Configurar Telegram" do menu e o teste correspondente; as chaves antigas `telegram_token`/`telegram_chat_id` na configuração passam a ser ignoradas (o arquivo não é reescrito). Beep e o restante dos alertas continuam.

### Corrigido
- **Arrastar a janela não levanta mais `AttributeError` (#90):** o `move` de `_bind_drag` ignora o movimento quando o arrasto não começou naquele widget (o `<B1-Motion>` chegava sem o `<Button-1>`, e `_dx`/`_dy` ainda não existiam). Só afetava o `app.log`; o arrasto normal não muda.

### Alterado
- **Abertura do ciclo (05/12):** o ESS só retoma o ciclo salvo se o app foi fechado nos últimos 20 min. Fechado há mais tempo mas com bounties recentes no Gamelog, o timer é estimado pela primeira kill da sessão (ou pela primeira kill depois do último payout conhecido); sem retomada nem ratting, abre parado esperando a primeira kill. A estimativa aparece como `ciclo estimado pelo gamelog` e o indicador de confiança a trata como menos confiável (`ESTIMADO`). `resume_cycle=false` continua desligando os dois.
- **Rótulos de dashboard: "Crédito líquido ESI" e "ISK TOTAL" passam a "Payout confirmado (ESI)"**: rename de rótulos de UI só de texto, sem alterar cálculos nem layout. Cartão `esi_credit_card` agora exibe "Payout confirmado (ESI)"; detalhes de membro e fleet atualizados; tooltip padronizado. `format_wallet_report` atualizado.
- **Dashboard enxuto 2/4 (#85):** a tela principal passa a ter 4 cartões (Recebido líquido, ISK por hora, ESS acumulado, Payout confirmado (ESI)) e uma linha de status única. Nada foi removido: bruto, desconto, eventos, ISK/min, maior pico e saque foram para os tooltips; dano e cobertura ESI seguem nos detalhes. O cartão Payout confirmado (ESI) lê só a Wallet, nunca o Gamelog. Textos em `evetimer/ui/dashboard_text.py` (funções puras, testadas).
- **Dashboard enxuto 3/4 (#85):** o gráfico "ISK por personagem" e o de dano saem da tela principal e entram numa tabela única por personagem (Personagem, Líquido, ISK/h, Eventos, Payout ESI) com linha Fleet, ao lado do gráfico de evolução (empilha em janela estreita). Sem ESI mostra "—" (tooltip "Sem dados ESI"). O gráfico de dano por personagem continua na aba Combate dos detalhes da Fleet. Cálculos inalterados.
- **Dashboard enxuto 4/4 (#85):** o painel Detalhes começa recolhido e abre pelo botão "Detalhes ▸" do rodapé, com 3 abas: Economia, Wallet ESI (nova) e Combate (que passa a reunir NPCs, alertas, eventos, payouts e dados dos logs). A Economia vira uma cascata simples (bruto → ESS → payout → desconto → recebido líquido, mais saque e ISK/h) e a lista "Por personagem" traz valor, ISK/h, % e ciclos; as seções repetidas (divisão, desempenho, produção, ranking) saem. Log não encontrado vira aviso clicável na linha de status, que abre a aba Combate.

## [8.2.6] — 2026-11-22

### Alterado
- **Rótulos do dashboard mais claros (#85, feedback dos testers da 8.2.5):** o cartão `WALLET ESI · LÍQUIDO` passa a `ISK TOTAL` (subtítulo "já pago na Wallet (ESI) · líquido": o que o ESI já registrou na carteira, não somado ao Gamelog); `ISK/HORA`, `ISK / MIN`, `PICO POR MIN`, `DESCONTO 10%` e `DANO` viram `ISK POR HORA`, `ISK POR MINUTO` (mesma média, por minuto de log), `MAIOR PICO` (minuto ou hora, conforme a janela), `DESCONTO NO PAYOUT` e `DANO CAUSADO`, com subtítulos explicando o cálculo. `PERSONAGENS ESI` agora diz "payouts de bounty na Wallet" e `COBERTURA ESI` "com Wallet · N parcial · N indisponível". `Janela:` vira `Período:`. Títulos de seção em pares (individual × fleet; Wallet por personagem × total da fleet). Só texto: nenhum cálculo mudou.
- **Botão Reload agora é um ícone `🔄` (#85, sugestão dos testers da 8.2.5):** o texto `Reload` sai do botão nos três visuais (ultra, padrão e compacto) e ganha tooltip: "clique assim que o aviso de payout aparecer no jogo… o primeiro ciclo pode ter 2 a 3 min de diferença; o ESI não serve para isso, pois atrasa". Comportamento do botão inalterado.
- `TESTE.md` e `README.md`: orientam o `Reload` logo após o aviso de payout e explicam que o primeiro ciclo pode ter 2 a 3 min de diferença (a âncora é a primeira kill lida no Gamelog; o ESI atrasa de minutos a mais de 1 h e não sincroniza o relógio).

## [8.2.5] — 2026-11-22

### Alterado
- `README.md`: as seções **CI** e **Agente autônomo** e o bloco de comandos de teste saíram do README, para o pacote dos testers não carregar texto de desenvolvimento. O conteúdo foi para `docs/AGENTE.md` (interno, fora do ZIP), com o caminho de `events.jsonl` corrigido para `~/ess-agent/events.jsonl`.
- **Aviso persistente de fase deslocada (#82):** quando a Wallet confirma o valor de um payout mas a fase do cronômetro diverge acima de 15 s, o aviso deixa de sumir sob outras mensagens: a barra de status mantém a marca `· ⚠ fase deslocada ±Ns` e o tooltip do cronômetro (inclusive no modo ultra) explica o desvio. Some no `Reload`, ao parar, quando a Wallet aplica nova âncora ou quando a fase volta à tolerância. O texto não diz mais "Reload reancora" e passa a orientar a usar o `Reload` logo após o próximo payout. O cronômetro **não** é movido (a Wallet publica com mais de 1 h de atraso; decisão da #81).

### Corrigido
- `TESTE.md`: o título deixa de citar a versão (no ZIP 8.2.4 ainda dizia "8.2.3"). A versão do pacote está no nome do arquivo e no `MANIFEST.txt`.

## [8.2.4] — 2026-11-22

### Alterado
- Documentação alinhada à 8.2.3 (README, TESTE e ARCHITECTURE): saque do ESS fixo em 70%, 218 testes (9 de GUI exigem `ESS_GUI=1`), layout do modo ultra com `Reload` e F6/F12 como descontinuados.
- **Pacote dos testers enxuto:** o ZIP não leva mais `tests/` nem os docs internos (`ARCHITECTURE`, `AGENTE`, `PLANO-LINUX`); do `docs/` fica só o `ESI.md`, que o README referencia. O pacote fica cerca de 38% menor (185 KB → 115 KB, 77 → 52 arquivos). A validação continua completa: o `MANIFEST.txt` é conferido e a suíte roda contra o código extraído do ZIP, com os testes do repositório copiados para a cópia extraída apenas durante a validação (`verify(..., tests_source=)`).
- `MANIFEST.txt` ganhou a linha `nota:` explicando que `tests/` e os docs internos ficam no repositório.

## [8.2.3] — 2026-11-20

### Corrigido
- **Dashboard**: na opção Sessão, usar o menor `session_start` válido dos stats como início da consulta/agregação Wallet, em vez de `None` que somava todo o Journal disponível.
- **Dashboard**: sem início de sessão válido, usar uma janela Wallet vazia em vez de apresentar todo o histórico como se fosse sessão.

### Alterado
- Nenhum.

## [8.2.2] — 2026-11-20

### Adicionado
- **Dashboard**: relatório detalhado da Wallet ESI no detalhamento de personagem, usando `format_wallet_report` com os dados já coletados, sem misturar valores observados às estimativas do Gamelog.

### Alterado
- Botão `ISK` substituído por `Reload`: clique durante sessão ativa registra `payout-received` e reinicia o timer em `20:00`, com fase `ACTIVE` e nova âncora no instante atual.
- Botão `15m` removido da interface, do menu e do atalho F12. A lógica interna de apoio a ciclos de 15 minutos não é alterada.
- Atalho F6 removido. A confirmação pela Wallet compara o crédito ESI com 54% dos bounties do intervalo no Gamelog, com tolerância de 2%; divergências não movem o timer. Reload permanece disponível como declaração manual.

### Corrigido
- O selo passa a exibir `WALLET` quando a fase é conferida ou ajustada pela Wallet, sem alterar o cronômetro.

## [8.2.1] — 2026-11-19

### Alterado
- **Taxa de saque do ESS**: fixada em 70%, sem campo editável (#57).

## [8.2.0] — 2026-11-18

### Adicionado

- **Configuração do Telegram na interface**: o menu do timer abre uma janela com token/chat, com botões Salvar e Testar.
- **Aviso de app sem dados no dashboard**: linha "Sem eventos há N min." quando o último registro passa de 20 minutos.

## [8.1.5] — 2026-11-18

- `alerts.py`: adicionada função `notify_telegram()` para envio opcional de mensagem por Telegram ao fechar ciclo.
- `services/analytics.py`: `dados_parados()` sinaliza quando o app está sem eventos.


## [8.1.4] — 2026-11-18

### Alterado
- **O ESS saiu do total do dashboard**: o total recebido passa a ser o **payout líquido (54%)**;
  o ESS acumulado (40%) e o saque do ESS ficam em cartões próprios, fora do total.
- ISK/h, ISK/min, pico por minuto, gráfico temporal, barras e ranking usam a mesma base líquida.
- Comparação com a Wallet virou **recebido projetado × pago** (razão esperada ~100%).
- Removida a linha "ESS fora da simulação" do detalhamento individual e da Fleet.
- 158 testes (152 headless + 6 de GUI) em Python 3.10/3.12/3.13.

## [8.1.2] — 2026-11-17

### Adicionado
- **Idade do dado da Wallet no painel da Fleet**: a consolidação mostra o carimbo mais antigo da
  frota e o próximo giro de cache — `Wallet: dados de 03:14 UTC (75 min atrás) · ESI atualiza
  ~04:44 UTC`. Usa `Last-Modified`/`Expires` que o ESI já envia, sem requisição extra.
- 157 testes (151 headless + 6 de GUI), verde em Python 3.10/3.12/3.13.

## [8.1.1] — 2026-11-16

### Adicionado
- **Idade do dado da Wallet no tooltip do selo de confiança** (`Last-Modified` e `Expires` do ESI):
  a resposta curta para “a Wallet parou?”.
- `CHANGELOG.md` (este arquivo).

### Corrigido
- `~/.evetimer/app.log`: cada linha passa a ter **um** prefixo de data/hora; no `.pyw` o prefixo
  aparecia também no fim da linha, porque o `print()` grava a mensagem e a quebra em chamadas
  separadas.

### Alterado
- Funções com o mesmo nome e semânticas diferentes foram separadas: `_round_isk` (arredonda) e
  `_exact_isk` (preserva a fração). A coleta do `test_migration` indexa por nome.
- `evetimer/platform/`: implementações viraram `_prepare_process_impl`, `_gamelog_dirs_impl` e
  `_apply_round_corners_impl`; os nomes públicos vivem só no `__init__`.
- Teste de arquitetura passa a exigir **nome único** para todo símbolo de topo (exceção explícita
  para o par `windows.py`/`linux.py`).
- 155 testes em Python 3.10/3.12/3.13; pacote reproduzível (mesmo commit → mesmo SHA-256).

## [8.1.0] — 2026-11-16

### Adicionado
- **Ciclo ESS em loop**: ao vencer os 20 minutos com atividade (combate com NPC), o ciclo reinicia
  na hora, ancorado na primeira kill após o prazo (selo `CICLO`).
- **Sincronização de fase pela Wallet**: projeta a fase a partir da primeira kill após o payout e
  ajusta o cronômetro quando a diferença é ≤ 15 s (`✓ ajuste … pela Wallet`).
- **Retomada do ciclo por personagem** (`timer_state-<personagem>.json`), inclusive pausado.
- **Dashboard histórico** com janela de 3 dias e índice incremental (`log_index.json`).
- **Calibração do relógio** pelo cabeçalho `Date` do ESI e décimos de segundo nos últimos 10 s.
- Sinal de sessão ativa por **combate com não-capsuleer** (o gatilho do log-off timer), com a linha
  de bounty como reserva.

### Corrigido
- Trocar de personagem (ou abrir uma segunda instância) não apaga mais o ciclo salvo.
- Renovação do token ESI serializada por personagem; `leeway` de 60 s na validação do JWT.
- F6 seguido do mesmo payout passa a confirmar o selo `WALLET` sem mover o cronômetro.

## [8.0.0] — anterior

- Launcher `.pyw`, auditoria de duplicatas, remoção do código morto da era F11.
- Base da extração modular (`core`, `services`, `ui`, `config`) e dos *fingerprints* de AST.
