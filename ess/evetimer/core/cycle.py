"""EVE Timer: core.cycle.

Máquina de estados do ciclo ESS, sem UI e sem rede:

    IDLE  --primeira kill-->  ACTIVE  --prazo vencido-->  WAIT_PAYOUT
      ^                          |                            |
      |                          +--payout confirmado---------+
      |                          |    (kill após payout -> ACTIVE)
      +--------------------------+

O Gamelog fornece a âncora (primeira kill do ciclo); a Wallet ESI confirma
se e quando o payout ocorreu. Nenhum dos dois altera o outro por conta
própria: a decisão é sempre explícita nesta máquina.

Durante a sessão de ratting o vencimento **reinicia** o ciclo (rollover) sem
passar por WAIT_PAYOUT; a confirmação da Wallet, quando chega, só refina a
âncora. WAIT_PAYOUT fica para o fim da sessão (sem kills recentes).
"""

from bisect import bisect_right
from datetime import timedelta

from evetimer.config.constants import IRREGULAR_SECONDS, TOTAL_SECONDS


IDLE = "IDLE"
ACTIVE = "ACTIVE"
WAIT_PAYOUT = "WAIT_PAYOUT"

# Tolerância para reconhecer um ciclo de 20 ou 15 minutos na Wallet.
CYCLE_TOLERANCE_S = 90

# Quanto tempo após o prazo ainda vale a pena esperar a confirmação da Wallet.
# Passado isso, o ciclo é considerado encerrado e o timer volta para IDLE.
WAIT_GRACE_S = 600


def classify_interval(seconds):
    """Classifica um intervalo de payouts como 900 s, 1200 s ou desconhecido."""
    if seconds is None: return None
    try: value = float(seconds)
    except (TypeError, ValueError): return None
    if abs(value - IRREGULAR_SECONDS) <= CYCLE_TOLERANCE_S:
        return IRREGULAR_SECONDS
    if abs(value - TOTAL_SECONDS) <= CYCLE_TOLERANCE_S:
        return TOTAL_SECONDS
    return None


def predict_cycle(intervals):
    """Previsão conservadora: 15 min só após dois ciclos de ~15 min seguidos."""
    recent = [classify_interval(value) for value in list(intervals)[-2:]]
    if len(recent) == 2 and recent[0] == IRREGULAR_SECONDS \
            and recent[1] == IRREGULAR_SECONDS:
        return IRREGULAR_SECONDS
    return TOTAL_SECONDS


def intervals_between(payouts):
    return [(later - earlier).total_seconds()
            for earlier, later in zip(payouts, payouts[1:])]


def first_after(stamps, reference):
    """Primeiro timestamp estritamente posterior a ``reference``."""
    if reference is None or not stamps: return None
    index = bisect_right(stamps, reference)
    return stamps[index] if index < len(stamps) else None


def plan_from_kill(kill, now, cycle_seconds=TOTAL_SECONDS, grace_s=WAIT_GRACE_S):
    """Plano a partir da primeira kill: ``(fase, prazo)``."""
    try: cycle = int(cycle_seconds)
    except (TypeError, ValueError): cycle = TOTAL_SECONDS
    if cycle not in (TOTAL_SECONDS, IRREGULAR_SECONDS): cycle = TOTAL_SECONDS
    deadline = kill + timedelta(seconds=cycle)
    if deadline > now:
        return ACTIVE, deadline
    if (now - deadline).total_seconds() <= grace_s:
        return WAIT_PAYOUT, deadline
    return IDLE, None


def plan_from_payout(payout_ts, kills, now, cycle_seconds=TOTAL_SECONDS,
                     grace_s=WAIT_GRACE_S):
    """Plano do ciclo que começa depois de ``payout_ts``.

    Retorna ``(fase, ancora, prazo)``:

    - sem payout ou sem kill posterior -> ``IDLE``;
    - kill posterior com prazo no futuro -> ``ACTIVE``;
    - kill posterior com prazo vencido há pouco (payout não registrado) ->
      ``WAIT_PAYOUT``;
    - kill posterior com prazo vencido há muito tempo -> ``IDLE``.
    """
    first = first_after(kills, payout_ts)
    if first is None:
        return IDLE, None, None
    phase, deadline = plan_from_kill(first, now, cycle_seconds, grace_s)
    return phase, first, deadline
