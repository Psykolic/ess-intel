"""EVE Timer: services.gamelogs."""

import glob
import os
from evetimer import platform as _platform
from evetimer.config.constants import BURST_GAP_S, BURST_MIN_WAVES, BURST_WAVE_GAP_S, BURST_WINDOW_S, SESSION_GAP_SECONDS, STALE_SESSION_SECONDS, _BOUNTY_ISK_RE, _BOUNTY_RE, _DEALT_RE, _MAX_LOG_WINDOW, _TAKEN_RE
from evetimer.core.metrics import _is_npc
from evetimer.core.timekeeping import _extract_ts
from evetimer.services.clock import _estimate_now


def find_gamelog_dir():
    """Pasta dos Gamelogs do EVE (descoberta fica na camada de plataforma)."""
    return _platform.gamelog_dir()


def read_listener_name(log_file, max_header=50):
    try:
        with open(log_file, "r", encoding="utf-8", errors="ignore") as f:
            for _ in range(max_header):
                line = f.readline()
                if not line: break
                if "Listener:" in line:
                    name = line.split("Listener:", 1)[1].strip()
                    return name or None
    except OSError: pass
    return None


def _trim_to_latest_run(stamps):
    if not stamps: return []
    i = len(stamps) - 1
    while i > 0 and (stamps[i] - stamps[i - 1]).total_seconds() <= SESSION_GAP_SECONDS:
        i -= 1
    return stamps[i:]


def read_recent_bounty_run(log_file, initial_window=256 * 1024):
    try: size = os.path.getsize(log_file)
    except OSError: return []
    window = initial_window
    while True:
        start = max(0, size - window)
        try:
            with open(log_file, "rb") as f:
                f.seek(start); data = f.read(size - start)
        except OSError: return []
        lines = data.decode("utf-8", errors="ignore").splitlines()
        if start > 0 and lines: lines = lines[1:]
        bounties, first_ts, last_ts = [], None, None
        for line in lines:
            ts = _extract_ts(line)
            if ts is None: continue
            if first_ts is None: first_ts = ts
            last_ts = ts
            if _BOUNTY_RE.search(line): bounties.append(ts)
        run = _trim_to_latest_run(bounties)
        if start == 0: return run
        if bounties and len(run) < len(bounties): return run
        if bounties and (run[0] - first_ts).total_seconds() > SESSION_GAP_SECONDS: return run
        if (not bounties and first_ts is not None
                and (last_ts - first_ts).total_seconds() > STALE_SESSION_SECONDS): return []
        if window >= _MAX_LOG_WINDOW: return run
        window *= 2


def find_session_anchor(log_file):
    run = read_recent_bounty_run(log_file)
    if not run: return None
    now = _estimate_now(log_file)
    if (now - run[-1]).total_seconds() > STALE_SESSION_SECONDS: return None
    return run[0]


def first_bounty_after(log_file, since):
    """Primeira kill (linha de bounty) estritamente posterior a ``since``.

    É a âncora do ciclo no modelo ESS: o payout ocorre 20 min após a
    primeira kill, e só a Wallet confirma o pagamento.
    """
    if not log_file or since is None: return None
    try:
        with open(log_file, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if not _BOUNTY_RE.search(line): continue
                ts = _extract_ts(line)
                if ts is not None and ts > since:
                    return ts
    except OSError:
        return None
    return None


def bounty_gross_between(log_file, since, until):
    """Bruto dos bounties em ``(since, until]``; ``None`` sem base legível."""
    if not log_file or since is None or until is None: return None
    total = 0
    try:
        with open(log_file, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if "(bounty)" not in line: continue
                ts = _extract_ts(line)
                if ts is None or not since < ts <= until: continue
                match = _BOUNTY_ISK_RE.search(line)
                if not match: continue
                try: total += int(match.group(1).replace(".", ""))
                except ValueError: pass
    except OSError:
        return None
    return total


def _count_burst_waves(ts_list, window_s=BURST_WINDOW_S,
                       min_waves=BURST_MIN_WAVES, gap_s=BURST_GAP_S,
                       wave_gap_s=BURST_WAVE_GAP_S):
    if not ts_list or len(ts_list) < min_waves: return None
    waves_ts = [ts_list[0]]
    for t in ts_list[1:]:
        if (t - waves_ts[-1]).total_seconds() > wave_gap_s:
            waves_ts.append(t)
    if len(waves_ts) < min_waves: return None
    best = None
    for i in range(len(waves_ts)):
        cur = [waves_ts[i]]
        for j in range(i + 1, len(waves_ts)):
            if (waves_ts[j] - cur[-1]).total_seconds() > gap_s: break
            if (waves_ts[j] - cur[0]).total_seconds() > window_s: break
            cur.append(waves_ts[j])
        if len(cur) >= min_waves:
            cand = {"waves": len(cur),
                    "duration_s": int((cur[-1] - cur[0]).total_seconds()),
                    "first_ts": cur[0], "last_ts": cur[-1]}
            if best is None or cur[-1] > best["last_ts"]: best = cand
    if best is None: return None
    entries = sum(1 for t in ts_list if best["first_ts"] <= t <= best["last_ts"])
    return {"waves": best["waves"], "duration_s": best["duration_s"],
            "entries": entries,
            "first_ts": best["first_ts"].strftime("%Y-%m-%dT%H:%M:%S"),
            "last_ts": best["last_ts"].strftime("%Y-%m-%dT%H:%M:%S")}


def _safe_mtime(path):
    try: return os.path.getmtime(path)
    except OSError: return 0.0


def npc_combat_target(line):
    """Alvo NPC (não-capsuleer) de uma linha ``(combat)``, ou ``None``.

    É o gatilho que o cliente usa para a causa "Combat with a non-capsuleer"
    do log-off timer. O Gamelog não grava a flag em si, só o combate.
    """
    match = _DEALT_RE.search(line) or _TAKEN_RE.search(line)
    if not match: return None
    target = match.group(2).strip()
    return target if _is_npc(target) else None


def find_latest_log(name, current=None, limit=40):
    log_dir = find_gamelog_dir()
    if not log_dir: return current
    key = name.lower()
    paths = sorted(glob.glob(os.path.join(log_dir, "*.txt")),
                   key=_safe_mtime, reverse=True)[:limit]
    for p in paths:
        n = read_listener_name(p)
        if n and n.lower() == key: return p
    return current


def scan_listeners():
    log_dir = find_gamelog_dir()
    if not log_dir: return []
    paths = sorted(glob.glob(os.path.join(log_dir, "*.txt")),
                   key=_safe_mtime, reverse=True)[:60]
    seen = {}
    for p in paths:
        name = read_listener_name(p)
        if not name: continue
        key = name.lower()
        if key in seen: continue
        anchor = find_session_anchor(p)
        seen[key] = {"name": name, "path": p, "anchor": anchor, "mtime": _safe_mtime(p)}
    return sorted(seen.values(), key=lambda x: x["name"].lower())

