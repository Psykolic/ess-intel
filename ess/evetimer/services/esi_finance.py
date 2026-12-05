"""Wallet ESI observations. Never infer gross bounty or resynchronize the timer.

In a verified in-game comparison (2026-11-10 04:29:17 UTC) ESI
bounty_prizes.amount = 14,693,969.16 ISK, matching the in-game net credit
after corporation tax. A separate tax deduction must NOT be applied here.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

BOUNTY = "bounty_prizes"
TAX = "bounty_prize_corporation_tax"
ESS = "ess_escrow_transfer"
ZERO = Decimal("0")


def _exact_isk(amount):
    """Preserve the fractional ISK returned by ESI, without float rounding."""
    try:
        result = Decimal(str(amount))
        return result if result.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def summarize_wallet(rows):
    """Categorize actual ESI Wallet Journal lines by stable journal ID.

    bounty_prizes.amount is treated as the observed character wallet credit.
    Tax/ESS entries are reported separately, not subtracted again.
    """
    unique, payouts, taxes, ess_transfers = set(), [], [], []
    for row in rows:
        if not isinstance(row, dict):
            continue
        reference = row.get("ref_type")
        if reference not in (BOUNTY, TAX, ESS):
            continue
        identity = row.get("id")
        if identity is not None:
            if identity in unique:
                continue
            unique.add(identity)
        amount = _exact_isk(row.get("amount"))
        if amount is None:
            continue
        try:
            instant = datetime.fromisoformat(row["date"].replace("Z", "+00:00"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            instant = instant.astimezone(timezone.utc)
        except (ValueError, AttributeError, TypeError, KeyError):
            continue
        item = {"id": identity, "date": instant, "amount": amount, "ref_type": reference}
        if reference == BOUNTY:
            payouts.append(item)
        elif reference == TAX:
            taxes.append(item)
        else:
            ess_transfers.append(item)
    for group in (payouts, taxes, ess_transfers):
        group.sort(key=lambda x: x["date"], reverse=True)
    credit = sum((x["amount"] for x in payouts), ZERO)
    tax_entries = sum((x["amount"] for x in taxes), ZERO)
    return {
        "payouts": payouts, "taxes": taxes, "ess_transfers": ess_transfers,
        "wallet_credit": credit,
        "tax_entries": tax_entries,
        "payout_count": len(payouts),
        "tax_count": len(taxes),
        "ess_count": len(ess_transfers),
        "latest_payout": payouts[0] if payouts else None,
        "verified": bool(payouts),
    }


def _money(number):
    return f"{number:,.2f}"


def format_wallet_report(summary, character, page_count=1, expires=None):
    """Readable authenticated Wallet Journal statement preserving UTC seconds."""
    lines = [
        f"CARTEIRA ESI — {character}",
        f"Fonte: Wallet Journal autenticada · {page_count} página(s)",
        "Valores OBSERVADOS, sem ajuste do timer.",
        "",
        f"BOUNTY CREDITADO (líquido observado): {_money(summary['wallet_credit'])} ISK",
        f"Pagamentos encontrados: {summary['payout_count']}",
        "Bounty bruto antes do imposto: NÃO confirmado pela ESI.",
    ]
    if summary["tax_count"]:
        lines.extend([
            f"Impostos em linhas próprias: {_money(summary['tax_entries'])} ISK",
            "Linhas de imposto separadas NÃO são descontadas novamente do crédito.",
        ])
    else:
        lines.append("Imposto corporativo: não há lançamento separado nos dados consultados.")
    lines += [
        "", "PAGAMENTOS OBSERVADOS — DATA E HORA UTC (COM SEGUNDOS)",
        "UTC                 | Payout confirmado (ESI) registrado",
    ]
    if not summary["payouts"]:
        lines.append("Nenhum bounty_prizes encontrado nas páginas consultadas.")
    for item in summary["payouts"][:50]:
        lines.append(f"{item['date']:%d/%m/%Y %H:%M:%S} | {_money(item['amount']):>18} ISK")
    if summary["ess_transfers"]:
        lines.extend([
            "", f"ESS ESCROW TRANSFER: {summary['ess_count']} registro(s)",
            "Movimentos ESS são exibidos separadamente e NÃO são saldo do ESS.",
        ])
        for item in summary["ess_transfers"][:15]:
            lines.append(f"{item['date']:%d/%m/%Y %H:%M:%S} | {_money(item['amount'])} ISK")
    lines.extend([
        "", "A ESI pode devolver dados em cache; segundos históricos não",
        "significam confirmação em tempo real do payout.",
        "As simulações ESS/Gamelog continuam estimativas independentes.",
    ])
    return "\n".join(lines)
