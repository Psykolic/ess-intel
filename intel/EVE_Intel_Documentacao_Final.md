# EVE Intel — especificação final do painel pessoal

26 de novembro de 2026 • Windows 11 • Documento de referência para implementação

Esta especificação consolida a proposta do painel, a documentação inicial, o plano de implementação e a revisão do fluxo do software. Em caso de divergência entre os rascunhos, prevalecem as decisões abaixo. O escopo está fechado para implementação. Os resultados do piloto serão registrados após execução.

## 1. Experiência do jogador

Uma instância no segundo monitor acompanha os canais selecionados de todas as contas. Ao receber um report, a janela mostra **sistema, distância ao home, tipo, idade e fonte**. Um clique abre a linha original ou a kill correspondente. O perfil inicial usa JZV-F4 e alerta sonoro entre **0 e 5 jumps**, inclusive. Home, mínimo, máximo, canais, pasta de logs e som podem ser alterados na janela. A primeira execução cria as preferências locais.

O mapa oferece zoom, deslocamento, seleção de sistema e alternância entre proximidade e região. A estrela identifica o home. Um pulso curto destaca cada novo avistamento visível. Uma kill recebe um marcador próprio. Ao reduzir animações, ícones e texto mantêm a leitura. A lista de eventos é cronológica e mostra hora EVE em UTC. O rodapé informa o estado de cada fonte e a última consulta bem-sucedida.

## 2. Arquitetura e fontes

**Python + PySide6 + SQLite**, em um processo local iniciado por atalho com pythonw.exe. A interface usa QGraphicsView. Leitura de arquivos e HTTP rodam fora da thread gráfica. Um escritor serializa as transações SQLite e sinais Qt notificam a janela depois do commit. O histórico e as evidências de chat ficam no PC. O aplicativo funciona independentemente do EVE-O Preview.

| Fonte | Responsabilidade | Continuidade |
|---|---|---|
| SDE da CCP | Importar sistemas, regiões, posições de mapa e gates de uma versão identificada. Calcular distâncias por busca em largura no grafo completo de gates permanentes antes de aplicar o recorte visual. | Guardar a última versão válida. Recalcular ao mudar home ou topologia. Exibir “sem rota por gates” para sistemas desconectados. |
| Chatlogs | Descobrir a pasta Documentos do Windows, permitir ajuste e seleção de canais. Uma pasta compartilhada pode conter arquivos de diversas contas. Identificar sessão, canal e observador pelo arquivo e cabeçalho. | Acompanhar apenas arquivos ativos. Detectar codificação, linha parcial, nova sessão e truncamento. Conferir periodicamente o crescimento dos arquivos mesmo se uma notificação falhar. |
| zKillboard | Consumir uma sequência R2Z2 por instalação. Descobrir o cursor em /ephemeral/sequence.json e buscar os arquivos numerados no host r2z2.zkillboard.com. Usar User-Agent identificado e filtrar por sistema localmente. | Persistir cursor e resultado na mesma transação. Após 404 na ponta, aguardar pelo menos 6 s. Respeitar limitação de taxa e recuar em falhas. Ao detectar cursor vencido, sinalizar lacuna, retomar em sequência disponível e suprimir sons de recuperação. |
| DOTLAN | Abrir a página do sistema diretamente pelo mapa. Validar um item real do RSS anunciado antes de habilitar a importação automática de eventos regionais. | Identificar origem e data de cada item importado. Se o RSS estiver indisponível ou não permitir associação confiável, manter o link e mostrar o estado da integração. |
| ESI pública | Camada opcional após o piloto. Exibir jumps e perdas agregadas com o período da medição. | Respeitar a validade do cache. Contadores agregados permanecem separados das killmails para evitar dupla contagem. |

## 3. Fluxo de um report

1. **Iniciar.** Carregar preferências, banco e mapa. Na primeira execução, começar no fim dos arquivos existentes. Nas seguintes, retomar os arquivos conhecidos pelo último byte completo confirmado. Em arquivos de sessão criados durante a execução, ler desde o cabeçalho.
2. **Identificar.** Em um canal selecionado, formar a chave do evento com canal, autor, horário EVE e texto normalizado. Preservar o original. Normalizar somente diferenças de representação, preservando números, interrogações e direção. Registrar separadamente a observação de cada arquivo.
3. **Interpretar.** Resolver nomes completos e abreviações inequívocas no contexto regional do canal. Associar cada trecho ao respectivo sistema. Classificar avistamento, pergunta, clear, direção ou texto ambíguo. Permitir ajustar vocabulário depois de observar os canais reais.
4. **Persistir.** Na mesma transação, gravar o evento lógico ou localizar a cópia existente, associar a observação, registrar a interpretação e avançar o offset do arquivo. Para report novo e elegível, criar um registro de som único por evento, mesmo quando o texto cita vários sistemas.
5. **Exibir.** Atualizar os nós afetados, o feed e o detalhe do sistema. Emitir o som uma vez após o commit. Na retomada, reconstruir a tela pelo banco e manter silenciosos os eventos já registrados. Priorizar evitar alarmes repetidos se o processo for encerrado entre o commit e a reprodução do som.

### Regras operacionais

| Caso | Resultado obrigatório |
|---|---|
| Sete contas recebem o mesmo report | Um evento, sete observações quando houver sete arquivos distintos, um avistamento por sistema citado e no máximo um som. |
| Outro autor confirma o contato no mesmo sistema | Preservar o novo report. Uma eventual preferência futura de intervalo entre sons afeta somente o áudio. |
| Report recente dentro da faixa | Aplicar mínimo ≤ distância ≤ máximo ao som. O home tem distância zero. Report fora da faixa continua elegível para histórico e mapa regional. |
| “JZV-F4 clear?” seguido de “JZV-F4 clr” | A pergunta mantém o estado. O clear encerra o destaque dos avistamentos anteriores daquele sistema e mantém o horário e o autor acessíveis. |
| Relato chega fora de ordem ou expira | Usar a hora da ocorrência para atualizar o estado. Mostrar “sem intel recente” quando o relato expirar. A idade máxima é configurável e será calibrada no piloto. |
| Dois avistamentos em sistemas vizinhos | Mostrar os dois pontos com seus horários. Desenhar seta somente quando o texto identificar origem e direção entre sistemas adjacentes. |
| Kill publicada após um clear | Posicionar pelo horário do combate. Exibir separadamente o horário de publicação fornecido pela fonte e o de recebimento local. Uma kill não altera o estado de presença reportada. |
| Sistema ambíguo ou fonte silenciosa | Manter evidência consultável. Suprimir o som da menção ambígua. Diferenciar canal sem mensagens de erro de leitura ou falha de rede. |

> **Decisão do dono (05/12/2026), substitui a linha "Sete contas" acima no modo ao vivo:** o painel lê **um único log por canal**, mesmo com vários personagens no mesmo canal. Fica o arquivo que já está sendo lido; troca para o de outro personagem só quando o atual para de ser escrito (15 s atrás do mais recente do canal; checado a cada rodada de 1 s), retomando de um ponto que o log anterior já tinha coberto — linhas repetidas o dedup descarta. As observações por arquivo continuam no modelo (CLI/importação), mas ao vivo há uma por evento.

## 4. Modelo mínimo em SQLite

| Registro | Chaves e campos necessários |
|---|---|
| Sistema e gate | ID do sistema, região, nome e posição 2D. Par de sistemas para cada ligação. Versão do SDE associada ao conjunto. |
| Arquivo de log | ID inteiro, caminho, identidade da sessão, canal, observador, codificação e offset confirmado. As observações referenciam a chave inteira. |
| Evento de chat e observação | Evento com chave de deduplicação única, canal, autor, horário UTC, texto original e recebimento. Observação com evento, arquivo e posição da linha. Unicidade por arquivo, sessão e posição. |
| Menção e avistamento | Evento de origem, trecho, sistema resolvido ou estado ambíguo, classe, quantidade e direção quando disponíveis. Associar clear e avistamento ao sistema e ao instante da ocorrência. |
| Kill e cursor | killmail_id único, sistema, nave, participantes disponíveis, hora do combate, publicação observada quando disponível, recebimento e referência à fonte. Cursor global do R2Z2 salvo inclusive ao descartar itens fora do escopo. |
| Alerta | Evento de origem, sistema que motivou o alerta, distância calculada, motivo e emissão. Aplicar restrição de unicidade ao som por evento. |
| Evento DOTLAN e estatística opcional | Guardar identificador estável da origem, sistema ou região, período e recebimento quando aplicáveis. Deduplicar itens repetidos do feed. |

Indexar eventos por sistema e horário. Janelas de consulta como 15, 60 e 240 minutos filtram a apresentação. A expiração visual e a retenção do banco são políticas independentes. O MVP usa histórico local sem exclusão automática pela janela selecionada.

## 5. Ordem de entrega e aceite

| Etapa | Teste de aceite |
|---|---|
| 1A — mapa e configuração | Com JZV-F4 em 0–5, confirmar distância zero no home, quinto jump incluído e sexto fora do som. Repetir com faixa 3–5 e com rota inter-regional. Trocar home e conferir recálculo. |
| 1B — intel com sete clientes | Reproduzir a mesma linha em sete arquivos e verificar um som. Enviar confirmação de outro autor. Testar pergunta, clear, ambiguidade e movimento explícito. Completar uma linha parcial depois de reiniciar e verificar processamento único. |
| 2A — kills | Conferir uma kill contra sua página de origem. Reprocessar o mesmo ID, receber uma kill antiga após clear e simular falha de rede. Conferir a ordem temporal, a persistência do cursor e a continuidade dos logs locais. |
| 2B — DOTLAN | Abrir o sistema correto pelo mapa. Para aceitar a importação RSS, capturar item real, validar seu significado, associá-lo a sistema ou região e reproduzi-lo duas vezes sem duplicata. Registrar separadamente o resultado do link e o do RSS. |
| Piloto — segundo monitor | Comparar CPU, RAM e tempo de quadro dos clientes com o painel fechado, em repouso e durante rajadas. Medir do append da linha completa à exibição. Meta proposta: pelo menos 95% dos reports locais visíveis em até 2 segundos com sete clientes. |

### Limites desta versão

O MVP cobre mapa por stargates, chat selecionado, alerta local, histórico, zKillboard e a integração DOTLAN acima. Servidor web, WebSocket local, score de ameaça, cálculo por jump drive e painel compartilhado ficam fora do escopo pessoal. O piloto determinará o vocabulário dos canais e a idade de expiração mais útil. Disponibilidade e conteúdo do RSS, recuperação do R2Z2 e desempenho com sete clientes são verificações práticas pendentes.

## Referências de implementação

- [CCP — dados do mapa](https://developers.eveonline.com/docs/guides/map-data/) e [cálculo de rotas](https://developers.eveonline.com/docs/guides/route-calculation/)
- [zKillboard — API e R2Z2](https://zkillboard.com/api/docs/) e [publicação adiada](https://zkillboard.com/information/delayed/)
- [DOTLAN — JZV-F4](https://evemaps.dotlan.net/system/JZV-F4) e [feed do sistema](https://evemaps.dotlan.net/feed/JZV-F4)
