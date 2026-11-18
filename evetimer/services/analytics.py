"""EVE Timer: services.analytics."""

import os
from datetime import datetime
from evetimer.config.constants import TOTAL_SECONDS, _BOUNTY_ISK_RE, _DEALT_RE, _NAMED_OFFICERS, _TAKEN_RE
from evetimer.core.metrics import _count_all_bursts, _is_npc
from evetimer.core.timekeeping import _extract_ts
from evetimer.services.payouts import _load_payouts
from evetimer.services.economy import calculate_ess_economy


def dados_parados(agora, ultimo_evento, limite_min=20):
    """Indica se o app está sem eventos há mais que o limite.

    Devolve {"parado": bool, "minutos": int|None, "mensagem": str}.

    Trata ``datetime`` com ou sem tz.
    """
    if ultimo_evento is None:
        return {"parado": False, "minutos": None, "mensagem": "Sem dados ainda."}

    # Normalizar ambos a "naive" para comparacao segura
    if getattr(ultimo_evento, "tzinfo", None) is not None:
        agora = agora.replace(tzinfo=None)
        ultimo_evento = ultimo_evento.replace(tzinfo=None)
    if getattr(agora, "tzinfo", None) is not None:
        ultimo_evento = ultimo_evento.replace(tzinfo=None)
        agora = agora.replace(tzinfo=None)

    delta_min = (agora - ultimo_evento).total_seconds() / 60
    minutos = max(0, int(delta_min))

    parado = minutos > limite_min

    if parado:
        mensagem = f"Sem eventos há {minutos} min."
    else:
        mensagem = f"Dados atualizados há {minutos} min."

    return {"parado": parado, "minutos": minutos, "mensagem": mensagem}


def build_dashboard(log_file, payouts=None, char=None, self_name=None, since=None):
    stats = {
        'log_file': log_file, 'error': None,
        'session_start': None, 'session_end': None, 'duration_s': 0,
        'total_isk': 0, 'bounty_entries': 0,
        'bounty_timestamps': [], 'bounty_events': [], 'bounty_seconds': 0,
        'bounty_isk_per_minute': {},
        'biggest_bounty': None, 'isk_per_min': 0.0, 'isk_per_hour': 0.0,
        'damage_dealt': 0, 'damage_taken': 0,
        'hits_dealt': 0, 'hits_taken': 0,
        'enemies': {}, 'named_engaged': [], 'bursts': [],
        'cycle_count': 0, 'payouts_recent': [], 'payouts_total': 0,
        'since': since,
        'economy': calculate_ess_economy(0),
    }
    if not log_file or not os.path.isfile(log_file):
        stats['error'] = 'Gamelog não encontrado'
        return stats
    try:
        with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                ts = _extract_ts(line)
                if ts is None: continue
                if since is not None and ts < since: continue
                if stats['session_start'] is None or ts < stats['session_start']: stats['session_start'] = ts
                if stats['session_end'] is None or ts > stats['session_end']: stats['session_end'] = ts
                if '(bounty)' in line:
                    m = _BOUNTY_ISK_RE.search(line)
                    if not m: continue
                    try: isk = int(m.group(1).replace('.', ''))
                    except ValueError: continue
                    stats['total_isk'] += isk
                    stats['bounty_entries'] += 1
                    stats['bounty_timestamps'].append(ts)
                    minute = ts.replace(second=0, microsecond=0)
                    stats['bounty_isk_per_minute'][minute] = (stats['bounty_isk_per_minute'].get(minute, 0) + isk)
                    if (stats['biggest_bounty'] is None
                            or isk > stats['biggest_bounty'][0]):
                        stats['biggest_bounty'] = (isk, ts)
                elif '(combat)' in line:
                    if '0xff00ffff' in line:
                        m = _DEALT_RE.search(line)
                        if m:
                            dmg = int(m.group(1)); target = m.group(2).strip()
                            stats['damage_dealt'] += dmg
                            stats['hits_dealt'] += 1
                            if _is_npc(target):
                                if (self_name and target.lower() == self_name.lower()): continue
                                e = stats['enemies'].setdefault(target, {'damage': 0, 'hits': 0})
                                e['damage'] += dmg; e['hits'] += 1
                    elif '0xffcc0000' in line:
                        m = _TAKEN_RE.search(line)
                        if m:
                            stats['damage_taken'] += int(m.group(1))
                            stats['hits_taken'] += 1
    except OSError as exc:
        stats['error'] = f'Erro ao ler log: {exc}'
        return stats

    stats['economy'] = calculate_ess_economy(stats['total_isk'])

    if stats['session_start'] is None:
        stats['error'] = 'Sem atividade no período'
        return stats

    dur = (stats['session_end'] - stats['session_start']).total_seconds()
    stats['duration_s'] = int(dur)
    if dur > 0:
        stats['isk_per_min'] = stats['total_isk'] / (dur / 60)
        stats['isk_per_hour'] = stats['total_isk'] / (dur / 3600)
        stats['cycle_count'] = int(dur // TOTAL_SECONDS)

    if stats['bounty_timestamps']:
        stats['bounty_timestamps'].sort()
        stats['bounty_seconds'] = len({ts.replace(microsecond=0)
                                       for ts in stats['bounty_timestamps']})
        events, cur_start, cur_entries = [], stats['bounty_timestamps'][0], 1
        for t in stats['bounty_timestamps'][1:]:
            if (t - cur_start).total_seconds() <= 2.0: cur_entries += 1
            else:
                events.append({'start': cur_start, 'entries': cur_entries})
                cur_start, cur_entries = t, 1
        events.append({'start': cur_start, 'entries': cur_entries})
        stats['bounty_events'] = events

    stats['named_engaged'] = [n for n in stats['enemies']
                              if any(k in n for k in _NAMED_OFFICERS)]
    stats['bursts'] = _count_all_bursts(stats['bounty_timestamps'])

    if payouts is None: payouts = _load_payouts()
    if char:
        key = char.lower()
        payouts = [p for p in payouts
                   if not p.get('char') or p['char'].lower() == key]
    stats['payouts_total'] = len(payouts)
    stats['payouts_recent'] = payouts[-10:]
    return stats

