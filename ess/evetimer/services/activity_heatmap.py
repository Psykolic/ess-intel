"""Heatmap de atividade de bounty sem toolkit (ESS-Intel F3b 5).

Porta o cálculo do heatmap do dashboard legado para dados prontos que a tela
Qt pinta: linhas = personagens, colunas = buckets de tempo e níveis de 1 a 5
proporcionais ao maior bucket da leitura.

Só biblioteca padrão: o heatmap olha apenas os timestamps de bounty do
Gamelog e não conhece o ciclo, a Wallet nem a interface.
"""

from __future__ import annotations

from datetime import timedelta


def heatmap_grid(raw, buckets=60):
    """Matriz de contagem por personagem e bucket, pronta para pintar.

    A janela é ``since``..``now`` quando a leitura tem ``since``; sem ele
    (Sessão), vai do menor ``session_start`` ao maior ``session_end`` dos stats
    válidos. Devolve ``None`` sem stats válidos ou com duração <= 0.
    """
    raw = raw if isinstance(raw, dict) else {}
    stats = [s for s in (raw.get("stats") or []) if isinstance(s, dict)]
    valid = [s for s in stats if not s.get("error")]
    if not valid:
        return None

    start = raw.get("since")
    end = raw.get("now") if start is not None else None
    if start is None:
        starts = [s.get("session_start") for s in valid if s.get("session_start")]
        ends = [s.get("session_end") for s in valid if s.get("session_end")]
        if not starts or not ends:
            return None
        start, end = min(starts), max(ends)
    if start is None or end is None:
        return None
    try:
        duration = (end - start).total_seconds()
    except (TypeError, AttributeError):
        return None
    if duration <= 0:
        return None

    try:
        buckets = int(buckets)
    except (TypeError, ValueError):
        buckets = 60
    if buckets <= 0:
        buckets = 60
    bucket_s = max(60, int(duration / buckets))
    n = int(duration / bucket_s) + 1

    # 1ª passada: matriz de contagens e máximo global (mesma regra do Tk).
    matrix = []
    max_global = 0
    for stat in valid:
        counts = [0] * n
        timestamps = stat.get("bounty_timestamps") or ()
        try:
            iterator = iter(timestamps)
        except TypeError:
            iterator = iter(())
        for ts in iterator:
            try:
                if ts < start or ts > end:
                    continue
                idx = int((ts - start).total_seconds() / bucket_s)
            except (TypeError, AttributeError):
                continue
            if 0 <= idx < n:
                counts[idx] += 1
        # O histórico entrega buckets horários em vez de cada timestamp.
        history = stat.get("hour_kills") or {}
        if isinstance(history, dict):
            for moment, kills in history.items():
                try:
                    idx = int((moment - start).total_seconds() / bucket_s)
                    amount = int(kills or 0)
                except (TypeError, ValueError, AttributeError):
                    continue
                if 0 <= idx < n:
                    counts[idx] += amount
        matrix.append(counts)
        max_global = max(max_global, max(counts))

    rows = []
    for stat, counts in zip(valid, matrix):
        levels = [0 if c == 0 else min(5, 1 + int(c / max(1, max_global) * 4))
                  for c in counts]
        rows.append({"name": stat.get("name") or "?",
                     "character_id": stat.get("character_id"),
                     "counts": counts, "levels": levels})

    ticks = []
    for fraction in (0, 0.5, 1):
        stamp = start + timedelta(seconds=duration * fraction)
        ticks.append((fraction, stamp.strftime("%d/%m %H:%M")))

    return {"start": start, "end": end, "bucket_s": bucket_s, "rows": rows,
            "max": max_global, "ticks": ticks}
