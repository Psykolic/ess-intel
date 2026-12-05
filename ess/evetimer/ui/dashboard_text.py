"""Compatibilidade: os textos do dashboard moraram aqui até a F3 do ESS-Intel.

Agora vivem em ``evetimer.services.dashboard_text`` (sem toolkit, usados pelo
Tk e pelo Qt). Este módulo só reexporta.
"""

from evetimer.services.dashboard_text import (  # noqa: F401
    DETAIL_TABS,
    damage_items,
    detail_tab_for,
    ess_tooltip,
    member_table_rows,
    missing_logs_notice,
    peak_per_minute,
    rate_tooltip,
    received_tooltip,
    wallet_card,
)
