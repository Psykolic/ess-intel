"""EVE Timer: config.storage."""

from datetime import datetime, timedelta, timezone
import json
import os
import sys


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

