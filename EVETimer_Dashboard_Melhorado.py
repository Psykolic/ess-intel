#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EVE Timer — Manual + Automático + Dashboard com fleet, gráficos e heatmap."""

import glob
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk
from datetime import datetime, timedelta, timezone


if sys.platform.startswith("win"):
    try:
        import ctypes
        try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception: ctypes.windll.user32.SetProcessDPIAware()
    except Exception: pass


_LOG_DIR = os.path.join(os.path.expanduser("~"), ".evetimer")
try:
    os.makedirs(_LOG_DIR, exist_ok=True)
    _LOG_PATH = os.path.join(_LOG_DIR, "app.log")
    _CONFIG_PATH = os.path.join(_LOG_DIR, "config.json")
    _PAYOUTS_PATH = os.path.join(_LOG_DIR, "payouts.json")
except OSError:
    _LOG_PATH = _CONFIG_PATH = _PAYOUTS_PATH = None


class _FileWriter:
    def __init__(self, path): self.path = path
    def write(self, s):
        if not self.path: return
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {s}")
        except OSError: pass
    def flush(self): pass


def _log(msg):
    try:
        if sys.stdout is not None: print(msg)
    except Exception: pass
    try:
        if _LOG_PATH:
            with open(_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError: pass


if sys.stdout is None: sys.stdout = _FileWriter(_LOG_PATH)
if sys.stderr is None: sys.stderr = _FileWriter(_LOG_PATH)


def _load_config():
    if not _CONFIG_PATH or not os.path.isfile(_CONFIG_PATH): return {}
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f: return json.load(f) or {}
    except Exception: return {}


def _save_config(cfg):
    if not _CONFIG_PATH: return
    try:
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f: json.dump(cfg, f)
    except Exception: pass


# ===========================================================================
# Histórico de payouts
# ===========================================================================
def _load_payouts():
    if not _PAYOUTS_PATH: return []
    if not os.path.isfile(_PAYOUTS_PATH):
        cfg = _load_config()
        legacy = cfg.get("irregular_payouts", [])
        if isinstance(legacy, list) and legacy:
            migrated = [{"ts": t, "kind": "irregular"}
                        for t in legacy if isinstance(t, str)]
            if migrated:
                _save_payouts(migrated); return migrated
        return []
    try:
        with open(_PAYOUTS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
        if isinstance(data, dict):
            plist = data.get("payouts", [])
            return plist if isinstance(plist, list) else []
    except Exception: pass
    return []


def _save_payouts(payouts):
    if not _PAYOUTS_PATH: return
    try:
        with open(_PAYOUTS_PATH, "w", encoding="utf-8") as f:
            json.dump({"payouts": payouts[-PAYOUTS_MAX:]}, f)
    except Exception: pass


def _register_payout(ts, kind, char=None):
    if not _PAYOUTS_PATH: return
    ts_str = ts.strftime("%Y-%m-%dT%H:%M:%S")
    payouts = _load_payouts()
    if payouts:
        try:
            last = payouts[-1]
            last_ts = datetime.strptime(last["ts"], "%Y-%m-%dT%H:%M:%S")
            if (last.get("kind") == kind
                    and abs((ts - last_ts).total_seconds()) < 30): return
        except (ValueError, KeyError, TypeError): pass
    entry = {"ts": ts_str, "kind": kind}
    if char: entry["char"] = char
    payouts.append(entry); _save_payouts(payouts)
    _log(f"[payout] kind={kind} ts={ts_str} char={char or '-'}")


def _latest_payout_for_char(char, max_age_seconds=None, now=None):
    payouts = _load_payouts()
    if not payouts: return None
    now = now or _utc_now()
    key = char.lower() if char else None
    for p in reversed(payouts):
        if p.get("kind") == "cycle": continue
        try: ts = datetime.strptime(p["ts"], "%Y-%m-%dT%H:%M:%S")
        except (ValueError, KeyError, TypeError): continue
        pchar = p.get("char")
        if pchar is not None:
            if key is None: continue
            if pchar.lower() != key: continue
        if max_age_seconds is not None:
            if (now - ts).total_seconds() > max_age_seconds: return None
        return ts
    return None


def _register_burst(ts, burst_info, char=None):
    if not _PAYOUTS_PATH: return
    ts_str = ts.strftime("%Y-%m-%dT%H:%M:%S")
    payouts = _load_payouts()
    if payouts:
        try:
            last = payouts[-1]
            if last.get("kind") == "burst":
                last_ts = datetime.strptime(last["ts"], "%Y-%m-%dT%H:%M:%S")
                if abs((ts - last_ts).total_seconds()) < BURST_DEDUP_S: return
        except (ValueError, KeyError, TypeError): pass
    entry = {"ts": ts_str, "kind": "burst"}
    if char: entry["char"] = char
    if burst_info: entry["meta"] = burst_info
    payouts.append(entry); _save_payouts(payouts)


def _latest_burst_for_char(char, max_age_seconds=None, now=None):
    payouts = _load_payouts()
    if not payouts: return None
    now = now or _utc_now()
    key = char.lower() if char else None
    for p in reversed(payouts):
        if p.get("kind") != "burst": continue
        try: ts = datetime.strptime(p["ts"], "%Y-%m-%dT%H:%M:%S")
        except (ValueError, KeyError, TypeError): continue
        pchar = p.get("char")
        if pchar is not None:
            if key is None: continue
            if pchar.lower() != key: continue
        if max_age_seconds is not None:
            if (now - ts).total_seconds() > max_age_seconds: return None
        return ts
    return None


# ===========================================================================
# Constantes
# ===========================================================================
TOTAL_SECONDS = 20 * 60
ALERT_AT = 5 * 60 + 55
SESSION_GAP_SECONDS = TOTAL_SECONDS + 300
STALE_SESSION_SECONDS = TOTAL_SECONDS + 60
_MAX_LOG_WINDOW = 64 * 1024 * 1024
PAYOUTS_MAX = 500

BURST_WINDOW_S   = 60
BURST_MIN_WAVES  = 7
BURST_GAP_S      = 15
BURST_WAVE_GAP_S = 2
BURST_DEDUP_S    = 300

_BOUNTY_RE = re.compile(r"added to (?:your )?next bounty payout", re.IGNORECASE)
_TIMESTAMP_RE = re.compile(r"\[\s*(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2})\s*\]")

WIN_START_W, WIN_START_H = 300, 240
WIN_PICK_W, WIN_PICK_H = 360, 440
WIN_TIMER_W, WIN_TIMER_H = 230, 168
WIN_TIMER_COMPACT_W, WIN_TIMER_COMPACT_H = 190, 132
WIN_TIMER_ULTRA_W, WIN_TIMER_ULTRA_H = 210, 58


# ===========================================================================
# Tempo
# ===========================================================================
def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _extract_ts(line):
    m = _TIMESTAMP_RE.search(line)
    if not m: return None
    try: return datetime.strptime(m.group(1), "%Y.%m.%d %H:%M:%S")
    except ValueError: return None


def _latest_log_timestamp(log_file, tail_bytes=16384):
    try:
        size = os.path.getsize(log_file)
        with open(log_file, "rb") as f:
            f.seek(max(0, size - tail_bytes))
            data = f.read()
    except OSError: return None
    text = data.decode("utf-8", errors="ignore")
    for line in reversed(text.splitlines()):
        ts = _extract_ts(line)
        if ts is not None: return ts
    return None


def _estimate_now(log_file=None):
    if log_file:
        try:
            age = time.time() - os.path.getmtime(log_file)
            if 0 <= age <= 3600:
                latest = _latest_log_timestamp(log_file)
                if latest is not None: return latest + timedelta(seconds=age)
        except OSError: pass
    return _utc_now()


def _sane_now_eve(log_path, tolerance_s=5.0):
    if not log_path: return _utc_now(), 0.0, 'pc_no_log'
    now_log = _estimate_now(log_path)
    now_pc = _utc_now()
    delta = (now_log - now_pc).total_seconds()
    mode = _load_config().get('time_source', 'auto')
    if mode == 'log': return now_log, delta, 'log_forced'
    if mode == 'pc': return now_pc, 0.0, 'pc_forced'
    if abs(delta) <= tolerance_s: return now_log, delta, 'log'
    _log(f"[time] delta={delta:+.1f}s → usando PC")
    return now_pc, 0.0, 'pc_override'


def parse_eve_time(text):
    text = text.strip().replace(",", ".").replace("/", ".")
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = datetime.strptime(text, fmt).time()
            return datetime.combine(_utc_now().date(), t)
        except ValueError: pass
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try: return datetime.strptime(text, fmt)
        except ValueError: pass
    return None


def _resolve_eve_payout_time(value, now_eve):
    """Resolve um payout UTC informado como HH:MM[:SS] ou data/hora completa.

    Ao informar somente o horário, escolhe a ocorrência mais recente até
    ``now_eve``, inclusive na virada do dia UTC. A data explícita não é
    reinterpretada: referências futuras são rejeitadas.
    """
    raw = value.strip()
    parsed = parse_eve_time(raw)
    if parsed is None:
        raise ValueError("Horário inválido. Use HH:MM, HH:MM:SS ou data e hora UTC.")
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", raw):
        parsed = datetime.combine(now_eve.date(), parsed.time())
        if parsed > now_eve:
            parsed -= timedelta(days=1)
    elif parsed > now_eve:
        raise ValueError("O payout informado não pode estar no futuro (UTC).")
    return parsed


def _remaining_from_payout(anchor_ts, now_eve):
    """Segundos restantes no ciclo de 20 minutos, sem deriva por callback."""
    elapsed = (now_eve - anchor_ts).total_seconds()
    if elapsed < 0:
        raise ValueError("A referência do payout não pode ser futura.")
    return TOTAL_SECONDS - (elapsed % TOTAL_SECONDS)


# ===========================================================================
# Tema
# ===========================================================================
TEMA = {
    "bg": "#0d1117", "bg_header": "#010409", "bg_header_accent": "#161b22",
    "card_bg": "#161b22", "card_hover": "#1f242c", "card_sel": "#1f6feb",
    "progress_bg": "#21262d", "progress_glow": "#2d333b",
    "fg_normal": "#7ee787", "fg_warn": "#d29922", "fg_orange": "#f0883e",
    "fg_alerta": "#ff7b72", "fg_reset": "#79c0ff", "fg_hint": "#8b949e",
    "fg_text": "#e6edf3", "fg_sync": "#d2a8ff", "fg_live": "#3fb950",
    "fg_status": "#8b949e", "fg_error": "#f85149",
    "btn_start": "#238636", "btn_start_h": "#2ea043",
    "btn_pause": "#d29922", "btn_pause_h": "#e3b341",
    "btn_reset": "#21262d", "btn_reset_h": "#30363d",
    "btn_sync": "#8957e5", "btn_sync_h": "#a371f7",
    "btn_danger": "#f85149",
    "accent_ratando": "#3fb950", "accent_rating": "#a371f7", "accent_alert": "#f0883e",
    "pill_bg": "#161b22", "pill_border": "#30363d",
}


def _timer_color(remaining):
    if remaining > int(TOTAL_SECONDS * 0.75): return TEMA["fg_normal"]
    if remaining > int(TOTAL_SECONDS * 0.5): return TEMA["fg_warn"]
    if remaining > ALERT_AT: return TEMA["fg_orange"]
    return TEMA["fg_alerta"]


def apply_round_corners(root, radius=12):
    if not sys.platform.startswith("win"): return
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        if not hwnd: return
        try:
            pref = ctypes.c_int(2)
            r = ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
            if r == 0: return
        except Exception: pass
        w = root.winfo_width(); h = root.winfo_height()
        if w <= 1 or h <= 1: return
        rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius, radius)
        ctypes.windll.user32.SetWindowRgn(hwnd, rgn, True)
    except Exception: pass


def _play_sound(times):
    if sys.platform.startswith("win"):
        try:
            import winsound
            for _ in range(times):
                winsound.Beep(1200, 180); winsound.Beep(900, 180)
            return
        except Exception: pass
    try:
        for _ in range(times):
            sys.stdout.write("\a"); sys.stdout.flush()
    except (AttributeError, OSError): pass


def beep(times=3):
    try: count = max(1, min(int(times), 10))
    except (TypeError, ValueError): count = 3
    threading.Thread(target=_play_sound, args=(count,), daemon=True).start()


# ===========================================================================
# Gamelog parsing
# ===========================================================================
def find_gamelog_dir():
    candidates = []
    if sys.platform.startswith("win"):
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                candidates.append(os.path.join(buf.value, "EVE", "logs", "Gamelogs"))
        except Exception: pass
    up = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    candidates.extend([
        os.path.join(up, "Documents", "EVE", "logs", "Gamelogs"),
        os.path.join(up, "OneDrive", "Documents", "EVE", "logs", "Gamelogs"),
        os.path.expanduser("~/Documents/EVE/logs/Gamelogs"),
        os.path.expanduser("~/OneDrive/Documents/EVE/logs/Gamelogs"),
    ])
    for p in candidates:
        if os.path.isdir(p): return p
    return None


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


# ===========================================================================
# Dashboard
# ===========================================================================
_BOUNTY_ISK_RE = re.compile(r'color=0xff00aa00>([\d.]+)\s*ISK')
_DEALT_RE = re.compile(
    r'\(combat\).*?0xff00ffff><b>(\d+)</b>.*?to</font>\s*<b><color=0xffffffff>([^<]+)</b>')
_TAKEN_RE = re.compile(
    r'\(combat\).*?0xffcc0000><b>(\d+)</b>.*?from</font>\s*<b><color=0xffffffff>([^<]+)</b>')

_NAMED_OFFICERS = ('Dread Guristas', 'Shadow Serpentis', 'Dark Blood',
                   'True Sansha', 'Domination', 'Dread Pith', 'Guristas Dreadnought')

WINDOW_OPTIONS = [(1, "1h"), (6, "6h"), (24, "24h"), (0, "Sessão")]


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


def _get_saved_fleet():
    cfg = _load_config()
    names = cfg.get('fleet_names', [])
    if not isinstance(names, list): return []
    return [n.strip() for n in names if isinstance(n, str) and n.strip()]


def _save_fleet_names(names):
    cfg = _load_config(); cfg['fleet_names'] = list(names); _save_config(cfg)


def _resolve_member(name, log_file=None):
    m = {'name': name, 'log_file': log_file, 'missing': False}
    if not log_file:
        try: log_file = find_latest_log(name, None)
        except Exception: log_file = None
    if not log_file or not os.path.isfile(log_file):
        m['missing'] = True; m['log_file'] = None
    else:
        m['log_file'] = log_file
    return m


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
        'kills': sum(len(s.get('bounty_events', [])) for s in valid),
    }
    agg['isk_per_min'] = agg['isk_per_hour'] = 0.0
    durations = [s.get('duration_s', 0) for s in valid if (s.get('duration_s') or 0) > 0]
    agg['duration_s'] = max(durations) if durations else 0
    if agg['duration_s'] > 0:
        agg['isk_per_min'] = agg['total_isk'] / (agg['duration_s'] / 60)
        agg['isk_per_hour'] = agg['total_isk'] / (agg['duration_s'] / 3600)
    return agg


def build_dashboard(log_file, payouts=None, char=None, self_name=None, since=None):
    stats = {
        'log_file': log_file, 'error': None,
        'session_start': None, 'session_end': None, 'duration_s': 0,
        'total_isk': 0, 'bounty_entries': 0,
        'bounty_timestamps': [], 'bounty_events': [], 'bounty_seconds': 0,
        'biggest_bounty': None, 'isk_per_min': 0.0, 'isk_per_hour': 0.0,
        'damage_dealt': 0, 'damage_taken': 0,
        'hits_dealt': 0, 'hits_taken': 0,
        'enemies': {}, 'named_engaged': [], 'bursts': [],
        'cycle_count': 0, 'payouts_recent': [], 'payouts_total': 0,
        'since': since,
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


# --- widgets gráficos ---
def _compact_number(value):
    value = float(value or 0)
    for scale, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= scale:
            return f"{value / scale:.2f} {suffix}"
    return f"{value:,.0f}".replace(",", ".")


class _DashboardTooltip:
    """Tooltip owned by its widget; never leaves windows or timers behind."""
    def __init__(self, widget, text):
        self.widget, self.text, self.popup, self.job = widget, text, None, None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, event=None):
        self.hide()
        self.job = self.widget.after(450, self.show)

    def show(self):
        self.job = None
        if not self.widget.winfo_exists(): return
        text = self.text() if callable(self.text) else self.text
        if not text: return
        self.popup = tk.Toplevel(self.widget)
        self.popup.overrideredirect(True)
        self.popup.attributes("-topmost", True)
        x, y = self.widget.winfo_pointerxy()
        self.popup.geometry(f"+{min(x + 12, self.widget.winfo_screenwidth() - 350)}+{min(y + 18, self.widget.winfo_screenheight() - 110)}")
        tk.Label(self.popup, text=text, bg="#243449", fg="#edf4fc",
                 font=("Segoe UI", 9), padx=12, pady=8,
                 wraplength=320, justify="left").pack()

    def hide(self, event=None):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.popup:
            self.popup.destroy()
            self.popup = None


class _StatCard(tk.Frame):
    def __init__(self, parent, title, color=None):
        color = color or TEMA["fg_normal"]
        super().__init__(parent, bg=TEMA["card_bg"])
        tk.Frame(self, bg=color, height=3).pack(fill="x")
        self._title = tk.Label(self, text=title, font=("Segoe UI", 9, "bold"),
                               fg=TEMA["fg_hint"], bg=TEMA["card_bg"], anchor="w")
        self._title.pack(fill="x", padx=10, pady=(8, 0))
        self._value = tk.Label(self, text="—", font=("Segoe UI", 22, "bold"),
                               fg=color, bg=TEMA["card_bg"], anchor="w")
        self._value.pack(fill="x", padx=10)
        self._sub = tk.Label(self, text="", font=("Segoe UI", 7),
                             fg=TEMA["fg_hint"], bg=TEMA["card_bg"], anchor="w")
        self._sub.pack(fill="x", padx=10, pady=(0, 8))

    def set(self, value, sub=""):
        self._value.config(text=str(value))
        self._sub.config(text=sub)


class _BarChart(tk.Frame):
    def __init__(self, parent, title=""):
        super().__init__(parent, bg=TEMA["bg"])
        if title:
            tk.Label(self, text=title, font=("Segoe UI", 9, "bold"),
                     fg=TEMA["fg_text"], bg=TEMA["bg"],
                     anchor="w").pack(fill="x", pady=(0, 4))
        self.canvas = tk.Canvas(self, bg=TEMA["card_bg"],
                                highlightthickness=0, bd=0, height=40)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self._items = []
        self._hover_text = ""
        self._tip = _DashboardTooltip(self.canvas, lambda: self._hover_text)
        self.canvas.bind("<Motion>", self._hover)

    def _hover(self, event):
        index = int((event.y - 4) // 36)
        value = ""
        if 0 <= index < len(self._items):
            label, amount, _ = self._items[index]
            value = f"{label}: {_fmt_isk(amount)}"
        if value != self._hover_text:
            self._hover_text = value
            self._tip.schedule()

    def set_data(self, items):
        self._items = list(items or [])
        self._redraw()

    def _redraw(self):
        c = self.canvas; c.delete("all")
        w = c.winfo_width()
        if w < 100 or not self._items:
            c.config(height=56)
            c.create_text(max(10, w // 2), 28, text="Sem dados no período", fill=TEMA["fg_hint"], font=("Segoe UI", 9))
            return
        h_per = 36
        label_w = min(140, max(80, w // 4))
        bar_max = max(1, w - label_w - 110)
        max_val = max((v for _, v, _ in self._items), default=1) or 1
        for i, (label, value, color) in enumerate(self._items):
            y = i * h_per + 4
            c.create_text(label_w - 8, y + h_per // 2, text=label,
                          anchor="e", fill="#e6edf3", font=("Segoe UI", 8))
            bw = max(2, int((value / max_val) * bar_max) if bar_max > 0 else 0)
            c.create_rectangle(label_w, y + 4,
                               label_w + bw, y + h_per - 4,
                               fill=color, outline="")
            c.create_text(label_w + bw + 6, y + h_per // 2,
                          text=_compact_number(value), anchor="w",
                          fill="#8b949e", font=("Consolas", 8))
        c.config(height=len(self._items) * h_per + 8)


class _HeatmapChart(tk.Frame):
    """Heatmap estilo GitHub: linhas = personagens, colunas = tempo.

    Cada célula colorida = 1 bucket de tempo com N entradas de bounty.
    A cor indica a intensidade (densidade de kills naquele bucket)."""

    # escala de 5 níveis (verde → verde claro)
    _COLORS = ["#0e4429", "#006d32", "#26a641", "#39d353", "#7ee787"]
    _EMPTY = "#21262d"   # cinza muito escuro para células vazias (visível mas sutil)

    def __init__(self, parent, title=""):
        super().__init__(parent, bg=TEMA["bg"])
        header = tk.Frame(self, bg=TEMA["bg"])
        header.pack(fill="x", pady=(0, 4))
        if title:
            tk.Label(header, text=title, font=("Segoe UI", 9, "bold"),
                     fg=TEMA["fg_text"], bg=TEMA["bg"],
                     anchor="w").pack(side="left")

        legend = tk.Frame(header, bg=TEMA["bg"])
        legend.pack(side="right")
        tk.Label(legend, text="Menos", font=("Segoe UI", 7),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left", padx=(0, 4))
        for color in self._COLORS:
            sw = tk.Frame(legend, bg=color, width=10, height=10,
                          highlightthickness=0, bd=0)
            sw.pack(side="left", padx=1)
            sw.pack_propagate(False)
        tk.Label(legend, text="Mais", font=("Segoe UI", 7),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left", padx=(4, 0))

        self.canvas = tk.Canvas(self, bg=TEMA["card_bg"],
                                highlightthickness=0, bd=0, height=40)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self._stats = []
        self._start = None
        self._end = None
        self._cells = {}
        self._hover_text = ""
        self._tip = _DashboardTooltip(self.canvas, lambda: self._hover_text)
        self.canvas.bind("<Motion>", self._hover)

    def _hover(self, event):
        items = self.canvas.find_overlapping(event.x, event.y, event.x, event.y)
        text = next((self._cells[i] for i in items if i in self._cells), "")
        if text != self._hover_text:
            self._hover_text = text
            self._tip.schedule()

    def set_data(self, stats_list, start, end):
        self._stats = list(stats_list or [])
        self._start = start
        self._end = end
        self._redraw()

    def _redraw(self):
        c = self.canvas; c.delete("all")
        if not self._stats or not self._start or not self._end:
            c.config(height=40); return
        w = c.winfo_width()
        if w < 100: return
        duration = (self._end - self._start).total_seconds()
        if duration <= 0:
            c.config(height=40); return

        # layout horizontal
        self._cells.clear()
        row_h = 22
        gap = 3
        label_w = min(140, max(80, w // 5))
        chart_w = w - label_w - 8
        target_bw = 7  # ~7px de pitch por célula = visual compacto
        num_buckets = max(10, min(150, int(chart_w / target_bw)))
        bucket_s = max(60, int(duration / num_buckets))
        num_buckets = int(duration / bucket_s) + 1
        bw = chart_w / max(1, num_buckets)

        # 1ª passada: matriz de contagens e máximo global
        matrix = []
        global_max = 0
        for s in self._stats:
            counts = [0] * num_buckets
            for ts in s.get("bounty_timestamps", []):
                if ts < self._start or ts > self._end:
                    continue
                idx = int((ts - self._start).total_seconds() / bucket_s)
                if 0 <= idx < num_buckets:
                    counts[idx] += 1
            matrix.append(counts)
            if counts:
                m = max(counts)
                if m > global_max:
                    global_max = m

        # desenho
        for i, s in enumerate(self._stats):
            name = (s.get("name") or "?")[:18]
            y = i * (row_h + gap) + 26
            c.create_text(label_w - 6, y + row_h // 2, text=name,
                          anchor="e", fill="#e6edf3", font=("Segoe UI", 8))

            counts = matrix[i]
            for j, cnt in enumerate(counts):
                x1 = label_w + j * bw
                x2 = x1 + max(1, bw - 1)
                if cnt == 0:
                    color = self._EMPTY
                else:
                    # 5 níveis proporcionais ao máximo global
                    level = min(5, 1 + int((cnt / max(1, global_max)) * 4))
                    color = self._COLORS[level - 1]
                cell = c.create_rectangle(x1, y, x2, y + row_h, fill=color, outline="")
                begin = self._start + timedelta(seconds=j * bucket_s)
                finish = min(self._end, begin + timedelta(seconds=bucket_s))
                self._cells[cell] = f"{s.get('name', '?')}\n{begin:%d/%m %H:%M:%S} – {finish:%H:%M:%S} UTC\n{cnt} entradas de bounty"

        for fraction in (0, 0.5, 1):
            stamp = self._start + timedelta(seconds=duration * fraction)
            c.create_text(label_w + fraction * chart_w, 12, text=stamp.strftime("%d/%m %H:%M"), anchor="w" if fraction == 0 else "e" if fraction == 1 else "center", fill=TEMA["fg_hint"], font=("Segoe UI", 8))
        c.config(height=len(self._stats) * (row_h + gap) + 34)


def show_dashboard_dialog(parent, log_file, char_name=None):
    state = {'fleet': _get_saved_fleet(), 'window_hours': 24,
             'members': [], 'stats': [], 'loading': False, 'pending': False, 'gen': 0}
    saved_hours = _load_config().get('dashboard_hours', 24)
    if saved_hours in [option[0] for option in WINDOW_OPTIONS]: state['window_hours'] = saved_hours
    q = queue.Queue()

    dlg = tk.Toplevel(parent)
    dlg.title("EVE Timer · Dashboard")
    dlg.configure(bg=TEMA["bg"])
    dlg.resizable(True, True)
    dlg.minsize(800, 560)
    parent.update_idletasks()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    px, py = parent.winfo_x(), parent.winfo_y()
    w, h = min(1240, dlg.winfo_screenwidth() - 40), min(880, dlg.winfo_screenheight() - 80)
    dlg.geometry(f"{w}x{h}+{max(px + (pw - w) // 2, 0)}+{max(py + (ph - h) // 2, 0)}")

    # Header
    header = tk.Frame(dlg, bg=TEMA["bg_header"], height=54)
    header.pack(fill="x"); header.pack_propagate(False)
    tk.Label(header, text="  EVE TIMER  /  FLEET ANALYTICS", font=("Segoe UI", 10, "bold"),
             fg=TEMA["fg_text"], bg=TEMA["bg_header"]).pack(side="left", pady=5)

    close_btn = tk.Label(header, text="✕", font=("Segoe UI", 10, "bold"),
                         fg=TEMA["fg_hint"], bg=TEMA["bg_header"],
                         cursor="hand2", padx=10)
    close_btn.pack(side="right")
    close_btn.bind("<Button-1>", lambda _e: dlg.destroy())
    close_btn.bind("<Enter>", lambda _e: close_btn.config(fg=TEMA["btn_danger"]))
    close_btn.bind("<Leave>", lambda _e: close_btn.config(fg=TEMA["fg_hint"]))

    pinned = [True]
    pin = tk.Label(header, text="📌", font=("Segoe UI", 10),
                   fg=TEMA["fg_sync"], bg=TEMA["bg_header"], cursor="hand2", padx=8)
    pin.pack(side="right")
    def toggle_pin(_e=None):
        pinned[0] = not pinned[0]
        try: dlg.attributes("-topmost", pinned[0])
        except tk.TclError: pass
        pin.config(fg=TEMA["fg_sync"] if pinned[0] else TEMA["fg_hint"])
    pin.bind("<Button-1>", toggle_pin)
    try: dlg.attributes("-topmost", True)
    except tk.TclError: pass
    tk.Frame(dlg, bg=TEMA["accent_rating"], height=2).pack(fill="x")

    # Controls: window + fleet
    controls = tk.Frame(dlg, bg=TEMA["bg"])
    controls.pack(fill="x", padx=12, pady=(10, 4))

    window_box = tk.Frame(controls, bg=TEMA["bg"])
    window_box.pack(side="left")
    tk.Label(window_box, text="Janela:", font=("Segoe UI", 8, "bold"),
             fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left", padx=(0, 6))
    window_btns = {}
    def set_window(hours):
        state['window_hours'] = hours
        config = _load_config()
        config['dashboard_hours'] = hours
        _save_config(config)
        for k, b in window_btns.items():
            if k == hours:
                b.config(bg=TEMA["btn_sync"], fg="#ffffff")
            else:
                b.config(bg=TEMA["btn_reset"], fg=TEMA["fg_text"])
        refresh()
    for h_, label in WINDOW_OPTIONS:
        b = tk.Label(window_box, text=label, font=("Segoe UI", 8, "bold"),
                     bg=TEMA["btn_sync"] if h_ == state['window_hours'] else TEMA["btn_reset"],
                     fg="#ffffff" if h_ == state['window_hours'] else TEMA["fg_text"],
                     padx=10, pady=4, cursor="hand2")
        b.pack(side="left", padx=1)
        b.bind("<Button-1>", lambda _e, hh=h_: set_window(hh))
        window_btns[h_] = b

    fleet_box = tk.Frame(controls, bg=TEMA["bg"])
    fleet_box.pack(side="right")
    add_btn = tk.Button(fleet_box, text="+ Adicionar", command=lambda: None,
                        bg=TEMA["btn_sync"], fg="#ffffff", relief="flat", bd=0,
                        font=("Segoe UI", 8, "bold"), padx=10, pady=4, cursor="hand2")
    add_btn.pack(side="right")
    add_btn._n, add_btn._h = TEMA["btn_sync"], TEMA["btn_sync_h"]
    add_btn.bind("<Enter>", lambda _e: add_btn.config(bg=add_btn._h))
    add_btn.bind("<Leave>", lambda _e: add_btn.config(bg=add_btn._n))
    chips_frame = tk.Frame(fleet_box, bg=TEMA["bg"])
    chips_frame.pack(side="right", padx=(0, 8))
    tk.Label(fleet_box, text="Fleet:", font=("Segoe UI", 8, "bold"),
             fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="right", padx=(0, 4))

    # Cards
    cards_row = tk.Frame(dlg, bg=TEMA["bg"])
    cards_row.pack(fill="x", padx=12, pady=(6, 6))
    card_isk = _StatCard(cards_row, "TOTAL ISK", TEMA["fg_normal"])
    card_isk.pack(side="left", expand=True, fill="x", padx=(0, 4))
    card_rate = _StatCard(cards_row, "ISK/HORA", TEMA["fg_live"])
    card_rate.pack(side="left", expand=True, fill="x", padx=4)
    card_kills = _StatCard(cards_row, "EVENTOS BOUNTY", TEMA["fg_sync"])
    card_kills.pack(side="left", expand=True, fill="x", padx=4)
    card_dmg = _StatCard(cards_row, "DANO", TEMA["fg_orange"])
    card_dmg.pack(side="left", expand=True, fill="x", padx=(4, 0))

    dashboard_cards = (card_isk, card_rate, card_kills, card_dmg)
    for card in dashboard_cards: card.pack_forget()
    def layout_cards(event=None):
        columns = 4 if cards_row.winfo_width() >= 1000 else 2
        for column in range(4): cards_row.columnconfigure(column, weight=1 if column < columns else 0, uniform="kpi")
        for index, card in enumerate(dashboard_cards):
            card.grid(row=index // columns, column=index % columns, sticky="nsew", padx=4, pady=4)
    cards_row.bind("<Configure>", layout_cards)
    _DashboardTooltip(card_rate, "ISK/h = ISK recebido / duração entre o primeiro e o último registro do log no período. Inclui pausas; não estima tempo ativo. Fleet usa a maior duração individual.")
    _DashboardTooltip(card_kills, "Eventos agrupam entradas de bounty em janelas de até 2 segundos. Não representam uma contagem confirmada de NPCs destruídos.")
    _DashboardTooltip(card_isk, lambda: "Total exato: " + _fmt_isk(_aggregate_fleet(state.get('stats', []))['total_isk']) + " ISK")

    # Área dividida: gráficos (esquerda) | detalhes (direita)
    paned = tk.PanedWindow(dlg, orient="horizontal", sashwidth=6,
                           bg=TEMA["bg"], bd=0, sashrelief="flat")
    paned.pack(fill="both", expand=True, padx=12, pady=(4, 4))

    charts_frame = tk.Frame(paned, bg=TEMA["bg"])
    paned.add(charts_frame, minsize=380, width=560)
    charts_scroll = _ScrollFrame(charts_frame, bg=TEMA["bg"])
    charts_scroll.pack(fill="both", expand=True)

    bar_isk = _BarChart(charts_scroll.inner, "💰 ISK por personagem")
    bar_isk.pack(fill="x", pady=(4, 8))
    heatmap = _HeatmapChart(charts_scroll.inner, "🔥 Atividade de bounty")
    heatmap.pack(fill="x", pady=(0, 8))
    bar_dmg = _BarChart(charts_scroll.inner, "⚔ Dano por personagem")
    bar_dmg.pack(fill="x", pady=(0, 8))

    detail_frame = tk.Frame(paned, bg=TEMA["bg"])
    paned.add(detail_frame, minsize=300, width=420)
    detail_header = tk.Frame(detail_frame, bg=TEMA["bg"])
    detail_header.pack(fill="x", pady=(4, 6))
    tk.Label(detail_header, text="📋 DETALHAMENTO", font=("Segoe UI", 9, "bold"),
             fg=TEMA["fg_text"], bg=TEMA["bg"], anchor="w").pack(side="left")
    selected_label = tk.Label(detail_header, text="Fleet", font=("Segoe UI", 8),
                              fg=TEMA["fg_hint"], bg=TEMA["bg"], anchor="e")
    selected_label.pack(side="right")
    selector_frame = tk.Frame(detail_frame, bg=TEMA["bg"])
    selector_frame.pack(fill="x", pady=(0, 6))
    style = ttk.Style(dlg)
    style.configure("Analytics.TNotebook", background=TEMA["bg"], borderwidth=0)
    style.configure("Analytics.TNotebook.Tab", padding=(10, 7), font=("Segoe UI", 9))
    notebook = ttk.Notebook(detail_frame, style="Analytics.TNotebook")
    notebook.pack(fill="both", expand=True)
    tab_bodies = {}
    for tab_name in ("Economia", "Combate", "NPCs", "Eventos"):
        page = _ScrollFrame(notebook, bg=TEMA["bg_header"])
        notebook.add(page, text=tab_name)
        tab_bodies[tab_name] = page.inner
    detail_body = tab_bodies["Economia"]
    detail_state = {'selected': '__fleet__', 'buttons': []}

    def clear_detail():
        nonlocal detail_body
        for body in tab_bodies.values():
            for widget in body.winfo_children(): widget.destroy()
        detail_body = tab_bodies["Economia"]

    def section_title(parent_, title, subtitle=None):
        nonlocal detail_body
        category = "Combate" if "COMBATE" in title else "NPCs" if "ALVOS" in title else "Eventos" if any(word in title for word in ("ALERTAS", "PAYOUTS", "LOGS")) else "Economia"
        detail_body = tab_bodies[category]
        parent_ = detail_body
        box = tk.Frame(parent_, bg=TEMA["bg_header"])
        box.pack(fill="x", padx=8, pady=(10, 4))
        tk.Label(box, text=title, font=("Segoe UI", 9, "bold"),
                 fg=TEMA["fg_sync"], bg=TEMA["bg_header"], anchor="w").pack(fill="x")
        if subtitle:
            tk.Label(box, text=subtitle, font=("Segoe UI", 7),
                     fg=TEMA["fg_hint"], bg=TEMA["bg_header"], anchor="w",
                     wraplength=340, justify="left").pack(fill="x", pady=(2, 0))
        return box

    def metric_grid(parent_, values):
        grid = tk.Frame(parent_, bg=TEMA["bg_header"])
        grid.pack(fill="x", padx=6, pady=2)
        for idx, (label, value, color) in enumerate(values):
            cell = tk.Frame(grid, bg=TEMA["card_bg"], padx=8, pady=7)
            cell.grid(row=idx // 2, column=idx % 2, sticky="nsew",
                      padx=2, pady=2)
            grid.grid_columnconfigure(idx % 2, weight=1, uniform="metric")
            tk.Label(cell, text=label.upper(), font=("Segoe UI", 7, "bold"),
                     fg=TEMA["fg_hint"], bg=TEMA["card_bg"], anchor="w").pack(fill="x")
            tk.Label(cell, text=str(value), font=("Segoe UI", 11, "bold"),
                     fg=color, bg=TEMA["card_bg"], anchor="w",
                     wraplength=155).pack(fill="x")

    def detail_line(parent_, label, value, color=None):
        row = tk.Frame(parent_, bg=TEMA["bg_header"])
        row.pack(fill="x", padx=12, pady=2)
        tk.Label(row, text=label, font=("Segoe UI", 8), fg=TEMA["fg_hint"],
                 bg=TEMA["bg_header"], anchor="w").pack(side="left")
        tk.Label(row, text=str(value), font=("Segoe UI", 8, "bold"),
                 fg=color or TEMA["fg_text"], bg=TEMA["bg_header"],
                 anchor="e", justify="right", wraplength=190).pack(side="right")

    def render_member_detail(st):
        clear_detail()
        name = st.get('name', 'Personagem')
        selected_label.config(text=name)
        if st.get('error'):
            section_title(detail_body, "⚠ SEM DADOS")
            detail_line(detail_body, "Status", st['error'], TEMA["fg_warn"])
            return
        section_title(detail_body, "💰 DESEMPENHO ECONÔMICO")
        metric_grid(detail_body, [
            ("Total recebido", _fmt_isk(st.get('total_isk', 0)) + " ISK", TEMA["fg_normal"]),
            ("Rendimento/h", _fmt_isk(st.get('isk_per_hour', 0)) + " ISK", TEMA["fg_live"]),
            ("Rendimento/min", _fmt_isk(st.get('isk_per_min', 0)) + " ISK", TEMA["fg_text"]),
            ("Maior bounty", _fmt_isk(st.get('biggest_bounty', (0,))[0]) + " ISK" if st.get('biggest_bounty') else "—", TEMA["fg_sync"]),
        ])
        section_title(detail_body, "📈 ATIVIDADE")
        detail_line(detail_body, "Período", (f"{st['session_start']:%d/%m %H:%M} – {st['session_end']:%H:%M}" if st.get('session_start') else "—"))
        detail_line(detail_body, "Duração analisada", _fmt_duration(st.get('duration_s', 0)))
        detail_line(detail_body, "Ciclos de 20 min", st.get('cycle_count', 0))
        detail_line(detail_body, "Entradas de bounty", st.get('bounty_entries', 0))
        detail_line(detail_body, "Eventos de bounty", len(st.get('bounty_events', [])))
        detail_line(detail_body, "Segundos com bounty", st.get('bounty_seconds', 0))
        section_title(detail_body, "⚔ COMBATE")
        metric_grid(detail_body, [
            ("Dano causado", f"{int(st.get('damage_dealt', 0)):,}".replace(',', '.'), TEMA["fg_orange"]),
            ("Dano recebido", f"{int(st.get('damage_taken', 0)):,}".replace(',', '.'), TEMA["fg_warn"]),
            ("Acertos causados", st.get('hits_dealt', 0), TEMA["fg_text"]),
            ("Acertos recebidos", st.get('hits_taken', 0), TEMA["fg_text"]),
        ])
        detail_line(detail_body, "Tipos de NPC", len(st.get('enemies', {})))
        section_title(detail_body, "🎯 TOP 5 ALVOS", "Ordenados pelo dano causado")
        enemies = sorted(st.get('enemies', {}).items(), key=lambda kv: -kv[1].get('damage', 0))[:5]
        if enemies:
            for i, (enemy, data) in enumerate(enemies, 1):
                detail_line(detail_body, f"{i}. {enemy}", f"{int(data.get('damage', 0)):,}".replace(',', '.') + f" · {data.get('hits', 0)} acertos")
        else:
            detail_line(detail_body, "Alvos registrados", "Nenhum")
        alerts = st.get('named_engaged', [])
        bursts = st.get('bursts', [])
        if alerts or bursts:
            section_title(detail_body, "⚠ ALERTAS E EVENTOS")
            for enemy in alerts:
                detail_line(detail_body, "Oficial nomeado", enemy, TEMA["fg_alerta"])
            for burst in bursts[-5:]:
                detail_line(detail_body, f"Burst · {burst['start']:%H:%M:%S}",
                            f"{burst['waves']} ondas / {burst['duration_s']}s", TEMA["fg_orange"])
        if st.get('payouts_total'):
            section_title(detail_body, "🧾 HISTÓRICO DE PAYOUTS")
            detail_line(detail_body, "Registros", st.get('payouts_total', 0))
            for payout in st.get('payouts_recent', [])[-5:]:
                detail_line(detail_body, payout.get('kind', 'payout').title(), payout.get('ts', '—').replace('T', ' '))

    def render_fleet_detail(stats_list):
        clear_detail()
        valid_stats = [x for x in stats_list if not x.get('error')]
        agg = _aggregate_fleet(valid_stats)
        selected_label.config(text=f"{agg['members']} ativo(s)")
        if not valid_stats:
            section_title(detail_body, "⚠ SEM DADOS")
            detail_line(detail_body, "Status", "Nenhum personagem com log válido", TEMA["fg_warn"])
            return
        section_title(detail_body, "💰 RESUMO DA FLEET")
        metric_grid(detail_body, [
            ("ISK total", _fmt_isk(agg['total_isk']) + " ISK", TEMA["fg_normal"]),
            ("ISK por hora", _fmt_isk(agg['isk_per_hour']) + " ISK", TEMA["fg_live"]),
            ("Eventos bounty", agg['kills'], TEMA["fg_sync"]),
            ("Dano causado", f"{agg['damage_dealt']:,}".replace(',', '.'), TEMA["fg_orange"]),
        ])
        section_title(detail_body, "👥 PRODUÇÃO POR PERSONAGEM", "Selecione um personagem acima para abrir o detalhamento individual")
        ranked = sorted(valid_stats, key=lambda x: -int(x.get('total_isk', 0) or 0))
        max_isk = max((int(x.get('total_isk', 0) or 0) for x in ranked), default=1) or 1
        for idx, member in enumerate(ranked, 1):
            row = tk.Frame(detail_body, bg=TEMA["card_bg"], padx=8, pady=6)
            row.pack(fill="x", padx=8, pady=2)
            tk.Label(row, text=f"{idx}. {member.get('name', '?')}",
                     font=("Segoe UI", 8, "bold"), fg=TEMA["fg_text"],
                     bg=TEMA["card_bg"], anchor="w").pack(fill="x")
            amount = int(member.get('total_isk', 0) or 0)
            bar = tk.Frame(row, bg=TEMA["progress_bg"], height=6)
            bar.pack(fill="x", pady=(4, 3)); bar.pack_propagate(False)
            tk.Frame(bar, bg=TEMA["fg_live"]).place(x=0, y=0, relwidth=amount / max_isk, relheight=1)
            tk.Label(row, text=f"{_fmt_isk(amount)} ISK  ·  {_fmt_isk(member.get('isk_per_hour', 0))} ISK/h  ·  {amount / agg['total_isk'] * 100 if agg['total_isk'] else 0:.1f}%",
                     font=("Segoe UI", 7), fg=TEMA["fg_hint"],
                     bg=TEMA["card_bg"], anchor="w").pack(fill="x")
        section_title(detail_body, "⚔ COMBATE CONSOLIDADO")
        detail_line(detail_body, "Dano causado", f"{agg['damage_dealt']:,}".replace(',', '.'), TEMA["fg_orange"])
        detail_line(detail_body, "Dano recebido", f"{agg['damage_taken']:,}".replace(',', '.'), TEMA["fg_warn"])
        detail_line(detail_body, "Acertos causados", agg['hits_dealt'])
        detail_line(detail_body, "Acertos recebidos", agg['hits_taken'])
        missing = [m.get('name') for m in state['members'] if m.get('missing')]
        if missing:
            section_title(detail_body, "⚠ LOGS NÃO ENCONTRADOS")
            for name in missing:
                detail_line(detail_body, "Personagem", name, TEMA["fg_alerta"])

    def render_selector(stats_list):
        for widget in selector_frame.winfo_children(): widget.destroy()
        detail_state['buttons'] = []
        for col in range(3):
            selector_frame.grid_columnconfigure(col, weight=1, uniform="selector")

        options = [("Fleet", "__fleet__", None)]
        options.extend((st.get('name', '?')[:14], st.get('name', '?'),
                        TEMA["fg_alerta"] if st.get('error') else TEMA["fg_text"])
                       for st in stats_list)
        for idx, (label, key, color) in enumerate(options):
            active = detail_state['selected'] == key
            b = tk.Button(selector_frame, text=label,
                          command=lambda k=key: select_detail(k),
                          bg=TEMA["btn_sync"] if active else TEMA["btn_reset"],
                          fg="#ffffff" if active else (color or TEMA["fg_text"]),
                          activebackground=TEMA["btn_sync_h"], activeforeground="#ffffff",
                          relief="flat", bd=0, font=("Segoe UI", 8, "bold"),
                          padx=5, pady=4, cursor="hand2")
            b.grid(row=idx // 3, column=idx % 3, sticky="ew", padx=2, pady=2)
            detail_state['buttons'].append(b)

    def select_detail(key):
        detail_state['selected'] = key
        stats_list = state.get('stats', [])
        render_selector(stats_list)
        if key == '__fleet__':
            render_fleet_detail(stats_list)
        else:
            selected = next((x for x in stats_list if x.get('name') == key), None)
            if selected: render_member_detail(selected)

    # Footer
    footer = tk.Frame(dlg, bg=TEMA["bg"])
    footer.pack(fill="x", padx=12, pady=(0, 10))
    status_label = tk.Label(footer, text="Pronto · horários UTC", bg=TEMA["bg"], fg=TEMA["fg_hint"], font=("Segoe UI", 8))
    status_label.pack(side="left")
    loading_bar = ttk.Progressbar(dlg, mode="indeterminate")
    def mk_btn(text, cmd, primary=False):
        bg = TEMA["btn_sync"] if primary else TEMA["btn_reset"]
        hb = TEMA["btn_sync_h"] if primary else TEMA["btn_reset_h"]
        b = tk.Button(footer, text=text, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hb, activeforeground="#ffffff",
                      relief="flat", bd=0,
                      font=("Segoe UI", 9, "bold" if primary else "normal"),
                      padx=14, pady=5, cursor="hand2")
        b._n, b._h = bg, hb
        b.bind("<Enter>", lambda _e: b.config(bg=b._h))
        b.bind("<Leave>", lambda _e: b.config(bg=b._n))
        return b
    mk_btn("🔄 Recalcular (F5)", lambda: refresh(), primary=True).pack(side="right")
    mk_btn("Fechar", dlg.destroy).pack(side="right", padx=(0, 6))

    # ---- helpers ----
    def all_members():
        members = []
        if char_name and log_file:
            members.append({'name': char_name, 'log_file': log_file,
                            'missing': False, 'is_own': True})
        seen = {char_name.lower()} if char_name else set()
        for name in state['fleet']:
            if name.lower() in seen: continue
            seen.add(name.lower())
            m = _resolve_member(name); m['is_own'] = False
            members.append(m)
        return members

    def render_chips(members):
        for w in chips_frame.winfo_children(): w.destroy()
        for m in members[:2]:
            missing = m.get('missing')
            bg = TEMA["btn_danger"] if missing else TEMA["btn_sync"]
            chip = tk.Frame(chips_frame, bg=bg)
            chip.pack(side="left", padx=2, pady=2)
            tk.Label(chip, text=m['name'][:16], font=("Segoe UI", 8, "bold"),
                     fg="#ffffff", bg=bg, padx=6, pady=2).pack(side="left")
            if not m.get('is_own'):
                x = tk.Label(chip, text="✕", font=("Segoe UI", 8, "bold"),
                             fg="#ffffff", bg=bg, cursor="hand2", padx=4)
                x.pack(side="left")
                x.bind("<Button-1>", lambda _e, n=m['name']: remove_member(n))

        if len(members) > 2:
            menu_button = tk.Menubutton(chips_frame, text=f"+{len(members)-2} membros ▾", bg=TEMA["btn_reset"], fg=TEMA["fg_text"], relief="flat")
            menu_button.pack(side="left", padx=3)
            menu = tk.Menu(menu_button, tearoff=False)
            menu_button.configure(menu=menu)
            for member in members[2:]:
                menu.add_command(label="Detalhar " + member['name'], command=lambda n=member['name']: select_detail(n))
                if not member.get('is_own'):
                    menu.add_command(label="Remover " + member['name'], command=lambda n=member['name']: remove_member(n))

    def remove_member(name):
        state['fleet'] = [n for n in state['fleet'] if n.lower() != name.lower()]
        _save_fleet_names(state['fleet'])
        refresh()

    def on_added(name):
        if not name: return
        low = name.lower()
        if char_name and low == char_name.lower(): return
        if any(n.lower() == low for n in state['fleet']): return
        state['fleet'].append(name)
        _save_fleet_names(state['fleet'])
        refresh()

    def add_member_click(_e=None):
        _show_add_fleet_dialog(dlg, state['fleet'], char_name, on_added)

    add_btn.config(command=add_member_click)

    def display(stats_list, since):
        valid = [s for s in stats_list if not s.get('error')]
        missing = [m['name'] for m in state['members'] if m.get('missing')]

        if valid:
            agg = _aggregate_fleet(valid)
            sub = f"{agg['members']} membro(s)"
            card_isk.set(_compact_number(agg['total_isk']), sub + " · ISK")
            card_rate.set(_compact_number(agg['isk_per_hour']), "ISK/h · duração do log")
            card_kills.set(str(agg['kills']), "eventos")
            card_dmg.set(_compact_number(agg['damage_dealt']), "dano causado")
        else:
            for c in (card_isk, card_rate, card_kills, card_dmg):
                c.set("—", "sem dados")

        palette = [TEMA["fg_live"], TEMA["fg_sync"], TEMA["fg_orange"],
                   TEMA["fg_normal"], TEMA["accent_alert"], TEMA["fg_warn"]]
        items_isk = []
        for i, s in enumerate(sorted(valid,
                                     key=lambda x: -(x.get('total_isk') or 0))):
            items_isk.append((s.get('name', '?')[:18],
                              int(s.get('total_isk') or 0),
                              palette[i % len(palette)]))
        bar_isk.set_data(items_isk)

        items_dmg = []
        for i, s in enumerate(sorted(valid,
                                     key=lambda x: -(x.get('damage_dealt') or 0))):
            items_dmg.append((s.get('name', '?')[:18],
                              int(s.get('damage_dealt') or 0),
                              palette[i % len(palette)]))
        bar_dmg.set_data(items_dmg)

        if valid:
            if since is not None:
                start = since; end = _utc_now()
            else:
                starts = [s['session_start'] for s in valid if s.get('session_start')]
                ends = [s['session_end'] for s in valid if s.get('session_end')]
                start = min(starts) if starts else None
                end = max(ends) if ends else None
            heatmap.set_data(valid, start, end)
        else:
            heatmap.set_data([], None, None)

        # O painel lateral agora é navegável: visão consolidada + seleção individual.
        previous = detail_state.get('selected', '__fleet__')
        if previous != '__fleet__' and not any(x.get('name') == previous for x in stats_list):
            previous = '__fleet__'
        detail_state['selected'] = previous
        render_selector(stats_list)
        if previous == '__fleet__':
            render_fleet_detail(stats_list)
        else:
            selected = next((x for x in stats_list if x.get('name') == previous), None)
            render_member_detail(selected) if selected else render_fleet_detail(stats_list)
        render_chips(state['members'])

    def refresh():
        if state['loading']:
            state['pending'] = True
            return
        state['loading'] = True
        status_label.config(text='Analisando Gamelogs…')
        loading_bar.pack(fill='x', before=footer)
        loading_bar.start(12)
        state['gen'] += 1
        gen = state['gen']

        for c in (card_isk, card_rate, card_kills, card_dmg):
            c.set("⏳", "")
        bar_isk.set_data([]); bar_dmg.set_data([])
        heatmap.set_data([], None, None)
        clear_detail()
        selected_label.config(text="Atualizando…")
        tk.Label(detail_body, text="⏳ Analisando logs…", font=("Segoe UI", 9),
                 fg=TEMA["fg_hint"], bg=TEMA["bg_header"], padx=12, pady=16).pack(anchor="w")

        members = all_members()
        state['members'] = members
        hours = state['window_hours']
        since = _utc_now() - timedelta(hours=hours) if hours > 0 else None

        def worker():
            stats_list = []
            for m in members:
                if m.get('log_file') and not m.get('missing'):
                    try:
                        s = build_dashboard(m['log_file'], char=m['name'],
                                            self_name=m['name'], since=since)
                        s['name'] = m['name']
                        stats_list.append(s)
                    except Exception as exc:
                        stats_list.append({'name': m['name'], 'error': str(exc),
                                           'total_isk': 0})
                else:
                    stats_list.append({'name': m['name'],
                                       'error': 'log não encontrado',
                                       'total_isk': 0})
            q.put((gen, stats_list, since))
        threading.Thread(target=worker, daemon=True).start()

        def poll():
            try: got_gen, stats_r, since_r = q.get_nowait()
            except queue.Empty:
                if dlg.winfo_exists(): dlg.after(80, poll)
                return
            if got_gen != state['gen']: return
            state['loading'] = False
            state['stats'] = stats_r
            if dlg.winfo_exists():
                loading_bar.stop()
                loading_bar.pack_forget()
                display(stats_r, since_r)
                errors = sum(bool(item.get('error')) for item in stats_r)
                status_label.config(text=f"Atualizado {_utc_now():%H:%M:%S} UTC · {errors} sem dados")
                if state.pop('pending', False): refresh()
        dlg.after(80, poll)

    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    dlg.bind("<F5>", lambda _e: refresh())
    refresh()
    return state, dlg


def _show_add_fleet_dialog(parent, existing, char_name, on_added):
    d = tk.Toplevel(parent)
    d.title("Adicionar à fleet")
    d.configure(bg=TEMA["bg"])
    d.resizable(True, True)
    d.minsize(440, 420)
    try: d.attributes("-topmost", True)
    except tk.TclError: pass

    parent.update_idletasks()
    px, py = parent.winfo_x(), parent.winfo_y()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    w, h = 480, 540
    d.geometry(f"{w}x{h}+{max(px + (pw - w) // 2, 0)}+{max(py + (ph - h) // 2, 0)}")

    tk.Label(d, text="  ➕  ADICIONAR À FLEET", font=("Segoe UI", 10, "bold"),
             fg=TEMA["fg_text"], bg=TEMA["bg_header"],
             anchor="w", padx=10, pady=6).pack(fill="x")
    tk.Frame(d, bg=TEMA["accent_rating"], height=2).pack(fill="x")

    body = tk.Frame(d, bg=TEMA["bg"])
    body.pack(fill="both", expand=True, padx=14, pady=10)

    tk.Label(body, text="Clique no personagem para adicionar:",
             font=("Segoe UI", 9), fg=TEMA["fg_hint"],
             bg=TEMA["bg"], anchor="w").pack(fill="x", pady=(0, 6))

    status = tk.Label(body, text="lendo Gamelogs…", font=("Segoe UI", 8),
                      fg=TEMA["fg_hint"], bg=TEMA["bg"], anchor="w")
    status.pack(fill="x", pady=(0, 6))

    scroll = _ScrollFrame(body, bg=TEMA["bg"])
    scroll.pack(fill="both", expand=True)

    lb_q = queue.Queue()
    def worker():
        try: data = scan_listeners()
        except Exception: data = []
        lb_q.put(data)
    threading.Thread(target=worker, daemon=True).start()

    existing_lower = {n.lower() for n in existing}
    if char_name: existing_lower.add(char_name.lower())

    def pick(name):
        if not name: return
        d.destroy()
        on_added(name)

    def reload_list():
        status.config(text="recarregando…", fg=TEMA["fg_hint"])
        for w_ in scroll.inner.winfo_children(): w_.destroy()
        threading.Thread(target=worker, daemon=True).start()
        d.after(80, poll)

    def poll():
        try: data = lb_q.get_nowait()
        except queue.Empty:
            if d.winfo_exists(): d.after(80, poll)
            return
        if not d.winfo_exists(): return
        for w_ in scroll.inner.winfo_children(): w_.destroy()
        available = [x for x in data if x['name'].lower() not in existing_lower]
        if not available:
            status.config(text="Nenhum personagem novo detectado.",
                          fg=TEMA["fg_hint"])
            return
        status.config(text=f"{len(available)} personagem(ns) — clique para adicionar.",
                      fg=TEMA["fg_sync"])
        for item in available:
            name = item['name']
            has_session = bool(item.get('anchor'))
            card = tk.Frame(scroll.inner, bg=TEMA["card_bg"], cursor="hand2")
            card.pack(fill="x", pady=3)
            inner = tk.Frame(card, bg=TEMA["card_bg"])
            inner.pack(fill="x", padx=10, pady=8)
            avatar = tk.Canvas(inner, width=32, height=32, bg=TEMA["card_bg"],
                               highlightthickness=0, bd=0)
            avatar.pack(side="left", padx=(0, 10))
            avatar.create_oval(1, 1, 31, 31, fill=TEMA["accent_rating"],
                               outline="", width=0)
            avatar.create_text(16, 16, text=(name[0].upper() if name else "?"),
                               fill="#ffffff", font=("Segoe UI", 12, "bold"))
            text = tk.Frame(inner, bg=TEMA["card_bg"])
            text.pack(side="left", fill="x", expand=True)
            nl = tk.Label(text, text=name, font=("Segoe UI", 10, "bold"),
                          fg=TEMA["fg_text"], bg=TEMA["card_bg"], anchor="w")
            nl.pack(fill="x")
            sl = tk.Label(text, text="sessão ativa" if has_session else "sem sessão",
                          font=("Segoe UI", 8),
                          fg=TEMA["fg_live"] if has_session else TEMA["fg_hint"],
                          bg=TEMA["card_bg"], anchor="w")
            sl.pack(fill="x")
            widgets = [card, inner, text, nl, sl]
            def enter(_e, ws=widgets):
                for x in ws: x.config(bg=TEMA["card_hover"])
            def leave(_e, ws=widgets):
                for x in ws: x.config(bg=TEMA["card_bg"])
            def click(_e, n=name): pick(n)
            for x in widgets + [avatar]:
                x.bind("<Enter>", enter); x.bind("<Leave>", leave)
                x.bind("<Button-1>", click)

    footer = tk.Frame(body, bg=TEMA["bg"])
    footer.pack(fill="x", pady=(8, 0))
    def mk(t, cmd, primary=False):
        bg = TEMA["btn_sync"] if primary else TEMA["btn_reset"]
        hb = TEMA["btn_sync_h"] if primary else TEMA["btn_reset_h"]
        b = tk.Button(footer, text=t, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hb, activeforeground="#ffffff",
                      relief="flat", bd=0,
                      font=("Segoe UI", 9, "bold" if primary else "normal"),
                      padx=14, pady=5, cursor="hand2")
        b._n, b._h = bg, hb
        b.bind("<Enter>", lambda _e: b.config(bg=b._h))
        b.bind("<Leave>", lambda _e: b.config(bg=b._n))
        return b
    mk("Fechar", d.destroy).pack(side="right", padx=(4, 0))
    mk("🔄 Recarregar", reload_list, primary=True).pack(side="right")
    d.bind("<Escape>", lambda _e: d.destroy())
    d.after(80, poll)


# ===========================================================================
# Helpers UI
# ===========================================================================
def _bind_drag(widget, root):
    def start(e): widget._dx, widget._dy = e.x, e.y
    def move(e):
        x = root.winfo_x() + (e.x - widget._dx)
        y = root.winfo_y() + (e.y - widget._dy)
        root.geometry(f"+{x}+{y}")
    widget.bind("<Button-1>", start)
    widget.bind("<B1-Motion>", move)


def _human_ago(dt):
    if not dt: return "inativa"
    diff = (_utc_now() - dt).total_seconds()
    if diff < 0: return "futuro?"
    if diff < 60: return f"há {int(diff)}s"
    if diff < 3600: return f"há {int(diff // 60)}m"
    return f"há {int(diff // 3600)}h"


def _make_close_btn(parent, bg, on_close, small=False):
    s = 8 if small else 9
    c = tk.Label(parent, text="✕", font=("Segoe UI", s, "bold"),
                 fg=TEMA["fg_hint"], bg=bg, cursor="hand2",
                 padx=6 if small else 8, pady=2)
    c.pack(side="right")
    c.bind("<Button-1>", lambda _e: on_close())
    c.bind("<Enter>", lambda _e: c.config(fg=TEMA["btn_danger"]))
    c.bind("<Leave>", lambda _e: c.config(fg=TEMA["fg_hint"]))
    return c


def _make_gear_btn(parent, bg, on_click, small=False):
    s = 8 if small else 9
    g = tk.Label(parent, text="⚙", font=("Segoe UI", s),
                 fg=TEMA["fg_hint"], bg=bg, cursor="hand2", padx=4, pady=2)
    g.pack(side="right")
    g.bind("<Button-1>", on_click)
    g.bind("<Enter>", lambda _e: g.config(fg=TEMA["fg_text"]))
    g.bind("<Leave>", lambda _e: g.config(fg=TEMA["fg_hint"]))
    return g


class EveTimeDialog(tk.Toplevel):
    def __init__(self, parent, on_ok, header=None, action_label="Sincronizar",
                 reference_now=None):
        super().__init__(parent)
        self.on_ok = on_ok
        self.reference_now = reference_now
        self.title("EVE Timer · horário EVE")
        self.configure(bg=TEMA["bg"])
        self.resizable(False, False)
        self.attributes("-topmost", True)
        parent.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        px, py = parent.winfo_x(), parent.winfo_y()
        w, h = 300, 180
        self.geometry(f"{w}x{h}+{px + (pw - w) // 2}+{py + (ph - h) // 2}")
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=16, pady=12)
        tk.Label(body, text=header or "Último payout — horário EVE (UTC)",
                 font=("Segoe UI", 9, "bold"),
                 fg=TEMA["fg_text"], bg=TEMA["bg"]).pack(anchor="w")
        tk.Label(body, text="Ex: 16:55 · 16:55:30 · 2024.11.08 16:55:00",
                 font=("Segoe UI", 7), fg=TEMA["fg_hint"],
                 bg=TEMA["bg"]).pack(anchor="w", pady=(2, 8))
        self.entry = tk.Entry(body, font=("Consolas", 14),
                              bg=TEMA["bg_header"], fg=TEMA["fg_text"],
                              insertbackground=TEMA["fg_text"],
                              relief="flat", justify="center")
        self.entry.pack(fill="x", ipady=6)
        self.entry.insert(0, (self.reference_now or _utc_now()).strftime("%H:%M:%S"))
        self.entry.focus_set(); self.entry.select_range(0, "end")
        self.entry.bind("<Return>", lambda _e: self._confirm())
        self.error = tk.Label(body, text="", font=("Segoe UI", 7),
                              fg=TEMA["fg_error"], bg=TEMA["bg"])
        self.error.pack(anchor="w", pady=(4, 0))
        btns = tk.Frame(body, bg=TEMA["bg"]); btns.pack(fill="x", pady=(8, 0))
        tk.Button(btns, text="Cancelar", command=self.destroy,
                  bg=TEMA["btn_reset"], fg="#ffffff",
                  activebackground=TEMA["btn_reset_h"], activeforeground="#ffffff",
                  relief="flat", bd=0, font=("Segoe UI", 9),
                  padx=14, pady=4, cursor="hand2").pack(side="right", padx=(4, 0))
        tk.Button(btns, text=action_label, command=self._confirm,
                  bg=TEMA["btn_sync"], fg="#ffffff",
                  activebackground=TEMA["btn_sync_h"], activeforeground="#ffffff",
                  relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                  padx=14, pady=4, cursor="hand2").pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set(); self.lift(); self.focus_force()

    def _confirm(self):
        raw = self.entry.get().strip()
        if self.reference_now is not None:
            # F11: horário UTC usado apenas como âncora de sincronização.
            # Reobtém o relógio ao confirmar (o diálogo pode ficar aberto).
            now_eve = _sane_now_eve(self.reference_log_path)[0] if getattr(
                self, "reference_log_path", None) else _utc_now()
            try:
                ts = _resolve_eve_payout_time(raw, now_eve)
            except ValueError as exc:
                self.error.config(text=str(exc)); return
        else:
            ts = parse_eve_time(raw)
            if ts is None:
                self.error.config(text="Formato inválido."); return
        self.destroy(); self.on_ok(ts)


class App:
    def __init__(self, root):
        self.root = root; self.root.title("EVE Timer")
        self.root.configure(bg=TEMA["bg"]); self.frame = None
    def _show(self, factory):
        if self.frame is not None:
            old, self.frame = self.frame, None; old.destroy()
        self.frame = factory()
    def show_start(self): self._show(lambda: StartFrame(self.root, self))
    def show_picker(self): self._show(lambda: PickerFrame(self.root, self))
    def show_timer(self, sync=None): self._show(lambda: TimerFrame(self.root, self, sync))


class StartFrame(tk.Frame):
    def __init__(self, root, app):
        super().__init__(root, bg=TEMA["bg"])
        self.app = app; self.pack(fill="both", expand=True)
        root.geometry(f"{WIN_START_W}x{WIN_START_H}+40+40")
        root.resizable(False, False); root.attributes("-topmost", True)
        root.overrideredirect(True)
        header = tk.Frame(self, bg=TEMA["bg_header"], height=30)
        header.pack(fill="x", side="top"); header.pack_propagate(False)
        tf = tk.Frame(header, bg=TEMA["bg_header"]); tf.pack(side="left", padx=14)
        tk.Label(tf, text="⏱", font=("Segoe UI Emoji", 12),
                 fg=TEMA["fg_normal"], bg=TEMA["bg_header"]).pack(side="left")
        tk.Label(tf, text="  EVE TIMER", font=("Segoe UI", 10, "bold"),
                 fg=TEMA["fg_text"], bg=TEMA["bg_header"]).pack(side="left")
        _make_close_btn(header, TEMA["bg_header"], root.destroy)
        tk.Frame(self, bg=TEMA["accent_rating"], height=2).pack(fill="x")
        _bind_drag(header, root)
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=16, pady=14)
        tk.Label(body, text="Escolha o modo", font=("Segoe UI", 8),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(anchor="w", pady=(0, 10))
        self._card(body, "▶", "Manual", "Timer de 20 min, sem sincronização",
                   TEMA["btn_start"], TEMA["btn_start_h"], lambda: app.show_timer(None))
        self._card(body, "🎯", "Automático", "Âncora no 1º payout ou horário EVE",
                   TEMA["btn_sync"], TEMA["btn_sync_h"], app.show_picker)
        self.after(50, lambda: apply_round_corners(root, 14))
    def _card(self, parent, icon, title, subtitle, bg, hover, cmd):
        card = tk.Frame(parent, bg=bg, cursor="hand2", height=54)
        card.pack(fill="x", pady=5); card.pack_propagate(False)
        inner = tk.Frame(card, bg=bg)
        inner.pack(fill="both", expand=True, padx=14, pady=10)
        tk.Label(inner, text=icon, font=("Segoe UI Emoji", 20),
                 bg=bg, fg="#ffffff", width=2).pack(side="left", padx=(0, 12))
        text = tk.Frame(inner, bg=bg); text.pack(side="left", fill="x", expand=True)
        tl = tk.Label(text, text=title, font=("Segoe UI", 11, "bold"),
                      bg=bg, fg="#ffffff", anchor="w"); tl.pack(fill="x")
        sl = tk.Label(text, text=subtitle, font=("Segoe UI", 7),
                      bg=bg, fg="#d0d7de", anchor="w"); sl.pack(fill="x")
        widgets = [card, inner, text, tl, sl]
        for w in widgets:
            w.bind("<Enter>", lambda _e: [x.config(bg=hover) for x in widgets])
            w.bind("<Leave>", lambda _e: [x.config(bg=bg) for x in widgets])
            w.bind("<Button-1>", lambda _e: cmd())


class PickerFrame(tk.Frame):
    def __init__(self, root, app):
        super().__init__(root, bg=TEMA["bg"])
        self.app = app; self.pack(fill="both", expand=True)
        root.geometry(f"{WIN_PICK_W}x{WIN_PICK_H}+40+40")
        root.resizable(False, False); root.attributes("-topmost", True)
        root.overrideredirect(True)
        self._rows = []; self._selected = None; self._row_widgets = {}
        self._dead = False; self._gen = 0; self._loaded_gen = 0
        self._queue = queue.Queue(); self._poll_job = None; self._load_job = None
        header = tk.Frame(self, bg=TEMA["bg_header"], height=30)
        header.pack(fill="x", side="top"); header.pack_propagate(False)
        tf = tk.Frame(header, bg=TEMA["bg_header"]); tf.pack(side="left", padx=14)
        tk.Label(tf, text="🎯", font=("Segoe UI Emoji", 11),
                 fg=TEMA["accent_rating"], bg=TEMA["bg_header"]).pack(side="left")
        tk.Label(tf, text="  INÍCIO DO RATING", font=("Segoe UI", 9, "bold"),
                 fg=TEMA["fg_text"], bg=TEMA["bg_header"]).pack(side="left")
        _make_close_btn(header, TEMA["bg_header"], app.show_start)
        tk.Frame(self, bg=TEMA["accent_rating"], height=2).pack(fill="x")
        _bind_drag(header, root)
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=14, pady=12)
        top = tk.Frame(body, bg=TEMA["bg"]); top.pack(fill="x")
        tk.Label(top, text="Personagens encontrados", font=("Segoe UI", 9),
                 fg=TEMA["fg_hint"], bg=TEMA["bg"]).pack(side="left")
        refresh = tk.Label(top, text="↻", font=("Segoe UI", 12, "bold"),
                           fg=TEMA["fg_hint"], bg=TEMA["bg"], cursor="hand2", padx=6)
        refresh.pack(side="right")
        refresh.bind("<Button-1>", lambda _e: self._load())
        refresh.bind("<Enter>", lambda _e: refresh.config(fg=TEMA["fg_text"]))
        refresh.bind("<Leave>", lambda _e: refresh.config(fg=TEMA["fg_hint"]))
        self.scroll = _ScrollFrame(body, bg=TEMA["bg"])
        self.scroll.pack(fill="both", expand=True, pady=(8, 0))
        footer = tk.Frame(body, bg=TEMA["bg"])
        footer.pack(fill="x", pady=(10, 0))
        self.status = tk.Label(footer, text="lendo Gamelogs…", font=("Segoe UI", 8),
                               fg=TEMA["fg_status"], bg=TEMA["bg"], anchor="w")
        self.status.pack(fill="x", pady=(0, 8))
        btns = tk.Frame(footer, bg=TEMA["bg"]); btns.pack(fill="x")
        self._mk_btn(btns, "◀  Voltar", TEMA["btn_reset"], TEMA["btn_reset_h"],
                     app.show_start).pack(side="left")
        self.ok = self._mk_btn(btns, "▶  Iniciar", TEMA["btn_reset"],
                               TEMA["btn_reset_h"], self._confirm, bold=True)
        self.ok.pack(side="right")
        self._load_job = self.after(80, self._load)
        self.after(50, lambda: apply_round_corners(root, 14))
    def _mk_btn(self, parent, text, bg, hbg, cmd, bold=False):
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hbg, activeforeground="#ffffff",
                      relief="flat", bd=0, highlightthickness=0,
                      font=("Segoe UI", 9, "bold" if bold else "normal"),
                      padx=16, pady=6, cursor="hand2")
        b._normal_bg, b._hover_bg = bg, hbg
        b.bind("<Enter>", lambda _e: b.config(bg=b._hover_bg))
        b.bind("<Leave>", lambda _e: b.config(bg=b._normal_bg))
        return b
    def _set_ok_active(self, active):
        if active:
            self.ok._normal_bg = TEMA["btn_sync"]; self.ok._hover_bg = TEMA["btn_sync_h"]
            self.ok.config(bg=TEMA["btn_sync"], fg="#ffffff")
        else:
            self.ok._normal_bg = TEMA["btn_reset"]; self.ok._hover_bg = TEMA["btn_reset_h"]
            self.ok.config(bg=TEMA["btn_reset"], fg=TEMA["fg_hint"])
    def _load(self):
        self._load_job = None
        if self._dead: return
        self._gen += 1; gen = self._gen
        self.status.config(text="lendo Gamelogs…", fg=TEMA["fg_status"])
        for w in self.scroll.inner.winfo_children(): w.destroy()
        self._rows = []; self._row_widgets = {}; self._selected = None
        self._set_ok_active(False)
        threading.Thread(target=self._load_worker, args=(gen,), daemon=True).start()
        if self._poll_job is None:
            self._poll_job = self.after(100, self._poll)
    def _load_worker(self, gen):
        try: data = scan_listeners()
        except Exception: data = []
        self._queue.put((gen, data))
    def _poll(self):
        self._poll_job = None
        if self._dead: return
        try:
            while True:
                gen, data = self._queue.get_nowait()
                if gen == self._gen:
                    self._loaded_gen = gen; self._on_loaded(data)
        except queue.Empty: pass
        if self._loaded_gen != self._gen:
            self._poll_job = self.after(100, self._poll)
    def _on_loaded(self, data):
        for w in self.scroll.inner.winfo_children(): w.destroy()
        self._row_widgets = {}; self._selected = None; self._rows = data
        if not data:
            self.status.config(text="Nenhum Gamelog encontrado.", fg=TEMA["fg_error"]); return
        for idx, item in enumerate(data): self._make_row(idx, item)
        self.status.config(text=f"{len(data)} personagem(ns) — clique para selecionar.",
                           fg=TEMA["fg_sync"])
    def _make_row(self, idx, item):
        row = tk.Frame(self.scroll.inner, bg=TEMA["card_bg"], cursor="hand2")
        row.pack(fill="x", pady=3)
        inner = tk.Frame(row, bg=TEMA["card_bg"])
        inner.pack(fill="x", padx=12, pady=10)
        avatar = tk.Canvas(inner, width=34, height=34, bg=TEMA["card_bg"],
                           highlightthickness=0, bd=0)
        avatar.pack(side="left", padx=(0, 12))
        avatar.create_oval(1, 1, 33, 33, fill=TEMA["accent_rating"], outline="", width=0)
        avatar.create_text(17, 17, text=(item["name"][0].upper() if item["name"] else "?"),
                           fill="#ffffff", font=("Segoe UI", 13, "bold"))
        text = tk.Frame(inner, bg=TEMA["card_bg"])
        text.pack(side="left", fill="x", expand=True)
        nl = tk.Label(text, text=item["name"], font=("Segoe UI", 10, "bold"),
                      bg=TEMA["card_bg"], fg=TEMA["fg_text"], anchor="w"); nl.pack(fill="x")
        anchor = item.get("anchor")
        st = f"Sessão ativa ({_human_ago(anchor)})" if anchor else "Sem sessão ativa no log"
        sl = tk.Label(text, text=st, font=("Segoe UI", 8),
                      bg=TEMA["card_bg"],
                      fg=TEMA["fg_live"] if anchor else TEMA["fg_hint"],
                      anchor="w"); sl.pack(fill="x")
        widgets = [row, inner, text, nl, sl]
        self._row_widgets[idx] = widgets
        def enter(_e, i=idx):
            if self._selected is not self._rows[i]:
                for w in widgets: w.config(bg=TEMA["card_hover"])
        def leave(_e, i=idx):
            if self._selected is not self._rows[i]:
                for w in widgets: w.config(bg=TEMA["card_bg"])
        def click(_e, i=idx): self._select(i)
        for w in widgets + [avatar]:
            w.bind("<Enter>", enter); w.bind("<Leave>", leave)
            w.bind("<Button-1>", click)
    def _select(self, idx):
        item = self._rows[idx]; self._selected = item
        for i, widgets in self._row_widgets.items():
            color = TEMA["card_sel"] if i == idx else TEMA["card_bg"]
            for w in widgets: w.config(bg=color)
        self._set_ok_active(True)
        self.status.config(text=f"Selecionado: {item['name']}", fg=TEMA["fg_live"])
    def _confirm(self):
        if not self._selected:
            self.status.config(text="Selecione um personagem primeiro.",
                               fg=TEMA["fg_error"]); return
        self.app.show_timer(self._selected)
    def destroy(self):
        self._dead = True
        for j in (self._poll_job, self._load_job):
            if j is not None:
                try: self.after_cancel(j)
                except tk.TclError: pass
        super().destroy()


class _ScrollFrame(tk.Frame):
    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.sb = tk.Scrollbar(self, orient="vertical", width=8,
                               command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>",
                        lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfig(self._win, width=e.width))
        for w in (self.canvas, self.inner):
            w.bind("<MouseWheel>", self._on_wheel)
            w.bind("<Button-4>", lambda _e: self.canvas.yview_scroll(-1, "units"))
            w.bind("<Button-5>", lambda _e: self.canvas.yview_scroll(1, "units"))
    def _on_wheel(self, e):
        delta = -1 if e.delta > 0 else 1
        self.canvas.yview_scroll(delta, "units")


# ===========================================================================
# Timer
# ===========================================================================
def _assess_sync_confidence(source, has_anchor, idle_seconds=None, log_available=True):
    """Status informativo: não modifica fase ou prazo do cronômetro.

    Sem bounties recentes NÃO comprova interrupção de NPC kills ou payout.
    'Confirmado' refere-se à declaração do usuário, nunca à wallet/ESI.
    """
    if not has_anchor:
        return ("AGUARDA", "Aguardando primeiro bounty novo ou sincronização manual.", "fg_hint")
    if not log_available:
        return ("SEM LOG", "Gamelog indisponível: não é possível observar atividade. O timer não é alterado.", "fg_alerta")
    if idle_seconds is not None and idle_seconds >= TOTAL_SECONDS:
        mins = int(idle_seconds // 60)
        return ("INCERTO", f"Sem bounty novo observado há {mins} min. Pode haver inatividade ou ausência de registros; confira F11 se necessário. O timer continua sem reajuste.", "fg_alerta")
    if source in ("manual-reference",):
        return ("F11", "Referência manual informada em F11 (horário UTC). Bounties não corrigem o ciclo automaticamente.", "fg_sync")
    if source in ("manual", "manual-payout", "payout-received", "irregular", "sync-now"):
        return ("F6/PAY", "Payout declarado pelo usuário; não confirmado por Wallet/ESI. Bounties não reajustam o ciclo.", "fg_live")
    if source == "log-watch":
        return ("ESTIMADO", "Início estimado pelo primeiro bounty novo no Gamelog; pode não coincidir com o payout real.", "fg_warn")
    return ("REFERÊNCIA", "Ciclo com referência definida. Verifique o horário do payout caso haja divergência.", "fg_hint")


class TimerFrame(tk.Frame):
    def __init__(self, root, app, sync):
        super().__init__(root, bg=TEMA["bg"])
        self.app = app; self.sync_info = sync
        self.char_name = sync["name"] if sync else None
        self.log_path = sync["path"] if sync else None
        self.remaining = TOTAL_SECONDS; self.running = False; self.alert_done = False
        self._first_anchor = None; self._latest_anchor_source = None
        self._deadline = None; self._paused_left = None
        self._job = None; self._flash_job = None; self._diag_job = None
        self._watch_job = None; self._watch_offset = 0; self._watch_buffer = b""
        self._watch_recent_bounties = []; self._last_burst_ts = None
        self._watch_interval_ms = 3000
        self._watch_since_mono = time.monotonic()
        self._last_bounty_mono = None
        self._log_observation_ok = True
        self._confidence_state = None
        self.confidence_label = None
        cfg = _load_config()
        self.visual_mode = cfg.get("visual_mode", "full")
        if self.visual_mode not in ("full", "compact", "ultra"): self.visual_mode = "full"
        self._visual_var = tk.StringVar(value=self.visual_mode)
        self.live_label = None; self.title_label = None; self.label = None
        self.confidence_label = None
        self.progress = None; self.progress_bg_rect = None; self.progress_rect = None
        self.status_pill = None; self.status_label = None
        self.start_btn = None; self.time_btn = None
        self.irregular_btn = None; self.now_btn = None
        self.pack(fill="both", expand=True)
        root.resizable(False, False); root.attributes("-topmost", True)
        root.overrideredirect(True)
        self._build_ui()
        root.bind("<F4>",  lambda _e: self._open_dashboard())
        root.bind("<F6>",  lambda _e: self._new_cycle_payout())
        root.bind("<F7>",  lambda _e: self._open_payout_dialog())
        root.bind("<F8>",  lambda _e: self.start())
        root.bind("<F9>",  lambda _e: self.toggle())
        root.bind("<F11>", lambda _e: self._open_time_dialog())
        root.bind("<F12>", lambda _e: self._register_irregular_payout())
        root.bind("<Escape>", lambda _e: root.destroy())
        if self.sync_info:
            # Automatic start is deliberately armed only for NEW bounty lines.
            # Historic log/payout/burst timestamps must not move the clock.
            self._update_status("aguardando primeiro bounty · F11 manual", TEMA["fg_hint"])
            self._start_log_watch()
        self.after(80, lambda: apply_round_corners(root, 12))
        self.after(100, root.lift)
        if self.sync_info and self.log_path:
            self._start_time_diag()

    def _record_payout(self, ts, kind):
        try: _register_payout(ts, kind, self.char_name)
        except Exception as exc: _log(f"[payout] erro ({kind}): {exc}")

    def _start_time_diag(self): self._update_time_diag()
    def _update_time_diag(self):
        if self._diag_job is not None:
            try: self.after_cancel(self._diag_job)
            except tk.TclError: pass
            self._diag_job = None
        if not self.sync_info or not self.log_path or self.status_label is None: return
        mode = _load_config().get('time_source', 'auto')
        if mode == 'pc':
            self._diag_job = self.after(3000, self._update_time_diag); return
        try:
            delta = (_estimate_now(self.log_path) - _utc_now()).total_seconds()
            if abs(delta) >= 5:
                cor = TEMA["fg_alerta"] if abs(delta) < 60 else TEMA["btn_danger"]
                self.status_label.config(text=f"⚠ Δ {delta:+.0f}s · log vs PC", fg=cor)
        except tk.TclError: return
        except Exception: pass
        self._diag_job = self.after(3000, self._update_time_diag)

    def _refresh_log_path(self):
        if not self.char_name: return
        newest = find_latest_log(self.char_name, self.log_path)
        if newest and newest != self.log_path:
            _log(f"[detect] log mudou: {self.log_path} -> {newest}")
            self.log_path = newest

    def _detect_from_log(self):
        """Compatibilidade: não recuperar nem recalcular a âncora automaticamente.

        Apenas F6/F7/F11/F12 podem corrigir um ciclo já iniciado.
        O primeiro bounty NOVO é detectado exclusivamente pelo watcher.
        """
        if not self.running and self._first_anchor is None:
            self._update_status("aguardando primeiro bounty · F11 manual", TEMA["fg_hint"])

    def _start_log_watch(self):
        self._stop_log_watch()
        if not self.sync_info or not self.log_path: return
        try: self._watch_offset = os.path.getsize(self.log_path)
        except OSError: self._watch_offset = 0
        self._watch_buffer = b""; self._watch_recent_bounties = []; self._last_burst_ts = None
        self._watch_since_mono = time.monotonic()
        self._last_bounty_mono = None
        self._log_observation_ok = os.path.isfile(self.log_path)
        self._update_confidence_indicator()
        self._watch_job = self.after(self._watch_interval_ms, self._poll_log_watch)
    def _stop_log_watch(self):
        if self._watch_job is not None:
            try: self.after_cancel(self._watch_job)
            except tk.TclError: pass
            self._watch_job = None
    def _poll_log_watch(self):
        self._watch_job = None
        if not self.sync_info or not self.winfo_exists(): return
        if not self.log_path:
            self._log_observation_ok = False
            self._update_confidence_indicator()
            self._watch_job = self.after(self._watch_interval_ms, self._poll_log_watch); return
        previous = self.log_path; self._refresh_log_path()
        if self.log_path != previous:
            # A fresh Gamelog may already contain its first bounty before the
            # next 3-second poll. Read it, but reject stale events below.
            self._watch_offset = 0
            self._watch_buffer = b""; self._watch_recent_bounties = []; self._last_burst_ts = None
        try:
            size = os.path.getsize(self.log_path)
            self._log_observation_ok = True
            if size < self._watch_offset:
                self._watch_offset = 0; self._watch_buffer = b""
            if size > self._watch_offset:
                with open(self.log_path, "rb") as f:
                    f.seek(self._watch_offset); chunk = f.read(size - self._watch_offset)
                self._watch_offset = size
                data = self._watch_buffer + chunk
                lines = data.split(b"\n")
                self._watch_buffer = lines.pop() if lines else b""
                for raw_line in lines:
                    line = raw_line.decode("utf-8", errors="ignore").rstrip("\r")
                    if not _BOUNTY_RE.search(line): continue
                    ts = _extract_ts(line)
                    if ts is None: continue
                    # Atualiza somente a evidência de atividade; nunca a âncora.
                    # Rotação/truncamento pode reapresentar bounties históricos.
                    now_eve, _, _ = _sane_now_eve(self.log_path)
                    age = (now_eve - ts).total_seconds()
                    if -5 <= age <= 120:
                        self._last_bounty_mono = time.monotonic() - max(0.0, age)
                    self._watch_recent_bounties.append(ts)
                    if len(self._watch_recent_bounties) > 300:
                        self._watch_recent_bounties = self._watch_recent_bounties[-300:]
                    burst = _count_burst_waves(self._watch_recent_bounties)
                    if burst and burst.get("last_ts") != self._last_burst_ts:
                        self._last_burst_ts = burst.get("last_ts")
                        try:
                            bts = datetime.strptime(burst["last_ts"], "%Y-%m-%dT%H:%M:%S")
                            _register_burst(bts, burst, self.char_name)
                            # Burst telemetry is independent of clock sync.
                            # Do not overwrite an active cycle's status.
                            if not self.running:
                                self._update_status(
                                    f"⚠ burst · {burst['waves']} waves · {burst['duration_s']}s",
                                    TEMA["accent_alert"])
                        except (ValueError, KeyError): pass
                    if not self.running and self._first_anchor is None:
                        self._start_from_first_bounty(ts)
        except OSError:
            self._log_observation_ok = False
        self._update_confidence_indicator()
        self._watch_job = self.after(self._watch_interval_ms, self._poll_log_watch)

    def _start_from_first_bounty(self, ts):
        """Start once from a NEW bounty; never adjust an existing cycle.

        EVE Gamelogs use UTC timestamps. Bound their age so a rotated or
        truncated file cannot start a cycle using historic entries.
        """
        if self.running or self._first_anchor is not None:
            return
        now_eve, delta, _ = _sane_now_eve(self.log_path)
        age = (now_eve - ts).total_seconds()
        # Allow modest buffering/clock rounding, never historical session data.
        if not (-5 <= age <= 120):
            _log(f"[auto-start] bounty ignorado: idade={age:+.1f}s")
            return
        _log(f"[auto-start] primeiro bounty UTC={ts} atraso={age:.1f}s delta={delta:+.1f}s")
        # Alguns Gamelogs chegam alguns segundos à frente do relógio local.
        # Não mostrar erro de referência futura para essa pequena tolerância.
        self._apply_anchor(min(ts, now_eve), source="log-watch")

    def _open_time_dialog(self):
        if not self.sync_info: return
        self._refresh_log_path()
        now_eve, _, _ = _sane_now_eve(self.log_path)
        dialog = EveTimeDialog(
            self.master, self._on_time_input,
            header="F11 — Último payout (referência UTC)",
            action_label="Sincronizar ciclo", reference_now=now_eve)
        dialog.reference_log_path = self.log_path

    def _on_time_input(self, ts):
        """F11: prevalece sobre Gamelog/automático, sem registrar payout."""
        self._refresh_log_path()
        self._apply_anchor(ts, source="manual-reference")
    def _open_payout_dialog(self):
        EveTimeDialog(self.master, self._on_register_payout,
                      header="Registrar payout — horário EVE (UTC)",
                      action_label="Registrar e sincronizar")
    def _on_register_payout(self, ts):
        self._record_payout(ts, "manual"); self._refresh_log_path()
        self._apply_anchor(ts, source="manual-payout")
    def _open_dashboard(self):
        if not self.log_path: return
        show_dashboard_dialog(self.master, self.log_path, self.char_name)

    def _apply_anchor(self, anchor_ts, source="log"):
        now_eve, delta, _ = _sane_now_eve(self.log_path)
        try:
            left = _remaining_from_payout(anchor_ts, now_eve)
        except ValueError as exc:
            _log(f"[sync] referência inválida: {exc}")
            from tkinter import messagebox
            messagebox.showerror("EVE Timer — horário inválido", str(exc),
                                 parent=self.master)
            return
        self._first_anchor = anchor_ts; self._latest_anchor_source = source
        self.remaining = max(1, math.ceil(left))
        _log(f"[sync] source={source} remaining={self.remaining}s utc_delta={delta:+.1f}s")
        if source == "payout-burst":
            self._update_status(f"⚠ burst · EVE {anchor_ts:%H:%M:%S}", TEMA["accent_alert"])
        elif source == "manual-reference":
            self._update_status(f"F11 sincronizado · EVE {anchor_ts:%H:%M:%S}", TEMA["fg_sync"])
        elif source in ("payout-store", "manual", "manual-payout", "sync-now", "payout-received"):
            self._update_status(f"{source} · EVE {anchor_ts:%H:%M:%S}", TEMA["fg_sync"])
        else:
            if self.remaining < (TOTAL_SECONDS - 100):
                self._update_status(f"⚠ âncora imprecisa · EVE {anchor_ts:%H:%M:%S} · F11",
                                    TEMA["accent_alert"])
            else:
                self._update_status(f"EVE {anchor_ts:%H:%M:%S}", TEMA["fg_live"])
        self._cancel_job(); self.running = True; self._paused_left = None
        self.alert_done = self.remaining <= ALERT_AT
        self._deadline = time.monotonic() + left
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._render(); self._update_confidence_indicator(); self._schedule()

    def _register_irregular_payout(self):
        now_eve, _, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        self._record_payout(now_eve, "irregular")
        self._cancel_job(); self._paused_left = None
        if self.sync_info and self.log_path:
            self._refresh_log_path(); self._first_anchor = now_eve
        else: self._first_anchor = None
        self._latest_anchor_source = "irregular"
        self.remaining = TOTAL_SECONDS; self.alert_done = False
        self._deadline = time.monotonic() + TOTAL_SECONDS; self.running = True
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        at = f"EVE {now_eve:%H:%M:%S}" if self._first_anchor else "agora"
        self._update_status(f"⚠ 15min · {at}", TEMA["accent_alert"])
        self._render(); self._update_confidence_indicator(); self._flash(); self._schedule()

    def _new_cycle_payout(self):
        now_eve, delta, _ = _sane_now_eve(
            self.log_path if (self.sync_info and self.log_path) else None)
        _log(f"[payout-received] anchor={now_eve:%H:%M:%S} delta={delta:+.1f}s")
        self._record_payout(now_eve, "payout-received")
        self._cancel_job(); self._paused_left = None
        if self.sync_info and self.log_path: self._refresh_log_path()
        self._first_anchor = now_eve if self.sync_info else None
        self._latest_anchor_source = "payout-received"
        self.remaining = TOTAL_SECONDS; self.alert_done = False
        self._deadline = time.monotonic() + TOTAL_SECONDS; self.running = True
        if self.start_btn is not None:
            self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._update_status(f"payout recebido · EVE {now_eve:%H:%M:%S}", TEMA["fg_sync"])
        self._render(); self._update_confidence_indicator(); self._flash(); self._schedule()

    def _build_ui(self):
        try: pos = (self.master.winfo_x(), self.master.winfo_y())
        except tk.TclError: pos = (40, 40)
        for child in self.winfo_children(): child.destroy()
        self.live_label = None; self.title_label = None; self.label = None
        self.confidence_label = None
        self.progress = None; self.progress_bg_rect = None; self.progress_rect = None
        self.status_pill = None; self.status_label = None
        self.start_btn = None; self.time_btn = None
        self.irregular_btn = None; self.now_btn = None
        if self.visual_mode == "compact": self._build_compact()
        elif self.visual_mode == "ultra": self._build_ultra()
        else: self._build_full()
        try: self.master.geometry(f"+{pos[0]}+{pos[1]}")
        except tk.TclError: pass
        if self.start_btn is not None:
            if self.running: self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
            else: self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
        self._render()
        self._update_confidence_indicator()
        self.after(60, lambda: apply_round_corners(self.master, 12))

    def _build_header(self, height):
        header = tk.Frame(self, bg=TEMA["bg_header"], height=height)
        header.pack(fill="x", side="top"); header.pack_propagate(False)
        _bind_drag(header, self.master); return header
    def _build_accent_line(self):
        c = TEMA["accent_rating"] if self.sync_info else TEMA["accent_ratando"]
        tk.Frame(self, bg=c, height=2).pack(fill="x")

    def _build_full(self):
        self.master.geometry(f"{WIN_TIMER_W}x{WIN_TIMER_H}+40+40")
        header = self._build_header(24)
        title = (f"🎯 {self.char_name[:13]}…" if self.char_name and len(self.char_name) > 14
                 else f"🎯 {self.char_name}" if self.char_name else "⏱   MANUAL")
        self.title_label = tk.Label(header, text=title, font=("Segoe UI", 9, "bold"),
                                    fg=TEMA["fg_text"], bg=TEMA["bg_header"])
        self.title_label.pack(side="left", padx=(12, 4))
        _bind_drag(self.title_label, self.master)
        self.live_label = tk.Label(header, text="●", font=("Segoe UI", 11),
                                   fg=TEMA["fg_live"], bg=TEMA["bg_header"])
        self.live_label.pack(side="left", padx=(2, 0))
        self._build_confidence_badge(header, compact=False)
        _make_close_btn(header, TEMA["bg_header"], lambda: self.master.destroy())
        _make_gear_btn(header, TEMA["bg_header"], self._show_menu)
        self._build_accent_line()
        self.label = tk.Label(self, text="20:00", font=("Consolas", 32, "bold"),
                              fg=TEMA["fg_normal"], bg=TEMA["bg"])
        self.label.pack(expand=True, fill="both")
        _bind_drag(self.label, self.master)
        self.label.bind("<Double-Button-1>", lambda _e: self.toggle())
        self._build_progress_bar(3, 14)
        if self.sync_info: self._build_status_pill()
        self._build_buttons(False)

    def _build_compact(self):
        self.master.geometry(f"{WIN_TIMER_COMPACT_W}x{WIN_TIMER_COMPACT_H}+40+40")
        header = self._build_header(18)
        title = (self.char_name[:8] + "…" if self.char_name and len(self.char_name) > 9
                 else self.char_name if self.char_name else "⏱")
        self.title_label = tk.Label(header, text=title, font=("Segoe UI", 7, "bold"),
                                    fg=TEMA["fg_hint"], bg=TEMA["bg_header"])
        self.title_label.pack(side="left", padx=(8, 2))
        _bind_drag(self.title_label, self.master)
        self.live_label = tk.Label(header, text="●", font=("Segoe UI", 9),
                                   fg=TEMA["fg_live"], bg=TEMA["bg_header"])
        self.live_label.pack(side="left")
        self._build_confidence_badge(header, compact=True)
        _make_close_btn(header, TEMA["bg_header"], lambda: self.master.destroy(), True)
        _make_gear_btn(header, TEMA["bg_header"], self._show_menu, True)
        self._build_accent_line()
        self.label = tk.Label(self, text="20:00", font=("Consolas", 20, "bold"),
                              fg=TEMA["fg_normal"], bg=TEMA["bg"])
        self.label.pack(expand=True, fill="both")
        _bind_drag(self.label, self.master)
        self.label.bind("<Double-Button-1>", lambda _e: self.toggle())
        self._build_progress_bar(2, 10)
        self._build_status_pill(True)
        self._build_buttons(True)

    def _build_ultra(self):
        self.master.geometry(f"{WIN_TIMER_ULTRA_W}x{WIN_TIMER_ULTRA_H}+40+40")
        header = self._build_header(16)
        title = (self.char_name[:9] + "…" if self.char_name and len(self.char_name) > 10
                 else self.char_name if self.char_name else "⏱")
        self.title_label = tk.Label(header, text=title, font=("Segoe UI", 7, "bold"),
                                    fg=TEMA["fg_hint"], bg=TEMA["bg_header"])
        self.title_label.pack(side="left", padx=(6, 1))
        _bind_drag(self.title_label, self.master)
        self.live_label = tk.Label(header, text="●", font=("Segoe UI", 8),
                                   fg=TEMA["fg_live"], bg=TEMA["bg_header"])
        self.live_label.pack(side="left", padx=(1, 0))
        self._build_confidence_badge(header, compact=True)
        _make_close_btn(header, TEMA["bg_header"], lambda: self.master.destroy(), True)
        _make_gear_btn(header, TEMA["bg_header"], self._show_menu, True)
        self._build_accent_line()
        body = tk.Frame(self, bg=TEMA["bg"])
        body.pack(fill="both", expand=True, padx=(4, 4), pady=(0, 1))
        self.label = tk.Label(body, text="20:00", font=("Consolas", 16, "bold"),
                              fg=TEMA["fg_normal"], bg=TEMA["bg"])
        self.label.pack(side="left", padx=(2, 4))
        _bind_drag(self.label, self.master)
        self.label.bind("<Double-Button-1>", lambda _e: self.toggle())
        self.label.bind("<Button-3>", self._show_menu)
        self._create_control_buttons(body, 6, 0, 1)

    def _build_progress_bar(self, height, pad_x):
        wrapper = tk.Frame(self, bg=TEMA["bg"])
        wrapper.pack(fill="x", padx=pad_x, pady=(0, 6 if height == 3 else 4))
        self.progress = tk.Canvas(wrapper, height=height, bg=TEMA["progress_bg"],
                                  highlightthickness=0, bd=0)
        self.progress.pack(fill="x")
        self.progress_bg_rect = self.progress.create_rectangle(
            0, 0, 0, height, fill=TEMA["progress_glow"], outline="")
        self.progress_rect = self.progress.create_rectangle(
            0, 0, 0, height, fill=TEMA["fg_normal"], outline="")

    def _build_status_pill(self, compact=False):
        wrapper = tk.Frame(self, bg=TEMA["bg"]); wrapper.pack(fill="x", pady=(0, 4))
        self.status_pill = tk.Frame(wrapper, bg=TEMA["pill_bg"], highlightthickness=0, bd=0)
        self.status_pill.pack(padx=(10 if compact else 16), pady=1, fill="x")
        self.status_label = tk.Label(self.status_pill, text=self._initial_status_text(),
                                     font=("Segoe UI", 6 if compact else 7, "bold"),
                                     fg=self._initial_status_color(), bg=TEMA["pill_bg"],
                                     anchor="center", padx=10, pady=3)
        self.status_label.pack(fill="x")
    def _initial_status_text(self):
        if self.sync_info:
            if self._first_anchor is None: return "informe payout (🕒)"
            if self._latest_anchor_source == "payout-burst": return "⚠ burst"
            if self._latest_anchor_source == "manual-reference": return "F11 · sincronizado"
            return "sincronizado"
        return "correndo" if self.running else "pronto"
    def _initial_status_color(self):
        if self.sync_info:
            if self._first_anchor is None: return TEMA["fg_hint"]
            if self._latest_anchor_source == "payout-burst": return TEMA["accent_alert"]
            return TEMA["fg_live"]
        return TEMA["fg_live"] if self.running else TEMA["fg_hint"]

    def _create_control_buttons(self, parent, fs, padx_b, btn_padx=4):
        self.start_btn = self._mk_btn(parent, "▶", self.toggle,
                                      TEMA["btn_start"], TEMA["btn_start_h"], fs, 2, btn_padx)
        self.start_btn.pack(side="left", padx=padx_b)
        if self.sync_info:
            self.time_btn = self._mk_btn(parent, "🕒", self._open_time_dialog,
                                         TEMA["btn_sync"], TEMA["btn_sync_h"],
                                         max(7, fs - 1), 2, btn_padx)
            self.time_btn.pack(side="left", padx=padx_b)
            self.now_btn = self._mk_btn(parent, "ISK", self._new_cycle_payout,
                                        TEMA["btn_reset"], TEMA["btn_reset_h"],
                                        max(7, fs - 2), 3, btn_padx)
            self.now_btn.pack(side="left", padx=padx_b)
        else:
            self.time_btn = None; self.now_btn = None
        self.irregular_btn = self._mk_btn(parent, "15m", self._register_irregular_payout,
                                          TEMA["btn_reset"], TEMA["btn_reset_h"],
                                          max(7, fs - 2), 3, btn_padx)
        self.irregular_btn.pack(side="left", padx=padx_b)

    def _build_buttons(self, compact=False):
        bf = tk.Frame(self, bg=TEMA["bg"])
        bf.pack(fill="x", pady=(4, 8 if compact else 12))
        inner = tk.Frame(bf, bg=TEMA["bg"]); inner.pack()
        self._create_control_buttons(inner, 10 if compact else 12, 3 if compact else 4)

    def _show_menu(self, event):
        m = tk.Menu(self, tearoff=0, bg=TEMA["bg_header"], fg=TEMA["fg_text"],
                    activebackground=TEMA["btn_sync"], activeforeground="#ffffff",
                    bd=0, font=("Segoe UI", 9), activeborderwidth=0)
        m.add_radiobutton(label="  Visual: Padrão", variable=self._visual_var,
                          value="full", command=lambda: self._set_visual("full"))
        m.add_radiobutton(label="  Visual: Compacto", variable=self._visual_var,
                          value="compact", command=lambda: self._set_visual("compact"))
        m.add_radiobutton(label="  Visual: Ultra compacto", variable=self._visual_var,
                          value="ultra", command=lambda: self._set_visual("ultra"))
        m.add_separator()
        m.add_command(label="  ▶ Iniciar / ⏸ Pausar (F9)", command=self.toggle)
        m.add_command(label="  ⏱  Novo ciclo / Payout recebido (F6)", command=self._new_cycle_payout)
        m.add_command(label="  📝 Registrar payout (F7)", command=self._open_payout_dialog)
        m.add_command(label="  📊 Dashboard do log (F4)", command=self._open_dashboard)
        m.add_command(label="  ⚠ Payout irregular 15min (F12)",
                      command=self._register_irregular_payout)
        if self.sync_info:
            m.add_separator()
            m.add_command(label="  🔍 Detectar pelo log", command=self._detect_from_log)
            m.add_command(label="  🕒 F11 · Sincronizar pelo payout", command=self._open_time_dialog)
        m.add_separator()
        m.add_command(label="  ◀ Voltar ao menu", command=self._back)
        try: m.tk_popup(event.x_root, event.y_root)
        finally: m.grab_release()

    def _set_visual(self, mode):
        if mode not in ("full", "compact", "ultra") or mode == self.visual_mode: return
        self.visual_mode = mode
        cfg = _load_config(); cfg["visual_mode"] = mode; _save_config(cfg)
        self._build_ui()

    def destroy(self):
        self._stop_log_watch()
        for j in (self._flash_job, self._job, self._diag_job):
            if j is not None:
                try: self.after_cancel(j)
                except tk.TclError: pass
        for seq in ("<F4>", "<F6>", "<F7>", "<F8>", "<F9>",
                    "<F11>", "<F12>", "<Escape>"):
            try: self.master.unbind(seq)
            except tk.TclError: pass
        super().destroy()
    def _back(self): self.app.show_start()

    def _mk_btn(self, parent, text, cmd, bg, hbg, font_size=12, width=2, padx=4):
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg="#ffffff",
                      activebackground=hbg, activeforeground="#ffffff",
                      relief="flat", bd=0, highlightthickness=0,
                      font=("Segoe UI", font_size, "bold"),
                      width=width, padx=padx, pady=2, cursor="hand2", takefocus=0)
        b._normal_bg, b._hover_bg = bg, hbg
        b.bind("<Enter>", lambda _e: b.config(bg=b._hover_bg))
        b.bind("<Leave>", lambda _e: b.config(bg=b._normal_bg))
        return b
    def _restyle(self, b, text, bg, hbg):
        b._normal_bg, b._hover_bg = bg, hbg
        b.config(text=text, bg=bg, activebackground=hbg)

    def _render(self):
        if self.label is None: return
        m, s = divmod(self.remaining, 60)
        color = _timer_color(self.remaining)
        try: self.label.config(text=f"{m:02d}:{s:02d}", fg=color)
        except tk.TclError: return
        if self.progress is not None:
            try:
                w = self.progress.winfo_width()
                if w > 1:
                    pct = max(0.0, min(1.0, self.remaining / TOTAL_SECONDS))
                    h = 2 if self.visual_mode == "compact" else 3
                    if self.progress_bg_rect is not None:
                        self.progress.coords(self.progress_bg_rect, 0, 0, w, h)
                        self.progress.itemconfig(self.progress_bg_rect,
                                                 fill=TEMA["progress_glow"])
                    self.progress.coords(self.progress_rect, 0, 0, int(w * pct), h)
                    self.progress.itemconfig(self.progress_rect, fill=color)
            except tk.TclError: pass

    def _confidence_details(self):
        if not self.sync_info:
            return "Modo manual: nenhuma validação de payout pelos Gamelogs."
        if self._confidence_state is None:
            self._update_confidence_indicator()
        return self._confidence_state[1] if self._confidence_state else "Sem informação de sincronização."

    def _build_confidence_badge(self, header, compact=False):
        if not self.sync_info: return
        self.confidence_label = tk.Label(
            header, text="AGUARDA", bg=TEMA["bg_header"], fg=TEMA["fg_hint"],
            font=("Segoe UI", 6 if compact else 7, "bold"), padx=3)
        self.confidence_label.pack(side="left", padx=(1, 0))
        _DashboardTooltip(self.confidence_label, self._confidence_details)
        _bind_drag(self.confidence_label, self.master)

    def _update_confidence_indicator(self):
        if not self.sync_info: return
        observed_from = (self._last_bounty_mono if self._last_bounty_mono is not None
                         else self._watch_since_mono)
        idle = max(0.0, time.monotonic() - observed_from)
        state = _assess_sync_confidence(
            self._latest_anchor_source, self._first_anchor is not None,
            idle_seconds=idle, log_available=self._log_observation_ok)
        changed = (state[0] != (self._confidence_state or (None,))[0])
        self._confidence_state = state
        if self.confidence_label is not None:
            try:
                # Badge curto também no modo ultra compacto; detalhes no hover.
                self.confidence_label.config(text=state[0], fg=TEMA[state[2]])
            except tk.TclError: pass
        if changed:
            _log(f"[confidence] {state[0]}: {state[1]}")
            if state[0] in ("INCERTO", "SEM LOG"):
                self._update_status("⚠ " + state[0].lower() + " · F11 corrige", TEMA[state[2]])

    def _update_status(self, text, color=None):
        if self.status_label is not None:
            try: self.status_label.config(text=text, fg=color or TEMA["fg_status"])
            except tk.TclError: pass

    def start(self):
        if self.running: return
        if self.remaining <= 0:
            self.remaining = TOTAL_SECONDS; self.alert_done = False
            self._paused_left = None; self._render()
        left = self._paused_left if self._paused_left is not None else float(self.remaining)
        self._paused_left = None; self.running = True
        self._deadline = time.monotonic() + left
        self._restyle(self.start_btn, "⏸", TEMA["btn_pause"], TEMA["btn_pause_h"])
        self._schedule()
    def pause(self):
        if not self.running: return
        if self._deadline is not None:
            left = max(0.0, self._deadline - time.monotonic())
            self._paused_left = left; self.remaining = max(0, math.ceil(left))
        self.running = False; self._deadline = None; self._cancel_job()
        self._restyle(self.start_btn, "▶", TEMA["btn_start"], TEMA["btn_start_h"])
        self._render()
    def toggle(self): (self.pause if self.running else self.start)()

    def _flash(self, step=0):
        if self.label is None: return
        if self._flash_job is not None:
            try: self.after_cancel(self._flash_job)
            except tk.TclError: pass
            self._flash_job = None
        colors = [TEMA["fg_reset"], _timer_color(self.remaining)]
        try: self.label.config(fg=colors[step % 2])
        except tk.TclError: return
        if step < 3: self._flash_job = self.after(120, lambda: self._flash(step + 1))
        else: self._flash_job = None; self._render()

    def _cancel_job(self):
        if self._job is not None:
            try: self.after_cancel(self._job)
            except tk.TclError: pass
            self._job = None
    def _schedule(self):
        self._cancel_job()
        if not self.running or self._deadline is None: return
        sl = self._deadline - time.monotonic()
        if sl <= 0: d = 1
        else:
            ds = max(1, math.ceil(sl))
            d = max(1, min(1000, math.ceil((sl - (ds - 1)) * 1000)))
        self._job = self.after(d, self._tick)
    def _tick(self):
        self._job = None
        if not self.running or self._deadline is None: return
        now = time.monotonic(); sl = self._deadline - now
        if sl <= 0:
            # The end of a predicted 20-minute cycle is NOT confirmation
            # of an ESS payout. Only explicit payout actions record one.
            # Advance from the previous absolute monotonic deadline to avoid
            # an extra second (or any callback latency) on every cycle.
            while self._deadline <= now:
                self._deadline += TOTAL_SECONDS
            self.remaining = max(1, math.ceil(self._deadline - now))
            self.alert_done = False
            self._render(); beep(4); self._schedule(); return
        self.remaining = max(1, math.ceil(sl)); self._render()
        if self.remaining <= ALERT_AT and not self.alert_done:
            self.alert_done = True; beep(3)
        self._schedule()


def main():
    root = tk.Tk()
    app = App(root)
    app.show_start()
    root.mainloop()


if __name__ == "__main__":
    try: main()
    except Exception:
        tb = traceback.format_exc()
        try: sys.stderr.write(tb)
        except Exception: pass
        try:
            import tkinter.messagebox as mb
            mb.showerror("EVE Timer — erro", f"Erro inesperado:\n\n{tb[-500:]}")
        except Exception: pass