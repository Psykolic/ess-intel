"""EVE Timer: services.payouts."""

from datetime import datetime, timedelta, timezone
import json
import os
from evetimer.config.constants import BURST_DEDUP_S, PAYOUTS_MAX
from evetimer.log import _log
from evetimer.config.storage import (backup_json, _PAYOUTS_PATH,
                                     _atomic_write_json, _load_config)
from evetimer.core.timekeeping import _utc_now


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
    backup_json(_PAYOUTS_PATH, keep=5)
    _atomic_write_json(_PAYOUTS_PATH, {"payouts": payouts[-PAYOUTS_MAX:]})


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

