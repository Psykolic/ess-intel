"""EVE Timer: core.timekeeping."""

from datetime import datetime, timezone
from evetimer.config.constants import TOTAL_SECONDS, _TIMESTAMP_RE


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _extract_ts(line):
    m = _TIMESTAMP_RE.search(line)
    if not m: return None
    try: return datetime.strptime(m.group(1), "%Y.%m.%d %H:%M:%S")
    except ValueError: return None


def _remaining_from_payout(anchor_ts, now_eve):
    """Segundos restantes no ciclo de 20 minutos, sem deriva por callback."""
    elapsed = (now_eve - anchor_ts).total_seconds()
    if elapsed < 0:
        raise ValueError("A referência do payout não pode ser futura.")
    return TOTAL_SECONDS - (elapsed % TOTAL_SECONDS)
