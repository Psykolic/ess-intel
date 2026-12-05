"""EVE Timer: core.session.

Regras puras para retomar um ciclo depois de fechar e reabrir o aplicativo.
Nenhuma dependência de interface: o prazo salvo em UTC é a fonte da verdade.
"""

from datetime import timedelta

from evetimer.config.constants import (IRREGULAR_SECONDS, STALE_SESSION_SECONDS,
                                       TOTAL_SECONDS)
from evetimer.core.cycle import ACTIVE, IDLE, plan_from_kill, plan_from_payout


# Um estado mais antigo que isto é descartado: o app precisa ter sido fechado
# há pouco tempo para a fase salva ainda valer como retomada.
RESUME_RECENT_S = 20 * 60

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
                        saved_at=None, max_age_s=RESUME_RECENT_S):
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


def startup_plan(state, now_utc, run, last_payout=None):
    """Decide como o aplicativo abre, sem Tk e sem inventar payout.

    Retorna ``(origem, fase, prazo_utc, ancora)``:

    - ``retomado``: estado ACTIVE salvo há no máximo ``RESUME_RECENT_S``;
    - ``gamelog``: última kill da sessão dentro de ``STALE_SESSION_SECONDS``
      (o jogador está ratando agora), mesmo sem estado salvo;
    - ``parado``: nenhum dos dois; espera a primeira kill.

    No caso ``gamelog`` a âncora é a primeira kill depois de ``last_payout``
    (quando ele é posterior ao início do run); sem payout, é a primeira kill do
    run. Prazos vencidos avançam em passos de 20 minutos, como na retomada.
    """
    if state and now_utc is not None:
        phase = state.get("phase") or ACTIVE
        saved_at = state.get("saved_at")
        recent = (saved_at is not None
                  and (now_utc - saved_at).total_seconds() <= RESUME_RECENT_S)
        if phase == ACTIVE and recent:
            if state.get("running"):
                result = remaining_on_resume(
                    state.get("deadline_utc"), now_utc,
                    state.get("cycle_seconds"), saved_at,
                    max_age_s=RESUME_RECENT_S)
                if result is not None:
                    left, _cycle = result
                    return ("retomado", ACTIVE,
                            now_utc + timedelta(seconds=left),
                            state.get("anchor"))
            else:
                paused_left = state.get("paused_left")
                if paused_left is not None:
                    return ("retomado", ACTIVE,
                            now_utc + timedelta(seconds=float(paused_left)),
                            state.get("anchor"))

    stamps = sorted(stamp for stamp in (run or []) if stamp is not None)
    if stamps and now_utc is not None:
        if (now_utc - stamps[-1]).total_seconds() <= STALE_SESSION_SECONDS:
            anchor = stamps[0]
            deadline = None
            if last_payout is not None and last_payout > anchor:
                _phase, payout_anchor, payout_deadline = plan_from_payout(
                    last_payout, stamps, now_utc)
                if payout_anchor is None:
                    # Payout depois das kills e nenhuma kill desde então: o
                    # próximo ciclo começa na próxima kill.
                    return ("parado", IDLE, None, None)
                anchor, deadline = payout_anchor, payout_deadline
            if deadline is None:
                _phase, deadline = plan_from_kill(anchor, now_utc)
            if deadline is None:
                deadline = anchor + timedelta(seconds=TOTAL_SECONDS)
            result = remaining_on_resume(deadline, now_utc)
            if result is not None:
                left, _cycle = result
                return ("gamelog", ACTIVE,
                        now_utc + timedelta(seconds=left), anchor)

    return ("parado", IDLE, None, None)
