"""EVE Timer: core.session.

Regras puras para retomar um ciclo depois de fechar e reabrir o aplicativo.
Nenhuma dependência de interface: o prazo salvo em UTC é a fonte da verdade.
"""

from evetimer.config.constants import IRREGULAR_SECONDS, TOTAL_SECONDS


# Um estado mais antigo que isto é descartado: depois de tantos ciclos a fase
# continua matematicamente válida, mas já não é uma retomada confiável.
RESUME_MAX_AGE_S = 48 * 60 * 60

# O prazo salvo nunca deve estar mais longe que um ciclo (+ margem). Valores
# maiores indicam relógio alterado para trás ou arquivo adulterado.
RESUME_MAX_FUTURE_S = TOTAL_SECONDS + 300


def valid_cycle(cycle_seconds):
    """Normaliza a duração do ciclo para 20 ou 15 minutos."""
    try:
        cycle = int(cycle_seconds)
    except (TypeError, ValueError):
        return TOTAL_SECONDS
    return cycle if cycle in (TOTAL_SECONDS, IRREGULAR_SECONDS) else TOTAL_SECONDS


def remaining_on_resume(deadline_utc, now_utc, cycle_seconds=TOTAL_SECONDS,
                        saved_at=None, max_age_s=RESUME_MAX_AGE_S):
    """Retorna ``(segundos_restantes, ciclo)`` ou ``None`` se não for seguro.

    Cada ciclo vencido avança o prazo em 20 minutos, exatamente como
    ``TimerCycleMixin._tick``. Um ciclo excepcional de 15 minutos pendente é
    concluído primeiro; os ciclos seguintes voltam a 20 minutos.
    """
    if deadline_utc is None or now_utc is None:
        return None
    if saved_at is not None and (now_utc - saved_at).total_seconds() > max_age_s:
        return None
    cycle = valid_cycle(cycle_seconds)
    left = (deadline_utc - now_utc).total_seconds()
    if left > RESUME_MAX_FUTURE_S:
        return None
    if left <= 0:
        if cycle != TOTAL_SECONDS:
            cycle = TOTAL_SECONDS
            left += cycle
        while left <= 0:
            left += TOTAL_SECONDS
    return left, cycle
