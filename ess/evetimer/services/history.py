"""EVE Timer: services.history.

Índice incremental dos Gamelogs e agregação histórica por personagem.

Cada arquivo é processado **uma vez**: o índice guarda a assinatura
``(tamanho, mtime_ns)`` e só os arquivos alterados são relidos. A varredura
completa dos 1.084 arquivos (322 MB) leva ~23 s; depois disso, abrir o
dashboard custa alguns milissegundos.

O Gamelog registra o **acúmulo bruto** por kill. Ele nunca é usado aqui para
inferir payout: quem confirma pagamento é a Wallet (``bounty_prizes``).
"""

import csv
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
import glob
import json
import os
import time

from evetimer.config.constants import (HISTORY_MAX_HOURS, HISTORY_MIN_HOURS,
                                       _BOUNTY_ISK_RE, _BOUNTY_RE, _DEALT_RE,
                                       _NAMED_OFFICERS, _TAKEN_RE)
from evetimer.config.storage import _INDEX_PATH, _atomic_write_json, _DATA_DIR
from evetimer.core.metrics import _count_all_bursts, _is_npc
from evetimer.core.timekeeping import _extract_ts
from evetimer.services.economy import calculate_ess_economy
from evetimer.services.gamelogs import find_gamelog_dir, read_listener_name
from evetimer.services.payouts import _load_payouts


INDEX_VERSION = 1

# Limite de bursts guardados por personagem (o painel mostra os 5 últimos).
_MAX_BURSTS = 100

# Dois registros separados por mais que isto pertencem a sessões diferentes.
HISTORY_SESSION_GAP_S = 30 * 60

# Campos por bucket horário: ISK, kills, segundos com bounty,
# dano causado, dano recebido, acertos causados, acertos recebidos.
_BUCKET_FIELDS = 7

_ISO = "%Y-%m-%dT%H:%M:%S"
_ISO_HOUR = "%Y-%m-%dT%H"


def _parse(value):
    if not isinstance(value, str) or not value: return None
    try: return datetime.strptime(value, _ISO)
    except ValueError: return None


def _parse_hour(value):
    try: return datetime.strptime(value, _ISO_HOUR)
    except (TypeError, ValueError): return None


def _fingerprint(path):
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (int(stat.st_size), int(stat.st_mtime_ns))


def use_history(hours):
    """``True`` quando a janela pede a agregação de todos os Gamelogs."""
    try: return int(hours) >= HISTORY_MIN_HOURS
    except (TypeError, ValueError): return False


# --------------------------------------------------------------------- scan
def scan_log(path):
    """Resume um Gamelog em um registro serializável."""
    listener = read_listener_name(path)
    record = {
        "listener": listener, "start": None, "end": None,
        "size": 0, "mtime": 0, "buckets": {},
        "events": 0, "enemies": {}, "bursts": [], "biggest": None,
        "error": None,
    }
    try:
        size, mtime = _fingerprint(path) or (0, 0)
        record["size"], record["mtime"] = size, mtime
        first = last = None
        buckets = {}
        enemies = {}
        stamps = []
        events = 0
        biggest = None
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                has_bounty = "(bounty)" in line
                if not has_bounty and "(combat)" not in line:
                    continue
                ts = _extract_ts(line)
                if ts is None: continue
                if first is None: first = ts
                last = ts
                hour = f"{ts:{_ISO_HOUR}}"
                if has_bounty:
                    match = _BOUNTY_ISK_RE.search(line)
                    if not match: continue
                    try: amount = int(match.group(1).replace(".", ""))
                    except ValueError: continue
                    bucket = buckets.get(hour)
                    if bucket is None:
                        bucket = buckets[hour] = [0] * _BUCKET_FIELDS
                    bucket[0] += amount
                    bucket[1] += 1
                    stamps.append(ts)
                    if biggest is None or amount > biggest[0]:
                        biggest = (amount, ts)
                elif "0xff00ffff" in line:
                    match = _DEALT_RE.search(line)
                    if not match: continue
                    damage = int(match.group(1))
                    bucket = buckets.setdefault(hour, [0] * _BUCKET_FIELDS)
                    bucket[3] += damage
                    bucket[5] += 1
                    target = match.group(2).strip()
                    if _is_npc(target):
                        entry = enemies.setdefault(target, [0, 0])
                        entry[0] += damage
                        entry[1] += 1
                elif "0xffcc0000" in line:
                    match = _TAKEN_RE.search(line)
                    if not match: continue
                    bucket = buckets.setdefault(hour, [0] * _BUCKET_FIELDS)
                    bucket[4] += int(match.group(1))
                    bucket[6] += 1
        for hour, count in _seconds_per_hour(stamps).items():
            bucket = buckets.setdefault(hour, [0] * _BUCKET_FIELDS)
            bucket[2] = count
        if stamps:
            stamps.sort()
            current, index = stamps[0], 1
            for stamp in stamps[1:]:
                if (stamp - current).total_seconds() <= 2.0:
                    index += 1
                else:
                    events += 1; current, index = stamp, 1
            events += 1
        record.update({
            "start": f"{first:{_ISO}}" if first else None,
            "end": f"{last:{_ISO}}" if last else None,
            "buckets": buckets,
            "events": events,
            "enemies": enemies,
            "bursts": [[f"{b['start']:{_ISO}}", b["waves"], b["duration_s"]]
                       for b in _count_all_bursts(stamps)],
            "biggest": [biggest[0], f"{biggest[1]:{_ISO}}"] if biggest else None,
        })
    except OSError as exc:
        record["error"] = f"Erro ao ler log: {exc}"
    return record


def _seconds_per_hour(stamps):
    """Segundos distintos com bounty, por hora."""
    per_hour = defaultdict(set)
    for stamp in stamps:
        per_hour[f"{stamp:{_ISO_HOUR}}"].add(stamp.replace(microsecond=0))
    return {hour: len(values) for hour, values in per_hour.items()}


# -------------------------------------------------------------------- index
def empty_index():
    return {"version": INDEX_VERSION, "files": {}}


def load_index(path=None):
    """Índice em disco; devolve um índice vazio se ausente/inválido."""
    target = path or _INDEX_PATH
    if not target or not os.path.isfile(target): return empty_index()
    try:
        with open(target, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return empty_index()
    if (not isinstance(data, dict) or data.get("version") != INDEX_VERSION
            or not isinstance(data.get("files"), dict)):
        return empty_index()
    return data


def save_index(index, path=None):
    target = path or _INDEX_PATH
    if not target: return False
    return _atomic_write_json(target, index)


def update_index(log_dir=None, previous=None, progress=None,
                 max_age_hours=HISTORY_MAX_HOURS):
    """Atualiza o índice de forma incremental.

    ``progress`` é um dicionário mutável (``done``/``total``) usado pela UI
    para mostrar o andamento sem chamar Tk de outra thread.

    Só entram arquivos gravados dentro de ``max_age_hours`` (padrão: 3 dias) e
    os registros fora da janela são descartados do índice. Os arquivos do jogo
    no disco nunca são apagados.

    Devolve ``(index, info)`` com contadores do que foi feito.
    """
    directory = log_dir or find_gamelog_dir()
    started = time.perf_counter()
    index = {"version": INDEX_VERSION,
             "files": dict((previous or {}).get("files") or {})}
    info = {"scanned": 0, "reused": 0, "removed": 0, "total": 0, "skipped": 0,
            "seconds": 0.0, "dir": directory, "max_age_hours": max_age_hours,
            "cutoff": None}
    if not directory or not os.path.isdir(directory):
        info["seconds"] = time.perf_counter() - started
        return index, info
    cutoff = (time.time() - max_age_hours * 3600) if max_age_hours else None
    info["cutoff"] = cutoff
    recent = []
    for path in glob.glob(os.path.join(directory, "*.txt")):
        try: mtime = os.path.getmtime(path)
        except OSError: continue
        if cutoff is not None and mtime < cutoff:
            info["skipped"] += 1
            continue
        recent.append(path)
    info["total"] = len(recent)
    if progress is not None:
        progress["done"] = 0; progress["total"] = len(recent)
    seen = set()
    for done, path in enumerate(recent, 1):
        name = os.path.basename(path)
        seen.add(name)
        signature = _fingerprint(path)
        cached = index["files"].get(name)
        if (signature is not None and cached is not None
                and cached.get("size") == signature[0]
                and cached.get("mtime") == signature[1]):
            info["reused"] += 1
        else:
            index["files"][name] = scan_log(path)
            info["scanned"] += 1
        if progress is not None: progress["done"] = done
    for name in list(index["files"]):
        if name not in seen:
            index["files"].pop(name, None)
            info["removed"] += 1
    info["seconds"] = time.perf_counter() - started
    if info["scanned"] or info["removed"]:
        save_index(index)
    return index, info


# ---------------------------------------------------------------- aggregation
def _empty_stats(name=None, since=None):
    return {
        "name": name, "error": None,
        "session_start": None, "session_end": None, "duration_s": 0,
        "total_isk": 0, "bounty_entries": 0,
        "bounty_timestamps": [], "bounty_isk_per_minute": {},
        "hour_isk": {}, "hour_kills": {},
        "bounty_events": [], "kill_events": 0, "bounty_seconds": 0,
        "biggest_bounty": None, "isk_per_min": 0.0, "isk_per_hour": 0.0,
        "damage_dealt": 0, "damage_taken": 0,
        "hits_dealt": 0, "hits_taken": 0,
        "enemies": {}, "named_engaged": [], "bursts": [], "burst_count": 0,
        "cycle_count": 0, "payouts_recent": [], "payouts_total": 0,
        "sessions": 0, "files": 0, "since": since, "history": True,
        "economy": calculate_ess_economy(0),
    }


def _merge_spans(spans, gap_s=HISTORY_SESSION_GAP_S):
    """Conta sessões juntando intervalos separados por menos de ``gap_s``."""
    spans = sorted(s for s in spans if s[0] is not None and s[1] is not None)
    if not spans: return 0, 0.0
    sessions, total = 1, 0.0
    cur_start, cur_end = spans[0]
    for start, end in spans[1:]:
        if (start - cur_end).total_seconds() > gap_s:
            total += (cur_end - cur_start).total_seconds()
            sessions += 1
            cur_start, cur_end = start, end
        elif end > cur_end:
            cur_end = end
    total += (cur_end - cur_start).total_seconds()
    return sessions, total


def member_history(index, listener, since=None):
    """Agrega todos os arquivos de um personagem no período."""
    stats = _empty_stats(name=listener, since=since)
    if not listener:
        stats["error"] = "Personagem sem nome"
        return stats
    key = listener.strip().lower()
    records = [r for r in (index or {}).get("files", {}).values()
               if (r.get("listener") or "").strip().lower() == key and r.get("end")]
    if not records:
        stats["error"] = "Sem histórico de Gamelog"
        return stats

    # Arquivos duplicados (mesmo início e fim, por exemplo uma cópia manual)
    # contariam duas vezes. A varredura dos 1.084 Gamelogs reais mostrou zero
    # sobreposição entre sessões, então só a duplicata exata precisa de guarda.
    unique, seen_spans = [], set()
    for rec in sorted(records, key=lambda r: (r.get("start") or "", r.get("end") or "")):
        span = (rec.get("start"), rec.get("end"))
        if span in seen_spans: continue
        seen_spans.add(span)
        unique.append(rec)
    records = unique

    floor = None
    if since is not None:
        floor = since.replace(minute=0, second=0, microsecond=0)
    hours = {}
    spans = []
    enemies = {}
    bursts = []
    burst_count = 0
    biggest = None
    starts, ends = [], []
    kill_events = 0
    files = 0
    for rec in records:
        start, end = _parse(rec.get("start")), _parse(rec.get("end"))
        if end is None: continue
        if since is not None and end < since: continue
        files += 1
        starts.append(start or end); ends.append(end)
        spans.append((start or end, end))
        kill_events += int(rec.get("events") or 0)
        for hour_key, values in (rec.get("buckets") or {}).items():
            moment = _parse_hour(hour_key)
            if moment is None: continue
            if floor is not None and moment < floor: continue
            bucket = hours.get(moment)
            if bucket is None:
                bucket = hours[moment] = [0] * _BUCKET_FIELDS
            for i in range(min(_BUCKET_FIELDS, len(values))):
                bucket[i] += int(values[i] or 0)
        for enemy, values in (rec.get("enemies") or {}).items():
            entry = enemies.setdefault(enemy, [0, 0])
            entry[0] += int(values[0] or 0); entry[1] += int(values[1] or 0)
        for item in rec.get("bursts") or []:
            moment = _parse(item[0]) if item else None
            if moment is None or (since is not None and moment < since): continue
            burst_count += 1
            bursts.append({"start": moment, "waves": int(item[1] or 0),
                           "duration_s": int(item[2] or 0)})
        stored = rec.get("biggest")
        if stored:
            moment = _parse(stored[1])
            if moment is not None and (since is None or moment >= since):
                if biggest is None or stored[0] > biggest[0]:
                    biggest = (int(stored[0]), moment)

    if not files:
        stats["error"] = "Sem atividade no período"
        return stats

    stats["files"] = files
    stats["session_start"] = min(starts)
    stats["session_end"] = max(ends)
    stats["sessions"], stats["duration_s"] = _merge_spans(spans)
    stats["duration_s"] = int(stats["duration_s"])
    stats["hour_isk"] = {moment: bucket[0] for moment, bucket in sorted(hours.items())
                         if bucket[0]}
    stats["hour_kills"] = {moment: bucket[1] for moment, bucket in sorted(hours.items())
                           if bucket[1]}
    stats["total_isk"] = sum(b[0] for b in hours.values())
    stats["bounty_entries"] = sum(b[1] for b in hours.values())
    stats["bounty_seconds"] = sum(b[2] for b in hours.values())
    stats["damage_dealt"] = sum(b[3] for b in hours.values())
    stats["damage_taken"] = sum(b[4] for b in hours.values())
    stats["hits_dealt"] = sum(b[5] for b in hours.values())
    stats["hits_taken"] = sum(b[6] for b in hours.values())
    stats["enemies"] = {name: {"damage": value[0], "hits": value[1]}
                        for name, value in enemies.items()}
    stats["named_engaged"] = [n for n in stats["enemies"]
                              if any(k in n for k in _NAMED_OFFICERS)]
    bursts.sort(key=lambda b: b["start"])
    stats["bursts"] = bursts[-_MAX_BURSTS:]
    stats["burst_count"] = burst_count
    stats["kill_events"] = kill_events
    stats["biggest_bounty"] = biggest

    duration = stats["duration_s"]
    if duration > 0:
        stats["isk_per_min"] = stats["total_isk"] / (duration / 60)
        stats["isk_per_hour"] = stats["total_isk"] / (duration / 3600)
        stats["cycle_count"] = int(duration // 1200)
    stats["economy"] = calculate_ess_economy(stats["total_isk"])

    payouts = _load_payouts()
    if listener:
        key = listener.lower()
        payouts = [p for p in payouts
                   if not p.get("char") or str(p["char"]).lower() == key]
    stats["payouts_total"] = len(payouts)
    stats["payouts_recent"] = payouts[-10:]
    return stats


def fleet_history(index, members, since=None):
    """Histórico de cada membro da fleet, no formato do dashboard."""
    out = []
    for member in members or []:
        stats = member_history(index, member.get("name"), since)
        stats["name"] = member.get("name")
        stats["character_id"] = member.get("character_id")
        out.append(stats)
    return out


def export_csv(stats_list, destination=None):
    """Grava uma linha por personagem e devolve o caminho do arquivo.

    Colunas (nesta ordem): personagem,sessoes,ciclos,duracao_s,isk_total,
    isk_por_hora,maior_bounty,kills,dano_causado,dano_recebido.

    Se ``destination`` for None, usa ``_DATA_DIR`` com nome
    ``historico-AAAAMMDD-HHMMSS.csv`` (UTC).
    Lista vazia ou ``None`` gera apenas o cabeçalho.
    """
    columns = [
        "personagem", "sessoes", "ciclos", "duracao_s", "isk_total",
        "isk_por_hora", "maior_bounty", "kills", "dano_causado", "dano_recebido",
    ]

    if destination is None:
        timestamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        destination = os.path.join(_DATA_DIR, f"historico-{timestamp}.csv")

    with open(destination, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for stats in (stats_list or []):
            # biggest_bounty e (isk, ts) no formato real; o CSV leva so o ISK
            bounty = stats.get("biggest_bounty")
            if isinstance(bounty, (tuple, list)):
                bounty = bounty[0] if bounty else None
            row = [
                stats.get("name", ""),
                stats.get("sessions", 0),
                stats.get("cycle_count", 0),
                stats.get("duration_s", 0),
                stats.get("total_isk", 0),
                stats.get("isk_per_hour", 0.0),
                "" if bounty is None else bounty,
                stats.get("kill_events", 0),
                stats.get("damage_dealt", 0),
                stats.get("damage_taken", 0),
            ]
            writer.writerow(row)

    return destination
