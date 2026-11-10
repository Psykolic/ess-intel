"""Wallet ESI reconciliation: actual bounty and corporation tax, never timer sync."""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

BOUNTY = "bounty_prizes"
TAX = "bounty_prize_corporation_tax"
ESS = "ess_escrow_transfer"


def _isk(amount):
    try:
        number = Decimal(str(amount))
        if not number.is_finite():
            return None
        return int(number.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, TypeError, ValueError):
        return None


def summarize_wallet(rows):
    """Group observed journal entries by UTC date and minute.

    IMPORTANT: timestamps from ESI may only offer minute-level semantics in-game;
    no alignment to a precise timer deadline is attempted.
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
        amount = _isk(row.get("amount"))
        if amount is None:
            continue
        date = row.get("date", "")
        try:
            instant = datetime.fromisoformat(date.replace("Z", "+00:00"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            instant = instant.astimezone(timezone.utc)
        except (ValueError, AttributeError, TypeError):
            continue
        item = {"id": identity, "date": instant, "amount": amount, "ref_type": reference}
        if reference == BOUNTY:
            payouts.append(item)
        elif reference == TAX:
            taxes.append(item)
        else:
            ess_transfers.append(item)

    payouts.sort(key=lambda x: x["date"], reverse=True)
    taxes.sort(key=lambda x: x["date"], reverse=True)
    ess_transfers.sort(key=lambda x: x["date"], reverse=True)

    gross = sum(x["amount"] for x in payouts)
    # Tax journal entries are normally negative; preserve the signed value.
    signed_tax = sum(x["amount"] for x in taxes)
    return {
        "payouts": payouts, "taxes": taxes, "ess_transfers": ess_transfers,
        "payout_gross": gross,
        "corporation_tax": signed_tax,
        "payout_net": gross + signed_tax,
        "payout_count": len(payouts),
        "tax_count": len(taxes),
        "ess_count": len(ess_transfers),
        "latest_payout": payouts[0] if payouts else None,
        "verified": bool(payouts),
    }


def group_payouts_by_minute(summary):
    """Display aid, not a precise association between individual tax and payout."""
    buckets = defaultdict(lambda: {"gross": 0, "tax": 0, "payouts": 0})
    for item in summary["payouts"]:
        key = item["date"].replace(second=0, microsecond=0)
        buckets[key]["gross"] += item["amount"]
        buckets[key]["payouts"] += 1
    for item in summary["taxes"]:
        key = item["date"].replace(second=0, microsecond=0)
        buckets[key]["tax"] += item["amount"]
    return sorted(
        [{"minute": minute, **totals, "net": totals["gross"] + totals["tax"]}
         for minute, totals in buckets.items()],
        key=lambda x: x["minute"], reverse=True
    )


def format_wallet_report(summary, character, page_count=1, expires=None):
    """Human-readable observed Wallet journal report."""
    lines = [
        f"CARTEIRA ESI — {character}",
        f"Fonte: Wallet Journal autenticada · {page_count} página(s)",
        "Dados observados; NÃO alteram o timer ou a fase do payout.",
        "",
        f"BOUNTY PAGO (bruto): {summary['payout_gross']:,} ISK",
        f"IMPOSTO CORPORATIVO: {summary['corporation_tax']:,} ISK",
        f"CRÉDITO LÍQUIDO: {summary['payout_net']:,} ISK",
        f"Pagamentos: {summary['payout_count']} · Impostos: {summary['tax_count']}",
        "",
        "LANÇAMENTOS DE BOUNTY (agrupados pelo minuto UTC)",
        "Horário UTC        | Bounty bruto | Imposto | Líquido",
    ]
    if not summary["payouts"]:
        lines.append("Nenhum pagamento de bounty encontrado nas páginas consultadas.")
    for row in group_payouts_by_minute(summary)[:40]:
        dt = row["minute"].strftime("%d/%m %H:%M")
        lines.append(f"{dt:<17} | {row['gross']:>12,} | {row['tax']:>12,} | {row['net']:>12,}")
    if summary["ess_transfers"]:
        lines += ["", f"ESS ESCROW TRANSFER: {summary['ess_count']} registro(s)"]
        lines.append("Movimentos ESS exibidos separadamente; não são saldo do banco.")
        for item in summary["ess_transfers"][:10]:
            lines.append(f"{item['date']:%d/%m %H:%M} UTC | {item['amount']:,} ISK")
    lines += ["", "ATENÇÃO: 40% ESS e saque configurável continuam estimativas",
              "do Gamelog, não valores confirmados pela Wallet ESI."]
    return "\n".join(lines)
