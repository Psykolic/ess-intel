# Guia rápido de teste — EVE Timer

## Requisitos

- Windows 10 ou 11.
- Python 3.10+ com Tkinter (instalador oficial do python.org já inclui).
- Opcional, apenas para a sincronização pela Wallet ESI:

  ```powershell
  py -m pip install -r requirements-esi.txt
  ```

## Como abrir

1. Extraia o ZIP (a pasta `ess-eve-timer-8.1`).
2. Dê duplo clique em `EVETimer_Dashboard_Melhorado.pyw` (abre sem console) **ou** execute:

   ```powershell
   python EVETimer_Dashboard_Melhorado.py
   ```

Mantenha a pasta `evetimer/` ao lado do launcher; não copie o launcher isoladamente.

## O que testar

### Layout
- Engrenagem → **Visual: Ultra compacto**: `[▶] 20:00 [🔄]`, timer centralizado (o botão `🔄` é o **Reload**; só aparece com a sincronização ativa; passe o mouse para ver a dica).
- No ultra, passe o mouse sobre o cronômetro: o tooltip mostra o último status (payout confirmado, calibração, burst).
- Teste também os visuais **Padrão** e **Compacto**.

### Ciclo
1. Ao selecionar o personagem: **“aguardando primeira kill”**, selo `AGUARDA`. Não deve contar sozinho.
2. Primeira kill: inicia em **20:00**. Selo `ESTIMADO` até a Wallet confirmar; depois `WALLET`.
3. Parar de matar no meio do ciclo: a contagem continua.
4. **No `00:00` com você matando** (combate com NPC nos últimos 3 min): o timer **reinicia sozinho** (selo `CICLO`, 20:00) e segue em loop. A Wallet confirma depois e o selo passa a `WALLET`.
   - Sem atividade (parou de matar e de receber dano de NPC): fica em **“confirmando payout”** (`CONFIRMANDO`) e depois volta para **“aguardando primeira kill”**.
   - Se voltar a matar durante a confirmação, o loop retoma na hora.
5. **Reload (`🔄`)** em fase `ACTIVE` reinicia 20:00 na hora; em `IDLE`, aguarda a primeira kill.
   **Clique assim que o aviso de payout aparecer no jogo.** O primeiro ciclo costuma ter **2 a 3 min de diferença** do payout real
   (a âncora é a primeira kill lida no Gamelog); o `Reload` é o ajuste. O ESI não serve para isso: ele atrasa de minutos a mais de 1 h.
6. F6 e F12 não possuem ação; o controle 15m não aparece nos modos visuais nem no menu.
7. Fechar e reabrir: retoma a fase (`RETOMADO`), sem misturar personagens.

### ESI / Wallet (opcional)
- **Dashboard → Contas ESI** → conectar personagem. O Client ID público já vem preenchido.
- Para forçar uma consulta: engrenagem → **🔄 Sincronizar agora (Wallet)**.
- Quando a Wallet entrega um payout novo, o app compara o crédito com 54% dos bounties do intervalo no Gamelog (tolerância de 2%) antes de confirmar. Se a fase divergir, mostra **`⚠ Wallet diverge …`** e mantém o relógio. O ESI pode levar até ~1 h para publicar o payout — isso é normal.
- Sem ESI, o timer continua funcionando no modo estimado de 20 min (selo `ESTIMADO`).
- Passe o mouse no **selo de confiança**: a última linha mostra a idade do dado, por exemplo
  `Wallet: dados de 04:34 UTC (38 min atrás) · ESI atualiza ~05:34 UTC`. Se a Wallet parecer
  “parada”, confira ali antes de reportar — o cache do ESI gira de hora em hora.
- Credenciais ficam no **Gerenciador de Credenciais do Windows**; nunca são gravadas no projeto.

### Dashboard
- Abra com **F4** e confira o **recebido líquido**, dano, eventos, heatmap e Fleet.
- **ESS à parte:** o cartão **ESS acumulado** (40%) e o **Saque do ESS** (taxa fixa
  de 70%) ficam **fora** do total recebido. O **Bounty bruto** fica como referência.
  Confira que `Recebido + ESS + Desconto = Bounty bruto` (54% + 40% + 6% = 100%).
- **Histórico:** as janelas **24h** e **3d** agregam **todos** os Gamelogs (limite de 3 dias).
  - Na primeira vez, o índice é construído: a barra mostra `Indexando Gamelogs N/246…` e leva ~3 s. Depois disso, abrir/atualizar leva menos de 1 s.
  - O rodapé informa quantos arquivos estão na janela (e quantos ficaram fora dos 3 dias).
- **Recebido × pago:** no painel da Fleet há a comparação entre o **payout líquido projetado
  (54%)** e o crédito líquido da Wallet, com a razão em % (esperado ~100%). A Wallet cobre ~30 dias.
- F5 atualiza (só relê arquivos que mudaram).

## Onde ficam os dados

Em `%USERPROFILE%\.evetimer\`:

- `config.json` — preferências e metadados públicos dos personagens.
- `payouts.json` — histórico de payouts.
- `timer_state-<personagem>.json` — fase do ciclo de cada personagem (retomada).
- `log_index.json` — índice incremental dos Gamelogs (~0,7 MB; pode apagar, ele é refeito).
- `app.log` — diagnóstico.

## Como relatar um problema

Envie:

- versão do Windows e do Python (`python --version`);
- o que esperava e o que aconteceu, com o horário aproximado;
- trechos do `app.log` com `[cycle]`, `[wallet]`, `[state]` e `[confidence]`;
- print da janela (se for visual).

**Não envie tokens, Client Secret nem dados financeiros.** O log não contém tokens, mas revise antes de compartilhar.

## Comportamento esperado / conhecido

- Ciclos de 15 min só são identificados quando a Wallet registra o payout; até lá a previsão é 20 min.
- Sem atividade após o payout, o timer fica em “aguardando primeira kill” (não gira 20 min sozinho).
- Se a ESI estiver indisponível, o timer cai para o modo estimado de 20 min.
- Para voltar ao comportamento antigo: `"cycle_mode": "legacy"` em `config.json`.
