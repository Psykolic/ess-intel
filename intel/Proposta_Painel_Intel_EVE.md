# Painel pessoal de intel para EVE Online

Proposta técnica · 26 de novembro de 2026 · Status: planejamento

## Objetivo e uso durante o jogo

Em uma olhada no segundo monitor, o jogador deve conseguir responder: **o que foi reportado, em qual sistema, a quantos jumps do home e há quanto tempo?** O painel roda localmente no Windows 11. Uma instância atende todas as contas abertas. O perfil inicial sugerido usa JZV-F4 como home e alertas entre 0 e 5 jumps. Sistema, faixa e canais são editáveis.

Ao abrir o painel, o jogador escolhe os canais de intel e vê os sistemas ligados por stargates. Um novo avistamento faz o sistema pulsar uma vez. Ao clicar nele, o jogador vê o texto do report, sua idade, as kills publicadas e a origem de cada informação. O alcance visual pode abranger a região inteira enquanto o som fica restrito à faixa configurada.

## Fontes e significado dos dados

| Fonte | Dados usados | Decisão de integração |
|---|---|---|
| Chatlogs locais | Canal, autor, hora EVE e texto gravado pelo cliente | Fonte de avistamentos, composição, direção e relatos de sistema limpo. Ler somente os canais escolhidos. Manter os textos no PC. |
| zKillboard | Killmails publicadas, sistema, naves, participantes e horário do combate | Consumir o feed R2Z2 uma vez para todas as contas. Distinguir combate, publicação e recebimento. Exibir link para a kill. |
| DOTLAN | Contexto regional, estatísticas e feed anunciado na página do sistema | Abrir a página do sistema a partir do mapa. Validar o conteúdo do RSS antes de definir quais eventos entram automaticamente no histórico. |
| CCP | Sistemas, regiões e stargates no Static Data Export (SDE). Atividade agregada nas rotas públicas da ESI | Usar o SDE versionado para construir o mapa e calcular jumps. Se o volume de tráfego for útil após o piloto, acrescentar a camada agregada com indicação do período. |

O cruzamento usa o identificador numérico do sistema e a hora da ocorrência. Uma kill confirma um combate naquele momento. A estimativa de hostis vem dos relatos de intel. Contagens agregadas de tráfego e perdas são contexto. Somar perdas agregadas às killmails poderia contar o mesmo combate duas vezes.

## Tecnologia e funcionamento local

**Python + PySide6 + SQLite.** Python facilita ajustar as abreviações e regras depois de uma sessão. O QGraphicsView do PySide6 oferece zoom, seleção de sistemas e animações no mapa 2D. SQLite guarda eventos e posições de leitura em um único banco local. A distribuição inicial pode ser um atalho do Windows para o aplicativo via pythonw.exe. O uso individual dispensa servidor, contas próprias do aplicativo e serviço em nuvem.

1. **Carregar o mapa.** Importar sistemas e gates do SDE e manter uma cópia local. Calcular a menor distância por busca em largura com collections.deque. Percorrer o grafo completo antes de aplicar o filtro regional. Recalcular ao trocar o home ou a versão do grafo. A distância inicial considera gates permanentes. Sistemas desconectados recebem a indicação “sem rota por gates”.
2. **Ler intel.** Descobrir a pasta de documentos do Windows, oferecer seleção manual e identificar os arquivos ativos dos canais escolhidos. Na primeira abertura, acompanhar as novas linhas. Nas seguintes, retomar a partir da posição salva. Detectar codificação, troca de sessão, truncamento e linhas incompletas. A inspeção preliminar encontrou 5.630 arquivos e assinatura compatível com UTF-16 LE nos 20 mais recentes, o que justifica evitar varreduras integrais repetidas.
3. **Interpretar e gravar.** Reconhecer nomes, abreviações regionais inequívocas, quantidades, perguntas, clareamentos e direção explícita. Registrar sistema, tipo, fonte, evidência, hora da ocorrência e hora de recebimento em UTC. Gravar evento e posição de leitura na mesma transação. Deduplicar cópias entre clientes por canal, autor, horário e texto. Preservar relatos de autores diferentes.
4. **Consultar serviços externos.** Executar consultas fora da interface. No R2Z2, identificar o aplicativo por User-Agent, persistir a sequência, deduplicar por killmail_id e aguardar pelo menos seis segundos após um 404 na ponta do feed. Exibir lacunas após interrupções prolongadas. Cada fonte mostra o horário da última consulta bem-sucedida.
5. **Atualizar a janela.** Entregar os eventos à interface por sinais do Qt. Manter os gates desenhados, atualizar os nós afetados e tocar uma vez por evento elegível. Cada sistema mostra nome, jumps e idade do último report. O histórico permite revisar a evidência mesmo após o destaque expirar.

## Regras de alerta

| Situação | Comportamento esperado |
|---|---|
| A mesma linha com “JZV-F4 +3 neuts” aparece em sete clientes | Registrar um avistamento de três neutros e emitir um som. |
| “JZV-F4 clear?” e depois “JZV-F4 clr” | A pergunta preserva o estado. A afirmação registra o horário em que o sistema foi reportado limpo e encerra o destaque de relatos anteriores. |
| Uma kill anterior ao último clear chega atrasada | Inserir na hora do combate e preservar o estado de presença. |
| O mesmo nome de piloto aparece em dois sistemas | Mostrar os dois relatos com horários. Reservar a seta para direção explicitamente indicada entre sistemas adjacentes. |
| Uma abreviação pode indicar dois sistemas | Exibir a linha para consulta e suprimir o alerta sonoro até resolver o local. |
| O avistamento expira | Trocar o destaque por “sem intel recente”. Um clear explícito continua identificável no histórico. |
| Faixa configurada em 3–5 jumps | Incluir os limites 3 e 5. O home permanece no mapa com indicação de que está fora da faixa sonora. |

## Entregas e critérios de aceite

| Entrega | Escopo | Como validar |
|---|---|---|
| 1. Mapa e intel local | Home e faixa editáveis, canais selecionáveis, mapa de gates, feed de reports, pulso e som | Reproduzir um report em sete logs e obter um alerta. Testar home, quinto e sexto jumps, incluindo um caminho inter-regional. Reiniciar durante uma linha parcial e verificar que ela aparece uma única vez quando completa. |
| 2. Kills e contexto regional | R2Z2, histórico por sistema, links de origem e conector DOTLAN conforme os itens efetivamente encontrados no feed | Conferir uma kill com a página de origem. Reprocessar a mesma kill e testar outra publicada com atraso. Para DOTLAN, associar um item real ao sistema ou região e manter a fonte visível. |
| Piloto no segundo monitor | Executar durante uma sessão com sete clientes e ajustar o vocabulário aos reports observados | Comparar CPU, RAM e tempo de quadro dos clientes com painel fechado, em repouso e durante rajadas. Meta proposta: 95% dos reports locais visíveis em até 2 segundos após a gravação da linha no disco. |

**Prioridade de esforço.** Entregar primeiro a leitura confiável de chat e as distâncias corretas. Medir o custo do mapa nessa versão antes de otimizar a renderização. O comportamento do RSS do DOTLAN, a recuperação real do R2Z2 e a meta de latência ainda precisam de testes. Nesta fase, a entrega é a especificação do aplicativo.

## Referências para implementação

- [CCP — dados do mapa](https://developers.eveonline.com/docs/guides/map-data/) e [cálculo de rotas](https://developers.eveonline.com/docs/guides/route-calculation/)
- [zKillboard — documentação da API e do feed R2Z2](https://zkillboard.com/api/docs/) e [publicação adiada de killmails](https://zkillboard.com/information/delayed/)
- [DOTLAN — sistema JZV-F4](https://evemaps.dotlan.net/system/JZV-F4) e [feed anunciado para JZV-F4](https://evemaps.dotlan.net/feed/JZV-F4)
