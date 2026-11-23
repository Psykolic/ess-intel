"""Textos puros dos cartões do dashboard (sem Tk, testáveis em headless).

Regra de negócio: a Wallet ESI é observacional e NUNCA se mistura com as
estimativas do Gamelog. Por isso o cartão "Payout confirmado (ESI)" só lê o
resumo da Wallet (``summarize_fleet_wallet``), jamais ``total_isk`` do Gamelog.
"""


def wallet_card(observed, fmt):
    """(valor, subtítulo) do cartão Payout confirmado (ESI); só dados da Wallet."""
    members = int((observed or {}).get("members") or 0)
    available = int((observed or {}).get("available") or 0)
    if not members or not available:
        return "—", "sem dados ESI" if members else "sem personagens ESI"
    sub = f"bounty pago, não é saldo · {available} de {members} com ESI"
    if not observed.get("complete"):
        sub += " · parcial"
    return fmt(float(observed["wallet_credit"])), sub


def peak_per_minute(valid):
    """(maior valor bruto em um bucket, unidade) somando a Fleet.

    Usa ``bounty_isk_per_minute``; se o histórico só guarda buckets horários
    (``hour_isk``), cai para eles e a unidade passa a ser "hora".
    """
    buckets, unit = {}, "minuto"
    for member in valid:
        for stamp, isk in (member.get("bounty_isk_per_minute") or {}).items():
            buckets[stamp] = buckets.get(stamp, 0) + isk
    if not buckets:
        unit = "hora"
        for member in valid:
            for stamp, isk in (member.get("hour_isk") or {}).items():
                buckets[stamp] = buckets.get(stamp, 0) + isk
    return max(buckets.values(), default=0), unit


def received_tooltip(summary, fmt_isk):
    """Tooltip de RECEBIDO LÍQUIDO: traz bruto, desconto e eventos (saíram dos cartões)."""
    if not summary:
        return "Payout líquido estimado: 54% do bounty bruto do Gamelog. Sem dados no período."
    eco = summary["eco"]
    return ("Payout líquido estimado: 54% do bounty bruto do Gamelog. "
            "O ESS acumulado fica em cartão separado e NÃO entra neste total.\n"
            f"Bounty bruto: {fmt_isk(eco['bounty_gross'])} ISK (100%, inclui os 40% do ESS).\n"
            f"Desconto no payout: {fmt_isk(eco['payout_tax'])} ISK (10% dos 60% = 6% do bruto).\n"
            f"Eventos de bounty: {summary['kills']} (janelas de até 2 s; não é contagem de NPCs).")


def rate_tooltip(summary, fmt_isk):
    """Tooltip de ISK POR HORA: traz ISK/min e maior pico (saíram dos cartões)."""
    base = ("ISK/h líquido = payout líquido (54% do bounty bruto) / duração entre o primeiro "
            "e o último registro do log no período. Inclui pausas; não estima tempo ativo. "
            "Fleet usa a maior duração individual.")
    if not summary:
        return base
    return (base + f"\nISK por minuto (líquido): {fmt_isk(summary['net_per_min'])}."
            f"\nMaior pico: {fmt_isk(summary['net_peak'])} ISK em 1 {summary['peak_unit']} (líquido).")


def ess_tooltip(summary, fmt_isk, withdrawal_rate):
    """Tooltip de ESS ACUMULADO: traz o saque (saiu do cartão próprio)."""
    base = ("Acumulado teórico no período filtrado: 40% do bounty bruto. Fica fora do total "
            "recebido. NÃO representa saldo atual da Main Bank ou Reserve Bank.")
    if not summary:
        return base
    return (base + f"\nSaque do ESS: {withdrawal_rate * 100:g}% (regra do jogo) = "
            f"{fmt_isk(summary['eco']['ess_withdrawal'])} ISK, projeção do Gamelog, não saldo do banco.")
