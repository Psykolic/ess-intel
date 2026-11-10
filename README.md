# EVE Timer — Ess Software

Aplicativo desktop em Python/Tkinter para acompanhar ciclos de ratting e a atividade de bounty no **EVE Online**, com cronômetro, integração com Gamelogs e dashboard visual de personagens/Fleet.

## Recursos

- **Cronômetro de 20 minutos**, com operação manual e monitoramento automático por registros de bounty.
- **Três modos visuais:** completo, compacto e ultra compacto.
- **F6 — Novo ciclo / Payout recebido:** registra o payout no histórico, reinicia 20:00 e inicia o cronômetro.
- **F10 — Reiniciar ciclo** foi removido; agora o reinício associado ao payout é feito pelo F6.
- **Alertas** de proximidade do encerramento do ciclo.
- Leitura dos **Gamelogs locais** do EVE Online e seleção de personagens.
- **Sincronização estável:** no modo automático, somente o primeiro bounty **novo** inicia o ciclo; bounties posteriores e bursts não reposicionam o cronômetro. F6/F12 permitem ajustar explicitamente o ciclo.
- **Ciclos contínuos sem deriva acumulada:** os períodos seguintes são calculados pelo prazo monotônico absoluto. O fim previsto de um ciclo não registra payout automaticamente (apenas comandos explícitos o fazem).
- **Indicador de confiança** nos três modos visuais (detalhes ao passar o mouse): `F6/PAY` = payout declarado pelo usuário; `ESTIMADO` = primeiro bounty detectado; `AGUARDA` = sem referência; `INCERTO` = 20 minutos sem bounty novo observado; `SEM LOG` = Gamelog indisponível.
- **Inatividade observada:** monitora bounties novos, sem afirmar que ausência de logs prova ausência de combate; após 20 minutos sem registros, alerta visualmente. **Nunca ajusta, pausa ou reinicia automaticamente o timer por esse aviso.**
- Dashboard com indicadores de ISK, ISK/hora, eventos de bounty e dano.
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
2. Para usar o **modo manual**, informe o horário desejado e controle o cronômetro pela interface.
3. Ao receber um payout, pressione **F6** para registrar e iniciar o próximo ciclo. O F11 foi descontinuado porque a Wallet não informa os segundos.
4. Para a detecção **automática**, utilize o personagem associado a um Gamelog com registros de bounty e acompanhe o timer.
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

As responsabilidades estão separadas em `core`, `services`, `ui` e `config`; os testes ficam em `tests`. Veja [a arquitetura e os contratos preservados](docs/ARCHITECTURE.md).

```powershell
py -m compileall -q evetimer tests EVETimer_Dashboard_Melhorado.py
py -m unittest discover -s tests -v
```

A migração mantém os dados em `~/.evetimer/` e não exige converter os arquivos existentes. Nenhuma dependência de `pip` foi adicionada.

## Dashboard Profissional 2.0

O dashboard agora apresenta **6 KPIs** (ISK total, ISK/h, eventos de bounty,
dano, ISK/min e pico de ISK por minuto), gráfico temporal de ISK por intervalos,
heatmap de atividade e análise da Fleet. Os filtros de período incluem
**1h, 6h, 24h, 3 dias e sessão completa**.

Os valores do gráfico representam **bounties registrados no Gamelog**, não
pagamentos de carteira confirmados nem o timer da Main Bank do ESS. O ISK/min
segue o denominador temporal utilizado nas demais métricas, incluindo pausas.
Os dados por minuto são agregados durante a leitura já realizada para o
dashboard; não há uma segunda leitura exclusiva do gráfico.

Testes específicos validam agregação dos valores no mesmo minuto, filtragem
por período, ausência de Gamelog e importação dos componentes sem iniciar Tk.
A interface ainda precisa de validação visual no Windows.

## Projeção financeira de bounty, payout e ESS

O dashboard apresenta **estimativas** com as proporções definidas pelo usuário:

- Bounty bruto no Gamelog: 100% (base da projeção).
- Payout bruto: 60%; desconto sobre essa parcela: 10%; payout líquido: 54% da base.
- ESS acumulado: 40%; saque estimado: 70% da parte ESS (28% da base).
- A parcela ESS não sacável na hipótese: 30% do ESS (12% da base).

Exemplo: 100.000.000 ISK de bounty bruto gera 60.000.000 de payout bruto,
6.000.000 de desconto, 54.000.000 líquidos, 40.000.000 destinados ao ESS
e 28.000.000 de saque estimado.

**Importante:** o somatório corresponde ao período selecionado e **não é o saldo
real atual do ESS**: o Gamelog não informa saques anteriores, roubos, saldo
inicial, pagamentos efetivos nem retenções adicionais. A distribuição 60/40
e os descontos são premissas configuradas no código, não uma leitura da Wallet.

### Simulação de saque configurável

O cartão **Simulação de saque** substitui o antigo rótulo "Saque ESS (70%)".
No Dashboard, altere **Simulação saque ESS (%)** entre 0 e 100 e clique em
**Aplicar**. O padrão é 70%; a preferência é salva em
`~/.evetimer/config.json` como `ess_withdrawal_simulation_rate`.

Essa configuração afeta apenas os valores simulados no resumo da Fleet e no
detalhamento individual. Bounty, payout, imposto e ESS estimado permanecem
inalterados. **A simulação não representa saldo real nem payout confirmado.**
\n## F11 descontinuado\n\nA Wallet in-game exibe o payout com precisão de minuto. F11 foi removido dos atalhos, botões e menus; o software não supõe que o payout ocorreu no segundo zero. O primeiro bounty novo inicia uma estimativa. F6 marca o payout no instante em que o jogador confirma. F7 também foi removido, pois depende de horário digitado sem precisão de segundos. A ESI permanece somente leitura e não reajusta o cronômetro.\n\n## Atalhos e ciclo excepcional\n\n- **F6:** confirma payout e reinicia ciclo padrão em 20 minutos.\n- **F7 e F11:** descontinuados; não há entrada manual de horário na interface.\n- **F8:** inicia ou retoma a contagem parada.\n- **F9:** pausa/retoma.\n- **F12:** declara um payout irregular e inicia **um único ciclo excepcional de 15 minutos** (15:00 real). Ao encerrar, a previsão seguinte passa a ciclos contínuos de **20 minutos**, usando o prazo monotônico sem deriva. O fim previsto não cria registro de payout. F6 volta imediatamente ao ciclo padrão.\n
## Wallet ESI: conciliação de pagamentos observados

Abra **Dashboard → Contas ESI**, conecte um personagem pelo EVE SSO e clique em
**Consultar Wallet**. O relatório apresenta `bounty_prizes`,
`bounty_prize_corporation_tax` e `ess_escrow_transfer` separadamente, incluindo
**payout bruto, imposto corporativo e crédito líquido efetivamente registrados**.

A consulta respeita o cache HTTP da ESI (`Expires` e `ETag`), utiliza no máximo
**três páginas por comando** e indica quando os totais são parciais.
Não há consulta contínua nem sincronização automática do timer.
F6/F8/F9/F12, os Gamelogs e as estimativas de ESS continuam independentes.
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
claramente totais incompletos. Não altera F6, F8, F9, F12 nem o cronômetro.
