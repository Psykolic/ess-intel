"""Dados do dashboard sem toolkit (ESS-Intel, F3).

O dashboard Tk fazia tudo dentro de ``show_dashboard_dialog``: a coleta numa
thread (``worker``) e as contas na hora de pintar (``display``). Aqui as duas
metades viram funções puras, para a janela Qt (e testes) usarem as mesmas
regras sem reescrever fórmula:

- ``collect(...)`` — membros da Fleet (só personagens autorizados na ESI),
  estatísticas do Gamelog (arquivo atual ou índice histórico) e Wallet ESI.
  Lenta: rodar fora da thread da interface.
- ``summarize_dashboard(raw)`` — cartões, tabela por personagem, barras por 20 min e
  textos de status, tudo calculado pelos helpers que o Tk já usava.

Regra de negócio: a Wallet ESI é observacional. O cartão "Payout confirmado
(ESI)" e a coluna Payout ESI só leem a Wallet, nunca ``total_isk`` do Gamelog.
"""

from __future__ import annotations

from datetime import timedelta

from evetimer.config.constants import TOTAL_SECONDS, WINDOW_OPTIONS
from evetimer.config.storage import _load_config
from evetimer.core.metrics import _aggregate_fleet, daily_summary
from evetimer.core.timekeeping import _utc_now
from evetimer.services import history
from evetimer.services.analytics import build_dashboard, dados_parados
from evetimer.services.economy import ESS_WITHDRAWAL_RATE, PAYOUT_NET_RATE, calculate_ess_economy
from evetimer.services.esi_fleet_wallet import (
    collect_fleet_wallet,
    fetch_member_wallet,
    summarize_fleet_wallet,
)
from evetimer.services.fleet import esi_fleet_members
from evetimer.services.gamelogs import find_gamelog_dir
from evetimer.services.dashboard_text import (
    member_table_rows,
    missing_logs_notice,
    peak_per_minute,
    wallet_card,
)

DEFAULT_CLIENT_ID = "34764108f2474609805f8b335740671f"
DEFAULT_HOURS = 24
BIN_SECONDS = TOTAL_SECONDS          # barras de 20 min (duração do ciclo ESS)
MAX_BINS = 72


def _net(value):
    """Valor bruto do Gamelog convertido no payout líquido (54%) para exibição."""
    return float(value or 0) * float(PAYOUT_NET_RATE)


def _compact_number(value):
    value = float(value or 0)
    for scale, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= scale:
            return f"{value / scale:.2f} {suffix}"
    return f"{value:,.0f}".replace(",", ".")


def _wallet_window_since(hours, window_since, stats_list, now=None):
    """Início da janela Wallet sem confundir Sessão com todo o Journal."""
    if hours != 0:
        return window_since
    session_starts = [s.get('session_start') for s in stats_list
                      if s.get('session_start')]
    if session_starts:
        return min(session_starts)
    # Sem atividade no Gamelog não existe sessão a totalizar. Uma janela que
    # começa agora retorna zero sem marcar uma Wallet saudável como indisponível.
    return _utc_now() if now is None else now


def saved_hours(cfg=None):
    """Período salvo (``dashboard_hours``) se for uma opção válida; senão 24 h."""
    cfg = _load_config() if cfg is None else cfg
    value = cfg.get("dashboard_hours", DEFAULT_HOURS)
    return value if value in [option[0] for option in WINDOW_OPTIONS] else DEFAULT_HOURS


def _live_stats(members, since):
    stats_list = []
    for m in members:
        if m.get('log_file') and not m.get('missing'):
            try:
                s = build_dashboard(m['log_file'], char=m['name'],
                                    self_name=m['name'], since=since)
                s['name'] = m['name']
                s['character_id'] = m['character_id']
                stats_list.append(s)
            except Exception as exc:
                stats_list.append({'name': m['name'], 'character_id': m['character_id'],
                                   'error': str(exc), 'total_isk': 0})
        else:
            stats_list.append({'name': m['name'], 'character_id': m['character_id'],
                               'error': 'log não encontrado', 'total_isk': 0})
    return stats_list


def _history_stats(members, since, index, progress):
    index = index or history.load_index()
    if progress is not None:
        progress.update(done=0, total=len(index.get('files') or {}))
    try:
        index, info = history.update_index(find_gamelog_dir(), index, progress=progress)
    except Exception as exc:
        stats = [{'name': m['name'], 'character_id': m['character_id'],
                  'error': f'índice indisponível: {exc}', 'total_isk': 0} for m in members]
        return stats, index, None
    return history.fleet_history(index, members, since), index, info


def collect(hours, active_name=None, active_log=None, *, index=None, progress=None,
            members=None, fetcher=fetch_member_wallet, now=None):
    """Coleta tudo o que o dashboard mostra (lento: fora da thread da interface)."""
    now = _utc_now() if now is None else now
    members = esi_fleet_members(active_name=active_name, active_log=active_log) \
        if members is None else members
    since = now - timedelta(hours=hours) if hours > 0 else None
    history_mode = history.use_history(hours)
    info = None
    if history_mode:
        stats, index, info = _history_stats(members, since, index, progress)
    else:
        stats = _live_stats(members, since)
    since_wallet = _wallet_window_since(hours, since, stats, now=now)
    client_id = str(_load_config().get("esi_client_id", DEFAULT_CLIENT_ID)).strip()
    wallets = collect_fleet_wallet(client_id, members, since_wallet, fetcher=fetcher) \
        if members else {}
    return {"hours": hours, "since": since, "now": now, "members": members,
            "stats": stats, "wallets": wallets, "history": history_mode,
            "index": index, "index_info": info}


def cycle_bins(valid, start, end, bin_seconds=BIN_SECONDS, max_bins=MAX_BINS):
    """ISK líquido da Fleet em fatias de ``bin_seconds`` terminando em ``end``.

    Usa os buckets por minuto do Gamelog (``bounty_isk_per_minute``) e, no
    histórico, os horários (``hour_isk``). A última fatia é a em andamento.
    Devolve ``[(início, isk_líquido, em_andamento)]`` do mais antigo ao atual.
    """
    if start is None or end is None or end <= start:
        return []
    buckets = {}
    for member in valid:
        source = member.get("bounty_isk_per_minute") or member.get("hour_isk") or {}
        for stamp, isk in source.items():
            buckets[stamp] = buckets.get(stamp, 0) + (isk or 0)
    total = int((end - start).total_seconds() // bin_seconds) + 1
    count = max(1, min(max_bins, total))
    first = end - timedelta(seconds=bin_seconds * count)
    bins = [0.0] * count
    for stamp, isk in buckets.items():
        if stamp is None or stamp < first or stamp > end:
            continue
        slot = min(count - 1, int((stamp - first).total_seconds() // bin_seconds))
        bins[slot] += _net(isk)
    return [(first + timedelta(seconds=bin_seconds * i), value, i == count - 1)
            for i, value in enumerate(bins)]


def status_line(raw, now=None):
    """Texto de rodapé igual ao do Tk (atualização, índice, ESI)."""
    now = raw.get("now") if now is None else now
    members, stats, wallets = raw["members"], raw["stats"], raw["wallets"]
    info = raw.get("index_info")
    if raw.get("history") and info:
        return (f"Atualizado {now:%H:%M:%S} UTC · histórico {int(raw['hours'] // 24)}d: "
                f"{info['total']} arquivos ({info['skipped']} fora da janela) · "
                f"{info['scanned']} relido(s) em {info['seconds']:.1f}s · {len(members)} ESI")
    errors = sum(bool(item.get('error')) for item in stats)
    unavailable = summarize_fleet_wallet(members, wallets)['unavailable']
    return (f"Atualizado {now:%H:%M:%S} UTC · {len(members)} ESI · {errors} sem Gamelog · "
            f"{unavailable} ESI indisponível")


def summarize_dashboard(raw, withdrawal_rate=float(ESS_WITHDRAWAL_RATE)):
    """Tudo o que a tela pinta, a partir do resultado de ``collect``."""
    members, stats, wallets = raw["members"], raw["stats"], raw["wallets"]
    since, now = raw.get("since"), raw.get("now") or _utc_now()
    valid = [s for s in stats if not s.get('error')]
    observed = summarize_fleet_wallet(members, wallets)
    out = {"empty": not members, "valid": valid, "observed": observed,
           "logs_notice": missing_logs_notice([m['name'] for m in members if m.get('missing')]),
           "daily": daily_summary(stats), "status": status_line(raw, now)}
    wallet_value, wallet_sub = wallet_card(observed, _compact_number)
    cards = {"wallet": (wallet_value, wallet_sub)}
    if valid:
        agg = _aggregate_fleet(valid)
        eco = calculate_ess_economy(agg["total_isk"], withdrawal_rate)
        peak, unit = peak_per_minute(valid)
        out["summary"] = {"eco": eco, "kills": agg["kills"],
                          "net_per_min": _net(agg["isk_per_min"]),
                          "net_peak": _net(peak), "peak_unit": unit}
        cards["received"] = (_compact_number(eco['payout_net']),
                             f"{agg['members']} membro(s) · 54% do bounty bruto")
        cards["rate"] = (_compact_number(_net(agg['isk_per_hour'])),
                         "média líquida por hora de log")
        cards["ess"] = (_compact_number(eco["ess_accrued"]),
                        f"40% do bounty · saque 70%: {_compact_number(eco['ess_withdrawal'])}")
        out["rows"], out["fleet_row"] = member_table_rows(valid, wallets, agg, observed, _net)
        if since is not None:
            start, end = since, now
        else:
            starts = [s['session_start'] for s in valid if s.get('session_start')]
            ends = [s['session_end'] for s in valid if s.get('session_end')]
            start, end = (min(starts) if starts else None), (max(ends) if ends else None)
        out["bins"] = cycle_bins(valid, start, end)
    else:
        out["summary"] = None
        for key in ("received", "rate", "ess"):
            cards[key] = ("—", "sem dados")
        out["rows"], out["fleet_row"], out["bins"] = [], None, []
    out["cards"] = cards
    last = [s.get('session_end') for s in stats if s.get('session_end')]
    out["idle"] = dados_parados(now, max(last) if last else None, limite_min=20)
    return out
