"""EVE Timer: services.esi_payouts.

Timeline de payouts reais (``bounty_prizes``) a partir da Wallet ESI.
É a única fonte que confirma se e quando o payout aconteceu; o Gamelog
fornece apenas a âncora (primeira kill do ciclo).
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation

from evetimer.core.cycle import intervals_between, predict_cycle
from evetimer.services.esi_auth import list_characters
from evetimer.services.esi_wallet import get_wallet_journal


PAYOUT_REF = "bounty_prizes"


def _parse_date(value):
    if not isinstance(value, str) or not value: return None
    try:
        return datetime.fromisoformat(
            value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def character_id_for(name):
    """ID ESI do personagem autorizado, comparando pelo nome do Gamelog."""
    if not name: return None
    key = name.strip().lower()
    for entry in list_characters():
        if entry["name"].strip().lower() == key:
            return int(entry["character_id"])
    return None


def _payout_stamps(rows):
    stamps = []
    for row in rows:
        if not isinstance(row, dict) or row.get("ref_type") != PAYOUT_REF:
            continue
        ts = _parse_date(row.get("date"))
        if ts is not None: stamps.append(ts)
    stamps.sort()
    return stamps


def _payout_amount(rows, stamp):
    """Valor exato do bounty em ``stamp``; ``None`` se ausente/inválido."""
    if stamp is None: return None
    for row in rows:
        if not isinstance(row, dict) or row.get("ref_type") != PAYOUT_REF:
            continue
        if _parse_date(row.get("date")) != stamp: continue
        try:
            amount = Decimal(str(row.get("amount")))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if amount.is_finite(): return amount
    return None


def payout_times(client_id, character_id, force=False):
    data = get_wallet_journal(client_id, character_id, force=force)
    return _payout_stamps(data.get("rows", []))


def summarize(client_id, character_id, force=False):
    """Resumo da Wallet para o timer.

    ``cycle_seconds`` é a previsão para o próximo ciclo (1200 por padrão,
    900 apenas após dois ciclos de 15 min seguidos).
    """
    data = get_wallet_journal(client_id, character_id, force=force)
    times = _payout_stamps(data.get("rows", []))
    intervals = intervals_between(times)
    return {
        # Idade do dado: o ESI declara quando gerou (Last-Modified) e quando
        # vira o cache (Expires). O timer usa isso para nao parecer travado.
        "data_at": data.get("last_modified"),
        "refresh_at": data.get("expires"),
        "payouts": times,
        "count": len(times),
        "last": times[-1] if times else None,
        "previous": times[-2] if len(times) > 1 else None,
        "last_amount": _payout_amount(data.get("rows", []),
                                      times[-1] if times else None),
        "interval_s": intervals[-1] if intervals else None,
        "cycle_seconds": predict_cycle(intervals),
    }
