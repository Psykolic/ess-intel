"""EVE Timer: ui.theme."""

from evetimer.config.constants import ALERT_AT, TOTAL_SECONDS
from evetimer.config.theme import TEMA


def _timer_color(remaining):
    if remaining > int(TOTAL_SECONDS * 0.75): return TEMA["fg_normal"]
    if remaining > int(TOTAL_SECONDS * 0.5): return TEMA["fg_warn"]
    if remaining > ALERT_AT: return TEMA["fg_orange"]
    return TEMA["fg_alerta"]

