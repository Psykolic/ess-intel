"""EVE Timer: core.timekeeping."""

from datetime import datetime, timedelta, timezone
import re
from evetimer.config.constants import TOTAL_SECONDS, _TIMESTAMP_RE


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _extract_ts(line):
    m = _TIMESTAMP_RE.search(line)
    if not m: return None
    try: return datetime.strptime(m.group(1), "%Y.%m.%d %H:%M:%S")
    except ValueError: return None


def parse_eve_time(text):
    text = text.strip().replace(",", ".").replace("/", ".")
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = datetime.strptime(text, fmt).time()
            return datetime.combine(_utc_now().date(), t)
        except ValueError: pass
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try: return datetime.strptime(text, fmt)
        except ValueError: pass
    return None


def _resolve_eve_payout_time(value, now_eve):
    """Resolve um payout UTC informado como HH:MM[:SS] ou data/hora completa.

    Ao informar somente o horário, escolhe a ocorrência mais recente até
    ``now_eve``, inclusive na virada do dia UTC. A data explícita não é
    reinterpretada: referências futuras são rejeitadas.
    """
    raw = value.strip()
    parsed = parse_eve_time(raw)
    if parsed is None:
        raise ValueError("Horário inválido. Use HH:MM, HH:MM:SS ou data e hora UTC.")
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", raw):
        parsed = datetime.combine(now_eve.date(), parsed.time())
        if parsed > now_eve:
            parsed -= timedelta(days=1)
    elif parsed > now_eve:
        raise ValueError("O payout informado não pode estar no futuro (UTC).")
    return parsed


def _remaining_from_payout(anchor_ts, now_eve):
    """Segundos restantes no ciclo de 20 minutos, sem deriva por callback."""
    elapsed = (now_eve - anchor_ts).total_seconds()
    if elapsed < 0:
        raise ValueError("A referência do payout não pode ser futura.")
    return TOTAL_SECONDS - (elapsed % TOTAL_SECONDS)

