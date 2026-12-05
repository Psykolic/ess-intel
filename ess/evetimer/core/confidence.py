"""EVE Timer: core.confidence."""

from evetimer.config.constants import TOTAL_SECONDS


def _assess_sync_confidence(source, has_anchor, idle_seconds=None, log_available=True):
    """Status informativo: não modifica fase ou prazo do cronômetro.

    Sem bounties recentes NÃO comprova interrupção de NPC kills ou payout.
    'Confirmado' refere-se à declaração do usuário, nunca à wallet/ESI.
    """
    if not has_anchor:
        return ("AGUARDA", "Aguardando primeira kill do ciclo.", "fg_hint")
    if source == "wallet":
        return ("WALLET", "Ciclo ancorado na primeira kill e payout confirmado pela Wallet (bounty_prizes).", "fg_live")
    if source == "wallet-wait":
        return ("CONFIRMANDO", "Prazo vencido; aguardando a Wallet registrar o payout.", "fg_warn")
    if not log_available:
        return ("SEM LOG", "Gamelog indisponível: não é possível observar atividade. O timer não é alterado.", "fg_alerta")
    if source == "resume":
        return ("RETOMADO", "Ciclo retomado do estado salvo. Se o horário não coincidir com o payout, confirme com Reload.", "fg_sync")
    if source == "gamelog-estimate":
        return ("ESTIMADO", "Ciclo estimado pelo Gamelog durante o ratting; não confirmado pela Wallet.", "fg_warn")
    if source == "rollover":
        return ("CICLO", "Ciclo contínuo da sessão: começou na primeira kill após o prazo. A Wallet confirma o payout quando responder.", "fg_sync")
    if idle_seconds is not None and idle_seconds >= TOTAL_SECONDS:
        mins = int(idle_seconds // 60)
        return ("INCERTO", f"Sem combate nem bounty observado há {mins} min. Pode haver inatividade ou ausência de registros; o timer continua sem reajuste.", "fg_alerta")
    if source in ("manual", "manual-payout", "payout-received", "irregular", "sync-now"):
        return ("RELOAD", "Payout declarado pelo usuário via Reload; não confirmado por Wallet/ESI. Bounties não reajustam o ciclo.", "fg_live")
    if source == "log-watch":
        return ("ESTIMADO", "Início estimado pelo primeiro bounty novo no Gamelog; pode não coincidir com o payout real.", "fg_warn")
    return ("REFERÊNCIA", "Ciclo com referência definida. Verifique o horário do payout caso haja divergência.", "fg_hint")
