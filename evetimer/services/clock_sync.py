"""EVE Timer: services.clock_sync.

Calibração opcional do relógio UTC do PC contra o cabeçalho HTTP ``Date``
do ESI. O timer continua preferindo o relógio do Gamelog em modo automático;
esta calibração só corrige o relógio do PC quando ele é usado como fallback.
"""

import email.utils
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from evetimer.core.timekeeping import _utc_now


ESI_STATUS_URL = "https://esi.evetech.net/latest/status/"
_USER_AGENT = "EssSoftware-EVETimer/1.1 (clock calibration)"


def _parse_http_date(value):
    if not value: return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None: return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def offset_from_server_time(server_dt, pc_mid_utc):
    """Diferença ``servidor - PC`` em segundos (positiva = PC atrasado)."""
    if server_dt is None or pc_mid_utc is None: return None
    if pc_mid_utc.tzinfo is None:
        pc_mid_utc = pc_mid_utc.replace(tzinfo=timezone.utc)
    return (server_dt - pc_mid_utc).total_seconds()


def measure_esi_clock_offset(samples=3, timeout=4.0, url=ESI_STATUS_URL):
    """Mede o desvio do relógio e devolve ``(offset_s, rtt_s)``.

    Faz algumas amostras e usa a de menor RTT, que é a menos contaminada
    pela latência da rede. Levanta ``RuntimeError`` se nenhuma funcionar.
    """
    best = None
    last_error = None
    for _ in range(max(1, int(samples))):
        started = time.perf_counter()
        pc_before = _utc_now()
        try:
            request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                header = response.headers.get("Date")
        except Exception as exc:
            last_error = exc
            continue
        rtt = time.perf_counter() - started
        server_dt = _parse_http_date(header)
        if server_dt is None:
            last_error = ValueError("resposta sem cabeçalho Date válido")
            continue
        pc_mid = pc_before + timedelta(seconds=rtt / 2.0)
        offset = offset_from_server_time(server_dt, pc_mid)
        if offset is None: continue
        if best is None or rtt < best[1]:
            best = (offset, rtt)
    if best is None:
        raise RuntimeError(str(last_error or "calibração indisponível"))
    return best
