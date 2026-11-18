"""EVE Timer: core.metrics."""


def character_ranking(stats_list):
    """Ordena os personagens por ISK/hora (maior primeiro).

    Ignora entradas com ``error`` preenchido e nomes vazios.
    Retorna uma lista de dicionários com as chaves:
        name, isk_per_hour, cycles, uptime_s, total_isk.

    O ``cycles`` vem de ``cycle_count`` e ``uptime_s`` de ``duration_s``.
    Empates em ``isk_per_hour`` são desempatados por ``name`` (crescente).
    A função é pura: não altera os dicionários recebidos.
    """
    # Filtra entradas inválidas (error preenchido ou nome vazio)
    valid = [
        s for s in stats_list
        if not s.get('error') and s.get('name', '').strip()
    ]

    # Constrói a lista de ranking (cópia, não modifica os originais)
    result = []
    for s in valid:
        result.append({
            'name': s['name'],
            'isk_per_hour': s.get('isk_per_hour', 0),
            'cycles': s.get('cycle_count', 0),
            'uptime_s': s.get('duration_s', 0),
            'total_isk': int(s.get('total_isk', 0) or 0),
        })

    # Ordena por isk_per_hour decrescente, depois por name crescente
    result.sort(key=lambda r: (-r['isk_per_hour'], r['name'].lower()))
    return result

from datetime import datetime, timezone
import time

from evetimer.config.constants import BURST_GAP_S, BURST_MIN_WAVES, BURST_WAVE_GAP_S, BURST_WINDOW_S


def wallet_age_line(data_at, refresh_at, now=None):
    """Idade do dado da Wallet (sempre em UTC), ou ``None`` sem carimbo.

    O ESI declara quando gerou o dado (``Last-Modified``) e quando o cache vira
    (``Expires``). Mostrar os dois responde "a Wallet parou?" sem request extra.
    """
    if not data_at:
        return None
    now = time.time() if now is None else now
    generated = datetime.fromtimestamp(data_at, timezone.utc)
    age_min = max(0, int((now - data_at) // 60))
    line = f"Wallet: dados de {generated:%H:%M} UTC ({age_min} min atrás)"
    if refresh_at and refresh_at > now:
        upcoming = datetime.fromtimestamp(refresh_at, timezone.utc)
        line += f" · ESI atualiza ~{upcoming:%H:%M} UTC"
    return line


def _fmt_isk(v):
    return f"{int(round(v)):,}".replace(',', '.')


def _fmt_duration(seconds):
    s = int(seconds); h, r = divmod(s, 3600); m, sec = divmod(r, 60)
    if h: return f"{h}h{m:02d}m"
    if m: return f"{m}m{sec:02d}s"
    return f"{sec}s"


def _is_npc(name):
    return '[' not in name and '(' not in name


def _count_all_bursts(ts_list):
    if not ts_list or len(ts_list) < BURST_MIN_WAVES: return []
    waves = [ts_list[0]]
    for t in ts_list[1:]:
        if (t - waves[-1]).total_seconds() > BURST_WAVE_GAP_S: waves.append(t)
    if len(waves) < BURST_MIN_WAVES: return []
    bursts, i = [], 0
    while i < len(waves):
        cur = [waves[i]]
        for j in range(i + 1, len(waves)):
            if (waves[j] - cur[-1]).total_seconds() > BURST_GAP_S: break
            if (waves[j] - cur[0]).total_seconds() > BURST_WINDOW_S: break
            cur.append(waves[j])
        if len(cur) >= BURST_MIN_WAVES:
            bursts.append({"start": cur[0], "end": cur[-1],
                           "waves": len(cur),
                           "duration_s": int((cur[-1] - cur[0]).total_seconds())})
            i += len(cur)
        else:
            i += 1
    return bursts


def _aggregate_fleet(stats_list):
    valid = [s for s in stats_list if not s.get('error')]
    if not valid:
        return {'members': 0, 'total_isk': 0, 'bounty_entries': 0,
                'damage_dealt': 0, 'damage_taken': 0,
                'hits_dealt': 0, 'hits_taken': 0,
                'duration_s': 0, 'isk_per_min': 0, 'isk_per_hour': 0,
                'kills': 0}
    agg = {
        'members': len(valid),
        'total_isk': sum(int(s.get('total_isk', 0) or 0) for s in valid),
        'bounty_entries': sum(int(s.get('bounty_entries', 0) or 0) for s in valid),
        'damage_dealt': sum(int(s.get('damage_dealt', 0) or 0) for s in valid),
        'damage_taken': sum(int(s.get('damage_taken', 0) or 0) for s in valid),
        'hits_dealt': sum(int(s.get('hits_dealt', 0) or 0) for s in valid),
        'hits_taken': sum(int(s.get('hits_taken', 0) or 0) for s in valid),
        'kills': sum(int(s.get('kill_events', len(s.get('bounty_events') or [])) or 0)
                     for s in valid),
    }
    agg['isk_per_min'] = agg['isk_per_hour'] = 0.0
    durations = [s.get('duration_s', 0) for s in valid if (s.get('duration_s') or 0) > 0]
    agg['duration_s'] = max(durations) if durations else 0
    if agg['duration_s'] > 0:
        agg['isk_per_min'] = agg['total_isk'] / (agg['duration_s'] / 60)
        agg['isk_per_hour'] = agg['total_isk'] / (agg['duration_s'] / 3600)
    return agg


def _format_character_section(s):
    L = []
    if s.get('error'):
        L.append(f"⚠ {s['error']}")
        return L
    if s.get('session_start'):
        L.append(f"Sessão:   {s['session_start']:%Y-%m-%d %H:%M:%S} → "
                 f"{s['session_end']:%H:%M:%S}")
        L.append(f"Duração:  {_fmt_duration(s.get('duration_s', 0))}  "
                 f"({s.get('cycle_count', 0)} ciclo(s) de 20 min)")
    L.append("")
    L.append("💰 RENDA")
    L.append("─" * 56)
    L.append(f"Total:         {_fmt_isk(s.get('total_isk', 0))} ISK")
    if s.get('isk_per_min'):
        L.append(f"ISK/min:       {_fmt_isk(s['isk_per_min'])}")
        L.append(f"ISK/hora:      {_fmt_isk(s.get('isk_per_hour', 0))}")
    if s.get('biggest_bounty'):
        v, ts = s['biggest_bounty']
        L.append(f"Maior bounty:  {_fmt_isk(v)} ISK ({ts:%H:%M:%S})")
    L.append(f"Entradas:      {s.get('bounty_entries', 0)}")
    L.append(f"Eventos kill:  {len(s.get('bounty_events', []))}")
    L.append(f"Seg c/ bounty: {s.get('bounty_seconds', 0)}")
    L.append("")
    L.append("⚔ COMBATE")
    L.append("─" * 56)
    L.append(f"Dano causado:  {_fmt_isk(s.get('damage_dealt', 0))}")
    L.append(f"Dano recebido: {_fmt_isk(s.get('damage_taken', 0))}")
    L.append(f"Acertos:       {s.get('hits_dealt', 0)} / {s.get('hits_taken', 0)}")
    L.append(f"Tipos de alvo: {len(s.get('enemies', {}))}")
    if s.get('enemies'):
        L.append("")
        L.append("Top 5 alvos:")
        top = sorted(s['enemies'].items(), key=lambda kv: -kv[1]['damage'])[:5]
        for name, d in top:
            L.append(f"  {name}")
            L.append(f"    {_fmt_isk(d['damage'])} · {d['hits']} hits")
    if s.get('named_engaged'):
        L.append("")
        L.append("⚠ Oficiais nomeados:")
        for n in s['named_engaged']:
            L.append(f"  • {n}")
    if s.get('bursts'):
        L.append("")
        L.append(f"⚠ Bursts ({len(s['bursts'])}):")
        for b in s['bursts'][-3:]:
            L.append(f"  • {b['waves']}w/{b['duration_s']}s em {b['start']:%H:%M:%S}")
    return L


def daily_summary(stats_list):
    """Resume o dia em uma linha curta, em português."""
    if not stats_list:
        return "Hoje: sem ciclos"

    total_cycles = sum(s.get('cycle_count', 0) for s in stats_list)

    if total_cycles == 0:
        return "Hoje: sem ciclos"

    total_isk = sum(int(s.get('total_isk', 0) or 0) for s in stats_list)
    formatted_isk = _fmt_isk(total_isk)

    # Coletar maiores bigger_bounty, ignorando None
    bounties = []
    for s in stats_list:
        bg = s.get('biggest_bounty')
        if bg is not None and isinstance(bg, tuple) and bg[0] is not None:
            bounties.append(bg[0])

    if bounties:
        max_bounty = max(bounties)
        formatted_bounty = _fmt_isk(max_bounty)
        melhor_texto = f"melhor ciclo {formatted_bounty}"
    else:
        melhor_texto = "melhor ciclo —"

    total_duration = sum(s.get('duration_s', 0) for s in stats_list)
    formatted_duration = _fmt_duration(total_duration)

    return (f"Hoje: {total_cycles} ciclos · {formatted_isk} ISK líquido"
            f" · {melhor_texto} · {formatted_duration} ativo")


def format_dashboard_text(stats):
    if not stats: return "Nenhum dado disponível."
    L = ["═" * 56, "  📊 DASHBOARD DO GAMELOG", "═" * 56]
    L.extend(_format_character_section(stats))
    L.append("═" * 56)
    return "\n".join(L)


def format_fleet_dashboard(stats_list):
    if not stats_list: return "Nenhum personagem na fleet."
    agg = _aggregate_fleet(stats_list)
    if not agg['members']:
        return "Nenhum personagem com log válido na fleet."
    L = ["═" * 56, f"  📊 FLEET — {agg['members']} personagem(ns)", "═" * 56]
    if agg['duration_s']:
        L.append(f"Duração (janela): {_fmt_duration(agg['duration_s'])}")
    L.append("")
    L.append("💰 ISK CONSOLIDADO")
    L.append("─" * 56)
    L.append(f"Total:      {_fmt_isk(agg['total_isk'])} ISK")
    if agg['isk_per_min']:
        L.append(f"ISK/min:    {_fmt_isk(agg['isk_per_min'])}")
        L.append(f"ISK/hora:   {_fmt_isk(agg['isk_per_hour'])}")
    L.append("")
    L.append("Por personagem:")
    for s in sorted(stats_list, key=lambda x: -int(x.get('total_isk', 0) or 0)):
        if s.get('error'):
            L.append(f"  {s.get('name', '?'):<22}   ⚠ {s['error']}")
            continue
        L.append(f"  {s.get('name', '?'):<22} "
                 f"{_fmt_isk(s.get('total_isk', 0)):>15} ISK  "
                 f"{_fmt_isk(s.get('isk_per_hour', 0)):>12} ISK/h")
    L.append("")
    L.append("⚔ COMBATE CONSOLIDADO")
    L.append("─" * 56)
    L.append(f"Dano causado:  {_fmt_isk(agg['damage_dealt'])}")
    L.append(f"Dano recebido: {_fmt_isk(agg['damage_taken'])}")
    L.append(f"Acertos:       {agg['hits_dealt']} / {agg['hits_taken']}")
    L.append("")
    for s in stats_list:
        L.append("═" * 56)
        L.append(f"  {s.get('name', '?')}")
        L.append("═" * 56)
        L.extend(_format_character_section(s))
        L.append("")
    return "\n".join(L)

