"""EVE Timer: core.confidence."""

from evetimer.config.constants import TOTAL_SECONDS


def _assess_sync_confidence(source, has_anchor, idle_seconds=None, log_available=True):
    """Status informativo: não modifica fase ou prazo do cronômetro.

    Sem bounties recentes NÃO comprova interrupção de NPC kills ou payout.
    'Confirmado' refere-se à declaração do usuário, nunca à wallet/ESI.
    """
    if not has_anchor:
        return ("AGUARDA", "Aguardando primeiro bounty novo ou sincronização manual.", "fg_hint")
    if not log_available:
        return ("SEM LOG", "Gamelog indisponível: não é possível observar atividade. O timer não é alterado.", "fg_alerta")
    if idle_seconds is not None and idle_seconds >= TOTAL_SECONDS:
        mins = int(idle_seconds // 60)
        return ("INCERTO", f"Sem bounty novo observado há {mins} min. Pode haver inatividade ou ausência de registros; confira F11 se necessário. O timer continua sem reajuste.", "fg_alerta")
    if source in ("manual-reference",):
        return ("F11", "Referência manual informada em F11 (horário UTC). Bounties não corrigem o ciclo automaticamente.", "fg_sync")
    if source in ("manual", "manual-payout", "payout-received", "irregular", "sync-now"):
        return ("F6/PAY", "Payout declarado pelo usuário; não confirmado por Wallet/ESI. Bounties não reajustam o ciclo.", "fg_live")
    if source == "log-watch":
        return ("ESTIMADO", "Início estimado pelo primeiro bounty novo no Gamelog; pode não coincidir com o payout real.", "fg_warn")
    return ("REFERÊNCIA", "Ciclo com referência definida. Verifique o horário do payout caso haja divergência.", "fg_hint")

