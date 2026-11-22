# EVE Timer — Ess Software

Aplicativo desktop em Python/Tkinter para acompanhar ciclos de ratting e a atividade de bounty no **EVE Online**, com cronômetro, integração com Gamelogs e dashboard visual de personagens/Fleet.

## Novidades da 8.2.3

- **Sessão na Wallet:** na opção Sessão, o total da Wallet ESI passa a contar a partir do início da sessão, e não mais
  todo o histórico disponível do Journal.
- **Sem sessão válida:** quando não há início de sessão, a Wallet mostra uma janela vazia em vez de apresentar o
  histórico inteiro como se fosse a sessão.
- **Suíte com 218 testes** (9 de GUI rodam só com `ESS_GUI=1`), verde em Python 3.10/3.12/3.13 e Windows 3.12.

## Novidades da 8.2.2

- **Dashboard**: relatório detalhado da Wallet ESI no detalhamento de personagem, usando `format_wallet_report` com os dados já coletados, sem misturar valores observados às estimativas do Gamelog.
- **Botão `ISK` substituído por `Reload`**: clique durante sessão ativa registra `payout-received` e reinicia o timer em `20:00`, com fase `ACTIVE` e nova âncora no instante atual.
- **Botão `15m` removido** da interface, do menu e do atalho F12. A lógica interna de apoio a ciclos de 15 minutos não é alterada.
- **Atalho F6 removido**. A confirmação pela Wallet compara o crédito ESI com 54% dos bounties do intervalo no Gamelog, com tolerância de 2%; divergências não movem o timer. Reload permanece disponível como declaração manual.
- **O selo passa a exibir `WALLET`** quando a fase é conferida ou ajustada pela Wallet, sem alterar o cronômetro.

## Novidades da 8.2.1

- **Taxa de saque do ESS**: fixada em 70%, sem campo editável (#57).

## Novidades da 8.2.0

- **Configuração do Telegram na interface**: o menu do timer abre uma janela com token/chat, com botões Salvar e Testar.
- **Aviso de app sem dados no dashboard**: linha "Sem eventos há N min." quando o último registro passa de 20 minutos.

## Novidades da 8.1.3

- **O ESS saiu do total:** o dashboard passou a tratar como **total recebido** o **payout líquido
  (54% do bounty bruto)**. O **ESS acumulado (40%)** e o **saque do ESS** ficam em cartões próprios,
  fora desse total — os números não se somam mais na leitura.
- ISK/h, ISK/min, pico por minuto, gráfico temporal, barras por personagem e o ranking da Fleet
  passam a usar a mesma base (líquido 54%), então tudo fecha entre si.
- A comparação com a Wallet virou **recebido projetado × pago na Wallet** (razão esperada ~100%,
  em vez dos ~54% de antes), que era o efeito de comparar bruto do log com crédito líquido.
- O detalhamento individual ainda mostra a divisão completa (bounty bruto → payout → desconto →
  líquido → ESS) como referência; saiu apenas a linha do ESS "não sacado".

## Novidades da 8.1.2

- **Idade do dado da Wallet no painel da Fleet:** a consolidação mostra o carimbo mais antigo da
  frota e o próximo giro de cache — `Wallet: dados de 03:14 UTC (75 min atrás) · ESI atualiza
  ~04:44 UTC`. Sem requisição extra: usa `Last-Modified`/`Expires` que o ESI já envia.
- **Suíte com 157 testes** (151 headless + 6 de GUI), verde em Python 3.10/3.12/3.13.

## Novidades da 8.1.1

- **Idade do dado da Wallet no tooltip do selo:** o ESI declara quando gerou o dado
  (`Last-Modified`) e quando o cache vira (`Expires`), e o tooltip mostra os dois —
  `Wallet: dados de 04:34 UTC (38 min atrás) · ESI atualiza ~05:34 UTC`. É a resposta curta para
  “a Wallet parou?”: ela não para, o cache é que gira de hora em hora.
- **Correção do log:** cada linha de `~/.evetimer/app.log` passa a levar **um** prefixo de
  data/hora (antes, no `.pyw`, o prefixo aparecia também no fim da linha).
- **Suíte com 155 testes** e pacote reproduzível: o mesmo commit gera sempre o mesmo SHA-256.

## Novidades da versão 8.1

- **Ciclo ESS com dois sinais:** o Gamelog ancora na **primeira kill** do ciclo e a Wallet ESI confirma o payout real (`bounty_prizes`). **Durante a sessão de ratting o ciclo roda em loop:** ao vencer, o próximo 20:00 começa na hora, ancorado na primeira kill após o prazo (selo `CICLO`), e a Wallet apenas refina a âncora quando responde (`WALLET`). O sinal de "sessão ativa" é o **combate com não-capsuleer** (o mesmo gatilho que o cliente usa no log-off timer, detectado nas linhas `(combat)` com alvo NPC), com a linha de bounty como reserva. Se você parar de matar, o timer aguarda a confirmação (`CONFIRMANDO`) e então para em **aguardando primeira kill** — sem girar 20 minutos sozinho. Ciclos de 15 min são detectados automaticamente (inclusive consecutivos).
- **Retomada do ciclo:** ao reabrir o aplicativo, o cronômetro retoma a mesma fase a partir do prazo salvo em `~/.evetimer/timer_state-<personagem>.json`, inclusive quando estava pausado. Cada personagem tem o seu próprio arquivo: trocar de personagem, ou abrir uma segunda instância, não apaga o ciclo salvo da outra. O selo mostra `RETOMADO`; pressione F6 para reancorar no payout real.
- **Calibração opcional do relógio:** o menu do timer ganhou **⏱ Calibrar relógio (ESI)**, que mede o desvio do relógio do PC pelo cabeçalho HTTP `Date` e o corrige (limite de ±5 min). Correções menores que 1 s são ignoradas por serem ruído da resolução do cabeçalho. Em modo automático, o relógio do Gamelog continua tendo prioridade.
- **Décimos de segundo:** nos últimos 10 segundos a contagem mostra décimos (`00:09.4`) e atualiza a cada 100 ms.
- **Gravação atômica:** `config.json`, `payouts.json` e o estado do ciclo são gravados em arquivo temporário + `os.replace`, sem risco de truncamento em queda.
- **Limpeza:** removidos o diálogo morto do antigo F11, o item de menu "Detectar pelo log" e ramos inalcançáveis. A configuração passou a ser cacheada por assinatura, sem leitura de disco a cada 3 s.
- **Correção de autenticação ESI:** a validação do token agora tolera 60 s de diferença de relógio e o refresh token é gravado **antes** da validação. Isso evita `ImmatureSignatureError` em PCs alguns segundos atrasados e preserva a credencial mesmo se a validação falhar.
- **Auditoria (correções):** renovação do token ESI serializada por personagem (duas telas não usam mais o mesmo refresh token ao mesmo tempo), estado de ciclo por personagem (uma instância em espera não apaga o ciclo da outra), retomada no modo `legacy` não restaura mais uma confirmação de Wallet pendente, e o modo ultra compacto mostra o último status no tooltip do cronômetro.
- **Endurecimento:** a confirmação da Wallet do mesmo payout confirma o selo `WALLET` sem mover o cronômetro; a consulta à Wallet tem cadência proporcional à proximidade da virada (1 min perto do prazo, 2 min no ciclo, 5 min parado) e desiste de uma requisição sem resposta em 45 s; o aviso `Δ log × PC` não apaga mais a mensagem do ciclo (fica no selo/tooltip); gravações de configuração são serializadas; a suíte de testes não grava mais em `~/.evetimer`.
- **Fase 2 — dashboard histórico:** janelas **1h · 6h · 24h · Sessão · 3d** sobre **todos** os Gamelogs, com índice incremental, sessões por lacuna de 30 min e painel **Acumulado (log) × Pago (Wallet)**. O histórico é limitado a **3 dias** (`HISTORY_MAX_HOURS`): 246 arquivos / 26 MB em vez de 1.084 / 328 MB, e os arquivos fora da janela são podados do índice — nada é apagado do disco.
- **Sincronização pela Wallet em sessão ativa:** a cada payout novo (mesmo com o atraso de ~1 h do cache do ESI), o app projeta a fase a partir da primeira kill após o payout e compara com o cronômetro. Se a diferença for ≤ 15 s, aplica o ajuste fino (`✓ ajuste de +4,0s pela Wallet`); acima disso mantém o relógio e avisa (`⚠ Wallet diverge …`).
- **Log do aplicativo:** cada linha de `~/.evetimer/app.log` agora tem **um** prefixo de data/hora. No `.pyw` (sem console) o prefixo aparecia também no fim da linha — `[hora] mensagem[hora] ` — porque o `print()` grava a mensagem e a quebra de linha em chamadas separadas. Arquivos de log antigos continuam legíveis; as linhas novas saem limpas.

Configurações novas, opcionais: `resume_cycle` (padrão `true`), `cycle_mode` (`log_wallet` por padrão; use `legacy` para o comportamento antigo) e `clock_offset_s` em segundos (ajustado pela calibração).

## Recursos

- **Cronômetro de 20 minutos**, com operação manual e monitoramento automático por registros de bounty.
- **Três modos visuais:** completo, compacto e ultra compacto. No ultra, o cronômetro fica centralizado entre `[▶]` (esquerda) e `[Reload]` (direita); como não há barra de status, o último aviso (payout confirmado, calibração, burst) aparece no tooltip do cronômetro.
- **Reload — Payout recebido:** registra a declaração no histórico. Em fase `ACTIVE`, reinicia 20:00 imediatamente; em `IDLE`, fica **aguardando a primeira kill** do próximo ciclo.
- **F6 e F10 — Reinício/declaração por atalho:** foram removidos; a ação manual é feita pelo botão Reload.
- **Alertas** de proximidade do encerramento do ciclo.
- Leitura dos **Gamelogs locais** do EVE Online e seleção de personagens.
- **Sincronização do ciclo:** a primeira kill ancora o ciclo; kills seguintes não o reposicionam. Com você matando, o ciclo **reinicia sozinho a cada vencimento** (loop da sessão, selo `CICLO`); a Wallet corrige a âncora quando confirma o payout por tempo e valor. Sem atividade, o timer espera a próxima kill em vez de contar sozinho. Reload é o override manual; F6 e F12 foram removidos.
- **Sem deriva:** a contagem usa prazo monotônico absoluto e é reiniciada pela kill/payout, nunca por callback atrasado.
- **Indicador de confiança** nos três modos visuais (detalhes ao passar o mouse): `WALLET` = payout confirmado pela Wallet; `ESTIMADO` = âncora só pelo Gamelog (ESI indisponível); `RELOAD` = payout declarado pelo usuário; `CONFIRMANDO` = prazo vencido aguardando a Wallet; `RETOMADO` = ciclo restaurado do estado salvo; `AGUARDA` = aguardando a primeira kill; `INCERTO` = 20 minutos sem bounty novo; `SEM LOG` = Gamelog indisponível.
- **Inatividade observada:** monitora bounties novos, sem afirmar que ausência de logs prova ausência de combate; após 20 minutos sem registros, alerta visualmente. **Nunca ajusta, pausa ou reinicia automaticamente o timer por esse aviso.**
- **Idade do dado da Wallet no tooltip do selo:** o ESI declara quando gerou o dado
  (`Last-Modified`) e quando o cache vira (`Expires`), e o tooltip mostra os dois —
  `Wallet: dados de 04:34 UTC (38 min atrás) · ESI atualiza ~05:34 UTC`. É a resposta curta para
  "a Wallet parou?": ela não para, o cache é que gira de hora em hora.
- Dashboard com indicadores de ISK, ISK/hora, eventos de bounty e dano.
- **Dashboard histórico (Fase 2):** janelas **24h** e **3d** agregam **todos** os Gamelogs dos últimos 3 dias (limite do histórico), com índice incremental (`log_index.json`): a primeira varredura lê ~26 MB em ~3 s e depois só reprocessa arquivos alterados (< 1 s). Sessões são separadas por lacunas de 30 min e o ISK/h usa o tempo efetivamente logado.
- **Acumulado × pago:** painel que compara o bruto do Gamelog com o crédito líquido da Wallet ESI e mostra a razão em % (o modelo do app projeta 54%).
- Gráficos, **heatmap de atividade**, ranking da Fleet e detalhamento por abas.
- Filtros de períodos, seleção de personagens, acompanhamento de payouts e atualização do dashboard.

## Requisitos

- **Windows 10 ou 11** recomendado (a localização dos Gamelogs segue a estrutura do cliente EVE no Windows).
- **Python 3.10 ou superior** com **Tkinter** disponível.
- Instalação do EVE Online com Gamelogs habilitados para os recursos automáticos e o dashboard.

O programa usa somente módulos da **biblioteca padrão do Python**; não há dependências adicionais via `pip`.

## Integração ESI opcional (somente leitura)

Acesse **Dashboard → Contas ESI** para autorizar personagens com
OAuth2 PKCE (`esi-wallet.read_character_wallet.v1`), consultar o
Wallet Journal e comparar lançamentos de bounty e imposto da Wallet.

Instale os pacotes opcionais somente se usar a integração:

```powershell
py -m pip install -r requirements-esi.txt
```

Cadastre no [EVE Developers Portal](https://developers.eveonline.com/)
uma aplicação OAuth pública com retorno `http://localhost:8182/callback`
e informe o *Client ID* na tela. **Não cole Client Secret nem tokens no repositório.**
Credenciais são armazenadas no Windows Credential Manager; o aplicativo recusa
um backend de armazenamento inseguro. Esta etapa não altera o timer.

As credenciais ficam no **Gerenciador de Credenciais do Windows** (serviço
`Ess Software EVE Timer ESI`), fora da pasta do aplicativo. Ao atualizar de
versão ou mover a pasta, os personagens continuam conectados e os tokens são
renovados automaticamente: **não é necessário fazer login de novo**.

[Guia de configuração, cache e segurança da ESI](docs/ESI.md).

## Como executar

1. Instale o Python 3.10 ou superior para Windows.
2. Baixe ou clone este repositório.
3. Execute:

   ```powershell
   py EVETimer_Dashboard_Melhorado.py
   ```

   Se quiser iniciar o aplicativo **sem abrir o terminal** no Windows, copie/renomeie somente o launcher para `EVETimer_Dashboard_Melhorado.pyw`, mantendo a pasta `evetimer/` ao lado dele, e abra-o com o Python instalado.

## Uso básico

1. Abra o aplicativo e selecione o personagem identificado nos Gamelogs.
2. A partir daí, o timer fica em **aguardando primeira kill**. A primeira kill do ciclo inicia a contagem de 20:00.
3. Ao receber o payout, **Reload** registra a declaração manual. Se você estiver em fase ativa, o próximo ciclo começa imediatamente; se estiver em `IDLE`, o timer espera a primeira kill seguinte.
4. A Wallet confirma o payout automaticamente (`WALLET`) quando o crédito ESI fica dentro de 2% do líquido esperado — 54% dos bounties do intervalo no Gamelog. Divergências não movem o timer. Se preferir o comportamento antigo, use `cycle_mode: "legacy"` no `config.json`.
5. Abra o **Dashboard** para analisar ISK, dano, eventos e a atividade da Fleet.
6. Alterne entre os modos **Completo**, **Compacto** e **Ultra compacto** conforme sua preferência.

> **Métricas:** as informações dependem do conteúdo disponível nos Gamelogs. Eventos de bounty não devem ser interpretados automaticamente como número de NPCs destruídos; o indicador ISK/hora usa o intervalo de log definido na implementação, não uma medição isolada de tempo efetivo de combate.

## Arquivos e privacidade

As configurações e históricos locais são gravados em `~/.evetimer/`, incluindo `config.json`, `payouts.json` e `app.log` quando disponíveis. Esses arquivos **não devem ser enviados ao GitHub**, pois podem conter dados de uso ou personagens. O `.gitignore` os exclui do controle de versão.

Os Gamelogs continuam no diretório local de logs do EVE Online; o repositório **não inclui** logs de jogo.

## Estado da versão

Código validado sintaticamente em Python. A interface Tkinter e a integração com o cliente EVE devem ser verificadas em uma sessão real do Windows.

Projeto independente de fã; não é afiliado nem endossado pela CCP Games.


## Versão modular

Baixe o repositório completo: o arquivo principal agora é um launcher e depende da pasta `evetimer/`. Não o copie isoladamente. O comando anterior continua funcionando; também é possível executar:

```powershell
py -m evetimer
```

As responsabilidades estão separadas em `core`, `services`, `ui` e `config`; os testes ficam em `tests`. A arquitetura e os contratos preservados estão em `docs/ARCHITECTURE.md`. **A pasta `tests/` e os docs de arquitetura ficam só no repositório**: o pacote dos testers é enxuto e não os inclui. Para rodar a suíte, use o repositório:

```powershell
py -m compileall -q evetimer tests EVETimer_Dashboard_Melhorado.py
py -m unittest discover -s tests -v
```

A migração mantém os dados em `~/.evetimer/` e não exige converter os arquivos existentes. Nenhuma dependência de `pip` foi adicionada.

## Dashboard Profissional 2.0

O dashboard agora apresenta **6 KPIs** (recebido líquido, ISK/h líquido, eventos de bounty,
dano, ISK/min líquido e pico líquido por minuto), gráfico temporal de ISK por intervalos,
heatmap de atividade e análise da Fleet. Os filtros de período incluem
**1h, 6h, 24h, 3 dias e sessão completa**.

Os valores do gráfico e das barras são os **bounties registrados no Gamelog convertidos no
payout líquido (54%)**, não pagamentos de carteira confirmados nem o timer da Main Bank do ESS.
O ESS acumulado e o saque do ESS aparecem à parte, fora do total. O ISK/min
segue o denominador temporal utilizado nas demais métricas, incluindo pausas.
Os dados por minuto são agregados durante a leitura já realizada para o
dashboard; não há uma segunda leitura exclusiva do gráfico.

Testes específicos validam agregação dos valores no mesmo minuto, filtragem
por período, ausência de Gamelog e importação dos componentes sem iniciar Tk.
A interface ainda precisa de validação visual no Windows.

## Projeção financeira de bounty, payout e ESS

O dashboard apresenta **estimativas** com as proporções definidas pelo usuário:

- Bounty bruto no Gamelog: 100% (base da projeção, cartão **Bounty bruto**).
- Payout bruto: 60%; desconto sobre essa parcela: 10%; **payout líquido: 54% da base** —
  é esse valor que aparece como **Recebido líquido** e é o **total** do dashboard.
- ESS acumulado: 40%, **fora do total recebido** (cartão **ESS acumulado**).
- Saque do ESS: taxa **fixa de 70%** do acumulado, regra do jogo (= 28% da base),
  mostrada em cartão próprio como **hipótese**.

Exemplo: 100.000.000 ISK de bounty bruto geram 60.000.000 de payout bruto,
6.000.000 de desconto, **54.000.000 recebidos**, 40.000.000 acumulados no ESS
e 28.000.000 de saque estimado. O ESS não é somado ao recebido: 54 + 40 + 6 = 100.

**Importante:** o somatório corresponde ao período selecionado e **não é o saldo
real atual do ESS**: o Gamelog não informa saques anteriores, roubos, saldo
inicial, pagamentos efetivos nem retenções adicionais. A distribuição 60/40
e os descontos são premissas configuradas no código, não uma leitura da Wallet.

### Saque do ESS

O cartão **Saque do ESS** usa a taxa **fixa de 70% do ESS acumulado** (regra do jogo,
40% × 70% = 28% da base). Não há campo editável no Dashboard e nada é gravado em
`config.json`. O valor é uma projeção do Gamelog: **não representa saldo real nem
payout confirmado**.

## F11 descontinuado

A Wallet in-game exibe o payout com precisão de minuto; por isso o F11 (horário digitado) foi removido. O timer não supõe que o payout ocorreu no segundo zero.

## Atalhos e controles do ciclo

- **Reload:** declara o payout. Em fase `ACTIVE`, inicia 20:00 mesmo sem atividade recente; em `IDLE`, aguarda a primeira kill.
- **F6, F7, F10, F11 e F12:** descontinuados; não há entrada manual de horário nem controle manual de 15 minutos.
- **F8:** inicia ou retoma a contagem parada.
- **F9:** pausa/retoma.
- A Wallet detecta ciclos de 15 min automaticamente, inclusive consecutivos.

## ESI no cronômetro

Os lançamentos ``bounty_prizes`` confirmam o payout quando o crédito ESI fica dentro de 2% do líquido esperado: 54% dos bounties entre o payout anterior e o atual no Gamelog. Reload continua como override manual. Se a ESI estiver indisponível ou o valor divergir, o timer não é reajustado por essa confirmação.
## Wallet ESI: conciliação de pagamentos observados

Abra **Dashboard → Contas ESI**, conecte um personagem pelo EVE SSO e clique em
**Consultar Wallet**. O relatório apresenta `bounty_prizes`,
`bounty_prize_corporation_tax` e `ess_escrow_transfer` separadamente, incluindo
**payout bruto, imposto corporativo e crédito líquido efetivamente registrados**.

A consulta respeita o cache HTTP da ESI (`Expires` e `ETag`), utiliza no máximo
**três páginas por comando** e indica quando os totais são parciais.
Não há consulta contínua nem sincronização automática do timer.
Reload/F8/F9, os Gamelogs e as estimativas de ESS continuam independentes.
O login real precisa ser concluído no Windows; CI usa dados simulados.

### Importante: valores líquidos da ESI

Em comparação com a Wallet de 10/11/2026 (04:29:17 UTC), o registro
`bounty_prizes.amount = 14.693.969,16 ISK` corresponde ao crédito **líquido**
mostrado no jogo após imposto corporativo, e não ao bounty bruto. O relatório
ESI mostra esse valor como **crédito observado** e nunca aplica novamente a
alíquota de 10%; eventuais linhas de imposto são exibidas separadamente. A ESI
fornece segundos em `date` para histórico, mas o cache impede tratar os dados
como disparo instantâneo do cronômetro. As estimativas via Gamelog permanecem
independentes, sem inferir payout bruto diretamente da Wallet.


## Fleet automática gerenciada pela ESI

A Fleet do Dashboard agora utiliza **exclusivamente** os personagens com
autorização ativa no cadastro **Dashboard → Contas ESI**; cada Character ID
é a identidade estável e cada autorização corresponde a exatamente um membro.
Ao conectar ou desconectar uma conta, o Dashboard se atualiza automaticamente.
A lista legada de nomes adicionados pelos Gamelogs não é incluída na Fleet.

Para cada membro, o Dashboard tenta localizar um Gamelog local com o campo
`Listener` correspondente ao nome do personagem ESI. Se o log não existir,
o personagem permanece na Fleet com o estado **sem Gamelog** e sua Wallet
pode continuar sendo consultada normalmente.

A consolidação financeira ESI respeita a janela de tempo do Dashboard e usa
apenas créditos `bounty_prizes` observados, já líquidos, sem somar
novamente imposto ou estimativas de ESS do Gamelog. Cada Wallet apresenta
estado **disponível**, **parcial** (paginação limitada/erro após a primeira
página) ou **indisponível** (acesso negado, token expirado, rede, etc.).
A leitura é sob demanda (F5 e conexão/desconexão), em threads, respeita
cache/ETag da CCP, consulta no máximo 3 páginas por personagem e marca
claramente totais incompletos. Não altera Reload, F8, F9 nem o cronômetro.

## CI

> As seções **CI** e **Agente autônomo** descrevem o desenvolvimento e valem para o repositório.

**Linux:** runner self-hosted `e52680v3-ess`, matriz 3.10/3.12/3.13, roda `make check` (lint + testes + GUI sob Xvfb) e gera o pacote.

**Windows:** runner self-hosted `e52680v3-win`, uma VM Windows 11 LTSC (KVM) no mesmo host, Python 3.12, roda a mesma suíte + fingerprints.

**Release:** tag `v*` publica o ZIP gerado no Linux.

## Agente autônomo

- **Como criar uma tarefa:** abrir issue com o template **Tarefa para o agente** (label `ess-agent`).
- **O que o agente faz:** worktree isolado, patch com OpenCode, `make check` (lint + testes + GUI sob Xvfb), PR; merge automático apenas para docs/testes pequenos ou código pequeno aprovado na revisão automática.
- **Onde acompanhar:** painel `/dev/` e labels `agent-done` / `agent-needs-review`.
- o painel em tempo real fica em `/dev/` e mostra o fluxo issue → agente → gate → PR → CI;
- o painel tem o cartão **Alertas do agente**, alimentado por `~/.ess-agent/events.jsonl` (eventos done, needs-review e blocked).
- o timer roda a cada 5 minutos e pausa com `systemctl --user stop ess-agent.timer`.
