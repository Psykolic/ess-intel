"""EVE Timer: services.session_state.

Persistência do ciclo em andamento (``timer_state.json``), usada para
retomar o cronômetro com a mesma fase depois de reiniciar o aplicativo.
"""

from datetime import datetime
import json
import os
import re

from evetimer.config.constants import TOTAL_SECONDS
from evetimer.config.storage import _STATE_PATH, _atomic_write_json


STATE_VERSION = 1
_TS_FMT = "%Y-%m-%dT%H:%M:%S.%f"
_TS_FMT_LEGACY = "%Y-%m-%dT%H:%M:%S"
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def state_path(char=None):
    """Arquivo de estado do personagem.

    Um arquivo por personagem evita que duas instâncias do aplicativo (ou a
    troca de personagem) apaguem o ciclo salvo uma da outra.
    """
    if not _STATE_PATH or not char: return _STATE_PATH
    slug = _SLUG_RE.sub("-", str(char).strip().lower()).strip("-")
    if not slug: return _STATE_PATH
    directory = os.path.dirname(_STATE_PATH)
    return os.path.join(directory, f"timer_state-{slug}.json")


def _iso(value):
    return value.strftime(_TS_FMT) if isinstance(value, datetime) else None


def _parse_ts(value):
    if not isinstance(value, str) or not value: return None
    for fmt in (_TS_FMT, _TS_FMT_LEGACY):
        try: return datetime.strptime(value, fmt)
        except ValueError: pass
    return None


def build_state(saved_at, anchor, source, cycle_seconds, running,
                deadline_utc, paused_left, phase=None, wallet_last=None,
                wallet_cycle=None, char=None):
    return {
        'version': STATE_VERSION,
        'saved_at': _iso(saved_at),
        'anchor': _iso(anchor),
        'source': source if isinstance(source, str) else None,
        'cycle_seconds': int(cycle_seconds),
        'running': bool(running),
        'deadline_utc': _iso(deadline_utc),
        'paused_left': (round(float(paused_left), 6)
                        if paused_left is not None else None),
        'phase': phase if isinstance(phase, str) else None,
        'wallet_last': _iso(wallet_last),
        'wallet_cycle': (int(wallet_cycle)
                         if wallet_cycle is not None else None),
        'char': char if isinstance(char, str) else None,
    }


def decode_state(data):
    """Valida e converte o JSON em tipos Python; ``None`` se inválido."""
    if not isinstance(data, dict): return None
    if data.get('version') != STATE_VERSION: return None
    try: cycle = int(data.get('cycle_seconds'))
    except (TypeError, ValueError): return None
    paused_left = data.get('paused_left')
    if paused_left is not None:
        try: paused_left = float(paused_left)
        except (TypeError, ValueError): return None
        if paused_left < 0: return None
    return {
        'saved_at': _parse_ts(data.get('saved_at')),
        'anchor': _parse_ts(data.get('anchor')),
        'source': data.get('source') if isinstance(data.get('source'), str) else None,
        'cycle_seconds': cycle,
        'running': bool(data.get('running')),
        'deadline_utc': _parse_ts(data.get('deadline_utc')),
        'paused_left': paused_left,
        'phase': _decode_phase(data.get('phase'), data.get('running'), paused_left),
        'wallet_last': _parse_ts(data.get('wallet_last')),
        'wallet_cycle': _decode_cycle(data.get('wallet_cycle')),
        'char': data.get('char') if isinstance(data.get('char'), str) else None,
    }


def _decode_phase(value, running, paused_left):
    if value in ('IDLE', 'ACTIVE', 'WAIT_PAYOUT'): return value
    return 'ACTIVE' if (running or paused_left is not None) else 'IDLE'


def _decode_cycle(value):
    try: cycle = int(value)
    except (TypeError, ValueError): return TOTAL_SECONDS
    return cycle if cycle in (TOTAL_SECONDS, 900) else TOTAL_SECONDS


def save_state(state, path=None):
    target = path or _STATE_PATH
    if not target: return False
    return _atomic_write_json(target, state)


def load_state(path=None):
    target = path or _STATE_PATH
    if not target or not os.path.isfile(target): return None
    try:
        with open(target, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return decode_state(data)


def clear_state(path=None):
    target = path or _STATE_PATH
    if not target: return
    try: os.remove(target)
    except OSError: pass
